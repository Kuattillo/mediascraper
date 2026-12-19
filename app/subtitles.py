"""Subtítulos desde OpenSubtitles (API REST v1)."""
from __future__ import annotations

import gzip
import json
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


def _mensaje_error(r) -> str:
    """Mensaje legible de una respuesta de error de OpenSubtitles."""
    try:
        d = r.json()
    except ValueError:
        return ""
    if not isinstance(d, dict):
        return ""
    return str(d.get("message") or d.get("error") or "").strip()


def _texto_403(msg: str) -> str:
    if "consume" in (msg or "").lower():
        return ("OpenSubtitles rechaza la clave (403 You cannot consume this service): la clave "
                "de API no es válida o ha caducado. Copia la API Key de opensubtitles.com → "
                "perfil → API Consumers (es una cadena fija, no un token de sesión)")
    return "OpenSubtitles rechaza la clave o la cuenta (403" + (f": {msg}" if msg else "") + ")"


def login_diag() -> tuple[str | None, str]:
    """Token de usuario y, si falla, el motivo real que devuelve OpenSubtitles."""
    if _token["valor"] and time.time() - _token["ts"] < 3600:
        return _token["valor"], ""
    if not key_ok():
        return None, "falta la clave de OpenSubtitles"
    user = config.get_setting("opensubtitles_user", "")
    pwd = config.get_setting("opensubtitles_pass", "")
    if not (user and pwd):
        return None, ("faltan el usuario o la contraseña de OpenSubtitles (hacen falta los dos, "
                      "además de la clave, para poder descargar)")
    try:
        r = httpx.post(f"{BASE}/login", headers=_headers(),
                       json={"username": user, "password": pwd}, timeout=20, follow_redirects=True)
    except httpx.HTTPError as exc:
        return None, f"no se pudo conectar con OpenSubtitles ({type(exc).__name__})"
    msg = _mensaje_error(r)
    try:
        token = (r.json() or {}).get("token")
    except (ValueError, AttributeError):
        token = None
    if token:
        _token.update(valor=token, ts=time.time())
        return token, ""
    if r.status_code == 403 and "consume" in msg.lower():
        return None, _texto_403(msg)
    if r.status_code == 429:
        return None, "OpenSubtitles limita los intentos (429); vuelve a probar en un minuto"
    if r.status_code in (401, 403):
        return None, ("OpenSubtitles no acepta el usuario/contraseña "
                      f"({r.status_code}{': ' + msg if msg else ''})")
    return None, f"OpenSubtitles no devolvió token ({r.status_code}{': ' + msg if msg else ''})"


def login() -> str | None:
    """Token de usuario; la descarga lo exige aunque la búsqueda no."""
    token, motivo = login_diag()
    if not token:
        _ultimo["error"] = motivo
    return token


_ultimo = {"error": ""}


def search(imdb_id: str | None, season: int | None, episode: int | None,
           title: str | None = None, year: int | None = None,
           lang: str = "es") -> dict | None:
    """Devuelve el mejor subtítulo en el idioma indicado."""
    if not key_ok():
        return None
    params = {"languages": lang, "order_by": "download_count", "order_direction": "desc"}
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
        r = httpx.get(f"{BASE}/subtitles", headers=_headers(), params=params, timeout=20,
                      follow_redirects=True)
    except httpx.HTTPError as exc:
        _ultimo["error"] = f"no se pudo consultar OpenSubtitles ({type(exc).__name__})"
        return None
    if r.status_code >= 400:
        msg = _mensaje_error(r)
        _ultimo["error"] = (_texto_403(msg) if r.status_code == 403
                            else f"OpenSubtitles devolvió {r.status_code}{': ' + msg if msg else ''}")
        return None
    try:
        datos = r.json()
    except ValueError:
        _ultimo["error"] = "respuesta inesperada de OpenSubtitles"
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
            "idioma": lang}


