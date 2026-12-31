"""Mediascraper · API y UI web."""
from __future__ import annotations

import asyncio
import json
import os
import time
import threading
from contextlib import asynccontextmanager
from pathlib import Path

from urllib.parse import quote

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response, StreamingResponse
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from . import apply as apply_mod
from . import arr, backup, config, extras, extras2, insights, insights2, jobs, match, netbrowse, notify, parse, plan, purge, scan, servers, subtitles, template, tools
from .providers import Providers

APP_DIR = Path(__file__).parent
_stop = threading.Event()


def _duplicados_resumen() -> dict:
    """Duplicados como número de títulos (no de ficheros) y su detalle."""
    where = "status='duplicate' AND media_key IS NOT NULL"
    params: list = []
    if config.get_setting("music_enabled", "1") != "1":
        ids = [l["id"] for l in config.libraries() if l["kind"] != "music"]
        where += f" AND root_id IN ({','.join('?' * len(ids))})" if ids else " AND root_id = -1"
        params += ids
    with config.connect(busy=2000) as conn:
        fila = conn.execute(
            f"SELECT COUNT(DISTINCT media_key) t, COUNT(*) f FROM files WHERE {where}",
            params).fetchone()
    return {"titulos": fila["t"] or 0, "ficheros": fila["f"] or 0}


def _librerias_con_titulos() -> list[dict]:
    """Bibliotecas con el número de títulos que tiene cada una (para el selector)."""
    libs = config.libraries()
    cuenta: dict[int, int] = {}
    with config.connect(busy=3000) as conn:
        for fila in conn.execute(
                "SELECT root_id, COUNT(DISTINCT media_key) n FROM files"
                " WHERE payload IS NOT NULL AND media_key IS NOT NULL"
                " AND status NOT IN ('new','ignored','missing','unmatched','error')"
                " GROUP BY root_id"):
            cuenta[fila["root_id"]] = fila["n"]
    for lib in libs:
        lib["titulos"] = cuenta.get(lib["id"], 0)
    return libs


def _split_scope(body: dict) -> tuple[list[int] | None, list[int] | None]:
    root_ids = file_ids = None
    if body.get("library"):
        root_ids = [int(body["library"])]
    elif body.get("libraries"):
        root_ids = [int(i) for i in body["libraries"]]
    elif body.get("audience"):
        root_ids = config.library_ids_for_audience(body["audience"]) or [-1]
    if body.get("titles"):
        file_ids = [int(i) for i in body["titles"]]
    return root_ids, file_ids


def _series_sin_datos(limite: int = 40, root_ids: list[int] | None = None) -> set[str]:
    """Series emparejadas a las que aún les faltan datos de episodios (relleno continuo)."""
    with config.connect(busy=3000) as conn:
        filas = conn.execute(
            "SELECT media_key, COUNT(*) n FROM files WHERE media_key IS NOT NULL"
            " AND kind='video' AND status IN ('matched','planned')"
            " AND (payload IS NULL OR (payload NOT LIKE '%\"episode_overview\": \"%'"
            "      AND COALESCE(json_extract(payload,'$.episode_scraped_at'),0) < ?))"
            + (f" AND root_id IN ({','.join('?' * len(root_ids))})" if root_ids else "")
            + " GROUP BY media_key ORDER BY MIN(updated) LIMIT ?",
            (time.time() - 3 * 86400, *(root_ids or []), limite)).fetchall()
    return {f["media_key"] for f in filas if f["media_key"]}


def _series_tocadas(desde: float) -> set[str]:
    """Claves de las series con ficheros nuevos o recién emparejados en esta pasada."""
    with config.connect(busy=3000) as conn:
        filas = conn.execute(
            "SELECT DISTINCT media_key FROM files WHERE media_key IS NOT NULL"
            " AND kind != 'music' AND updated >= ? AND status IN ('matched','review','new')",
            (desde - 120,)).fetchall()
    return {f["media_key"] for f in filas if f["media_key"]}


def _runner(job) -> None:
    """Ejecuta los pasos de una tarea, informando del progreso y atendiendo la cancelación."""
    root_ids = job.scope.get("root_ids")
    file_ids = job.scope.get("file_ids")
    limit = job.limit or 100000
    for step in job.steps:
        job.check()
        job.done = 0
        job.total = 0
        if step == "scan":
            if root_ids:
                todos = {l["id"] for l in config.libraries()}
                if set(root_ids) >= todos:
                    job.say("escaneando todas las bibliotecas")
                else:
                    nombres = [l.get("label") or l.get("path") or str(l["id"])
                               for l in config.libraries() if l["id"] in root_ids]
                    job.say("escaneando " + (", ".join(nombres) if nombres else "la ubicación elegida"))
            else:
                job.say("escaneando todas las bibliotecas")
            scan.scan_all(root_ids=root_ids, job=job)
        elif step == "match":
            job.say("emparejando con los proveedores")
            res = match.match_pending(limit=limit, root_ids=root_ids, file_ids=file_ids, job=job)
            job.scope["nuevos_match"] = int(res.get("matched", 0)) + int(res.get("review", 0))
        elif step == "plan":
            job.say("calculando rutas destino")
            plan.plan_all(root_ids=root_ids, file_ids=file_ids, job=job)
        elif step == "episodes":
            job.say("descargando datos de los episodios")
            claves = _series_tocadas(job.started or 0) | _series_sin_datos(root_ids=root_ids)
            if file_ids:
                with config.connect(busy=3000) as conn:
                    claves |= {r["media_key"] for r in conn.execute(
                        f"SELECT DISTINCT media_key FROM files WHERE media_key IS NOT NULL"
                        f" AND id IN ({','.join('?' * len(file_ids))})", file_ids) if r["media_key"]}
            if claves:
                d = match.rescrape_series(media_keys=claves, reidentify="auto", job=job)
                job.say(f"{d['actualizados']} episodios con datos ·"
                        f" {d['reidentificadas']} series reidentificadas")
            else:
                job.say("sin series nuevas que scrapear")
        elif step == "apply":
            job.say("renombrando ficheros")
            apply_mod.apply_pending(limit=limit, root_ids=root_ids, file_ids=file_ids, job=job)
        elif step == "artwork":
            job.say("descargando artwork que falta")
            apply_mod.fetch_missing_art(root_ids=root_ids, file_ids=file_ids, job=job,
                                        full=bool(job.scope.get("full")))
            _ART_CACHE.clear()          # la rejilla debe volver a mirar el disco
            try:
                apply_mod._ART_CACHE.clear()
            except AttributeError:
                pass
        elif step == "metadata":
            job.say("escribiendo metadatos en las carpetas")
            ids = list(file_ids or [])
            if not ids and root_ids:
                with config.connect() as conn:
                    ids = [r["id"] for r in conn.execute(
                        f"SELECT id FROM files WHERE root_id IN"
                        f" ({','.join('?' * len(root_ids))})"
                        f" AND status IN ('matched','planned') LIMIT 2000", root_ids)]
            apply_mod.write_metadata_only(ids, job=job)
            _ART_CACHE.clear()
    nuevos = int(job.scope.get("nuevos_match") or 0)
    if nuevos and config.get_setting("notify_on_scan", "1") == "1":
        job.say("avisando a Plex, Jellyfin y Emby")
        try:
            aviso = notify.notify()
            with config.connect(busy=3000) as conn:
                conn.execute("INSERT INTO ops(ts, action, src, dst, status, detail)"
                             " VALUES (?,?,?,?,?,?)",
                             (time.time(), "refresco", f"{nuevos} títulos nuevos",
                              ", ".join(f"{k}:{'ok' if v else 'fallo'}" for k, v in aviso.items())
                              or "sin servidores", "ok" if any(aviso.values()) else "error",
                              json.dumps(aviso, ensure_ascii=False)))
                conn.commit()
            job.say("servidores avisados: " + (", ".join(aviso) or "ninguno"))
        except Exception as exc:  # noqa: BLE001
            job.say(f"no se pudo avisar a los servidores: {exc}")
    job.say("terminado")


jobs.register("pipeline", _runner)


def _runner_health(job) -> None:
    tools.check_health(job=job)
    job.say("revisión terminada")


jobs.register("health", _runner_health)


def _runner_repair(job) -> None:
    """Devuelve al catálogo los ficheros marcados como ausentes que existen."""
    d = tools.repair_missing(root_ids=job.scope.get("root_ids"), job=job)
    job.say(f"recuperados {d['recuperados']} · siguen ausentes {d['siguen_ausentes']}")


jobs.register("repair", _runner_repair)


def _runner_rescrape(job) -> None:
    """Refresca los metadatos de episodios de series ya identificadas."""
    d = match.rescrape_series(root_ids=job.scope.get("root_ids"),
                              reidentify=job.scope.get("reidentify", "auto"), job=job)
    job.say(f"{d['series']} series · {d['actualizados']} episodios actualizados"
            f" · {d['reidentificadas']} reidentificadas · {d['thumbs']} imágenes")


jobs.register("rescrape", _runner_rescrape)


def _runner_check(job) -> None:
    """Revisa la carpeta de los títulos elegidos: altas, cambios y bajas."""
    ids = list(job.scope.get("file_ids") or [])
    if job.scope.get("file_id"):
        ids.append(job.scope["file_id"])
    if not ids:
        job.say("sin títulos que revisar")
        return
    with config.connect(busy=3000) as conn:
        filas = conn.execute(
            f"SELECT * FROM files WHERE id IN ({','.join('?' * len(ids))})", ids).fetchall()
    carpetas: dict[str, int] = {}
    for fila in filas:
        carpetas[_media_dir(fila)] = fila["root_id"]
    total = {"nuevos": 0, "cambiados": 0, "ausentes": 0, "vistos": 0}
    for carpeta, root in carpetas.items():
        job.say(f"revisando {os.path.basename(carpeta)}")
        stats = scan.rescan_folder(carpeta, root, job=job)
        for k in total:
            total[k] += stats.get(k, 0)
    job.say(f"{total['nuevos']} nuevos · {total['cambiados']} cambiados · {total['ausentes']} ausentes")
    with config.connect(busy=3000) as conn:
        tocar = []
        for carpeta in carpetas:
            tocar += [r["id"] for r in conn.execute(
                "SELECT id FROM files WHERE path LIKE ?", (carpeta + "/%",))]
    if total["nuevos"] or total["cambiados"]:
        job.say("emparejando los nuevos")
        match.match_pending(limit=len(tocar) + 10, file_ids=tocar, job=job)
        # las series tocadas necesitan los datos de episodios (títulos, sinopsis, still)
        with config.connect(busy=3000) as conn:
            claves = {r["media_key"] for r in conn.execute(
                f"SELECT DISTINCT media_key FROM files WHERE media_key IS NOT NULL"
                f" AND id IN ({','.join('?' * len(tocar))})", tocar) if r["media_key"]} if tocar else set()
        if claves:
            job.say("descargando datos de los episodios")
            d = match.rescrape_series(media_keys=claves, reidentify="auto", job=job)
            job.say(f"{d['actualizados']} episodios con datos")
        job.say("recalculando el plan")
        plan.plan_all(file_ids=tocar, job=job)
    job.scope["resultado"] = total


jobs.register("check", _runner_check)


def _runner_enrich(job) -> None:
    """Rellena estado y número de episodios de las series ya identificadas."""
    prov = Providers()
    with config.connect(busy=5000) as conn:
        file_id = job.scope.get("file_id")
        if file_id:
            filas = conn.execute(
                "SELECT media_key, MIN(id) AS id, payload FROM files"
                " WHERE payload IS NOT NULL AND media_key ="
                " (SELECT media_key FROM files WHERE id=?)"
                " GROUP BY media_key", (file_id,)).fetchall()
        else:
            filas = conn.execute(
                "SELECT media_key, MIN(id) AS id, payload FROM files"
                " WHERE payload IS NOT NULL AND payload LIKE ?"
                " GROUP BY media_key", ('%"kind": "series"%',)).fetchall()
    job.set_total(len(filas))
    actualizados = 0
    for r in filas:
        job.check()
        job.tick(1)
        try:
            payload = json.loads(r["payload"] or "{}")
        except ValueError:
            continue
        if payload.get("series_status") and payload.get("seasons"):
            continue
        tmdb = (payload.get("ids") or {}).get("tmdb")
        if not tmdb:
            continue
        estado, temporadas = prov.tv_status(str(tmdb))
        if not estado and not temporadas:
            continue
        payload["series_status"] = estado
        if temporadas and not payload.get("seasons"):
            payload["seasons"] = temporadas
        with config.connect() as conn:
            conn.execute("UPDATE files SET payload=? WHERE media_key=?",
                         (json.dumps(payload, ensure_ascii=False), r["media_key"]))
            conn.commit()
        actualizados += 1
    job.say(f"{actualizados} series actualizadas")


jobs.register("enrich", _runner_enrich)


def _runner_languages(job):
    job.say("analizando pistas de audio y subtítulos")
    res = insights.analizar_idiomas(job=job, limite=job.limit or 400)
    job.say(f"{res['analizados']} ficheros analizados")


jobs.register("languages", _runner_languages)


def _runner_watch(job):
    job.say("consultando lo visto en Plex, Jellyfin y Emby")
    job.set_total(1)
    res = insights.actualizar_vistas(job=job)
    job.tick(1, message=f"{res['claves']} títulos vistos · fuentes: {', '.join(res['fuentes']) or '—'}")


jobs.register("watch", _runner_watch)

_JUNK: dict = {"data": None}


def _runner_junk(job):
    job.say("rastreando residuos en las bibliotecas")
    res = insights2.residuos(job=job)
    _JUNK["data"] = res
    job.say(f"{res['total']} restos · {round(res['bytes'] / 1e9, 2)} GB")


def _runner_subs(job):
    job.say("buscando subtítulos en español")
    res = subtitles.lote_es(job=job, limite=job.limit or 200)
    job.say(f"{res['descargados']} descargados · {res['sin']} sin encontrar ·"
            f" {res['revisados']} revisados")
    if res.get("detalle"):
        job.say(res["detalle"])


def _runner_faltantes(job):
    filas = insights2.pendientes_sonarr()
    elegidas = job.scope.get("file_ids")
    if elegidas:
        filas = [f for f in filas if f["file_id"] in elegidas]
    job.set_total(len(filas))
    lanzadas = vacias = fuera = 0
    for f in filas:
        job.check()
        r = _pedir_faltantes(f["ids"].get("tvdb"), f["ids"].get("tmdb"))
        if r.get("ok") and r.get("faltan"):
            lanzadas += 1
        elif r.get("falta_alta"):
            fuera += 1
        else:
            vacias += 1
        job.tick(1, message=f"faltantes · {lanzadas} lanzadas · {vacias} sin pendientes · {fuera} fuera de Sonarr")
    job.say(f"{lanzadas} series buscando faltantes · {vacias} sin pendientes · {fuera} fuera de Sonarr")


def _runner_sagas(job):
    job.say("consultando las colecciones en TMDB")
    res = extras.sagas(job=job)
    if res.get("ok"):
        job.say(f"{res['colecciones']} colecciones guardadas de {res['nombres']} nombres")
    else:
        job.say(res.get("detalle") or "sin resultados")


def _runner_servers_missing(job):
    job.say("comparando el disco con los servidores")
    res = extras.faltan_en_servidor(job=job)
    for srv in res.get("servidores") or []:
        if srv.get("error"):
            job.say(f"{srv['nombre']}: {srv['error']}")
        else:
            job.say(f"{srv['nombre']}: {srv['faltan']} sin indexar de {srv['indexados']}")
    if not res.get("servidores"):
        job.say("no hay servidores Plex/Jellyfin configurados")


