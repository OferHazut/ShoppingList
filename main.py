from contextlib import asynccontextmanager
from datetime import date, timedelta
from statistics import median
from fastapi import FastAPI
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import HTMLResponse, FileResponse
from pydantic import BaseModel, Field
from pathlib import Path
import db, logic
from seed import seed, canonicalize

BASE = Path(__file__).parent

@asynccontextmanager
async def lifespan(app):
    db.init_db()
    seed()
    yield

app = FastAPI(lifespan=lifespan)
app.add_middleware(GZipMiddleware, minimum_size=500)

OK = {"ok": True}

# --- suggestions ---

@app.get("/api/suggestions")
def get_suggestions():
    today = date.today()
    with db.tx() as conn:
        rows = conn.execute("SELECT canonical, bought_at, quantity FROM purchases ORDER BY bought_at").fetchall()
        skip = {r[0] for r in conn.execute("SELECT canonical FROM hidden_items")}
        skip |= {r[0] for r in conn.execute("SELECT name FROM shopping_list")}
        manual = {r["canonical"]: r["days"] for r in conn.execute("SELECT canonical, days FROM manual_intervals")}

    products: dict[str, list] = {}
    for r in rows:
        products.setdefault(r["canonical"], []).append((date.fromisoformat(r["bought_at"]), r["quantity"]))

    result = []
    for name, entries in products.items():
        if name in skip:
            continue
        dpu = manual.get(name) or logic.ema_days_per_unit(entries)
        interval = round(dpu * (entries[-1][1] or 1)) if dpu else None
        days_since = (today - entries[-1][0]).days
        status, ratio = logic.status_for(days_since, interval)
        result.append({"name": name, "days_since": days_since, "interval": interval,
                       "count": len(entries), "status": status, "ratio": round(ratio, 2)})
    result.sort(key=lambda x: -x["ratio"])
    return result

@app.get("/api/intervals")
def get_intervals():
    """Per-product avg days per unit (EMA), most-bought first; single-buy products listed apart."""
    with db.tx() as conn:
        rows = conn.execute("SELECT canonical, bought_at, quantity FROM purchases ORDER BY bought_at").fetchall()
    products: dict[str, list] = {}
    for r in rows:
        products.setdefault(r["canonical"], []).append((date.fromisoformat(r["bought_at"]), r["quantity"]))
    multi, single = [], []
    for name, entries in products.items():
        dpu = logic.ema_days_per_unit(entries)
        if dpu is None:
            single.append(name)
        else:
            multi.append({"name": name, "buys": len(entries), "days_per_unit": round(dpu, 1)})
    multi.sort(key=lambda x: (-x["buys"], x["name"]))
    return {"multi": multi, "single": sorted(single)}

# --- shopping list ---

class ListItem(BaseModel):
    name: str

class QtyUpdate(BaseModel):
    quantity: int

@app.get("/api/list")
def get_list():
    with db.tx() as conn:
        return [dict(r) for r in conn.execute(
            "SELECT id, name, checked, quantity FROM shopping_list ORDER BY added_at")]

@app.post("/api/list")
def add_to_list(item: ListItem):
    with db.tx() as conn:
        conn.execute("INSERT INTO shopping_list (name) VALUES (?)", (item.name,))
    return OK

@app.patch("/api/list/{item_id}")
def toggle_item(item_id: int):
    with db.tx() as conn:
        conn.execute("UPDATE shopping_list SET checked = 1 - checked WHERE id = ?", (item_id,))
    return OK

@app.patch("/api/list/{item_id}/qty")
def update_qty(item_id: int, update: QtyUpdate):
    with db.tx() as conn:
        conn.execute("UPDATE shopping_list SET quantity = ? WHERE id = ?", (max(update.quantity, 1), item_id))
    return OK

@app.delete("/api/list/{item_id}")
def delete_item(item_id: int):
    with db.tx() as conn:
        conn.execute("DELETE FROM shopping_list WHERE id = ?", (item_id,))
    return OK

# --- purchases ---

class BoughtItem(BaseModel):
    name: str
    quantity: int = 1
    bought_at: date | None = None

class BoughtPayload(BaseModel):
    items: list[BoughtItem]

class PurchaseEntry(BaseModel):
    canonical: str
    bought_at: date

@app.post("/api/bought")
def mark_bought(payload: BoughtPayload):
    with db.tx() as conn:  # one transaction: all items or none
        for item in payload.items:
            conn.execute("INSERT INTO purchases (canonical, bought_at, quantity) VALUES (?,?,?)",
                         (canonicalize(conn, item.name), item.bought_at or date.today(), item.quantity))
            conn.execute("DELETE FROM shopping_list WHERE name = ?", (item.name,))
    return OK

@app.post("/api/purchases")
def add_purchase(entry: PurchaseEntry):
    with db.tx() as conn:
        conn.execute("INSERT INTO purchases (canonical, bought_at) VALUES (?,?)",
                     (canonicalize(conn, entry.canonical), entry.bought_at))
    return OK

@app.get("/api/history")
def get_history():
    with db.tx() as conn:
        return [dict(r) for r in conn.execute(
            "SELECT id, canonical, bought_at, quantity FROM purchases ORDER BY bought_at DESC")]