def download(sub: dict, destino_base: str, lang: str | None = None) -> str | None:
    """Descarga y descomprime el .srt junto al vídeo."""
    if not sub or not sub.get("file_id"):
        return None
    token = login()
    if not token:
        return None
    try:
        r = httpx.post(f"{BASE}/download", headers={**_headers(),
                                                     "Authorization": f"Bearer {token}"},
                       json={"file_id": sub["file_id"]}, timeout=25, follow_redirects=True)
    except httpx.HTTPError as exc:
        _ultimo["error"] = f"no se pudo pedir la descarga a OpenSubtitles ({type(exc).__name__})"
        return None
    msg = _mensaje_error(r)
    try:
        link = (r.json() or {}).get("link")
    except (ValueError, AttributeError):
        link = None
    if not link:
        _ultimo["error"] = (f"OpenSubtitles no dio enlace de descarga ({r.status_code}"
                            + (f": {msg}" if msg else "") + ")")
        return None
    destino = f"{destino_base}.{lang or (sub.get('idioma') or 'es')}.srt"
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


def fetch_for(payload: dict, video_path: str, lang: str = "es") -> str | None:
    """Busca y guarda el subtítulo del título/episodio indicado en ese idioma."""
    if not key_ok():
        return None
    ids = payload.get("ids") or {}
    season = payload.get("_season")
    episode = payload.get("_episode")
    sub = search(ids.get("imdb"), season, episode,
                 payload.get("title"), payload.get("year"), lang=lang)
    if not sub:
        return None
    base = os.path.splitext(video_path)[0]
    return download(sub, base, lang)


MARCAS_IDIOMA = {
    "es": (".es", ".spa", "spanish", "español", "espanol", "castellano"),
    "en": (".en", ".eng", "english", "inglés", "ingles"),
}


def _tiene_sub_es(video_path: str) -> bool:
    """¿Hay ya un subtítulo en español junto al vídeo (por nombre)?"""
    return _tiene_sub(video_path, "es")


def _tiene_sub(video_path: str, lang: str = "es") -> bool:
    """¿Hay ya un subtítulo en ese idioma junto al vídeo? Los «forced» no cuentan como completos."""
    carpeta = os.path.dirname(video_path)
    base = os.path.basename(os.path.splitext(video_path)[0]).lower()
    marcas = MARCAS_IDIOMA.get(lang, (f".{lang}", lang))
    try:
        nombres = os.listdir(carpeta)
    except OSError:
        return False
    for nombre in nombres:
        low = nombre.lower()
        if not low.endswith((".srt", ".sub", ".ass", ".ssa", ".vtt")):
            continue
        if not low.startswith(base):
            continue
        sufijo = low[len(base):]
        if "forzado" in sufijo or "forced" in sufijo:
            continue
        if any(m in sufijo for m in marcas):
            return True
    return False


def _fin(descargados: int, sin: int, revisados: int) -> dict:
    """Resultado de un lote, con el motivo real si no se descargó ninguno."""
    d = {"descargados": descargados, "sin": sin, "revisados": revisados}
    if not descargados and _ultimo["error"]:
        d["detalle"] = _ultimo["error"]
    return d


def lote(job=None, limite: int = 200, idiomas: list[str] | None = None) -> dict:
    """Descarga subtítulos en los idiomas indicados para los vídeos que no los tengan."""
    idiomas = [x for x in (idiomas or ["es"]) if x in MARCAS_IDIOMA] or ["es"]
    if not key_ok():
        return {"descargados": 0, "sin": 0, "revisados": 0, "detalle": "falta la clave de OpenSubtitles"}
    token, motivo = login_diag()
    if not token:
        return {"descargados": 0, "sin": 0, "revisados": 0, "detalle": motivo}
    _ultimo["error"] = ""
    with config.connect() as conn:
        filas = conn.execute(
            "SELECT id, path, season, episode, payload FROM files WHERE kind='video'"
            " AND media_key IS NOT NULL ORDER BY path").fetchall()
    carpetas: dict[str, list] = {}
    for r in filas:
        carpetas.setdefault(os.path.dirname(r["path"]), []).append(r)
    if job:
        job.set_total(len(carpetas))
    descargados = sin = revisados = 0
    for num, (carpeta, ficheros) in enumerate(carpetas.items()):
        if job:
            job.check()
            if num % 25 == 0:
                job.say(f"subtítulos {'/'.join(idiomas)} · {num}/{len(carpetas)} carpetas"
                        f" · {descargados} descargados")
        for r in ficheros:
            ruta = r["path"]
            try:
                payload = json.loads(r["payload"] or "{}")
            except ValueError:
                payload = {}
            payload["_season"] = r["season"]
            payload["_episode"] = r["episode"]
            for lang in idiomas:
                if _tiene_sub(ruta, lang):
                    continue
                revisados += 1
                nuevo = fetch_for(payload, ruta, lang=lang)
                if nuevo:
                    descargados += 1
                else:
                    sin += 1
                if descargados + sin >= limite:
                    return _fin(descargados, sin, revisados)
        if job:
            job.tick(1)
    return _fin(descargados, sin, revisados)


