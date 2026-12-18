"""Análisis de la biblioteca: espacio, limpieza guiada, duplicados físicos e idiomas."""
from __future__ import annotations

import os
import shutil
import time
from collections import defaultdict

import httpx

from . import config, servers, tools

MIN_DUP = 200 * 1024 * 1024      # 200 MB: por debajo no merece la pena
IDIOMAS_ES = {"spa", "es", "esp", "cast", "español", "spanish"}


# ------------------------------------------------------------------- espacio
def espacio() -> dict:
    """Ocupación por biblioteca y títulos más pesados, según la BD y los montajes."""
    with config.connect() as conn:
        libs = {r["id"]: dict(r) for r in conn.execute("SELECT * FROM libraries")}
        filas = conn.execute(
            "SELECT root_id, COUNT(*) AS ficheros, COALESCE(SUM(size),0) AS bytes,"
            " COUNT(DISTINCT CASE WHEN media_key IS NOT NULL THEN media_key END) AS titulos"
            " FROM files WHERE kind='video' GROUP BY root_id").fetchall()
        pesados = conn.execute(
            "SELECT media_key, MAX(title) AS title, MAX(year) AS year, MAX(root_id) AS root_id,"
            " COUNT(*) AS ficheros, COALESCE(SUM(size),0) AS bytes FROM files"
            " WHERE kind='video' AND media_key IS NOT NULL"
            " GROUP BY media_key ORDER BY bytes DESC LIMIT 25").fetchall()

    def tipo_de(media_key: str) -> str:
        # media_key tiene la forma «series:tmdb-123» o «movie:tmdb-456»
        return (media_key or "").split(":", 1)[0] or "?"

    bibliotecas = []
    for r in filas:
        lib = libs.get(r["root_id"]) or {}
        libre = total = None
        ruta = lib.get("path") or ""
        if ruta and os.path.isdir(ruta):
            try:
                uso = shutil.disk_usage(ruta)
                libre, total = uso.free, uso.total
            except OSError:
                pass
        bibliotecas.append({
            "id": r["root_id"], "label": lib.get("label") or ruta, "path": ruta,
            "kind": lib.get("kind"), "audience": lib.get("audience"),
            "titulos": r["titulos"], "ficheros": r["ficheros"], "bytes": r["bytes"],
            "libre": libre, "total": total,
        })
    bibliotecas.sort(key=lambda x: -x["bytes"])
    titulos = [{"media_key": r["media_key"], "title": r["title"], "year": r["year"],
                "tipo": tipo_de(r["media_key"]), "biblioteca": (libs.get(r["root_id"]) or {}).get("label"),
                "ficheros": r["ficheros"], "bytes": r["bytes"]} for r in pesados]
    return {"ok": True, "bibliotecas": bibliotecas, "titulos": titulos,
            "total_bytes": sum(b["bytes"] for b in bibliotecas)}


# ----------------------------------------------- lo visto (Plex/Jellyfin/Emby)
VISTAS_ARCHIVO = config.DATA_DIR / "watch_state.json"


def _claves(item: dict, titulo, year, titulo_key) -> list[str]:
    """Claves con las que reconocer un título: ids de proveedor y título+año."""
    claves = []
    for g in item.get("Guid") or []:              # Plex (includeGuids=1)
        gid = str(g.get("id") or "")
        if "://" in gid:
            esquema, valor = gid.split("://", 1)
            if esquema in ("tvdb", "tmdb", "imdb") and valor:
                claves.append(f"{esquema}:{valor}")
    ids = item.get("ProviderIds") or {}           # Jellyfin / Emby
    for campo, esquema in (("Tvdb", "tvdb"), ("Tmdb", "tmdb"), ("Imdb", "imdb")):
        if ids.get(campo):
            claves.append(f"{esquema}:{ids[campo]}")
    claves.append("t:%s|%s" % (titulo_key(titulo or ""), year or ""))
    return claves


def _apunta(mapa: dict, claves: list[str], *, w: int | None = None, t: int | None = None,
            last: float | None = None, played: int | None = None) -> None:
    for k in claves:
        prev = mapa.setdefault(k, {"w": 0, "t": 0, "last": 0, "played": 0})
        if w is not None:
            prev["w"] = max(prev["w"], int(w))
        if t is not None:
            prev["t"] = max(prev["t"], int(t))
        if last is not None:
            prev["last"] = max(prev["last"], float(last or 0))
        if played is not None:
            prev["played"] = max(prev["played"], int(played))


