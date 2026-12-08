"""Servidores multimedia (varias instancias de Plex y Jellyfin)."""
from __future__ import annotations

import json

import httpx

from . import config

TIEMPO = 8.0


TIPOS = ("plex", "jellyfin", "emby", "infuse")


def normalizar_url(url: str) -> str:
    """Acepta http/https, puerto y subcarpeta de proxy inverso."""
    url = (url or "").strip().rstrip("/")
    if not url:
        return ""
    if "://" not in url:
        url = "http://" + url
    for cola in ("/web/index.html", "/web", "/index.html"):
        if url.lower().endswith(cola):
            url = url[: -len(cola)]
    return url.rstrip("/")


def _necesita_token(tipo: str) -> bool:
    return tipo in ("plex", "jellyfin", "emby")


def _es_emby(tipo: str) -> bool:
    """Emby comparte API con Jellyfin; solo cambia la etiqueta."""
    return tipo in ("jellyfin", "emby")


def load() -> list[dict]:
    """Lista de servidores; migra la configuración antigua de una sola instancia."""
    raw = config.get_setting("servers", "")
    if raw:
        try:
            datos = json.loads(raw)
            if isinstance(datos, list):
                return [s for s in datos
                        if s.get("url") and (s.get("token") or s.get("type") == "infuse")]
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
        tipo = s.get("type") if s.get("type") in TIPOS else "jellyfin"
        limpio.append({
            "type": tipo,
            "name": (s.get("name") or tipo).strip()[:40],
            "url": normalizar_url(s["url"]),
            "token": (s.get("token") or "").strip(),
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
    # Jellyfin 12 y Emby solo aceptan la forma moderna; la antigua se deja como respaldo
    return [{"Authorization": f'MediaBrowser Token="{token}"'},
            {"X-Emby-Token": token}]


def test(server: dict) -> tuple[bool, str]:
    """Comprueba un servidor concreto y devuelve (ok, detalle) con la URL real usada."""
    tipo = server.get("type") if server.get("type") in TIPOS else "jellyfin"
    url = normalizar_url(server.get("url") or "")
    token = (server.get("token") or "").strip()
    if not url or (_necesita_token(tipo) and not token):
        return False, "faltan la URL o el token"
    if tipo == "infuse":
        # Infuse no tiene API: basta con que la dirección responda (o pida credenciales)
        try:
            with httpx.Client(timeout=TIEMPO, follow_redirects=True,
                              headers={"User-Agent": "Mediascraper/1.0"}) as cli:
                r = cli.get(url)
        except httpx.HTTPError as exc:
            return False, f"no se pudo conectar a {url} ({type(exc).__name__})"
        if r.status_code < 500:
            return True, (f"Infuse/WebDAV responde en {url} (HTTP {r.status_code}). "
                          "Recuerda: Infuse no expone API de refresco; actualiza su "
                          "biblioteca al abrir o al deslizar para refrescar.")
        return False, f"la dirección devolvió {r.status_code}"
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
    if tipo == "infuse":
        # se refrescan Plex/Jellyfin, que es de donde Infuse lee; luego él sincroniza
        otros = [s for s in load() if s.get("type") in ("plex", "jellyfin")]
        return all(_refrescar(s) for s in otros) if otros else False
    url, token = normalizar_url(server["url"]), server["token"]
    try:
        with httpx.Client(timeout=TIEMPO, follow_redirects=True) as cli:
            if _es_emby(tipo):
                for cabecera in _cabeceras(tipo, token):
                    r = cli.post(f"{url}/Library/Refresh", headers=cabecera)
                    if r.status_code < 400:
                        return True
                return False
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
