import sqlite3, os

DB = os.environ.get("DB_PATH", "grocery.db")

def get_conn():
    conn = sqlite3.connect(DB)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    conn = get_conn()
    c = conn.cursor()
    c.executescript("""
        CREATE TABLE IF NOT EXISTS purchases (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            canonical TEXT NOT NULL,
            bought_at DATE NOT NULL,
            quantity INTEGER
        );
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
    """)
    conn.commit()
    conn.close()