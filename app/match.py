"""Emparejamiento de ficheros con metadatos oficiales."""
from __future__ import annotations

import dataclasses
import httpx
import json
import os
import re
import time

from . import config, localmeta, parse, scan
from .providers import Providers, Result

CACHE_TTL = 30 * 24 * 3600


def _cache_get(key: str, conn=None):
    own = conn is None
    conn = conn or config.connect()
    row = conn.execute("SELECT value, ts FROM match_cache WHERE key=?", (key,)).fetchone()
    if own:
        conn.close()
    if not row or time.time() - (row["ts"] or 0) > CACHE_TTL:
        return None
    try:
        return json.loads(row["value"])
    except ValueError:
        return None


def _cache_put(key: str, value: dict, provider: str, conn=None) -> None:
    own = conn is None
    conn = conn or config.connect()
    try:
        conn.execute(
            "INSERT INTO match_cache(key, value, provider, ts) VALUES (?,?,?,?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value, ts=excluded.ts,"
            " provider=excluded.provider",
            (key, json.dumps(value, ensure_ascii=False), provider, time.time()),
        )
        conn.commit()
    finally:
        if own:
            conn.close()


def _asdict(res: Result) -> dict:
    return dataclasses.asdict(res)


def _from_dict(data: dict) -> Result:
    """El payload guardado puede llevar claves extra (`via`, `episode_title`)."""
    valid = {k: v for k, v in data.items() if k in Result.__dataclass_fields__}
    res = Result(**valid)
    if data.get("via"):
        setattr(res, "via", data["via"])
    return res


def _primary(prov: Providers, kind: str, title: str, year: int | None) -> Result | None:
    if kind == "movie":
        res = prov.tmdb_search_movie(title, year)
        if res is None:
            art = prov.itunes_art(f"{title} {year or ''}".strip(), "movie")
            if art:
                res = Result(provider="itunes", kind="movie", title=title, year=year,
                             poster=art, ids={"itunes": parse.title_key(title)[:40]},
                             score=0.62, lang_used="es")
        return res
    if kind == "series":
        return prov.tmdb_search_tv(title, year) or prov.tvmaze_search(title, year)
    if kind == "anime":
        res = prov.tmdb_search_tv(title, year) or prov.anilist_search(title, year)
        if res and res.provider == "anilist":
            res.kind = "anime"
        return res
    return None


def _fallback(prov: Providers, kind: str, title: str, year: int | None):
    """Título traducido que no aparece: sin año, idioma original (Wikipedia) y OMDb/IMDb."""
    if year:
        res = _primary(prov, kind, title, None)
        if res and res.score >= 0.75:
            return res, "sin-año"
    try:
        original = prov.wikipedia_original_title(title)
    except Exception:  # noqa: BLE001
        original = None
    if original:
        res = _primary(prov, kind, original, year) or _primary(prov, kind, original, None)
        if res and res.score >= 0.7:
            res.score = min(max(res.score, 0.8), 0.95)
            return res, f"título original: {original}"
    try:
        imdb_hit = prov.imdb_search(title, year, kind)
    except Exception:  # noqa: BLE001
        imdb_hit = None
    if imdb_hit:
        res = prov.tmdb_find(imdb_hit.ids.get("imdb", ""), "imdb_id", kind) or imdb_hit
        if res:
            res.score = max(res.score, 0.9)
            return res, f"IMDb {imdb_hit.ids.get('imdb', '')}"
    hit = prov.omdb_search(title, year, kind)
    if hit:
        res = prov.tmdb_find_imdb(hit.get("imdbID", ""), kind)
        if res:
            res.score = max(res.score, 0.9)
            return res, f"OMDb/IMDb {hit.get('imdbID')}"
    return None, None


