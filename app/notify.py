"""Aviso a Plex y Jellyfin para que refresquen sus bibliotecas tras scrapear."""
from __future__ import annotations

import httpx

from . import config

TIEMPO = 8.0


def _get(url: str, params: dict | None = None, headers: dict | None = None) -> bool:
    try:
        r = httpx.get(url, params=params, headers=headers, timeout=TIEMPO)
        return r.status_code < 400
    except httpx.HTTPError:
        return False


def jellyfin() -> bool:
    url = config.get_key("jellyfin_url").rstrip("/")
    token = config.get_key("jellyfin")
    if not url or not token:
        return False
    return _get(f"{url}/Library/Refresh", headers={"X-Emby-Token": token})


def plex() -> bool:
    url = (config.get_key("plex_url") or "").rstrip("/")
    token = config.get_key("plex")
    if not url or not token:
        return False
    ok_any = False
    try:
        r = httpx.get(f"{url}/library/sections",
                      params={"X-Plex-Token": token, "Accept": "application/json"},
                      timeout=TIEMPO)
        secciones = ((r.json().get("MediaContainer") or {}).get("Directory") or [])
    except (httpx.HTTPError, ValueError):
        return False
    for seccion in secciones:
        key = seccion.get("key")
        if key and _get(f"{url}/library/sections/{key}/refresh",
                        params={"X-Plex-Token": token}):
            ok_any = True
    return ok_any


def notify() -> dict:
    """Devuelve qué servidores se han refrescado."""
    return {"jellyfin": jellyfin(), "plex": plex()}
