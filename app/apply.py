"""Ejecución del plan: mover/renombrar, escribir NFO y descargar artwork.

Reglas de seguridad:
- Nunca se borra un fichero.
- Nunca se sobrescribe un destino ocupado: se manda a `_revisar/` y se registra.
- Si el destino está en otro sistema de ficheros, se copia y el original se conserva.
- Toda operación queda en `ops` y en journal.jsonl y se puede deshacer.
"""
from __future__ import annotations

import json
import os
import shutil
import time
from xml.sax.saxutils import escape

from . import config, notify, parse
from .providers import download

ARTWORK = [
    ("poster", "poster.jpg", ["poster.jpg", "folder.jpg", "cover.jpg"]),
    ("fanart", "fanart.jpg", ["fanart.jpg", "backdrop.jpg", "background.jpg"]),
    ("logo", "clearlogo.png", ["clearlogo.png", "logo.png"]),
    ("banner", "banner.jpg", ["banner.jpg"]),
]


def _write(path: str, text: str) -> None:
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(text)
    os.replace(tmp, path)


def _safe_stat(path: str):
    try:
        return os.stat(path)
    except OSError:
        return None


def move_file(src: str, dst: str) -> tuple[bool, str]:
    """Mueve sin sobrescribir. Devuelve (ok, detalle)."""
    if os.path.exists(dst):
        return False, "destino ocupado"
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    s_stat, d_dir = _safe_stat(src), os.stat(os.path.dirname(dst))
    try:
        same_fs = s_stat is not None and s_stat.st_dev == d_dir.st_dev
    except OSError:
        same_fs = False
    try:
        if same_fs:
            os.rename(src, dst)
        else:
            shutil.copy2(src, dst)
            if os.path.getsize(dst) != s_stat.st_size:
                return False, "copia incompleta (original conservado)"
            return True, "copiado (original conservado: distinto volumen)"
    except OSError as exc:
        return False, f"error de move: {exc}"
    return True, "movido"


def quarantine(src: str, lib_root: str) -> str:
    rel = src[len(lib_root):].lstrip("/")
    dst = os.path.join(lib_root, config.REVIEW_DIRNAME, rel)
    i = 1
    while os.path.exists(dst):
        dst = os.path.join(lib_root, config.REVIEW_DIRNAME, f"{i}_{rel}")
        i += 1
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    shutil.move(src, dst)
    return dst


# --------------------------------------------------------------------------- NFO
def _uid(ids: dict, primary: str) -> str:
    out = []
    for key in ("tmdb", "tvdb", "imdb", "anilist", "mal", "mbid"):
        val = ids.get(key)
        if val:
            default = ' default="true"' if key == primary else ""
            out.append(f'  <uniqueid type="{key}"{default}>{escape(str(val))}</uniqueid>')
    return "\n".join(out)


def movie_nfo(p: dict) -> str:
    ids = p.get("ids") or {}
    genres = "".join(f"  <genre>{escape(g)}</genre>\n" for g in p.get("genres") or [])
    countries = "".join(f"  <country>{escape(c)}</country>\n" for c in p.get("countries") or [])
    studios = "".join(f"  <studio>{escape(s_)}</studio>\n" for s_ in p.get("studios") or [])
    extra = ""
    if p.get("tagline"):
        extra += f"  <tagline>{escape(p['tagline'])}</tagline>\n"
    if p.get("certification"):
        extra += f"  <mpaa>{escape(p['certification'])}</mpaa>\n"
    if p.get("collection"):
        extra += f"  <set>\n    <name>{escape(p['collection'])}</name>\n  </set>\n"
    if p.get("edition"):
        extra += f"  <edition>{escape(p['edition'])}</edition>\n"
    if p.get("trailer"):
        extra += f"  <trailer>{escape(p['trailer'])}</trailer>\n"
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<movie>\n'
        f"  <title>{escape(p.get('title') or '')}</title>\n"
        f"  <originaltitle>{escape(p.get('original_title') or p.get('title') or '')}</originaltitle>\n"
        f"  <year>{p.get('year') or ''}</year>\n"
        f"  <plot>{escape(p.get('overview') or '')}</plot>\n"
        f"  <runtime>{p.get('runtime') or ''}</runtime>\n"
        f"  <rating>{p.get('rating') or ''}</rating>\n"
        f"{extra}{genres}{countries}{studios}{_uid(ids, 'tmdb')}\n"
        "  <art>\n    <poster>poster.jpg</poster>\n    <fanart>fanart.jpg</fanart>\n"
        "    <thumb>landscape.jpg</thumb>\n  </art>\n</movie>\n"
    )


