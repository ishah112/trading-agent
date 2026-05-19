from dataclasses import dataclass
from decimal import Decimal

import yfinance as yf

from core.broker import AccountInfo

MAX_POSITION_PCT = Decimal("0.05")
MAX_DAILY_LOSS_PCT = Decimal("0.02")
MAX_SECTOR_POSITIONS = 3
MIN_CASH_RESERVE_PCT = Decimal("0.25")
MAX_PORTFOLIO_DRAWDOWN_PCT = Decimal("0.10")
LOSING_STREAK_THRESHOLD = 3
MAX_THEME_PCT = Decimal("0.25")

THEME_MAP = {
    "NVDA": "AI", "AMD": "AI", "AVGO": "AI", "ARM": "AI", "PLTR": "AI",
    "MU": "AI", "SMCI": "AI", "MRVL": "AI", "ANET": "AI", "VRT": "AI",
    "ASML": "AI", "LRCX": "AI", "KLAC": "AI",
    "QQQ": "tech_index", "VOO": "broad_index",
    "LMT": "defense", "RTX": "defense", "GD": "defense", "HWM": "defense",
    "CEG": "energy", "VST": "energy", "CCJ": "energy", "XOM": "energy",
    "PWR": "energy", "ETN": "energy", "EMR": "energy",
    "ISRG": "healthcare", "SYK": "healthcare", "UNH": "healthcare", "LLY": "healthcare",
}


@dataclass
class RiskVerdict:
    allowed: bool
    reason: str
    regime: str = ""  # "bullish", "neutral", "bearish" — only set by check_market_regime


def max_position_qty(price: Decimal, account: AccountInfo, cap: Decimal | None = None) -> int:
    """Return the largest whole-share qty that fits within the position size cap."""
    limit = account.equity * (cap or MAX_POSITION_PCT)
    return int(limit / price)


def check_position_size(
    symbol: str, qty: float, price: Decimal, account: AccountInfo
) -> RiskVerdict:
    order_value = Decimal(str(qty)) * price
    max_allowed = account.equity * MAX_POSITION_PCT

    if order_value > max_allowed:
        return RiskVerdict(
            allowed=False,
            reason=f"{symbol}: order ${order_value:.2f} exceeds {MAX_POSITION_PCT:.0%} of equity (${max_allowed:.2f})",
        )
    return RiskVerdict(allowed=True, reason="position size ok")


def check_daily_loss(account: AccountInfo, starting_equity: Decimal) -> RiskVerdict:
    loss = starting_equity - account.equity
    max_loss = starting_equity * MAX_DAILY_LOSS_PCT

    if loss >= max_loss:
        return RiskVerdict(
            allowed=False,
            reason=f"daily loss ${loss:.2f} hit {MAX_DAILY_LOSS_PCT:.0%} limit (${max_loss:.2f})",
        )
    return RiskVerdict(allowed=True, reason="daily loss within limit")


def check_cash_reserve(
    qty: float, price: Decimal, account: AccountInfo
) -> RiskVerdict:
    order_value = Decimal(str(qty)) * price
    cash_after = account.cash - order_value
    min_cash = account.equity * MIN_CASH_RESERVE_PCT

    if cash_after < min_cash:
        return RiskVerdict(
            allowed=False,
            reason=f"would leave ${cash_after:.2f} cash, below {MIN_CASH_RESERVE_PCT:.0%} reserve (${min_cash:.2f})",
        )
    return RiskVerdict(allowed=True, reason="cash reserve ok")


def check_portfolio_drawdown(account: AccountInfo, peak_equity: Decimal) -> RiskVerdict:
    if peak_equity <= 0:
        return RiskVerdict(allowed=True, reason="no peak equity recorded")
    drawdown = (peak_equity - account.equity) / peak_equity
    if drawdown >= MAX_PORTFOLIO_DRAWDOWN_PCT:
        return RiskVerdict(
            allowed=False,
            reason=f"portfolio drawdown {drawdown:.1%} exceeds {MAX_PORTFOLIO_DRAWDOWN_PCT:.0%} limit — halt new buys, raise cash",
        )
    return RiskVerdict(allowed=True, reason="drawdown within limit")


