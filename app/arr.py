"""Conexión con Radarr y Sonarr: alta de instancias, catálogo y encargos."""
from __future__ import annotations

import json
import time

import httpx

from . import config

ETIQUETA = "es"
TIMEOUT = 20.0


def _nuevo_id() -> str:
    import uuid
    return f"arr{uuid.uuid4().hex[:8]}"


def load(mask: bool = True) -> list[dict]:
    """Instancias guardadas. `mask` oculta la API Key de cara a la interfaz."""
    try:
        datos = json.loads(config.get_setting("arr_instances", "[]") or "[]")
    except ValueError:
        datos = []
    out = []
    for item in datos if isinstance(datos, list) else []:
        if not item.get("url"):
            continue
        limpio = dict(item)
        if mask:
            limpio["api_key"] = ""
            limpio["api_key_set"] = bool(item.get("api_key"))
        out.append(limpio)
    return out


def save(items: list[dict]) -> list[dict]:
    """Guarda la lista. Si una instancia llega sin clave, conserva la anterior."""
    previas = {x.get("id"): x for x in load(mask=False)}
    limpias = []
    for item in items or []:
        url = (item.get("url") or "").strip().rstrip("/")
        if not url:
            continue
        inst = {
            "id": item.get("id") or _nuevo_id(),
            "kind": "sonarr" if item.get("kind") == "sonarr" else "radarr",
            "nombre": (item.get("nombre") or item.get("kind") or "instancia").strip(),
            "url": url,
            "api_key": (item.get("api_key") or "").strip()
                       or previas.get(item.get("id"), {}).get("api_key", ""),
            "profile_id": item.get("profile_id"),
            "folder": (item.get("folder") or "").strip(),
        }
        limpias.append(inst)
    config.set_setting("arr_instances", json.dumps(limpias, ensure_ascii=False))
    return load()


def get(inst_id: str) -> dict | None:
    for inst in load(mask=False):
        if inst["id"] == inst_id:
            return inst
    return None


def _cli() -> httpx.Client:
    return httpx.Client(timeout=TIMEOUT, follow_redirects=True)


def _cab(inst: dict) -> dict:
    return {"X-Api-Key": inst.get("api_key") or "", "Accept": "application/json"}


def _get(inst: dict, ruta: str, params: dict | None = None):
    url = f"{inst['url']}/api/v3/{ruta.lstrip('/')}"
    with _cli() as cli:
        r = cli.get(url, headers=_cab(inst), params=params or {})
        if r.status_code >= 400:
            return None
        try:
            return r.json()
        except ValueError:
            return None


def _put(inst: dict, ruta: str, payload: dict):
    url = f"{inst['url']}/api/v3/{ruta.lstrip('/')}"
    with _cli() as cli:
        r = cli.put(url, headers=_cab(inst), json=payload)
        try:
            return r.status_code, r.json()
        except ValueError:
            return r.status_code, {}


def _delete(inst: dict, ruta: str, params: dict | None = None) -> int:
    url = f"{inst['url']}/api/v3/{ruta.lstrip('/')}"
    with _cli() as cli:
        r = cli.delete(url, headers=_cab(inst), params=params or {})
        return r.status_code


def cancel(inst: dict, arr_id, kind: str) -> dict:
    """Anula un encargo: saca de la cola lo descargado y borra el título del programa."""
    rama = "series" if kind == "series" else "movie"
    campo = "seriesId" if rama == "series" else "movieId"
    quitados = 0
    cola = _get(inst, "queue", {"pageSize": 200}) or {}
    for item in cola.get("records") or []:
        if str(item.get(campo)) == str(arr_id):
            if _delete(inst, f"queue/{item.get('id')}",
                       {"removeFromClient": "true", "blocklist": "false",
                        "skipRedownload": "true"}) < 400:
                quitados += 1
    estado = _delete(inst, f"{rama}/{arr_id}",
                     {"deleteFiles": "true", "addImportExclusion": "false"})
    if estado >= 400:
        return {"ok": False, "detalle": f"el programa devolvió {estado} al borrar",
                "descargas_retiradas": quitados}
    return {"ok": True, "descargas_retiradas": quitados}