def identify(prov: Providers, kind: str, title: str, year: int | None,
             season: int | None = None, conn=None) -> Result | None:
    ck = f"{kind}|{parse.title_key(title)}|{year or ''}|{config.LANG}"
    cached = _cache_get(ck, conn)
    if cached is not None:
        return _from_dict(cached) if cached else None

    res = _primary(prov, kind, title, year)
    via = None
    if res is None:
        res, via = _fallback(prov, kind, title, year)
    payload = _asdict(res) if res else {}
    if payload and via:
        payload["via"] = via
    _cache_put(ck, payload, res.provider if res else "none", conn)
    if res and via:
        setattr(res, "via", via)
    return res


_SERIES_CACHE: dict[str, "Result | None"] = {}
_FOLDER_RESULT: dict[str, "Result | None"] = {}
_LOCAL_CACHE: dict[str, dict] = {}


def _local_result(prov: Providers, folder: str, kind: str) -> Result | None:
    """Si otro scraper ya identificó el título en disco, se confía en sus ids."""
    if folder in _LOCAL_CACHE:
        local = _LOCAL_CACHE[folder]
    else:
        local = localmeta.read_local(folder)
        _LOCAL_CACHE[folder] = local
    if not local:
        return None
    for key, source in (("tvdb", "tvdb_id"), ("tmdb", "tmdb_id"), ("imdb", "imdb_id")):
        value = local.get(key)
        if not value:
            continue
        res = prov.tmdb_find(value, source, kind)
        if res:
            res.ids.setdefault(key, str(value))
            res.score = 1.0
            setattr(res, "local_ids", True)
            return res
        if key == "tvdb" and kind != "movie":
            res = prov.tvdb_series_by_id(str(value))
            if res:
                setattr(res, "local_ids", True)
                return res
    return None


IMDB_RE = re.compile(r"(tt\d{7,9})")


def _absolute_to_season(episode: int, seasons: list[dict]) -> tuple[int | None, int]:
    """Convierte numeración absoluta (12) a temporada/episodio (T2E02) usando los recuentos de TMDB."""
    orden = sorted([x for x in seasons or []
                    if x.get("season") and x.get("episodes")], key=lambda x: x["season"])
    resto = episode
    for s_ in orden:
        if resto <= int(s_["episodes"]):
            return int(s_["season"]), resto
        resto -= int(s_["episodes"])
    return None, episode


def _imdb_from_name(path: str) -> str | None:
    m = IMDB_RE.search(path)
    return m.group(1) if m else None


LEADING_NUM = re.compile(r"^\s*(\d{1,3})\s*(?:[-._ ]|$)")


def _guess_episode(path: str, info: dict) -> int | None:
    """Último recurso: número al principio del nombre o posición entre los no numerados."""
    if info.get("episode") is not None:
        return info["episode"]
    name = path.rsplit("/", 1)[-1]
    m = LEADING_NUM.match(name)
    if m and 0 < int(m.group(1)) < 400:
        return int(m.group(1))
    folder = os.path.dirname(path)
    try:
        hermanos = sorted(
            f for f in os.listdir(folder)
            if f.lower().endswith(tuple(config.VIDEO_EXT))
            and not parse.is_episode_like(f))
    except OSError:
        return None
    if len(hermanos) < 2:
        return None
    try:
        return hermanos.index(name) + 1
    except ValueError:
        return None


def _via(res: Result) -> str | None:
    return getattr(res, "via", None)


def is_ignored(conn, kind: str, title: str, year: int | None) -> bool:
    key = f"{kind}|{parse.title_key(title)}|{year or ''}"
    row = conn.execute("SELECT 1 FROM ignored_titles WHERE key=?", (key,)).fetchone()
    if row:
        return True
    row = conn.execute("SELECT 1 FROM ignored_titles WHERE key=?",
                       (f"{kind}|{parse.title_key(title)}|",)).fetchone()
    return bool(row)


