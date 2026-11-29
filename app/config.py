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
DEFAULT_LIBRARIES = [
    {"path": "/mnt/media/PELIS", "kind": "movie", "label": "NAS1 · PELIS"},
    {"path": "/mnt/media/PELICULAS", "kind": "movie", "label": "NAS1 · PELICULAS"},
    {"path": "/mnt/media/Cortos", "kind": "movie", "label": "NAS1 · Cortos"},
    {"path": "/mnt/media/SERIESTV", "kind": "series", "label": "NAS1 · SERIESTV"},
    {"path": "/mnt/media/SERIESTV2", "kind": "series", "label": "NAS1 · SERIESTV2"},
    {"path": "/mnt/media/DIBUJOS", "kind": "anime", "label": "NAS1 · DIBUJOS"},
    {"path": "/mnt/media5/SERIESTV", "kind": "series", "label": "NAS2 · SERIESTV"},
    {"path": "/mnt/media2/SERIESTV", "kind": "series", "label": "Elements · SERIESTV"},
    {"path": "/mnt/media3/SERIES", "kind": "series", "label": "Seagate · SERIES"},
    {"path": "/mnt/media3/DIBUJOS", "kind": "anime", "label": "Seagate · DIBUJOS"},
    {"path": "/mnt/media4/SERIES", "kind": "series", "label": "Toshiba · SERIES"},
]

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
        if "restructure" not in cols:
            conn.execute("ALTER TABLE libraries ADD COLUMN restructure INTEGER NOT NULL DEFAULT 1")
        # SUS carpetas curadas (PELIS / DIBUJOS) no se reestructuran por defecto.
        conn.execute("UPDATE libraries SET restructure=0 WHERE upper(substr(path, -5))='PELIS'"
                     " OR upper(substr(path, -7))='DIBUJOS'")
        conn.execute("UPDATE libraries SET kind='series' WHERE kind='anime'")
        # Infantil por defecto: PELIS y DIBUJOS (criterio de Carlos).
        for lib in DEFAULT_LIBRARIES:
            if lib["path"].rstrip("/").split("/")[-1].upper() in ("PELIS", "DIBUJOS"):
                conn.execute("UPDATE libraries SET audience='kids' WHERE path=? AND audience='adult'",
                             (lib["path"],))
        for lib in DEFAULT_LIBRARIES:
            conn.execute(
                "INSERT OR IGNORE INTO libraries(path, kind, label) VALUES (?,?,?)",
                (lib["path"], lib["kind"], lib["label"]),
            )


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


def journal(op: dict) -> None:
    op = {"ts": time.time(), **op}
    with open(JOURNAL, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(op, ensure_ascii=False) + "\n")
