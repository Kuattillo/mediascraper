"""Herramientas de mantenimiento: revisión asistida, huecos, salud, estadísticas, subtítulos."""
from __future__ import annotations

import json
import os
import re
import subprocess
import time
from collections import Counter, defaultdict

from . import config, parse

# --------------------------------------------------------------- exclusiones
def exclusion_patterns() -> list[str]:
    raw = config.get_setting("exclude_patterns", "")
    return [p.strip() for p in raw.splitlines() if p.strip()]


def is_excluded(path: str) -> str | None:
    for patron in exclusion_patterns():
        try:
            if re.search(patron, path, re.IGNORECASE):
                return patron
        except re.error:
            continue
    return None


# ------------------------------------------------------ revisión asistida
def review_groups() -> dict:
    """Agrupa lo que está en revisión por serie/película para decidir en bloque."""
    conn = config.connect(busy=2000)
    try:
        filas = conn.execute(
            "SELECT id, path, name, title, year, season, episode, payload FROM files"
            " WHERE status IN ('review','unmatched')").fetchall()
    finally:
        conn.close()
    grupos: dict[str, dict] = {}
    for r in filas:
        try:
            p = json.loads(r["payload"] or "{}")
        except ValueError:
            p = {}
        kind = p.get("kind") or ("series" if r["season"] is not None else "movie")
        titulo = p.get("title") or r["title"] or parse.clean_title(r["name"])
        clave = f"{kind}|{parse.title_key(titulo)}|{p.get('year') or r['year'] or ''}"
        g = grupos.setdefault(clave, {
            "key": clave, "titulo": titulo, "year": p.get("year") or r["year"],
            "kind": kind, "provider": p.get("provider"), "ids": p.get("ids") or {},
            "poster": p.get("poster"), "ficheros": [], "motivos": Counter(),
            "temporadas": set(),
        })
        motivo = ("título ambiguo" if p.get("ambiguous") else
                  "sin temporada" if kind != "movie" and r["season"] is None else
                  "sin coincidencia" if not p else "confianza baja")
        g["motivos"][motivo] += 1
        if r["season"] is not None:
            g["temporadas"].add(r["season"])
        if len(g["ficheros"]) < 400:
            g["ficheros"].append({"id": r["id"], "name": r["name"],
                                  "season": r["season"], "episode": r["episode"]})
    salida = []
    for g in grupos.values():
        g["motivos"] = dict(g["motivos"])
        g["temporadas"] = sorted(g["temporadas"])
        g["total"] = len(g["ficheros"])
        salida.append(g)
    salida.sort(key=lambda g: -g["total"])
    return {"grupos": salida, "total": sum(g["total"] for g in salida)}


def assign_season(file_ids: list[int], season: int, start_episode: int | None = None) -> int:
    """Fija la temporada (y opcionalmente numera seguido) a un lote de ficheros."""
    conn = config.connect()
    try:
        cambiados = 0
        for i, fid in enumerate(sorted(file_ids), start=1):
            row = conn.execute("SELECT id, episode FROM files WHERE id=?", (fid,)).fetchone()
            if not row:
                continue
            ep = row["episode"]
            if ep is None:
                ep = (start_episode or 1) + i - 1
            conn.execute("UPDATE files SET season=?, episode=?, status='matched',"
                         " note=NULL, updated=? WHERE id=?", (season, ep, time.time(), fid))
            cambiados += 1
        conn.commit()
    finally:
        conn.close()
    return cambiados


def renumber(file_ids: list[int], start: int = 1) -> int:
    """Numera correlativamente los episodios indicados, respetando la temporada actual."""
    conn = config.connect()
    try:
        n = 0
        for i, fid in enumerate(sorted(file_ids), start=start):
            conn.execute("UPDATE files SET episode=?, status='matched', note=NULL WHERE id=?",
                         (i, fid))
            n += 1
        conn.commit()
    finally:
        conn.close()
    return n


