"""Copias de seguridad de la base de datos y exportar/importar configuración."""
from __future__ import annotations

import json
import sqlite3
import time

from . import config

DIR = config.DATA_DIR / "backups"
KEEP = 8


def crear() -> dict:
    """Copia la BD con la API de SQLite (segura con WAL) y rota las antiguas."""
    DIR.mkdir(parents=True, exist_ok=True)
    nombre = "mediascraper-%s.db" % time.strftime("%Y%m%d-%H%M%S")
    destino = DIR / nombre
    origen = sqlite3.connect(config.DB_PATH)
    copia = sqlite3.connect(destino)
    try:
        origen.backup(copia)
    finally:
        copia.close()
        origen.close()
    archivos = sorted(DIR.glob("mediascraper-*.db"))
    for viejo in archivos[:-KEEP]:
        try:
            viejo.unlink()
        except OSError:
            pass
    config.set_setting("last_backup", str(time.time()))
    return {"ok": True, "nombre": nombre, "bytes": destino.stat().st_size,
            "copias": listar()}


def listar() -> list[dict]:
    if not DIR.exists():
        return []
    salida = []
    for p in sorted(DIR.glob("mediascraper-*.db"), reverse=True):
        try:
            st = p.stat()
        except OSError:
            continue
        salida.append({"nombre": p.name, "bytes": st.st_size, "ts": st.st_mtime})
    return salida


def ruta(nombre: str) -> str | None:
    """Ruta segura de una copia por nombre (sin permitir rutas)."""
    if "/" in nombre or "\\" in nombre or not nombre.startswith("mediascraper-") \
            or not nombre.endswith(".db"):
        return None
    p = DIR / nombre
    return str(p) if p.exists() else None


def exportar_config() -> dict:
    """Toda la configuración en un JSON: ajustes, bibliotecas, Radarr/Sonarr y servidores."""
    from . import arr, servers
    with config.connect() as conn:
        ajustes = {r["key"]: r["value"] for r in conn.execute("SELECT key, value FROM settings")}
        bibliotecas = [dict(r) for r in conn.execute("SELECT * FROM libraries")]
    return {
        "formato": "mediascraper-config",
        "version": config.version(),
        "exportado": time.time(),
        "settings": ajustes,
        "libraries": bibliotecas,
        "arr_instances": arr.load(mask=False),
        "servers": servers.load(),
    }


def importar_config(datos: dict) -> dict:
    """Aplica un export. Devuelve cuántos elementos de cada tipo ha escrito."""
    from . import arr, servers
    if not isinstance(datos, dict) or datos.get("formato") != "mediascraper-config":
        return {"ok": False, "detalle": "el fichero no es una configuración de MediaScraper"}
    escritos = {"ajustes": 0, "bibliotecas": 0, "arr": 0, "servidores": 0}
    with config.connect(busy=5000) as conn:
        for k, v in (datos.get("settings") or {}).items():
            conn.execute("INSERT INTO settings(key, value) VALUES (?,?) "
                         "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (k, str(v)))
            escritos["ajustes"] += 1
        for lib in datos.get("libraries") or []:
            if not lib.get("path"):
                continue
            columnas = [c for c in ("id", "path", "kind", "label", "audience",
                                    "restructure", "enabled") if c in lib]
            conn.execute(
                f"INSERT OR REPLACE INTO libraries({','.join(columnas)}) "
                f"VALUES ({','.join('?' * len(columnas))})",
                [lib[c] for c in columnas])
            escritos["bibliotecas"] += 1
        conn.commit()
    if datos.get("arr_instances"):
        arr.save(datos["arr_instances"])
        escritos["arr"] = len(datos["arr_instances"])
    if datos.get("servers"):
        servers.save(datos["servers"])
        escritos["servidores"] = len(datos["servers"])
    return {"ok": True, "escritos": escritos}
