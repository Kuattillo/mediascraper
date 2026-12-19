"""Extras 3.18: lo visto, filmografía, recomendaciones, descuadre con Radarr/Sonarr,
títulos sueltos, etiquetas, bitrate bajo, avisos del navegador y series al día."""
from __future__ import annotations

import json
import os
import shutil
import time
from collections import Counter, defaultdict

from . import arr, config, parse

RES = ("2160p", "1080p", "720p", "480p")
UMBRAL_MBPS = {"2160p": 8.0, "1080p": 3.0, "720p": 1.2, "480p": 0.6, "otra": 0.5}
TABLAS = ("tmdb_extra", "etiquetas", "notices")
BASE = config.DB_PATH


def _s(key: str, default: str = "") -> str:
    try:
        valor = config.get_setting(key, default)
    except Exception:  # noqa: BLE001
        valor = default
    return default if valor is None else str(valor)


def _asegurar() -> None:
    with config.connect(busy=4000) as conn:
        conn.execute(
            "CREATE TABLE IF NOT EXISTS tmdb_extra(media_key TEXT PRIMARY KEY,"
            " directores TEXT, reco TEXT, ts REAL)")
        conn.execute(
            "CREATE TABLE IF NOT EXISTS etiquetas(media_key TEXT, etiqueta TEXT, color TEXT,"
            " ts REAL, PRIMARY KEY(media_key, etiqueta))")
        conn.execute(
            "CREATE TABLE IF NOT EXISTS notices(id INTEGER PRIMARY KEY AUTOINCREMENT,"
            " ts REAL, titulo TEXT, cuerpo TEXT, tipo TEXT)")
        conn.commit()


def _op(accion: str, src: str, dst: str, estado: str, detalle: str = "") -> None:
    with config.connect(busy=4000) as conn:
        conn.execute("INSERT INTO ops(ts, action, src, dst, status, detail) VALUES (?,?,?,?,?,?)",
                     (time.time(), accion, src[:300], dst[:300], estado, detalle[:600]))
        conn.commit()


def _titulos() -> list:
    """Un registro por título con payload, el más reciente de sus ficheros."""
    with config.connect(busy=4000) as conn:
        return conn.execute(
            "SELECT media_key, MAX(title) AS title, MAX(year) AS year, MAX(payload) AS payload,"
            " COUNT(*) AS n FROM files WHERE kind='video' AND media_key IS NOT NULL"
            " AND payload IS NOT NULL"
            " AND status NOT IN ('new','ignored','missing','unmatched','error')"
            " GROUP BY media_key").fetchall()


# ------------------------------------------------------- continuar viendo
def _vistas_para(ids: dict, title, year, mapa: dict | None = None) -> dict:
    if mapa is None:
        from . import insights
        mapa = (insights.vistas_guardadas() or {}).get("mapa") or {}
    for esq in ("tmdb", "tvdb", "imdb"):
        if ids.get(esq) and f"{esq}:{ids[esq]}" in mapa:
            return mapa[f"{esq}:{ids[esq]}"]
    return mapa.get("t:%s|%s" % (parse.title_key(str(title or "")), year or ""), {})


def watch_status(meses: float | None = None) -> dict:
    """Series empezadas sin terminar: a medio ver y abandonadas hace más de N meses."""
    from . import insights
    estado = insights.vistas_guardadas() or {}
    mapa = estado.get("mapa") or {}
    if meses is None:
        meses = float(_s("abandon_meses", "6") or 6)
    en_curso, abandonadas = [], []
    for r in _titulos():
        try:
            p = json.loads(r["payload"] or "{}")
        except ValueError:
            continue
        if (p.get("kind") or "").startswith("movie"):
            continue
        v = _vistas_para(p.get("ids") or {}, p.get("title") or r["title"], p.get("year") or r["year"],
                         mapa=mapa)
        w = int(v.get("w") or 0)
        esperados = sum(int(s.get("episodes") or 0) for s in (p.get("seasons") or [])
                        if s.get("season") != 0)
        total = max(int(v.get("t") or 0), esperados, int(r["n"]))
        if w <= 0 or total <= w:
            continue
        ultimo = float(v.get("last") or 0)
        item = {"media_key": r["media_key"], "title": p.get("title") or r["title"],
                "year": p.get("year") or r["year"], "vistos": w, "total": total,
                "restan": total - w, "ultimo": ultimo, "ficheros": r["n"]}
        if ultimo and (time.time() - ultimo) > meses * 30.5 * 86400:
            item["meses"] = round((time.time() - ultimo) / (30.5 * 86400), 1)
            abandonadas.append(item)
        else:
            en_curso.append(item)
    en_curso.sort(key=lambda x: -x["ultimo"])
    abandonadas.sort(key=lambda x: -x["ultimo"])
    return {"ok": True, "ts": estado.get("ts"), "fuentes": estado.get("fuentes") or [],
            "meses": meses, "en_curso": en_curso[:80], "abandonadas": abandonadas[:80],
            "total_en_curso": len(en_curso), "total_abandonadas": len(abandonadas)}