# ------------------------------------------------------------------ huecos
def gaps() -> list[dict]:
    """Series a las que les faltan episodios que el proveedor sí tiene."""
    conn = config.connect(busy=2000)
    try:
        filas = conn.execute(
            "SELECT title, season, episode, payload FROM files"
            " WHERE season IS NOT NULL AND payload IS NOT NULL").fetchall()
    finally:
        conn.close()
    series: dict[str, dict] = {}
    for r in filas:
        try:
            p = json.loads(r["payload"])
        except ValueError:
            continue
        clave = f"{p.get('title')}|{p.get('year')}"
        s = series.setdefault(clave, {"titulo": p.get("title"), "year": p.get("year"),
                                      "esperadas": 0, "presentes": set()})
        # el recuento de episodios es del título: solo se suma la primera vez
        if not s["esperadas"]:
            for est in p.get("seasons") or []:
                if est.get("episodes"):
                    s["esperadas"] += int(est["episodes"])
        if r["episode"]:
            s["presentes"].add((r["season"], r["episode"]))
    salida = []
    for s in series.values():
        faltan = s["esperadas"] - len(s["presentes"])
        if faltan > 0 and s["esperadas"]:
            salida.append({"titulo": s["titulo"], "year": s["year"],
                           "esperados": s["esperadas"], "presentes": len(s["presentes"]),
                           "faltan": faltan,
                           "porcentaje": round(len(s["presentes"]) * 100 / s["esperadas"])})
    salida.sort(key=lambda x: -x["faltan"])
    return salida[:200]


# ------------------------------------------------------------------ salud
def repair_missing(root_ids: list[int] | None = None, job=None) -> dict:
    """Devuelve al catálogo los ficheros marcados como ausentes que sí existen.

    Corrige el daño de las pasadas en las que una unidad estaba desmontada o una
    biblioteca desactivada: el barrido de bajas las daba todas por perdidas.
    """
    import os as _os
    conn = config.connect(busy=5000)
    out = {"revisados": 0, "recuperados": 0, "siguen_ausentes": 0}
    try:
        where = "status='missing'"
        params: list = []
        if root_ids:
            where += f" AND root_id IN ({','.join('?' * len(root_ids))})"
            params += root_ids
        filas = conn.execute(f"SELECT id, path, payload FROM files WHERE {where}",
                             params).fetchall()
        if job:
            job.set_total(len(filas))
        for fila in filas:
            if job:
                job.check()
                job.tick(1, fila["path"][-50:])
            out["revisados"] += 1
            if _os.path.exists(fila["path"]):
                conn.execute(
                    "UPDATE files SET status=?, note=NULL, last_seen=? WHERE id=?",
                    ("matched" if fila["payload"] else "new", time.time(), fila["id"]))
                out["recuperados"] += 1
            else:
                out["siguen_ausentes"] += 1
        conn.commit()
    finally:
        conn.close()
    return out


def check_health(root_ids: list[int] | None = None, job=None) -> dict:
    """ffprobe rápido sobre cada fichero: detecta rotos, vacíos o sin audio."""
    where = "kind='video' AND status NOT IN ('ignored','missing')"
    params: list = []
    if root_ids:
        where += f" AND root_id IN ({','.join('?' * len(root_ids))})"
        params += root_ids
    conn = config.connect(busy=5000)
    try:
        filas = conn.execute(f"SELECT id, path, size FROM files WHERE {where}", params).fetchall()
    finally:
        conn.close()
    if job:
        job.set_total(len(filas))
    problemas = []
    for r in filas:
        if job:
            job.check()
            job.tick(1, r["path"].rsplit("/", 1)[-1][:50])
        if (r["size"] or 0) < 1024 * 1024:
            problemas.append({"id": r["id"], "path": r["path"], "motivo": "sospechosamente pequeño"})
            continue
        try:
            salida = subprocess.run(
                ["ffprobe", "-v", "error", "-show_entries", "format=duration:stream=codec_type",
                 "-of", "json", r["path"]], capture_output=True, text=True, timeout=25)
            datos = json.loads(salida.stdout or "{}")
        except (subprocess.SubprocessError, ValueError, OSError):
            problemas.append({"id": r["id"], "path": r["path"], "motivo": "no se pudo leer"})
            continue
        streams = [s.get("codec_type") for s in datos.get("streams", [])]
        duracion = float((datos.get("format") or {}).get("duration") or 0)
        if "video" not in streams:
            problemas.append({"id": r["id"], "path": r["path"], "motivo": "sin vídeo"})
        elif "audio" not in streams:
            problemas.append({"id": r["id"], "path": r["path"], "motivo": "sin audio"})
        elif duracion < 60:
            problemas.append({"id": r["id"], "path": r["path"],
                              "motivo": f"duración {int(duracion)} s"})
    config.set_setting("health_last", json.dumps({"ts": time.time(), "problemas": problemas[:1000],
                                                  "total": len(problemas)}))
    return {"revisados": len(filas), "problemas": problemas}


