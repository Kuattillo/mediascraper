"""Extras: guarda de espacio, avisos, descargas atoradas, calidad, sagas,
importaciones bloqueadas, faltantes en los servidores y copias."""
from __future__ import annotations

import json
import os
import re
import sqlite3
import time

import httpx

from . import arr, backup, config, jobs, parse, servers

RES = ("2160p", "1080p", "720p", "480p")
RE_EP = re.compile(r"(?<![0-9a-z])S(\d{1,2})\s*E(\d{1,3})", re.I)
RE_TEMP = re.compile(r"(?<![0-9a-z])(?:S|T|Season\s*|Temporada\s*)(\d{1,2})(?![0-9])", re.I)
RE_AÑO = re.compile(r"\((\d{4})\)")


def _s(key: str, default: str = "") -> str:
    try:
        valor = config.get_setting(key, default)
    except Exception:  # noqa: BLE001
        valor = default
    return default if valor is None else str(valor)


def _op(accion: str, src: str, dst: str, estado: str, detalle: str = "") -> None:
    with config.connect(busy=4000) as conn:
        conn.execute("INSERT INTO ops(ts, action, src, dst, status, detail) VALUES (?,?,?,?,?,?)",
                     (time.time(), accion, src[:300], dst[:300], estado, detalle[:600]))
        conn.commit()


# ------------------------------------------------------------------ discos
def usos() -> list[dict]:
    """Ocupación por montaje: agrupa las bibliotecas que comparten el mismo disco."""
    por: dict = {}
    for lib in config.libraries():
        ruta = lib.get("path") or ""
        if not ruta or not os.path.isdir(ruta):
            continue
        try:
            st = os.stat(ruta)
            uso = __import__("shutil").disk_usage(ruta)
        except OSError:
            continue
        partes = ruta.rstrip("/").split("/")
        nombre = "/".join(partes[:3]) or ruta
        d = por.setdefault(st.st_dev, {"ruta": nombre, "libre": uso.free, "total": uso.total,
                                       "bibliotecas": []})
        if (lib.get("label") or ruta) not in d["bibliotecas"]:
            d["bibliotecas"].append(lib.get("label") or ruta)
    salida = []
    for d in por.values():
        d["libre_pct"] = round(d["libre"] * 100 / d["total"], 1) if d["total"] else None
        d["libre_gb"] = round(d["libre"] / 1073741824, 1)
        d["total_gb"] = round(d["total"] / 1073741824, 0)
        salida.append(d)
    salida.sort(key=lambda x: x["libre_pct"] if x["libre_pct"] is not None else 100)
    return salida


def _qb_destino() -> tuple[str, str, str]:
    """Dónde está qBittorrent: primero en Ajustes; si no, se pregunta a Radarr/Sonarr por su cliente."""
    url = _s("qb_url").strip().rstrip("/")
    if url:
        return url, _s("qb_user"), _s("qb_pass")
    for inst in arr.load(mask=False):
        try:
            clientes = arr._get(inst, "downloadclient") or []
        except Exception:  # noqa: BLE001
            continue
        for c in clientes:
            if "qbittorrent" not in (c.get("implementation") or "").lower():
                continue
            campos = {x.get("name"): x.get("value") for x in (c.get("fields") or [])}
            host = str(campos.get("host") or "").strip()
            puerto = campos.get("port")
            if not host or not puerto:
                continue
            esquema = "https" if campos.get("useSsl") else "http"
            base = str(campos.get("urlBase") or "").strip().strip("/")
            return (f"{esquema}://{host}:{puerto}" + (f"/{base}" if base else ""),
                    str(campos.get("username") or ""), str(campos.get("password") or ""))
    return "", "", ""


def qb_configurado() -> bool:
    return bool(_qb_destino()[0])


def _qb(accion: str) -> dict:
    """Pausa o reanuda TODAS las descargas en qBittorrent («stop» / «start»)."""
    url, usuario, clave = _qb_destino()
    if not url:
        return {"ok": False, "detalle": "no se encontró qBittorrent (Ajustes ni Radarr/Sonarr)"}
    try:
        with httpx.Client(timeout=15, follow_redirects=True) as cli:
            if usuario or clave:
                r = cli.post(f"{url}/api/v2/auth/login",
                             data={"username": usuario, "password": clave})
                if r.status_code >= 400 or "Ok." not in r.text:
                    return {"ok": False, "detalle": f"login rechazado (HTTP {r.status_code})"}
            r = cli.post(f"{url}/api/v2/torrents/{accion}", data={"hashes": "all"})
            if r.status_code == 404 and accion in ("stop", "start"):
                # versiones antiguas: stopAll / startAll
                r = cli.post(f"{url}/api/v2/torrents/{accion}All")
            return {"ok": r.status_code < 400, "detalle": f"HTTP {r.status_code} en {url}"}
    except httpx.HTTPError as exc:
        return {"ok": False, "detalle": str(exc)[:120]}