jobs.register("junk", _runner_junk)
jobs.register("subs_es", _runner_subs)
jobs.register("faltantes_bulk", _runner_faltantes)
def _runner_tmdb_extra(job):
    job.say("pidiendo directores y recomendaciones a TMDB")
    res = extras2.tmdb_extra(job=job, limite=job.limit or 200)
    job.say(res.get("detalle") or f"{res.get('titulos', 0)} títulos completados")


def _runner_filmografia(job):
    job.say("buscando las filmografías de los directores")
    res = extras2.filmografia(job=job)
    job.say(res.get("detalle") or f"{res.get('personas', 0)} directores con títulos fuera")


def _runner_subs_lang(job):
    idiomas = job.scope.get("idiomas") or ["es", "en"]
    job.say(f"buscando subtítulos en {'/'.join(idiomas)}")
    res = subtitles.lote(job=job, limite=job.limit or 200, idiomas=idiomas)
    job.say(f"{res['descargados']} descargados · {res['sin']} sin encontrar ·"
            f" {res['revisados']} revisados")
    if res.get("detalle"):
        job.say(res["detalle"])


jobs.register("sagas", _runner_sagas)
jobs.register("servers_missing", _runner_servers_missing)
jobs.register("tmdb_extra", _runner_tmdb_extra)
jobs.register("filmografia", _runner_filmografia)
jobs.register("subs_lang", _runner_subs_lang)


def _informe_texto() -> str:
    """Resumen para el aviso periódico: novedades, bloqueos, huecos y espacio."""
    ahora = time.time()
    with config.connect() as conn:
        nuevos = conn.execute("SELECT COUNT(*) AS n FROM files WHERE first_seen >= ?",
                              (ahora - 7 * 86400,)).fetchone()["n"]
    huecos = len(insights2.pendientes_sonarr())
    try:
        salud = arr.salud()
        bloqueados = sum(i.get("bloqueados", 0) for i in salud.get("instancias", []))
        menores = []
        for i in salud.get("instancias", []):
            for c in i.get("carpetas", []):
                if c.get("pct") is not None:
                    menores.append((c["pct"], f"{i['nombre']} · {c['path']}"))
        menores.sort()
        espacio = f"{menores[0][0]}% en {menores[0][1]}" if menores else "sin datos"
    except Exception:  # noqa: BLE001
        bloqueados, espacio = 0, "sin datos"
    return (f"Novedades (7 días): {nuevos} ficheros nuevos\n"
            f"Series con episodios pendientes: {huecos}\n"
            f"Importaciones bloqueadas: {bloqueados}\n"
            f"Espacio libre más bajo: {espacio}")


def _enviar_informe() -> dict:
    texto = _informe_texto()
    ok = jobs.enviar_apprise(f"MediaScraper · informe {config.version()}", texto)
    return {"ok": ok, "texto": texto, "detalle": "" if ok else "Falta la URL de Apprise o falló el envío"}


def launch(label: str, steps: list[str], body: dict, limit: int | None = None,
           queue: bool = False):
    root_ids, file_ids = _split_scope(body)
    return jobs.start("pipeline", label, steps, {"root_ids": root_ids, "file_ids": file_ids},
                      limit=limit, queue=queue)


def _en_ventana(texto: str) -> bool:
    """¿La hora actual cae dentro de la ventana «HH:MM-HH:MM»? Vacía = siempre."""
    texto = (texto or "").strip()
    if not texto:
        return True
    try:
        desde, hasta = texto.split("-")
        h1, m1 = (int(x) for x in desde.split(":"))
        h2, m2 = (int(x) for x in hasta.split(":"))
    except ValueError:
        return True
    ahora = time.localtime()
    minuto = ahora.tm_hour * 60 + ahora.tm_min
    ini, fin = h1 * 60 + m1, h2 * 60 + m2
    if ini == fin:
        return True
    if ini < fin:
        return ini <= minuto < fin
    return minuto >= ini or minuto < fin       # cruza medianoche


async def _scheduler():
    interval = max(300, int(config.get_setting("interval", str(config.SCAN_INTERVAL))))
    if not config.get_setting("last_auto"):
        config.set_setting("last_auto", str(time.time()))
    while not _stop.is_set():
        try:
            if config.get_setting("auto", "1") == "1":
                last = float(config.get_setting("last_auto", "0") or 0)
                running = [j for j in jobs.JOBS.values() if j.status in ("running", "queued")]
                ventana = config.get_setting("ventana_scan", "")
                if (time.time() - last >= interval and not running and _en_ventana(ventana)):
                    config.set_setting("last_auto", str(time.time()))
                    await asyncio.to_thread(
                        jobs.start, "pipeline", "escaneo automático",
                        ["scan", "match", "episodes", "artwork", "plan"], {}, 400, True)
            # copia diaria de la base de datos (hora fija si está puesta)
            ultima = float(config.get_setting("last_backup", "0") or 0)
            hora = (config.get_setting("hora_backup", "") or "").strip()
            if len(hora) == 5:
                toca = (time.strftime("%Y-%m-%d") != time.strftime("%Y-%m-%d", time.localtime(ultima))
                        and time.strftime("%H:%M") == hora)
            else:
                toca = time.time() - ultima >= 86400
            if toca:
                await asyncio.to_thread(backup.crear)
            # foto diaria del espacio para la gráfica de evolución
            ultima = float(config.get_setting("last_snapshot", "0") or 0)
            hora = (config.get_setting("hora_snapshot", "") or "").strip()
            if len(hora) == 5:
                toca = (time.strftime("%Y-%m-%d") != time.strftime("%Y-%m-%d", time.localtime(ultima))
                        and time.strftime("%H:%M") == hora)
            else:
                toca = time.time() - ultima >= 86400
            if toca:
                await asyncio.to_thread(insights2.snapshot_espacio)
            # informe periódico por Apprise
            cada = int(config.get_setting("informe_cada_h", "0") or 0)
            hora = (config.get_setting("hora_informe", "") or "").strip()
            desde = float(config.get_setting("last_report", "0") or 0)
            if len(hora) == 5:
                toca = (time.strftime("%Y-%m-%d") != time.strftime("%Y-%m-%d", time.localtime(desde))
                        and time.strftime("%H:%M") == hora)
            else:
                toca = cada > 0 and time.time() - desde >= cada * 3600
            if toca:
                config.set_setting("last_report", str(time.time()))
                await asyncio.to_thread(_enviar_informe)
            # guarda de espacio, aviso de disco, atoradas y papelera caducada
            if time.time() - float(config.get_setting("last_guard", "0") or 0) >= 300:
                config.set_setting("last_guard", str(time.time()))
                await asyncio.to_thread(extras.guarda_espacio)
            if time.time() - float(config.get_setting("last_disk", "0") or 0) >= 3600:
                config.set_setting("last_disk", str(time.time()))
                await asyncio.to_thread(extras.aviso_disco)
            if time.time() - float(config.get_setting("last_stall", "0") or 0) >= 300:
                config.set_setting("last_stall", str(time.time()))
                if arr.load(mask=True):
                    await asyncio.to_thread(extras.atoradas)
            if time.time() - float(config.get_setting("last_trash", "0") or 0) >= 86400:
                config.set_setting("last_trash", str(time.time()))
                await asyncio.to_thread(extras.purgar_papelera,
                                        int(float(config.get_setting("trash_keep_days", "0") or 0)))
        except Exception:  # noqa: BLE001
            pass
        await asyncio.sleep(60)


@asynccontextmanager
async def lifespan(app: FastAPI):
    config.init_db()
    jobs.boot()
    task = asyncio.create_task(_scheduler())
    yield
    _stop.set()
    task.cancel()


app = FastAPI(title="Mediascraper", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=APP_DIR / "static"), name="static")

@app.middleware("http")
async def _sin_cache_estaticos(request, call_next):
    respuesta = await call_next(request)
    if request.url.path.startswith("/static/"):
        respuesta.headers["Cache-Control"] = "no-cache, must-revalidate"
    return respuesta

_AUTH = os.getenv("MC_AUTH", "").strip()  # "usuario:contraseña" opcional


@app.middleware("http")
async def _basic_auth(request: Request, call_next):
    if not _AUTH:
        return await call_next(request)
    import base64
    header = request.headers.get("authorization", "")
    if header.startswith("Basic "):
        try:
            user, _, pwd = base64.b64decode(header[6:]).decode().partition(":")
            if f"{user}:{pwd}" == _AUTH:
                return await call_next(request)
        except Exception:  # noqa: BLE001
            pass
    return JSONResponse({"error": "no autorizado"}, status_code=401,
                        headers={"WWW-Authenticate": 'Basic realm="Mediascraper"'})


def _counts() -> dict:
    with config.connect(busy=2000) as conn:
        rows = conn.execute("SELECT status, COUNT(*) c FROM files GROUP BY status").fetchall()
    return {r["status"]: r["c"] for r in rows}


@app.get("/")
def index():
    """Sin caché y con la versión incrustada: la página detecta cuándo ha quedado vieja."""
    html = (APP_DIR / "static" / "index.html").read_text(encoding="utf-8")
    html = html.replace("__APP_VERSION__", config.version())
    return HTMLResponse(html, headers={"Cache-Control": "no-store, max-age=0"})


def _api_token() -> str:
    tok = config.get_setting("api_token", "")
    if not tok:
        import secrets
        tok = secrets.token_urlsafe(24)
        config.set_setting("api_token", tok)
    return tok


def _token_ok(request: Request) -> bool:
    dado = request.headers.get("x-api-key") or request.query_params.get("token") or ""
    return bool(dado) and dado == _api_token()


@app.get("/api/status")
def status():
    try:
        counts = _counts()
    except Exception:  # noqa: BLE001
        counts = {}
    return {
        "mode": config.get_mode(),
        "language": config.LANG,
        "counts": counts,
        "job": next((j for j in jobs.list_jobs()
                     if j["status"] in ("running", "queued")), None),
        "jobs": jobs.list_jobs(),
        "keys": {
            "tmdb": bool(config.get_key("tmdb")),
            "jellyfin": bool(config.get_key("jellyfin")),
            "tvdb": bool(config.get_key("tvdb")),
            "fanart": bool(config.get_key("fanart")),
            "omdb": bool(config.get_key("omdb")),
            "plex": any(s["type"] == "plex" for s in servers.load()),
            "opensubtitles": bool(config.get_key("opensubtitles")),
            "servers": len(servers.load()),
        },
        "themes": config.get_setting("themes", "1") == "1",
        "trailers": config.get_setting("trailers", "0") == "1",
        "tooltips": config.get_setting("tooltips", "1") == "1",
        "music_enabled": config.get_setting("music_enabled", "1") == "1",
        "renaming_enabled": config.get_setting("renaming_enabled", "1") == "1",
        "delete_enabled": config.get_setting("delete_enabled", "0") == "1",
        "notify_on_scan": config.get_setting("notify_on_scan", "1") == "1",
        "player_scheme": config.get_setting("player_scheme", "vlc"),
        "ytdlp_cookies": config.get_setting("ytdlp_cookies", ""),
        "exclude_patterns": config.get_setting("exclude_patterns", ""),
        "apprise_url": config.get_setting("apprise_url", ""),
        "ventana_scan": config.get_setting("ventana_scan", ""),
        "informe_cada_h": int(config.get_setting("informe_cada_h", "0") or 0),
        "opensubtitles_user": config.get_setting("opensubtitles_user", ""),
        "movie_template": config.get_setting("movie_template", template.DEFAULT_MOVIE),
        "episode_template": config.get_setting("episode_template", template.DEFAULT_EPISODE),
        "interval": int(config.get_setting("interval", str(config.SCAN_INTERVAL))),
        "auto": config.get_setting("auto", "1") == "1",
        "guard_enabled": config.get_setting("guard_enabled", "0") == "1",
        "guard_pct": float(config.get_setting("guard_pct", "3") or 3),
        "guard_resume_pct": float(config.get_setting("guard_resume_pct", "6") or 6),
        "disk_alert_pct": float(config.get_setting("disk_alert_pct", "0") or 0),
        "stall_min": float(config.get_setting("stall_min", "30") or 30),
        "trash_keep_days": int(float(config.get_setting("trash_keep_days", "0") or 0)),
        "qb_url": config.get_setting("qb_url", ""),
        "qb_user": config.get_setting("qb_user", ""),
        "qb_configurado": bool(config.get_setting("qb_url", "")),
        "browser_notify": config.get_setting("browser_notify", "0") == "1",
        "abandon_meses": float(config.get_setting("abandon_meses", "6") or 6),
        "hora_backup": config.get_setting("hora_backup", ""),
        "hora_snapshot": config.get_setting("hora_snapshot", ""),
        "hora_informe": config.get_setting("hora_informe", ""),
        "api_token": _api_token(),
        "enlaces": {"plex": next((s["url"] for s in servers.load() if s["type"] == "plex"), ""),
                    "jellyfin": next((s["url"] for s in servers.load() if s["type"] in ("jellyfin", "emby")), "")},
        "libraries": _librerias_con_titulos(),
        "duplicados": _duplicados_resumen(),
        "version": config.version(),
    }


@app.post("/api/run")
async def run(request: Request):
    """Pasos del pipeline. Filtros: library (id), audience (kids|adult), titles ([id])."""
    body = await request.json()
    steps = body.get("steps") or ["scan", "match", "episodes", "plan"]
    label = body.get("label") or _label_for(steps)
    job = launch(label, steps, body, limit=body.get("limit"), queue=bool(body.get("queue")))
    return {"ok": True, "job": job.as_dict()}


@app.post("/api/apply")
async def apply_selected(request: Request):
    """Renombrado SIEMPRE explícito. Alcance: all | library | audience | titles."""
    if config.get_setting("renaming_enabled", "1") != "1":
        return {"ok": False, "detail": "el renombrado está desactivado en Ajustes"}
    body = await request.json()
    scope = body.get("scope") or "titles"
    root_ids = file_ids = None
    force = bool(body.get("force"))
    libs = {l["id"]: l for l in config.libraries()}
    if scope == "library":
        root_ids = [int(body["library"])]
        lib = libs.get(root_ids[0]) or {}
        if not lib.get("restructure") and not force:
            return {"ok": False, "detail": "esa ubicación está marcada como «no renombrar»: "
                    "solo se scrapean metadatos. Confirma «forzar» si de verdad quieres "
                    "renombrar sus ficheros."}
    elif scope == "audience":
        root_ids = config.library_ids_for_audience(body.get("audience") or "kids")
        if not force:
            root_ids = [i for i in root_ids if (libs.get(i) or {}).get("restructure")]
    elif scope == "all":
        root_ids = [i for i, l in libs.items() if l.get("restructure")] if not force else None
        if root_ids == []:
            return {"ok": False, "detail": "no hay ubicaciones reestructurables"}
    else:
        file_ids = [int(i) for i in (body.get("titles") or [])]
        if not file_ids:
            return {"ok": False, "detail": "sin ficheros seleccionados"}
    config.set_setting("mode", "apply")
    job = jobs.start("pipeline", "renombrado", ["apply"],
                     {"root_ids": root_ids, "file_ids": file_ids},
                     limit=body.get("limit") or 100000, queue=bool(body.get("queue")))
    return {"ok": True, "job": job.as_dict()}


CHUNK = 1024 * 1024
MIME = {".mkv": "video/x-matroska", ".mp4": "video/mp4", ".avi": "video/x-msvideo",
        ".m4v": "video/x-m4v", ".mov": "video/quicktime", ".ts": "video/mp2t",
        ".webm": "video/webm", ".mp3": "audio/mpeg", ".flac": "audio/flac",
        ".m4a": "audio/mp4", ".ogg": "audio/ogg"}