def tvshow_nfo(p: dict) -> str:
    ids = p.get("ids") or {}
    genres = "".join(f"  <genre>{escape(g)}</genre>\n" for g in p.get("genres") or [])
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<tvshow>\n'
        f"  <title>{escape(p.get('title') or '')}</title>\n"
        f"  <originaltitle>{escape(p.get('original_title') or p.get('title') or '')}</originaltitle>\n"
        f"  <year>{p.get('year') or ''}</year>\n"
        f"  <plot>{escape(p.get('overview') or '')}</plot>\n"
        f"  <rating>{p.get('rating') or ''}</rating>\n"
        + (f"  <mpaa>{escape(p['certification'])}</mpaa>\n" if p.get("certification") else "")
        + "".join(f"  <country>{escape(c)}</country>\n" for c in p.get("countries") or [])
        + f"{genres}{_uid(ids, 'tvdb')}\n"
        "  <season>-1</season>\n  <episode>-1</episode>\n"
        "  <art>\n    <poster>poster.jpg</poster>\n    <fanart>fanart.jpg</fanart>\n"
        "  </art>\n</tvshow>\n"
    )


def episode_nfo(p: dict, season: int, episode: int, ep: dict | None,
                nombre: str = "") -> str:
    ep = ep or {}
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<episodedetails>\n'
        f"  <title>{escape(ep.get('title') or _titulo_ep(p, nombre, episode) or '')}</title>\n"
        f"  <season>{season}</season>\n  <episode>{episode}</episode>\n"
        f"  <plot>{escape(ep.get('overview') or '')}</plot>\n"
        f"  <aired>{ep.get('airdate') or ''}</aired>\n"
        "</episodedetails>\n"
    )


def album_nfo(p: dict) -> str:
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<album>\n'
        f"  <title>{escape(p.get('album') or '')}</title>\n"
        f"  <artist>{escape(p.get('artist') or '')}</artist>\n"
        f"  <year>{p.get('year') or ''}</year>\n"
        "</album>\n"
    )


# ---------------------------------------------------------------------- artwork
SUFIJOS_ARTE = {"poster": "-poster.jpg", "fanart": "-fanart.jpg",
                "logo": "-logo.png", "banner": "-banner.jpg"}


def es_carpeta_suelta(folder: str, conn=None) -> bool:
    """True si en esa carpeta conviven varios títulos (arte por fichero)."""
    propio = conn is None
    if propio:
        conn = config.connect(busy=3000)
    try:
        fila = conn.execute(
            "SELECT COUNT(DISTINCT media_key) n FROM files"
            " WHERE path LIKE ? AND media_key IS NOT NULL", (folder.rstrip("/") + "/%",)).fetchone()
        return (fila["n"] or 0) > 1
    finally:
        if propio:
            conn.close()


def write_artwork_file(ruta: str, payload: dict, force: bool = False) -> int:
    """Arte pegado al fichero: «Nombre -poster.jpg», como hace Plex con sueltos."""
    base = os.path.splitext(ruta)[0]
    count = 0
    for key, sufijo in SUFIJOS_ARTE.items():
        url = payload.get(key)
        if not url:
            continue
        dest = base + sufijo
        if os.path.exists(dest) and not force:
            continue
        if download(url, __import__("pathlib").Path(dest)):
            count += 1
    return count


def write_artwork(dirpath: str, payload: dict, force: bool = False) -> int:
    count = 0
    for key, filename, _alts in ARTWORK:
        url = payload.get(key)
        if not url:
            continue
        dest = os.path.join(dirpath, filename)
        if os.path.exists(dest) and not force:
            continue
        if download(url, __import__("pathlib").Path(dest)):
            count += 1

    # landscape (16:9) y extrafanart para la ficha de Jellyfin
    landscape = os.path.join(dirpath, "landscape.jpg")
    if payload.get("fanart") and not os.path.exists(landscape):
        if download(payload["fanart"], __import__("pathlib").Path(landscape)):
            count += 1
    extras = payload.get("extrafanart") or []
    if extras:
        extra_dir = os.path.join(dirpath, "extrafanart")
        for i, url in enumerate(extras[:3], start=1):
            dest = os.path.join(extra_dir, f"fanart{i}.jpg")
            if os.path.exists(dest) and not force:
                continue
            if download(url, __import__("pathlib").Path(dest)):
                count += 1
    return count


