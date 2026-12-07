"""Configuración y estado persistente de Mediascraper."""
from __future__ import annotations

import json
import os
import pathlib
import sqlite3
import threading
import time

DATA_DIR = pathlib.Path(os.getenv("MC_DATA", "/data"))
DATA_DIR.mkdir(parents=True, exist_ok=True)
DB_PATH = DATA_DIR / "mediascraper.db"
_OLD_DB = DATA_DIR / "mediacurator.db"
JOURNAL = DATA_DIR / "journal.jsonl"
if _OLD_DB.exists() and not DB_PATH.exists():
    import shutil as _sh
    _sh.copy2(_OLD_DB, DB_PATH)

def version() -> str:
    """Versión de la imagen; la inyecta el build, con el fichero como respaldo."""
    valor = os.getenv("APP_VERSION", "").strip().lstrip("v")
    if valor and valor != "dev":
        return valor
    try:
        return (pathlib.Path(__file__).resolve().parent.parent / "VERSION").read_text().strip()
    except OSError:
        return valor or "dev"


LANG = os.getenv("MC_LANG", "es-ES")
FALLBACK_LANG = os.getenv("MC_FALLBACK_LANG", "en-US")
SCAN_INTERVAL = int(os.getenv("MC_SCAN_INTERVAL", "1800"))  # segundos
DEFAULT_MODE = os.getenv("MC_MODE", "apply")  # el renombrado solo se ejecuta desde /api/apply
REVIEW_DIRNAME = "_revisar"

VIDEO_EXT = {
    ".mkv", ".mp4", ".avi", ".m4v", ".mov", ".ts", ".m2ts", ".mpg", ".mpeg",
    ".wmv", ".flv", ".webm", ".iso", ".vob", ".divx", ".ogm",
}
AUDIO_EXT = {
    ".flac", ".mp3", ".m4a", ".aac", ".ogg", ".opus", ".wav", ".ape", ".wma",
    ".dsf", ".aiff", ".alac",
}
SKIP_DIRS = {"@eaDir", "#recycle", "$RECYCLE.BIN", "System Volume Information",
             "lost+found", ".Trash", "@tmp", "extrathumbs", ".deletedByTMM"}
SKIP_EXT = {".nfo", ".jpg", ".jpeg", ".png", ".srt", ".sub", ".idx", ".ass",
            ".ssa", ".vtt", ".txt", ".xml", ".tbn", ".db", ".json", ".part",
            ".!qB", ".tmp", ".url", ".sfv", ".md5"}

# Bibliotecas por defecto: se siembran la primera vez y luego manda la BD.
# Se siembran la primera vez; después manda la base de datos.
# Cada instalación añade sus rutas desde Ajustes → Bibliotecas.
DEFAULT_LIBRARIES: list[dict] = []

_lock = threading.RLock()


def connect(busy: int = 30000) -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, timeout=busy / 1000, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute(f"PRAGMA busy_timeout={int(busy)}")
    return conn


SCHEMA = """
CREATE TABLE IF NOT EXISTS libraries (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    path TEXT UNIQUE NOT NULL,
    kind TEXT NOT NULL,
    label TEXT,
    audience TEXT NOT NULL DEFAULT 'adult',
    restructure INTEGER NOT NULL DEFAULT 1,
    enabled INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS files (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    root_id INTEGER NOT NULL,
    path TEXT UNIQUE NOT NULL,
    name TEXT NOT NULL,
    size INTEGER,
    mtime REAL,
    kind TEXT,
    status TEXT NOT NULL DEFAULT 'new',
    title TEXT,
    year INTEGER,
    season INTEGER,
    episode INTEGER,
    episode_title TEXT,
    media_key TEXT,
    provider TEXT,
    confidence REAL DEFAULT 0,
    payload TEXT,
    target TEXT,
    note TEXT,
    people TEXT,
    genres TEXT,
    first_seen REAL,
    last_seen REAL,
    updated REAL
);
CREATE INDEX IF NOT EXISTS idx_files_status ON files(status);
CREATE INDEX IF NOT EXISTS idx_files_root ON files(root_id);
CREATE TABLE IF NOT EXISTS ops (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts REAL NOT NULL,
    action TEXT NOT NULL,
    src TEXT,
    dst TEXT,
    status TEXT,
    detail TEXT,
    undone INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    started REAL, finished REAL, mode TEXT,
    scanned INTEGER DEFAULT 0, matched INTEGER DEFAULT 0,
    planned INTEGER DEFAULT 0, applied INTEGER DEFAULT 0,
    errors INTEGER DEFAULT 0, log TEXT
);
CREATE TABLE IF NOT EXISTS dup_ignored (
    key TEXT PRIMARY KEY, titulo TEXT, ts REAL
);
CREATE TABLE IF NOT EXISTS folder_art (
    path TEXT PRIMARY KEY, poster TEXT, fanart TEXT, ts REAL
);
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS ignored_titles (
    key TEXT PRIMARY KEY,
    title TEXT,
    kind TEXT,
    media_key TEXT,
    ts REAL
);
CREATE TABLE IF NOT EXISTS details_cache (
    key TEXT PRIMARY KEY, value TEXT, ts REAL
);
CREATE TABLE IF NOT EXISTS match_cache (
    key TEXT PRIMARY KEY, value TEXT, provider TEXT, ts REAL
);
"""