@app.get("/api/play/{file_id}")
def play(file_id: int, dl: int = 0, request: Request = None):
    """Sirve el fichero con soporte de Range: el navegador lo reproduce o lo entrega al SO."""
    with config.connect(busy=1500) as conn:
        row = conn.execute("SELECT path, name FROM files WHERE id=?", (file_id,)).fetchone()
    if not row:
        return JSONResponse({"error": "no existe"}, status_code=404)
    path = row["path"]
    real = os.path.realpath(path)
    roots = [os.path.realpath(lib["path"]) for lib in config.libraries()]
    if not any(real.startswith(r + os.sep) for r in roots) or not os.path.isfile(real):
        return JSONResponse({"error": "ruta no permitida"}, status_code=403)

    size = os.path.getsize(real)
    mime = MIME.get(os.path.splitext(real)[1].lower(), "application/octet-stream")
    start, end = 0, size - 1
    status = 200
    headers = {"Accept-Ranges": "bytes", "Content-Type": mime,
               "Content-Disposition": f'{"attachment" if dl else "inline"}; '
                                      f'filename="{os.path.basename(real)}"'}
    rng = request.headers.get("range") if request else None
    if rng and rng.startswith("bytes="):
        part = rng.split("=", 1)[1].split(",")[0]
        a, _, b = part.partition("-")
        if a.isdigit():
            start = int(a)
        if b.isdigit():
            end = int(b)
        end = min(end, size - 1)
        if start > end:
            return JSONResponse({"error": "rango inválido"}, status_code=416)
        status = 206
        headers["Content-Range"] = f"bytes {start}-{end}/{size}"
    headers["Content-Length"] = str(end - start + 1)

    def iter_file():
        with open(real, "rb") as fh:
            fh.seek(start)
            remaining = end - start + 1
            while remaining > 0:
                chunk = fh.read(min(CHUNK, remaining))
                if not chunk:
                    break
                remaining -= len(chunk)
                yield chunk

    return StreamingResponse(iter_file(), status_code=status, headers=headers, media_type=mime)


@app.get("/api/artwork/pending")
def artwork_pending(lib: int = 0, kind: str = "", audience: str = "", fresca: int = 0):
    return apply_mod.missing_art_counts(root_id=lib, kind=kind, audience=audience,
                                        fuerza=bool(fresca))


@app.post("/api/artwork/fetch")
async def artwork_fetch(request: Request):
    """Descarga el artwork que falte. Alcance: all | library | audience | titles."""
    body = await request.json()
    scope = body.get("scope") or "all"
    root_ids = file_ids = None
    if scope == "library":
        root_ids = [int(body["library"])]
    elif scope == "audience":
        root_ids = config.library_ids_for_audience(body.get("audience") or "kids")
    elif scope == "filters":
        ids = config.library_ids(body.get("kind") or "", body.get("audience") or "")
        root_ids = ids or [-1]
    elif scope == "titles":
        file_ids = [int(i) for i in (body.get("titles") or [])]
        if not file_ids:
            return {"ok": False, "detail": "sin títulos seleccionados"}
    etiqueta = "artwork completo" if body.get("full") else "artwork faltante"
    job = jobs.start("pipeline", etiqueta, ["artwork"],
                     {"root_ids": root_ids, "file_ids": file_ids,
                      "full": bool(body.get("full"))},
                     limit=100000, queue=bool(body.get("queue")))
    return {"ok": True, "job": job.as_dict()}


def _check(name: str, value: str, extra: dict | None = None) -> tuple[bool, str]:
    """Prueba real de cada clave contra su servicio."""
    import httpx
    extra = extra or {}
    try:
        with httpx.Client(timeout=10, follow_redirects=True,
                          headers={"User-Agent": "Mediascraper/1.0"}) as cli:
            if name == "tmdb":
                return _resp(cli.get("https://api.themoviedb.org/3/configuration",
                                     params={"api_key": value}), "TMDB")
            if name == "tvdb":
                r = cli.post("https://api4.thetvdb.com/v4/login", json={"apikey": value})
                return _resp(r, "TVDB")
            if name == "fanart":
                r = cli.get("https://webservice.fanart.tv/v3/movies/603",
                            params={"api_key": value})
                return _resp(r, "Fanart.tv")
            if name == "omdb":
                r = cli.get("https://www.omdbapi.com/", params={"apikey": value, "i": "tt0133093"})
                ok = r.status_code < 400 and '"Response":"True"' in r.text.replace(" ", "")
                return ok, "OMDb responde" if ok else "OMDb rechaza la clave"
            if name == "opensubtitles":
                return subtitles.test_key(value)
            if name == "jellyfin":
                url = (extra.get("jellyfin_url") or config.get_key("jellyfin_url")).rstrip("/")
                return servers.test({"type": "jellyfin", "url": url, "token": value})
            if name == "plex":
                url = (extra.get("plex_url") or config.get_key("plex_url")).rstrip("/")
                return servers.test({"type": "plex", "url": url, "token": value})
    except Exception as exc:  # noqa: BLE001
        return False, f"{type(exc).__name__}: {exc}"[:120]
    return True, ""


def _resp(r, label: str) -> tuple[bool, str]:
    if r.status_code in (200, 201):
        return True, f"{label} responde correctamente"
    return False, f"{label} devolvió {r.status_code}"


@app.post("/api/settings")
async def settings(request: Request):
    body = await request.json()
    checks = []
    for key in ("tmdb", "jellyfin_url", "jellyfin", "tvdb", "fanart", "omdb",
                "plex", "plex_url", "opensubtitles"):
        if key in body and (body.get(key) or "").strip():
            valor = body[key].strip()
            if key not in ("jellyfin_url", "plex_url"):
                ok, detalle = _check(key, valor, body)
                checks.append({"clave": key, "ok": ok, "detalle": detalle})
                if not ok:
                    continue          # no se guarda una clave que no funciona
            config.set_setting(f"key.{key}", valor)
    if (body.get("tmdb") or "").strip():
        # Con clave nueva, los que quedaron sin coincidencia vuelven a la cola.
        with config.connect() as conn:
            conn.execute("UPDATE files SET status='new', media_key=NULL, target=NULL"
                         " WHERE status IN ('unmatched','error')")
            conn.commit()
    if "mode" in body:
        config.set_setting("mode", body["mode"] if body["mode"] in ("dry-run", "apply") else "dry-run")
    if "interval" in body:
        config.set_setting("interval", str(max(300, int(body["interval"]))))
    if "auto" in body:
        config.set_setting("auto", "1" if body["auto"] else "0")
    for key in ("movie_template", "episode_template"):
        if key in body and (body.get(key) or "").strip():
            config.set_setting(key, body[key].strip())
    if "themes" in body:
        config.set_setting("themes", "1" if body["themes"] else "0")
    if "player_scheme" in body:
        esquema = (body.get("player_scheme") or "vlc").strip().replace("://", "")
        config.set_setting("player_scheme", esquema or "vlc")
    for opcion in ("tooltips", "music_enabled", "renaming_enabled", "delete_enabled",
                   "notify_on_scan"):
        if opcion in body:
            config.set_setting(opcion, "1" if body[opcion] else "0")
    if "ventana_scan" in body:
        texto = (body.get("ventana_scan") or "").strip()
        valida = texto == ""
        if not valida:
            try:
                d, h = texto.split("-")
                valida = all(0 <= int(x) <= 23 for x in (d.split(":")[0], h.split(":")[0]))
            except (ValueError, IndexError):
                valida = False
        config.set_setting("ventana_scan", texto if valida else "")
    if "informe_cada_h" in body:
        try:
            config.set_setting("informe_cada_h", str(max(0, min(720, int(body["informe_cada_h"])))))
        except (TypeError, ValueError):
            pass
    for clave in ("exclude_patterns", "apprise_url", "opensubtitles_user",
                  "opensubtitles_pass"):
        if clave in body:
            config.set_setting(clave, (body.get(clave) or "").strip())
    if "ytdlp_cookies" in body:
        config.set_setting("ytdlp_cookies", (body.get("ytdlp_cookies") or "").strip())
    if "trailers" in body:
        config.set_setting("trailers", "1" if body["trailers"] else "0")
    for opcion in ("guard_enabled",):
        if opcion in body:
            config.set_setting(opcion, "1" if body[opcion] else "0")
    for clave, minimo, maximo in (("guard_pct", 0.1, 50), ("guard_resume_pct", 0.5, 80),
                                  ("disk_alert_pct", 0, 99), ("stall_min", 5, 1440),
                                  ("trash_keep_days", 0, 365)):
        if clave in body:
            try:
                valor = max(minimo, min(maximo, float(body[clave])))
                if clave in ("stall_min", "trash_keep_days"):
                    valor = int(valor)
                config.set_setting(clave, str(valor))
            except (TypeError, ValueError):
                pass
    for clave in ("qb_url", "qb_user", "qb_pass"):
        if clave in body:
            config.set_setting(clave, (body.get(clave) or "").strip())
    if "browser_notify" in body:
        config.set_setting("browser_notify", "1" if body["browser_notify"] else "0")
    if "abandon_meses" in body:
        try:
            config.set_setting("abandon_meses", str(max(0.5, min(60, float(body["abandon_meses"])))))
        except (TypeError, ValueError):
            pass
    for clave in ("hora_backup", "hora_snapshot", "hora_informe"):
        if clave in body:
            v = (body.get(clave) or "").strip()
            vale = v == ""
            if not vale:
                try:
                    hh, mm = v.split(":")
                    vale = len(v) == 5 and 0 <= int(hh) < 24 and 0 <= int(mm) < 60
                except (ValueError, AttributeError):
                    vale = False
            config.set_setting(clave, v if vale else "")
    if body.get("api_token_regenerate"):
        import secrets
        config.set_setting("api_token", secrets.token_urlsafe(24))
    return {"ok": True, "checks": checks}


@app.post("/api/libraries")
async def set_libraries(request: Request):
    body = await request.json()
    libs = body.get("libraries") or []
    for lib in libs:
        if lib.get("kind") == "music":
            continue        # la música no distingue audiencia
        if not lib.get("audience"):
            return {"ok": False, "detail": "cada ubicación necesita indicar si es infantil o de adultos"}
    unc = [l["path"] for l in libs if l["path"].startswith("//")]
    if unc:
        return {"ok": False,
                "detail": "Estas rutas son de red SMB y no se pueden usar directamente: "
                          + ", ".join(unc) +
                          ". Declara el recurso en «Carpetas de red», pulsa «Guardar y montar», "
                          "y usa después la ruta /mnt/<nombre> como biblioteca."}
    with config.connect() as conn:
        # OJO: nunca borrar y recrear; los ficheros apuntan a libraries.id.
        actuales = {r["path"]: dict(r) for r in conn.execute("SELECT * FROM libraries")}
        vistos = set()
        for lib in libs:
            path = lib["path"].rstrip("/")
            vistos.add(path)
            # la música no tiene distinción infantil/adulto: siempre adulto
            audiencia = "adult" if lib["kind"] == "music" else (lib.get("audience") or "adult")
            if path in actuales:
                prev = actuales[path]
                conn.execute(
                    "UPDATE libraries SET kind=?, label=?, audience=?, restructure=?, enabled=1"
                    " WHERE id=?",
                    (lib["kind"], lib.get("label") or prev["label"] or path,
                     audiencia, lib.get("restructure", prev["restructure"]), prev["id"]),
                )
            else:
                nuevo = conn.execute(
                    "INSERT INTO libraries(path, kind, label, audience, restructure, enabled)"
                    " VALUES (?,?,?,?,?,1)",
                    (path, lib["kind"], lib.get("label") or path,
                     audiencia, lib.get("restructure", 1)),
                ).lastrowid
                # si la ruta se retiró antes, su contenido vuelve al catálogo
                conn.execute(
                    "UPDATE files SET status='new', note=NULL WHERE root_id=?"
                    " AND status='ignored' AND note='biblioteca retirada'", (nuevo,))
        for path, prev in actuales.items():
            if path in vistos:
                continue
            conn.execute("UPDATE files SET status='ignored', note='biblioteca retirada'"
                         " WHERE root_id=?", (prev["id"],))
            conn.execute("DELETE FROM libraries WHERE id=?", (prev["id"],))
        conn.commit()
    return {"ok": True, "libraries": config.libraries()}


@app.get("/api/files")
def files(status: str = "", q: str = "", limit: int = 100, offset: int = 0):
    where, params = [], []
    if status:
        where.append("status IN (%s)" % ",".join("?" * len(status.split(","))))
        params += status.split(",")
    else:
        where.append("status != 'missing'")      # los borrados no salen en «Todos»
    if q:
        where.append("(name LIKE ? OR title LIKE ? OR path LIKE ?)")
        params += [f"%{q}%"] * 3
    clause = (" WHERE " + " AND ".join(where)) if where else ""
    with config.connect() as conn:
        total = conn.execute(f"SELECT COUNT(*) c FROM files{clause}", params).fetchone()["c"]
        rows = conn.execute(
            f"SELECT id, path, name, kind, status, title, year, season, episode,"
            f" confidence, target, note, provider FROM files{clause}"
            f" ORDER BY id LIMIT ? OFFSET ?", params + [limit, offset],
        ).fetchall()
    return {"total": total, "items": [dict(r) for r in rows]}


@app.get("/api/files/{file_id}")
def file_detail(file_id: int):
    with config.connect() as conn:
        row = conn.execute("SELECT * FROM files WHERE id=?", (file_id,)).fetchone()
    if not row:
        return JSONResponse({"error": "no existe"}, status_code=404)
    item = dict(row)
    try:
        item["payload"] = json.loads(item.get("payload") or "{}")
    except ValueError:
        item["payload"] = {}
    return item


@app.post("/api/files/{file_id}/candidates")
async def candidates(file_id: int, request: Request):
    body = await request.json()
    with config.connect() as conn:
        row = conn.execute("SELECT * FROM files WHERE id=?", (file_id,)).fetchone()
    if not row:
        return {"items": []}
    try:
        payload = json.loads(row["payload"] or "{}")
    except ValueError:
        payload = {}
    lib = scan.library_for(row["root_id"]) or {}
    kind = (body.get("kind") or payload.get("kind")
            or (lib.get("kind") if lib.get("kind") in ("movie", "series", "music")
                else ("movie" if row["kind"] == "video" else "music")))
    if kind == "anime":
        kind = "series"
    title = body.get("title") or payload.get("title") or row["title"] or row["name"]
    year = body.get("year") or row["year"]
    prov = Providers()
    return {"items": prov.search_candidates(kind, title, year)}


