"""Cálculo de rutas destino compatibles con Plex y Jellyfin."""
from __future__ import annotations

import json
import os
import re
import time

from . import config, parse
from . import template as tpl

QUALITY_RE = re.compile(r"(?i)\b(2160p|1080p|720p|480p|4k|remux|bluray|bdrip|web-?dl|webrip|hdtv)\b")


def _payload(row) -> dict:
    try:
        return json.loads(row["payload"] or "{}")
    except ValueError:
        return {}


def quality_tag(name: str) -> str | None:
    m = QUALITY_RE.search(name.replace(".", " "))
    if not m:
        return None
    tag = m.group(1).lower().replace("web-dl", "WEB-DL").replace("webdl", "WEB-DL")
    return tag.upper() if tag in ("4k",) else tag


def _with_ext(name: str, ext: str) -> str:
    return name if name.lower().endswith(ext) else f"{name}{ext}"


def movie_target(lib: dict, row, payload: dict, taken: set[str]) -> str:
    title = parse.safe_name(payload.get("title") or row["title"] or "Sin titulo")
    year = payload.get("year") or row["year"]
    folder = f"{title} ({year})" if year else title
    ext = os.path.splitext(row["name"])[1].lower()
    tmpl = config.get_setting("movie_template", tpl.DEFAULT_MOVIE)
    ctx = tpl.build_context(row, payload, row["name"])
    name = _with_ext(tpl.render(tmpl, ctx), ext)
    dst = os.path.join(lib["path"], folder, name)
    if dst.lower() in taken:
        q = quality_tag(row["name"])
        suffix = f" - {q}" if q else f" - {os.path.splitext(row['name'])[0][-20:]}"
        dst = os.path.join(lib["path"], folder,
                           f"{os.path.splitext(name)[0]}{suffix}{ext}")
    return dst


def series_target(lib: dict, row, payload: dict) -> str:
    title = parse.safe_name(payload.get("title") or row["title"] or "Sin titulo")
    year = payload.get("year")
    folder = f"{title} ({year})" if year else title
    season = row["season"]
    episode = row["episode"]
    ep_end = payload.get("episode_end") or 0
    ext = os.path.splitext(row["name"])[1].lower()
    if season is None:
        return ""
    s_tag = f"S{int(season):02d}"
    if episode is None:
        e_tag = ""
    elif isinstance(ep_end, int) and ep_end != episode and 0 < ep_end - episode < 5:
        e_tag = f"E{int(episode):02d}-E{int(ep_end):02d}"
    else:
        e_tag = f"E{int(episode):02d}"
    ep_title = (payload.get("episode_title") or "").strip()
    ep_title = parse.safe_name(ep_title, 90) if ep_title else ""
    payload = dict(payload, episode_title=ep_title)
    tmpl = config.get_setting("episode_template", tpl.DEFAULT_EPISODE)
    ctx = tpl.build_context(row, payload, row["name"])
    name = tpl.render(tmpl, ctx)
    # Plex y Jellyfin exigen SxxExx en el nombre: si la plantilla no lo trae, se antepone.
    if f"S{int(season):02d}E" not in name and s_tag + e_tag not in name:
        name = f"{title} - {s_tag}{e_tag} - {name}" if name else f"{title} - {s_tag}{e_tag}"
    name = _with_ext(name, ext)
    season_dir = "Specials" if int(season) == 0 else f"Season {int(season):02d}"
    return os.path.join(lib["path"], folder, season_dir, name)


def music_target(lib: dict, row, payload: dict) -> str:
    artist = parse.safe_name(payload.get("artist") or "Artista desconocido")
    album = parse.safe_name(payload.get("album") or "Album desconocido")
    year = payload.get("year")
    folder = f"{album} ({year})" if year else album
    ext = os.path.splitext(row["name"])[1].lower()
    track = payload.get("track")
    title = parse.safe_name(payload.get("title") or row["name"].rsplit(".", 1)[0])
    prefix = f"{int(track):02d} - " if track else ""
    return os.path.join(lib["path"], artist, folder, f"{prefix}{title}{ext}")