def health_report() -> dict:
    raw = config.get_setting("health_last", "")
    if not raw:
        return {"ts": None, "problemas": [], "total": 0}
    try:
        return json.loads(raw)
    except ValueError:
        return {"ts": None, "problemas": [], "total": 0}


# ------------------------------------------------------------ estadísticas
RES = ("2160p", "1080p", "720p", "480p")


def library_stats() -> dict:
    conn = config.connect(busy=2000)
    try:
        filas = conn.execute(
            "SELECT f.id, f.name, f.size, f.status, f.target, f.path, f.season, f.kind,"
            " l.label AS biblioteca FROM files f LEFT JOIN libraries l ON f.root_id = l.id"
            " WHERE f.kind = 'video' AND f.status NOT IN ('ignored','missing')"
        ).fetchall()
    finally:
        conn.close()
    por_bib: dict[str, dict] = {}
    total = {"ficheros": 0, "bytes": 0, "sin_caratula": 0, "sin_subtitulos": 0,
             "resoluciones": Counter()}
    for r in filas:
        bib = r["biblioteca"] or "—"
        d = por_bib.setdefault(bib, {"ficheros": 0, "bytes": 0, "resoluciones": Counter(),
                                     "sin_caratula": 0, "sin_subtitulos": 0})
        d["ficheros"] += 1
        d["bytes"] += r["size"] or 0
        total["ficheros"] += 1
        total["bytes"] += r["size"] or 0
        low = r["name"].lower()
        res = next((x for x in RES if x in low), "otra")
        d["resoluciones"][res] += 1
        total["resoluciones"][res] += 1
        carpeta = os.path.dirname(r["path"])
        if r["season"] is not None and parse.is_season_folder(os.path.basename(carpeta)):
            carpeta = os.path.dirname(carpeta)      # el cartel vive en la carpeta de la serie
        carpeta_destino = os.path.dirname(r["target"] or r["path"])
        if r["season"] is not None and parse.is_season_folder(os.path.basename(carpeta_destino)):
            carpeta_destino = os.path.dirname(carpeta_destino)
        if not any(os.path.exists(os.path.join(c, n))
                   for c in (carpeta_destino, carpeta)
                   for n in ("poster.jpg", "folder.jpg", "cover.jpg")):
            d["sin_caratula"] += 1
            total["sin_caratula"] += 1
        base = os.path.splitext(os.path.basename(r["path"]))[0]
        tiene_sub = False
        try:
            for f in os.listdir(carpeta):
                if f.startswith(base) and f.lower().endswith((".srt", ".sub", ".ass", ".vtt")):
                    tiene_sub = True
                    break
        except OSError:
            pass
        if not tiene_sub:
            d["sin_subtitulos"] += 1
            total["sin_subtitulos"] += 1
    salida = []
    for nombre, d in sorted(por_bib.items()):
        salida.append({"biblioteca": nombre, "ficheros": d["ficheros"],
                       "gb": round(d["bytes"] / 1073741824, 1),
                       "resoluciones": dict(d["resoluciones"]),
                       "sin_caratula": d["sin_caratula"],
                       "sin_subtitulos": d["sin_subtitulos"]})
    return {"por_biblioteca": salida,
            "total": {"ficheros": total["ficheros"],
                      "gb": round(total["bytes"] / 1073741824, 1),
                      "resoluciones": dict(total["resoluciones"]),
                      "sin_caratula": total["sin_caratula"],
                      "sin_subtitulos": total["sin_subtitulos"]}}