@app.post("/api/files/{file_id}/choose")
async def choose(file_id: int, request: Request):
    body = await request.json()
    cand = body.get("candidate") or {}
    if not cand.get("title"):
        return {"ok": False, "detail": "candidato inválido"}
    with config.connect() as conn:
        row = conn.execute("SELECT * FROM files WHERE id=?", (file_id,)).fetchone()
    if not row:
        return {"ok": False, "detail": "el fichero ya no existe"}
    prov = Providers()
    kind = cand.get("kind") or "movie"
    if cand.get("provider") == "tmdb":
        full = (prov.tmdb_search_movie(cand["title"], cand.get("year")) if kind == "movie"
                else prov.tmdb_search_tv(cand["title"], cand.get("year")))
    elif cand.get("provider") == "tvdb":
        tvdb_id = (cand.get("ids") or {}).get("tvdb") or ""
        full = (prov.tmdb_find(tvdb_id, "tvdb_id", "series")
                or prov.tvdb_series_by_id(tvdb_id))
    else:
        full = prov.tvmaze_search(cand["title"], cand.get("year"))
    payload = json.loads(json.dumps(cand))
    if full:
        payload.update({
            "ids": full.ids, "overview": full.overview or payload.get("overview"),
            "genres": full.genres, "runtime": full.runtime, "rating": full.rating,
            "poster": full.poster or payload.get("poster"), "fanart": full.fanart,
            "logo": full.logo, "seasons": full.seasons,
        })
    payload["kind"] = kind
    # el título del candidato puede traer el año: "The Paper (2025)" + 2025 -> "The Paper (2025) (2025)"
    if payload.get("year") and str(payload.get("title") or "").endswith(f"({payload['year']})"):
        payload["title"] = str(payload["title"])[: -len(f"({payload['year']})")].strip()
    # misma clave que la identificación automática: si no, la serie se parte en dos fichas
    ids = payload.get("ids") or {}
    if ids:
        media_key = f"{payload.get('provider') or 'manual'}:" + ",".join(
            f"{k}-{v}" for k, v in sorted(ids.items()))
    else:
        media_key = f"manual:{parse.title_key(str(payload.get('title') or ''))}"
    with config.connect() as conn:
        conn.execute(
            "UPDATE files SET status='matched', title=?, year=?, media_key=?, provider=?,"
            " confidence=1.0, payload=?, note='elegido manualmente', updated=? WHERE id=?",
            (payload.get("title"), payload.get("year"), media_key,
             payload.get("provider") or "manual",
             json.dumps(payload, ensure_ascii=False), time.time(), file_id),
        )
        # el resto de ficheros del mismo título adoptan la misma identificación
        conn.execute(
            "UPDATE files SET media_key=?, provider=?, payload=?, title=?, year=?"
            " WHERE id != ? AND path LIKE ? AND status IN ('matched','planned','review')",
            (media_key, payload.get("provider") or "manual",
             json.dumps(payload, ensure_ascii=False), payload.get("title"),
             payload.get("year"), file_id,
             os.path.dirname(row["path"]) + "/%"),
        )
        conn.commit()
        afectados = [r["id"] for r in conn.execute(
            "SELECT id FROM files WHERE path LIKE ?", (os.path.dirname(row["path"]) + "/%",))]
    plan_all = plan.plan_all(file_ids=afectados or [file_id])
    return {"ok": True, "plan": plan_all, "afectados": len(afectados) or 1}


@app.post("/api/files/{file_id}/ignore")
def ignore(file_id: int):
    with config.connect() as conn:
        conn.execute("UPDATE files SET status='ignored', updated=? WHERE id=?",
                     (time.time(), file_id))
        conn.commit()
    return {"ok": True}


@app.post("/api/files/{file_id}/season")
async def set_season(file_id: int, request: Request):
    body = await request.json()
    with config.connect() as conn:
        conn.execute("UPDATE files SET season=?, episode=?, status='matched' WHERE id=?",
                     (body.get("season"), body.get("episode"), file_id))
        conn.commit()
    return {"ok": True, "plan": plan.plan_all()}


@app.get("/api/ops")
def ops(limit: int = 100):
    with config.connect() as conn:
        rows = conn.execute("SELECT * FROM ops ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return {"items": [dict(r) for r in rows]}


@app.post("/api/undo/{op_id}")
def undo(op_id: int):
    return apply_mod.undo(op_id)


def _label_for(steps: list[str]) -> str:
    names = {"scan": "escaneo", "match": "análisis", "plan": "plan", "apply": "renombrado",
             "artwork": "artwork", "metadata": "metadatos"}
    return " + ".join(names.get(s, s) for s in steps)


@app.get("/api/servers")
def servers_list():
    return {"items": servers.masked()}


@app.post("/api/servers")
async def servers_save(request: Request):
    """Guarda la lista de servidores, probando cada uno antes."""
    body = await request.json()
    propuestos = body.get("servers") or []
    actuales = {(x["type"], x["url"]): x["token"] for x in servers.load()}
    for s in propuestos:
        # el token llega enmascarado desde la interfaz: se recupera el guardado
        if "•" in (s.get("token") or ""):
            clave = ("plex" if s.get("type") == "plex" else "jellyfin",
                     (s.get("url") or "").rstrip("/"))
            s["token"] = actuales.get(clave, "")
    checks, buenos = [], []
    for s in propuestos:
        if not (s.get("url") or s.get("token")):
            continue
        ok, detalle = servers.test(s)
        checks.append({"servidor": s.get("name") or s.get("type"), "ok": ok,
                       "detalle": detalle})
        if ok:
            buenos.append(s)
    servers.save(buenos)
    return {"ok": True, "guardados": len(buenos), "checks": checks}


@app.post("/api/servers/notify")
def servers_notify():
    """Refresca ahora todas las bibliotecas de los servidores configurados."""
    aviso = servers.notify_all()
    with config.connect(busy=3000) as conn:
        conn.execute("INSERT INTO ops(ts, action, src, dst, status, detail) VALUES (?,?,?,?,?,?)",
                     (time.time(), "refresco", "a petición", ", ".join(aviso) or "sin servidores",
                      "ok" if any(aviso.values()) else "error",
                      json.dumps(aviso, ensure_ascii=False)))
        conn.commit()
    return {"ok": bool(aviso), "resultado": aviso}


@app.post("/api/servers/test")
async def servers_test(request: Request):
    body = await request.json()
    ok, detalle = servers.test(body)
    return {"ok": ok, "detalle": detalle}


@app.get("/api/jobs")
def jobs_list():
    return {"items": jobs.list_jobs(), "version": config.version()}


@app.get("/api/jobs/{job_id}")
def job_detail(job_id: str):
    job = jobs.get(job_id)
    return job.as_dict() if job else JSONResponse({"error": "no existe"}, status_code=404)


@app.post("/api/jobs/{job_id}/cancel")
def job_cancel(job_id: str):
    return {"ok": jobs.cancel(job_id)}


@app.post("/api/reset")
async def reset(request: Request):
    """Desplanifica (planned→matched) o vacía la cola de nuevos."""
    body = await request.json()
    what = body.get("what") or "planned"
    with config.connect() as conn:
        if what == "planned":
            n = conn.execute(
                "UPDATE files SET status='matched', target=NULL, updated=? "
                "WHERE status IN ('planned','conflict')", (time.time(),)).rowcount
        elif what == "queue":
            n = conn.execute(
                "UPDATE files SET status='ignored', note='cola vaciada por el usuario',"
                " updated=? WHERE status='new'", (time.time(),)).rowcount
        else:
            return {"ok": False, "detail": "alcance desconocido"}
        conn.commit()
    config.journal({"action": f"reset-{what}", "src": "", "dst": "", "detail": str(n)})
    return {"ok": True, "files": n}


@app.get("/api/health")
def health():
    return {"ok": True, "ts": time.time()}


# --------------------------------------------------------------------- artwork
ART_FILES = {
    "poster": ("poster.jpg", ["poster.jpg", "folder.jpg", "cover.jpg"]),
    "fanart": ("fanart.jpg", ["fanart.jpg", "backdrop.jpg", "background.jpg"]),
    "logo": ("clearlogo.png", ["clearlogo.png", "logo.png"]),
}


def _media_dir(row) -> str:
    """Carpeta donde viven los metadatos del título (serie -> carpeta de la serie).

    Si el destino del plan aún no existe, se usa la carpeta actual del fichero.
    """
    path = row["target"] or row["path"]
    d = os.path.dirname(path)
    if row["season"] is not None and parse.is_season_folder(os.path.basename(d)):
        d = os.path.dirname(d)
    if not os.path.isdir(d):
        src = os.path.dirname(row["path"])
        if row["season"] is not None and parse.is_season_folder(os.path.basename(src)):
            src = os.path.dirname(src)
        if os.path.isdir(src):
            return src
    return d


_ART_CACHE: dict[tuple[str, str], tuple[float, str | None]] = {}
_ART_TTL = 120.0


SUFIJOS_ARTE = {"poster": ("-poster.jpg",), "fanart": ("-fanart.jpg",),
                "logo": ("-logo.png",), "banner": ("-banner.jpg",)}


def _suelta_cached(folder: str) -> bool:
    """¿La carpeta tiene varios títulos? Se memoriza como el resto del arte."""
    clave = ("suelta", folder)
    ahora = time.time()
    guardado = _ART_CACHE.get(clave)
    if guardado and ahora - guardado[0] < _ART_TTL:
        return bool(guardado[1])
    try:
        from .apply import es_carpeta_suelta
        valor = es_carpeta_suelta(folder)
    except Exception:  # noqa: BLE001
        valor = False
    _ART_CACHE[clave] = (ahora, valor)
    return valor


def _mapa_sueltas(raices) -> dict[str, bool]:
    """Carpetas que contienen más de un título, en una sola consulta y con caché."""
    clave = ("sueltas", tuple(sorted(raices)))
    ahora = time.time()
    guardado = _ART_CACHE.get(clave)
    if guardado and ahora - guardado[0] < _ART_TTL:
        return guardado[1]
    mapa: dict[str, set] = {}
    if raices:
        marcas = ",".join("?" * len(raices))
        try:
            with config.connect(busy=3000) as conn:
                for fila in conn.execute(
                        f"SELECT path, media_key FROM files WHERE root_id IN ({marcas})"
                        f" AND media_key IS NOT NULL", tuple(raices)):
                    mapa.setdefault(os.path.dirname(fila["path"]), set()).add(fila["media_key"])
        except Exception:  # noqa: BLE001
            mapa = {}
    resultado = {carpeta: len(titulos) > 1 for carpeta, titulos in mapa.items()}
    _ART_CACHE[clave] = (ahora, resultado)
    return resultado


def _arte_local(row, atype: str = "poster", sueltas: dict | None = None) -> str | None:
    """Arte del título: por fichero si la carpeta es compartida, si no por carpeta."""
    carpeta = _media_dir(row)
    es_suelta = (sueltas.get(carpeta, False) if sueltas is not None else _suelta_cached(carpeta))
    if es_suelta:
        base = os.path.splitext(row["path"])[0]
        for sufijo in SUFIJOS_ARTE.get(atype, ()):
            candidato = base + sufijo
            if os.path.exists(candidato):
                return candidato
    return _has_art_cached(carpeta, atype)


def _has_art_cached(folder: str, atype: str = "poster") -> str | None:
    """Igual que `_has_art` pero memorizada: cada stat sobre NFS cuesta milisegundos."""
    clave = (folder, atype)
    ahora = time.time()
    guardado = _ART_CACHE.get(clave)
    if guardado and ahora - guardado[0] < _ART_TTL:
        return guardado[1]
    valor = _has_art(folder, atype)
    _ART_CACHE[clave] = (ahora, valor)
    return valor


def _invalidate_art(folder: str) -> None:
    for clave in [k for k in _ART_CACHE if k[0] == folder]:
        _ART_CACHE.pop(clave, None)


def _has_art(folder: str, atype: str) -> str | None:
    for name in ART_FILES.get(atype, ("poster.jpg",))[1]:
        full = os.path.join(folder, name)
        if os.path.exists(full):
            return full
    return None


@app.get("/api/thumb")
def thumb(path: str):
    real = os.path.realpath(path)
    roots = [os.path.realpath(lib["path"]) for lib in config.libraries()]
    if not any(real.startswith(r + os.sep) for r in roots) or not os.path.isfile(real):
        return JSONResponse({"error": "ruta no permitida"}, status_code=403)
    return FileResponse(real, headers={"Cache-Control": "max-age=86400"})


ARTICLES = ("el ", "la ", "los ", "las ", "lo ", "un ", "una ", "unos ", "unas ",
            "the ", "a ", "an ")


def sort_title(text: str) -> str:
    """Clave de orden: sin acentos, sin artículos iniciales y en minúsculas."""
    t = parse.title_key(text or "")
    for art in ARTICLES:
        if t.startswith(art):
            return t[len(art):].strip()
    return t


def first_letter(sort_key: str) -> str:
    ch = (sort_key or " ")[:1]
    return ch.upper() if ch.isalpha() else "#"


@app.get("/api/library")
def library(kind: str = "", missing: int = 0, q: str = "", offset: int = 0,
            limit: int = 60, lib: int = 0, audience: str = "", letter: str = "",
            voto_min: float = 0, voto_max: float = 0, tag: str = ""):
    where = ["payload IS NOT NULL", "status NOT IN ('new','ignored','missing','unmatched','error')"]
    params: list = []
    if lib:
        where.append("root_id = ?")
        params.append(lib)
    elif audience:
        ids = config.library_ids_for_audience(audience)
        where.append(f"root_id IN ({','.join('?' * len(ids))})" if ids else "root_id = -1")
        params += ids
    if q:
        where.append("(title LIKE ? OR name LIKE ?)")
        params += [f"%{q}%"] * 2
    clause = " WHERE " + " AND ".join(where)
    with config.connect() as conn:
        rows = conn.execute(
            f"SELECT * FROM files{clause} ORDER BY title COLLATE NOCASE LIMIT 20000", params
        ).fetchall()
    libs = {lib["id"]: lib for lib in config.libraries()}
    with config.connect(busy=2000) as conn:
        arte_carpetas = {r["path"]: (r["poster"], int(r["ts"] or 0))
                         for r in conn.execute("SELECT path, poster, ts FROM folder_art")}
    sueltas = _mapa_sueltas({f["root_id"] for f in rows})
    musica_activa = config.get_setting("music_enabled", "1") == "1"
    extra_keys: set[str] = set()
    if q:
        with config.connect(busy=2000) as conn:
            for r in conn.execute(
                    "SELECT DISTINCT media_key FROM files WHERE media_key IS NOT NULL"
                    " AND (people LIKE ? OR genres LIKE ?)", (f"%{q}%", f"%{q}%")):
                extra_keys.add(r["media_key"])
    groups: dict = {}
    for row in rows:
        try:
            payload = json.loads(row["payload"] or "{}")
        except ValueError:
            continue
        k = payload.get("kind") or ("music" if row["kind"] == "music" else "movie")
        if k == "anime":
            k = "series"
        if k == "music" and not musica_activa:
            continue
        if kind and k != kind:
            continue
        folder = _media_dir(row)
        titulo_tarjeta = payload.get("title") or row["title"] or row["name"]
        if k == "music":
            # la tarjeta y la agrupación son el álbum, no la pista
            titulo_tarjeta = payload.get("album") or row["title"] or titulo_tarjeta
            key = f"music|{parse.title_key(str(titulo_tarjeta))}"
        else:
            # la clave canónica del título manda: así «Scrubs» y «Scrubs (2026)»
            # (mismo TMDB) no se separan en dos fichas
            key = row["media_key"] or (f"{k}|{parse.title_key(str(titulo_tarjeta))}|"
                                        f"{payload.get('year') or row['year']}")
        if key in groups:
            groups[key]["files"] += 1
            if row["season"] is not None:
                groups[key]["seasons"].add(row["season"])
            continue
        # índice del escaneo solo si la carpeta es del título; si es compartida, por fichero
        if (folder in arte_carpetas and arte_carpetas[folder][0]
                and not sueltas.get(folder, False)):
            nombre, sello = arte_carpetas[folder]
            local = os.path.join(folder, nombre)
        else:
            local = _arte_local(row, "poster", sueltas)
            sello = int(os.path.getmtime(local)) if local else 0
        remote = payload.get("poster")
        if remote and "/original/" in remote:
            remote = remote.replace("/original/", "/w342/")
        esperados = 0
        for est in (payload.get("seasons") or []):
            if not est.get("episodes"):
                continue
            # los especiales (temporada 0) no cuentan como episodios que faltan
            if est.get("season") == 0:
                continue
            esperados += int(est["episodes"])
        groups[key] = {
            "id": row["id"],
            "esperados": esperados,
            "serie_estado": payload.get("series_status"),
            "title": titulo_tarjeta,
            "year": payload.get("year") or row["year"],
            "kind": k,
            "status": row["status"],
            "season": row["season"],
            "episode": row["episode"],
            "files": 1,
            "seasons": {row["season"]} if row["season"] is not None else set(),
            "poster": (f"/api/thumb?path={quote(local, safe='')}&v={sello}"
                       if local else remote),
            "has_poster": bool(local),
            "media_key": row["media_key"],
            "ids": payload.get("ids") or {},
            "rating": payload.get("rating"),
            "library": (libs.get(row["root_id"]) or {}).get("label", ""),
            "library_id": row["root_id"],
            "audience": (libs.get(row["root_id"]) or {}).get("audience", "adult"),
            "folder": folder,
        }

    items = []
    for g in groups.values():
        if missing and g["has_poster"]:
            continue
        if g.get("kind") in ("series", "anime"):
            esperados = g.get("esperados") or 0
            presentes = g.get("files") or 0
            estado = (g.get("serie_estado") or "").lower()
            finalizada = estado in ("ended", "canceled")
            if not esperados:
                g["completa"] = None          # sin datos del proveedor
            else:
                g["completa"] = presentes >= esperados
            g["finalizada"] = finalizada if estado else None
            g["faltan"] = max(0, esperados - presentes)
        seasons = sorted(s for s in g.pop("seasons") if s is not None)
        g["seasons"] = seasons
        g["episodes"] = g["files"]
        items.append(g)

    if q:
        needle = parse.title_key(q)
        items = [i for i in items
                 if needle in parse.title_key(i["title"] or "")
                 or needle in sort_title(i["title"])
                 or i.get("media_key") in extra_keys]
    for it in items:
        it["sort"] = sort_title(it["title"])
        it["letter"] = first_letter(it["sort"])
    items.sort(key=lambda i: (i["letter"] == "#", i["sort"], i["year"] or 0))

    letters: dict[str, int] = {}
    for it in items:
        letters[it["letter"]] = letters.get(it["letter"], 0) + 1

    if letter:
        want = letter.upper()
        items = [i for i in items if i["letter"] == want]
    etiquetas = extras2.etiquetas_mapa()
    for it in items:
        it["tags"] = etiquetas.get(it.get("media_key") or "", [])
    if tag:
        items = [i for i in items if any(t["nombre"] == tag for t in i["tags"])]
    if voto_min:
        items = [i for i in items if (i.get("rating") or 0) >= voto_min]
    if voto_max:
        items = [i for i in items if i.get("rating") is not None and i["rating"] <= voto_max]

    total = len(items)
    page = items[offset:offset + limit]
    return {"total": total, "items": page, "offset": offset,
            "missing": sum(1 for i in items if not i["has_poster"]),
            "letters": letters, "alphabet_total": sum(letters.values())}


@app.get("/api/files/{file_id}/artwork")
def artwork_candidates(file_id: int, type: str = "poster"):
    with config.connect() as conn:
        row = conn.execute("SELECT * FROM files WHERE id=?", (file_id,)).fetchone()
    if not row:
        return {"items": []}
    try:
        payload = json.loads(row["payload"] or "{}")
    except ValueError:
        payload = {}
    kind = payload.get("kind") or ("music" if row["kind"] == "music" else "movie")
    ids = payload.get("ids") or {}
    from . import artwork as art
    return {"items": art.candidates(Providers(), kind, ids, type),
            "current": _has_art(_media_dir(row), type)}


@app.post("/api/files/{file_id}/artwork")
async def set_artwork(file_id: int, request: Request):
    body = await request.json()
    atype = body.get("type") or "poster"
    url = (body.get("url") or "").strip()
    if atype not in ART_FILES or not url.startswith("http"):
        return {"ok": False, "detail": "petición inválida"}
    with config.connect() as conn:
        row = conn.execute("SELECT * FROM files WHERE id=?", (file_id,)).fetchone()
    if not row:
        return {"ok": False, "detail": "fichero desconocido"}
    folder = _media_dir(row)
    os.makedirs(folder, exist_ok=True)
    dest = os.path.join(folder, ART_FILES[atype][0])
    if os.path.exists(dest):
        backup = f"{dest}.bak-{int(time.time())}"
        try:
            os.replace(dest, backup)
        except OSError as exc:
            return {"ok": False, "detail": f"no se pudo apartar la anterior: {exc}"}
    from .providers import download
    from pathlib import Path
    if not download(url, Path(dest)):
        return {"ok": False, "detail": "no se pudo descargar la imagen"}
    _invalidate_art(folder)
    with config.connect() as conn:
        conn.execute(
            "INSERT INTO ops(ts, action, src, dst, status, detail) VALUES (?,?,?,?,?,?)",
            (time.time(), "artwork", url, dest, "ok", atype),
        )
        conn.commit()
    config.journal({"action": "artwork", "src": url, "dst": dest})
    return {"ok": True, "path": dest}


# --------------------------------------------------------------- ignorar título
@app.post("/api/files/{file_id}/ignore-title")
async def ignore_title(file_id: int, request: Request):
    """Ignora el título completo (todas sus copias y episodios futuros)."""
    with config.connect() as conn:
        row = conn.execute("SELECT * FROM files WHERE id=?", (file_id,)).fetchone()
    if not row:
        return {"ok": False, "detail": "fichero desconocido"}
    payload = json.loads(row["payload"] or "{}")
    kind = payload.get("kind") or ("music" if row["kind"] == "music" else "movie")
    title = payload.get("title") or row["title"] or ""
    year = payload.get("year") or row["year"]
    key = f"{kind}|{parse.title_key(title)}|{year or ''}"
    with config.connect() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO ignored_titles(key,title,kind,media_key,ts)"
            " VALUES (?,?,?,?,?)",
            (key, title, kind, row["media_key"], time.time()),
        )
        n = conn.execute(
            "UPDATE files SET status='ignored', note='título ignorado'"
            " WHERE media_key=? OR (lower(title)=lower(?) AND (year=? OR year IS NULL))",
            (row["media_key"], title, year),
        ).rowcount
        conn.commit()
    config.journal({"action": "ignore-title", "src": title, "dst": key})
    return {"ok": True, "files": n}


