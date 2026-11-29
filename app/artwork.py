"""Fuentes de artwork: TMDB, Fanart.tv y TVDB, normalizadas para el selector."""
from __future__ import annotations

import time

from . import config
from .providers import IMG, TMDB, Providers, _tvdb_token as _token

TMDB_W = "https://image.tmdb.org/t/p/w342"
_TVDB_TOKEN: dict = {"token": None, "ts": 0.0}

TYPE_MAP = {"poster": "posters", "fanart": "backdrops", "logo": "logos"}


def _tmdb(prov: Providers, kind: str, tmdb_id: str, atype: str) -> list[dict]:
    key = config.get_key("tmdb")
    if not key or not tmdb_id:
        return []
    endpoint = "movie" if kind == "movie" else "tv"
    data = prov._get(f"{TMDB}/{endpoint}/{tmdb_id}/images",
                     params={"api_key": key, "include_image_language": "es,en,null"})
    if not data:
        return []
    out = []
    for item in (data.get(TYPE_MAP.get(atype, "posters")) or [])[:60]:
        out.append({
            "source": "TMDB",
            "lang": item.get("iso_639_1") or "sin idioma",
            "url": IMG + item["file_path"],
            "thumb": TMDB_W + item["file_path"],
            "width": item.get("width"),
            "height": item.get("height"),
            "votes": round(float(item.get("vote_average") or 0), 1),
        })
    return out


def _tvdb_token(prov: Providers) -> str | None:
    return _token(prov)


def _tvdb(prov: Providers, kind: str, tvdb_id: str, atype: str) -> list[dict]:
    token = _tvdb_token(prov)
    if not token or not tvdb_id or atype != "poster":
        return []
    endpoint = "movies" if kind == "movie" else "series"
    data = prov._get(f"https://api4.thetvdb.com/v4/{endpoint}/{tvdb_id}/extended",
                     headers={"Authorization": f"Bearer {token}"},
                     params={"short": "true"})
    image = ((data or {}).get("data") or {}).get("image")
    if not image:
        return []
    return [{"source": "TVDB", "lang": "sin idioma", "url": image, "thumb": image,
             "width": None, "height": None, "votes": 0}]


def _fanart(prov: Providers, kind: str, ids: dict, atype: str) -> list[dict]:
    key = config.get_key("fanart")
    if not key:
        return []
    if kind == "movie":
        ident = ids.get("tmdb")
        url = f"https://webservice.fanart.tv/v3/movies/{ident}"
        fields = {"poster": ["movieposter"], "fanart": ["moviebackground"],
                  "logo": ["hdmovielogo", "movielogo"]}
    else:
        ident = ids.get("tvdb")
        url = f"https://webservice.fanart.tv/v3/tv/{ident}"
        fields = {"poster": ["tvposter"], "fanart": ["showbackground"],
                  "logo": ["hdtvlogo", "clearlogo"]}
    if not ident:
        return []
    data = prov._get(url, params={"api_key": key})
    if not data or data.get("status") == "error":
        return []
    out = []
    for field in fields.get(atype, []):
        for item in (data.get(field) or [])[:40]:
            out.append({
                "source": "Fanart.tv",
                "lang": item.get("lang") or "sin idioma",
                "url": item.get("url"),
                "thumb": item.get("url"),
                "width": None, "height": None,
                "votes": float(item.get("likes") or 0),
            })
    return out


def _lang_rank(lang: str | None) -> int:
    lang = (lang or "").lower()
    if lang.startswith("es"):
        return 0
    if lang.startswith("en"):
        return 1
    if lang in ("", "sin idioma", "00", "null"):
        return 2
    return 3


def candidates(prov: Providers, kind: str, ids: dict, atype: str = "poster") -> list[dict]:
    """Todas las propuestas de los proveedores, en español primero."""
    items: list[dict] = []
    items += _tmdb(prov, kind, ids.get("tmdb", ""), atype)
    items += _fanart(prov, kind, ids, atype)
    items += _tvdb(prov, kind, ids.get("tvdb", ""), atype)
    items.sort(key=lambda i: (_lang_rank(i["lang"]), -i["votes"]))
    seen, unique = set(), []
    for it in items:
        if it["url"] in seen:
            continue
        seen.add(it["url"])
        unique.append(it)
    return unique
