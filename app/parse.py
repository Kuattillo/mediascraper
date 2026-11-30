"""Análisis de nombres de fichero (release names, bibliotecas ya ordenadas, música)."""
from __future__ import annotations

import re
import unicodedata

from . import config

# --------------------------------------------------------------------------
# Limpieza
# --------------------------------------------------------------------------
TAG_RE = re.compile(
    r"""(?ix)
    \b(
        2160p|1080p|1080i|720p|576p|480p|4k|uhd
      | bluray|blu-ray|bdrip|brrip|bdremux|remux|webrip|web-dl|webdl|web
      | hdtv|pdtv|dvdrip|dvdscr|hdcam|hdrip|hdtc|microhd|micro-hd
      | x264|x265|h264|h265|hevc|avc|xvid|divx|10bit|8bit
      | aac|ac3|eac3|dts|dtshd|truehd|atmos|ddp|dd5\.1|flac|mp3|opus|5\.1|7\.1|2\.0
      | hdr|hdr10|dolby\.?vision|sdr
      | proper|repack|extended|uncut|unrated|remastered|imax|directors\.?cut
      | multi|dual|castellano|latino|spanish|english|ingles|espanol|vose|vosi|subs?
      | complete|internal|limited|readnfo|nfofix|dirfix
    )\b
    """
)

# Marcadores que cortan el título de episodio en un release name.
RELEASE_CUT = re.compile(
    r"""(?ix)\b(
        2160p|1080p|1080i|720p|480p|4k|uhd|bluray|bdrip|brrip|remux|webrip|web-dl|webdl
      | hdtv|pdtv|dvdrip|hdcam|hdrip|microhd|x264|x265|h264|h265|hevc|avc|xvid
      | aac|ac3|eac3|dts|dtshd|truehd|atmos|ddp|dd\+|dd|flac|mp3|opus
      | spanish|english|castellano|latino|multi|subs?|vose|vosi|es|en|esp|eng
    )\b"""
)
BRACKET_RE = re.compile(r"[\[\{][^\]\}]{0,80}[\]\}]")
GROUP_TAIL_RE = re.compile(r"\s-\s?[A-Za-z0-9_]{3,20}$")
DOTS_RE = re.compile(r"[._]+")
MULTISPACE = re.compile(r"\s+")

# OJO: el separador habitual es "_" y "\b" no casa entre "_" y "S" (ambos son \w).
PAT_SXXEXX = re.compile(
    r"(?i)(?<![0-9a-z])S(\d{1,2})[\s._-]?E(\d{1,3})(?:[\s._-]?E(\d{1,3}))?(?![0-9])")
PAT_TXXEXX = re.compile(r"(?i)(?<![0-9a-z])T(\d{1,2})[\s._-]?E(\d{1,3})(?![0-9])")
PAT_CAP = re.compile(r"(?i)(?<![0-9a-z])(?:cap[ií]tulo|cap\.|episodio|ep\.)\s*(\d{1,3})(?![0-9])")
PAT_SXX = re.compile(r"(?i)\bS(\d{1,2})\b(?![\s._-]?E)")
PAT_NXNN = re.compile(r"(?i)(?<![0-9])(\d{1,2})x(\d{2,3})(?![0-9])")
PAT_SEASON_WORD = re.compile(r"(?i)\b(?:season|temporada|temporata|staffel|saison)[\s._-]*(\d{1,2})\b")
PAT_YEAR = re.compile(r"(?<!\d)(19[2-9]\d|20[0-4]\d)(?!\d)")
PAT_ANIME_NUM = re.compile(r"\s-\s(\d{1,4})(?:v\d)?(?:\s|$)")
PAT_TRACK = re.compile(r"(?i)^\s*(?:(\d{1,3})[\s._-]+|(?:cd|disc)\s*(\d)[\s._-]+)?(.+?)\.[a-z0-9]{2,4}$")


def strip_accents(text: str) -> str:
    return "".join(
        c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c)
    )


def clean_title(raw: str) -> str:
    text = BRACKET_RE.sub(" ", raw)
    text = text.replace("(", " ").replace(")", " ")
    text = DOTS_RE.sub(" ", text)
    text = TAG_RE.sub(" ", text)
    text = GROUP_TAIL_RE.sub("", text)
    text = MULTISPACE.sub(" ", text).strip(" -–—:;,")
    return text.strip()


def title_key(text: str) -> str:
    """Clave normalizada para comparar títulos."""
    text = strip_accents(text.lower())
    text = re.sub(r"[^a-z0-9]+", " ", text)
    return MULTISPACE.sub(" ", text).strip()


def safe_name(text: str, maxlen: int = 140) -> str:
    text = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", text)
    text = MULTISPACE.sub(" ", text).strip(" .-")
    return text[:maxlen].rstrip(" .-")