@app.get("/api/ignored")
def ignored_list():
    with config.connect() as conn:
        rows = conn.execute("SELECT * FROM ignored_titles ORDER BY ts DESC").fetchall()
    return {"items": [dict(r) for r in rows]}


@app.post("/api/ignored/restore")
async def ignored_restore(request: Request):
    body = await request.json()
    key = body.get("key") or ""
    with config.connect() as conn:
        row = conn.execute("SELECT * FROM ignored_titles WHERE key=?", (key,)).fetchone()
        if not row:
            return {"ok": False, "detail": "no existe"}
        conn.execute("DELETE FROM ignored_titles WHERE key=?", (key,))
        n = conn.execute(
            "UPDATE files SET status='new', media_key=NULL, target=NULL, payload=NULL"
            " WHERE status='ignored' AND (media_key=? OR lower(title)=lower(?))",
            (row["media_key"], row["title"]),
        ).rowcount
        conn.commit()
    return {"ok": True, "files": n}


# ------------------------------------------------------------------- temas
@app.post("/api/files/{file_id}/theme")
def fetch_theme(file_id: int):
    from . import theme as theme_mod
    with config.connect() as conn:
        row = conn.execute("SELECT * FROM files WHERE id=?", (file_id,)).fetchone()
    if not row:
        return {"ok": False, "detail": "fichero desconocido"}
    payload = json.loads(row["payload"] or "{}")
    name = theme_mod.write_theme(payload, _media_dir(row), force=True)
    return {"ok": bool(name), "file": name,
            "detail": "" if name else "sin tema disponible en las fuentes"}


# ------------------------------------------------------------ ficha de título
DETAILS_TTL = 24 * 3600


def _details_cache_get(key: str):
    with config.connect() as conn:
        row = conn.execute("SELECT value, ts FROM details_cache WHERE key=?", (key,)).fetchone()
    if not row or time.time() - (row["ts"] or 0) > DETAILS_TTL:
        return None
    try:
        return json.loads(row["value"])
    except ValueError:
        return None


def _details_cache_put(key: str, value: dict) -> None:
    with config.connect() as conn:
        conn.execute("INSERT OR REPLACE INTO details_cache(key,value,ts) VALUES (?,?,?)",
                     (key, json.dumps(value, ensure_ascii=False), time.time()))
        conn.commit()


def _state_of(fila) -> str:
    """Estado que ve el usuario: con datos del episodio ya cuenta como scrapeado."""
    mapa = {"applied": "scrapeado", "ok": "scrapeado", "planned": "identificado",
            "matched": "identificado", "review": "pendiente", "unmatched": "pendiente",
            "ignored": "ignorado", "duplicate": "duplicado", "conflict": "conflicto",
            "missing": "perdido", "new": "pendiente", "error": "error"}
    estado = mapa.get(fila["status"], fila["status"])
    if estado in ("identificado", "scrapeado"):
        try:
            datos = json.loads(fila["payload"] or "{}")
        except ValueError:
            datos = {}
        if datos.get("episode_overview") or datos.get("episode_airdate"):
            return "scrapeado"
    return estado


# ------------------------------------------------------- Radarr / Sonarr
# ------------------------------------------------------- selección de la rejilla
@app.post("/api/files/check")
async def check_many(request: Request):
    """Revisa las carpetas de los títulos elegidos buscando ficheros nuevos o cambiados."""
    body = await request.json()
    ids = [int(x) for x in body.get("ids") or []]
    if not ids:
        return {"ok": False, "detalle": "sin títulos"}
    job = jobs.start("check", f"comprobar {len(ids)} título(s)", ["check"],
                     {"file_ids": ids}, 0, bool(body.get("queue")))
    return {"ok": True, "job": job.as_dict()}


@app.get("/api/files/purge/preview")
def purge_preview(ids: str = ""):
    if config.get_setting("delete_enabled", "0") != "1":
        return {"ok": False, "detalle": "el borrado está desactivado en Ajustes"}
    lista = [int(x) for x in ids.split(",") if x.strip().isdigit()]
    if not lista:
        return {"ok": False, "detalle": "sin títulos"}
    return {"ok": True, "items": purge.previsualizar(lista)}


@app.post("/api/files/purge")
async def purge_files(request: Request):
    body = await request.json()
    ids = [int(x) for x in body.get("ids") or []]
    if not ids:
        return {"ok": False, "detalle": "sin títulos"}
    return purge.ejecutar(ids, body.get("mode") or "trash")


@app.post("/api/files/reidentify")
async def reidentify_files(request: Request):
    """Borra los datos de identificación de los títulos elegidos y los empareja de nuevo."""
    body = await request.json()
    ids = [int(x) for x in body.get("ids") or []]
    if not ids:
        return {"ok": False, "detalle": "sin títulos"}
    marcas = ",".join("?" * len(ids))
    with config.connect(busy=5000) as conn:
        conn.execute(f"UPDATE files SET status='new', payload=NULL, media_key=NULL,"
                     f" confidence=0, target=NULL WHERE id IN ({marcas})", ids)
        conn.commit()
    job = jobs.start("pipeline", f"reidentificar {len(ids)} título(s)",
                     ["match", "episodes", "plan"], {"file_ids": ids}, limit=0, queue=False)
    return {"ok": True, "job": job.as_dict()}


@app.get("/api/arr")
def arr_list():
    return {"items": arr.load()}


@app.post("/api/arr")
async def arr_save(request: Request):
    body = await request.json()
    items = body.get("items") or []
    pruebas = []
    for item in items:
        if (item.get("url") or "").strip() and (item.get("api_key") or "").strip():
            inst = {"url": item["url"].strip().rstrip("/"), "api_key": item["api_key"].strip()}
            pruebas.append({"nombre": item.get("nombre"), **arr.test(inst)})
    return {"ok": True, "items": arr.save(items), "pruebas": pruebas}


@app.post("/api/arr/test")
async def arr_test(request: Request):
    body = await request.json()
    inst = arr.get(body.get("id")) if body.get("id") else None
    if not inst:
        inst = {"url": (body.get("url") or "").rstrip("/"), "api_key": body.get("api_key") or ""}
    if not inst.get("url") or not inst.get("api_key"):
        return {"ok": False, "detalle": "faltan URL o clave"}
    return arr.test(inst)


@app.get("/api/arr/{inst_id}/options")
def arr_options(inst_id: str):
    inst = arr.get(inst_id)
    if not inst:
        return {"ok": False, "detalle": "instancia desconocida"}
    return arr.options(inst)


@app.post("/api/arr/lookup")
async def arr_lookup(request: Request):
    body = await request.json()
    inst = arr.get(body.get("id"))
    if not inst:
        return {"ok": False, "detalle": "instancia desconocida"}
    term = (body.get("term") or "").strip()
    if not term:
        return {"ok": True, "items": []}
    return {"ok": True, "items": arr.lookup(inst, term)}


@app.post("/api/arr/cancel")
async def arr_cancel(request: Request):
    """Anula una petición ya enviada: para la descarga y borra el título del programa."""
    body = await request.json()
    inst = arr.get(body.get("id"))
    if not inst:
        return {"ok": False, "detalle": "instancia desconocida"}
    arr_id = body.get("arr_id")
    if not arr_id:
        return {"ok": False, "detalle": "falta el identificador del título"}
    resultado = arr.cancel(inst, arr_id, body.get("kind") or "movie")
    with config.connect(busy=3000) as conn:
        conn.execute("INSERT INTO ops(ts, action, src, dst, status, detail) VALUES (?,?,?,?,?,?)",
                     (time.time(), "peticion anulada", body.get("titulo") or str(arr_id),
                      f"{inst.get('nombre')} · {inst['kind']}",
                      "ok" if resultado.get("ok") else "error",
                      json.dumps(resultado, ensure_ascii=False)))
        conn.commit()
    return resultado


@app.post("/api/arr/request")
async def arr_request(request: Request):
    body = await request.json()
    inst = arr.get(body.get("id"))
    if not inst:
        return {"ok": False, "detalle": "instancia desconocida"}
    cand = body.get("candidate") or {}
    if not cand.get("title"):
        return {"ok": False, "detalle": "falta el título"}
    temporadas = body.get("seasons")
    if temporadas is not None:
        try:
            temporadas = [int(x) for x in temporadas]
        except (TypeError, ValueError):
            temporadas = None
    resultado = arr.request(inst, cand, temporadas,
                            folder=(body.get("folder") or "").strip() or None,
                            profile_id=body.get("profile_id") or None,
                            monitored=body.get("monitored", True) is not False)
    with config.connect(busy=3000) as conn:
        conn.execute(
            "INSERT INTO ops(ts, action, src, dst, status, detail) VALUES (?,?,?,?,?,?)",
            (time.time(), "peticion",
             f"{cand.get('title')} ({cand.get('year') or 's/a'})",
             f"{inst.get('nombre')} · {inst['kind']}",
             "ok" if resultado.get("ok") else "error",
             json.dumps({**resultado, "seasons": temporadas}, ensure_ascii=False)))
    return resultado


@app.get("/api/space")
def space():
    """Ocupación por biblioteca y títulos más pesados."""
    return insights.espacio()


@app.get("/api/space/history")
def space_history(days: int = 90):
    """Evolución del espacio y estimación de días restantes."""
    return insights2.evolucion(max(2, min(365, days)))


@app.post("/api/space/snapshot")
def space_snapshot():
    return insights2.snapshot_espacio()


@app.get("/api/junk")
def junk_list():
    """Último resultado del rastreo de residuos."""
    if not _JUNK["data"]:
        return {"ok": False, "calculando": True, "detalle": "Pulsa «Buscar residuos»"}
    return _JUNK["data"]


@app.post("/api/junk/scan")
def junk_scan():
    _JUNK["data"] = None
    return jobs.start("junk", "buscar residuos", ["junk"], {}, limit=5000, queue=False).as_dict()


@app.post("/api/junk/trash")
async def junk_trash(request: Request):
    body = await request.json()
    return insights2.mover_residuos(body.get("paths") or [])


@app.get("/api/search")
def global_search(q: str = ""):
    """Búsqueda global: títulos, personas y ficheros."""
    return insights2.buscar(q)


@app.get("/api/faltantes/pending")
def faltantes_pending():
    """Series con episodios pendientes, para pedirlas en bloque a Sonarr."""
    filas = insights2.pendientes_sonarr()
    return {"ok": True, "total": len(filas), "items": filas}


