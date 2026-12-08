"""Pure repurchase-interval maths (no DB, no web)."""
from datetime import date

ALPHA = 0.25  # weight of the newest gap

def ema_days_per_unit(entries: list[tuple[date, int | None]]) -> float | None:
    """Days one unit lasts. entries = (date, qty) per buy, date-sorted.
    Each gap is (days to next buy) / (qty of the earlier buy); gaps are blended
    oldest->newest with new = old*0.75 + gap*0.25. None if fewer than 2 distinct buy days."""
    merged: dict[date, int] = {}
    for d, q in entries:  # same-day buys are one event
        merged[d] = merged.get(d, 0) + (q or 1)
    days = sorted(merged)
    ema = None
    for a, b in zip(days, days[1:]):
        gap = (b - a).days / merged[a]
        ema = gap if ema is None else ema * (1 - ALPHA) + gap * ALPHA
    return ema

def status_for(days_since: int, interval: int | None) -> tuple[str, float]:
    if not interval:
        return "unknown", days_since / 14
    ratio = days_since / interval
    return ("overdue" if ratio >= 1.2 else "due_soon" if ratio >= 0.8 else "stocked"), ratio

if __name__ == "__main__":
    d = lambda s: date.fromisoformat(s)
    assert ema_days_per_unit([(d("2026-01-01"), 1)]) is None
    assert ema_days_per_unit([(d("2026-01-01"), 2), (d("2026-01-21"), 1)]) == 10  # qty 2 -> 20d / 2
    # gaps 10 then 20 (qty 1): 10*0.75 + 20*0.25
    assert ema_days_per_unit([(d("2026-01-01"), 1), (d("2026-01-11"), 1), (d("2026-01-31"), None)]) == 12.5
    assert ema_days_per_unit([(d("2026-01-01"), 1), (d("2026-01-01"), 1), (d("2026-01-11"), 1)]) == 5  # same-day merged: 10d / 2
    assert status_for(10, 10)[0] == "due_soon" and status_for(2, 10)[0] == "stocked"
    assert status_for(13, 10)[0] == "overdue" and status_for(5, None)[0] == "unknown"
    print("logic ok")