def _plex_vistas(srv: dict, mapa: dict, titulo_key) -> None:
    cab = {"X-Plex-Token": srv["token"], "Accept": "application/json"}
    r = httpx.get(f"{srv['url']}/library/sections", headers=cab, timeout=12)
    r.raise_for_status()
    for sec in r.json().get("MediaContainer", {}).get("Directory", []):
        tipo = sec.get("type")
        if tipo not in ("movie", "show"):
            continue
        rr = httpx.get(f"{srv['url']}/library/sections/{sec['key']}/all",
                       headers=cab, params={"includeGuids": "1"}, timeout=90)
        if rr.status_code >= 400:
            continue
        for it in rr.json().get("MediaContainer", {}).get("Metadata", []):
            claves = _claves(it, it.get("title"), it.get("year"), titulo_key)
            if tipo == "show":
                _apunta(mapa, claves, w=int(it.get("viewedLeafCount") or 0),
                        t=int(it.get("leafCount") or 0), last=it.get("lastViewedAt") or 0)
            else:
                _apunta(mapa, claves, played=1 if it.get("viewCount") else 0)


def _jellyfin_vistas(srv: dict, mapa: dict, titulo_key, job=None) -> int:
    """Suma la actividad de todos los usuarios de una instancia Jellyfin/Emby.

    Jellyfin solo dice si una serie está *completa* o tiene actividad reciente;
    por eso aquí se guarda «alguien la ha tocado», y el detalle de episodios viene de Plex.
    """
    cab = {"Authorization": 'MediaBrowser Token="%s"' % srv["token"]}
    usuarios = httpx.get(f"{srv['url']}/Users", headers=cab, timeout=15).json()
    hechos = 0
    for u in usuarios:
        if job:
            job.check()
        uid = u.get("Id")
        if not uid:
            continue
        try:
            rr = httpx.get(f"{srv['url']}/Users/{uid}/Items", headers=cab,
                           params={"Recursive": "true", "IncludeItemTypes": "Series,Movie",
                                   "Fields": "ProviderIds,UserData,ChildCount",
                                   "Limit": 5000}, timeout=90)
            datos = rr.json().get("Items", [])
        except Exception:  # noqa: BLE001
            continue
        hechos += len(datos)
        for it in datos:
            ud = it.get("UserData") or {}
            claves = _claves(it, it.get("Name"), it.get("ProductionYear"), titulo_key)
            played = 1 if (ud.get("Played") or (ud.get("PlayCount") or 0) > 0
                           or ud.get("LastPlayedDate")) else 0
            ultimo = 0
            fecha = ud.get("LastPlayedDate")
            if fecha:
                try:
                    import datetime
                    ultimo = datetime.datetime.fromisoformat(
                        str(fecha).replace("Z", "+00:00")).timestamp()
                except ValueError:
                    ultimo = 0
            _apunta(mapa, claves, played=played, last=ultimo)
    return hechos


def actualizar_vistas(job=None) -> dict:
    """Recorre Plex, Jellyfin y Emby y guarda lo visto por cualquier usuario."""
    import json as _j
    from .parse import title_key
    mapa: dict = {}
    fuentes, errores = [], []
    for srv in servers.load():
        tipo = srv.get("type")
        nombre = srv.get("name") or srv.get("url")
        try:
            if tipo == "plex":
                _plex_vistas(srv, mapa, title_key)
                fuentes.append(nombre)
            elif tipo in ("jellyfin", "emby"):
                _jellyfin_vistas(srv, mapa, title_key, job=job)
                fuentes.append(nombre)
        except Exception as exc:  # noqa: BLE001
            errores.append(f"{nombre}: {str(exc)[:80]}")
    estado = {"ts": time.time(), "fuentes": fuentes, "errores": errores, "mapa": mapa}
    try:
        VISTAS_ARCHIVO.write_text(_j.dumps(estado))
    except OSError:
        pass
    return {"fuentes": fuentes, "errores": errores, "claves": len(mapa)}


def vistas_guardadas() -> dict | None:
    try:
        return __import__("json").loads(VISTAS_ARCHIVO.read_text())
    except (OSError, ValueError):
        return None


