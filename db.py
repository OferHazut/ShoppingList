import sqlite3, os, shutil
from contextlib import contextmanager
from datetime import date
from pathlib import Path

BASE = Path(__file__).parent
DB = os.environ.get("DB_PATH", str(BASE / "grocery.db"))  # absolute: independent of cwd
BACKUP_DIR = BASE / "backups"
KEEP_BACKUPS = 14

SCHEMA = """
CREATE TABLE IF NOT EXISTS purchases (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    canonical TEXT NOT NULL,
    bought_at DATE NOT NULL,
    quantity INTEGER
);
CREATE INDEX IF NOT EXISTS idx_purchases_canonical ON purchases(canonical);
CREATE TABLE IF NOT EXISTS mapping (
    variant TEXT PRIMARY KEY,
    canonical TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS shopping_list (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    checked INTEGER DEFAULT 0,
    quantity INTEGER DEFAULT 1,
    added_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS hidden_items (
    canonical TEXT PRIMARY KEY,
    hidden_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS manual_intervals (
    canonical TEXT PRIMARY KEY,
    days REAL NOT NULL
);
"""

@contextmanager
def tx():
    """One connection per request: commit on success, rollback on error, always close."""
    conn = sqlite3.connect(DB, timeout=10)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    finally:
        conn.close()

def backup():
    """Once-a-day copy of the DB (SQLite online backup API), keeping the last KEEP_BACKUPS."""
    if not Path(DB).exists():
        return
    BACKUP_DIR.mkdir(exist_ok=True)
    dest = BACKUP_DIR / f"grocery-{date.today()}.db"
    if dest.exists():
        return
    src = sqlite3.connect(DB)
    dst = sqlite3.connect(dest)
    with dst:
        src.backup(dst)
    src.close(); dst.close()
    for old in sorted(BACKUP_DIR.glob("grocery-*.db"))[:-KEEP_BACKUPS]:
        old.unlink()

def init_db():
    backup()
    with tx() as conn:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.executescript(SCHEMA)
