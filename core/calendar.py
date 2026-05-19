"""Economic and earnings calendar — upcoming events that affect trade timing."""

from datetime import datetime, timedelta, timezone

import yfinance as yf

from core.watchlist import CORE_WATCHLIST, DISCOVERY_POOL

FOMC_DATES_2026 = [
    "2026-01-28", "2026-03-18", "2026-05-06", "2026-06-17",
    "2026-07-29", "2026-09-16", "2026-10-28", "2026-12-09",
]

MAJOR_DATA_RELEASES = {
    "CPI Report": "monthly, ~10th-15th",
    "Jobs Report (NFP)": "monthly, first Friday",
    "GDP (advance)": "quarterly, ~last week of month after quarter end",
    "FOMC Minutes": "3 weeks after each FOMC meeting",
}


def _get_earnings_dates(symbols: list[str], days_ahead: int = 14) -> list[dict]:
    now = datetime.now(timezone.utc)
    cutoff = now + timedelta(days=days_ahead)
    upcoming = []

    for sym in symbols:
        try:
            t = yf.Ticker(sym)
            cal = t.calendar
            if cal is None:
                continue

            earnings_date = None
            if isinstance(cal, dict):
                dates = cal.get("Earnings Date", [])
                if dates:
                    earnings_date = dates[0]
            elif hasattr(cal, "empty") and not cal.empty:
                if hasattr(cal, "iloc"):
                    earnings_date = cal.iloc[0].get("Earnings Date")
                    if earnings_date is None and "Earnings Date" in cal.index:
                        earnings_date = cal.loc["Earnings Date"].iloc[0]

            if earnings_date is None:
                continue

            if hasattr(earnings_date, "year") and not hasattr(earnings_date, "hour"):
                earnings_date = datetime(earnings_date.year, earnings_date.month, earnings_date.day, tzinfo=timezone.utc)
            elif hasattr(earnings_date, "tzinfo") and earnings_date.tzinfo is None:
                earnings_date = earnings_date.replace(tzinfo=timezone.utc)

            if now <= earnings_date <= cutoff:
                upcoming.append({
                    "symbol": sym,
                    "date": earnings_date.strftime("%Y-%m-%d"),
                    "type": "earnings",
                })
        except Exception:
            continue

    upcoming.sort(key=lambda e: e["date"])
    return upcoming


def _get_upcoming_fomc(days_ahead: int = 30) -> list[dict]:
    now = datetime.now(timezone.utc).date()
    cutoff = now + timedelta(days=days_ahead)
    events = []
    for date_str in FOMC_DATES_2026:
        d = datetime.strptime(date_str, "%Y-%m-%d").date()
        if now <= d <= cutoff:
            days_until = (d - now).days
            events.append({
                "date": date_str,
                "type": "FOMC rate decision",
                "days_until": days_until,
            })
    return events


def days_until_fomc() -> int | None:
    """Return days until next FOMC meeting, or None if none upcoming."""
    now = datetime.now(timezone.utc).date()
    for date_str in FOMC_DATES_2026:
        d = datetime.strptime(date_str, "%Y-%m-%d").date()
        if d >= now:
            return (d - now).days
    return None


def get_calendar_snapshot(days_ahead: int = 14) -> str:
    lines = [f"### Upcoming Events (next {days_ahead} days)\n"]

    fomc = _get_upcoming_fomc(days_ahead)
    for event in fomc:
        lines.append(f"  {event['date']} — {event['type']} (in {event['days_until']}d)")

    all_symbols = list(set(CORE_WATCHLIST + DISCOVERY_POOL))
    earnings = _get_earnings_dates(all_symbols, days_ahead)

    if earnings:
        for e in earnings:
            lines.append(f"  {e['date']} — {e['symbol']} earnings")
    elif not fomc:
        lines.append("  No major events in window")

    if fomc:
        nearest = fomc[0]["days_until"]
        if nearest <= 3:
            lines.append(f"\n  ⚠ FOMC in {nearest}d — consider reducing new positions until after decision")

    imminent = _get_earnings_dates(all_symbols, days_ahead=5)
    if imminent:
        lines.append("\n  ### Earnings Opportunities (next 5 days)")
        lines.append("  Consider small pre-earnings positions in names with strong fundamentals + AI/cloud thesis:")
        for e in imminent:
            lines.append(f"    {e['symbol']} — earnings {e['date']}")

    return "\n".join(lines)
