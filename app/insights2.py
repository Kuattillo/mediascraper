"""Análisis adicional: evolución del espacio, residuos, búsqueda global y faltantes en bloque."""
from __future__ import annotations

import json
import os
import re
import shutil
import time

from . import config

VIDEO_EXT = config.VIDEO_EXT
BASURA_EXT = (".part", ".tmp", ".!qb", ".crdownload", ".downloading", ".aria2")
RE_SAMPLE = re.compile(r"(^|[\.\s_\-\[\(])(sample|muestra)([\.\s_\-\]\)]|$)", re.I)


# ------------------------------------------------------- evolución del espacio
def _asegurar_historial() -> None:
    with config.connect() as conn:
        conn.execute("CREATE TABLE IF NOT EXISTS space_history ("
                     "dia TEXT NOT NULL, root_id INTEGER NOT NULL, bytes INTEGER, libre INTEGER,"
                     " total INTEGER, ts REAL, PRIMARY KEY (dia, root_id))")
        conn.commit()


def snapshot_espacio() -> dict:
    """Guarda la foto de hoy: bytes indexados y espacio libre por biblioteca."""
    _asegurar_historial()
    dia = time.strftime("%Y-%m-%d")
    with config.connect() as conn:
        libs = {r["id"]: dict(r) for r in conn.execute("SELECT * FROM libraries")}
        filas = conn.execute(
            "SELECT root_id, COALESCE(SUM(size),0) AS bytes FROM files WHERE kind='video'"
            " GROUP BY root_id").fetchall()
        ahora = time.time()
        guardadas = 0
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
            conn.execute("INSERT INTO space_history(dia, root_id, bytes, libre, total, ts)"
                         " VALUES (?,?,?,?,?,?) ON CONFLICT(dia, root_id) DO UPDATE SET"
                         " bytes=excluded.bytes, libre=excluded.libre, total=excluded.total,"
                         " ts=excluded.ts", (dia, r["root_id"], r["bytes"], libre, total, ahora))
            guardadas += 1
        conn.commit()
    config.set_setting("last_snapshot", str(time.time()))
    return {"ok": True, "dia": dia, "bibliotecas": guardadas}


def evolucion(dias: int = 90) -> dict:
    """Serie histórica del espacio y estimación de días que quedan al ritmo actual."""
    _asegurar_historial()
    from datetime import date, timedelta
    hoy = date.today()
    desde = (hoy - timedelta(days=max(1, dias))).isoformat()
    with config.connect() as conn:
        filas = conn.execute(
            "SELECT dia, SUM(bytes) AS bytes, SUM(libre) AS libre, SUM(total) AS total"
            " FROM space_history WHERE dia >= ? GROUP BY dia ORDER BY dia", (desde,)).fetchall()
        por_lib = conn.execute(
            "SELECT h.dia, h.root_id, h.bytes, l.label FROM space_history h"
            " LEFT JOIN libraries l ON l.id=h.root_id WHERE h.dia >= ? ORDER BY h.dia",
            (desde,)).fetchall()
    serie = [{"dia": f["dia"], "bytes": f["bytes"], "libre": f["libre"], "total": f["total"]}
             for f in filas]
    crecimiento = None
    if len(serie) >= 2:
        dias_reales = max(1, (date.fromisoformat(serie[-1]["dia"])
                              - date.fromisoformat(serie[0]["dia"])).days)
        crecimiento = (serie[-1]["bytes"] - serie[0]["bytes"]) / dias_reales
    dias_restantes = None
    if serie and serie[-1].get("libre") is not None and crecimiento and crecimiento > 0:
        dias_restantes = int(serie[-1]["libre"] / crecimiento)
    libs: dict[int, dict] = {}
    for f in por_lib:
        d = libs.setdefault(f["root_id"], {"label": f["label"] or str(f["root_id"]), "serie": []})
        d["serie"].append({"dia": f["dia"], "bytes": f["bytes"]})
    return {"ok": True, "serie": serie, "por_biblioteca": list(libs.values()),
            "crecimiento_dia": crecimiento, "dias_restantes": dias_restantes}