# ----------------------------------------------------------------------- apply
def apply_pending(limit: int = 200, force_artwork: bool = False,
                  root_ids: list[int] | None = None,
                  file_ids: list[int] | None = None, job=None) -> dict:
    mode = config.get_mode()
    stats = {"applied": 0, "skipped": 0, "errors": 0, "dry_run": mode != "apply"}
    conn = config.connect()
    libs = {lib["id"]: lib for lib in config.libraries()}
    try:
        where = "status IN ('planned','ok') AND target IS NOT NULL"
        params: list = []
        if root_ids:
            where += f" AND root_id IN ({','.join('?' * len(root_ids))})"
            params += root_ids
        if file_ids:
            where += f" AND id IN ({','.join('?' * len(file_ids))})"
            params += file_ids
        rows = conn.execute(
            f"SELECT * FROM files WHERE {where} ORDER BY id LIMIT ?", params + [limit]
        ).fetchall()
        if job:
            job.set_total(len(rows))
        for row in rows:
            if job:
                job.check()
                job.tick(1, row["name"][:60])
            lib = libs.get(row["root_id"])
            if not lib:
                continue
            payload = json.loads(row["payload"] or "{}")
            src, dst = row["path"], row["target"]
            if os.path.normpath(src) == os.path.normpath(dst):
                # Ya está en su sitio: solo metadatos que falten.
                if mode != "apply":
                    stats["applied"] += 1
                    continue
                try:
                    _write_metadata(dst, payload, row, lib, force_artwork)
                    conn.execute(
                        "INSERT INTO ops(ts, action, src, dst, status, detail)"
                        " VALUES (?,?,?,?,?,?)",
                        (time.time(), "metadata", dst, dst, "ok", "nfo/artwork"),
                    )
                    conn.execute("UPDATE files SET status='ok', updated=? WHERE id=?",
                                 (time.time(), row["id"]))
                    stats["already"] = stats.get("already", 0) + 1
                except Exception as exc:  # noqa: BLE001
                    conn.execute("UPDATE files SET status='error', note=? WHERE id=?",
                                 (f"metadatos: {exc}"[:300], row["id"]))
                    stats["errors"] += 1
                conn.commit()
                continue
            if mode != "apply":
                stats["applied"] += 1
                continue
            ok, detail = move_file(src, dst)
            if not ok:
                if detail == "destino ocupado":
                    try:
                        new_src = quarantine(src, lib["path"])
                        conn.execute(
                            "INSERT INTO ops(ts, action, src, dst, status, detail) VALUES (?,?,?,?,?,?)",
                            (time.time(), "quarantine", src, new_src, "ok", "destino ocupado"),
                        )
                        conn.execute("UPDATE files SET path=?, status='review', note=? WHERE id=?",
                                     (new_src, "duplicado: destino ocupado", row["id"]))
                        config.journal({"action": "quarantine", "src": src, "dst": new_src})
                        stats["skipped"] += 1
                    except OSError as exc:
                        stats["errors"] += 1
                        conn.execute("UPDATE files SET status='error', note=? WHERE id=?",
                                     (str(exc)[:300], row["id"]))
                else:
                    stats["errors"] += 1
                    conn.execute("UPDATE files SET status='error', note=? WHERE id=?",
                                 (detail[:300], row["id"]))
                conn.commit()
                continue

            # Metadatos junto al fichero
            try:
                _write_metadata(dst, payload, row, lib, force_artwork)
            except Exception as exc:  # noqa: BLE001
                conn.execute("UPDATE files SET note=? WHERE id=?",
                             (f"metadatos: {exc}"[:300], row["id"]))

            _rename_sidecars(src, dst)
            conn.execute(
                "INSERT INTO ops(ts, action, src, dst, status, detail) VALUES (?,?,?,?,?,?)",
                (time.time(), "rename", src, dst, "ok", detail),
            )
            config.journal({"action": "rename", "src": src, "dst": dst, "detail": detail,
                            "file_id": row["id"]})
            conn.execute("UPDATE files SET path=?, status='applied', updated=? WHERE id=?",
                         (dst, time.time(), row["id"]))
            stats["applied"] += 1
            if stats["applied"] % 10 == 0:
                conn.commit()
        conn.commit()
    finally:
        conn.close()
    if stats["applied"]:
        try:
            stats["servers"] = notify.notify()
        except Exception:  # noqa: BLE001
            pass
    return stats