@app.post("/api/faltantes/bulk")
async def faltantes_bulk(request: Request):
    body = await request.json()
    ids = [int(x) for x in (body.get("file_ids") or [])] or None
    n = len(ids) if ids else len(insights2.pendientes_sonarr())
    return jobs.start("faltantes_bulk", f"faltantes a Sonarr ({n})", ["faltantes"],
                      {"file_ids": ids}, limit=0, queue=False).as_dict()


@app.post("/api/subtitles/es")
async def subs_es(request: Request):
    body = await request.json()
    limite = max(1, min(2000, int(body.get("limit") or 200)))
    return jobs.start("subs_es", f"subtítulos en español ({limite})", ["subs_es"], {},
                      limit=limite, queue=False).as_dict()


@app.post("/api/report/send")
def report_send():
    return _enviar_informe()


@app.get("/api/cleanup")
def cleanup(meses: int = 12):
    """Candidatos a limpieza según lo visto en Plex (no borra nada)."""
    return insights.limpieza(max(1, min(120, meses)))


@app.post("/api/cleanup/refresh")
def cleanup_refresh():
    """Recalcula en segundo plano lo visto en Plex, Jellyfin y Emby."""
    return jobs.start("watch", "actualizar lo visto", ["watch"], {}, limit=1, queue=False).as_dict()


@app.get("/api/duplicates/disk")
def duplicates_disk():
    """Ficheros repetidos por tamaño, con lo que se recuperaría."""
    return insights.duplicados()


@app.get("/api/languages")
def languages():
    """Resumen de idiomas analizados hasta ahora."""
    return insights.idiomas_resumen()


@app.post("/api/languages/scan")
def languages_scan():
    """Lanza el análisis ffprobe de los ficheros que faltan."""
    return insights.idiomas()


@app.post("/api/arr/retry")
def arr_retry():
    """Pide a Radarr/Sonarr que reprocesen la cola (reintento de importación)."""
    return {"ok": True, "instancias": arr.reintentar()}


@app.get("/api/backups")
def backups_list():
    return {"ok": True, "items": backup.listar()}


@app.post("/api/backups")
def backups_create():
    return backup.crear()


@app.get("/api/backups/{nombre}")
def backups_download(nombre: str):
    ruta = backup.ruta(nombre)
    if not ruta:
        return JSONResponse({"error": "no existe"}, status_code=404)
    return FileResponse(ruta, filename=nombre)


@app.get("/api/config/export")
def config_export():
    datos = backup.exportar_config()
    return JSONResponse(datos, headers={
        "Content-Disposition": 'attachment; filename="mediascraper-config.json"'})


@app.post("/api/config/import")
async def config_import(request: Request):
    datos = await request.json()
    return backup.importar_config(datos)


@app.get("/api/arr/health")
def arr_health():
    """Cola real, bloqueos y espacio libre de Radarr/Sonarr."""
    return arr.salud()


@app.get("/api/upcoming")
def upcoming(days: int = 14):
    """Estrenos de los próximos días (calendario de Sonarr y Radarr)."""
    return arr.calendario(max(1, min(60, days)))


def _pedir_faltantes(tvdb, tmdb) -> dict:
    """Prueba las instancias de Sonarr hasta dar con la serie y lanza la búsqueda."""
    for inst in [x for x in arr.load(mask=False) if x["kind"] == "sonarr"]:
        resultado = arr.faltantes(inst, tvdb, tmdb)
        resultado["instancia"] = inst.get("nombre")
        if resultado.get("ok") or not resultado.get("falta_alta"):
            return resultado
    return {"ok": False, "detalle": "La serie no está en Sonarr", "falta_alta": True}


@app.post("/api/arr/missing")
async def arr_missing(request: Request):
    """Lanza en Sonarr la búsqueda de episodios que faltan.

    Sin `id` se prueban todas las instancias de Sonarr hasta dar con la serie.
    """
    body = await request.json()
    inst_id = body.get("id")
    if inst_id:
        inst = arr.get(inst_id)
        candidatas = [inst] if inst else []
    else:
        candidatas = [x for x in arr.load(mask=False) if x["kind"] == "sonarr"]
    if not candidatas:
        return {"ok": False, "detalle": "No hay ninguna instancia de Sonarr configurada"}
    ultimo: dict = {"ok": False, "detalle": "Sin Sonarr que responda"}
    for inst in candidatas:
        resultado = arr.faltantes(inst, body.get("tvdb"), body.get("tmdb"))
        if resultado.get("ok") or not resultado.get("falta_alta"):
            resultado["instancia"] = inst.get("nombre")
            ultimo = resultado
            break
        ultimo = resultado
    if body.get("titulo"):
        with config.connect(busy=3000) as conn:
            conn.execute("INSERT INTO ops(ts, action, src, dst, status, detail) VALUES (?,?,?,?,?,?)",
                         (time.time(), "faltantes",
                          f"{body.get('titulo')} (T{','.join(str(x) for x in ultimo.get('faltan') or [])})",
                          f"{(ultimo.get('instancia') or 'Sonarr')} · sonarr",
                          "ok" if ultimo.get("ok") else "error",
                          json.dumps(ultimo, ensure_ascii=False)))
            conn.commit()
    return ultimo


@app.post("/api/notify/test")
def notify_test():
    """Envía un aviso de prueba por Apprise."""
    return jobs.probar_aviso()


@app.get("/api/person/{pid}")
def person_sheet(pid: int):
    """Ficha de una persona: biografía, filmografía y presencia en la biblioteca."""
    from .providers import Providers
    prov = Providers()
    datos = prov.person(str(pid))
    if not datos:
        return {"ok": False, "detail": "no se encontró a esa persona"}
    # ids de TMDB presentes en la biblioteca, para marcar cada título
    con_bib = set()
    with config.connect(busy=3000) as conn:
        for r in conn.execute("SELECT payload FROM files WHERE payload IS NOT NULL"):
            try:
                ids = json.loads(r["payload"] or "{}").get("ids") or {}
                if ids.get("tmdb"):
                    con_bib.add(str(ids["tmdb"]))
            except ValueError:
                continue
    for c in datos["credits"]:
        c["en_biblioteca"] = str(c["id"]) in con_bib
    return {"ok": True, **datos}


@app.get("/api/title/{file_id}")
def title_sheet(file_id: int, force: int = 0):
    """Ficha completa: datos, reparto, equipo y estado de cada episodio."""
    with config.connect() as conn:
        row = conn.execute("SELECT * FROM files WHERE id=?", (file_id,)).fetchone()
    if not row:
        return JSONResponse({"error": "no existe"}, status_code=404)
    payload = json.loads(row["payload"] or "{}")
    kind = payload.get("kind") or ("music" if row["kind"] == "music" else "movie")
    ids = payload.get("ids") or {}
    tmdb_id = ids.get("tmdb")

    details: dict = {}
    if tmdb_id:
        ck = f"{kind}:{tmdb_id}"
        if not force:
            details = _details_cache_get(ck) or {}
        if not details:
            prov = Providers()
            details = (prov.tv_full(tmdb_id) if kind != "movie" else prov.movie_full(tmdb_id)) or {}
            if details:
                _details_cache_put(ck, details)

    # --- episodios de esta serie / fichero único
    media_key = row["media_key"]
    with config.connect() as conn:
        files = (conn.execute("SELECT * FROM files WHERE media_key=? ORDER BY season, episode",
                              (media_key,)).fetchall() if media_key else [row])
    # los ficheros borrados (status 'missing') ya no son episodios de la serie
    vivos = [f for f in files if f["status"] != "missing"]
    if vivos:
        files = vivos
    elif row["status"] != "missing":
        files = [row]
    STATUS_MAP = {
        "applied": "scrapeado", "ok": "scrapeado", "planned": "identificado",
        "matched": "identificado", "review": "pendiente", "unmatched": "pendiente",
        "ignored": "ignorado", "duplicate": "duplicado", "conflict": "conflicto",
        "missing": "perdido", "new": "pendiente", "error": "error",
    }
    by_season: dict[int, list] = {}
    for f in files:
        s_ = f["season"] if f["season"] is not None else 0
        by_season.setdefault(s_, []).append({
            "file_id": f["id"],
            "episode": f["episode"],
            "name": f["name"],
            "title": match.episode_title_of(json.loads(f["payload"] or "{}"),
                                            f["name"], f["episode"]),
            "status": f["status"],
            "state": _state_of(f),
            "path": f["path"],
        })

    seasons_out = []
    counts = {"scrapeado": 0, "identificado": 0, "pendiente": 0, "faltante": 0}
    expected = {s["season"]: s["episodes"] for s in details.get("seasons", [])
                if s.get("season") is not None}
    # Los especiales (temporada 0) solo cuentan si hay ficheros de ellos.
    if by_season.get(0) is None:
        expected.pop(0, None)
    for snum in sorted(set(list(by_season.keys()) + list(expected.keys()))):
        eps = by_season.get(snum, [])
        have = {e["episode"] for e in eps if e["episode"] is not None}
        total = max([expected.get(snum) or 0] + [max(have) if have else 0])
        missing = [n for n in range(1, total + 1) if n not in have]
        for n in missing:
            eps.append({"file_id": None, "episode": n, "name": "", "title": "",
                        "status": "absent", "state": "faltante", "path": ""})
        eps.sort(key=lambda e: (e["episode"] is None, e["episode"] or 0))
        for e in eps:
            counts[e["state"]] = counts.get(e["state"], 0) + 1
        seasons_out.append({"season": snum, "expected": total, "episodes": eps})

    folder = _media_dir(row)
    local_art = {}
    for atype in ("poster", "fanart", "logo"):
        found = _has_art_cached(folder, atype)
        local_art[atype] = (f"/api/thumb?path={quote(found, safe='')}&v={int(os.path.getmtime(found))}"
                            if found else None)

    return {
        "file_id": row["id"],
        "media_key": row["media_key"],
        "kind": kind,
        "payload": payload,
        "details": details,
        "local": local_art,
        "seasons": seasons_out,
        "counts": counts,
        "library": (scan.library_for(row["root_id"]) or {}).get("label", ""),
        "path": row["path"],
        "target": row["target"],
        "status": row["status"],
    }


@app.post("/api/files/{file_id}/rename")
async def rename_title(file_id: int, request: Request):
    """Renombra este título según la plantilla, aunque su biblioteca sea «No renombrar»."""
    if config.get_setting("renaming_enabled", "1") != "1":
        return {"ok": False, "detail": "el renombrado está desactivado en Ajustes"}
    body = await request.json() if await request.body() else {}
    with config.connect() as conn:
        row = conn.execute("SELECT * FROM files WHERE id=?", (file_id,)).fetchone()
    if not row:
        return {"ok": False, "detail": "no existe"}
    if not row["payload"]:
        return {"ok": False, "detail": "el título no está identificado"}
    lib = scan.library_for(row["root_id"])
    if not lib:
        return {"ok": False, "detail": "biblioteca desconocida"}
    payload = json.loads(row["payload"])
    kind = payload.get("kind") or "movie"
    if kind == "music":
        dst = plan.music_target(lib, row, payload)
    elif kind in ("series", "anime"):
        dst = plan.series_target(lib, row, payload)
    else:
        dst = plan.movie_target(lib, row, payload, set())
    if not dst:
        return {"ok": False, "detail": "no se pudo calcular el destino (¿temporada desconocida?)"}
    if os.path.normpath(dst) == os.path.normpath(row["path"]):
        return {"ok": True, "detail": "ya está en su sitio", "target": dst}
    with config.connect() as conn:
        conn.execute("UPDATE files SET target=?, status='planned' WHERE id=?", (dst, file_id))
        conn.commit()
    if body.get("apply"):
        config.set_setting("mode", "apply")
        job = jobs.start("pipeline", "renombrado de un título", ["apply"],
                         {"file_ids": [file_id]}, limit=1, queue=False)
        return {"ok": True, "job": job.as_dict(), "target": dst}
    return {"ok": True, "target": dst}


@app.post("/api/files/{file_id}/check")
def check_title(file_id: int):
    """Revisa solo la carpeta de este título, como tarea visible en el lateral."""
    with config.connect(busy=3000) as conn:
        row = conn.execute("SELECT * FROM files WHERE id=?", (file_id,)).fetchone()
    if not row:
        return {"ok": False, "detail": "no existe"}
    job = jobs.start("check", f"comprobar {row['title'] or row['name'][:30]}",
                     ["check"], {"file_id": file_id}, 0, False)
    return {"ok": True, "job": job.id}


@app.post("/api/files/{file_id}/refresh")
def refresh_title(file_id: int):
    """Vuelve a identificar el título y recarga su ficha desde cero."""
    with config.connect() as conn:
        row = conn.execute("SELECT * FROM files WHERE id=?", (file_id,)).fetchone()
    if not row:
        return {"ok": False, "detail": "no existe"}
    payload = json.loads(row["payload"] or "{}")
    kind = payload.get("kind") or "movie"
    title = payload.get("title") or row["title"] or row["name"]
    year = payload.get("year") or row["year"]
    ids = payload.get("ids") or {}

    key = f"{kind}|{parse.title_key(title)}|{year or ''}|{config.LANG}"
    with config.connect() as conn:
        conn.execute("DELETE FROM match_cache WHERE key=?", (key,))
        if ids.get("tmdb"):
            conn.execute("DELETE FROM details_cache WHERE key=?", (f"{kind}:{ids['tmdb']}",))
        conn.commit()

    prov = Providers()
    res = match.identify(prov, "movie" if kind == "movie" else kind, title, year)
    if not res:
        return {"ok": False, "detail": "sin coincidencia; usa «Re-identificar»"}
    new_payload = __import__("dataclasses").asdict(res)
    with config.connect() as conn:
        conn.execute(
            "UPDATE files SET payload=?, title=?, year=?, media_key=?, provider=?,"
            " confidence=?, updated=? WHERE media_key=? OR id=?",
            (json.dumps(new_payload, ensure_ascii=False), res.title, res.year,
             res.media_key, res.provider, res.score, time.time(),
             row["media_key"], file_id),
        )
        conn.commit()
    plan.plan_all(file_ids=None)
    return {"ok": True, "title": res.title, "year": res.year}


@app.post("/api/episodes/scrape")
async def scrape_episodes(request: Request):
    """Scrapea los episodios indicados: metadatos y artwork en su carpeta actual."""
    body = await request.json()
    ids = [int(i) for i in (body.get("titles") or [])]
    if not ids:
        return {"ok": False, "detail": "sin episodios seleccionados"}
    job = jobs.start("pipeline", f"scrapeo de {len(ids)} episodios", ["episodes", "metadata"],
                     {"file_ids": ids}, limit=10000, queue=bool(body.get("queue")))
    return {"ok": True, "job": job.as_dict()}


# ------------------------------------------------------------- duplicados
RES_RANK = {"2160p": 4, "1080p": 3, "720p": 2, "480p": 1}


def _quality(name: str, size: int | None) -> dict:
    low = name.lower()
    res = next((r for r in RES_RANK if r in low), "?")
    fuente = next((f for f in ("remux", "bluray", "bdrip", "web-dl", "webrip", "hdtv")
                   if f in low), "?")
    codec = next((c for c in ("x265", "hevc", "x264", "av1") if c in low), "?")
    return {"resolucion": res, "fuente": fuente, "codec": codec,
            "mb": round((size or 0) / 1048576), "puntos": RES_RANK.get(res, 0) * 10}