def guarda_espacio() -> dict:
    """Pausa qBittorrent si un disco baja del umbral y lo reanuda al recuperarse."""
    if _s("guard_enabled", "0") != "1":
        return {"ok": True, "activo": False, "usos": usos()}
    umbral = float(_s("guard_pct", "3") or 3)
    reanudar = float(_s("guard_resume_pct", "6") or 6)
    lista = usos()
    bajos = [x for x in lista if x["libre_pct"] is not None and x["libre_pct"] < umbral]
    pausado = _s("guard_paused", "0") == "1"
    if bajos and not pausado:
        res = _qb("stop")
        if res.get("ok"):
            config.set_setting("guard_paused", "1")
        detalle = ", ".join(f"{x['ruta']} {x['libre_pct']}%" for x in bajos)
        jobs.enviar_apprise(
            "MediaScraper · descargas en pausa",
            f"Poco espacio: {detalle}. " + ("Descargas pausadas en qBittorrent." if res.get("ok")
                                             else f"No se pudo pausar: {res.get('detalle')}"),
            "warning")
        _op("guarda de espacio", detalle, "descargas pausadas" if res.get("ok") else "sin pausar",
            "ok" if res.get("ok") else "error", json.dumps(res, ensure_ascii=False))
        return {"ok": True, "activo": True, "pausado": bool(res.get("ok")), "bajos": bajos,
                "usos": lista, "resultado": res}
    if not bajos and pausado:
        minimo = min((x["libre_pct"] for x in lista if x["libre_pct"] is not None), default=100)
        if minimo >= reanudar:
            res = _qb("start")
            if res.get("ok"):
                config.set_setting("guard_paused", "0")
                jobs.enviar_apprise("MediaScraper · descargas reanudadas",
                                    f"Espacio recuperado ({minimo}% libre).", "info")
                _op("guarda de espacio", "espacio recuperado", "descargas reanudadas", "ok",
                    json.dumps(res, ensure_ascii=False))
            return {"ok": True, "activo": True, "reanudado": bool(res.get("ok")),
                    "usos": lista, "resultado": res}
    return {"ok": True, "activo": True, "pausado": pausado, "bajos": bajos, "usos": lista}


def aviso_disco() -> dict:
    """Avisa por Apprise una vez al día si un disco supera el % de ocupación."""
    pct = float(_s("disk_alert_pct", "0") or 0)
    if pct <= 0:
        return {"ok": True, "activo": False}
    lista = usos()
    llenos = [x for x in lista if x["libre_pct"] is not None and (100 - x["libre_pct"]) >= pct]
    if not llenos:
        return {"ok": True, "llenos": []}
    hoy = time.strftime("%Y-%m-%d")
    if _s("disk_alert_last", "") == hoy:
        return {"ok": True, "llenos": llenos, "avisado": False}
    config.set_setting("disk_alert_last", hoy)
    texto = "\n".join(f"{x['ruta']}: {round(100 - x['libre_pct'], 1)}% ocupado, {x['libre_gb']} GB libres"
                      for x in llenos)
    jobs.enviar_apprise("MediaScraper · poco espacio", texto, "warning")
    return {"ok": True, "llenos": llenos, "avisado": True}


# -------------------------------------------------------- descargas atoradas
def atoradas(alertar: bool = True) -> dict:
    """Descargas en marcha que no bajan en los últimos minutos."""
    minutos = float(_s("stall_min", "30") or 30)
    try:
        prev = json.loads(_s("stall_prev", "{}") or "{}")
    except ValueError:
        prev = {}
    ahora = time.time()
    nuevas: dict = {}
    salida: list[dict] = []
    for inst in arr.load(mask=False):
        try:
            cola = arr._resumen_cola(inst)
        except Exception:  # noqa: BLE001
            continue
        for g in cola["grupos"]:
            if g.get("estado") != "descargando" or not g.get("resta"):
                continue
            clave = f"{inst['id']}:{g.get('clave') or g.get('titulo')}"
            antes = prev.get(clave)
            if antes and int(antes[0]) == int(g["resta"]):
                desde = float(antes[1])
                if ahora - desde >= minutos * 60:
                    salida.append({"clave": clave, "titulo": g.get("titulo"),
                                   "instancia": inst["nombre"], "resta_gb": round(g["resta"] / 1e9, 2),
                                   "minutos": int((ahora - desde) / 60),
                                   "enlace": g.get("enlace")})
                nuevas[clave] = [g["resta"], desde]
                continue
            nuevas[clave] = [g["resta"], ahora]
    config.set_setting("stall_prev", json.dumps(nuevas))
    if salida and alertar:
        try:
            alertadas = set(json.loads(_s("stall_alertadas", "[]") or "[]"))
        except ValueError:
            alertadas = set()
        nuevas_alertas = [x for x in salida if x["clave"] not in alertadas]
        if nuevas_alertas:
            jobs.enviar_apprise(
                "MediaScraper · descargas atoradas",
                "\n".join(f"{x['titulo']} · {x['instancia']} · {x['minutos']} min sin progreso"
                          for x in nuevas_alertas[:10]), "warning")
            alertadas |= {x["clave"] for x in nuevas_alertas}
            config.set_setting("stall_alertadas", json.dumps(sorted(alertadas)))
    return {"ok": True, "atoradas": salida, "vigiladas": len(nuevas)}