# ------------------------------------------------------------ residuos (basura)
def residuos(limite: int = 2000, job=None) -> dict:
    """Recorre las bibliotecas buscando muestras, descargas a medias, vacíos y .nfo huérfanos."""
    with config.connect() as conn:
        libs = [dict(r) for r in conn.execute("SELECT * FROM libraries WHERE enabled=1")]
    encontrados: list[dict] = []
    def apunta(ruta, motivo, bytes_):
        encontrados.append({"path": ruta, "motivo": motivo, "bytes": bytes_ or 0})
    visitados = 0
    for lib in libs:
        raiz = (lib.get("path") or "").rstrip("/")
        if not raiz or not os.path.isdir(raiz):
            continue
        for base, dirs, ficheros in os.walk(raiz):
            dirs[:] = [d for d in dirs if d not in ("@eaDir", "#recycle", ".trash", ".Trash",
                                                    "$RECYCLE.BIN", "lost+found")]
            visitados += 1
            if job and visitados % 40 == 0:
                job.check()
                job.say(f"rastreando · {visitados} carpetas · {len(encontrados)} restos")
            if not ficheros and not dirs and os.path.normpath(base) != os.path.normpath(raiz):
                apunta(base, "carpeta vacía", 0)
                continue
            nombres = {os.path.splitext(n)[0].lower() for n in ficheros}
            for n in ficheros:
                ruta = os.path.join(base, n)
                minus = n.lower()
                ext = os.path.splitext(minus)[1]
                try:
                    tam = os.path.getsize(ruta)
                except OSError:
                    continue
                if ext in BASURA_EXT or minus.endswith(BASURA_EXT):
                    apunta(ruta, "descarga a medias", tam)
                elif tam == 0:
                    apunta(ruta, "fichero vacío", 0)
                elif ext in VIDEO_EXT and RE_SAMPLE.search(os.path.splitext(n)[0]) and tam < 900 * 1024 * 1024:
                    apunta(ruta, "muestra (sample)", tam)
                elif ext == ".nfo" and os.path.splitext(n)[0].lower() not in nombres:
                    apunta(ruta, ".nfo huérfano", tam)
            if len(encontrados) >= limite:
                break
    total = sum(x["bytes"] for x in encontrados)
    por_motivo: dict[str, int] = {}
    for x in encontrados:
        por_motivo[x["motivo"]] = por_motivo.get(x["motivo"], 0) + 1
    return {"ok": True, "items": encontrados[:limite], "total": len(encontrados),
            "bytes": total, "por_motivo": por_motivo, "carpetas": visitados}


def mover_residuos(paths: list[str]) -> dict:
    """Mueve a la papelera de la biblioteca los restos indicados (nunca borra)."""
    with config.connect() as conn:
        libs = sorted([r["path"] for r in conn.execute("SELECT path FROM libraries")],
                      key=len, reverse=True)
    movidos, fallos, bytes_ = 0, [], 0
    hoy = time.strftime("%Y%m%d")
    for ruta in paths or []:
        ruta = os.path.abspath(ruta)
        raiz = next((l for l in libs if ruta.startswith(l.rstrip("/") + "/")), None)
        if not raiz:
            fallos.append(ruta)
            continue
        rel = os.path.relpath(ruta, raiz)
        if rel.startswith(".trash"):
            continue
        destino = os.path.join(raiz, ".trash", hoy, rel)
        try:
            if os.path.isdir(ruta):
                os.makedirs(os.path.dirname(destino), exist_ok=True)
                shutil.move(ruta, destino)
            else:
                os.makedirs(os.path.dirname(destino), exist_ok=True)
                if os.path.exists(destino):
                    os.remove(destino)
                shutil.move(ruta, destino)
                bytes_ += 0
            movidos += 1
        except OSError as exc:
            fallos.append(f"{ruta}: {exc}")
    return {"ok": True, "movidos": movidos, "fallos": fallos[:20], "bytes": bytes_}


# -------------------------------------------------------------- búsqueda global
_CACHE_TITULOS: dict = {"ts": 0.0, "items": []}


