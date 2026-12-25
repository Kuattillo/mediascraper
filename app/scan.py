"""Escaneo de bibliotecas: descubre ficheros y detecta altas/cambios/bajas."""
from __future__ import annotations

import os
import time

from . import config, parse, tools


def _should_skip_dir(name: str) -> bool:
    if name.lower() in SISTEMA:
        return True
    if name in config.SKIP_DIRS:
        return True
    if name.startswith(".") and name not in (".", ".."):
        return True
    return name == config.REVIEW_DIRNAME


def walk_library(lib: dict, max_depth: int = 6, on_dir=None):
    root = lib["path"]
    if not os.path.isdir(root):
        return
    base_depth = root.rstrip("/").count("/")
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        if dirpath.rstrip("/").count("/") - base_depth >= max_depth:
            dirnames[:] = []
        dirnames[:] = [d for d in dirnames
                       if not _should_skip_dir(d) and not parse.is_extra_folder(d)]
        if on_dir is not None:
            bajos = {f.lower() for f in filenames}
            poster = next((f for f in ("poster.jpg", "folder.jpg", "cover.jpg") if f in bajos), None)
            fanart = next((f for f in ("fanart.jpg", "backdrop.jpg", "background.jpg") if f in bajos), None)
            on_dir(dirpath, poster, fanart)
        for fn in filenames:
            ext = os.path.splitext(fn)[1].lower()
            if ext in config.SKIP_EXT:
                continue
            if ext not in config.VIDEO_EXT and ext not in config.AUDIO_EXT:
                continue
            if fn.startswith(".") or fn.endswith(".part"):
                continue
            if fn.rsplit(".", 1)[0].lower() in ("theme", "sample", "trailer"):
                continue
            if parse.is_extra_file(fn):
                continue
            if tools.is_excluded(os.path.join(dirpath, fn)):
                continue
            yield os.path.join(dirpath, fn), fn, ext


SISTEMA = {"#recycle", "@eadir", ".@__thumb", "$recycle.bin", ".trash", ".trashes",
           "lost+found", ".snapshot"}


def scan_all(progress=None, root_ids: list[int] | None = None, job=None) -> dict:
    """Recorre todas las bibliotecas y sincroniza la tabla `files`."""
    stats = {"seen": 0, "new": 0, "changed": 0, "gone": 0, "errors": 0}
    now = time.time()
    libs = config.libraries()
    if config.get_setting("music_enabled", "1") != "1":
        libs = [l for l in libs if l["kind"] != "music"]
    if root_ids:
        libs = [l for l in libs if l["id"] in root_ids]
    conn = config.connect()
    try:
        total = 0
        arte: dict[str, tuple] = {}
        recorridas: dict[int, int] = {}
        for lib in libs:
            if not os.path.isdir(lib["path"]):
                stats.setdefault("sin_acceso", []).append(lib["path"])
                continue
            recorridas[lib["id"]] = 0
            if job:
                job.say(f"recorriendo {lib.get('label') or lib['path']}")
            def _anota(dirpath, poster, fanart):
                arte[dirpath] = (poster, fanart)

            for path, name, ext in walk_library(lib, on_dir=_anota):
                total += 1
                if job:
                    job.set_total(total)
                    job.tick(1, f"{stats['new']} nuevos · {path.rsplit('/', 1)[-1][:40]}")
                stats["seen"] += 1
                recorridas[lib["id"]] = recorridas.get(lib["id"], 0) + 1
                try:
                    st = os.stat(path)
                except OSError:
                    stats["errors"] += 1
                    continue
                row = conn.execute(
                    "SELECT id, size, mtime, status FROM files WHERE path=?", (path,)
                ).fetchone()
                kind = "music" if ext in config.AUDIO_EXT else "video"
                if row is None:
                    conn.execute(
                        "INSERT INTO files(root_id, path, name, size, mtime, kind,"
                        " status, last_seen, updated) VALUES (?,?,?,?,?,?,'new',?,?)",
                        (lib["id"], path, name, st.st_size, st.st_mtime, kind, now, now),
                    )
                    stats["new"] += 1
                elif row["size"] != st.st_size or abs((row["mtime"] or 0) - st.st_mtime) > 1:
                    conn.execute(
                        "UPDATE files SET size=?, mtime=?, status='new', last_seen=?,"
                        " updated=?, media_key=NULL, target=NULL, confidence=0 WHERE id=?",
                        (st.st_size, st.st_mtime, now, now, row["id"]),
                    )
                    stats["changed"] += 1
                else:
                    # Reaparece un fichero que se dio por ausente: vuelve al catálogo
                    conn.execute(
                        "UPDATE files SET last_seen=?, status=CASE WHEN status='missing'"
                        " THEN (CASE WHEN payload IS NOT NULL THEN 'matched' ELSE 'new' END)"
                        " ELSE status END WHERE id=?", (now, row["id"]))
                if progress and stats["seen"] % 250 == 0:
                    conn.commit()
                    progress(stats)
        # arte por carpeta: evita cientos de stat al cargar la rejilla
        ahora = time.time()
        for dirpath, (poster, fanart) in arte.items():
            conn.execute(
                "INSERT INTO folder_art(path, poster, fanart, ts) VALUES (?,?,?,?)"
                " ON CONFLICT(path) DO UPDATE SET poster=excluded.poster,"
                " fanart=excluded.fanart, ts=excluded.ts",
                (dirpath, poster, fanart, ahora))
        conn.commit()
        # Bajas: solo en las bibliotecas realmente recorridas esta pasada y con contenido.
        # Una unidad desmontada o una biblioteca desactivada (p. ej. música) no son «bajas».
        alcance = [i for i, n in recorridas.items() if n > 0]
        if alcance:
            marks = ",".join("?" * len(alcance))
            cur = conn.execute(
                "UPDATE files SET status='missing' WHERE last_seen < ?"
                " AND status NOT IN ('missing','ignored')"
                f" AND root_id IN ({marks})", (now - 5, *alcance))
            stats["gone"] = cur.rowcount or 0
        else:
            stats["gone"] = 0
        conn.commit()
    finally:
        conn.close()
    return stats