# ---------------------------------- créditos, recomendaciones (TMDB)
def _proveedor():
    from .providers import Providers
    return Providers()


def tmdb_extra(job=None, limite: int = 150) -> dict:
    """Descarga directores y recomendaciones TMDB de los títulos mejor valorados."""
    from .providers import TMDB
    _asegurar()
    prov = _proveedor()
    if not prov.tmdb_key:
        return {"ok": False, "detalle": "falta la clave de TMDB"}
    candidatos = []
    for r in _titulos():
        mk = r["media_key"] or ""
        if not (mk.startswith("movie:") or mk.startswith("series:")) or "tmdb-" not in mk:
            continue
        try:
            p = json.loads(r["payload"] or "{}")
        except ValueError:
            continue
        cand = {"media_key": mk, "kind": "movie" if mk.startswith("movie:") else "tv",
                "tmdb": mk.split("tmdb-", 1)[1].split(",")[0],
                "rating": float(p.get("rating") or 0)}
        if cand["rating"] >= 7.0:
            candidatos.append(cand)
    candidatos.sort(key=lambda x: -x["rating"])
    # más películas que series: la filmografía de directores solo usa películas
    pelis = [c for c in candidatos if c["kind"] == "movie"][:max(1, int(limite * 0.65))]
    series = [c for c in candidatos if c["kind"] == "tv"][:max(1, int(limite * 0.35))]
    candidatos = pelis + series
    if job:
        job.set_total(len(candidatos))
    hechos = 0
    with config.connect(busy=5000) as conn:
        for i, c in enumerate(candidatos):
            if job:
                job.check()
                if i % 10 == 0:
                    job.say(f"TMDB · {i}/{len(candidatos)}")
            det = prov._get(f"{TMDB}/{c['kind']}/{c['tmdb']}",
                            params={"api_key": prov.tmdb_key, "language": config.LANG,
                                    "append_to_response": "credits,recommendations"}) or {}
            cred = det.get("credits") or {}
            if c["kind"] == "movie":
                directores = [{"id": x.get("id"), "name": x.get("name")}
                              for x in (cred.get("crew") or []) if x.get("job") == "Director"]
            else:
                directores = [{"id": x.get("id"), "name": x.get("name")}
                              for x in (det.get("created_by") or [])]
            reco = []
            for x in ((det.get("recommendations") or {}).get("results") or [])[:12]:
                titulo = x.get("title") or x.get("name")
                if not titulo:
                    continue
                reco.append({"kind": "movie" if c["kind"] == "movie" else "series",
                             "tmdb": x.get("id"), "title": titulo,
                             "year": (x.get("release_date") or x.get("first_air_date") or "")[:4] or None,
                             "rating": round(float(x.get("vote_average") or 0), 1),
                             "poster": (f"https://image.tmdb.org/t/p/w342{x['poster_path']}"
                                        if x.get("poster_path") else None)})
            conn.execute("INSERT OR REPLACE INTO tmdb_extra(media_key, directores, reco, ts)"
                         " VALUES (?,?,?,?)",
                         (c["media_key"], json.dumps(directores, ensure_ascii=False),
                          json.dumps(reco, ensure_ascii=False), time.time()))
            hechos += 1
            if job:
                job.tick(1)
        conn.commit()
    return {"ok": True, "titulos": hechos, "con_director": sum(
        1 for c in candidatos if c), "limite": len(candidatos)}