def _comando(inst: dict, nombre: str, **extra) -> bool:
    estado, _ = _post(inst, "command", {"name": nombre, **extra})
    return estado < 400


def _asegurar_monitorizado(inst: dict, rama: str, item_id, seasons: list[int] | None = None,
                           monitored: bool = True) -> dict:
    """Comprueba tras el alta que quedó monitorizado y lo corrige si no.

    Si el encargo se pidió **sin** monitorizar, no se toca nada.
    """
    if not monitored:
        return {"monitored": False, "corregido": False}
    datos = _get(inst, f"{rama}/{item_id}")
    if not datos:
        return {}
    cambios: dict = {}
    if not datos.get("monitored"):
        cambios["monitored"] = True
    if rama == "series" and seasons:
        actuales = datos.get("seasons") or []
        nuevas = [{**t, "monitored": t.get("seasonNumber") in seasons} for t in actuales]
        if [(t.get("seasonNumber"), t.get("monitored")) for t in actuales] != \
           [(t.get("seasonNumber"), t.get("monitored")) for t in nuevas]:
            cambios["seasons"] = nuevas
    if not cambios:
        return {"monitored": True, "corregido": False}
    estado, _ = _put(inst, f"{rama}/{item_id}", {**datos, **cambios})
    return {"monitored": estado < 400, "corregido": estado < 400}


def _post(inst: dict, ruta: str, payload: dict):
    url = f"{inst['url']}/api/v3/{ruta.lstrip('/')}"
    with _cli() as cli:
        r = cli.post(url, headers=_cab(inst), json=payload)
        try:
            cuerpo = r.json()
        except ValueError:
            cuerpo = {}
        return r.status_code, cuerpo


def test(inst: dict) -> dict:
    """Comprueba que la URL y la clave responden."""
    datos = _get(inst, "system/status")
    if not datos:
        return {"ok": False, "detalle": "sin respuesta: revisa la URL y la API Key"}
    return {"ok": True, "app": datos.get("appName"), "version": datos.get("version"),
            "instancia": datos.get("instanceName")}


def options(inst: dict) -> dict:
    """Perfiles de calidad, carpetas raíz y etiquetas disponibles."""
    perfiles = _get(inst, "qualityprofile") or []
    carpetas = _get(inst, "rootfolder") or []
    return {
        "ok": True,
        "profiles": [{"id": p.get("id"), "name": p.get("name")} for p in perfiles],
        "folders": [c.get("path") for c in carpetas if c.get("path")],
    }


def _etiqueta_es(inst: dict) -> list[int]:
    """Devuelve el id de la etiqueta «es», creándola si hace falta."""
    actuales = _get(inst, "tag") or []
    for t in actuales:
        if (t.get("label") or "").lower() == ETIQUETA:
            return [t.get("id")]
    estado, cuerpo = _post(inst, "tag", {"label": ETIQUETA})
    if estado < 400 and cuerpo.get("id"):
        return [cuerpo["id"]]
    return []


def lookup(inst: dict, term: str) -> list[dict]:
    """Candidatos en Radarr/Sonarr para lo que se ha buscado."""
    rama = "series" if inst["kind"] == "sonarr" else "movie"
    datos = _get(inst, f"{rama}/lookup", {"term": term}) or []
    ya = existentes(inst)
    out = []
    for item in datos[:12]:
        if rama == "movie":
            tmdb = item.get("tmdbId")
            salida = {"kind": "movie", "title": item.get("title"), "year": item.get("year"),
                      "tmdb": str(tmdb) if tmdb else None,
                      "imdb": item.get("imdbId"), "overview": item.get("overview"),
                      "poster": _poster(item), "already": str(tmdb) in ya if tmdb else False,
                      "raw": item}
        else:
            tvdb = item.get("tvdbId")
            temporadas = [s.get("seasonNumber") for s in (item.get("seasons") or [])
                          if s.get("seasonNumber") is not None]
            salida = {"kind": "series", "title": item.get("title"), "year": item.get("year"),
                      "tvdb": str(tvdb) if tvdb else None,
                      "tmdb": str(item.get("tmdbId")) if item.get("tmdbId") else None,
                      "overview": item.get("overview"), "poster": _poster(item),
                      "seasons": sorted(temporadas),
                      "already": str(tvdb) in ya if tvdb else False,
                      "raw": item}
        out.append(salida)
    return out


