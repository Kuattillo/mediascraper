"""Descarga del tráiler oficial como fichero local (Plex y Jellyfin lo detectan)."""
from __future__ import annotations

import glob
import os

from . import config
from .providers import Providers


def _yt_dlp():
    try:
        import yt_dlp  # noqa: PLC0415
        return yt_dlp
    except ImportError:
        return None


def download_trailer(payload: dict, folder: str, prov: Providers | None = None,
                     stem: str | None = None, force: bool = False) -> str | None:
    """Guarda `<nombre>-trailer.mp4` junto al título, si TMDB tiene tráiler en YouTube."""
    if config.get_setting("trailers", "0") != "1":
        return None
    ids = payload.get("ids") or {}
    tmdb_id = ids.get("tmdb")
    if not tmdb_id:
        return None
    existentes = glob.glob(os.path.join(folder, "*-trailer.*"))
    if existentes and not force:
        return os.path.basename(existentes[0])

    prov = prov or Providers()
    keys = prov.trailer_keys(str(tmdb_id), payload.get("kind") or "movie", 6)
    if not keys:
        return None
    yt = _yt_dlp()
    if yt is None:
        return None

    base = stem or payload.get("title") or "trailer"
    base = "".join(c for c in base if c not in '<>:"/\\|?*')[:120]
    destino = os.path.join(folder, f"{base}-trailer.mp4")
    opciones = {
        "outtmpl": destino,
        "format": "bestvideo[height<=1080][ext=mp4]+bestaudio[ext=m4a]/best[ext=mp4]/best",
        "merge_output_format": "mp4",
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "retries": 2,
    }
    cookies = config.get_setting("ytdlp_cookies", "")
    if cookies and os.path.exists(cookies):
        opciones["cookiefile"] = cookies
    for key in keys:
        try:
            with yt.YoutubeDL(opciones) as ydl:
                ydl.download([f"https://www.youtube.com/watch?v={key}"])
        except Exception:  # noqa: BLE001
            if os.path.exists(destino):      # descarga parcial: se descarta
                try:
                    os.remove(destino)
                except OSError:
                    pass
            continue
        if os.path.exists(destino) and os.path.getsize(destino) > 100_000:
            config.journal({"action": "trailer", "src": key, "dst": destino})
            return os.path.basename(destino)
    return None