def recomendaciones(limite: int = 40) -> dict:
    """Lo recomendado por TMDB a partir de tus títulos mejor valorados y que no tienes."""
    _asegurar()
    tengo: set = set()
    for r in _titulos():
        mk = r["media_key"] or ""
        if "tmdb-" in mk:
            tengo.add((mk.split(":", 1)[0], mk.split("tmdb-", 1)[1].split(",")[0]))
    with config.connect(busy=3000) as conn:
        filas = conn.execute("SELECT media_key, reco FROM tmdb_extra").fetchall()
        base = conn.execute("SELECT COUNT(*) n, MAX(ts) ts FROM tmdb_extra").fetchone()
        tmap = {r["media_key"]: r["title"] for r in conn.execute(
            "SELECT media_key, MAX(title) title FROM files WHERE media_key IS NOT NULL GROUP BY media_key")}
    cuenta: dict = {}
    por: dict = {}
    for r in filas:
        try:
            recos = json.loads(r["reco"] or "[]")
        except ValueError:
            continue
        for x in recos:
            clave = (x.get("kind"), str(x.get("tmdb")))
            if clave in tengo:
                continue
            d = cuenta.setdefault(clave, {"kind": x.get("kind"), "tmdb": x.get("tmdb"),
                                          "title": x.get("title"), "year": x.get("year"),
                                          "rating": x.get("rating"), "poster": x.get("poster"),
                                          "veces": 0, "porque": []})
            d["veces"] += 1
            origen = tmap.get(r["media_key"])
            if origen and origen not in d["porque"] and len(d["porque"]) < 4:
                d["porque"].append(origen)
    items = sorted(cuenta.values(), key=lambda x: (-x["veces"], -(x["rating"] or 0)))
    return {"ok": True, "analizados": base["n"], "ts": base["ts"], "items": items[:limite],
            "total": len(items)}


def filmografia(job=None, personas: int = 10) -> dict:
    """Películas que faltan de los directores con más títulos en la biblioteca."""
    from .providers import TMDB
    _asegurar()
    prov = _proveedor()
    if not prov.tmdb_key:
        return {"ok": False, "detalle": "falta la clave de TMDB"}
    cuenta: Counter = Counter()
    nombres: dict = {}
    with config.connect(busy=4000) as conn:
        for r in conn.execute("SELECT directores FROM tmdb_extra WHERE directores IS NOT NULL"):
            try:
                for d in json.loads(r["directores"] or "[]"):
                    if d.get("id"):
                        cuenta[d["id"]] += 1
                        nombres[d["id"]] = d.get("name") or str(d["id"])
            except ValueError:
                continue
        tengo = {r["media_key"].split("tmdb-", 1)[1].split(",")[0]
                 for r in conn.execute(
                     "SELECT DISTINCT media_key FROM files WHERE media_key LIKE 'movie:tmdb-%'"
                     " AND status NOT IN ('new','ignored','missing','unmatched','error')")}
    top = cuenta.most_common(int(personas))
    if job:
        job.set_total(len(top))
    salida = []
    for pid, n in top:
        if job:
            job.check()
        datos = prov._get(f"{TMDB}/person/{pid}/movie_credits",
                          params={"api_key": prov.tmdb_key, "language": config.LANG}) or {}
        vistas = {}
        for x in datos.get("crew") or []:
            if x.get("job") != "Director" or not x.get("id"):
                continue
            vistas.setdefault(x["id"], {"tmdb": x["id"], "title": x.get("title") or x.get("name"),
                                        "year": (x.get("release_date") or "")[:4] or None,
                                        "rating": round(float(x.get("vote_average") or 0), 1),
                                        "poster": (f"https://image.tmdb.org/t/p/w342{x['poster_path']}"
                                                   if x.get("poster_path") else None)})
        hay = [v for vid, v in vistas.items() if str(vid) in tengo]
        faltan = [v for vid, v in vistas.items() if str(vid) not in tengo and (v["year"] or "") and v["rating"]]
        faltan.sort(key=lambda x: (-(x["rating"] or 0), -(int(x["year"] or 0) if str(x["year"]).isdigit() else 0)))
        if not hay or not faltan:
            continue
        salida.append({"id": pid, "name": nombres.get(pid), "tengo": len(hay),
                       "faltan": faltan[:12], "total_faltan": len(faltan)})
        if job:
            job.tick(1, message=f"{nombres.get(pid)}: {len(faltan)} fuera de la biblioteca")
    salida.sort(key=lambda x: (-x["tengo"], -x["total_faltan"]))
    config.set_setting("filmografia_last", json.dumps({"ts": time.time(), "personas": salida[:12]},
                                                      ensure_ascii=False))
    return {"ok": True, "personas": len(salida)}


