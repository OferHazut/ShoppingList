from fastapi import FastAPI, HTTPException
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import HTMLResponse, FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from datetime import date, timedelta
from statistics import median
import db, seed_data, re
from pathlib import Path

app = FastAPI()
app.add_middleware(GZipMiddleware, minimum_size=500)

# --- startup ---

@app.on_event("startup")
def startup():
    db.init_db()
    seed()

def build_reverse_map():
    m = {}
    for canon, variants in seed_data.MAPPING.items():
        m[canon] = canon
        for v in variants:
            m[v] = canon
    return m

REVERSE_MAP = build_reverse_map()

def canonicalize(name: str) -> str:
    return REVERSE_MAP.get(name.strip(), name.strip())

def seed():
    conn = db.get_conn()
    c = conn.cursor()
    # seed mapping
    c.execute("SELECT COUNT(*) FROM mapping")
    if c.fetchone()[0] == 0:
        for canon, variants in seed_data.MAPPING.items():
            c.execute("INSERT OR IGNORE INTO mapping VALUES (?,?)", (canon, canon))
            for v in variants:
                c.execute("INSERT OR IGNORE INTO mapping VALUES (?,?)", (v, canon))
    # seed history
    c.execute("SELECT COUNT(*) FROM purchases")
    if c.fetchone()[0] == 0:
        months = {"Jan":1,"Feb":2,"Mar":3,"Apr":4,"May":5,"Jun":6,
                  "Jul":7,"Aug":8,"Sep":9,"Oct":10,"Nov":11,"Dec":12}
        for line in seed_data.RAW_HISTORY.strip().splitlines():
            line = line.strip()
            if not line:
                continue
            ci = line.rfind(",")
            if ci < 0:
                continue
            raw_name = line[:ci].strip()
            date_str = line[ci+1:].strip()
            m = re.match(r"(\d+)\s+(\w+)\s+(\d{4})", date_str)
            if not m:
                continue
            d = date(int(m.group(3)), months[m.group(2)], int(m.group(1)))
            canon = canonicalize(raw_name)
            c.execute("INSERT INTO purchases (canonical, bought_at) VALUES (?,?)", (canon, d))
    conn.commit()
    conn.close()

# --- helpers ---

def compute_interval(dates: list[date], quantities: list[int | None] = None) -> int | None:
    if len(dates) < 2:
        return None

    # If we have quantities, normalize: if quantity > 1, assume user bought for multiple periods
    if quantities and any(q and q > 1 for q in quantities):
        avg_qty = sum(q or 1 for q in quantities) / len(quantities)
        dates = sorted(dates)
        if len(dates) == 2:
            return round((dates[-1] - dates[0]).days / avg_qty)
        gaps = [(dates[i] - dates[i-1]).days / (quantities[i] or 1) for i in range(1, len(dates))]
        return round(median(gaps))

    dates = sorted(dates)
    if len(dates) == 2:
        return (dates[-1] - dates[0]).days
    gaps = [(dates[i] - dates[i-1]).days for i in range(1, len(dates))]
    return round(median(gaps))

def compute_days_per_unit(dates: list[date], quantities: list[int | None], window_days: int = 365) -> float | None:
    """Days a single unit lasts, derived from units bought in the last window_days."""
    today = date.today()
    cutoff = today - timedelta(days=window_days)
    units_in_window = sum((q or 1) for d, q in zip(dates, quantities) if d >= cutoff)
    if units_in_window > 0:
        return window_days / units_in_window
    interval = compute_interval(dates, quantities)
    return float(interval) if interval else None

def get_manual_intervals(conn) -> dict[str, float]:
    rows = conn.execute("SELECT canonical, days FROM manual_intervals").fetchall()
    return {r["canonical"]: r["days"] for r in rows}

# --- API ---

@app.get("/api/suggestions")
def get_suggestions():
    conn = db.get_conn()
    rows = conn.execute("SELECT canonical, bought_at FROM purchases ORDER BY bought_at").fetchall()
    from datetime import date as date_cls
    today = date_cls.today()
    products: dict[str, list[date_cls]] = {}
    for r in rows:
        products.setdefault(r["canonical"], []).append(date_cls.fromisoformat(r["bought_at"]))

    # Get hidden items and shopping list items to filter
    hidden_items = set(r["canonical"] for r in conn.execute("SELECT canonical FROM hidden_items").fetchall())
    shopping_list_items = set(r["name"] for r in conn.execute("SELECT name FROM shopping_list").fetchall())
    manual_intervals = get_manual_intervals(conn)

    result = []
    for name, dates in products.items():
        # Skip hidden items and items already in shopping list
        if name in hidden_items or name in shopping_list_items:
            continue
        # Get quantities for this product (fetch with dates to maintain pairing)
        qty_rows = conn.execute("SELECT quantity FROM purchases WHERE canonical = ? ORDER BY bought_at",
                           (name,)).fetchall()
        quantities = [r["quantity"] for r in qty_rows]
        days_per_unit = manual_intervals.get(name) or compute_days_per_unit(dates, quantities)
        last = max(dates)
        last_qty = (quantities[-1] or 1) if quantities else 1
        days_since = (today - last).days
        if days_per_unit:
            interval = round(days_per_unit * last_qty)
            ratio = days_since / interval
            if ratio >= 1.2:
                status = "overdue"
            elif ratio >= 0.8:
                status = "due_soon"
            else:
                status = "stocked"
        else:
            interval = None
            status = "unknown"
            ratio = days_since / 14
        result.append({
            "name": name,
            "days_since": days_since,
            "interval": interval,
            "count": len(dates),
            "status": status,
            "ratio": round(ratio, 2),
        })
    result.sort(key=lambda x: -x["ratio"])
    conn.close()
    return result