def limpieza(meses: int = 12) -> dict:
    """Candidatos a borrar según lo visto en Plex, Jellyfin y Emby (ningún usuario lo ha visto).

    No borra nada: solo propone, con el peso de cada título. Si todavía no hay datos
    de lo visto, lanza el cálculo en segundo plano y lo dice.
    """
    import json as _j
    from .parse import title_key
    estado = vistas_guardadas()
    if not estado or not estado.get("mapa"):
        from . import jobs
        jobs.start("watch", "actualizar lo visto", ["watch"], {}, limit=1, queue=False)
        return {"ok": False, "calculando": True,
                "detalle": "Recopilando lo visto en Plex/Jellyfin/Emby. Vuelve a pulsar en unos instantes."}
    mapa = estado.get("mapa") or {}
    caducado = (time.time() - estado.get("ts", 0)) > 6 * 3600

    corte = time.time() - meses * 30 * 86400
    with config.connect() as conn:
        filas = conn.execute(
            "SELECT media_key, MAX(title) AS title, MAX(year) AS year, MAX(root_id) AS root_id,"
            " MAX(payload) AS payload, COUNT(*) AS ficheros, COALESCE(SUM(size),0) AS bytes,"
            " GROUP_CONCAT(id) AS ids FROM files WHERE kind='video' AND media_key IS NOT NULL"
            " GROUP BY media_key ORDER BY bytes DESC").fetchall()
        libs = {r["id"]: r["label"] for r in conn.execute("SELECT id, label FROM libraries")}

    candidatos = []
    for r in filas:
        mk = r["media_key"]
        tipo = (mk or "").split(":", 1)[0]
        try:
            ids = (_j.loads(r["payload"] or "{}").get("ids") or {})
        except ValueError:
            ids = {}
        claves = []
        if ids.get("tvdb"):
            claves.append("tvdb:" + str(ids["tvdb"]))
        if ids.get("tmdb"):
            claves.append("tmdb:" + str(ids["tmdb"]))
        claves.append("t:%s|%s" % (title_key(r["title"] or ""), r["year"] or ""))
        # se suma lo que diga cualquiera de las fuentes para cualquiera de las claves
        visto = total = 0
        ultimo = 0.0
        tocada = 0
        conocida = False
        for k in claves:
            reg = mapa.get(k)
            if not reg:
                continue
            conocida = True
            visto = max(visto, int(reg.get("w") or 0))
            total = max(total, int(reg.get("t") or 0))
            ultimo = max(ultimo, float(reg.get("last") or 0))
            tocada = max(tocada, int(reg.get("played") or 0))
        if not conocida:
            continue                       # no está en ningún servidor: no se propone
        motivo = None
        if tipo == "movie":
            if not tocada and not visto:
                motivo = "nunca vista"
        else:
            if not tocada and visto == 0:
                motivo = "nunca vista"
            elif visto and total and visto < total and ultimo and ultimo < corte:
                motivo = f"abandonada (vistos {visto}/{total})"
        if not motivo:
            continue
        candidatos.append({
            "media_key": mk, "title": r["title"], "year": r["year"], "tipo": tipo,
            "biblioteca": libs.get(r["root_id"]), "ficheros": r["ficheros"],
            "bytes": r["bytes"], "ids": [int(x) for x in (r["ids"] or "").split(",") if x],
            "motivo": motivo, "visto": f"{visto}/{total}" if total else None,
            "ultimo": ultimo or None,
        })
    candidatos.sort(key=lambda x: -x["bytes"])
    return {"ok": True, "plex": ", ".join(estado.get("fuentes") or []), "meses": meses,
            "actualizado": estado.get("ts"), "caducado": caducado,
            "errores": estado.get("errores") or [],
            "recuperable": sum(c["bytes"] for c in candidatos),
            "candidatos": candidatos[:400]}


# ---------------------------------------------------------- duplicados físicos
def duplicados() -> dict:
    """Ficheros idénticos en tamaño (misma película o episodio repetido en dos sitios)."""
    with config.connect() as conn:
        grandes = conn.execute(
            "SELECT size, COUNT(*) AS c FROM files WHERE kind='video' AND size>=?"
            " GROUP BY size HAVING c>1 ORDER BY size DESC LIMIT 200", (MIN_DUP,)).fetchall()
        grupos = []
        for g in grandes:
            filas = conn.execute(
                "SELECT id, path, media_key, title, root_id FROM files WHERE size=? ORDER BY path",
                (g["size"],)).fetchall()
            if len(filas) < 2:
                continue
            grupos.append({
                "bytes": g["size"], "recuperable": g["size"] * (len(filas) - 1),
                "items": [{"id": f["id"], "path": f["path"], "title": f["title"],
                           "media_key": f["media_key"]} for f in filas],
            })
    return {"ok": True, "grupos": grupos[:120],
            "total_grupos": len(grupos),
            "recuperable": sum(g["recuperable"] for g in grupos)}


# -------------------------------------------------------------------- idiomas
def _asegurar_tabla() -> None:
    with config.connect() as conn:
        conn.execute("CREATE TABLE IF NOT EXISTS probe_cache ("
                     "file_id INTEGER PRIMARY KEY, audio TEXT, subs TEXT, duracion INTEGER, ts REAL)")
        conn.commit()