# ---------------------------------------------------------------- calidad
def _resolucion(nombre: str) -> str:
    low = (nombre or "").lower()
    return next((x for x in RES if x in low), "otra")


def calidad() -> dict:
    """Resolución de cada título según el nombre de sus ficheros."""
    with config.connect(busy=3000) as conn:
        filas = conn.execute(
            "SELECT media_key, title, year, size, name FROM files WHERE kind='video'"
            " AND media_key IS NOT NULL"
            " AND status NOT IN ('new','ignored','missing','unmatched','error')").fetchall()
    grupos: dict = {}
    for r in filas:
        g = grupos.setdefault(r["media_key"], {
            "media_key": r["media_key"], "title": r["title"], "year": r["year"],
            "tipo": (r["media_key"] or "").split(":", 1)[0],
            "ficheros": 0, "bytes": 0, "res": {}})
        g["ficheros"] += 1
        g["bytes"] += r["size"] or 0
        res = _resolucion(r["name"])
        g["res"][res] = g["res"].get(res, 0) + 1
    recuento: dict = {}
    baja = []
    for g in grupos.values():
        g["gb"] = round(g["bytes"] / 1073741824, 2)
        mejor = next((x for x in RES if g["res"].get(x)), "otra")
        g["mejor"] = mejor
        recuento[mejor] = recuento.get(mejor, 0) + 1
        if mejor in ("480p", "720p"):
            baja.append(g)
    baja.sort(key=lambda x: (-x["bytes"], x["title"] or ""))
    return {"ok": True, "titulos": len(grupos), "por_resolucion": recuento,
            "sin_dato": recuento.get("otra", 0), "mejorables": len(baja), "baja": baja[:400]}


def pedir_mejora(claves: list[str], inst_id: str | None = None) -> dict:
    """Monitoriza en Radarr las películas en baja calidad y lanza la búsqueda de mejora."""
    hechas, errores = [], []
    candidatas = [arr.get(inst_id)] if inst_id else [i for i in arr.load(mask=False) if i["kind"] == "radarr"]
    candidatas = [i for i in candidatas if i]
    if not candidatas:
        return {"ok": False, "detalle": "no hay instancias de Radarr"}
    inst = candidatas[0]
    for clave in claves:
        if not clave.startswith("movie:tmdb-"):
            errores.append(f"{clave}: solo películas con id TMDB")
            continue
        tmdb = clave.split("tmdb-", 1)[1]
        datos = arr._get(inst, "movie", {"tmdbId": tmdb}) or []
        if not datos:
            errores.append(f"{clave}: no está en {inst['nombre']}")
            continue
        pel = datos[0]
        if not pel.get("monitored"):
            pel["monitored"] = True
            estado, _ = arr._put(inst, f"movie/{pel['id']}", pel)
            if estado >= 400:
                errores.append(f"{pel.get('title')}: no se pudo monitorizar (HTTP {estado})")
                continue
        arr._post(inst, "command", {"name": "MoviesSearch", "movieIds": [pel["id"]]})
        hechas.append(pel.get("title"))
    if hechas:
        _op("mejora de calidad", ", ".join(hechas[:20]), inst["nombre"],
            "ok" if not errores else "parcial", json.dumps(errores[:10], ensure_ascii=False))
    return {"ok": bool(hechas), "pedidas": hechas, "errores": errores}


# ---------------------------------------------------------------- sagas
def _asegurar_tabla() -> None:
    with config.connect(busy=4000) as conn:
        conn.execute(
            "CREATE TABLE IF NOT EXISTS colecciones(id INTEGER PRIMARY KEY, nombre TEXT,"
            " poster TEXT, partes TEXT, ts REAL)")
        conn.commit()


def _normal(t: str) -> str:
    return re.sub(r"[^a-z0-9]", "", parse.title_key(t or "").replace(" ", ""))


def _proveedor():
    from .providers import Providers
    return Providers()