def _titulo_ep(payload: dict, nombre: str, episodio) -> str:
    """Título del episodio evitando el payload viejo con el título del primer capítulo."""
    from . import match as _match
    return _match.episode_title_of(payload, nombre, episodio)


def _escribir_plexmatch(carpeta: str, payload: dict) -> None:
    """`.plexmatch` orienta a Plex sin renombrar nada; solo se crea si no existe."""
    destino = os.path.join(carpeta, ".plexmatch")
    if os.path.exists(destino):
        return
    ids = payload.get("ids") or {}
    lineas = [f"Title: {payload.get('title') or ''}".rstrip()]
    if payload.get("year"):
        lineas.append(f"Year: {payload['year']}")
    for etiqueta, clave in (("TvdbId", "tvdb"), ("ImdbId", "imdb"), ("TmdbId", "tmdb")):
        if ids.get(clave):
            lineas.append(f"{etiqueta}: {ids[clave]}")
    try:
        with open(destino, "w", encoding="utf-8") as fh:
            fh.write("\n".join(lineas) + "\n")
    except OSError:
        pass


def _write_metadata(dst: str, payload: dict, row, lib: dict, force_artwork: bool) -> None:
    dirpath = os.path.dirname(dst)
    kind = payload.get("kind") or ("music" if row["kind"] == "music" else "movie")
    if kind == "music":
        _write(os.path.join(dirpath, "album.nfo"), album_nfo(payload))
        if payload.get("cover"):
            dest = os.path.join(dirpath, "cover.jpg")
            if force_artwork or not os.path.exists(dest):
                download(payload["cover"], __import__("pathlib").Path(dest))
        return

    if kind in ("series", "anime"):
        show_dir = os.path.dirname(dirpath) if parse.is_season_folder(os.path.basename(dirpath)) else dirpath
        _write(os.path.join(show_dir, "tvshow.nfo"), tvshow_nfo(payload))
        _escribir_plexmatch(show_dir, payload)
        write_artwork(show_dir, payload, force_artwork)
        try:
            from . import theme as theme_mod
            theme_mod.write_theme(payload, show_dir, force=force_artwork)
        except Exception:  # noqa: BLE001
            pass
        season = row["season"] if row["season"] is not None else 1
        stem = os.path.splitext(os.path.basename(dst))[0]
        ep = _episode_details(payload, season, row["episode"])
        _write(os.path.join(dirpath, f"{stem}.nfo"), episode_nfo(payload, season, row["episode"] or 0, ep, row["name"]))
        if ep and ep.get("still"):
            download(ep["still"], __import__("pathlib").Path(os.path.join(dirpath, f"{stem}-thumb.jpg")))
        return

    _write(os.path.join(dirpath, "movie.nfo"), movie_nfo(payload))
    _escribir_plexmatch(dirpath, payload)
    write_artwork(dirpath, payload, force_artwork)
    try:
        from . import theme as theme_mod
        theme_mod.write_theme(payload, dirpath, force=force_artwork)
    except Exception:  # noqa: BLE001
        pass
    try:
        from . import trailer as trailer_mod
        stem = os.path.splitext(os.path.basename(dst))[0]
        trailer_mod.download_trailer(payload, dirpath, stem=stem)
    except Exception:  # noqa: BLE001
        pass


def _episode_details(payload: dict, season: int, episode: int | None) -> dict | None:
    from . import match  # import local para evitar ciclo
    from .providers import Providers, Result

    if episode is None:
        return None
    prov = Providers()
    try:
        res = Result(**{k: v for k, v in payload.items()
                        if k in Result.__dataclass_fields__})
    except TypeError:
        return None
    try:
        eps = (prov.tmdb_episodes(res, season)
               or prov.tvmaze_episodes(res, season))
    except Exception:  # noqa: BLE001
        eps = []
    for ep in eps:
        if ep.get("episode") == episode:
            return ep
    return None


def _rename_sidecars(old: str, new: str) -> None:
    """Renombra subtítulos y NFO con el mismo nombre base. Nunca borra."""
    old_stem = os.path.splitext(old)[0]
    new_stem = os.path.splitext(new)[0]
    src_dir = os.path.dirname(old)
    try:
        entries = os.listdir(src_dir)
    except OSError:
        return
    for fn in entries:
        full = os.path.join(src_dir, fn)
        if not fn.startswith(os.path.basename(old_stem)):
            continue
        suffix = fn[len(os.path.basename(old_stem)):]
        if not suffix:
            continue
        ext = suffix.rsplit(".", 1)[-1].lower()
        if ext not in ("srt", "sub", "idx", "ass", "ssa", "vtt", "nfo", "jpg", "png"):
            continue
        target = new_stem + suffix
        if os.path.exists(target):
            continue
        try:
            shutil.move(full, target)
        except OSError:
            pass


