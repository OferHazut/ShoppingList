"""Pure repurchase-interval maths (no DB, no web)."""
from datetime import date, timedelta
from statistics import median

def compute_interval(dates: list[date], quantities: list[int | None] | None = None) -> int | None:
    """Typical days between purchases. dates/quantities must be in matching, date-sorted order."""
    if len(dates) < 2:
        return None
    qs = [q or 1 for q in quantities] if quantities else [1] * len(dates)
    if len(dates) == 2:
        return round((dates[-1] - dates[0]).days / (sum(qs) / len(qs)))
    return round(median((dates[i] - dates[i-1]).days / qs[i] for i in range(1, len(dates))))

def days_per_unit(dates, quantities, window_days=365, today=None) -> float | None:
    """Days one unit lasts, from units bought in the last window_days; falls back to the gap median."""
    cutoff = (today or date.today()) - timedelta(days=window_days)
    units = sum((q or 1) for d, q in zip(dates, quantities) if d >= cutoff)
    if units > 0:
        return window_days / units
    interval = compute_interval(dates, quantities)
    return float(interval) if interval else None

def status_for(days_since: int, interval: int | None) -> tuple[str, float]:
    if not interval:
        return "unknown", days_since / 14
    ratio = days_since / interval
    return ("overdue" if ratio >= 1.2 else "due_soon" if ratio >= 0.8 else "stocked"), ratio

if __name__ == "__main__":
    d = lambda s: date.fromisoformat(s)
    assert compute_interval([d("2026-01-01")]) is None
    assert compute_interval([d("2026-01-01"), d("2026-01-11")]) == 10
    assert compute_interval([d("2026-01-01"), d("2026-01-11"), d("2026-01-21")]) == 10
    assert compute_interval([d("2026-01-01"), d("2026-01-21")], [1, 2]) == round(20 / 1.5)
    assert days_per_unit([d("2026-06-01")], [2], today=d("2026-06-10")) == 182.5
    assert status_for(10, 10)[0] == "due_soon" and status_for(2, 10)[0] == "stocked"
    assert status_for(13, 10)[0] == "overdue" and status_for(5, None)[0] == "unknown"
    print("logic ok")
