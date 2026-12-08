"""First-run seeding only: runs against empty tables, never touches existing data."""
import re
from datetime import date
import db, seed_data

MONTHS = {m: i for i, m in enumerate("Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split(), 1)}

def canonicalize(conn, name: str) -> str:
    name = name.strip()
    row = conn.execute("SELECT canonical FROM mapping WHERE variant = ?", (name,)).fetchone()
    return row["canonical"] if row else name

def seed():
    with db.tx() as conn:
        if conn.execute("SELECT COUNT(*) FROM mapping").fetchone()[0] == 0:
            for canon, variants in seed_data.MAPPING.items():
                for v in {canon, *variants}:
                    conn.execute("INSERT OR IGNORE INTO mapping VALUES (?,?)", (v, canon))
        if conn.execute("SELECT COUNT(*) FROM purchases").fetchone()[0] == 0:
            for line in seed_data.RAW_HISTORY.strip().splitlines():
                name, _, date_str = line.strip().rpartition(",")
                m = re.match(r"(\d+)\s+(\w+)\s+(\d{4})", date_str.strip())
                if not name or not m:
                    continue
                d = date(int(m[3]), MONTHS[m[2]], int(m[1]))
                conn.execute("INSERT INTO purchases (canonical, bought_at) VALUES (?,?)",
                             (canonicalize(conn, name), d))