def sagas(job=None) -> dict:
    """Resuelve en TMDB la colección de cada película de la biblioteca y guarda sus entregas."""
    from .providers import TMDB
    _asegurar_tabla()
    prov = _proveedor()
    if not prov.tmdb_key:
        return {"ok": False, "detalle": "falta la clave de TMDB"}
    with config.connect(busy=3000) as conn:
        filas = conn.execute(
            "SELECT media_key, MAX(payload) AS payload FROM files WHERE kind='video'"
            " AND media_key LIKE 'movie:%' AND payload IS NOT NULL"
            " AND status NOT IN ('new','ignored','missing','unmatched','error')"
            " GROUP BY media_key").fetchall()
    nombres: dict[str, str] = {}
    for r in filas:
        try:
            col = (json.loads(r["payload"] or "{}") or {}).get("collection")
        except ValueError:
            col = None
        if col and col not in nombres:
            nombres[col] = ""
    if job:
        job.set_total(len(nombres))
    encontradas = 0
    with config.connect(busy=4000) as conn:
        for nombre, _ in nombres.items():
            if job:
                job.check()
            bus = prov._get(f"{TMDB}/search/collection",
                            params={"api_key": prov.tmdb_key, "query": nombre,
                                    "language": config.LANG}) or {}
            res = (bus.get("results") or [])
            if not res:
                continue
            # la más parecida por nombre
            res.sort(key=lambda x: (x.get("name") or "").lower() != nombre.lower())
            cid = res[0].get("id")
            det = prov._get(f"{TMDB}/collection/{cid}",
                            params={"api_key": prov.tmdb_key, "language": config.LANG}) or {}
            partes = [{"tmdb": p.get("id"), "title": p.get("title"),
                       "year": (p.get("release_date") or "")[:4] or None,
                       "poster": (f"https://image.tmdb.org/t/p/w342{p['poster_path']}"
                                  if p.get("poster_path") else None)}
                      for p in det.get("parts") or []]
            conn.execute("INSERT OR REPLACE INTO colecciones(id, nombre, poster, partes, ts)"
                         " VALUES (?,?,?,?,?)",
                         (cid, det.get("name") or nombre,
                          f"https://image.tmdb.org/t/p/w342{det['poster_path']}"
                          if det.get("poster_path") else None,
                          json.dumps(partes, ensure_ascii=False), time.time()))
            encontradas += 1
            if job:
                job.tick(1, message=nombre)
        conn.commit()
    return {"ok": True, "colecciones": encontradas, "nombres": len(nombres)}


def sagas_resumen(limite: int = 120) -> dict:
    """Sagas de la biblioteca a las que les falta alguna entrega."""
    _asegurar_tabla()
    with config.connect(busy=3000) as conn:
        tengo = {r["media_key"].split("tmdb-", 1)[1]
                 for r in conn.execute(
                     "SELECT DISTINCT media_key FROM files WHERE media_key LIKE 'movie:tmdb-%'"
                     " AND status NOT IN ('new','ignored','missing','unmatched','error')")}
        cols = [dict(r) for r in conn.execute("SELECT * FROM colecciones ORDER BY nombre")]
    salida = []
    for c in cols:
        try:
            partes = json.loads(c["partes"] or "[]")
        except ValueError:
            partes = []
        if len(partes) < 2:
            continue
        tengo_aqui = [p for p in partes if str(p.get("tmdb")) in tengo]
        if not tengo_aqui or len(tengo_aqui) == len(partes):
            continue
        faltan = [p for p in partes if str(p.get("tmdb")) not in tengo]
        salida.append({"id": c["id"], "nombre": c["nombre"], "poster": c["poster"],
                       "total": len(partes), "tengo": len(tengo_aqui), "faltan": faltan,
                       "presentes": [p.get("title") for p in tengo_aqui]})
    salida.sort(key=lambda x: (-len(x["faltan"]), x["nombre"] or ""))
    return {"ok": True, "colecciones": len(cols), "incompletas": len(salida),
            "items": salida[:limite]}


def pedir_saga(inst_id: str | None, tmdb_ids: list) -> dict:
    """Pide a Radarr las entregas que faltan de una saga, una a una por su id TMDB."""
    inst = arr.get(inst_id) if inst_id else None
    if not inst or inst["kind"] != "radarr":
        inst = next((i for i in arr.load(mask=False) if i["kind"] == "radarr"), None)
    if not inst:
        return {"ok": False, "detalle": "no hay instancias de Radarr"}
    try:
        opciones = arr.options(inst)
    except Exception:  # noqa: BLE001
        opciones = {}
    carpeta = inst.get("folder") or (opciones.get("folders") or [None])[0]
    perfil = inst.get("profile_id") or (opciones.get("profiles") or [None])[0]
    hechas, errores = [], []
    for tmdb in tmdb_ids:
        m = arr._get(inst, "movie", {"tmdbId": str(tmdb)}) or []
        if m:
            errores.append(f"tmdb-{tmdb}: ya está en {inst['nombre']}")
            continue
        bus = arr._get(inst, "movie/lookup", {"term": f"tmdb:{tmdb}"}) or []
        if not bus:
            errores.append(f"tmdb-{tmdb}: Radarr no lo encuentra")
            continue
        cand = bus[0]
        res = arr.request(inst, {"title": cand.get("title"), "year": cand.get("year"),
                                 "tmdb": cand.get("tmdbId"), "seasons": []},
                          folder=carpeta, profile_id=perfil, monitored=True)
        if res.get("ok"):
            hechas.append(cand.get("title"))
        else:
            errores.append(f"{cand.get('title')}: {res.get('detalle')}")
    if hechas:
        _op("peticion saga", ", ".join(hechas[:15]), inst["nombre"], "ok" if not errores else "parcial",
            json.dumps(errores[:8], ensure_ascii=False))
    return {"ok": bool(hechas), "pedidas": hechas, "errores": errores}


