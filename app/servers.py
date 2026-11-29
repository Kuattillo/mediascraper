"""Servidores multimedia (varias instancias de Plex y Jellyfin)."""
from __future__ import annotations

import json

import httpx

from . import config

TIEMPO = 8.0


def load() -> list[dict]:
    """Lista de servidores; migra la configuración antigua de una sola instancia."""
    raw = config.get_setting("servers", "")
    if raw:
        try:
            datos = json.loads(raw)
            if isinstance(datos, list):
                return [s for s in datos if s.get("url") and s.get("token")]
        except ValueError:
            pass
    # migración desde las claves sueltas
    migrados = []
    jf_url = config.get_key("jellyfin_url")
    jf_key = config.get_key("jellyfin")
    if jf_url and jf_key:
        migrados.append({"type": "jellyfin", "name": "Jellyfin", "url": jf_url, "token": jf_key})
    px_url = config.get_key("plex_url")
    px_key = config.get_key("plex")
    if px_url and px_key:
        migrados.append({"type": "plex", "name": "Plex", "url": px_url, "token": px_key})
    if migrados:
        save(migrados)
    return migrados


def save(servers: list[dict]) -> None:
    limpio = []
    for s in servers:
        if not (s.get("url") and s.get("token")):
            continue
        limpio.append({
            "type": "plex" if s.get("type") == "plex" else "jellyfin",
            "name": (s.get("name") or s.get("type") or "").strip()[:40],
            "url": s["url"].strip().rstrip("/"),
            "token": s["token"].strip(),
        })
    config.set_setting("servers", json.dumps(limpio, ensure_ascii=False))


def masked() -> list[dict]:
    """Para la interfaz: token oculto salvo los últimos 4 caracteres."""
    salida = []
    for s in load():
        token = s["token"]
        salida.append({**s, "token": "•" * max(0, len(token) - 4) + token[-4:],
                       "token_guardado": True})
    return salida


def _cabeceras(tipo: str, token: str) -> list[dict]:
    if tipo == "plex":
        return [{"X-Plex-Token": token, "Accept": "application/json"}]
    # Jellyfin acepta las dos formas; probamos ambas antes de rendirnos
    return [{"X-Emby-Token": token},
            {"Authorization": f'MediaBrowser Token="{token}"'}]


def test(server: dict) -> tuple[bool, str]:
    """Comprueba un servidor concreto y devuelve (ok, detalle) con la URL real usada."""
    tipo = "plex" if server.get("type") == "plex" else "jellyfin"
    url = (server.get("url") or "").strip().rstrip("/")
    token = (server.get("token") or "").strip()
    if not url or not token:
        return False, "faltan la URL o el token"
    if tipo == "plex":
        ruta = f"{url}/library/sections"
    else:
        ruta = f"{url}/System/Info"
    ultimo = ""
    for cabecera in _cabeceras(tipo, token):
        try:
            # sin seguir redirecciones: si el servidor nos manda a otro puerto, queremos verlo
            with httpx.Client(timeout=TIEMPO, follow_redirects=False) as cli:
                r = cli.get(ruta, headers=cabecera)
        except httpx.HTTPError as exc:
            return False, f"no se pudo conectar a {url} ({type(exc).__name__})"
        if r.status_code < 300:
            return True, f"{tipo.capitalize()} responde en {url}"
        if r.status_code in (301, 302, 307, 308):
            destino = r.headers.get("location", "?")
            return False, f"{url} redirige a {destino}; usa esa dirección exacta"
        ultimo = f"{tipo.capitalize()} devolvió {r.status_code} en {url}"
        if r.status_code != 401:
            break
    return False, ultimo + (" — token rechazado" if "401" in ultimo else "")


def _refrescar(server: dict) -> bool:
    tipo = server["type"]
    url, token = server["url"], server["token"]
    try:
        with httpx.Client(timeout=TIEMPO, follow_redirects=True) as cli:
            if tipo == "jellyfin":
                r = cli.post(f"{url}/Library/Refresh",
                             headers={"X-Emby-Token": token})
                return r.status_code < 400
            cab = {"X-Plex-Token": token, "Accept": "application/json"}
            r = cli.get(f"{url}/library/sections", headers=cab)
            secciones = ((r.json().get("MediaContainer") or {}).get("Directory") or [])
            ok = False
            for seccion in secciones:
                rr = cli.get(f"{url}/library/sections/{seccion.get('key')}/refresh",
                             headers=cab)
                ok = ok or rr.status_code < 400
            return ok
    except (httpx.HTTPError, ValueError):
        return False


def notify_all() -> dict:
    """Refresca todas las instancias configuradas."""
    resultado = {}
    for s in load():
        etiqueta = s.get("name") or s["type"]
        resultado[etiqueta] = _refrescar(s)
    return resultado
