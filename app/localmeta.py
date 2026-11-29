"""Lectura de metadatos locales dejados por otros scrapers (Plex, Sonarr, TMM…)."""
from __future__ import annotations

import os
import re
import xml.etree.ElementTree as ET

PLEXMATCH = ".plexmatch"
NFO_NAMES = ("tvshow.nfo", "movie.nfo", "album.nfo")


def _read_text(path: str, limit: int = 200_000) -> str:
    try:
        with open(path, encoding="utf-8", errors="ignore") as fh:
            return fh.read(limit)
    except OSError:
        return ""


def read_plexmatch(folder: str) -> dict:
    """`.plexmatch` usa líneas `Clave: valor`."""
    found: dict = {}
    raw = _read_text(os.path.join(folder, PLEXMATCH))
    for line in raw.splitlines():
        if ":" not in line:
            continue
        key, _, val = line.partition(":")
        key, val = key.strip().lower(), val.strip()
        if not val:
            continue
        if key in ("title", "show", "name"):
            found["title"] = val
        elif key == "year":
            found["year"] = int(val) if val.isdigit() else None
        elif key in ("tvdbid", "tvdb"):
            found["tvdb"] = val
        elif key in ("tmdbid", "tmdb"):
            found["tmdb"] = val
        elif key in ("imdbid", "imdb"):
            found["imdb"] = val
    return found


def read_nfo(folder: str) -> dict:
    for name in NFO_NAMES:
        full = os.path.join(folder, name)
        if not os.path.isfile(full):
            continue
        try:
            root = ET.fromstring(_read_text(full))
        except ET.ParseError:
            continue
        out: dict = {}
        for tag in ("title", "originaltitle", "plot", "year"):
            node = root.find(tag)
            if node is not None and (node.text or "").strip():
                out[tag] = node.text.strip()
        for uid in root.findall("uniqueid"):
            kind = (uid.get("type") or "").lower()
            value = (uid.text or "").strip()
            if not value:
                continue
            if kind in ("tvdb", "tmdb", "imdb"):
                out[kind] = value
        for tag in ("tvdbid", "tmdbid", "imdbid", "id"):
            node = root.find(tag)
            if node is not None and (node.text or "").strip():
                out[tag.replace("id", "")] = node.text.strip()
        if out.get("year"):
            try:
                out["year"] = int(str(out["year"])[:4])
            except ValueError:
                out.pop("year", None)
        if any(out.get(k) for k in ("tvdb", "tmdb", "imdb")):
            return out
    return {}


def read_local(folder: str) -> dict:
    """Ids y datos que ya existen en disco, sin tocar la red."""
    data = read_plexmatch(folder)
    nfo = read_nfo(folder)
    for key, value in nfo.items():
        data.setdefault(key, value)
    # normaliza `tvdbid` -> `tvdb`
    for old, new in (("tvdbid", "tvdb"), ("tmdbid", "tmdb"), ("imdbid", "imdb")):
        if old in data and new not in data:
            data[new] = data.pop(old)
    return {k: v for k, v in data.items() if v}


def has_artwork(folder: str) -> bool:
    return any(os.path.exists(os.path.join(folder, n))
               for n in ("poster.jpg", "folder.jpg", "cover.jpg"))


def image_files(folder: str) -> list[str]:
    try:
        return sorted(f for f in os.listdir(folder)
                      if f.lower().endswith((".jpg", ".png"))
                      and any(k in f.lower() for k in ("poster", "fanart", "logo", "banner", "folder")))
    except OSError:
        return []