# --------------------------------------------------------------------------
# Detección de tipo y parseo
# --------------------------------------------------------------------------
def kind_for(path: str) -> str:
    low = path.lower()
    if path.lower().endswith(tuple(config.AUDIO_EXT)):
        return "music"
    if path.lower().endswith(tuple(config.VIDEO_EXT)):
        return "video"
    return "unknown"


EDITION_RE = re.compile(
    r"(?i)\b(director'?s?[ ._-]?cut|ultimate[ ._-]?cut|final[ ._-]?cut|extended[ ._-]?(?:edition|cut)?"
    r"|uncut|unrated|remastered|special[ ._-]?edition|collector'?s?[ ._-]?edition|imax)\b")


def edition_of(name: str) -> str | None:
    """Detecta la edición/corte y la devuelve con formato legible."""
    m = EDITION_RE.search(name.replace(".", " "))
    if not m:
        return None
    label = re.sub(r"[._]+", " ", m.group(1)).strip().title()
    label = label.replace("Directors Cut", "Director's Cut").replace("Directors", "Director's")
    return label


def clean_episode_title(rest: str) -> str | None:
    """Título de episodio dentro de un release name: corte por marcador de calidad."""
    if not rest:
        return None
    text = rest.lstrip(" -._–—")
    text = text.split("[")[0]
    cut = RELEASE_CUT.search(text)
    if cut:
        text = text[: cut.start()]
    text = re.sub(r"(?i)\s*[-–]\s*by\s+\S+\s*$", "", text)
    text = clean_title(text)
    return text or None


def _strip_paren_year(head: str) -> tuple[str, int | None]:
    m = re.search(r"\((\d{4})\)", head)
    if m:
        return head[: m.start()] + head[m.end():], int(m.group(1))
    return head, None


def parse_name(name: str, parent_hint: str | None = None) -> dict:
    """Devuelve título/año/temporada/episodio a partir del nombre del fichero."""
    stem = name.rsplit(".", 1)[0] if "." in name else name
    info: dict = {"raw": stem}

    # Series: S01E02 / 1x02 / Temporada 1
    m = PAT_SXXEXX.search(stem)
    if m:
        head = stem[: m.start()]
        head, pyear = _strip_paren_year(head)
        info.update(season=int(m.group(1)), episode=int(m.group(2)),
                    episode_end=int(m.group(3)) if m.group(3) else None)
        if pyear:
            info["year"] = pyear
        info["episode_title"] = clean_episode_title(stem[m.end():])
        info["title"] = clean_title(head)
        if not info["title"] and parent_hint:
            info["title"] = clean_title(parent_hint)
        return info

    m = PAT_NXNN.search(stem)
    if m and int(m.group(1)) <= 40:
        head, pyear = _strip_paren_year(stem[: m.start()])
        info.update(season=int(m.group(1)), episode=int(m.group(2)))
        if pyear:
            info["year"] = pyear
        info["episode_title"] = clean_episode_title(stem[m.end():])
        info["title"] = clean_title(head) or clean_title(parent_hint or "")
        return info

    m = PAT_SEASON_WORD.search(stem)
    if m:
        info.update(season=int(m.group(1)))
        info["title"] = clean_title(stem[: m.start()])
        return info

    # T03E05
    m = PAT_TXXEXX.search(stem)
    if m:
        head, pyear = _strip_paren_year(stem[: m.start()])
        info.update(season=int(m.group(1)), episode=int(m.group(2)))
        if pyear:
            info["year"] = pyear
        info["episode_title"] = clean_episode_title(stem[m.end():])
        info["title"] = clean_title(head) or clean_title(parent_hint or "")
        return info

    # "Capítulo 5" / "Episodio 12"
    m = PAT_CAP.search(stem)
    if m:
        info.update(episode=int(m.group(1)))
        info["title"] = clean_title(stem[: m.start()]) or clean_title(parent_hint or "")
        info["episode_title"] = clean_episode_title(stem[m.end():])
        return info

    # Anime absoluto: "[Grupo] Título - 12 [1080p]"
    m = PAT_ANIME_NUM.search(stem)
    year_match = PAT_YEAR.search(stem)
    if m and (year_match is None or m.start() < year_match.start()):
        head = clean_title(stem[: m.start()])
        if head:
            info.update(title=head, episode=int(m.group(1)))
            return info

    # Película: título (año)
    years = list(PAT_YEAR.finditer(stem))
    if years:
        y = years[0]
        info["year"] = int(y.group(1))
        info["title"] = clean_title(stem[: y.start()]) or clean_title(stem)
        return info

    info["title"] = clean_title(stem) or clean_title(parent_hint or stem)
    return info