def pedir_catalogo(inst_id: str | None, items: list[dict]) -> dict:
    """Pide títulos a Radarr o Sonarr por id TMDB: items [{"kind": "movie"|"series", "tmdb": ...}]."""
    hechas, errores = [], []
    for it in items or []:
        kind = "series" if it.get("kind") == "series" else "movie"
        tmdb = str(it.get("tmdb") or "").strip()
        if not tmdb:
            continue
        rama = "series" if kind == "series" else "movie"
        inst = arr.get(inst_id) if inst_id else None
        if not inst or inst["kind"] != ("sonarr" if kind == "series" else "radarr"):
            inst = next((i for i in arr.load(mask=False)
                         if i["kind"] == ("sonarr" if kind == "series" else "radarr")), None)
        if not inst:
            errores.append(f"no hay {'Sonarr' if kind == 'series' else 'Radarr'} configurado")
            continue
        bus = arr._get(inst, f"{rama}/lookup", {"term": f"tmdb:{tmdb}"}) or []
        if not bus:
            errores.append(f"tmdb-{tmdb}: no aparece en la búsqueda")
            continue
        cand = bus[0]
        if cand.get("id"):
            errores.append(f"{cand.get('title')}: ya está en {inst['nombre']}")
            continue
        try:
            opciones = arr.options(inst)
        except Exception:  # noqa: BLE001
            opciones = {}
        carpetas = opciones.get("folders") or []
        perfiles = opciones.get("profiles") or []
        carpeta = inst.get("folder") or (carpetas[0] if carpetas else "")
        perfil = inst.get("profile_id") or (perfiles[0].get("id") if perfiles else None)
        temporadas = None
        if kind == "series":
            temporadas = [int(x.get("seasonNumber")) for x in (cand.get("seasons") or [])
                          if x.get("seasonNumber") is not None] or None
        res = arr.request(inst, {"title": cand.get("title"), "year": cand.get("year"),
                                 "tmdb": tmdb, "tvdb": cand.get("tvdbId"),
                                 "seasons": temporadas or []},
                          seasons=temporadas, folder=carpeta, profile_id=perfil, monitored=True)
        if res.get("ok"):
            hechas.append(cand.get("title"))
        else:
            errores.append(f"{cand.get('title')}: {res.get('detalle')}")
    if hechas:
        _op("peticion", ", ".join(str(h) for h in hechas[:15]), "desde recomendaciones/sagas",
            "ok" if not errores else "parcial", json.dumps(errores[:8], ensure_ascii=False))
    return {"ok": bool(hechas), "pedidas": hechas, "errores": errores}


# -------------------------------------------------- importaciones bloqueadas
def _alnum(texto: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (texto or "").lower())


def _titulo_del_paquete(nombre: str) -> tuple[str, int | None]:
    """Saca el título y el año de un nombre de descarga: corta antes de «(año)» o «Sxx»."""
    base = nombre
    m = RE_AÑO.search(base)
    if m:
        return base[:m.start()].strip(" -_."), int(m.group(1))
    m = RE_TEMP.search(base)
    if m:
        return base[:m.start()].strip(" -_."), None
    return base.strip(" -_."), None


def _buscar_titulo(titulos: list[dict], nombre: str) -> dict | None:
    limpio, año = _titulo_del_paquete(nombre)
    aguja = _alnum(limpio)
    if not aguja:
        return None
    for t in titulos:
        if _alnum(t.get("title")) == aguja and (not año or not t.get("year") or int(t["year"]) == año):
            return t
    # segunda pasada sin exigir año
    for t in titulos:
        if _alnum(t.get("title")) == aguja:
            return t
    for t in titulos:
        clave = _alnum(t.get("title"))
        if len(clave) > 7 and (aguja.startswith(clave) or clave.startswith(aguja)):
            return t
    return None