def _titulos_indice() -> list[dict]:
    """Lista de títulos (media_key) con título, año, tipo y biblioteca, en caché 60 s."""
    if time.time() - _CACHE_TITULOS["ts"] < 60 and _CACHE_TITULOS["items"]:
        return _CACHE_TITULOS["items"]
    from .parse import title_key
    with config.connect() as conn:
        libs = {r["id"]: r["label"] for r in conn.execute("SELECT id, label FROM libraries")}
        filas = conn.execute(
            "SELECT media_key, MAX(title) AS title, MAX(year) AS year, MAX(root_id) AS root_id,"
            " MAX(id) AS file_id FROM files WHERE media_key IS NOT NULL AND payload IS NOT NULL"
            " AND kind <> 'music'"
            " AND status NOT IN ('new','ignored','missing','unmatched','error')"
            " GROUP BY media_key").fetchall()
    items = [{"media_key": f["media_key"], "title": f["title"], "year": f["year"],
              "file_id": f["file_id"], "tipo": (f["media_key"] or "").split(":", 1)[0],
              "biblioteca": libs.get(f["root_id"]),
              "clave": title_key(f["title"] or ""), "norm": title_key(f["title"] or "")}
             for f in filas]
    _CACHE_TITULOS.update(ts=time.time(), items=items)
    return items


def buscar(q: str, limite: int = 12) -> dict:
    """Búsqueda global: títulos, personas y ficheros sueltos por nombre."""
    from .parse import title_key
    q = (q or "").strip()
    if len(q) < 2:
        return {"ok": True, "titulos": [], "personas": [], "ficheros": []}
    aguja = title_key(q)
    bruto = q.lower()
    titulos = []
    for it in _titulos_indice():
        if aguja and aguja in it["clave"]:
            titulos.append(it)
        elif bruto in (it["title"] or "").lower():
            titulos.append(it)
    titulos.sort(key=lambda x: (0 if x["clave"].startswith(aguja) else 1, -(x["year"] or 0)))
    personas, vistos = [], set()
    with config.connect() as conn:
        filas = conn.execute("SELECT DISTINCT people FROM files WHERE people LIKE ? LIMIT 400",
                             (f"%{q}%",)).fetchall()
        ficheros = conn.execute("SELECT id, name, path, media_key FROM files WHERE name LIKE ?"
                                " LIMIT 20", (f"%{q}%",)).fetchall()
    for f in filas:
        try:
            gente = json.loads(f["people"] or "[]")
        except ValueError:
            continue
        for p in gente if isinstance(gente, list) else []:
            nombre = p.get("name") if isinstance(p, dict) else str(p)
            if nombre and bruto in nombre.lower() and nombre not in vistos:
                vistos.add(nombre)
                personas.append({"name": nombre, "id": p.get("id") if isinstance(p, dict) else None})
    return {"ok": True, "titulos": titulos[:limite], "personas": personas[:6],
            "ficheros": [{"id": f["id"], "name": f["name"], "path": f["path"],
                          "media_key": f["media_key"]} for f in ficheros[:10]]}


# --------------------------------------------------- faltantes en bloque (Sonarr)
def pendientes_sonarr(limite: int = 500) -> list[dict]:
    """Series de la base de datos con episodios que faltan, para pedirlas a Sonarr."""
    with config.connect() as conn:
        filas = conn.execute(
            "SELECT media_key, MAX(title) AS title, MAX(year) AS year, MAX(payload) AS payload,"
            " MAX(id) AS file_id, COUNT(*) AS tengo, MAX(id) AS ultimo"
            " FROM files WHERE kind='video' AND media_key LIKE 'series:%' GROUP BY media_key")
        salida = []
        for f in filas:
            try:
                p = json.loads(f["payload"] or "{}")
            except ValueError:
                p = {}
            esperados = 0
            for est in p.get("seasons") or []:
                if est.get("episodes") and est.get("season") != 0:
                    esperados += int(est["episodes"])
            if not esperados or f["tengo"] >= esperados:
                continue
            ids = p.get("ids") or {}
            if not (ids.get("tvdb") or ids.get("tmdb")):
                continue
            salida.append({"file_id": f["file_id"], "media_key": f["media_key"],
                           "title": f["title"], "year": f["year"],
                           "tengo": f["tengo"], "esperados": esperados,
                           "faltan": esperados - f["tengo"], "ids": ids})
    salida.sort(key=lambda x: -x["faltan"])
    return salida[:limite]