@app.get("/api/duplicates")
def duplicates(offset: int = 0, limit: int = 50):
    """Grupos de títulos repetidos con comparación de calidad."""
    with config.connect(busy=2000) as conn:
        rows = conn.execute(
            "SELECT id, path, name, size, status, title, year, season, episode, payload "
            "FROM files WHERE status IN ('duplicate','planned','ok','applied','matched')"
        ).fetchall()
    grupos: dict[str, dict] = {}
    for r in rows:
        try:
            payload = json.loads(r["payload"] or "{}")
        except ValueError:
            continue
        title = payload.get("title") or r["title"] or ""
        if not title:
            continue
        key = f"{payload.get('kind')}|{parse.title_key(title)}|{payload.get('year') or ''}"
        # solo películas: en series cada episodio es un fichero distinto, no un duplicado
        if (payload.get("kind") or "movie") != "movie":
            continue
        g = grupos.setdefault(key, {"key": key, "titulo": title,
                                    "year": payload.get("year"),
                                    "kind": "movie", "ficheros": []})
        q = _quality(r["name"], r["size"])
        g["ficheros"].append({"id": r["id"], "name": r["name"], "path": r["path"],
                              "status": r["status"], **q})
    salida = []
    for g in grupos.values():
        if len(g["ficheros"]) < 2:
            continue
        g["ficheros"].sort(key=lambda f: (-f["puntos"], -f["mb"]))
        mejor = g["ficheros"][0]
        g["recomendado"] = mejor["id"]
        g["ahorro_mb"] = sum(f["mb"] for f in g["ficheros"][1:])
        g["titulo"] = g["titulo"]
        salida.append(g)
    with config.connect(busy=2000) as conn:
        ignorados = {r["key"] for r in conn.execute("SELECT key FROM dup_ignored")}
    salida = [g for g in salida if g["key"] not in ignorados]
    salida.sort(key=lambda g: -g["ahorro_mb"])
    total = len(salida)
    pagina = salida[offset:offset + limit]
    return {"grupos": pagina, "total": total, "offset": offset, "limit": limit,
            "ahorro_total_mb": sum(g["ahorro_mb"] for g in salida),
            "ignorados": len(ignorados)}


@app.get("/api/duplicates/titles/files")
def duplicate_title_files(key: str = ""):
    if not key:
        return {"items": []}
    with config.connect(busy=3000) as conn:
        filas = conn.execute(
            "SELECT name, path, size FROM files WHERE media_key=? AND status='duplicate'"
            " ORDER BY path", (key,)).fetchall()
    return {"items": [{"name": f["name"], "path": f["path"],
                       "mb": round((f["size"] or 0) / 1048576),
                       "resolucion": _quality(f["name"], f["size"])["resolucion"]}
                      for f in filas]}


@app.get("/api/duplicates/titles")
def duplicate_titles(limit: int = 200):
    """Títulos con copia en otra ubicación, con sus ficheros y acciones posibles."""
    where = "f.status='duplicate' AND f.media_key IS NOT NULL"
    params: list = []
    if config.get_setting("music_enabled", "1") != "1":
        where += " AND l.kind != 'music'"
    with config.connect(busy=3000) as conn:
        grupos = conn.execute(
            f"SELECT f.media_key k, MIN(f.id) id, MIN(f.title) titulo, MIN(f.year) year,"
            f" MIN(l.kind) tipo, COUNT(*) n, SUM(f.size) bytes"
            f" FROM files f JOIN libraries l ON l.id=f.root_id"
            f" WHERE {where} GROUP BY f.media_key ORDER BY bytes DESC LIMIT ?",
            params + [limit]).fetchall()
        ignorados = {r["key"] for r in conn.execute("SELECT key FROM dup_ignored")}
        salida = []
        for g in grupos:
            ficheros = conn.execute(
                "SELECT f.id, f.path, f.size, l.path raiz FROM files f"
                " JOIN libraries l ON l.id=f.root_id"
                " WHERE f.media_key=? AND f.status='duplicate' ORDER BY f.path",
                (g["k"],)).fetchall()
            salida.append({
                "key": g["k"], "id": g["id"], "titulo": g["titulo"] or g["k"],
                "year": g["year"], "tipo": g["tipo"],
                "ficheros": g["n"], "gb": round((g["bytes"] or 0) / 1024 ** 3, 2),
                "ubicaciones": sorted({os.path.dirname(f["path"]) for f in ficheros})[:6],
                "bibliotecas": sorted({f["raiz"] for f in ficheros}),
                "ids": [f["id"] for f in ficheros],
                "ignorado": g["k"] in ignorados,
            })
    return {"items": salida, "total": len(salida),
            "ignorados": len([x for x in salida if x["ignorado"]])}


@app.post("/api/duplicates/titles/ignore")
async def duplicate_title_ignore(request: Request):
    """Acepta el duplicado: deja de marcarse en los barridos siguientes."""
    body = await request.json()
    clave = (body.get("key") or "").strip()
    if not clave:
        return {"ok": False, "detail": "sin clave"}
    with config.connect(busy=3000) as conn:
        conn.execute("INSERT OR REPLACE INTO dup_ignored(key, titulo, ts) VALUES (?,?,?)",
                     (clave, body.get("titulo") or "", time.time()))
        n = conn.execute("UPDATE files SET status='matched', note='duplicado aceptado'"
                         " WHERE media_key=? AND status='duplicate'", (clave,)).rowcount
        conn.commit()
    return {"ok": True, "ficheros": n}


@app.post("/api/duplicates/titles/restore")
async def duplicate_title_restore(request: Request):
    body = await request.json()
    with config.connect(busy=3000) as conn:
        conn.execute("DELETE FROM dup_ignored WHERE key=?", (body.get("key") or "",))
        conn.commit()
    return {"ok": True}


@app.post("/api/duplicates/ignore")
async def duplicates_ignore(request: Request):
    body = await request.json()
    clave = (body.get("key") or "").strip()
    if not clave:
        return {"ok": False, "detail": "sin clave"}
    with config.connect() as conn:
        conn.execute("INSERT OR REPLACE INTO dup_ignored(key, titulo, ts) VALUES (?,?,?)",
                     (clave, body.get("titulo") or "", time.time()))
        conn.commit()
    return {"ok": True}


@app.post("/api/duplicates/restore")
async def duplicates_restore(request: Request):
    body = await request.json()
    with config.connect() as conn:
        n = conn.execute("DELETE FROM dup_ignored WHERE key=?", (body.get("key") or "",)).rowcount
        conn.commit()
    return {"ok": bool(n)}


@app.get("/api/duplicates/ignored")
def duplicates_ignored():
    with config.connect(busy=2000) as conn:
        filas = conn.execute("SELECT key, titulo, ts FROM dup_ignored ORDER BY ts DESC").fetchall()
    return {"items": [dict(r) for r in filas]}


# ---------------------------------------------------------------- informe
@app.get("/api/trash")
def trash_list():
    return {"items": purge.listar_papelera()}


@app.post("/api/trash/restore")
async def trash_restore(request: Request):
    body = await request.json()
    return purge.restaurar((body.get("ruta") or "").strip())


@app.post("/api/trash/purge")
async def trash_purge(request: Request):
    body = await request.json()
    return purge.vaciar((body.get("ruta") or "").strip())


