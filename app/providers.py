"""Proveedores de metadatos. TMDB (principal) + TVmaze/AniList/MusicBrainz/iTunes (sin clave)."""
from __future__ import annotations

import difflib
import html
import re
import time
from dataclasses import dataclass, field
from typing import Any

import httpx

from . import config
from .parse import clean_title, title_key

UA = "Mediascraper/1.0 (homelab personal; contacto: local)"
_TVDB = {"token": None, "ts": 0.0}


def _tvdb_token(prov) -> str | None:
    """Token de TVDB v4, cacheado ~20 h."""
    key = config.get_key("tvdb")
    if not key:
        return None
    if _TVDB["token"] and time.time() - _TVDB["ts"] < 20 * 3600:
        return _TVDB["token"]
    data = prov._post("https://api4.thetvdb.com/v4/login", {"apikey": key})
    token = ((data or {}).get("data") or {}).get("token")
    if token:
        _TVDB.update(token=token, ts=time.time())
    return token
TMDB = "https://api.themoviedb.org/3"
IMG = "https://image.tmdb.org/t/p/original"


@dataclass
class Result:
    provider: str
    kind: str
    title: str
    year: int | None = None
    original_title: str | None = None
    overview: str | None = None
    genres: list[str] = field(default_factory=list)
    runtime: int | None = None
    rating: float | None = None
    poster: str | None = None
    fanart: str | None = None
    logo: str | None = None
    banner: str | None = None
    ids: dict[str, str] = field(default_factory=dict)
    seasons: list[dict] = field(default_factory=list)
    score: float = 0.0
    lang_used: str | None = None
    tagline: str | None = None
    collection: str | None = None
    certification: str | None = None
    countries: list[str] = field(default_factory=list)
    studios: list[str] = field(default_factory=list)
    trailer: str | None = None
    edition: str | None = None
    extrafanart: list[str] = field(default_factory=list)
    ambiguous: str | None = None
    series_status: str | None = None

    @property
    def media_key(self) -> str:
        """Clave estable: el mismo título da la misma clave se identifique como se identifique."""
        ident = canonical_key(self.kind, self.ids)
        if ident:
            return ident
        ident = ",".join(f"{k}-{v}" for k, v in sorted(self.ids.items()))
        return f"{self.provider}:{ident}"


ORDEN_IDS = ("tmdb", "tvdb", "imdb", "tvmaze", "anilist", "trakt")


def canonical_key(kind: str | None, ids: dict | None) -> str:
    """`tmdb-253391` y no `tmdb-253391,tvdb-449708`: con todos los ids cambia según
    por dónde se identificó y el mismo título acababa en dos fichas."""
    ids = ids or {}
    for clave in ORDEN_IDS:
        valor = ids.get(clave)
        if valor:
            return f"{kind or 'movie'}:{clave}-{valor}"
    return ""


