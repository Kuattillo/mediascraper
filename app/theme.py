"""Tema musical del título: theme.mp3 (Plex/Jellyfin) para series, extracto para cine."""
from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from pathlib import Path

import httpx

from . import config
from .providers import Providers, download

PLEX_THEMES = "https://tvthemes.plexapp.com/{}.mp3"


def _tvdb_id(payload: dict, prov: Providers) -> str | None:
    ids = payload.get("ids") or {}
    if ids.get("tvdb"):
        return str(ids["tvdb"])
    tmdb = ids.get("tmdb")
    if not tmdb or not prov.tmdb_key:
        return None
    data = prov._get(f"https://api.themoviedb.org/3/tv/{tmdb}",
                     params={"api_key": prov.tmdb_key, "language": config.LANG})
    return str(((data or {}).get("external_ids") or {}).get("tvdb_id") or "") or None


def _itunes_preview(payload: dict, prov: Providers) -> tuple[str, str] | None:
    title = payload.get("title") or ""
    year = payload.get("year") or ""
    for term in (f"{title} tema principal", f"{title} main theme", f"{title} soundtrack"):
        data = prov._get("https://itunes.apple.com/search",
                         params={"term": term, "entity": "song", "limit": 5, "country": "ES"})
        for item in (data or {}).get("results", []):
            url = item.get("previewUrl")
            if url:
                return url, "m4a"
    return None


def resolve(payload: dict, prov: Providers | None = None) -> tuple[str, str, str] | None:
    """Devuelve (url, extensión sin punto, origen)."""
    prov = prov or Providers()
    kind = payload.get("kind") or "movie"
    if kind in ("series", "anime"):
        tvdb = _tvdb_id(payload, prov)
        if tvdb:
            return PLEX_THEMES.format(tvdb), "mp3", "Plex themes (TVDB %s)" % tvdb
        return None
    preview = _itunes_preview(payload, prov)
    if preview:
        return preview[0], preview[1], "iTunes (extracto de 30 s)"
    return None


def _to_mp3(src: str, dst: str) -> bool:
    """Convierte a MP3 mono/estéreo estándar: es lo que Plex y Jellyfin esperan."""
    try:
        res = subprocess.run(
            ["ffmpeg", "-y", "-loglevel", "error", "-i", src,
             "-vn", "-c:a", "libmp3lame", "-q:a", "4", dst],
            capture_output=True, timeout=180)
        return res.returncode == 0 and os.path.exists(dst) and os.path.getsize(dst) > 1024
    except (OSError, subprocess.SubprocessError):
        return False


def write_theme(payload: dict, folder: str, prov: Providers | None = None,
                force: bool = False) -> str | None:
    """Deja theme.mp3 en la carpeta para que la vista previa del reproductor suene."""
    if config.get_setting("themes", "1") != "1":
        return None
    dest = os.path.join(folder, "theme.mp3")
    if os.path.exists(dest) and not force:
        return "theme.mp3"
    found = resolve(payload, prov)
    if not found:
        return None
    url, ext, origin = found
    tmpdir = tempfile.mkdtemp(prefix="theme-")
    raw = os.path.join(tmpdir, f"tema.{ext}")
    try:
        if not download(url, Path(raw), timeout=90):
            return None
        if ext == "mp3":
            shutil.copyfile(raw, dest)
        elif not _to_mp3(raw, dest):
            # No se puede convertir: se deja el original con su extensión real.
            alt = os.path.join(folder, f"theme.{ext}")
            shutil.copyfile(raw, alt)
            config.journal({"action": "theme", "src": url, "dst": alt,
                            "origin": origin + " (sin convertir)"})
            return os.path.basename(alt)
        config.journal({"action": "theme", "src": url, "dst": dest, "origin": origin})
        return "theme.mp3"
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)