def idiomas(limite: int = 400) -> dict:
    """Lanza en segundo plano el análisis de pistas de audio y subtítulos."""
    from . import jobs
    _asegurar_tabla()
    return jobs.start("languages", "analizar idiomas", ["languages"], {}, limit=limite, queue=False).as_dict()


def analizar_idiomas(job=None, limite: int | None = None) -> dict:
    """ffprobe sobre los ficheros sin analizar; guarda los idiomas en probe_cache."""
    _asegurar_tabla()
    with config.connect() as conn:
        faltan = conn.execute(
            "SELECT f.id, f.path FROM files f LEFT JOIN probe_cache p ON p.file_id=f.id"
            " WHERE p.file_id IS NULL AND f.kind='video' ORDER BY f.id"
            + (" LIMIT %d" % int(limite) if limite else "")).fetchall()
    if job:
        job.set_total(len(faltan))
    hechos = sin_dato = 0
    for r in faltan:
        if job:
            job.check()
        ruta = r["path"]
        audio, subs, dur = "", "", None
        if os.path.isfile(ruta):
            info = tools.media_info(ruta)
            if info:
                audio = ",".join(sorted({str(a.get("idioma") or "und").lower()
                                         for a in info.get("audio") or []}))
                subs = ",".join(sorted({str(x).lower() for x in info.get("subtitulos") or []}))
                dur = info.get("duracion")
            else:
                sin_dato += 1
        with config.connect(busy=5000) as conn:
            conn.execute("INSERT OR REPLACE INTO probe_cache(file_id, audio, subs, duracion, ts)"
                         " VALUES (?,?,?,?,?)", (r["id"], audio, subs, dur, time.time()))
            conn.commit()
        hechos += 1
        if job:
            job.tick(1, message=f"idiomas {hechos}/{len(faltan)}")
    return {"analizados": hechos, "sin_dato": sin_dato}


def idiomas_resumen() -> dict:
    """Títulos con audio/subtítulos en castellano y los que carecen de ellos."""
    _asegurar_tabla()
    with config.connect() as conn:
        pendientes = conn.execute(
            "SELECT COUNT(*) AS n FROM files f LEFT JOIN probe_cache p ON p.file_id=f.id"
            " WHERE p.file_id IS NULL AND f.kind='video'").fetchone()["n"]
        filas = conn.execute(
            "SELECT f.media_key, f.title, f.year, f.root_id, f.id, p.audio, p.subs, p.ts"
            " FROM files f JOIN probe_cache p ON p.file_id=f.id"
            " WHERE f.kind='video' AND f.media_key IS NOT NULL").fetchall()
        libs = {r["id"]: r["label"] for r in conn.execute("SELECT id, label FROM libraries")}

    def tiene(lengua: str, objetivo: set) -> bool:
        partes = {x.strip() for x in (lengua or "").split(",") if x.strip()}
        return bool(partes & objetivo)

    titulos: dict[str, dict] = {}
    for r in filas:
        t = titulos.setdefault(r["media_key"], {
            "media_key": r["media_key"], "title": r["title"], "year": r["year"],
            "biblioteca": libs.get(r["root_id"]), "ficheros": 0, "con_audio_es": 0,
            "con_subs_es": 0, "idiomas": set(),
        })
        t["ficheros"] += 1
        if tiene(r["audio"], IDIOMAS_ES):
            t["con_audio_es"] += 1
        if tiene(r["subs"], IDIOMAS_ES):
            t["con_subs_es"] += 1
        for x in (r["audio"] or "").split(","):
            if x.strip():
                t["idiomas"].add(x.strip())

    sin_audio, sin_subs, completos = [], [], 0
    for t in titulos.values():
        t["idiomas"] = sorted(t["idiomas"])
        if t["con_audio_es"] == t["ficheros"]:
            completos += 1
        else:
            sin_audio.append(t)
        if t["con_subs_es"] == 0:
            sin_subs.append(t)
    sin_audio.sort(key=lambda x: (-x["ficheros"], x["title"] or ""))
    sin_subs.sort(key=lambda x: (-x["ficheros"], x["title"] or ""))
    return {"ok": True, "analizados": len(filas), "pendientes": pendientes,
            "titulos": len(titulos), "completos_es": completos,
            "sin_audio_es": len(sin_audio), "sin_subs_es": len(sin_subs),
            "sin_audio": sin_audio[:200], "sin_subs": sin_subs[:200]}