# ------------------------------------------------------- deshacer por lote
def undo_batches(limit: int = 30) -> list[dict]:
    """Agrupa las operaciones en sesiones de 10 minutos para poder revertirlas juntas."""
    conn = config.connect(busy=2000)
    try:
        filas = conn.execute("SELECT id, ts, action, src, dst, undone FROM ops"
                             " ORDER BY ts DESC LIMIT 2000").fetchall()
    finally:
        conn.close()
    lotes: list[dict] = []
    actual = None
    for r in sorted(filas, key=lambda x: -x["ts"]):
        if actual is None or actual["desde"] - r["ts"] > 600:
            actual = {"desde": r["ts"], "hasta": r["ts"], "ops": [], "acciones": Counter()}
            lotes.append(actual)
        actual["hasta"] = r["ts"]
        actual["ops"].append(r["id"])
        actual["acciones"][r["action"]] += 1
    for lote in lotes:
        lote["acciones"] = dict(lote["acciones"])
        lote["operaciones"] = len(lote["ops"])
        lote["cuando"] = lote["desde"]
    return lotes[:limit]


# ---------------------------------------------------------- datos del episodio
def media_info(path: str) -> dict:
    """Codecs, resolución, duración y pistas, con ffprobe."""
    try:
        salida = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries",
             "format=duration,bit_rate:stream=codec_type,codec_name,width,height,"
             "channels,channel_layout:stream_tags=language",
             "-of", "json", path], capture_output=True, text=True, timeout=25)
        datos = json.loads(salida.stdout or "{}")
    except (subprocess.SubprocessError, ValueError, OSError):
        return {}
    fmt = datos.get("format") or {}
    info = {"duracion": None, "bitrate": None, "video": None, "audio": [], "subtitulos": []}
    if fmt.get("duration"):
        info["duracion"] = int(float(fmt["duration"]))
    if fmt.get("bit_rate"):
        info["bitrate"] = int(fmt["bit_rate"]) // 1000
    for st in datos.get("streams") or []:
        tipo = st.get("codec_type")
        idioma = (st.get("tags") or {}).get("language")
        if tipo == "video" and info["video"] is None:
            info["video"] = {"codec": st.get("codec_name"),
                             "ancho": st.get("width"), "alto": st.get("height")}
        elif tipo == "audio":
            info["audio"].append({"codec": st.get("codec_name"),
                                  "canales": st.get("channels"),
                                  "idioma": idioma})
        elif tipo == "subtitle":
            info["subtitulos"].append(idioma or "?")
    return info


def episode_sheet(file_id: int) -> dict:
    """Todo lo que se sabe de un episodio: fichero, metadatos locales y del proveedor."""
    conn = config.connect(busy=3000)
    try:
        r = conn.execute("SELECT * FROM files WHERE id=?", (file_id,)).fetchone()
    finally:
        conn.close()
    if not r:
        return {}
    try:
        payload = json.loads(r["payload"] or "{}")
    except ValueError:
        payload = {}
    ruta = r["path"]
    base = os.path.splitext(ruta)[0]
    carpeta = os.path.dirname(ruta)

    def existe(p):
        return os.path.exists(p)

    nfo = f"{base}.nfo"
    datos_nfo = {}
    if existe(nfo):
        try:
            import xml.etree.ElementTree as ET
            arbol = ET.parse(nfo).getroot()
            for etiqueta in ("title", "plot", "aired", "rating", "season", "episode"):
                nodo = arbol.find(etiqueta)
                if nodo is not None and (nodo.text or "").strip():
                    datos_nfo[etiqueta] = nodo.text.strip()
        except (ET.ParseError, OSError):
            datos_nfo = {}

    imagenes = []
    for candidato in (f"{base}-thumb.jpg", f"{base}.jpg", f"{base}-fanart.jpg"):
        if existe(candidato):
            imagenes.append(candidato)

    return {
        "id": r["id"],
        "path": ruta,
        "carpeta": carpeta,
        "name": r["name"],
        "season": r["season"],
        "episode": r["episode"],
        "status": r["status"],
        "title": payload.get("episode_title") or datos_nfo.get("title") or "",
        "serie": payload.get("title"),
        "overview": datos_nfo.get("plot") or payload.get("episode_overview") or "",
        "aired": datos_nfo.get("aired") or payload.get("episode_airdate"),
        "rating": datos_nfo.get("rating") or payload.get("rating"),
        "size": r["size"],
        "mtime": r["mtime"],
        "added": r["first_seen"] or r["updated"],
        "target": r["target"],
        "nfo": existe(nfo),
        "imagenes": imagenes,
        "media": media_info(ruta) if existe(ruta) else {},
        "payload": {k: payload.get(k) for k in ("title", "year", "provider", "ids")},
    }


