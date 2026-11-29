"""Subtítulos desde OpenSubtitles (API REST v1)."""
from __future__ import annotations

import gzip
import os
import time

import httpx

from . import config

BASE = "https://api.opensubtitles.com/api/v1"
UA = "Mediascraper v1.0"
_token = {"valor": None, "ts": 0.0}


def _headers() -> dict:
    return {"Api-Key": config.get_key("opensubtitles"),
            "User-Agent": UA,
            "Accept": "application/json",
            "Content-Type": "application/json"}


def key_ok() -> bool:
    return bool(config.get_key("opensubtitles"))


def login() -> str | None:
    """Token de usuario; la descarga lo exige aunque la búsqueda no."""
    if _token["valor"] and time.time() - _token["ts"] < 3600:
        return _token["valor"]
    user = config.get_setting("opensubtitles_user", "")
    pwd = config.get_setting("opensubtitles_pass", "")
    if not (key_ok() and user and pwd):
        return None
    try:
        r = httpx.post(f"{BASE}/login", headers=_headers(),
                       json={"username": user, "password": pwd}, timeout=15)
        token = (r.json() or {}).get("token")
    except (httpx.HTTPError, ValueError):
        return None
    if token:
        _token.update(valor=token, ts=time.time())
    return token


def search(imdb_id: str | None, season: int | None, episode: int | None,
           title: str | None = None, year: int | None = None) -> dict | None:
    """Devuelve el mejor subtítulo en español."""
    if not key_ok():
        return None
    params = {"languages": "es", "order_by": "download_count", "order_direction": "desc"}
    if imdb_id:
        params["imdb_id"] = imdb_id.lstrip("t").lstrip("0") or imdb_id
    elif title:
        params["query"] = title
        if year:
            params["year"] = year
    if season:
        params["season_number"] = season
    if episode:
        params["episode_number"] = episode
    try:
        r = httpx.get(f"{BASE}/subtitles", headers=_headers(), params=params, timeout=20)
        datos = r.json()
    except (httpx.HTTPError, ValueError):
        return None
    resultados = (datos or {}).get("data") or []
    if not resultados:
        return None
    mejor = resultados[0]
    atributos = mejor.get("attributes") or {}
    archivos = atributos.get("files") or []
    if not archivos:
        return None
    return {"file_id": archivos[0].get("file_id"),
            "nombre": archivos[0].get("file_name"),
            "descargas": atributos.get("download_count"),
            "idioma": "es"}


def download(sub: dict, destino_base: str) -> str | None:
    """Descarga y descomprime el .srt junto al vídeo."""
    if not sub or not sub.get("file_id"):
        return None
    token = login()
    if not token:
        return None
    try:
        r = httpx.post(f"{BASE}/download", headers={**_headers(),
                                                     "Authorization": f"Bearer {token}"},
                       json={"file_id": sub["file_id"]}, timeout=25)
        link = (r.json() or {}).get("link")
    except (httpx.HTTPError, ValueError):
        return None
    if not link:
        return None
    destino = f"{destino_base}.es.srt"
    if os.path.exists(destino):
        return destino
    try:
        r = httpx.get(link, headers={"User-Agent": UA}, timeout=40, follow_redirects=True)
        contenido = r.content
        if contenido[:2] == b"\x1f\x8b":
            contenido = gzip.decompress(contenido)
        with open(destino, "wb") as fh:
            fh.write(contenido)
    except (httpx.HTTPError, OSError):
        return None
    return destino


def fetch_for(payload: dict, video_path: str) -> str | None:
    """Busca y guarda el subtítulo del título/episodio indicado."""
    if not key_ok():
        return None
    ids = payload.get("ids") or {}
    season = payload.get("_season")
    episode = payload.get("_episode")
    sub = search(ids.get("imdb"), season, episode,
                 payload.get("title"), payload.get("year"))
    if not sub:
        return None
    base = os.path.splitext(video_path)[0]
    return download(sub, base)


def test_key(api_key: str, user: str = "", pwd: str = "") -> tuple[bool, str]:
    """Comprueba la clave con una búsqueda sencilla."""
    if not api_key:
        return False, "falta la clave"
    try:
        r = httpx.get(f"{BASE}/infos/user", headers={
            "Api-Key": api_key, "User-Agent": UA, "Accept": "application/json"}, timeout=15)
        if r.status_code == 200:
            return True, "OpenSubtitles responde"
        if r.status_code == 401:
            # la clave puede ser válida aunque no haya sesión: probamos una búsqueda
            r2 = httpx.get(f"{BASE}/subtitles", headers={
                "Api-Key": api_key, "User-Agent": UA, "Accept": "application/json"},
                params={"query": "matrix", "languages": "es"}, timeout=15)
            if r2.status_code < 400:
                return True, "clave válida (sin sesión de usuario: la descarga la necesita)"
            return False, f"clave rechazada ({r2.status_code})"
        return False, f"OpenSubtitles devolvió {r.status_code}"
    except httpx.HTTPError as exc:
        return False, f"no se pudo conectar ({type(exc).__name__})"