def _tags(path: str) -> dict:
    """Etiquetas del fichero (ID3, Vorbis, MP4). Devuelve {} si no se pueden leer."""
    try:
        import mutagen
        from mutagen.easyid3 import EasyID3
    except ImportError:
        return {}
    try:
        audio = EasyID3(path) if path.lower().endswith(".mp3") else mutagen.File(path, easy=True)
        if not audio:
            return {}
    except Exception:  # noqa: BLE001
        return {}

    def uno(clave):
        valor = audio.get(clave)
        if isinstance(valor, list):
            return valor[0] if valor else None
        return valor

    salida = {}
    if uno("title"):
        salida["title"] = uno("title")
    if uno("album"):
        salida["album"] = uno("album")
    if uno("albumartist") or uno("artist"):
        salida["artist"] = uno("albumartist") or uno("artist")
    fecha = uno("date") or uno("year") or ""
    m = re.match(r"(\d{4})", str(fecha))
    if m:
        salida["year"] = int(m.group(1))
    numero = str(uno("tracknumber") or "").split("/")[0]
    if numero.isdigit():
        salida["track"] = int(numero)
    return salida


def parse_music(path: str) -> dict:
    """Dirección típica: /Artista/Álbum (Año)/01 - Tema.flac"""
    etiquetas = _tags(path)
    if etiquetas.get("album"):
        # las etiquetas manda: una carpeta plana de pistas es un álbum, no 300 álbumes
        etiquetas.setdefault("raw", path.rsplit("/", 1)[-1])
        etiquetas["from_tags"] = True
        return etiquetas

    parts = path.split("/")
    name = parts[-1]
    out: dict = {"raw": name}
    m = PAT_TRACK.match(name)
    if m:
        num = m.group(1) or m.group(2)
        out["track"] = int(num) if num else None
        out["title"] = clean_title(m.group(3))
    else:
        out["title"] = clean_title(name)
    if len(parts) >= 2:
        album_dir = parts[-2]
        ym = PAT_YEAR.search(album_dir)
        out["album"] = clean_title(album_dir[: ym.start()] if ym else album_dir)
        if ym:
            out["year"] = int(ym.group(1))
    if len(parts) >= 3:
        out["artist"] = clean_title(parts[-3])
    return out


def is_episode_like(name: str) -> bool:
    return bool(PAT_SXXEXX.search(name) or PAT_NXNN.search(name))


def looks_like_sample(name: str, size: int | None) -> bool:
    low = name.lower()
    if "sample" in low and size and size < 300 * 1024 * 1024:
        return True
    return False


def season_folder_re(name: str) -> re.Match | None:
    """`Season 01`, `Temporada 3`, `3ª Temporada`, `S01`, `T1`, `Kim Possible S04`."""
    name = name.strip()
    for patron in (
        r"(?i)^\s*(\d{1,2})\s*[ªºa]?\s*(?:temporada|season|temp)\s*$",
        r"(?i)^(?:.*\s)?(?:season|temporada|temp)\s*[._-]?\s*(\d{1,2})\s*$",
        r"(?i)^(?:.*\s)?[st]\s*[._-]?\s*(\d{1,2})\s*$",
    ):
        m = re.match(patron, name)
        if m:
            return m
    return None


def is_season_folder(name: str) -> bool:
    return season_folder_re(name) is not None


def season_number(name: str) -> int | None:
    """Número de temporada si la carpeta es del tipo S01 / Temporada 3 / Kim Possible S04."""
    m = season_folder_re(name)
    return int(m.group(1)) if m else None


EXTRA_TAIL = re.compile(
    r"(?i)(?:^|[\s._\-\[\]()])(?:trailer|teaser|sample|featurette|promo|extras?)"
    r"[\s._-]?\d{0,2}\s*$")


EXTRA_WORD = re.compile(
    r"(?i)(?:^|[\(\[\-._ ])(?:extras?|cortos|featurettes?|bonus)(?:[\)\]\-._ ]|$)")
EXTRA_DIR = re.compile(r"(?i)^(?:extras?|cortos?|featurettes?|bonus|deleted scenes)$")


def is_extra_folder(name: str) -> bool:
    """Carpeta de extras/cortos: su contenido no es la película de la carpeta de al lado."""
    return bool(EXTRA_DIR.match(name.strip()))


def is_extra_file(name: str) -> bool:
    """Tráiler, teaser, sample o featurette: nunca es la película ni el episodio.

    Solo cuenta si aparece al final del nombre (`Peli (2020)-trailer.mkv`), para no
    descartar títulos legítimos como «Historias Corrientes - S04E28 - Trailer Trashed».
    """
    stem = re.sub(r"\.[a-z0-9]{2,4}$", "", name, flags=re.I).strip()
    if is_episode_like(stem):
        # En un episodio la palabra puede estar en el título («La muerte trabaja horas
        # extras», «Horas extra»): solo cuenta un sufijo pegado con guion o guion bajo.
        return bool(re.search(
            r"(?i)[\-_](?:trailer|teaser|sample|featurette|promo)[\s._-]?\d{0,2}$", stem))
    return bool(EXTRA_TAIL.search(stem)) or bool(EXTRA_WORD.search(stem))


def trailer_like(name: str) -> bool:
    low = name.lower()
    return any(k in low for k in ("trailer", "teaser", "featurette", "sample",
                                  "extras", "-deleted", "making of"))