def check_losing_streak(recent_trades: list[dict]) -> RiskVerdict:
    consecutive_losses = 0
    for t in recent_trades:
        if t.get("outcome_pl") is None:
            continue
        if t["outcome_pl"] < 0:
            consecutive_losses += 1
        else:
            break
    if consecutive_losses >= LOSING_STREAK_THRESHOLD:
        return RiskVerdict(
            allowed=False,
            reason=f"{consecutive_losses} consecutive losing trades — reduce position size by 50%",
        )
    return RiskVerdict(allowed=True, reason="no losing streak")


def check_sector_concentration(
    sector: str, account: AccountInfo, sector_map: dict[str, str]
) -> RiskVerdict:
    sector_count = sum(
        1 for p in account.positions if sector_map.get(p.symbol) == sector
    )
    if sector_count >= MAX_SECTOR_POSITIONS:
        return RiskVerdict(
            allowed=False,
            reason=f"already {sector_count} positions in {sector} (max {MAX_SECTOR_POSITIONS})",
        )
    return RiskVerdict(allowed=True, reason="sector concentration ok")


def check_theme_concentration(
    symbol: str, qty: float, price: Decimal, account: AccountInfo
) -> RiskVerdict:
    theme = THEME_MAP.get(symbol)
    if not theme:
        return RiskVerdict(allowed=True, reason="no theme mapped")

    theme_exposure = sum(
        float(p.market_value) for p in account.positions
        if THEME_MAP.get(p.symbol) == theme
    )
    new_value = float(Decimal(str(qty)) * price)
    total_theme = Decimal(str(theme_exposure + new_value))
    max_allowed = account.equity * MAX_THEME_PCT

    if total_theme > max_allowed:
        return RiskVerdict(
            allowed=False,
            reason=f"'{theme}' exposure would be ${total_theme:,.0f} ({total_theme/account.equity:.0%}), exceeds {MAX_THEME_PCT:.0%} limit",
        )
    return RiskVerdict(allowed=True, reason=f"theme '{theme}' concentration ok")


MAX_EXTENSION_ABOVE_50DMA = 0.20
FOMC_REDUCTION_DAYS = 3
FOMC_MAX_POSITIONS = 2
FOMC_MAX_ALLOCATION_PCT = Decimal("0.03")


def check_momentum_extension(symbol: str) -> RiskVerdict:
    """Reject if price is >20% above 50DMA — late-stage chasing."""
    try:
        t = yf.Ticker(symbol)
        hist = t.history(period="3mo")
        if len(hist) < 50:
            return RiskVerdict(allowed=True, reason="insufficient data for extension check")

        current_price = float(hist["Close"].iloc[-1])
        sma_50 = float(hist["Close"].rolling(50).mean().iloc[-1])
        extension = (current_price - sma_50) / sma_50

        if extension > MAX_EXTENSION_ABOVE_50DMA:
            return RiskVerdict(
                allowed=False,
                reason=f"{symbol} is {extension:.0%} above 50DMA — late-stage momentum, reject",
            )
        return RiskVerdict(allowed=True, reason=f"{symbol} extension {extension:+.0%} from 50DMA ok")
    except Exception:
        return RiskVerdict(allowed=True, reason="extension check unavailable")


def check_fomc_gate(positions_this_scan: int, allocation_pct: Decimal) -> RiskVerdict:
    """Hard cap: max 2 positions at 3% each when FOMC is within 3 days."""
    from core.calendar import days_until_fomc
    days = days_until_fomc()
    if days is None or days > FOMC_REDUCTION_DAYS:
        return RiskVerdict(allowed=True, reason="no FOMC proximity constraint")

    if positions_this_scan >= FOMC_MAX_POSITIONS:
        return RiskVerdict(
            allowed=False,
            reason=f"FOMC in {days}d — already {positions_this_scan} positions this scan (max {FOMC_MAX_POSITIONS})",
        )
    if allocation_pct > FOMC_MAX_ALLOCATION_PCT:
        return RiskVerdict(
            allowed=False,
            reason=f"FOMC in {days}d — allocation {allocation_pct:.0%} exceeds {FOMC_MAX_ALLOCATION_PCT:.0%} cap",
        )
    return RiskVerdict(allowed=True, reason=f"FOMC in {days}d — position within pre-FOMC limits")