def filmografia_guardada() -> dict:
    raw = _s("filmografia_last", "")
    if not raw:
        return {"ok": True, "personas": [], "ts": None}
    try:
        d = json.loads(raw)
    except ValueError:
        return {"ok": True, "personas": [], "ts": None}
    return {"ok": True, **d}


# ----------------------------------- descuadre con Radarr / Sonarr
def descuadre() -> dict:
    """Lo que tienes sin monitorizar en Radarr/Sonarr y lo que allí sobra sin ficheros."""
    bib_m, bib_s_tmdb, bib_s_tvdb = set(), set(), set()
    for r in _titulos():
        mk = r["media_key"] or ""
        if "tmdb-" not in mk:
            continue
        tid = mk.split("tmdb-", 1)[1].split(",")[0]
        if mk.startswith("movie:"):
            bib_m.add(tid)
        else:
            bib_s_tmdb.add(tid)
            try:
                ids = (json.loads(r["payload"] or "{}")).get("ids") or {}
                if ids.get("tvdb"):
                    bib_s_tvdb.add(str(ids["tvdb"]))
            except ValueError:
                pass
    radarr_ids, sonarr_tmdb, sonarr_tvdb = set(), set(), set()
    sin_ficheros = []
    for inst in arr.load(mask=False):
        if inst["kind"] == "radarr":
            for m in arr._get(inst, "movie") or []:
                if m.get("tmdbId"):
                    radarr_ids.add(str(m["tmdbId"]))
                if not m.get("hasFile"):
                    sin_ficheros.append({"instancia": inst["nombre"], "kind": "movie",
                                         "title": m.get("title"), "year": m.get("year"),
                                         "monitored": bool(m.get("monitored"))})
        else:
            for s in arr._get(inst, "series") or []:
                if s.get("tmdbId"):
                    sonarr_tmdb.add(str(s["tmdbId"]))
                if s.get("tvdbId"):
                    sonarr_tvdb.add(str(s["tvdbId"]))
                st = s.get("statistics") or {}
                if not st.get("episodeFileCount"):
                    sin_ficheros.append({"instancia": inst["nombre"], "kind": "series",
                                         "title": s.get("title"), "year": s.get("year"),
                                         "monitored": bool(s.get("monitored"))})
    sin_arr = []
    for r in _titulos():
        mk = r["media_key"] or ""
        if "tmdb-" not in mk:
            continue
        tid = mk.split("tmdb-", 1)[1].split(",")[0]
        try:
            p = json.loads(r["payload"] or "{}")
        except ValueError:
            continue
        if mk.startswith("movie:"):
            if tid and tid not in radarr_ids:
                sin_arr.append({"media_key": mk, "kind": "movie", "title": p.get("title") or r["title"],
                                "year": p.get("year") or r["year"]})
        else:
            tvdb = str((p.get("ids") or {}).get("tvdb") or "")
            if tid not in sonarr_tmdb and (not tvdb or tvdb not in sonarr_tvdb):
                sin_arr.append({"media_key": mk, "kind": "series", "title": p.get("title") or r["title"],
                                "year": p.get("year") or r["year"]})
    return {"ok": True, "ts": time.time(), "sin_arr": sin_arr, "sin_ficheros": sin_ficheros,
            "total_sin_arr": len(sin_arr), "total_sin_ficheros": len(sin_ficheros)}


# ------------------------------------------- títulos sueltos
def _carpeta_segura(nombre: str) -> str:
    for ch in '/\\:*?"<>|':
        nombre = nombre.replace(ch, " - ")
    return " ".join(nombre.split()).strip(" .")[:120] or "sin titulo"