class Providers:
    def __init__(self, timeout: float = 20.0):
        self.client = httpx.Client(
            timeout=timeout,
            headers={"User-Agent": UA, "Accept": "application/json"},
            follow_redirects=True,
        )
        self._cache: dict[str, Any] = {}
        self._last_mb = 0.0

    # ------------------------------------------------------------------ utils
    def _get(self, url: str, **kw) -> Any:
        for attempt in range(3):
            try:
                r = self.client.get(url, **kw)
                if r.status_code == 429:
                    time.sleep(2 + attempt * 2)
                    continue
                if r.status_code >= 400:
                    return None
                return r.json()
            except (httpx.HTTPError, ValueError):
                time.sleep(1 + attempt)
        return None

    def _post(self, url: str, payload: dict) -> Any:
        for attempt in range(3):
            try:
                r = self.client.post(url, json=payload)
                if r.status_code == 429:
                    time.sleep(2 + attempt * 2)
                    continue
                if r.status_code >= 400:
                    return None
                return r.json()
            except (httpx.HTTPError, ValueError):
                time.sleep(1 + attempt)
        return None

    # ------------------------------------------------------------------- tmdb
    @property
    def tmdb_key(self) -> str:
        return config.get_key("tmdb")

    def tmdb_images(self, kind: str, tmdb_id: int) -> dict:
        if not self.tmdb_key:
            return {}
        data = self._get(f"{TMDB}/{kind}/{tmdb_id}/images",
                         params={"api_key": self.tmdb_key,
                                 "include_image_language": "es,en,null"})
        out: dict = {}
        if not data:
            return out

        def pick(items: list[dict], prefer: int = 1) -> str | None:
            if not items:
                return None
            for lang_pref in ("es", "en", None, ""):
                cands = [i for i in items if i.get("iso_639_1") == lang_pref]
                if cands:
                    cands.sort(key=lambda i: (-(i.get("vote_average") or 0), i.get("vote_count") or 0))
                    return IMG + cands[0]["file_path"]
            items.sort(key=lambda i: -(i.get("vote_average") or 0))
            return IMG + items[0]["file_path"]

        out["poster"] = pick(data.get("posters", []))
        out["fanart"] = pick(data.get("backdrops", []))
        out["logo"] = pick(data.get("logos", []))
        out["extras"] = [IMG + b["file_path"] for b in (data.get("backdrops") or [])[:4]]
        return out

    def _tmdb_lang_params(self, lang: str, extra: dict | None = None) -> dict:
        p = {"api_key": self.tmdb_key, "language": lang, "include_adult": "false"}
        if extra:
            p.update(extra)
        return p

    def tmdb_search_movie(self, title: str, year: int | None) -> Result | None:
        if not self.tmdb_key:
            return None
        best: tuple[float, Result] | None = None
        candidatos: list[tuple[float, Result]] = []
        for lang in (config.LANG, config.FALLBACK_LANG):
            params = {"query": title, "include_adult": "false", "language": lang}
            if year:
                params["year"] = year
            data = self._get(f"{TMDB}/search/movie", params=params | {"api_key": self.tmdb_key})
            if not data:
                continue
            for item in (data.get("results") or [])[:8]:
                cand = Result(
                    provider="tmdb", kind="movie",
                    title=item.get("title") or item.get("original_title") or title,
                    original_title=item.get("original_title"),
                    year=int((item.get("release_date") or "0000")[:4] or 0) or None,
                    overview=item.get("overview") or None,
                    rating=item.get("vote_average"),
                    poster=IMG + item["poster_path"] if item.get("poster_path") else None,
                    fanart=IMG + item["backdrop_path"] if item.get("backdrop_path") else None,
                    ids={"tmdb": str(item["id"])},
                    lang_used=lang,
                )
                cand.score = self._score(title, year, cand)
                candidatos.append((cand.score, cand))
                if best is None or cand.score > best[0]:
                    best = (cand.score, cand)
            if best and best[0] > 0.85:
                break
        if not best or best[0] < 0.55:
            return None
        res = best[1]
        # Sin año en el nombre y varias películas con ese título: no se elige por popularidad.
        if year is None:
            rivales = [c for sc, c in candidatos
                       if sc >= 0.75 and c.year and c.year != res.year]
            if rivales:
                años = ", ".join(sorted({str(c.year) for c in rivales} | {str(res.year)}))
                res.ambiguous = f"varios títulos con ese nombre ({años}); indica el año"
        if not res.overview and res.lang_used != config.FALLBACK_LANG:
            alt = self._get(f"{TMDB}/movie/{res.ids['tmdb']}",
                            params=self._tmdb_lang_params(config.FALLBACK_LANG))
            if alt:
                res.overview = alt.get("overview") or res.overview
        detail = self._get(f"{TMDB}/movie/{res.ids['tmdb']}",
                           params=self._tmdb_lang_params(
                               config.LANG, {"append_to_response": "release_dates"}))
        if detail:
            res.genres = [g["name"] for g in detail.get("genres", [])]
            res.runtime = detail.get("runtime")
            res.tagline = detail.get("tagline") or None
            res.countries = [c.get("name") for c in detail.get("production_countries", [])]
            res.studios = [c.get("name") for c in detail.get("production_companies", [])]
            coll = detail.get("belongs_to_collection") or {}
            res.collection = coll.get("name") or None
            res.certification = self._certification(detail, "ES") or self._certification(detail, "US")
            if detail.get("imdb_id"):
                res.ids["imdb"] = detail["imdb_id"]
            ext_ids = (detail.get("external_ids") or {}).get("imdb")
            if ext_ids:
                res.ids["imdb"] = ext_ids
        imgs = self.tmdb_images("movie", int(res.ids["tmdb"]))
        res.poster = imgs.get("poster") or res.poster
        res.fanart = imgs.get("fanart") or res.fanart
        res.logo = imgs.get("logo")
        res.extrafanart = imgs.get("extras") or []
        return res

    def tmdb_search_tv(self, title: str, year: int | None) -> Result | None:
        if not self.tmdb_key:
            return None
        best: tuple[float, Result] | None = None
        for lang in (config.LANG, config.FALLBACK_LANG):
            params = {"query": title, "include_adult": "false", "language": lang}
            if year:
                params["first_air_date_year"] = year
            data = self._get(f"{TMDB}/search/tv", params=params | {"api_key": self.tmdb_key})
            if not data:
                continue
            for item in (data.get("results") or [])[:8]:
                cand = Result(
                    provider="tmdb", kind="series",
                    title=item.get("name") or item.get("original_name") or title,
                    original_title=item.get("original_name"),
                    year=int((item.get("first_air_date") or "0000")[:4] or 0) or None,
                    overview=item.get("overview") or None,
                    rating=item.get("vote_average"),
                    poster=IMG + item["poster_path"] if item.get("poster_path") else None,
                    fanart=IMG + item["backdrop_path"] if item.get("backdrop_path") else None,
                    ids={"tmdb": str(item["id"])},
                    lang_used=lang,
                )
                cand.score = self._score(title, year, cand)
                if best is None or cand.score > best[0]:
                    best = (cand.score, cand)
            if best and best[0] > 0.85:
                break
        if not best or best[0] < 0.55:
            return None
        res = best[1]
        detail = self._get(f"{TMDB}/tv/{res.ids['tmdb']}",
                           params=self._tmdb_lang_params(config.LANG))
        if detail:
            res.genres = [g["name"] for g in detail.get("genres", [])]
            res.series_status = detail.get("status")
            res.overview = detail.get("overview") or res.overview
            cr = (detail.get("content_ratings") or {}).get("results", [])
            for entry in cr:
                if entry.get("iso_3166_1") in ("ES", "US") and entry.get("rating"):
                    res.certification = entry["rating"]
                    if entry["iso_3166_1"] == "ES":
                        break
            res.countries = list(detail.get("origin_country") or []) or None
            ext = detail.get("external_ids") or {}
            for k in ("imdb_id", "tvdb_id"):
                if ext.get(k):
                    res.ids["imdb" if k == "imdb_id" else "tvdb"] = str(ext[k])
            if detail.get("episode_run_time"):
                res.runtime = detail["episode_run_time"][0]
            res.seasons = [
                {"season": s.get("season_number"), "episodes": s.get("episode_count")}
                for s in detail.get("seasons", []) if s.get("season_number") is not None
            ]
        imgs = self.tmdb_images("tv", int(res.ids["tmdb"]))
        res.poster = imgs.get("poster") or res.poster
        res.fanart = imgs.get("fanart") or res.fanart
        res.logo = imgs.get("logo")
        res.extrafanart = imgs.get("extras") or []
        return res

    def person(self, tmdb_id: str) -> dict | None:
        """Ficha de una persona: biografía y filmografía combinada."""
        if not self.tmdb_key or not tmdb_id:
            return None
        data = self._get(f"{TMDB}/person/{tmdb_id}",
                         params={**self._tmdb_lang_params(config.LANG),
                                 "append_to_response": "combined_credits"})
        if not data:
            return None
        vistos: set = set()
        credits = []
        for item in (data.get("combined_credits") or {}).get("cast", []):
            tipo = item.get("media_type")
            if tipo == "tv":
                titulo = item.get("name"); anyo = item.get("first_air_date")
            elif tipo == "movie":
                titulo = item.get("title"); anyo = item.get("release_date")
            else:
                continue
            clave = f"{tipo}|{item.get('id')}"
            if clave in vistos:
                continue
            vistos.add(clave)
            credits.append({
                "id": item.get("id"),
                "kind": "series" if tipo == "tv" else "movie",
                "title": titulo or item.get("original_name") or item.get("original_title") or "",
                "year": (anyo or "")[:4] or None,
                "character": item.get("character") or "",
            })
        credits.sort(key=lambda c: (c["year"] is None, c["year"] or ""), reverse=True)
        return {
            "id": tmdb_id,
            "name": data.get("name"),
            "photo": (IMG + data["profile_path"] if data.get("profile_path") else None),
            "biography": data.get("biography"),
            "birthday": data.get("birthday"),
            "deathday": data.get("deathday"),
            "birthplace": data.get("place_of_birth"),
            "credits": credits,
        }

    def tmdb_episodes(self, series: Result, season: int) -> list[dict]:
        if not self.tmdb_key:
            return []
        data = self._get(f"{TMDB}/tv/{series.ids['tmdb']}/season/{season}",
                         params=self._tmdb_lang_params(config.LANG))
        if not data:
            data = self._get(f"{TMDB}/tv/{series.ids['tmdb']}/season/{season}",
                             params=self._tmdb_lang_params(config.FALLBACK_LANG))
        out = []
        for ep in (data or {}).get("episodes", []):
            out.append({
                "episode": ep.get("episode_number"),
                "title": ep.get("name"),
                "overview": ep.get("overview"),
                "still": IMG + ep["still_path"] if ep.get("still_path") else None,
                "airdate": ep.get("air_date"),
            })
        return out

    def tvdb_episodes(self, tvdb_id: str, season: int) -> list[dict]:
        """Episodios de una temporada en TVDB (respaldo cuando no hay id de TMDB)."""
        token = _tvdb_token(self)
        if not token or not tvdb_id:
            return []
        cabeceras = {"Authorization": f"Bearer {token}"}
        out: list[dict] = []
        for page in range(0, 5):
            data = self._get(f"https://api4.thetvdb.com/v4/series/{tvdb_id}/episodes/default",
                             params={"page": page}, headers=cabeceras)
            if not data:
                break
            cuerpo = data.get("data") or {}
            episodios = cuerpo.get("episodes") or []
            if not episodios:
                break
            for ep in episodios:
                if ep.get("seasonNumber") != season:
                    continue
                out.append({
                    "episode": ep.get("number"),
                    "title": ep.get("name"),
                    "overview": ep.get("overview"),
                    "still": ep.get("image"),
                    "airdate": (ep.get("aired") or "")[:10] or None,
                })
            if len(episodios) < 500:
                break
        return out

    @staticmethod
    def _certification(detail: dict, country: str) -> str | None:
        for entry in (detail.get("release_dates") or {}).get("results", []):
            if entry.get("iso_3166_1") != country:
                continue
            for rel in entry.get("release_dates", []):
                cert = (rel.get("certification") or "").strip()
                if cert:
                    return cert
        return None

    def trailer_keys(self, tmdb_id: str, kind: str, limit: int = 5) -> list[str]:
        """Claves de YouTube candidatas: español primero, y varios tipos de vídeo."""
        if not self.tmdb_key:
            return None
        endpoint = "movie" if kind == "movie" else "tv"
        vistos: list[str] = []
        for lang in (config.LANG, config.FALLBACK_LANG, None):
            params = {"api_key": self.tmdb_key}
            if lang:
                params["language"] = lang
            data = self._get(f"{TMDB}/{endpoint}/{tmdb_id}/videos", params=params)
            for v in (data or {}).get("results", []):
                key = v.get("key")
                if (v.get("site") == "YouTube"
                        and v.get("type") in ("Trailer", "Teaser", "Clip")
                        and key and key not in vistos):
                    vistos.append(key)
            if len(vistos) >= limit:
                break
        return vistos[:limit]

    # ----------------------------------------------------------------- tvmaze
    def tvmaze_search(self, title: str, year: int | None) -> Result | None:
        data = self._get("https://api.tvmaze.com/search/shows", params={"q": title})
        if not data:
            return None
        best: tuple[float, Result] | None = None
        for entry in data[:8]:
            show = entry.get("show") or {}
            cand = Result(
                provider="tvmaze", kind="series",
                title=html.unescape(show.get("name") or title),
                year=int((show.get("premiered") or "0000")[:4] or 0) or None,
                overview=re.sub(r"<[^>]+>", "", show.get("summary") or "") or None,
                rating=(show.get("rating") or {}).get("average"),
                poster=(show.get("image") or {}).get("original"),
                ids={"tvmaze": str(show.get("id"))},
            )
            ext = show.get("externals") or {}
            if ext.get("thetvdb"):
                cand.ids["tvdb"] = str(ext["thetvdb"])
            if ext.get("imdb"):
                cand.ids["imdb"] = ext["imdb"]
            cand.score = self._score(title, year, cand)
            if best is None or cand.score > best[0]:
                best = (cand.score, cand)
        if not best or best[0] < 0.6:
            return None
        res = best[1]
        res.seasons = self.tvmaze_seasons(res)
        return res

    def tvmaze_seasons(self, series: Result) -> list[dict]:
        eps = self._get(f"https://api.tvmaze.com/shows/{series.ids['tvmaze']}/episodes",
                        params={"specials": 1})
        if not eps:
            return []
        by_season: dict[int, int] = {}
        for ep in eps:
            s = ep.get("season") or 0
            by_season[s] = by_season.get(s, 0) + 1
        return [{"season": s, "episodes": c} for s, c in sorted(by_season.items())]

    def tvmaze_episodes(self, series: Result, season: int) -> list[dict]:
        eps = self._get(f"https://api.tvmaze.com/shows/{series.ids['tvmaze']}/episodes",
                        params={"specials": 1})
        out = []
        for ep in eps or []:
            if ep.get("season") != season:
                continue
            out.append({
                "episode": ep.get("number"),
                "title": ep.get("name"),
                "overview": re.sub(r"<[^>]+>", "", ep.get("summary") or "") or None,
                "still": (ep.get("image") or {}).get("original"),
                "airdate": ep.get("airdate"),
            })
        return out

    # ----------------------------------------------------------------- anilist
    ANILIST_QUERY = """
    query ($q: String) {
      Page(perPage: 5) {
        media(search: $q, type: ANIME, sort: SEARCH_MATCH) {
          id idMal
          title { romaji english native }
          startDate { year }
          description(asHtml: false)
          averageScore
          episodes duration genres
          coverImage { extraLarge large }
          bannerImage
          isAdult
          format
        }
      }
    }
    """

    def anilist_search(self, title: str, year: int | None) -> Result | None:
        data = self._post("https://graphql.anilist.co",
                          {"query": self.ANILIST_QUERY, "variables": {"q": title}})
        media = (((data or {}).get("data") or {}).get("Page") or {}).get("media") or []
        best: tuple[float, Result] | None = None
        for item in media:
            t = item.get("title") or {}
            cand = Result(
                provider="anilist", kind="anime",
                title=t.get("english") or t.get("romaji") or title,
                original_title=t.get("native"),
                year=(item.get("startDate") or {}).get("year"),
                overview=item.get("description"),
                rating=(item.get("averageScore") or 0) / 10 or None,
                genres=item.get("genres") or [],
                poster=(item.get("coverImage") or {}).get("extraLarge"),
                fanart=item.get("bannerImage"),
                ids={"anilist": str(item["id"])},
            )
            if item.get("idMal"):
                cand.ids["mal"] = str(item["idMal"])
            cand.score = self._score(title, year, cand, romaji=t.get("romaji"))
            if best is None or cand.score > best[0]:
                best = (cand.score, cand)
        if not best or best[0] < 0.6:
            return None
        return best[1]

    # -------------------------------------------------------------- musicbrainz
    def musicbrainz_album(self, artist: str | None, album: str, year: int | None) -> dict:
        wait = 1.1 - (time.time() - self._last_mb)
        if wait > 0:
            time.sleep(wait)
        self._last_mb = time.time()
        q_parts = [f'release:"{album}"']
        if artist:
            q_parts.append(f'artist:"{artist}"')
        data = self._get("https://musicbrainz.org/ws/2/release",
                         params={"query": " AND ".join(q_parts), "fmt": "json", "limit": 5})
        if not data or not data.get("releases"):
            return {}
        releases = data["releases"]
        best = max(releases, key=lambda r: difflib.SequenceMatcher(
            None, title_key(album), title_key(r.get("title", ""))).ratio())
        mbid = best.get("id")
        out = {
            "title": best.get("title") or album,
            "artist": ", ".join(a["artist"]["name"] for a in best.get("artist-credit", [])
                                if isinstance(a, dict) and a.get("artist")),
            "date": best.get("date"),
            "cover": f"https://coverartarchive.org/release/{mbid}/front-1200" if mbid else None,
            "mbid": mbid,
        }
        if out["cover"]:
            try:
                r = self.client.head(out["cover"])
                if r.status_code >= 400:
                    out["cover"] = None
            except httpx.HTTPError:
                out["cover"] = None
        return out

    # ------------------------------------------------------------------ itunes
    def itunes_art(self, term: str, entity: str = "movie") -> str | None:
        data = self._get("https://itunes.apple.com/search",
                         params={"term": term, "entity": entity, "limit": 3, "country": "ES"})
        for item in (data or {}).get("results", []):
            art = item.get("artworkUrl100") or ""
            if art:
                return re.sub(r"/\d+x\d+bb\.", "/1000x1000bb.", art)
        return None

    # ------------------------------------------------------------------ omdb
    def omdb_search(self, title: str, year: int | None, kind: str = "movie") -> dict | None:
        key = config.get_key("omdb")
        if not key:
            return None
        data = self._get("https://www.omdbapi.com/", params={
            "apikey": key, "s": title, "type": "movie" if kind == "movie" else "series"})
        if not data or data.get("Response") == "False":
            return None
        best, best_score = None, 0.0
        for item in data.get("Search", [])[:8]:
            score = self._score(title, year, Result(provider="omdb", kind=kind,
                                                    title=item.get("Title", ""),
                                                    year=int((item.get("Year") or "0")[:4] or 0) or None))
            if score > best_score:
                best, best_score = item, score
        return best if best_score >= 0.6 else None

    def tmdb_find(self, value: str, source: str, kind: str) -> Result | None:
        """Busca en TMDB por id externo: imdb_id, tvdb_id, tvrage_id…"""
        if not self.tmdb_key or not value:
            return None
        data = self._get(f"{TMDB}/find/{value}",
                         params={"api_key": self.tmdb_key, "external_source": source,
                                 "language": config.LANG})
        if not data:
            return None
        pool = data.get("movie_results" if kind == "movie" else "tv_results") or []
        if not pool:
            return None
        # Se usa el id encontrado, no una nueva búsqueda por título: buscar por nombre
        # devolvía la versión más popular y confundía adaptaciones distintas.
        return self.tmdb_by_id(kind, pool[0].get("id"))

    def tmdb_by_id(self, kind: str, tmdb_id) -> Result | None:
        """Ficha completa a partir del id de TMDB."""
        if not self.tmdb_key or not tmdb_id:
            return None
        rama = "movie" if kind == "movie" else "tv"
        detail = self._get(f"{TMDB}/{rama}/{tmdb_id}",
                           params=self._tmdb_lang_params(config.LANG))
        if not detail:
            detail = self._get(f"{TMDB}/{rama}/{tmdb_id}",
                               params=self._tmdb_lang_params(config.FALLBACK_LANG))
        if not detail:
            return None
        fecha = detail.get("first_air_date") if rama == "tv" else detail.get("release_date")
        res = Result(
            provider="tmdb", kind="movie" if rama == "movie" else "series",
            title=detail.get("name") or detail.get("title")
                  or detail.get("original_name") or detail.get("original_title") or "",
            original_title=detail.get("original_name") or detail.get("original_title"),
            year=int((fecha or "0000")[:4] or 0) or None,
            overview=detail.get("overview") or None,
            rating=detail.get("vote_average"),
            poster=IMG + detail["poster_path"] if detail.get("poster_path") else None,
            fanart=IMG + detail["backdrop_path"] if detail.get("backdrop_path") else None,
            ids={"tmdb": str(tmdb_id)}, score=1.0, lang_used=config.LANG,
        )
        res.genres = [g.get("name") for g in detail.get("genres", []) if g.get("name")]
        res.series_status = detail.get("status")
        res.countries = list(detail.get("origin_country") or []) or None
        res.tagline = detail.get("tagline") or None
        cr = (detail.get("content_ratings") or {}).get("results", [])
        for entry in cr:
            if entry.get("iso_3166_1") in ("ES", "US") and entry.get("rating"):
                res.certification = entry["rating"]
                if entry["iso_3166_1"] == "ES":
                    break
        ext = detail.get("external_ids") or {}
        for k, destino in (("imdb_id", "imdb"), ("tvdb_id", "tvdb")):
            if ext.get(k):
                res.ids[destino] = str(ext[k])
        if rama == "tv" and detail.get("episode_run_time"):
            res.runtime = detail["episode_run_time"][0]
        if rama == "movie" and detail.get("runtime"):
            res.runtime = detail["runtime"]
        if rama == "tv":
            res.seasons = [{"season": x.get("season_number"), "episodes": x.get("episode_count")}
                           for x in detail.get("seasons", [])
                           if x.get("season_number") is not None]
        imgs = self.tmdb_images(rama, int(tmdb_id))
        res.poster = imgs.get("poster") or res.poster
        res.fanart = imgs.get("fanart") or res.fanart
        res.logo = imgs.get("logo")
        res.extrafanart = imgs.get("extras") or []
        return res

    # ------------------------------------------------------------------- tvdb
    def tvdb_search_series(self, query: str, year: int | None = None,
                           limit: int = 5) -> Result | None:
        """TVDB es la fuente natural de series y devuelve sinopsis en español si existe."""
        token = _tvdb_token(self)
        if not token:
            return None
        data = self._get("https://api4.thetvdb.com/v4/search",
                         headers={"Authorization": f"Bearer {token}"},
                         params={"query": query, "type": "series", "language": "spa",
                                 "limit": limit})
        best, best_score = None, 0.0
        for item in (data or {}).get("data", []) or []:
            if not item.get("tvdb_id"):
                continue
            cand = Result(provider="tvdb", kind="series",
                          title=item.get("name") or query,
                          year=int(item.get("year") or 0) or None,
                          overview=item.get("overview"),
                          poster=item.get("image_url"),
                          ids={"tvdb": str(item["tvdb_id"])})
            score = self._score(query, year, cand)
            if score > best_score:
                best, best_score = cand, score
        if not best or best_score < 0.6:
            return None
        best.score = best_score
        return best

    def tvdb_series_by_id(self, tvdb_id: str) -> Result | None:
        token = _tvdb_token(self)
        if not token or not tvdb_id:
            return None
        data = self._get(f"https://api4.thetvdb.com/v4/series/{tvdb_id}/extended",
                         headers={"Authorization": f"Bearer {token}"},
                         params={"short": "true"})
        d = (data or {}).get("data") or {}
        if not d:
            return None
        return Result(provider="tvdb", kind="series", title=d.get("name") or "",
                      original_title=d.get("name"),
                      year=int((d.get("firstAired") or "0000")[:4] or 0) or None,
                      overview=d.get("overview") or None,
                      poster=d.get("image") or None,
                      ids={"tvdb": str(d.get("id") or tvdb_id)},
                      seasons=[{"season": s.get("number"), "episodes": s.get("episodeCount")}
                               for s in (d.get("seasons") or [])
                               if s.get("number") is not None],
                      score=0.95)

    def imdb_search(self, query: str, year: int | None, kind: str) -> Result | None:
        """IMDb vía OMDb: devuelve un Result con los datos que IMDb sí tiene."""
        key = config.get_key("omdb")
        if not key:
            return None
        typ = "movie" if kind == "movie" else "series"
        data = self._get("https://www.omdbapi.com/", params={
            "apikey": key, "t": query, "type": typ, "plot": "short",
            **({"y": year} if year else {})})
        if not data or data.get("Response") == "False":
            hit = self.omdb_search(query, year, typ)
            if not hit:
                return None
            data = self._get("https://www.omdbapi.com/", params={
                "apikey": key, "i": hit.get("imdbID"), "plot": "short"})
            if not data or data.get("Response") == "False":
                return None
        title = data.get("Title") or query
        try:
            yr = int((data.get("Year") or "0")[:4])
        except ValueError:
            yr = None
        seasons = data.get("totalSeasons")
        return Result(
            provider="imdb", kind=kind, title=title, year=yr,
            overview=data.get("Plot") if data.get("Plot") not in (None, "N/A") else None,
            genres=[g.strip() for g in (data.get("Genre") or "").split(",") if g.strip()],
            runtime=self._int(data.get("Runtime")),
            rating=self._float(data.get("imdbRating")),
            poster=data.get("Poster") if data.get("Poster") not in (None, "N/A") else None,
            ids={"imdb": data.get("imdbID", "")},
            seasons=([{"season": n, "episodes": None}
                      for n in range(1, int(seasons) + 1)] if str(seasons).isdigit() else []),
            score=0.92,
        )

    def imdb_by_id(self, imdb_id: str, kind: str) -> Result | None:
        key = config.get_key("omdb")
        if not key or not imdb_id:
            return None
        data = self._get("https://www.omdbapi.com/", params={
            "apikey": key, "i": imdb_id, "plot": "short"})
        if not data or data.get("Response") == "False":
            return None
        try:
            yr = int((data.get("Year") or "0")[:4])
        except ValueError:
            yr = None
        seasons = data.get("totalSeasons")
        return Result(
            provider="imdb", kind=kind,
            title=data.get("Title") or "", year=yr,
            overview=data.get("Plot") if data.get("Plot") not in (None, "N/A") else None,
            genres=[g.strip() for g in (data.get("Genre") or "").split(",") if g.strip()],
            runtime=self._int(data.get("Runtime")),
            rating=self._float(data.get("imdbRating")),
            poster=data.get("Poster") if data.get("Poster") not in (None, "N/A") else None,
            ids={"imdb": imdb_id},
            seasons=([{"season": n, "episodes": None}
                      for n in range(1, int(seasons) + 1)] if str(seasons).isdigit() else []),
            score=0.95,
        )

    @staticmethod
    def _int(value) -> int | None:
        try:
            return int(str(value).split()[0])
        except (ValueError, IndexError):
            return None

    @staticmethod
    def _float(value) -> float | None:
        try:
            return float(value)
        except (TypeError, ValueError):
            return None

    def tmdb_find_imdb(self, imdb_id: str, kind: str) -> Result | None:
        if not self.tmdb_key or not imdb_id:
            return None
        data = self._get(f"{TMDB}/find/{imdb_id}",
                         params={"api_key": self.tmdb_key, "external_source": "imdb_id",
                                 "language": config.LANG})
        if not data:
            return None
        pool = data.get("movie_results" if kind == "movie" else "tv_results") or []
        if not pool:
            return None
        ident = pool[0].get("id")
        if not ident:
            return None
        return (self.tmdb_search_movie(pool[0].get("title") or "", None) if kind == "movie"
                else self.tmdb_search_tv(pool[0].get("name") or "", None))

    def tv_status(self, tmdb_id: str) -> tuple[str | None, list[dict]]:
        """Estado y recuento de episodios por temporada, en una sola petición ligera."""
        if not self.tmdb_key or not tmdb_id:
            return None, []
        data = self._get(f"{TMDB}/tv/{tmdb_id}",
                         params={"api_key": self.tmdb_key, "language": config.LANG})
        if not data:
            return None, []
        temporadas = [{"season": x.get("season_number"), "episodes": x.get("episode_count")}
                      for x in data.get("seasons", []) if x.get("season_number") is not None]
        return data.get("status"), temporadas

    # ------------------------------------------------------------- wikipedia
    def _wiki_content(self, title: str) -> str:
        query = {"action": "query", "prop": "revisions", "rvprop": "content",
                 "rvslots": "main", "redirects": 1, "format": "json",
                 "formatversion": 2, "titles": title}
        data = self._get("https://es.wikipedia.org/w/api.php", params=query)
        pages = ((data or {}).get("query") or {}).get("pages") or []
        if not pages or pages[0].get("missing"):
            return ""
        return ((((pages[0].get("revisions") or [{}])[0].get("slots") or {})
                 .get("main") or {}).get("content") or "")

    def wikipedia_original_title(self, title: str, kind: str = "movie") -> str | None:
        """Título original desde la Wikipedia en español (puente para títulos traducidos)."""
        qualified = (f"{title} (película)" if kind == "movie"
                     else f"{title} (serie de televisión)")
        pages: list[str] = []
        for candidate in (qualified, title):
            if self._wiki_content(candidate):
                pages.append(candidate)
                break
        data = self._get("https://es.wikipedia.org/w/api.php", params={
            "action": "query", "list": "search", "format": "json", "formatversion": 2,
            "srlimit": 4,
            "srsearch": f"{title} {'película' if kind == 'movie' else 'serie de televisión'}"})
        for hit in (((data or {}).get("query") or {}).get("search") or []):
            t = hit.get("title") or ""
            if t and t not in pages:
                pages.append(t)
        for page in pages[:5]:
            content = self._wiki_content(page)
            if not content:
                continue
            m = re.search(r"t[íi]tulo\s+original\s*=\s*([^\n|}]+)", content, re.I)
            if not m:
                m = re.search(r"nombre\s+original\s*=\s*([^\n|}]+)", content, re.I)
            if not m:
                continue
            original = re.sub(r"\[\[|\]\]|\{\{|\}\}", "", m.group(1))
            original = original.split("|")[-1].strip(" '\"")
            if original and title_key(original) != title_key(title):
                return original
        return None

    # ------------------------------------------------------------- fichas
    @staticmethod
    def _person(item: dict) -> dict:
        return {
            "id": item.get("id"),
            "name": item.get("name") or item.get("original_name") or "",
            "character": item.get("character") or "",
            "photo": (f"https://image.tmdb.org/t/p/w185{item['profile_path']}"
                      if item.get("profile_path") else None),
        }

    def tv_full(self, tmdb_id: str) -> dict:
        data = self._get(f"{TMDB}/tv/{tmdb_id}", params={
            "api_key": self.tmdb_key, "language": config.LANG,
            "append_to_response": "aggregate_credits,credits,external_ids,content_ratings,keywords"})
        if not data:
            return {}
        agg = (data.get("aggregate_credits") or {})
        cast = []
        for p_ in (agg.get("cast") or [])[:24]:
            roles = p_.get("roles") or []
            cast.append({"id": p_.get("id"), "name": p_.get("name") or "",
                         "character": ", ".join(r.get("character") or "" for r in roles[:2]),
                         "episodes": p_.get("total_episode_count"),
                         "photo": (f"https://image.tmdb.org/t/p/w185{p_['profile_path']}"
                                   if p_.get("profile_path") else None)})
        crew = {"direccion": [], "produccion": [], "guion": [], "musica": []}
        for c in (agg.get("crew") or []):
            dept = (c.get("department") or "").lower()
            job = (c.get("job") or "").lower()
            person = {"name": c.get("name") or "",
                      "photo": (f"https://image.tmdb.org/t/p/w185{c['profile_path']}"
                                if c.get("profile_path") else None)}
            if dept in ("directing", "director") or "director" in job:
                crew["direccion"].append(person)
            elif "producer" in job or dept == "production":
                crew["produccion"].append(person)
            elif dept == "writing":
                crew["guion"].append(person)
            elif dept == "sound" and "music" in job:
                crew["musica"].append(person)
        return {
            "id": data.get("id"),
            "title": data.get("name"),
            "original_title": data.get("original_name"),
            "tagline": data.get("tagline"),
            "overview": data.get("overview"),
            "year": int((data.get("first_air_date") or "0000")[:4] or 0) or None,
            "last_air": data.get("last_air_date"),
            "status": data.get("status"),
            "rating": round(float(data.get("vote_average") or 0), 1),
            "votes": data.get("vote_count"),
            "seasons_n": data.get("number_of_seasons"),
            "episodes_n": data.get("number_of_episodes"),
            "runtime": (data.get("episode_run_time") or [None])[0],
            "genres": [g["name"] for g in data.get("genres", [])],
            "networks": [n["name"] for n in data.get("networks", [])],
            "companies": [c["name"] for c in data.get("production_companies", [])],
            "countries": [c.get("name") for c in data.get("production_countries", [])],
            "created_by": [c["name"] for c in data.get("created_by", [])],
            "homepage": data.get("homepage"),
            "cast": cast,
            "crew": crew,
            "seasons": [{"season": x.get("season_number"), "episodes": x.get("episode_count"),
                         "air": x.get("air_date"),
                         "poster": (IMG + x["poster_path"] if x.get("poster_path") else None)}
                        for x in data.get("seasons", [])],
            "poster": IMG + data["poster_path"] if data.get("poster_path") else None,
            "fanart": IMG + data["backdrop_path"] if data.get("backdrop_path") else None,
        }

    def movie_full(self, tmdb_id: str) -> dict:
        data = self._get(f"{TMDB}/movie/{tmdb_id}", params={
            "api_key": self.tmdb_key, "language": config.LANG,
            "append_to_response": "credits,external_ids,release_dates"})
        if not data:
            return {}
        credits = data.get("credits") or {}
        cast = [self._person(c) for c in (credits.get("cast") or [])[:24]]
        crew = {"direccion": [], "produccion": [], "guion": [], "musica": []}
        for c in (credits.get("crew") or []):
            job = (c.get("job") or "").lower()
            person = {"name": c.get("name") or "",
                      "photo": (f"https://image.tmdb.org/t/p/w185{c['profile_path']}"
                                if c.get("profile_path") else None)}
            if job == "director":
                crew["direccion"].append(person)
            elif "producer" in job:
                crew["produccion"].append(person)
            elif job in ("screenplay", "writer", "story"):
                crew["guion"].append(person)
            elif "music" in job or "composer" in job:
                crew["musica"].append(person)
        return {
            "id": data.get("id"),
            "title": data.get("title"),
            "original_title": data.get("original_title"),
            "tagline": data.get("tagline"),
            "overview": data.get("overview"),
            "year": int((data.get("release_date") or "0000")[:4] or 0) or None,
            "release": data.get("release_date"),
            "status": data.get("status"),
            "rating": round(float(data.get("vote_average") or 0), 1),
            "votes": data.get("vote_count"),
            "runtime": data.get("runtime"),
            "budget": data.get("budget"),
            "revenue": data.get("revenue"),
            "genres": [g["name"] for g in data.get("genres", [])],
            "companies": [c["name"] for c in data.get("production_companies", [])],
            "countries": [c.get("name") for c in data.get("production_countries", [])],
            "homepage": data.get("homepage"),
            "cast": cast,
            "crew": crew,
            "seasons": [],
            "poster": IMG + data["poster_path"] if data.get("poster_path") else None,
            "fanart": IMG + data["backdrop_path"] if data.get("backdrop_path") else None,
        }

    # ------------------------------------------------------------------ score
    def search_candidates(self, kind: str, title: str, year: int | None,
                          limit: int = 6) -> list[dict]:
        """Solo del tipo pedido: una serie devuelve series, una película devuelve películas."""
        out: list[dict] = []
        if kind == "movie":
            if self.tmdb_key:
                data = self._get(f"{TMDB}/search/movie",
                                 params={"api_key": self.tmdb_key, "query": title,
                                         "language": config.LANG, "include_adult": "false"})
                for item in (data or {}).get("results", [])[:limit]:
                    out.append({
                        "provider": "tmdb", "kind": "movie",
                        "title": item.get("title"), "original_title": item.get("original_title"),
                        "year": int((item.get("release_date") or "0000")[:4] or 0) or None,
                        "overview": item.get("overview"),
                        "poster": IMG + item["poster_path"] if item.get("poster_path") else None,
                        "ids": {"tmdb": str(item["id"])},
                    })
            return out

        # series y anime
        tvdb = self.tvdb_search_series(title, year, limit=limit)
        if tvdb:
            out.append({"provider": "tvdb", "kind": kind, "title": tvdb.title,
                        "original_title": None, "year": tvdb.year,
                        "overview": tvdb.overview, "poster": tvdb.poster,
                        "ids": tvdb.ids})
        if self.tmdb_key:
            data = self._get(f"{TMDB}/search/tv",
                             params={"api_key": self.tmdb_key, "query": title,
                                     "language": config.LANG, "include_adult": "false"})
            for item in (data or {}).get("results", [])[:limit]:
                out.append({
                    "provider": "tmdb", "kind": kind,
                    "title": item.get("name"), "original_title": item.get("original_name"),
                    "year": int((item.get("first_air_date") or "0000")[:4] or 0) or None,
                    "overview": item.get("overview"),
                    "poster": IMG + item["poster_path"] if item.get("poster_path") else None,
                    "ids": {"tmdb": str(item["id"])},
                })
        data = self._get("https://api.tvmaze.com/search/shows", params={"q": title})
        for entry in (data or [])[:max(2, limit // 2)]:
            show = entry.get("show") or {}
            out.append({
                "provider": "tvmaze", "kind": kind,
                "title": html.unescape(show.get("name") or ""),
                "year": int((show.get("premiered") or "0000")[:4] or 0) or None,
                "overview": re.sub(r"<[^>]+>", "", show.get("summary") or ""),
                "poster": (show.get("image") or {}).get("original"),
                "ids": {"tvmaze": str(show.get("id")),
                        "tvdb": str((show.get("externals") or {}).get("thetvdb") or "")},
            })
        # sin duplicados por título y año
        vistos, limpio = set(), []
        for item in out:
            clave = (title_key(item.get("title") or ""), item.get("year"))
            if clave in vistos:
                continue
            vistos.add(clave)
            limpio.append(item)
        return limpio[:limit * 2]

    @staticmethod
    def _score(title: str, year: int | None, cand: Result, romaji: str | None = None) -> float:
        keys = [title_key(title)]
        targets = [title_key(cand.title)]
        if cand.original_title:
            targets.append(title_key(cand.original_title))
        if romaji:
            targets.append(title_key(romaji))
        best = 0.0
        for k in keys:
            for t in targets:
                if not t:
                    continue
                ratio = difflib.SequenceMatcher(None, k, t).ratio()
                if k == t:
                    ratio = 1.0
                elif k in t:
                    # "archie" dentro de "archie bunker s place" no es una buena pista:
                    # premia el parecido, pero castiga el texto sobrante.
                    cobertura = len(k) / max(len(t), 1)
                    ratio = max(ratio, 0.55 + 0.35 * cobertura)
                elif t in k:
                    ratio = max(ratio, 0.55 + 0.35 * (len(t) / max(len(k), 1)))
                best = max(best, ratio)
        score = best
        if year and cand.year:
            diff = abs(year - cand.year)
            if diff == 0:
                score += 0.08
            elif diff == 1:
                score += 0.02
            elif diff > 2:
                score -= 0.18
        return max(0.0, min(score, 1.0))


def download(url: str, dest, timeout: float = 45.0) -> bool:
    try:
        with httpx.stream("GET", url, headers={"User-Agent": UA},
                          timeout=timeout, follow_redirects=True) as r:
            if r.status_code >= 400:
                return False
            dest.parent.mkdir(parents=True, exist_ok=True)
            tmp = dest.with_suffix(dest.suffix + ".part")
            with open(tmp, "wb") as fh:
                for chunk in r.iter_bytes(65536):
                    fh.write(chunk)
            tmp.replace(dest)
            return True
    except (httpx.HTTPError, OSError):
        return False
