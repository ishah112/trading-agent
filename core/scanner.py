"""Market scanner — indices, sectors, dynamic watchlist, and macro data."""

from dataclasses import dataclass

import yfinance as yf

from core.calendar import get_calendar_snapshot
from core.macro import get_macro_snapshot
from core.watchlist import CORE_WATCHLIST, DISCOVERY_POOL

INDICES = {
    "SPY": "S&P 500",
    "QQQ": "Nasdaq 100",
    "DIA": "Dow Jones",
    "IWM": "Russell 2000",
}

SECTOR_ETFS = {
    "XLK": "Technology",
    "XLF": "Financials",
    "XLV": "Healthcare",
    "XLE": "Energy",
    "XLI": "Industrials",
    "XLC": "Communications",
    "XLY": "Consumer Discretionary",
    "XLP": "Consumer Staples",
    "XLRE": "Real Estate",
    "XLU": "Utilities",
    "XLB": "Materials",
}


@dataclass
class TickerSnapshot:
    symbol: str
    name: str
    price: float
    change_pct: float


def _snapshot(symbol: str, label: str) -> TickerSnapshot | None:
    try:
        t = yf.Ticker(symbol)
        info = t.fast_info
        price = info.get("lastPrice", 0)
        prev = info.get("previousClose", 0)
        change_pct = ((price - prev) / prev * 100) if prev else 0
        return TickerSnapshot(symbol=symbol, name=label, price=round(price, 2), change_pct=round(change_pct, 2))
    except Exception:
        return None


def _build_dynamic_watchlist() -> list[str]:
    """Core list + top movers from the discovery pool."""
    all_symbols = set(CORE_WATCHLIST)

    discovery_snaps = []
    for sym in DISCOVERY_POOL:
        if sym in all_symbols:
            continue
        snap = _snapshot(sym, sym)
        if snap:
            discovery_snaps.append(snap)

    discovery_snaps.sort(key=lambda s: abs(s.change_pct), reverse=True)
    top_movers = [s.symbol for s in discovery_snaps[:10]]

    return list(CORE_WATCHLIST) + top_movers


def _get_fundamentals(symbol: str) -> str | None:
    """Pull key valuation + financial health metrics from yfinance."""
    try:
        t = yf.Ticker(symbol)
        info = t.info
        if not info or info.get("quoteType") == "ETF":
            return None

        pe = info.get("forwardPE") or info.get("trailingPE")
        peg = info.get("pegRatio")
        ps = info.get("priceToSalesTrailing12Months")
        pb = info.get("priceToBook")
        rev_growth = info.get("revenueGrowth")
        earnings_growth = info.get("earningsGrowth")
        profit_margin = info.get("profitMargins")
        fcf = info.get("freeCashflow")
        debt_equity = info.get("debtToEquity")
        roe = info.get("returnOnEquity")
        fifty_two_high = info.get("fiftyTwoWeekHigh")
        price = info.get("currentPrice") or info.get("regularMarketPrice")

        parts = []
        if pe: parts.append(f"P/E:{pe:.1f}")
        if peg: parts.append(f"PEG:{peg:.2f}")
        if ps: parts.append(f"P/S:{ps:.1f}")
        if pb: parts.append(f"P/B:{pb:.1f}")
        if rev_growth is not None: parts.append(f"RevGr:{rev_growth:+.0%}")
        if earnings_growth is not None: parts.append(f"EarnGr:{earnings_growth:+.0%}")
        if profit_margin is not None: parts.append(f"Margin:{profit_margin:.0%}")
        if fcf: parts.append(f"FCF:${fcf/1e9:.1f}B")
        if debt_equity is not None: parts.append(f"D/E:{debt_equity:.0f}")
        if roe is not None: parts.append(f"ROE:{roe:.0%}")
        if fifty_two_high and price:
            pct_from_high = (price - fifty_two_high) / fifty_two_high * 100
            parts.append(f"vs52wH:{pct_from_high:+.0f}%")

        return " | ".join(parts) if parts else None
    except Exception:
        return None


def scan_market(fred_api_key: str = "") -> str:
    lines = ["## Market Snapshot\n"]

    lines.append("### Indices")
    for sym, name in INDICES.items():
        snap = _snapshot(sym, name)
        if snap:
            direction = "+" if snap.change_pct >= 0 else ""
            lines.append(f"  {snap.name} ({snap.symbol}): ${snap.price:,.2f} ({direction}{snap.change_pct}%)")

    lines.append("\n### Sectors (today's move)")
    sectors = []
    for sym, name in SECTOR_ETFS.items():
        snap = _snapshot(sym, name)
        if snap:
            sectors.append(snap)
    sectors.sort(key=lambda s: s.change_pct, reverse=True)
    for s in sectors:
        direction = "+" if s.change_pct >= 0 else ""
        lines.append(f"  {s.name} ({s.symbol}): {direction}{s.change_pct}%")

    lines.append("\n### Watchlist (core + today's top movers)")
    watchlist = _build_dynamic_watchlist()
    movers = []
    for sym in watchlist:
        snap = _snapshot(sym, sym)
        if snap:
            movers.append(snap)
    movers.sort(key=lambda s: abs(s.change_pct), reverse=True)
    for m in movers[:20]:
        direction = "+" if m.change_pct >= 0 else ""
        core_tag = " [core]" if m.symbol in CORE_WATCHLIST else " [mover]"
        lines.append(f"  {m.symbol}: ${m.price:,.2f} ({direction}{m.change_pct}%){core_tag}")

    lines.append("\n### Fundamentals (watchlist stocks)")
    for sym in watchlist[:20]:
        funda = _get_fundamentals(sym)
        if funda:
            lines.append(f"  {sym}: {funda}")

    lines.append("")
    lines.append(get_macro_snapshot(fred_api_key))

    lines.append("")
    lines.append(get_calendar_snapshot())

    return "\n".join(lines)