def undo(op_id: int) -> dict:
    conn = config.connect()
    try:
        op = conn.execute("SELECT * FROM ops WHERE id=?", (op_id,)).fetchone()
        if not op or op["undone"]:
            return {"ok": False, "detail": "operación no encontrada o ya deshecha"}
        src, dst = op["src"], op["dst"]
        if op["action"] == "quarantine":
            if os.path.exists(dst) and not os.path.exists(src):
                os.makedirs(os.path.dirname(src), exist_ok=True)
                shutil.move(dst, src)
        else:
            if not os.path.exists(dst):
                return {"ok": False, "detail": "el destino ya no existe"}
            if os.path.exists(src):
                return {"ok": False, "detail": "el origen ya está ocupado"}
            os.makedirs(os.path.dirname(src), exist_ok=True)
            shutil.move(dst, src)
        conn.execute("UPDATE ops SET undone=1 WHERE id=?", (op_id,))
        conn.execute("UPDATE files SET path=?, status='new', target=NULL WHERE path=?", (src, dst))
        conn.commit()
        config.journal({"action": "undo", "src": dst, "dst": src})
        return {"ok": True, "detail": f"devuelto a {src}"}
    finally:
        conn.close()


def write_metadata_only(file_ids: list[int], job=None) -> dict:
    """Escribe NFO/artwork/tema en la carpeta ACTUAL del fichero. No mueve ni renombra nada."""
    stats = {"scraped": 0, "errors": 0, "skipped": 0}
    conn = config.connect()
    libs = {lib["id"]: lib for lib in config.libraries()}
    try:
        if job:
            job.set_total(len(file_ids))
        for fid in file_ids:
            if job:
                job.check()
                job.tick(1)
            row = conn.execute("SELECT * FROM files WHERE id=?", (fid,)).fetchone()
            if not row or not row["payload"]:
                stats["skipped"] += 1
                continue
            lib = libs.get(row["root_id"]) or {"path": os.path.dirname(row["path"])}
            try:
                _write_metadata(row["path"], json.loads(row["payload"]), row, lib, False)
                conn.execute(
                    "INSERT INTO ops(ts, action, src, dst, status, detail) VALUES (?,?,?,?,?,?)",
                    (time.time(), "scrape", row["path"], row["path"], "ok", "nfo/artwork"),
                )
                conn.commit()
                stats["scraped"] += 1
            except Exception as exc:  # noqa: BLE001
                conn.execute("UPDATE files SET note=? WHERE id=?",
                             (f"scrape: {exc}"[:300], fid))
                conn.commit()
                stats["errors"] += 1
    finally:
        conn.close()
    if stats["scraped"]:
        try:
            stats["servers"] = notify.notify()
        except Exception:  # noqa: BLE001
            pass
    return stats


def _art_folder(row) -> str:
    """Carpeta de metadatos: la del plan si existe, si no la actual (serie -> carpeta de la serie)."""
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


_ART_CACHE: dict[tuple, tuple[float, dict]] = {}
_ART_TTL = 120.0


def missing_art_counts(root_id: int = 0, kind: str = "", audience: str = "",
                       fuerza: bool = False) -> dict:
    """Cuántas carpetas de títulos tienen artwork incompleto, con alcance y caché."""
    clave = (root_id, kind, audience)
    ahora = time.time()
    if not fuerza and clave in _ART_CACHE:
        sello, datos = _ART_CACHE[clave]
        if ahora - sello < _ART_TTL:
            return datos
    where = ("status IN ('matched','planned','ok','applied') AND payload IS NOT NULL")
    params: list = []
    if root_id:
        where += " AND root_id = ?"
        params.append(root_id)
    else:
        # siempre se acota: excluye la música si está desactivada
        ids = config.library_ids(kind, audience)
        where += f" AND root_id IN ({','.join('?' * len(ids))})" if ids else " AND root_id = -1"
        params += ids
    conn = config.connect()
    try:
        rows = conn.execute(f"SELECT * FROM files WHERE {where}", params).fetchall()
    finally:
        conn.close()
    seen, todo, albums = set(), 0, 0
    for row in rows:
        folder = _art_folder(row)
        if folder in seen or not os.path.isdir(folder):
            continue
        seen.add(folder)
        payload = json.loads(row["payload"] or "{}")
        if payload.get("kind") == "music":
            albums += 1
            if not _has_local(folder, "cover"):
                todo += 1
        elif not all(_has_local(folder, t) for t in ("poster", "fanart")):
            todo += 1
    resultado = {"incomplete": todo, "albums": albums, "folders": len(seen)}
    _ART_CACHE[clave] = (ahora, resultado)
    return resultado