def _poster(item: dict) -> str | None:
    for img in item.get("images") or []:
        if img.get("coverType") == "poster":
            remoto = img.get("remoteUrl")
            if remoto:
                return remoto
            if img.get("url"):
                return img["url"]
    return None


def existentes(inst: dict) -> set[str]:
    """Ids ya presentes en la instancia (descargados o en cola)."""
    rama = "series" if inst["kind"] == "sonarr" else "movie"
    campo = "tvdbId" if rama == "series" else "tmdbId"
    datos = _get(inst, rama) or []
    return {str(x.get(campo)) for x in datos if x.get(campo) is not None}


def request(inst: dict, cand: dict, seasons: list[int] | None = None,
            folder: str | None = None, profile_id=None, monitored: bool = True) -> dict:
    """Da de alta el título monitorizado y lanza la búsqueda.

    `folder` y `profile_id` permiten elegir destino en el momento del encargo;
    si no vienen, se usan los guardados en la instancia.
    """
    carpeta = (folder or inst.get("folder") or "").strip()
    perfil = profile_id or inst.get("profile_id")
    if not perfil or not carpeta:
        return {"ok": False, "detalle": "faltan perfil o carpeta en esa instancia"}
    inst = {**inst, "folder": carpeta, "profile_id": perfil}
    etiqueta = _etiqueta_es(inst)
    elegidas = set(seasons or cand.get("seasons") or [])
    todas = sorted(set(cand.get("seasons") or []) | elegidas)
    if inst["kind"] == "sonarr":
        cuerpo = {
            "title": cand.get("title"), "tvdbId": int(cand.get("tvdb") or 0),
            "qualityProfileId": int(inst["profile_id"]),
            "rootFolderPath": inst["folder"],
            "monitored": bool(monitored), "seasonFolder": True,
            "tags": etiqueta,
            # sin `monitor: none`: Sonarr lo interpreta como «no monitorizar nada»
            # e ignora las temporadas marcadas en `seasons`.
            "addOptions": {"searchForMissingEpisodes": bool(monitored)},
            "seasons": [{"seasonNumber": n, "monitored": bool(monitored) and n in elegidas}
                        for n in todas],
        }
        estado, respuesta = _post(inst, "series", cuerpo)
    else:
        cuerpo = {
            "title": cand.get("title"), "tmdbId": int(cand.get("tmdb") or 0),
            "qualityProfileId": int(inst["profile_id"]),
            "rootFolderPath": inst["folder"],
            "monitored": bool(monitored), "minimumAvailability": "released",
            "tags": etiqueta,
            "addOptions": {"searchForMovie": bool(monitored)},
        }
        estado, respuesta = _post(inst, "movie", cuerpo)
    if estado >= 400:
        detalle = ""
        if isinstance(respuesta, list) and respuesta:
            detalle = "; ".join(str(x.get("errorMessage") or x) for x in respuesta[:3])
        elif isinstance(respuesta, dict):
            detalle = str(respuesta.get("message") or respuesta)[:200]
        else:
            detalle = f"HTTP {estado}"
        return {"ok": False, "detalle": detalle, "http": estado}
    nuevo_id = respuesta.get("id")
    rama = "series" if inst["kind"] == "sonarr" else "movie"
    estado_mon = _asegurar_monitorizado(inst, rama, nuevo_id, seasons, monitored)
    # La búsqueda la lanza el propio Radarr/Sonarr con addOptions; no se repite aquí
    # para no encolar dos veces la misma descarga.
    return {"ok": True, "id": nuevo_id, "titulo": respuesta.get("title"),
            "etiqueta": ETIQUETA, "perfil": inst["profile_id"], "carpeta": inst["folder"],
            "monitorizado": estado_mon or "sin verificar",
            "temporadas": sorted(elegidas or []) or "todas"}