@app.get("/api/list")
def get_list():
    conn = db.get_conn()
    rows = conn.execute("SELECT id, name, checked, quantity FROM shopping_list ORDER BY added_at").fetchall()
    conn.close()
    return [dict(r) for r in rows]

class ListItem(BaseModel):
    name: str

@app.post("/api/list")
def add_to_list(item: ListItem):
    conn = db.get_conn()
    conn.execute("INSERT INTO shopping_list (name) VALUES (?)", (item.name,))
    conn.commit()
    conn.close()
    return {"ok": True}

@app.patch("/api/list/{item_id}")
def toggle_item(item_id: int):
    conn = db.get_conn()
    conn.execute("UPDATE shopping_list SET checked = 1 - checked WHERE id = ?", (item_id,))
    conn.commit()
    conn.close()
    return {"ok": True}

class QtyUpdate(BaseModel):
    quantity: int

@app.patch("/api/list/{item_id}/qty")
def update_qty(item_id: int, update: QtyUpdate):
    if update.quantity < 1:
        update.quantity = 1
    conn = db.get_conn()
    conn.execute("UPDATE shopping_list SET quantity = ? WHERE id = ?", (update.quantity, item_id))
    conn.commit()
    conn.close()
    return {"ok": True}

@app.delete("/api/list/{item_id}")
def delete_item(item_id: int):
    conn = db.get_conn()
    conn.execute("DELETE FROM shopping_list WHERE id = ?", (item_id,))
    conn.commit()
    conn.close()
    return {"ok": True}

class BoughtItem(BaseModel):
    name: str
    quantity: int = 1
    bought_at: date = None

class BoughtPayload(BaseModel):
    items: list[BoughtItem]

@app.post("/api/bought")
def mark_bought(payload: BoughtPayload):
    from datetime import date as date_cls
    today = date_cls.today()
    conn = db.get_conn()
    for item in payload.items:
        canon = canonicalize(item.name)
        bought_at = item.bought_at or today
        conn.execute("INSERT INTO purchases (canonical, bought_at, quantity) VALUES (?,?,?)",
                     (canon, bought_at, item.quantity))
        conn.execute("DELETE FROM shopping_list WHERE name = ?", (item.name,))
    conn.commit()
    conn.close()
    return {"ok": True}

class PurchaseEntry(BaseModel):
    canonical: str
    bought_at: date

@app.post("/api/purchases")
def add_purchase(entry: PurchaseEntry):
    conn = db.get_conn()
    conn.execute("INSERT INTO purchases (canonical, bought_at) VALUES (?,?)",
                 (canonicalize(entry.canonical), entry.bought_at))
    conn.commit()
    conn.close()
    return {"ok": True}

@app.get("/api/history")
def get_history():
    conn = db.get_conn()
    rows = conn.execute(
        "SELECT id, canonical, bought_at, quantity FROM purchases ORDER BY bought_at DESC"
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]

@app.get("/api/history/{item_id}/delete")
def delete_history(item_id: int):
    conn = db.get_conn()
    conn.execute("DELETE FROM purchases WHERE id = ?", (item_id,))
    conn.commit()
    conn.close()
    return {"ok": True}

class QtyUpdate(BaseModel):
    quantity: int

@app.post("/api/history/{item_id}/qty")
def update_history_qty(item_id: int, update: QtyUpdate):
    conn = db.get_conn()
    conn.execute("UPDATE purchases SET quantity = ? WHERE id = ?", (update.quantity, item_id))
    conn.commit()
    conn.close()
    return {"ok": True}

@app.get("/api/mapping")
def get_mapping():
    conn = db.get_conn()
    rows = conn.execute("SELECT DISTINCT canonical FROM mapping ORDER BY canonical").fetchall()
    result = []
    for r in rows:
        canonical = r["canonical"]
        variants = [v["variant"] for v in conn.execute(
            "SELECT variant FROM mapping WHERE canonical = ?", (canonical,)
        ).fetchall()]
        result.append({"canonical": canonical, "variants": variants})
    conn.close()
    return result

class MappingUpdate(BaseModel):
    canonical: str
    variant: str

@app.post("/api/mapping")
def add_variant(update: MappingUpdate):
    conn = db.get_conn()
    conn.execute("INSERT OR IGNORE INTO mapping VALUES (?,?)", (update.variant, update.canonical))
    conn.commit()
    conn.close()
    return {"ok": True}