def _has_local(folder: str, atype: str) -> bool:
    names = ARTWORK_FILES.get(atype, ())
    return any(os.path.exists(os.path.join(folder, n)) for n in names)


ARTWORK_FILES = {
    "cover": ("cover.jpg", "folder.jpg", "albumart.jpg"),
    "poster": ("poster.jpg", "folder.jpg", "cover.jpg"),
    "fanart": ("fanart.jpg", "backdrop.jpg", "background.jpg"),
    "logo": ("clearlogo.png", "logo.png"),
    "banner": ("banner.jpg",),
}


def fetch_missing_art(root_ids: list[int] | None = None, file_ids: list[int] | None = None,
                      types: list[str] | None = None, limit: int = 500, job=None,
                      full: bool = False) -> dict:
    """Descarga las imágenes que falten, sin tocar las que ya existen."""
    types = [t for t in (types or ["poster", "fanart", "logo"]) if t in ARTWORK_FILES]
    stats = {"folders": 0, "downloaded": 0, "skipped": 0, "pending": 0}
    where = "status IN ('matched','planned','ok','applied') AND payload IS NOT NULL"
    params: list = []
    if root_ids:
        where += f" AND root_id IN ({','.join('?' * len(root_ids))})"
        params += root_ids
    if file_ids:
        where += f" AND id IN ({','.join('?' * len(file_ids))})"
        params += file_ids
    conn = config.connect()
    try:
        rows = conn.execute(f"SELECT * FROM files WHERE {where} ORDER BY id", params).fetchall()
    finally:
        conn.close()

    if job:
        job.set_total(len(rows))
    seen: set[str] = set()
    sueltas: dict[str, bool] = {}
    for row in rows:
        if job:
            job.check()
            job.tick(1, row["name"][:60])
        folder = _art_folder(row)
        if not os.path.isdir(folder):
            continue
        payload = json.loads(row["payload"] or "{}")
        if folder not in sueltas:
            sueltas[folder] = es_carpeta_suelta(folder)
        if sueltas[folder] and payload.get("kind") != "music":
            # carpeta compartida por varios títulos: arte por fichero
            if not os.path.isdir(os.path.dirname(row["path"])):
                continue
            stats["folders"] += 1
            n = write_artwork_file(row["path"], payload, force=False)
            stats["downloaded"] += n
            if n:
                _journal_art(os.path.dirname(row["path"]), n)
            continue
        if folder in seen:
            continue
        seen.add(folder)
        payload = json.loads(row["payload"] or "{}")
        if payload.get("kind") == "music":
            if _has_local(folder, "cover") or not payload.get("cover"):
                stats["skipped"] += 1
                continue
            if stats["folders"] >= limit:
                stats["pending"] += 1
                continue
            stats["folders"] += 1
            from pathlib import Path as _P
            if download(payload["cover"], _P(os.path.join(folder, "cover.jpg"))):
                stats["downloaded"] += 1
                _journal_art(folder, 1)
            continue
        if full:
            # «completo» añade lo que falte (incluido extrafanart) pero nunca sustituye
            stats["folders"] += 1
            n = write_artwork(folder, payload, force=False)
            stats["downloaded"] += n
            if n:
                _journal_art(folder, n)
            continue
        lacking = [t for t in types if not _has_local(folder, t)
                   and any(payload.get(k) for k in ("poster", "fanart", "logo", "banner"))]
        if not lacking:
            stats["skipped"] += 1
            continue
        if stats["folders"] >= limit:
            stats["pending"] += 1
            continue
        stats["folders"] += 1
        n = write_artwork(folder, payload, force=False)
        stats["downloaded"] += n
        if n:
            _journal_art(folder, n)
    return stats


def _journal_art(folder: str, n: int) -> None:
    conn = config.connect()
    try:
        conn.execute(
            "INSERT INTO ops(ts, action, src, dst, status, detail) VALUES (?,?,?,?,?,?)",
            (time.time(), "artwork", "bulk", folder, "ok", f"{n} imágenes"),
        )
        conn.commit()
    finally:
        conn.close()