@app.get("/api/export")
def export(format: str = "csv"):
    """Inventario de la biblioteca en CSV o HTML."""
    import csv as _csv
    import io

    with config.connect(busy=2000) as conn:
        rows = conn.execute(
            "SELECT f.id, f.path, f.name, f.status, f.title, f.year, f.season, f.episode,"
            " f.target, f.confidence, l.label AS biblioteca FROM files f"
            " LEFT JOIN libraries l ON f.root_id = l.id ORDER BY l.label, f.title"
        ).fetchall()
    cabeceras = ["id", "biblioteca", "titulo", "año", "temporada", "episodio", "estado",
                 "confianza", "destino", "ruta"]
    datos = [[r["id"], r["biblioteca"] or "", r["title"] or "", r["year"] or "",
              r["season"] if r["season"] is not None else "",
              r["episode"] if r["episode"] is not None else "",
              r["status"], round((r["confidence"] or 0) * 100), r["target"] or "",
              r["path"]] for r in rows]
    if format == "html":
        cuerpo = "".join(
            "<tr>" + "".join(f"<td>{str(c)}</td>" for c in fila) + "</tr>" for fila in datos)
        html = ("<!doctype html><meta charset='utf-8'><title>Mediascraper</title>"
                "<style>body{font:13px system-ui;margin:24px}table{border-collapse:collapse}"
                "th,td{border:1px solid #ccc;padding:4px 8px;font-size:12px}"
                "th{background:#eee;position:sticky;top:0}</style>"
                "<h2>Inventario · Mediascraper</h2><table><thead><tr>"
                + "".join(f"<th>{c}</th>" for c in cabeceras)
                + f"</tr></thead><tbody>{cuerpo}</tbody></table>")
        return Response(html, media_type="text/html",
                        headers={"Content-Disposition": 'attachment; filename="biblioteca.html"'})
    buf = io.StringIO()
    writer = _csv.writer(buf, delimiter=";")
    writer.writerow(cabeceras)
    writer.writerows(datos)
    return Response(buf.getvalue(), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": 'attachment; filename="biblioteca.csv"'})


# ------------------------------------------------------------ carpetas de red
MOUNTS_FILE = config.DATA_DIR / "mounts.json"


def _read_shares() -> list[dict]:
    """Formato: tipo<TAB>nombre<TAB>servidor<TAB>ruta<TAB>usuario<TAB>clave"""
    if not MOUNTS_FILE.exists():
        return []
    salida = []
    for linea in MOUNTS_FILE.read_text(encoding="utf-8").splitlines():
        campos = linea.split("\t")
        if len(campos) < 4 or not campos[0]:
            continue
        campos += [""] * (6 - len(campos))
        salida.append({"tipo": campos[0], "nombre": campos[1], "servidor": campos[2],
                       "ruta": campos[3], "usuario": campos[4], "clave": campos[5]})
    return salida


def _restart_container() -> bool:
    """Reinicia este contenedor con el proxy de Docker para aplicar los montajes."""
    import socket
    import threading

    def _hacer():
        try:
            import httpx
            time.sleep(1.5)          # deja salir la respuesta HTTP antes de caer
            httpx.post(f"http://127.0.0.1:2375/containers/{socket.gethostname()}/restart",
                       params={"t": 5}, timeout=25)
        except Exception:  # noqa: BLE001
            pass

    threading.Thread(target=_hacer, daemon=True).start()
    return True


@app.get("/api/shares")
def shares_list():
    items = []
    for s_ in _read_shares():
        destino = f"/mnt/{s_['nombre']}"
        items.append({**s_, "destino": destino,
                      "clave": "•" * 6 if s_["clave"] else "",
                      "montado": os.path.ismount(destino)})
    registro = ""
    try:
        registro = (config.DATA_DIR / "mounts.log").read_text(encoding="utf-8")[-3000:]
    except OSError:
        pass
    return {"items": items, "log": registro}


@app.post("/api/shares/check")
async def shares_check(request: Request):
    """Prueba una carpeta de red antes de añadirla."""
    body = await request.json()
    tipo = body.get("tipo") or "smb"
    servidor = (body.get("servidor") or "").strip()
    ruta = (body.get("ruta") or "").strip()
    if not servidor or not ruta:
        return {"ok": False, "detalle": "faltan el servidor o el recurso"}
    if tipo == "nfs":
        ok, detalle = netbrowse.test_nfs(servidor, ruta)
    else:
        ok, detalle = netbrowse.test_smb(servidor, ruta,
                                         (body.get("usuario") or "").strip(),
                                         body.get("clave") or "")
    return {"ok": ok, "detalle": detalle}


@app.get("/api/shares/hosts")
def shares_hosts():
    return {"items": netbrowse.hosts()}


@app.get("/api/shares/browse")
def shares_browse(host: str, usuario: str = "", clave: str = ""):
    return {"items": netbrowse.shares(host, usuario, clave)}


@app.post("/api/shares")
async def shares_save(request: Request):
    body = await request.json()
    actuales = {s["nombre"]: s for s in _read_shares()}
    lineas = []
    for s_ in body.get("shares") or []:
        nombre = (s_.get("nombre") or "").strip().replace("/", "_")
        if not nombre or not s_.get("servidor") or not s_.get("ruta"):
            continue
        clave = s_.get("clave") or ""
        if clave.startswith("••"):        # llega enmascarada: se conserva la guardada
            clave = (actuales.get(nombre) or {}).get("clave", "")
        lineas.append("\t".join([s_.get("tipo", "smb"), nombre, s_["servidor"].strip(),
                                  s_["ruta"].strip(), (s_.get("usuario") or "").strip(), clave]))
    MOUNTS_FILE.write_text("\n".join(lineas) + ("\n" if lineas else ""), encoding="utf-8")
    try:
        os.chmod(MOUNTS_FILE, 0o600)
    except OSError:
        pass
    config.journal({"action": "shares", "src": "", "dst": str(MOUNTS_FILE),
                    "detail": f"{len(lineas)} recursos"})
    reiniciado = False
    if body.get("mount"):
        reiniciado = _restart_container()   # también al quitar recursos, para desmontarlos
    return {"ok": True, "guardados": len(lineas), "reiniciado": reiniciado,
            "necesita_reinicio": not reiniciado}


# ---------------------------------------------------------- revisión asistida
@app.get("/api/review")
def review():
    return tools.review_groups()


@app.post("/api/review/season")
async def review_season(request: Request):
    body = await request.json()
    ids = [int(i) for i in body.get("titles") or []]
    season = body.get("season")
    if not ids or season is None:
        return {"ok": False, "detail": "faltan ficheros o temporada"}
    n = tools.assign_season(ids, int(season), body.get("start_episode"))
    plan.plan_all(file_ids=ids)
    return {"ok": True, "files": n}


@app.post("/api/review/infer")
async def review_infer(request: Request):
    """Deduce temporada y episodio desde la numeración absoluta y los recuentos del proveedor."""
    body = await request.json()
    ids = [int(i) for i in body.get("titles") or []]
    if not ids:
        return {"ok": False, "detail": "sin ficheros"}
    resueltos = 0
    with config.connect() as conn:
        filas = conn.execute(
            f"SELECT id, episode, payload FROM files WHERE id IN ({','.join('?' * len(ids))})",
            ids).fetchall()
        for r in filas:
            if r["episode"] is None:
                continue
            try:
                payload = json.loads(r["payload"] or "{}")
            except ValueError:
                continue
            estaciones = payload.get("seasons") or []
            temporada, episodio = match._absolute_to_season(int(r["episode"]), estaciones)
            if temporada is not None:
                conn.execute("UPDATE files SET season=?, episode=?, status='matched',"
                             " note=NULL WHERE id=?", (temporada, episodio, r["id"]))
                resueltos += 1
        conn.commit()
    if resueltos:
        plan.plan_all(file_ids=ids)
    return {"ok": True, "files": resueltos, "total": len(ids)}


@app.post("/api/review/renumber")
async def review_renumber(request: Request):
    body = await request.json()
    ids = [int(i) for i in body.get("titles") or []]
    if not ids:
        return {"ok": False, "detail": "sin ficheros"}
    n = tools.renumber(ids, int(body.get("start") or 1))
    plan.plan_all(file_ids=ids)
    return {"ok": True, "files": n}


@app.post("/api/review/exclude")
async def review_exclude(request: Request):
    body = await request.json()
    ids = [int(i) for i in body.get("titles") or []]
    if not ids:
        return {"ok": False, "detail": "sin ficheros"}
    with config.connect() as conn:
        marks = ",".join("?" * len(ids))
        n = conn.execute(f"UPDATE files SET status='ignored', note='excluido a mano'"
                         f" WHERE id IN ({marks})", ids).rowcount
        conn.commit()
    return {"ok": True, "files": n}


# ------------------------------------------------------------------ huecos
@app.get("/api/gaps")
def gaps():
    return {"items": tools.gaps()}


# ------------------------------------------------------------------- salud
@app.post("/api/health/files")
def health_files(request: Request):
    body = {}
    job = jobs.start("health", "revisión de integridad", ["health"], body,
                     limit=None, queue=False)
    return {"ok": True, "job": job.as_dict()}


@app.post("/api/rescrape")
def rescrape(body: dict | None = None):
    """Re-scrapea episodios de series sin volver a identificarlas (o sí, a elección)."""
    body = body or {}
    root_ids = None
    if body.get("scope") == "library" and body.get("library"):
        root_ids = [int(body["library"])]
    elif body.get("root_ids"):
        root_ids = [int(x) for x in body["root_ids"]]
    reidentify = body.get("reidentify") or "auto"
    if reidentify not in ("none", "missing", "auto", "all"):
        reidentify = "auto"
    return jobs.start("rescrape", "re-scrapear episodios", ["rescrape"],
                      {"root_ids": root_ids, "reidentify": reidentify}, 0,
                      bool(body.get("queue")))


@app.post("/api/review/repair-missing")
def repair_missing(root_ids: str = "", queue: int = 0):
    """Devuelve al catálogo los ficheros dados por ausentes que aún existen."""
    ids = [int(x) for x in root_ids.split(",") if x.strip().isdigit()] or None
    return jobs.start("repair", "reparar ausentes",
                      ["repair"], {"root_ids": ids}, 0, bool(queue))


@app.get("/api/health/files")
def health_report():
    return tools.health_report()


# ------------------------------------------------------------ estadísticas
# ------------------------------------------------------- deshacer por lote
@app.get("/api/ops/batches")
def ops_batches():
    return {"items": tools.undo_batches()}


@app.post("/api/ops/undo-batch")
async def undo_batch(request: Request):
    body = await request.json()
    ids = [int(i) for i in body.get("ids") or []]
    hechas, fallos = 0, 0
    for op_id in reversed(ids):
        resultado = apply_mod.undo(op_id)
        if resultado.get("ok"):
            hechas += 1
        else:
            fallos += 1
    return {"ok": True, "deshechas": hechas, "fallos": fallos}


# -------------------------------------------------------------- subtítulos
@app.post("/api/subtitles")
async def subtitles_fetch(request: Request):
    body = await request.json()
    ids = [int(i) for i in body.get("titles") or []]
    if not ids:
        return {"ok": False, "detail": "sin títulos"}
    if not subtitles.key_ok():
        return {"ok": False, "detail": "falta la clave de OpenSubtitles en Ajustes"}
    with config.connect() as conn:
        filas = conn.execute(
            f"SELECT id, path, season, episode, payload FROM files"
            f" WHERE id IN ({','.join('?' * len(ids))})", ids).fetchall()
    descargados, sin = 0, 0
    for r in filas:
        payload = json.loads(r["payload"] or "{}")
        payload["_season"] = r["season"]
        payload["_episode"] = r["episode"]
        if subtitles.fetch_for(payload, r["path"]):
            descargados += 1
        else:
            sin += 1
    return {"ok": True, "descargados": descargados, "sin": sin,
            "detalle": (subtitles._ultimo["error"] if not descargados else "")}


@app.post("/api/enrich")
async def enrich_series(request: Request):
    """Rellena estado de emisión y número de episodios. Con `file_id`, solo esa serie."""
    try:
        body = await request.json()
    except Exception:  # noqa: BLE001
        body = {}
    file_id = body.get("file_id")
    scope = {"file_id": int(file_id)} if file_id else {}
    etiqueta = "estado de la serie" if file_id else "estado de las series"
    job = jobs.start("enrich", etiqueta, ["enrich"], scope, limit=None, queue=False)
    return {"ok": True, "job": job.as_dict()}


@app.get("/api/stats")
def stats_global(kind: str = "", lib: int = 0, audience: str = "", status: str = ""):
    return tools.stats({"kind": kind, "lib": lib, "audience": audience, "status": status})


@app.get("/api/version")
def version_info():
    """Compara la versión instalada con la última publicada en GitHub (caché de 6 h)."""
    actual = config.version()
    import httpx

    cache = config.get_setting("version_check", "")
    datos = {}
    if cache:
        try:
            datos = json.loads(cache)
        except ValueError:
            datos = {}
    if not datos or time.time() - datos.get("ts", 0) > 6 * 3600:
        ultima = ""
        try:
            r = httpx.get("https://api.github.com/repos/Kuattillo/mediascraper/releases/latest",
                          timeout=8, headers={"Accept": "application/vnd.github+json"})
            ultima = (r.json() or {}).get("tag_name", "").lstrip("v")
        except (httpx.HTTPError, ValueError):
            ultima = datos.get("ultima", "")
        datos = {"ts": time.time(), "ultima": ultima}
        config.set_setting("version_check", json.dumps(datos))
    ultima = datos.get("ultima", "")

    def _tuplas(v: str) -> tuple:
        partes = []
        for trozo in str(v).lstrip("v").split("."):
            partes.append(int(trozo) if trozo.isdigit() else 0)
        return tuple(partes + [0] * (3 - len(partes)))[:3]

    hay_nueva = bool(ultima) and _tuplas(ultima) > _tuplas(actual)
    return {"version": actual, "ultima": ultima or None,
            "actualizado": not hay_nueva, "hay_nueva": hay_nueva}


@app.get("/api/episode/{file_id}")
def episode_detail(file_id: int):
    datos = tools.episode_sheet(file_id)
    if not datos:
        return JSONResponse({"error": "no existe"}, status_code=404)
    datos["imagenes"] = [f"/api/thumb?path={quote(p, safe='')}" for p in datos["imagenes"]]
    return datos


# ---------------------------------------------------------------- extras 3.17
@app.get("/api/space/guard")
def space_guard_get():
    return {"ok": True, "activo": config.get_setting("guard_enabled", "0") == "1",
            "pausado": config.get_setting("guard_paused", "0") == "1",
            "umbral": float(config.get_setting("guard_pct", "3") or 3),
            "reanudar": float(config.get_setting("guard_resume_pct", "6") or 6),
            "qb": extras.qb_configurado(), "usos": extras.usos()}


@app.post("/api/space/guard")
def space_guard_run():
    return extras.guarda_espacio()


@app.get("/api/arr/stalled")
def arr_stalled():
    return extras.atoradas(alertar=False)


@app.post("/api/arr/stalled/refresh")
def arr_stalled_refresh():
    return extras.atoradas(alertar=True)


@app.get("/api/quality")
def quality():
    return extras.calidad()


@app.post("/api/quality/upgrade")
async def quality_upgrade(request: Request):
    body = await request.json()
    claves = [str(x) for x in (body.get("claves") or [])]
    return extras.pedir_mejora(claves, body.get("instancia") or "instancia")


@app.get("/api/sagas")
def sagas_resumen():
    return extras.sagas_resumen()


@app.post("/api/sagas/scan")
async def sagas_scan():
    job = jobs.start("sagas", "sagas y colecciones", ["sagas"], {}, queue=False)
    return {"ok": True, "job": job.as_dict()}


@app.post("/api/sagas/request")
async def sagas_request(request: Request):
    body = await request.json()
    ids = body.get("tmdb") or []
    if not ids:
        return {"ok": False, "detalle": "faltan los ids de TMDB"}
    return extras.pedir_saga(body.get("instancia") or None, ids)


@app.get("/api/arr/blocked")
def arr_blocked():
    return {"ok": True, "items": extras.bloqueados()}


@app.post("/api/arr/blocked/fix")
async def arr_blocked_fix(request: Request):
    body = await request.json()
    claves = [str(x) for x in (body.get("claves") or [])]
    if not claves:
        return {"ok": False, "detalle": "no hay importaciones elegidas"}
    return extras.arreglar_bloqueados(claves)


@app.post("/api/servers/missing")
def servers_missing():
    job = jobs.start("servers_missing", "disco frente a Plex/Jellyfin", ["servers_missing"], {},
                     queue=False)
    return {"ok": True, "job": job.as_dict()}


@app.get("/api/servers/missing")
def servers_missing_get():
    return extras.faltan_en_servidor_guardado()


@app.post("/api/backups/restore")
async def backups_restore(request: Request):
    body = await request.json()
    return extras.restaurar_backup(str(body.get("nombre") or ""))


# ---------------------------------------------------------------- extras 3.18
@app.get("/api/watch")
def watch_get(meses: float = 0):
    return extras2.watch_status(meses or None)


@app.post("/api/watch/refresh")
def watch_refresh():
    return {"ok": True, "job": jobs.start("watch", "lo visto en Plex/Jellyfin", ["watch"], {},
                                          queue=False).as_dict()}


@app.post("/api/tmdb/extra")
def tmdb_extra_scan():
    return {"ok": True, "job": jobs.start("tmdb_extra", "créditos y recomendaciones TMDB",
                                          ["tmdb_extra"], {}, limit=200, queue=False).as_dict()}


@app.get("/api/recos")
def recos_get():
    return extras2.recomendaciones()


@app.post("/api/recos/request")
async def recos_request(request: Request):
    body = await request.json()
    items = [{"kind": it.get("kind"), "tmdb": it.get("tmdb")} for it in (body.get("items") or [])]
    if not items:
        return {"ok": False, "detalle": "no hay títulos elegidos"}
    return extras.pedir_catalogo(body.get("instancia") or None, items)


@app.get("/api/filmografia")
def filmografia_get():
    return extras2.filmografia_guardada()


@app.post("/api/filmografia/scan")
def filmografia_scan():
    return {"ok": True, "job": jobs.start("filmografia", "filmografía de directores",
                                          ["filmografia"], {}, queue=False).as_dict()}


@app.post("/api/filmografia/request")
async def filmografia_request(request: Request):
    body = await request.json()
    ids = body.get("tmdb") or []
    if not ids:
        return {"ok": False, "detalle": "faltan los ids"}
    return extras.pedir_catalogo(body.get("instancia") or None,
                                 [{"kind": "movie", "tmdb": x} for x in ids])


@app.get("/api/arr/reconcile")
def arr_reconcile():
    return extras2.descuadre()


@app.get("/api/loose")
def loose_get():
    return extras2.sueltos()


@app.post("/api/loose/move")
async def loose_move(request: Request):
    body = await request.json()
    ids = [int(x) for x in (body.get("ids") or [])]
    if not ids:
        return {"ok": False, "detalle": "no hay títulos elegidos"}
    return extras2.mover_sueltos(ids)


@app.get("/api/tags")
def tags_get(clave: str = ""):
    if clave:
        return {"ok": True, "tags": extras2.etiquetas_mapa().get(clave, [])}
    return extras2.etiquetas()


@app.post("/api/tags")
async def tags_set(request: Request):
    body = await request.json()
    if body.get("claves"):
        return extras2.etiqueta_bulk([str(c) for c in body["claves"]],
                                     body.get("etiqueta") or "", body.get("color") or "")
    return extras2.etiqueta_poner(str(body.get("media_key") or ""), body.get("etiqueta") or "",
                                  body.get("color") or "", bool(body.get("quitar")))


@app.get("/api/quality/bitrate")
def quality_bitrate():
    return extras2.bitrate_bajo()


@app.get("/api/notices")
def notices_get(desde: int = 0):
    return extras2.avisos(desde)


@app.get("/api/arr/uptodate")
def arr_uptodate():
    return extras2.series_al_dia()


@app.post("/api/arr/unmonitor")
async def arr_unmonitor(request: Request):
    body = await request.json()
    inst = body.get("instancia") or ""
    ids = [int(x) for x in (body.get("ids") or [])]
    if not inst or not ids:
        return {"ok": False, "detalle": "faltan instancia o series"}
    return extras2.desmonitorizar(inst, ids)


@app.get("/api/anniversaries")
def anniversaries():
    return extras2.aniversarios()


@app.post("/api/subtitles/lang")
async def subs_lang(request: Request):
    body = await request.json()
    idiomas = [x for x in (body.get("idiomas") or ["es"]) if x in ("es", "en")]
    if not idiomas:
        return {"ok": False, "detalle": "idiomas no válidos"}
    limite = max(1, min(2000, int(body.get("limit") or 200)))
    return jobs.start("subs_lang", f"subtítulos {'/'.join(idiomas)} ({limite})", ["subs_lang"],
                      {"idiomas": idiomas}, limit=limite, queue=False).as_dict()


# ------------------------------------------------- API para integraciones
@app.get("/api/ext/status")
def ext_status(request: Request):
    if not _token_ok(request):
        return JSONResponse({"ok": False, "detalle": "token incorrecto"}, status_code=401)
    completo = status()
    return {"ok": True, **{k: completo.get(k) for k in
                           ("version", "counts", "job", "auto", "duplicados", "libraries")}}


@app.post("/api/ext/scan")
async def ext_scan(request: Request):
    if not _token_ok(request):
        return JSONResponse({"ok": False, "detalle": "token incorrecto"}, status_code=401)
    try:
        body = await request.json()
    except Exception:  # noqa: BLE001
        body = {}
    pasos = body.get("steps") or ["scan", "match", "episodes", "artwork", "plan"]
    job = jobs.start("pipeline", "escaneo por API", pasos, {}, 400, True)
    return {"ok": True, "job": job.as_dict()}


@app.post("/api/ext/request")
async def ext_request(request: Request):
    if not _token_ok(request):
        return JSONResponse({"ok": False, "detalle": "token incorrecto"}, status_code=401)
    try:
        body = await request.json()
    except Exception:  # noqa: BLE001
        body = {}
    titulo = (body.get("title") or "").strip()
    if not titulo:
        return {"ok": False, "detalle": "falta el título"}
    kind = "series" if body.get("kind") == "series" else "movie"
    rama = "series" if kind == "series" else "movie"
    inst = next((i for i in arr.load(mask=False) if i["kind"] == ("sonarr" if kind == "series" else "radarr")), None)
    if not inst:
        return {"ok": False, "detalle": "instancia no configurada"}
    term = f"{titulo} {body.get('year')}" if body.get("year") else titulo
    bus = arr.lookup(inst, term)
    if not bus:
        return {"ok": False, "detalle": "sin resultados"}
    cand = next((c for c in bus if (c.get("title") or "").lower() == titulo.lower()), bus[0])
    res = arr.request(inst, cand, body.get("seasons"), folder=body.get("folder") or None,
                      profile_id=body.get("profile_id") or None,
                      monitored=body.get("monitor", True) is not False)
    return res


@app.post("/api/ext/retry")
def ext_retry(request: Request):
    if not _token_ok(request):
        return JSONResponse({"ok": False, "detalle": "token incorrecto"}, status_code=401)
    return {"ok": True, "resultado": arr.reintentar()}


@app.post("/api/webhook/arr")
async def webhook_arr(request: Request):
    """Radarr/Sonarr llaman aquí al importar: deja aviso y lanza un escaneo suave."""
    if not _token_ok(request):
        return JSONResponse({"ok": False, "detalle": "token incorrecto"}, status_code=401)
    try:
        body = await request.json()
    except Exception:  # noqa: BLE001
        body = {}
    evento = str(body.get("eventType") or "")
    titulo = ""
    if isinstance(body.get("series"), dict):
        titulo = body["series"].get("title") or ""
    if isinstance(body.get("movie"), dict):
        titulo = titulo or body["movie"].get("title") or ""
    if evento.lower() == "test":
        return {"ok": True, "test": True}
    if evento in ("Grab", "Download", "Rename", "SeriesAdd", "MovieAdded", "EpisodeFileDelete",
                  "MovieFileDelete"):
        extras2.aviso("Radarr/Sonarr", f"{evento}: {titulo or 'sin título'}", "info")
    if evento in ("Download", "Rename"):
        en_marcha = [j for j in jobs.JOBS.values()
                     if j.kind == "pipeline" and j.status in ("running", "queued")]
        if not en_marcha:
            jobs.start("pipeline", "aviso de importación", ["scan", "match", "plan"], {}, 2000, True)
    return {"ok": True, "evento": evento}