def match_pending(limit: int = 500, progress=None, root_ids: list[int] | None = None,
                  file_ids: list[int] | None = None, job=None) -> dict:
    """Analiza ficheros en estado new/error y les asigna metadatos."""
    prov = Providers()
    stats = {"processed": 0, "matched": 0, "review": 0, "unmatched": 0, "music": 0}
    conn = config.connect()
    libs = {lib["id"]: lib for lib in config.libraries()}
    try:
        where = "status IN ('new','error')"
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
            stats["processed"] += 1
            try:
                _match_one(prov, conn, row, lib, stats)
            except Exception as exc:  # noqa: BLE001
                conn.execute("UPDATE files SET status='error', note=?, updated=? WHERE id=?",
                             (f"{type(exc).__name__}: {exc}"[:400], time.time(), row["id"]))
                stats["unmatched"] += 1
            if progress and stats["processed"] % 20 == 0:
                conn.commit()
                progress(stats)
            else:
                conn.commit()
        conn.commit()
    finally:
        conn.close()
    return stats


def _match_one(prov: Providers, conn, row, lib: dict, stats: dict) -> None:
    path = row["path"]
    kind = row["kind"]

    if kind == "music":
        if lib["kind"] != "music":
            # audio suelto dentro de una biblioteca de vídeo (temas, extras): no es música
            conn.execute("UPDATE files SET status='ignored', note='audio en biblioteca de vídeo'"
                         " WHERE id=?", (row["id"],))
            return
        info = parse.parse_music(path)
        album = info.get("album") or ""
        artist = info.get("artist")
        ck = f"album|{parse.title_key(artist or '')}|{parse.title_key(album)}"
        cached = _cache_get(ck, conn)
        if cached is None:
            if info.get("from_tags"):
                cached = prov.musicbrainz_album(artist, album, info.get("year"))
            else:
                cached = {}      # sin etiquetas no se consulta MusicBrainz: 10.000 peticiones
            _cache_put(ck, cached, "musicbrainz", conn)
        payload = {
            "kind": "music",
            "title": info.get("title"),
            "artist": (cached or {}).get("artist") or artist,
            "album": (cached or {}).get("title") or album,
            "year": info.get("year") or int(((cached or {}).get("date") or "0000")[:4] or 0) or None,
            "track": info.get("track"),
            "cover": (cached or {}).get("cover"),
            "mbid": (cached or {}).get("mbid"),
            "confidence": 0.9 if cached else 0.55,
        }
        status = "matched" if payload["album"] and payload["title"] else "review"
        conn.execute(
            "UPDATE files SET status=?, title=?, year=?, media_key=?, provider=?,"
            " confidence=?, payload=?, updated=? WHERE id=?",
            (status, payload["album"], payload["year"],
             f"mb:{payload.get('mbid') or payload['album']}", "musicbrainz",
             payload["confidence"], json.dumps(payload, ensure_ascii=False),
             time.time(), row["id"]),
        )
        stats["music"] += 1
        stats["matched" if status == "matched" else "review"] += 1
        return

    root = lib["path"]
    hint, folder_season = scan.series_hint(path, root)
    info = parse.parse_name(row["name"], hint)

    lib_kind = lib["kind"]
    is_ep = bool(info.get("episode") is not None or info.get("season") is not None)
    if lib_kind in ("series", "anime") or is_ep:
        media_kind = "anime" if lib_kind == "anime" else "series"
        hint_clean, hint_year = parse._strip_paren_year(hint or "")
        hint_title = parse.clean_title(hint_clean) or hint_clean
        title = (hint_title if hint else "") or (info.get("title") or "")
        # Si la carpeta es genérica (temporadas sueltas), manda el nombre del fichero.
        if hint and parse.season_folder_re(hint):
            title = info.get("title") or hint
        title = title.strip()
        year = info.get("year") or hint_year
        if is_ignored(conn, media_kind, title, year):
            conn.execute("UPDATE files SET status='ignored', note='título ignorado' WHERE id=?",
                         (row["id"],))
            return
        if year and title.endswith(f"({year})"):
            title = title[: -len(f"({year})")].strip()
        folder = os.path.dirname(path)
        res = _local_result(prov, folder, "movie" if media_kind == "movie" else "series")
        # El id heredado de otro scraper puede ser de otra adaptación: si el año de la
        # carpeta no cuadra, no se acepta y se busca de nuevo.
        if res is not None and year and res.year and abs(int(res.year) - int(year)) > 3:
            res = None
        via_local = res is not None
        ck = f"{media_kind}|{parse.title_key(title)}|{year or ''}"
        fkey = f"{media_kind}|{folder}"
        if res is None and fkey in _FOLDER_RESULT:
            # todos los episodios de una serie comparten carpeta: una sola consulta
            res = _FOLDER_RESULT[fkey]
        if res is None and ck in _SERIES_CACHE:
            res = _SERIES_CACHE[ck]
        imdb_hint = _imdb_from_name(path)
        if res is None and imdb_hint:
            res = prov.tmdb_find(imdb_hint, "imdb_id", "series") or prov.imdb_by_id(imdb_hint, "series")
            if res:
                res.score = max(res.score, 0.95)
        if res is None and media_kind != "movie":
            # IMDb primero: es donde están las miniseries que TMDB cataloga mal o a medias
            cand = prov.imdb_search(title, year, "series")
            if cand:
                enriched = prov.tmdb_find(cand.ids["imdb"], "imdb_id", "series")
                if enriched:
                    enriched.ids.setdefault("imdb", cand.ids["imdb"])
                    enriched.score = max(enriched.score, 0.92)
                    res = enriched
                else:
                    res = cand
        if res is None and media_kind != "movie":
            cand = prov.tvdb_search_series(title, year)
            if cand:
                res = prov.tmdb_find(cand.ids["tvdb"], "tvdb_id", "series")
                if res:
                    res.ids.setdefault("tvdb", cand.ids["tvdb"])
                    res.score = max(res.score, 0.9)
                else:
                    res = cand
        if res is None:
            res = identify(prov, media_kind, title, year, conn=conn)
        _SERIES_CACHE[ck] = res
        _FOLDER_RESULT[fkey] = res
        if res is None:
            conn.execute(
                "UPDATE files SET status='unmatched', title=?, year=?, season=?, episode=?,"
                " note='sin coincidencia', updated=? WHERE id=?",
                (title, year, (info.get("season") if info.get("season") is not None
                               else folder_season), info.get("episode"),
                 time.time(), row["id"]),
            )
            stats["unmatched"] += 1
            return
        season = info.get("season")
        if season is None:
            season = folder_season
        episode = info.get("episode")
        if episode is None and season is not None:
            episode = _guess_episode(path, info)
        if season is None and episode is not None and res.seasons:
            s_abs, e_abs = _absolute_to_season(int(episode), res.seasons)
            if s_abs is not None:
                season, episode = s_abs, e_abs
                payload_nota = f"numeración absoluta {info.get('episode')} → T{season}E{episode}"
        payload = _asdict(res)
        if _via(res):
            payload["via"] = _via(res)
        if getattr(res, "local_ids", False):
            payload["via"] = "metadatos locales"
        elif res.provider == "imdb":
            payload["via"] = "IMDb"
        payload["episode_title"] = info.get("episode_title")
        payload["edition"] = parse.edition_of(row["name"])
        payload["episode_hint"] = info.get("episode")
        # Un candidato de otro año es otra adaptación: a revisión, no se da por bueno.
        if year and getattr(res, "year", None) and abs(int(res.year) - int(year)) > 3:
            res.score = min(float(res.score or 0), 0.5)
            payload_nota = f"año {res.year} ≠ {year} de la carpeta"
        confidence = res.score
        if getattr(res, "local_ids", False):
            confidence = 1.0
        status = "matched" if confidence >= 0.8 else ("review" if confidence >= 0.55 else "unmatched")
        conn.execute(
            "UPDATE files SET status=?, title=?, year=?, season=?, episode=?,"
            " media_key=?, provider=?, confidence=?, payload=?, updated=? WHERE id=?",
            (status, res.title, res.year, season, episode,
             res.media_key, res.provider, confidence,
             json.dumps(payload, ensure_ascii=False), time.time(), row["id"]),
        )
        stats["matched" if status == "matched" else "review"] += 1
        return

    # Película
    title = info.get("title") or parse.clean_title(row["name"])
    year = info.get("year")
    # la carpeta también da el año: "Dumbo (2019)/Dumbo MicroHD.mkv"
    carpeta = os.path.basename(os.path.dirname(path))
    titulo_carpeta, anio_carpeta = parse._strip_paren_year(carpeta)
    if year is None and anio_carpeta:
        year = anio_carpeta
        if not title or len(title) < 3:
            title = parse.clean_title(titulo_carpeta)
    if is_ignored(conn, "movie", title, year):
        conn.execute("UPDATE files SET status='ignored', note='título ignorado' WHERE id=?",
                     (row["id"],))
        return
    res = _local_result(prov, os.path.dirname(path), "movie")
    # El NFO de la carpeta puede apuntar a otra película con el mismo nombre: si el año que
    # da el fichero o la carpeta no cuadra con el del título local, no se confía en él.
    if res is not None and year and res.year and abs(int(year) - int(res.year)) > 1:
        res = None
    if res is None:
        res = identify(prov, "movie", title, year, conn=conn)
    if res is None:
        conn.execute(
            "UPDATE files SET status='unmatched', title=?, year=?, note='sin coincidencia',"
            " updated=? WHERE id=?",
            (title, year, time.time(), row["id"]),
        )
        stats["unmatched"] += 1
        return
    confidence = res.score
    status = "matched" if confidence >= 0.8 else ("review" if confidence >= 0.55 else "unmatched")
    payload = _asdict(res)
    payload["edition"] = parse.edition_of(row["name"])
    if _via(res):
        payload["via"] = _via(res)
    if getattr(res, "local_ids", False):
        payload["via"] = "metadatos locales"
        confidence = 1.0
    conn.execute(
        "UPDATE files SET status=?, title=?, year=?, media_key=?, provider=?, confidence=?,"
        " payload=?, updated=? WHERE id=?",
        (status, res.title, res.year, res.media_key, res.provider, confidence,
         json.dumps({**payload, **({"note": res.ambiguous} if res.ambiguous else {})},
                    ensure_ascii=False), time.time(), row["id"]),
    )
    stats["matched" if status == "matched" else "review"] += 1