def sueltos(limite: int = 400) -> dict:
    """Películas que no viven en una carpeta propia (en la raíz de la biblioteca o mezcladas)."""
    _asegurar()
    with config.connect(busy=4000) as conn:
        libs = {r["id"]: (r["path"] or "").rstrip("/") for r in conn.execute("SELECT id, path FROM libraries")}
        filas = conn.execute(
            "SELECT id, media_key, title, year, name, path, root_id, payload FROM files"
            " WHERE kind='video' AND media_key LIKE 'movie:%'"
            " AND status NOT IN ('new','ignored','missing','unmatched','error','duplicate')"
            " ORDER BY path").fetchall()
    por_carpeta: dict = defaultdict(set)
    for f in filas:
        por_carpeta[os.path.dirname(f["path"])].add(f["media_key"])
    propuestas = []
    for f in filas:
        carpeta = os.path.dirname(f["path"])
        raiz = libs.get(f["root_id"], "")
        if not raiz:
            continue
        if carpeta != raiz and len(por_carpeta[carpeta]) <= 1:
            continue
        try:
            p = json.loads(f["payload"] or "{}")
        except ValueError:
            p = {}
        titulo = p.get("title") or f["title"] or f["name"]
        anio = p.get("year") or f["year"]
        destino_dir = os.path.join(raiz, _carpeta_segura(f"{titulo} ({anio})" if anio else titulo))
        if os.path.normpath(carpeta) == os.path.normpath(destino_dir):
            continue
        destino = os.path.join(destino_dir, f["name"])
        if os.path.exists(destino):
            continue
        propuestas.append({"id": f["id"], "src": f["path"], "dst": destino, "title": titulo,
                           "year": anio, "carpeta": carpeta, "motivo":
                           "en la raíz de la biblioteca" if carpeta == raiz else "carpeta compartida"})
    return {"ok": True, "total": len(propuestas), "items": propuestas[:limite]}


def mover_sueltos(ids: list) -> dict:
    """Mueve las películas elegidas a su carpeta. No borra nada: mueve dentro de la biblioteca."""
    movidas, errores = [], []
    with config.connect(busy=5000) as conn:
        for fid in ids:
            r = conn.execute("SELECT id, path, name, title, root_id FROM files WHERE id=?", (fid,)).fetchone()
            if not r or not os.path.isfile(r["path"]):
                errores.append(f"{fid}: no existe")
                continue
            lib = conn.execute("SELECT path FROM libraries WHERE id=?", (r["root_id"],)).fetchone()
            raiz = (lib["path"] if lib else "").rstrip("/")
            if not raiz or not os.path.normpath(r["path"]).startswith(raiz):
                errores.append(f"{r['name']}: fuera de su biblioteca")
                continue
            p = json.loads(conn.execute("SELECT payload FROM files WHERE id=?", (fid,)).fetchone()["payload"] or "{}")
            titulo = p.get("title") or r["title"] or r["name"]
            anio = p.get("year")
            destino_dir = os.path.join(raiz, _carpeta_segura(f"{titulo} ({anio})" if anio else titulo))
            destino = os.path.join(destino_dir, r["name"])
            if os.path.exists(destino):
                errores.append(f"{titulo}: ya existe {os.path.basename(destino)}")
                continue
            try:
                os.makedirs(destino_dir, exist_ok=True)
                shutil.move(r["path"], destino)
            except OSError as exc:
                errores.append(f"{titulo}: {exc}")
                continue
            conn.execute("UPDATE files SET path=?, target=?, updated=? WHERE id=?",
                         (destino, destino, time.time(), fid))
            conn.commit()
            movidas.append({"title": titulo, "src": r["path"], "dst": destino})
            _op("título suelto", r["path"], destino, "ok", "movido a su carpeta")
    return {"ok": bool(movidas), "movidas": len(movidas), "errores": errores[:10], "items": movidas}


# ------------------------------------------- etiquetas personales
def etiquetas() -> dict:
    _asegurar()
    with config.connect(busy=3000) as conn:
        filas = conn.execute(
            "SELECT etiqueta, color, COUNT(*) AS n FROM etiquetas GROUP BY etiqueta, color"
            " ORDER BY etiqueta COLLATE NOCASE").fetchall()
        total = conn.execute("SELECT COUNT(*) AS n FROM etiquetas").fetchone()["n"]
    return {"ok": True, "total": total,
            "etiquetas": [{"nombre": f["etiqueta"], "color": f["color"] or "", "n": f["n"]}
                          for f in filas]}