def _titulo_de_bd(nombre: str) -> dict | None:
    """Título identificado por MediaScraper con ese nombre (con el año del paquete)."""
    limpio, año = _titulo_del_paquete(nombre)
    if not limpio:
        return None
    with config.connect(busy=3000) as conn:
        filas = conn.execute(
            "SELECT payload FROM files WHERE kind='video' AND payload IS NOT NULL"
            " AND LOWER(title)=LOWER(?) LIMIT 5", (limpio,)).fetchall()
    for r in filas:
        try:
            p = json.loads(r["payload"] or "{}")
        except ValueError:
            continue
        if año and p.get("year") and abs(int(p["year"]) - año) > 1:
            continue
        if p.get("ids"):
            return p
    return None


def _compatible(t: dict, payload: dict) -> bool:
    ids = payload.get("ids") or {}
    for campo, clave in (("tvdbId", "tvdb"), ("tmdbId", "tmdb"), ("imdbId", "imdb")):
        if ids.get(clave) and t.get(campo) and str(t[campo]) == str(ids[clave]):
            return True
    return False


def _titulo_en_tmdb(nombre: str, kind: str) -> dict | None:
    """Busca el título del paquete en TMDB y devuelve sus ids (traduce títulos)."""
    try:
        from .providers import Providers
    except Exception:  # noqa: BLE001
        return None
    prov = Providers()
    if not prov.tmdb_key:
        return None
    limpio, año = _titulo_del_paquete(nombre)
    if not limpio:
        return None
    try:
        res = (prov.tmdb_search_tv if kind == "sonarr" else prov.tmdb_search_movie)(limpio, año)
    except Exception:  # noqa: BLE001
        return None
    if not res or not res.ids:
        return None
    return {"ids": res.ids}


def _episodios(inst: dict, serie_id, temporada: int) -> dict[int, dict]:
    datos = arr._get(inst, "episode", {"seriesId": serie_id, "seasonNumber": temporada,
                                       "includeEpisodeFile": "false"}) or []
    return {e.get("episodeNumber"): e for e in datos if e.get("episodeNumber") is not None}


def bloqueados(job=None) -> list[dict]:
    """Cada importación atorada con el título y los episodios que le corresponden."""
    salida: list[dict] = []
    for inst in arr.load(mask=False):
        rama = "series" if inst["kind"] == "sonarr" else "movie"
        datos = arr._get(inst, "queue", {"pageSize": 200, "includeUnknownSeriesItems": "true",
                                         "includeUnknownMovieItems": "true"}) or {}
        recs = [r for r in (datos.get("records") or [])
                if (r.get("trackedDownloadState") or "") in
                ("importBlocked", "importPending", "importFailed")]
        if not recs:
            continue
        try:
            titulos = arr._get(inst, rama) or []
        except Exception:  # noqa: BLE001
            titulos = []
        for r in recs:
            if job:
                job.check()
            if r.get("series"):
                obj = r["series"]
            elif r.get("movie"):
                obj = r["movie"]
            else:
                obj = _buscar_titulo(titulos, r.get("title") or "")
            if not obj:
                # traducción del título: MediaScraper ya identificó ese nombre, usar sus ids
                pista = _titulo_de_bd(r.get("title") or "") or _titulo_en_tmdb(
                    r.get("title") or "", inst["kind"])
                if pista:
                    obj = next((t for t in titulos if _compatible(t, pista)), None)
            motivo = " · ".join(x for x in [r.get("errorMessage") or ""] + [
                m for sm in (r.get("statusMessages") or []) for m in (sm.get("messages") or [])] if x)
            item = {
                "instancia": inst["id"], "nombre": inst["nombre"], "kind": inst["kind"],
                "clave": r.get("downloadId") or str(r.get("id")),
                "titulo": (r.get("title") or "")[:160],
                "output": r.get("outputPath"), "motivo": motivo[:260],
                "arr_id": (obj or {}).get("id"), "arr_titulo": (obj or {}).get("title"),
                "year": (obj or {}).get("year"),
                "archivos": [], "ok": bool(obj), "aviso": None,
            }
            if not obj:
                item["aviso"] = "no tiene un título equivalente en la instancia"
                salida.append(item)
                continue
            try:
                mi = arr._get(inst, "manualimport", {
                    "folder": r.get("outputPath") or "", "filterExistingFiles": "false",
                    "importMode": "move"}) or []
            except Exception as exc:  # noqa: BLE001
                mi = []
                item["aviso"] = f"no se pudo leer la carpeta: {exc}"[:160]
            if inst["kind"] == "sonarr":
                mtemp = RE_TEMP.search(r.get("title") or "")
                m = RE_EP.search(r.get("title") or "")
                temporada = int(m.group(1)) if m else (int(mtemp.group(1)) if mtemp else 1)
                eps = _episodios(inst, obj["id"], temporada)
                for f in mi:
                    n = f.get("name") or ""
                    me = RE_EP.search(n)
                    num = int(me.group(2)) if me else None
                    ep = eps.get(num) if num is not None else None
                    item["archivos"].append({
                        "path": f.get("path"), "name": os.path.basename(f.get("path") or ""),
                        "season": temporada, "episode": num,
                        "episodio": ep.get("id") if ep else None,
                        "titulo_ep": ep.get("title") if ep else None,
                        "seriesId": obj["id"], "raw": f,
                    })
            else:
                for f in mi:
                    item["archivos"].append({"path": f.get("path"),
                                             "name": os.path.basename(f.get("path") or ""),
                                             "movieId": obj["id"], "raw": f})
            item["mapeados"] = sum(1 for a in item["archivos"]
                                   if a.get("episodio") or a.get("movieId"))
            if not item["mapeados"] and not item.get("aviso"):
                item["aviso"] = "no se pudo emparejar ningún fichero de la carpeta"
            salida.append(item)
    return salida