# ---------------------------------------------------------------- re-scrape
def _temporada_datos(prov: Providers, res: Result, temporada: int) -> list[dict]:
    """Episodios de una temporada: TMDB primero, TVDB como respaldo."""
    eps: list[dict] = []
    if res.ids.get("tmdb"):
        try:
            eps = prov.tmdb_episodes(res, int(temporada))
        except Exception:  # noqa: BLE001
            eps = []
    if not eps and res.ids.get("tvdb"):
        try:
            eps = prov.tvdb_episodes(str(res.ids["tvdb"]), int(temporada))
        except Exception:  # noqa: BLE001
            eps = []
    return eps or []


_TECNICO = re.compile(
    r"\b(web[- ]?dl|webrip|bluray|bdrip|brrip|hdtv|hdrip|remux|microhd|x264|x265|h\.?264|h\.?265"
    r"|hevc|avc|av1|xvid|aac|ac3|eac3|ddp|dd\+|dts|truehd|flac|mp3|1080p|1080i|720p|2160p|480p"
    r"|4k|uhd|nf|amzn|dsnp|hmax|atvp|subs?|dual|vose|castellano|latino)\b", re.I)


def es_tecnico(titulo: str) -> bool:
    """True si el texto es en realidad basura de ripeo, no un título de episodio."""
    limpio = (titulo or "").strip()
    if not limpio:
        return True
    if limpio.startswith("[") and limpio.endswith("]"):
        return True
    return len(_TECNICO.findall(limpio)) >= 2