def etiqueta_poner(clave: str, etiqueta: str, color: str = "", quitar: bool = False) -> dict:
    _asegurar()
    etiqueta = (etiqueta or "").strip()[:30]
    if not etiqueta or not clave:
        return {"ok": False, "detalle": "faltan la clave y la etiqueta"}
    with config.connect(busy=3000) as conn:
        if quitar:
            conn.execute("DELETE FROM etiquetas WHERE media_key=? AND etiqueta=?", (clave, etiqueta))
        else:
            conn.execute("INSERT OR REPLACE INTO etiquetas(media_key, etiqueta, color, ts)"
                         " VALUES (?,?,?,?)",
                         (clave, etiqueta, (color or "").strip()[:16], time.time()))
        conn.commit()
    return {"ok": True}


def etiqueta_bulk(claves: list, etiqueta: str, color: str = "") -> dict:
    etiqueta = (etiqueta or "").strip()[:30]
    if not etiqueta or not claves:
        return {"ok": False, "detalle": "falta la etiqueta o los títulos"}
    _asegurar()
    with config.connect(busy=4000) as conn:
        for c in claves:
            if c:
                conn.execute("INSERT OR REPLACE INTO etiquetas(media_key, etiqueta, color, ts)"
                             " VALUES (?,?,?,?)",
                             (str(c), etiqueta, (color or "").strip()[:16], time.time()))
        conn.commit()
    _op("etiqueta", f"{len(claves)} títulos", etiqueta, "ok", json.dumps(claves[:20]))
    return {"ok": True, "puestos": len(claves)}


def etiquetas_mapa() -> dict:
    """{media_key: [{etiqueta, color}]} para la biblioteca."""
    _asegurar()
    with config.connect(busy=3000) as conn:
        filas = conn.execute("SELECT media_key, etiqueta, color FROM etiquetas").fetchall()
    mapa: dict = {}
    for f in filas:
        mapa.setdefault(f["media_key"], []).append({"nombre": f["etiqueta"], "color": f["color"] or ""})
    return mapa


# ------------------------------------------- bitrate sospechoso
def bitrate_bajo(limite: int = 300) -> dict:
    """Ficheros cuyo bitrate real (tamaño / duración de probe_cache) es bajo para su resolución."""
    _asegurar()
    with config.connect(busy=4000) as conn:
        filas = conn.execute(
            "SELECT f.id, f.media_key, f.title, f.season, f.episode, f.size, f.name, f.path,"
            " p.duracion FROM files f JOIN probe_cache p ON p.file_id = f.id"
            " WHERE f.kind='video' AND f.size > 10485760 AND p.duracion > 120"
            " AND f.status NOT IN ('new','ignored','missing','unmatched','error')").fetchall()
    sospechosos = []
    for r in filas:
        low = (r["name"] or "").lower()
        res = next((x for x in RES if x in low), "otra")
        mbps = (r["size"] * 8 / float(r["duracion"])) / 1_000_000
        umbral = UMBRAL_MBPS[res]
        if mbps < umbral:
            sospechosos.append({"id": r["id"], "title": r["title"], "season": r["season"],
                                "episode": r["episode"], "res": res,
                                "mbps": round(mbps, 2), "umbral": umbral,
                                "gb": round(r["size"] / 1073741824, 2),
                                "min": round(float(r["duracion"]) / 60)})
    sospechosos.sort(key=lambda x: x["mbps"])
    return {"ok": True, "analizados": len(filas), "total": len(sospechosos),
            "falta_probe": len(filas) == 0, "items": sospechosos[:limite]}