def init_db() -> None:
    with _lock, connect() as conn:
        conn.executescript(SCHEMA)
        cols = {r["name"] for r in conn.execute("PRAGMA table_info(libraries)")}
        if "audience" not in cols:
            conn.execute("ALTER TABLE libraries ADD COLUMN audience TEXT NOT NULL DEFAULT 'adult'")
        if "first_seen" not in {r["name"] for r in conn.execute("PRAGMA table_info(files)")}:
            conn.execute("ALTER TABLE files ADD COLUMN first_seen REAL")
            conn.execute("UPDATE files SET first_seen = COALESCE(last_seen, updated)")
        for columna in ("people", "genres"):
            if columna not in {r["name"] for r in conn.execute("PRAGMA table_info(files)")}:
                conn.execute(f"ALTER TABLE files ADD COLUMN {columna} TEXT")
        if "restructure" not in cols:
            conn.execute("ALTER TABLE libraries ADD COLUMN restructure INTEGER NOT NULL DEFAULT 1")
        for lib in DEFAULT_LIBRARIES:
            if lib.get("restructure") == 0:
                conn.execute("UPDATE libraries SET restructure=0 WHERE path=?", (lib["path"],))
        conn.execute("UPDATE libraries SET kind='series' WHERE kind='anime'")
        for lib in DEFAULT_LIBRARIES:
            conn.execute(
                "INSERT OR IGNORE INTO libraries(path, kind, label) VALUES (?,?,?)",
                (lib["path"], lib["kind"], lib["label"]),
            )
        _migrar_claves(conn)


def get_setting(key: str, default: str = "") -> str:
    with connect(busy=1500) as conn:
        row = conn.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    return row["value"] if row else default


def set_setting(key: str, value: str) -> None:
    with _lock, connect() as conn:
        conn.execute(
            "INSERT INTO settings(key, value) VALUES (?,?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, value),
        )


def get_mode() -> str:
    mode = get_setting("mode", DEFAULT_MODE)
    return mode if mode in ("dry-run", "apply") else "dry-run"


def get_key(name: str, env: str | None = None) -> str:
    """Prioridad: BD (UI) → variable de entorno."""
    val = get_setting(f"key.{name}")
    if val:
        return val.strip()
    return os.getenv(env or f"MC_{name.upper()}_KEY", "").strip()


def libraries(audience: str | None = None) -> list[dict]:
    with connect(busy=1500) as conn:
        rows = conn.execute(
            "SELECT * FROM libraries WHERE enabled=1 ORDER BY path"
        ).fetchall()
    libs = [dict(r) for r in rows]
    if audience:
        libs = [l for l in libs if l.get("audience") == audience]
    return libs


def library_ids_for_audience(audience: str) -> list[int]:
    return [l["id"] for l in libraries(audience)]


def library_ids(kind: str = "", audience: str = "") -> list[int]:
    """Ids de las bibliotecas que cumplen tipo y/o audiencia.

    Si no se pide un tipo concreto y la música está desactivada, se excluye.
    """
    libs = libraries(audience)
    if kind:
        libs = [l for l in libs if l["kind"] == kind]
    elif get_setting("music_enabled", "1") != "1":
        libs = [l for l in libs if l["kind"] != "music"]
    return [l["id"] for l in libs]


def journal(op: dict) -> None:
    op = {"ts": time.time(), **op}
    with open(JOURNAL, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(op, ensure_ascii=False) + "\n")


def _migrar_claves(conn) -> None:
    """Reescribe `media_key` con la forma canónica (una sola vez).

    Antes la clave incluía todos los identificadores, así que un mismo título
    identificado por dos caminos distintos acababa en dos fichas separadas.
    """
    fila_flag = conn.execute("SELECT value FROM settings WHERE key='media_key_v3'").fetchone()
    if fila_flag and fila_flag[0] == "1":
        return
    import json
    from .providers import canonical_key
    cambios = 0
    filas = conn.execute(
        "SELECT id, kind, payload FROM files WHERE payload IS NOT NULL AND kind != 'music'"
    ).fetchall()
    for fila in filas:
        try:
            datos = json.loads(fila["payload"] or "{}")
        except ValueError:
            continue
        tipo = datos.get("kind") or "movie"
        clave = canonical_key(tipo, datos.get("ids") or {})
        if clave:
            conn.execute("UPDATE files SET media_key=? WHERE id=?", (clave, fila["id"]))
            cambios += 1
    # La papelera y las carpetas de sistema del NAS no son biblioteca
    for patron in ("%/#recycle/%", "%/@eaDir/%", "%/.@__thumb/%", "%/$RECYCLE.BIN/%"):
        conn.execute("UPDATE files SET status='ignored', note='papelera del NAS'"
                     " WHERE path LIKE ? AND status != 'ignored'", (patron,))
    conn.execute("INSERT INTO settings(key, value) VALUES ('media_key_v3','1')"
                 " ON CONFLICT(key) DO UPDATE SET value='1'")
    conn.commit()
    print(f"[migración] claves de identidad normalizadas: {cambios}", flush=True)