def arreglar_bloqueados(claves: list[str]) -> dict:
    """Manda a Sonarr/Radarr un ManualImport con el título correcto para cada bloqueado."""
    hechos, errores = [], []
    propuestas = {f"{x['instancia']}:{x['clave']}": x for x in bloqueados()}
    for clave in claves:
        prop = propuestas.get(clave)
        if not prop:
            errores.append(f"{clave}: ya no está bloqueada o no se encontró")
            continue
        if not prop["ok"]:
            errores.append(f"{clave}: {prop.get('aviso')}")
            continue
        inst = arr.get(prop["instancia"])
        if not inst or not inst.get("api_key"):
            errores.append(f"{clave}: instancia sin clave")
            continue
        ficheros = []
        for a in prop["archivos"]:
            if inst["kind"] == "sonarr":
                if not a.get("episodio"):
                    continue
                base = dict(a.get("raw") or {"path": a["path"]})
                base.update({"seriesId": a["seriesId"], "episodeIds": [a["episodio"]],
                             "movieId": None})
                ficheros.append(base)
            elif a.get("movieId"):
                base = dict(a.get("raw") or {"path": a["path"]})
                base.update({"movieId": a["movieId"], "seriesId": None, "episodeIds": []})
                ficheros.append(base)
        if not ficheros:
            errores.append(f"{clave}: sin ficheros emparejados")
            continue
        estado, resp = arr._post(inst, "command", {
            "name": "ManualImport", "files": ficheros, "importMode": "move",
            "replaceExistingFiles": False})
        if estado >= 400:
            errores.append(f"{prop.get('arr_titulo')}: HTTP {estado} {str(resp)[:120]}")
        else:
            hechos.append(prop.get("arr_titulo") or prop["titulo"])
    _op("importación bloqueada", ", ".join(hechos[:15]) or "sin cambios", "ManualImport",
        "ok" if hechos and not errores else ("parcial" if hechos else "error"),
        json.dumps({"hechos": len(hechos), "errores": errores[:8]}, ensure_ascii=False))
    return {"ok": bool(hechos), "hechos": hechos, "errores": errores}


# ---------------------------------------- lo que hay en disco y no en Plex
def _rutas_servidor(srv: dict) -> set[str]:
    """Todas las rutas de fichero de vídeo que el servidor tiene indexadas, en minúsculas."""
    tipo = srv.get("type")
    url = servers.normalizar_url(srv.get("url") or "")
    token = srv.get("token") or ""
    rutas: set[str] = set()
    if tipo == "plex":
        cab = {"X-Plex-Token": token, "Accept": "application/json"}
        with httpx.Client(timeout=30, follow_redirects=True) as cli:
            r = cli.get(f"{url}/library/sections", headers=cab)
            secciones = ((r.json().get("MediaContainer") or {}).get("Directory") or [])
            for sec in secciones:
                if sec.get("type") not in ("movie", "show"):
                    continue
                for ruta in ("/library/sections/%s/all" % sec["key"],
                             "/library/sections/%s/all?includeMedia=1" % sec["key"]):
                    rr = cli.get(url + ruta, headers=cab, params={"includeMedia": "1"})
                    if rr.status_code >= 400:
                        continue
                    datos = (rr.json().get("MediaContainer") or {}).get("Metadata") or []
                    for it in datos:
                        for media in it.get("Media") or []:
                            for part in media.get("Part") or []:
                                if part.get("file"):
                                    rutas.add(part["file"].lower())
                    if rutas:
                        break
        return rutas
    cabeceras = servers._cabeceras(tipo, token)
    with httpx.Client(timeout=30, follow_redirects=True) as cli:
        for cab in cabeceras:
            inicio = 0
            total = None
            ok = False
            while True:
                r = cli.get(f"{url}/Items", headers=cab, params={
                    "Recursive": "true", "IncludeItemTypes": "Movie,Episode",
                    "Fields": "Path", "StartIndex": inicio, "Limit": 1000})
                if r.status_code >= 400:
                    break
                ok = True
                cuerpo = r.json() or {}
                items = cuerpo.get("Items") or []
                total = cuerpo.get("TotalRecordCount", len(items))
                for it in items:
                    p = it.get("Path") or (it.get("MediaSources") or [{}])[0].get("Path") or ""
                    if p:
                        rutas.add(p.lower())
                inicio += len(items)
                if not items or (total is not None and inicio >= total):
                    break
            if ok:
                break
    return rutas