class RenameMapping(BaseModel):
    old_key: str
    new_key: str

@app.post("/api/mapping/rename")
def rename_mapping(update: RenameMapping):
    conn = db.get_conn()
    # Update mapping table
    conn.execute("UPDATE mapping SET canonical = ? WHERE canonical = ?",
                 (update.new_key, update.old_key))
    # Update purchases table
    conn.execute("UPDATE purchases SET canonical = ? WHERE canonical = ?",
                 (update.new_key, update.old_key))
    conn.commit()
    conn.close()
    return {"ok": True}

class DeleteVariant(BaseModel):
    canonical: str
    variant: str

@app.post("/api/mapping/delete-variant")
def delete_variant(update: DeleteVariant):
    conn = db.get_conn()
    conn.execute("DELETE FROM mapping WHERE variant = ? AND canonical = ?",
                 (update.variant, update.canonical))
    conn.commit()
    conn.close()
    return {"ok": True}

@app.get("/api/hidden-items")
def get_hidden_items():
    conn = db.get_conn()
    rows = conn.execute("SELECT canonical FROM hidden_items ORDER BY hidden_at DESC").fetchall()
    conn.close()
    return [r["canonical"] for r in rows]

class HideItem(BaseModel):
    canonical: str

@app.post("/api/hidden-items")
def hide_item(item: HideItem):
    conn = db.get_conn()
    conn.execute("INSERT OR IGNORE INTO hidden_items (canonical) VALUES (?)", (item.canonical,))
    conn.commit()
    conn.close()
    return {"ok": True}

@app.delete("/api/hidden-items/{canonical}")
def unhide_item(canonical: str):
    conn = db.get_conn()
    conn.execute("DELETE FROM hidden_items WHERE canonical = ?", (canonical,))
    conn.commit()
    conn.close()
    return {"ok": True}

@app.get("/api/item-info/{canonical}")
def get_item_info(canonical: str, days: int = 365):
    conn = db.get_conn()
    rows = conn.execute(
        "SELECT bought_at, quantity FROM purchases WHERE canonical = ? ORDER BY bought_at", (canonical,)
    ).fetchall()
    dates = [date.fromisoformat(r["bought_at"]) for r in rows]
    quantities = [r["quantity"] for r in rows]

    today = date.today()
    cutoff = today - timedelta(days=days)
    units_in_period = sum((q or 1) for d, q in zip(dates, quantities) if d >= cutoff)
    days_per_unit = round(days / units_in_period, 1) if units_in_period > 0 else None

    gaps = [(dates[i] - dates[i-1]).days for i in range(1, len(dates))] if len(dates) >= 2 else []

    manual_row = conn.execute(
        "SELECT days FROM manual_intervals WHERE canonical = ?", (canonical,)
    ).fetchone()
    conn.close()

    return {
        "canonical": canonical,
        "period_days": days,
        "units_in_period": units_in_period,
        "days_per_unit": days_per_unit,
        "gaps_min": min(gaps) if gaps else None,
        "gaps_median": round(median(gaps)) if gaps else None,
        "gaps_max": max(gaps) if gaps else None,
        "manual_interval": manual_row["days"] if manual_row else None,
        "last_quantity": (quantities[-1] or 1) if quantities else 1,
        "total_purchases": len(dates),
    }

class ManualInterval(BaseModel):
    canonical: str
    days: float

@app.post("/api/manual-interval")
def set_manual_interval(payload: ManualInterval):
    conn = db.get_conn()
    conn.execute(
        "INSERT INTO manual_intervals (canonical, days) VALUES (?,?) "
        "ON CONFLICT(canonical) DO UPDATE SET days = excluded.days",
        (payload.canonical, payload.days),
    )
    conn.commit()
    conn.close()
    return {"ok": True}

@app.delete("/api/manual-interval/{canonical}")
def clear_manual_interval(canonical: str):
    conn = db.get_conn()
    conn.execute("DELETE FROM manual_intervals WHERE canonical = ?", (canonical,))
    conn.commit()
    conn.close()
    return {"ok": True}

@app.get("/api/search")
def search(q: str = ""):
    if not q or len(q) < 1:
        return []
    q_lower = q.strip().lower()
    # Search in mapping table (canonical names from database)
    conn = db.get_conn()
    rows = conn.execute("SELECT DISTINCT canonical FROM mapping ORDER BY canonical").fetchall()
    conn.close()
    results = [r["canonical"] for r in rows if q_lower in r["canonical"].lower()]
    return sorted(results)[:10]

@app.get("/icon.png")
def serve_icon():
    return FileResponse(
        "shopping-cart.png", media_type="image/png",
        headers={"Cache-Control": "public, max-age=31536000, immutable"},
    )

@app.get("/sw.js")
def serve_sw():
    return FileResponse(
        "sw.js", media_type="application/javascript",
        headers={"Cache-Control": "no-cache"},
    )

@app.get("/", response_class=HTMLResponse)
def serve_index():
    return Path("index.html").read_text(encoding="utf-8")