def library_for(root_id: int) -> dict | None:
    with config.connect() as conn:
        row = conn.execute("SELECT * FROM libraries WHERE id=?", (root_id,)).fetchone()
    return dict(row) if row else None


def relative_parts(path: str, root: str) -> list[str]:
    rel = path[len(root):].lstrip("/")
    return rel.split("/") if rel else []


def series_hint(path: str, root: str) -> tuple[str | None, int | None]:
    """Devuelve (título sugerido por carpeta, temporada por nombre de carpeta)."""
    parts = relative_parts(path, root)
    if len(parts) >= 3:
        num = parse.season_number(parts[-2])
        if num is not None:
            return parts[0], num
        return parts[0], None
    if len(parts) == 2:
        return parts[0], None
    return None, None


def rescan_folder(folder: str, root_id: int, job=None) -> dict:
    """Vuelve a mirar una única carpeta: altas, cambios y bajas, sin tocar el resto."""
    stats = {"nuevos": 0, "cambiados": 0, "ausentes": 0, "vistos": 0}
    if not os.path.isdir(folder):
        return stats
    ahora = time.time()
    conn = config.connect()
    try:
        vistos = set()
        lib = {"id": root_id, "path": folder}
        for path, name, ext in walk_library(lib, max_depth=4):
            if job:
                job.check()
            stats["vistos"] += 1
            vistos.add(path)
            try:
                st = os.stat(path)
            except OSError:
                continue
            row = conn.execute("SELECT id, size, mtime, status FROM files WHERE path=?",
                               (path,)).fetchone()
            kind = "music" if ext in config.AUDIO_EXT else "video"
            if row is None:
                conn.execute(
                    "INSERT INTO files(root_id, path, name, size, mtime, kind, status,"
                    " last_seen, updated, first_seen) VALUES (?,?,?,?,?,?,'new',?,?,?)",
                    (root_id, path, name, st.st_size, st.st_mtime, kind, ahora, ahora, ahora))
                stats["nuevos"] += 1
            elif row["size"] != st.st_size or abs((row["mtime"] or 0) - st.st_mtime) > 1:
                conn.execute(
                    "UPDATE files SET size=?, mtime=?, status='new', last_seen=?, updated=?,"
                    " media_key=NULL, target=NULL, confidence=0 WHERE id=?",
                    (st.st_size, st.st_mtime, ahora, ahora, row["id"]))
                stats["cambiados"] += 1
            else:
                # vuelve al catálogo si estaba dado por perdido y sigue en su sitio
                conn.execute(
                    "UPDATE files SET last_seen=?, status=CASE WHEN status='missing'"
                    " THEN (CASE WHEN payload IS NOT NULL THEN 'matched' ELSE 'new' END)"
                    " ELSE status END WHERE id=?", (ahora, row["id"]))
        for r in conn.execute("SELECT id, path FROM files WHERE root_id=?", (root_id,)).fetchall():
            if r["path"].startswith(folder + "/") and r["path"] not in vistos:
                conn.execute("UPDATE files SET status='missing' WHERE id=?", (r["id"],))
                stats["ausentes"] += 1
        conn.commit()
    finally:
        conn.close()
    return stats