def plan_all(only_matched: bool = True, root_ids: list[int] | None = None,
             file_ids: list[int] | None = None, job=None) -> dict:
    stats = {"planned": 0, "ok": 0, "skipped": 0}
    conn = config.connect()
    libs = {lib["id"]: lib for lib in config.libraries()}
    try:
        where = "status IN ('matched','planned','ok','applied','duplicate')"
        params: list = []
        if root_ids:
            where += f" AND root_id IN ({','.join('?' * len(root_ids))})"
            params += root_ids
        if file_ids:
            where += f" AND id IN ({','.join('?' * len(file_ids))})"
            params += file_ids
        rows = conn.execute(
            f"SELECT * FROM files WHERE {where}"
            " ORDER BY root_id, (status='applied') DESC, path", params
        ).fetchall()
        try:
            ignoradas = {f["key"] for f in conn.execute("SELECT key FROM dup_ignored")}
        except Exception:  # noqa: BLE001
            ignoradas = set()
        taken: set[str] = set()
        seen_media: set[tuple] = set()
        # Rutas ya ocupadas por ficheros existentes (para no pisar nada)
        for r in conn.execute("SELECT target FROM files WHERE target IS NOT NULL AND target != ''"):
            if r["target"]:
                taken.add(r["target"].lower())

        if job:
            job.set_total(len(rows))
        for row in rows:
            if job:
                job.check()
                job.tick(1, row["name"][:60])
            lib = libs.get(row["root_id"])
            if not lib:
                continue
            payload = _payload(row)
            kind = payload.get("kind") or ("music" if row["kind"] == "music" else "movie")
            mk = row["media_key"]
            dup_key = (row["root_id"], kind, mk, row["season"] if kind != "movie" else None,
                       row["episode"] if kind != "movie" else None)
            if mk and dup_key in seen_media and mk not in ignoradas:
                conn.execute(
                    "UPDATE files SET status='duplicate', target=NULL,"
                    " note='ya existe una copia en esta biblioteca', updated=? WHERE id=?",
                    (time.time(), row["id"]),
                )
                stats["skipped"] += 1
                continue
            if mk:
                seen_media.add(dup_key)
            if row["status"] == "applied":
                # Ya organizado: solo se usa para detectar duplicados.
                continue
            if kind == "music":
                dst = music_target(lib, row, payload)
            elif kind in ("series", "anime") or lib["kind"] in ("series", "anime"):
                dst = series_target(lib, row, payload)
            else:
                dst = movie_target(lib, row, payload, taken)
            if row["status"] == "ok" and not lib.get("restructure", 1):
                stats["ok"] += 1
                continue
            if not lib.get("restructure", 1):
                # ubicación marcada como «No renombrar»: no se planifica nada
                conn.execute("UPDATE files SET status='matched', target=NULL,"
                             " note='biblioteca sin renombrado', updated=? WHERE id=?",
                             (time.time(), row["id"]))
                stats["skipped"] += 1
                continue
            if not dst:
                conn.execute("UPDATE files SET status='review', note='temporada desconocida',"
                             " updated=? WHERE id=?", (time.time(), row["id"]))
                stats["skipped"] += 1
                continue
            taken.add(dst.lower())
            if os.path.normpath(dst) == os.path.normpath(row["path"]):
                status = "ok"
                stats["ok"] += 1
            elif os.path.exists(dst) and os.path.normpath(dst) != os.path.normpath(row["path"]):
                status = "conflict"
                stats["skipped"] += 1
            else:
                status = "planned"
                stats["planned"] += 1
            conn.execute("UPDATE files SET target=?, status=?, updated=? WHERE id=?",
                         (dst, status, time.time(), row["id"]))
            if stats["planned"] and (stats["planned"] + stats["ok"]) % 400 == 0:
                conn.commit()
        conn.commit()
    finally:
        conn.close()
    return stats