# ------------------------------------------------------------- estadísticas
def stats(filtro: dict | None = None) -> dict:
    """Totales, estados, resoluciones, décadas, géneros y reparto por biblioteca."""
    filtro = filtro or {}
    conn = config.connect(busy=2000)
    try:
        filas = conn.execute(
            "SELECT f.id, f.name, f.size, f.status, f.season, f.payload, f.genres,"
            " l.id AS lib_id, l.label AS biblioteca, l.kind AS lib_kind, l.audience"
            " FROM files f LEFT JOIN libraries l ON f.root_id = l.id").fetchall()
    finally:
        conn.close()

    estados = Counter()
    resoluciones = Counter()
    decadas = Counter()
    generos = Counter()
    por_biblioteca: dict[str, dict] = {}
    tipos = Counter()
    total_bytes = 0
    total_fich = 0
    titulos: set[str] = set()

    for r in filas:
        try:
            payload = json.loads(r["payload"] or "{}")
        except ValueError:
            payload = {}
        kind = payload.get("kind") or ("music" if r["lib_kind"] == "music" else "movie")
        if kind == "anime":
            kind = "series"
        if filtro.get("kind") and kind != filtro["kind"]:
            continue
        if filtro.get("lib") and r["lib_id"] != int(filtro["lib"]):
            continue
        if filtro.get("audience") and r["audience"] != filtro["audience"]:
            continue
        if filtro.get("status") and r["status"] not in str(filtro["status"]).split(","):
            continue

        total_fich += 1
        total_bytes += r["size"] or 0
        tipos[kind] += 1
        clave = payload.get("title") or r["name"]
        titulos.add(f"{kind}|{parse.title_key(str(clave))}")
        estados[r["status"]] += 1
        bajo = (r["name"] or "").lower()
        resoluciones[next((x for x in RES if x in bajo), "otra")] += 1
        anio = payload.get("year")
        if anio:
            decadas[f"{(int(anio) // 10) * 10}s"] += 1
        generos_fila = r["genres"] or ",".join(payload.get("genres") or [])
        for g in (generos_fila).split(","):
            g = g.strip()
            if g:
                generos[g] += 1
        b = por_biblioteca.setdefault(r["biblioteca"] or "—",
                                      {"ficheros": 0, "bytes": 0, "titulos": set()})
        b["ficheros"] += 1
        b["bytes"] += r["size"] or 0
        b["titulos"].add(f"{kind}|{parse.title_key(str(clave))}")

    return {
        "totales": {"ficheros": total_fich, "gb": round(total_bytes / 1073741824, 1),
                    "titulos": len(titulos)},
        "por_tipo": dict(tipos),
        "por_estado": dict(estados),
        "por_resolucion": dict(resoluciones),
        "por_decada": dict(sorted(decadas.items())),
        "por_genero": dict(generos.most_common(10)),
        "por_biblioteca": [{"biblioteca": k, "ficheros": v["ficheros"],
                            "gb": round(v["bytes"] / 1073741824, 1),
                            "titulos": len(v["titulos"])}
                           for k, v in sorted(por_biblioteca.items())],
    }
