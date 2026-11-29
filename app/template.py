"""Plantillas de renombrado: extracción de datos del release y renderizado."""
from __future__ import annotations

import re

TOKENS = {
    "title": "Título oficial",
    "original_title": "Título original",
    "year": "Año",
    "season": "Temporada",
    "episode": "Episodio",
    "episode_title": "Título del episodio",
    "resolution": "Resolución (1080p, 2160p…)",
    "source": "Fuente (WEB-DL, BDRip, BluRay…)",
    "vcodec": "Códec de vídeo (x264, x265, AV1…)",
    "acodec": "Códec de audio (AC3, DTS, AAC…)",
    "audio": "Canales (5.1, 2.0…)",
    "lang": "Idioma (Castellano, Latino, VOSE, Dual…)",
    "group": "Grupo del ripeo",
    "quality": "Etiqueta de calidad completa",
    "ext": "Extensión del fichero",
    "tmdb": "ID de TMDB",
    "imdb": "ID de IMDb",
    "tvdb": "ID de TVDB",
}

DEFAULT_MOVIE = "{title} ({year})"
DEFAULT_EPISODE = "{title} - S{season:02}E{episode:02} - {episode_title}"

_RE_RES = r"(2160p|1080p|1080i|720p|576p|480p|4k|uhd)"
_RE_SRC = r"(bdremux|remux|bluray|blu-ray|bdrip|brrip|web-dl|webdl|webrip|hdtv|dvdrip|hdcam|hdrip|microhd)"
_RE_VCODEC = r"(x265|x264|h\.?265|h\.?264|hevc|avc|av1|xvid|divx|mpeg2)"
_RE_ACODEC = r"(dts[- ]?hd|truehd|eac3|e-?ac-?3|ac-?3|ddp|dd\+|dd5|aac|mp3|flac|opus|atmos|dts)"
_RE_LANG = r"(castellano|latino|español|spanish|english|ingles|vose|vosi|dual|multi|vo)"

PATTERNS = {
    "resolution": re.compile(_RE_RES, re.I),
    "source": re.compile(_RE_SRC, re.I),
    "vcodec": re.compile(_RE_VCODEC, re.I),
    "acodec": re.compile(_RE_ACODEC, re.I),
    "audio": re.compile(r"\b([257]\.1|2\.0|1\.0)\b"),
    "lang": re.compile(_RE_LANG, re.I),
}
GROUP_RE = re.compile(r"-([A-Za-z0-9]{2,20})(?:\.[a-z0-9]{2,4})?$")


def _norm(key: str, value: str) -> str:
    v = value.strip(" .-_[]()")
    if key == "resolution":
        v = v.lower().replace("4k", "2160p").replace("uhd", "2160p")
    elif key in ("source", "vcodec", "acodec"):
        v = v.upper().replace("H.264", "x264").replace("H.265", "x265")
        v = re.sub(r"^X(\d)", r"x\1", v)
        v = v.replace("WEB-DL", "WEB-DL").replace("WEBDL", "WEB-DL").replace("BLU-RAY", "BluRay")
        if v in ("BDREMUX", "REMUX"):
            v = "Remux"
        elif v in ("BLURAY", "BDRIP", "BRRIP"):
            v = v.capitalize()
    elif key == "audio":
        v = v.replace(".", ".")
    elif key == "lang":
        v = v.capitalize()
        if v.lower() in ("vose", "vosi", "vo"):
            v = "VOSE"
    return v


def release_info(name: str) -> dict:
    """Lo que se puede leer del nombre del fichero original."""
    stem = re.sub(r"\.[a-z0-9]{2,4}$", "", name, flags=re.I)
    out: dict[str, str] = {}
    for key, pat in PATTERNS.items():
        m = pat.search(stem)
        if m:
            out[key] = _norm(key, m.group(1))
    g = GROUP_RE.search(stem)
    if g and not any(x in g.group(1).lower() for x in ("1080p", "720p", "2160p")):
        out["group"] = g.group(1)
    bits = [out.get(k) for k in ("source", "resolution", "vcodec", "acodec")]
    out["quality"] = "-".join(b for b in bits if b)
    return out


def build_context(row, payload: dict, name: str) -> dict:
    """Contexto para la plantilla: metadatos oficiales + datos del release."""
    info = release_info(name)
    ids = payload.get("ids") or {}
    ctx = {
        "title": payload.get("title") or row["title"] or "",
        "original_title": payload.get("original_title") or payload.get("title") or "",
        "year": payload.get("year") or row["year"] or "",
        "season": row["season"] if row["season"] is not None else "",
        "episode": row["episode"] if row["episode"] is not None else "",
        "episode_title": payload.get("episode_title") or "",
        "ext": (name.rsplit(".", 1)[-1] if "." in name else "").lower(),
        "tmdb": ids.get("tmdb", ""),
        "imdb": ids.get("imdb", ""),
        "tvdb": ids.get("tvdb", ""),
    }
    ctx.update({k: info.get(k, "") for k in
                ("resolution", "source", "vcodec", "acodec", "audio", "lang", "group", "quality")})
    return ctx


PLACEHOLDER = re.compile(r"\{(\w+)(?::([^}]+))?\}")


def _fmt(value, spec: str | None) -> str:
    if value is None or value == "":
        return ""
    if spec and isinstance(value, int):
        try:
            return format(value, spec)
        except ValueError:
            return str(value)
    return str(value)


SEP_RE = re.compile(r"[\-–—|,;:]+$")


def render(template: str, ctx: dict) -> str:
    """Sustituye tokens y elimina los separadores que quedan huérfanos."""
    out = ""
    pos = 0
    pending_sep_cleanup = False
    for m in PLACEHOLDER.finditer(template or ""):
        literal = template[pos:m.start()]
        if pending_sep_cleanup:
            literal = re.sub(r"^[\s\-–—|,;:]+", "", literal)
            pending_sep_cleanup = False
        out += literal
        value = _fmt(ctx.get(m.group(1), ""), m.group(2))
        if value:
            out += value
        else:
            out = SEP_RE.sub("", out)
            pending_sep_cleanup = True
        pos = m.end()
    tail = template[pos:]
    if pending_sep_cleanup:
        tail = re.sub(r"^[\s\-–—|,;:]+", "", tail)
    out += tail

    for _ in range(3):
        out = re.sub(r"[([{]\s*[)\]}]", "", out)
        out = re.sub(r"\s*[-–—|]\s*[-–—|]\s*", " - ", out)
        out = re.sub(r"\s{2,}", " ", out)
    out = out.strip(" .-_")
    out = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", out)
    return out.strip(" .-_")[:180] or "Sin titulo"


def sanitize_path_part(text: str) -> str:
    return re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", text).strip(" .-_")[:150]