@app.delete("/api/history/{item_id}")
def delete_history(item_id: int):
    with db.tx() as conn:
        conn.execute("DELETE FROM purchases WHERE id = ?", (item_id,))
    return OK

@app.post("/api/history/{item_id}/qty")
def update_history_qty(item_id: int, update: QtyUpdate):
    with db.tx() as conn:
        conn.execute("UPDATE purchases SET quantity = ? WHERE id = ?", (update.quantity, item_id))
    return OK

# --- mapping ---

class MappingUpdate(BaseModel):
    canonical: str
    variant: str

class RenameMapping(BaseModel):
    old_key: str
    new_key: str

@app.get("/api/mapping")
def get_mapping():
    with db.tx() as conn:
        groups: dict[str, list[str]] = {}
        for r in conn.execute("SELECT canonical, variant FROM mapping ORDER BY canonical"):
            groups.setdefault(r["canonical"], []).append(r["variant"])
    return [{"canonical": c, "variants": v} for c, v in groups.items()]

@app.post("/api/mapping")
def add_variant(update: MappingUpdate):
    with db.tx() as conn:
        conn.execute("INSERT OR IGNORE INTO mapping VALUES (?,?)", (update.variant, update.canonical))
    return OK

@app.post("/api/mapping/rename")
def rename_mapping(update: RenameMapping):
    with db.tx() as conn:
        for table in ("mapping", "purchases"):
            conn.execute(f"UPDATE {table} SET canonical = ? WHERE canonical = ?", (update.new_key, update.old_key))
    return OK

@app.post("/api/mapping/delete-variant")
def delete_variant(update: MappingUpdate):
    with db.tx() as conn:
        conn.execute("DELETE FROM mapping WHERE variant = ? AND canonical = ?", (update.variant, update.canonical))
    return OK

@app.get("/api/search")
def search(q: str = ""):
    q = q.strip().lower()
    if not q:
        return []
    with db.tx() as conn:
        names = [r[0] for r in conn.execute("SELECT DISTINCT canonical FROM mapping")]
    return sorted(n for n in names if q in n.lower())[:10]

# --- hidden items & intervals ---

class HideItem(BaseModel):
    canonical: str

class ManualInterval(BaseModel):
    canonical: str
    days: float = Field(gt=0)

@app.get("/api/hidden-items")
def get_hidden_items():
    with db.tx() as conn:
        return [r[0] for r in conn.execute("SELECT canonical FROM hidden_items ORDER BY hidden_at DESC")]

@app.post("/api/hidden-items")
def hide_item(item: HideItem):
    with db.tx() as conn:
        conn.execute("INSERT OR IGNORE INTO hidden_items (canonical) VALUES (?)", (item.canonical,))
    return OK

@app.delete("/api/hidden-items/{canonical}")
def unhide_item(canonical: str):
    with db.tx() as conn:
        conn.execute("DELETE FROM hidden_items WHERE canonical = ?", (canonical,))
    return OK

@app.get("/api/item-info/{canonical}")
def get_item_info(canonical: str, days: int = 365):
    with db.tx() as conn:
        rows = conn.execute("SELECT bought_at, quantity FROM purchases WHERE canonical = ? ORDER BY bought_at",
                            (canonical,)).fetchall()
        manual = conn.execute("SELECT days FROM manual_intervals WHERE canonical = ?", (canonical,)).fetchone()
    dates = [date.fromisoformat(r["bought_at"]) for r in rows]
    quantities = [r["quantity"] for r in rows]
    cutoff = date.today() - timedelta(days=days)
    units = sum((q or 1) for d, q in zip(dates, quantities) if d >= cutoff)
    gaps = [(dates[i] - dates[i-1]).days for i in range(1, len(dates))]
    return {
        "canonical": canonical,
        "period_days": days,
        "units_in_period": units,
        "days_per_unit": round(days / units, 1) if units else None,
        "gaps_min": min(gaps) if gaps else None,
        "gaps_median": round(median(gaps)) if gaps else None,
        "gaps_max": max(gaps) if gaps else None,
        "manual_interval": manual["days"] if manual else None,
        "last_quantity": (quantities[-1] or 1) if quantities else 1,
        "total_purchases": len(dates),
    }

@app.post("/api/manual-interval")
def set_manual_interval(payload: ManualInterval):
    with db.tx() as conn:
        conn.execute("INSERT INTO manual_intervals (canonical, days) VALUES (?,?) "
                     "ON CONFLICT(canonical) DO UPDATE SET days = excluded.days",
                     (payload.canonical, payload.days))
    return OK

@app.delete("/api/manual-interval/{canonical}")
def clear_manual_interval(canonical: str):
    with db.tx() as conn:
        conn.execute("DELETE FROM manual_intervals WHERE canonical = ?", (canonical,))
    return OK

# --- static ---

@app.get("/icon.png")
def serve_icon():
    return FileResponse(BASE / "shopping-cart.png", media_type="image/png",
                        headers={"Cache-Control": "public, max-age=31536000, immutable"})

@app.get("/sw.js")
def serve_sw():
    return FileResponse(BASE / "sw.js", media_type="application/javascript",
                        headers={"Cache-Control": "no-cache"})

@app.get("/", response_class=HTMLResponse)
def serve_index():
    return (BASE / "index.html").read_text(encoding="utf-8")