def check_macro_shock() -> RiskVerdict:
    """Detect macro-driven selloffs (hot CPI, rate scares) and gate new trades.

    Signals:
    - Semis (SMH) down >2% while SPY down <1% = rate-sensitive rotation, half size
    - Both SPY and SMH down >2% = broad risk-off, block new buys
    - SPY below 20DMA + semis down >3% over 5 days = breakdown, block
    """
    try:
        spy = yf.Ticker("SPY")
        spy_hist = spy.history(period="1mo")
        if len(spy_hist) < 5:
            return RiskVerdict(allowed=True, reason="insufficient data for macro shock check")

        spy_close = spy_hist["Close"]
        spy_current = float(spy_close.iloc[-1])
        spy_prev = float(spy_close.iloc[-2])
        spy_daily = (spy_current / spy_prev - 1) * 100
        spy_dma20 = float(spy_close.rolling(20).mean().iloc[-1])

        smh = yf.Ticker("SMH")
        smh_hist = smh.history(period="1mo")
        if len(smh_hist) < 5:
            return RiskVerdict(allowed=True, reason="insufficient SMH data")

        smh_close = smh_hist["Close"]
        smh_current = float(smh_close.iloc[-1])
        smh_prev = float(smh_close.iloc[-2])
        smh_daily = (smh_current / smh_prev - 1) * 100
        smh_5d = (smh_current / float(smh_close.iloc[-5]) - 1) * 100

        # Breakdown: SPY below 20DMA + semis down >3% over 5 days
        if spy_current < spy_dma20 and smh_5d <= -3.0:
            return RiskVerdict(
                allowed=False,
                reason=f"MACRO SHOCK: SPY below 20DMA + semis {smh_5d:+.1f}% over 5d — blocking new trades until stabilization",
            )

        # Broad risk-off: both SPY and semis down >2% today
        if spy_daily <= -2.0 and smh_daily <= -2.0:
            return RiskVerdict(
                allowed=False,
                reason=f"BROAD SELLOFF: SPY {spy_daily:+.1f}% + SMH {smh_daily:+.1f}% today — blocking new trades",
            )

        # Rate-sensitive rotation: semis down >2% but SPY only slightly negative
        if smh_daily <= -2.0 and spy_daily > -1.0:
            return RiskVerdict(
                allowed=True,
                reason=f"RATE ROTATION: SMH {smh_daily:+.1f}% vs SPY {spy_daily:+.1f}% — half position sizes for semis",
            )

        return RiskVerdict(allowed=True, reason="no macro shock detected")
    except Exception:
        return RiskVerdict(allowed=True, reason="macro shock check unavailable")


def check_market_regime() -> RiskVerdict:
    """3-state regime: bullish (full size), neutral (half size, favor ETFs), bearish (no new longs)."""
    try:
        spy = yf.Ticker("SPY")
        hist = spy.history(period="1y")
        if len(hist) < 200:
            return RiskVerdict(allowed=True, reason="insufficient data for regime check", regime="bullish")

        current_price = float(hist["Close"].iloc[-1])
        sma_200 = float(hist["Close"].rolling(200).mean().iloc[-1])
        sma_50 = float(hist["Close"].rolling(50).mean().iloc[-1])

        if current_price < sma_200:
            return RiskVerdict(
                allowed=False,
                reason=f"BEARISH: SPY ${current_price:.2f} below 200DMA ${sma_200:.2f} — no new longs",
                regime="bearish",
            )

        if current_price < sma_50 or (current_price - sma_200) / sma_200 < 0.02:
            return RiskVerdict(
                allowed=True,
                reason=f"NEUTRAL: SPY ${current_price:.2f} — above 200DMA but below 50DMA or within 2% — half size, favor ETFs",
                regime="neutral",
            )

        return RiskVerdict(
            allowed=True,
            reason=f"BULLISH: SPY ${current_price:.2f} above 200DMA ${sma_200:.2f} and 50DMA ${sma_50:.2f}",
            regime="bullish",
        )
    except Exception:
        return RiskVerdict(allowed=True, reason="regime check unavailable", regime="bullish")