def lote_es(job=None, limite: int = 200) -> dict:
    """Descarga subtítulos en español para los vídeos que no tienen ninguno."""
    if not key_ok():
        return {"descargados": 0, "sin": 0, "revisados": 0, "detalle": "falta la clave de OpenSubtitles"}
    token, motivo = login_diag()
    if not token:
        return {"descargados": 0, "sin": 0, "revisados": 0, "detalle": motivo}
    _ultimo["error"] = ""
    with config.connect() as conn:
        filas = conn.execute(
            "SELECT id, path, season, episode, payload FROM files WHERE kind='video'"
            " AND media_key IS NOT NULL ORDER BY path").fetchall()
    # se agrupa por carpeta para hacer un solo listdir por carpeta
    carpetas: dict[str, list] = {}
    for r in filas:
        carpetas.setdefault(os.path.dirname(r["path"]), []).append(r)
    if job:
        job.set_total(len(carpetas))
    descargados = sin = revisados = 0
    for num, (carpeta, ficheros) in enumerate(carpetas.items()):
        if job:
            job.check()
            if num % 25 == 0:
                job.say(f"subtítulos es · {num}/{len(carpetas)} carpetas · {descargados} descargados")
        try:
            presentes = [n.lower() for n in os.listdir(carpeta)
                         if n.lower().endswith((".srt", ".sub", ".ass", ".ssa", ".vtt"))]
        except OSError:
            continue
        for r in ficheros:
            ruta = r["path"]
            base = os.path.basename(os.path.splitext(ruta)[0]).lower()
            marcas = (".es", ".spa", "spanish", "español", "espanol", "castellano", "forzados")
            if any(n.startswith(base) and any(m in n[len(base):] for m in marcas)
                   for n in presentes):
                continue                    # ya tiene subtítulo en español
            revisados += 1
            try:
                payload = json.loads(r["payload"] or "{}")
            except ValueError:
                payload = {}
            payload["_season"] = r["season"]
            payload["_episode"] = r["episode"]
            nuevo = fetch_for(payload, ruta)
            if nuevo:
                descargados += 1
                nombre = os.path.basename(nuevo).lower()
                presentes.append(nombre)
            else:
                sin += 1
            if descargados + sin >= limite:
                return _fin(descargados, sin, revisados)
        if job:
            job.tick(1)
    return _fin(descargados, sin, revisados)


def test_key(api_key: str, user: str = "", pwd: str = "") -> tuple[bool, str]:
    """Comprueba la clave con una búsqueda real y explica por qué falla."""
    if not api_key:
        return False, "falta la clave"
    aviso = ""
    if api_key.startswith("eyJ") and api_key.count(".") == 2:
        aviso = "Ojo: esto parece un token de sesión (JWT), no una API Key. "
    headers = {"Api-Key": api_key, "User-Agent": UA, "Accept": "application/json"}
    try:
        r = httpx.get(f"{BASE}/subtitles", headers=headers,
                      params={"languages": "es", "query": "matrix"}, timeout=20,
                      follow_redirects=True)
    except httpx.HTTPError as exc:
        return False, f"no se pudo conectar con OpenSubtitles ({type(exc).__name__})"
    msg = _mensaje_error(r)
    if r.status_code == 200:
        return True, aviso + "clave válida (OpenSubtitles responde)"
    if r.status_code == 429:
        return False, "OpenSubtitles limita los intentos (429); espera un minuto y vuelve a probar"
    if r.status_code in (401, 403):
        return False, aviso + _texto_403(msg)
    return False, f"OpenSubtitles devolvió {r.status_code}{': ' + msg if msg else ''}"