def faltan_en_servidor(job=None) -> dict:
    """Títulos que están en disco y que un servidor no ha indexado (nombres que no reconoce)."""
    with config.connect(busy=3000) as conn:
        libs = {r["id"]: r["path"] for r in conn.execute("SELECT id, path FROM libraries")}
        filas = conn.execute(
            "SELECT path, root_id, title, season, episode FROM files WHERE kind='video'"
            " AND status NOT IN ('new','ignored','missing','unmatched','error')").fetchall()
    salida = {"ok": True, "servidores": [], "ts": time.time()}
    activos = [s for s in servers.load() if s.get("type") != "infuse"]
    if job:
        job.set_total(len(activos))
    for srv in activos:
        etiqueta = srv.get("name") or srv.get("title") or srv.get("type")
        if job:
            job.check()
            job.say(f"consultando {etiqueta}")
        try:
            rutas = _rutas_servidor(srv)
        except Exception as exc:  # noqa: BLE001
            salida["servidores"].append({"nombre": etiqueta, "error": str(exc)[:160]})
            continue
        por_nombre: dict[str, list[str]] = {}
        for ruta in rutas:
            por_nombre.setdefault(os.path.basename(ruta), []).append(ruta)
        faltan = []
        for f in filas:
            p = (f["path"] or "").lower()
            if p in rutas:
                continue
            raiz = (libs.get(f["root_id"]) or "").lower().rstrip("/")
            rel = p[len(raiz):].lstrip("/") if raiz and p.startswith(raiz) else p
            candidatos = por_nombre.get(os.path.basename(p)) or []
            if any(c.endswith(rel) for c in candidatos):
                continue
            faltan.append({"title": f["title"], "season": f["season"], "episode": f["episode"],
                           "path": f["path"]})
        salida["servidores"].append({"nombre": etiqueta, "tipo": srv.get("type"),
                                     "indexados": len(rutas), "faltan": len(faltan),
                                     "items": faltan[:300]})
        if job:
            job.tick(1, message=etiqueta)
    config.set_setting("servers_missing_last", json.dumps(salida, ensure_ascii=False))
    return salida


def faltan_en_servidor_guardado() -> dict:
    raw = _s("servers_missing_last", "")
    if not raw:
        return {"ok": True, "servidores": [], "ts": None}
    try:
        return json.loads(raw)
    except ValueError:
        return {"ok": True, "servidores": [], "ts": None}


# ------------------------------------------------------- papelera y copias
def purgar_papelera(dias: int) -> dict:
    """Borra de `.trash` lo que lleva más de N días (0 = desactivado)."""
    if dias <= 0:
        return {"ok": True, "activo": False}
    limite = time.time() - dias * 86400
    borradas = 0
    for lib in config.libraries():
        raiz = lib.get("path") or ""
        trash = os.path.join(raiz, ".trash")
        if not os.path.isdir(trash):
            continue
        for nombre in os.listdir(trash):
            carpeta = os.path.join(trash, nombre)
            try:
                if os.path.isdir(carpeta) and os.path.getmtime(carpeta) < limite:
                    __import__("shutil").rmtree(carpeta, ignore_errors=True)
                    borradas += 1
            except OSError:
                continue
    if borradas:
        config.set_setting("last_trash_purge", str(time.time()))
        _op("papelera caducada", f"{borradas} carpeta(s)", ".trash", "ok", f"más de {dias} días")
    return {"ok": True, "borradas": borradas}


def restaurar_backup(nombre: str) -> dict:
    """Pone una copia en su sitio. Antes guarda el estado actual por si acaso."""
    ruta = backup.ruta(nombre)
    if not ruta:
        return {"ok": False, "detalle": "copia desconocida"}
    seg = backup.crear()
    origen = sqlite3.connect(ruta)
    destino = sqlite3.connect(config.DB_PATH)
    try:
        origen.backup(destino)
    except sqlite3.Error as exc:
        return {"ok": False, "detalle": str(exc)[:160]}
    finally:
        origen.close()
        destino.close()
    _op("restaurar copia", nombre, "mediascraper.db", "ok",
        f"seguridad previa: {seg.get('nombre')}")
    return {"ok": True, "nombre": nombre, "seguridad": seg.get("nombre")}