def episode_title_of(payload: dict, nombre: str, episodio) -> str:
    """Título del episodio, sin fiarse de un payload que sea de otro capítulo.

    Hay payloads antiguos con el título del primer episodio repetido: si la pista
    guardada no coincide con el número real, se vuelve a deducir del nombre del fichero.
    """
    datos = payload or {}
    titulo = datos.get("episode_title") or ""
    pista = datos.get("episode_hint")
    # Un payload con sinopsis o fecha es de este episodio: la pista puede estar mal.
    fresco = bool(datos.get("episode_overview") or datos.get("episode_airdate"))
    try:
        if (titulo and not fresco and pista is not None
                and episodio is not None and int(pista) != int(episodio)):
            titulo = ""
    except (TypeError, ValueError):
        pass
    if not titulo:
        titulo = parse.parse_name(nombre or "").get("episode_title") or ""
    if es_tecnico(titulo):
        return ""
    return titulo


def _carpeta_serie(path: str) -> str:
    """Nombre de la carpeta de la serie, saltando la de temporada."""
    carpeta = os.path.dirname(path)
    base = os.path.basename(carpeta).lower()
    if re.match(r"^(?:season|temporada|temp|s|t)[\s._-]*\d{1,2}$", base):
        carpeta = os.path.dirname(carpeta)
    return os.path.basename(carpeta)