# ------------------------------------------- avisos del navegador
def aviso(titulo: str, cuerpo: str = "", tipo: str = "info") -> None:
    """Deja un aviso para el navegador. Reintenta si la base está ocupada por una tarea."""
    _asegurar()
    for intento in range(3):
        try:
            with config.connect(busy=8000) as conn:
                conn.execute("INSERT INTO notices(ts, titulo, cuerpo, tipo) VALUES (?,?,?,?)",
                             (time.time(), (titulo or "")[:160], (cuerpo or "")[:600], tipo or "info"))
                conn.execute("DELETE FROM notices WHERE ts < ?", (time.time() - 7 * 86400,))
                conn.commit()
            return
        except Exception:  # noqa: BLE001
            time.sleep(0.7)


def avisos(desde: int = 0, limite: int = 30) -> dict:
    _asegurar()
    with config.connect(busy=3000) as conn:
        filas = conn.execute("SELECT id, ts, titulo, cuerpo, tipo FROM notices WHERE id > ?"
                             " ORDER BY id LIMIT ?", (int(desde or 0), int(limite))).fetchall()
        ultimo = conn.execute("SELECT COALESCE(MAX(id),0) AS m FROM notices").fetchone()["m"]
    return {"ok": True, "items": [dict(f) for f in filas], "ultimo": ultimo}


# ------------------------------------------- series al día en Sonarr
def series_al_dia() -> dict:
    """Series de Sonarr con todos sus episodios descargados (empezadas y terminadas)."""
    salida = []
    for inst in arr.load(mask=False):
        if inst["kind"] != "sonarr":
            continue
        for s in arr._get(inst, "series") or []:
            st = s.get("statistics") or {}
            if st.get("episodeCount") and (st.get("episodeFileCount") or 0) >= st["episodeCount"]:
                salida.append({"instancia": inst["id"], "nombre_inst": inst["nombre"], "id": s["id"],
                               "title": s.get("title"), "year": s.get("year"),
                               "monitored": bool(s.get("monitored")),
                               "episodios": st.get("episodeCount"), "ruta": s.get("path")})
    pendientes = [x for x in salida if x["monitored"]]
    return {"ok": True, "total": len(salida), "items": pendientes[:400]}


def desmonitorizar(inst_id: str, ids: list) -> dict:
    """Quita la monitorización en Sonarr de las series ya completas (no borra nada)."""
    inst = arr.get(inst_id)
    if not inst:
        return {"ok": False, "detalle": "instancia desconocida"}
    hechas, errores = [], []
    for sid in ids:
        s = arr._get(inst, f"series/{sid}")
        if not s or not isinstance(s, dict):
            errores.append(f"{sid}: no se pudo leer")
            continue
        if not s.get("monitored"):
            continue
        s["monitored"] = False
        estado, _ = arr._put(inst, f"series/{sid}", s)
        if estado < 400:
            hechas.append(s.get("title"))
        else:
            errores.append(f"{s.get('title')}: HTTP {estado}")
    if hechas:
        _op("series al día", ", ".join(h[:40] for h in hechas[:10]), "sin monitorizar", "ok",
            json.dumps(errores[:6], ensure_ascii=False))
    return {"ok": bool(hechas), "desmarcadas": hechas, "errores": errores}


# ------------------------------------------- aniversarios
def aniversarios() -> dict:
    """Títulos que cumplen años redondos (5, 10, 15, 20, 25, 30, 40, 50)."""
    anio = time.localtime().tm_year
    hitos = (50, 40, 30, 25, 20, 15, 10, 5)
    grupos: dict = {}
    for r in _titulos():
        try:
            p = json.loads(r["payload"] or "{}")
        except ValueError:
            continue
        y = p.get("year") or r["year"]
        try:
            y = int(y)
        except (TypeError, ValueError):
            continue
        diferencia = anio - y
        if diferencia not in hitos:
            continue
        if float(p.get("rating") or 0) < 6.0:
            continue
        grupos.setdefault(diferencia, []).append({
            "media_key": r["media_key"], "title": p.get("title") or r["title"], "year": y,
            "kind": p.get("kind") or "movie", "rating": p.get("rating"),
            "poster": p.get("poster") if str(p.get("poster") or "").startswith("http") else None})
    salida = []
    for anios in hitos:
        items = grupos.get(anios) or []
        if items:
            items.sort(key=lambda x: -(x["rating"] or 0))
            salida.append({"anios": anios, "anio": anio - anios, "items": items[:6],
                           "total": len(items)})
    return {"ok": True, "anio": anio, "grupos": salida}