def _sospechosa(payload: dict, path: str) -> bool:
    """True si el título guardado se parece poco al nombre de la carpeta."""
    import difflib
    guardado = parse.title_key(str(payload.get("title") or ""))
    carpeta = parse.title_key(_carpeta_serie(path))
    if not guardado or not carpeta:
        return False
    if guardado in carpeta or carpeta in guardado:
        return False  # «Lioness» dentro de «Operaciones especiales Lioness»
    return difflib.SequenceMatcher(None, guardado, carpeta).ratio() < 0.55


def _bajar_thumb(url: str, destino: str) -> bool:
    """Guarda la imagen del episodio como `<fichero>-thumb.jpg` si aún no existe."""
    if not url or os.path.exists(destino):
        return False
    try:
        with httpx.Client(timeout=30, follow_redirects=True) as cli:
            r = cli.get(url)
            if r.status_code != 200 or len(r.content) < 1024:
                return False
        os.makedirs(os.path.dirname(destino) or ".", exist_ok=True)
        with open(destino, "wb") as fh:
            fh.write(r.content)
        return True
    except (httpx.HTTPError, OSError):
        return False


def rescrape_series(root_ids: list[int] | None = None, reidentify: str = "missing",
                    job=None, media_keys: set[str] | None = None) -> dict:
    """Actualiza los metadatos de episodios de series ya identificadas.

    No vuelve a emparejar nada salvo que se pida: `reidentify` vale
    `none` (conservar), `missing` (solo las que no tienen id) o `all`.
    """
    prov = Providers()
    stats = {"series": 0, "episodios": 0, "actualizados": 0, "sin_datos": 0,
             "reidentificadas": 0, "thumbs": 0}
    conn = config.connect(busy=5000)
    libs = {lib["id"]: lib for lib in config.libraries()}
    try:
        where = ("kind != 'music' AND payload IS NOT NULL AND"
                 " status IN ('matched','planned','ok','applied','review')")
        params: list = []
        if root_ids:
            where += f" AND root_id IN ({','.join('?' * len(root_ids))})"
            params += root_ids
        filas = conn.execute(
            f"SELECT * FROM files WHERE {where} ORDER BY root_id, media_key, season, episode",
            params).fetchall()
        grupos: dict[tuple, list] = {}
        for fila in filas:
            lib = libs.get(fila["root_id"])
            if not lib or lib["kind"] not in ("series", "anime"):
                continue
            if media_keys is not None and fila["media_key"] not in media_keys:
                continue
            grupos.setdefault((fila["root_id"], fila["media_key"] or fila["path"]), []).append(fila)
        if job:
            job.set_total(len(grupos))
        for (_root, _clave), grupo in grupos.items():
            if job:
                job.check()
                job.tick(1, (grupo[0]["title"] or grupo[0]["name"])[:50])
            base = json.loads(grupo[0]["payload"] or "{}")
            if (base.get("kind") or "movie") != "series":
                continue
            ids = dict(base.get("ids") or {})
            res = _from_dict({**base, "kind": "series",
                              "title": base.get("title") or grupo[0]["title"] or "",
                              "year": base.get("year") or grupo[0]["year"]})
            sin_id = not (ids.get("tmdb") or ids.get("tvdb"))
            dudosa = (reidentify == "auto" and not sin_id
                      and _sospechosa(base, grupo[0]["path"]))
            if reidentify == "all" or (reidentify in ("missing", "auto") and sin_id) or dudosa:
                # el nombre de la carpeta suele ser más fiel que el título guardado
                pista = re.sub(r"[._]+", " ", _carpeta_serie(grupo[0]["path"])).strip()
                pista = re.sub(r"\s*\((?:19|20)\d{2}\)\s*$", "", pista) or res.title
                # sin año primero: el año guardado puede venir de una identificación errónea
                cand = _primary(prov, "series", pista, None)
                if not cand or cand.score < 0.6:
                    cand = identify(prov, "series", pista, res.year)
                if cand and cand.score >= 0.6:
                    stats["reidentificadas"] += 1
                    nuevo = {**base, **_asdict(cand)}
                    if _via(cand):
                        nuevo["via"] = _via(cand)
                    base = nuevo
                    res = cand
                    for fila in grupo:
                        conn.execute(
                            "UPDATE files SET title=?, year=?, media_key=?, provider=?,"
                            " confidence=?, payload=?, updated=? WHERE id=?",
                            (res.title, res.year, res.media_key, res.provider,
                             max(float(fila["confidence"] or 0), res.score),
                             json.dumps(base, ensure_ascii=False), time.time(), fila["id"]))
            stats["series"] += 1
            temporadas = sorted({f["season"] for f in grupo if f["season"] is not None})
            for temporada in temporadas:
                episodios = _temporada_datos(prov, res, int(temporada))
                if not episodios:
                    stats["sin_datos"] += 1
                    continue
                por_numero = {e["episode"]: e for e in episodios if e.get("episode") is not None}
                for fila in [f for f in grupo if f["season"] == temporada]:
                    dato = por_numero.get(fila["episode"])
                    if not dato:
                        continue
                    payload = json.loads(fila["payload"] or "{}")
                    propias = ("episode_title", "episode_overview", "episode_airdate",
                               "episode_still", "episode_hint")
                    payload.update({k: v for k, v in base.items()
                                    if k != "ids" and k not in propias})
                    payload["ids"] = base.get("ids") or payload.get("ids") or {}
                    payload["episode_hint"] = int(fila["episode"]) if fila["episode"] is not None else None
                    payload["episode_scraped_at"] = int(time.time())
                    payload["episode_title"] = dato.get("title") or payload.get("episode_title")
                    payload["episode_overview"] = dato.get("overview") or payload.get("episode_overview")
                    payload["episode_airdate"] = dato.get("airdate") or payload.get("episode_airdate")
                    if dato.get("still"):
                        payload["episode_still"] = dato["still"]
                    conn.execute("UPDATE files SET payload=?, updated=? WHERE id=?",
                                 (json.dumps(payload, ensure_ascii=False), time.time(), fila["id"]))
                    stats["actualizados"] += 1
                    if fila["kind"] == "video" and dato.get("still"):
                        destino = f"{os.path.splitext(fila['path'])[0]}-thumb.jpg"
                        if _bajar_thumb(dato["still"], destino):
                            stats["thumbs"] += 1
                stats["episodios"] += len(episodios)
            conn.commit()
        conn.commit()
    finally:
        conn.close()
    return stats
