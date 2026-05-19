"""Portfolio dashboard — view current positions, P&L, and charts."""

from datetime import datetime, timezone

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.dates as mdates

from core.config import Config
from core.broker import get_price, AccountInfo
from core.risk import THEME_MAP
from data.knowledge import init_db, get_equity_history, get_active_alerts, get_recent_trades


CHART_PATH = "logs/portfolio_chart.png"


def show_portfolio(config: Config) -> AccountInfo:
    broker = config.create_broker()
    account = broker.get_account()

    print(f"\n{'='*60}")
    print(f"  PORTFOLIO DASHBOARD")
    print(f"{'='*60}")
    print(f"  Equity:     ${account.equity:>12,.2f}")
    print(f"  Cash:       ${account.cash:>12,.2f}  ({account.cash / account.equity:.0%})")
    positions_value = account.equity - account.cash
    print(f"  Invested:   ${positions_value:>12,.2f}  ({positions_value / account.equity:.0%})")
    print(f"  Positions:  {len(account.positions)}")

    starting = config.starting_cash
    total_return = float(account.equity) - starting
    total_return_pct = total_return / starting * 100
    print(f"\n  Total return: ${total_return:>+,.2f} ({total_return_pct:+.1f}%)")
    print(f"{'='*60}")

    if account.positions:
        print(f"\n  {'Symbol':<8} {'Qty':>5} {'Avg Cost':>10} {'Price':>10} {'Value':>12} {'P&L':>12} {'P&L%':>8} {'Days':>5}")
        print(f"  {'-'*72}")

        total_pl = 0
        for p in sorted(account.positions, key=lambda x: float(x.unrealized_pl), reverse=True):
            try:
                current_price = float(get_price(p.symbol))
            except Exception:
                current_price = float(p.avg_cost)
            pl_pct = float(p.unrealized_pl) / (float(p.avg_cost) * float(p.qty)) * 100 if float(p.qty) > 0 else 0
            total_pl += float(p.unrealized_pl)
            print(
                f"  {p.symbol:<8} {float(p.qty):>5.0f} "
                f"${float(p.avg_cost):>9,.2f} ${current_price:>9,.2f} "
                f"${float(p.market_value):>11,.2f} "
                f"${float(p.unrealized_pl):>+11,.2f} {pl_pct:>+7.1f}% "
                f"{p.holding_days:>5}d"
            )

        print(f"  {'-'*72}")
        print(f"  {'Total P&L':<36} {'':>22} ${total_pl:>+11,.2f}")
    else:
        print("\n  No open positions.")

    if account.positions:
        themes: dict[str, float] = {}
        for p in account.positions:
            theme = THEME_MAP.get(p.symbol, "other")
            themes[theme] = themes.get(theme, 0) + float(p.market_value)

        print(f"\n  {'Theme':<20} {'Exposure':>12} {'% Equity':>10}")
        print(f"  {'-'*44}")
        for theme, value in sorted(themes.items(), key=lambda x: x[1], reverse=True):
            pct = value / float(account.equity) * 100
            bar = "#" * int(pct / 2)
            print(f"  {theme:<20} ${value:>11,.2f} {pct:>9.1f}%  {bar}")

    alerts = get_active_alerts()
    if alerts:
        print(f"\n  WATCHLIST ALERTS")
        print(f"  {'-'*44}")
        for a in alerts:
            try:
                price = float(get_price(a["symbol"]))
                zone = f"${a['buy_above']:.0f}-${a['buy_below']:.0f}" if a["buy_above"] else f"<=${a['buy_below']:.0f}"
                distance = (price / a["buy_below"] - 1) * 100
                print(f"  {a['symbol']:<8} ${price:>9,.2f}  target: {zone}  ({distance:+.1f}% away)")
            except Exception:
                print(f"  {a['symbol']:<8} price unavailable")

    trades = get_recent_trades(limit=5)
    if trades:
        print(f"\n  RECENT TRADES")
        print(f"  {'-'*44}")
        for t in trades:
            pl_str = f"${t['outcome_pl']:>+,.2f}" if t["outcome_pl"] is not None else "pending"
            print(f"  {t['timestamp'][:10]}  {t['side'].upper():<5} {t['qty']:.0f} {t['symbol']:<6} @ ${t['price']:,.2f}  {pl_str}")

    print()
    return account


def build_snapshot_chart(account: AccountInfo, starting_cash: float) -> str:
    """Current portfolio breakdown — works from day 1."""
    has_positions = len(account.positions) > 0

    if has_positions:
        fig, axes = plt.subplots(1, 3, figsize=(16, 5),
                                 gridspec_kw={"width_ratios": [1.2, 1.2, 1]})
    else:
        fig, ax_alloc = plt.subplots(1, 1, figsize=(6, 5))
        axes = [ax_alloc]

    fig.suptitle("Trading Agent — Portfolio Snapshot", fontsize=14, fontweight="bold", y=1.02)

    # --- 1. Allocation pie ---
    ax_alloc = axes[0]
    cash = float(account.cash)
    slices = [cash]
    labels = [f"Cash\n${cash:,.0f}"]
    colors = ["#90EE90"]

    if has_positions:
        theme_values: dict[str, float] = {}
        for p in account.positions:
            theme = THEME_MAP.get(p.symbol, "other")
            theme_values[theme] = theme_values.get(theme, 0) + float(p.market_value)

        palette = ["#4A90D9", "#D94A4A", "#D9A04A", "#9B59B6", "#1ABC9C", "#E67E22", "#7F8C8D"]
        for i, (theme, value) in enumerate(sorted(theme_values.items(), key=lambda x: x[1], reverse=True)):
            slices.append(value)
            labels.append(f"{theme}\n${value:,.0f}")
            colors.append(palette[i % len(palette)])

    wedges, texts, autotexts = ax_alloc.pie(
        slices, labels=labels, colors=colors, autopct="%1.0f%%",
        startangle=90, pctdistance=0.75,
        textprops={"fontsize": 9},
    )
    for at in autotexts:
        at.set_fontsize(8)
    ax_alloc.set_title("Portfolio Allocation", fontsize=11, fontweight="bold")

    if not has_positions:
        plt.tight_layout()
        fig.savefig(CHART_PATH, dpi=150, bbox_inches="tight")
        plt.close()
        print(f"  Chart saved to {CHART_PATH}")
        return CHART_PATH

    # --- 2. Position P&L bar chart ---
    ax_pl = axes[1]
    symbols = []
    pls = []
    pl_pcts = []
    for p in sorted(account.positions, key=lambda x: float(x.unrealized_pl)):
        symbols.append(p.symbol)
        pl = float(p.unrealized_pl)
        pls.append(pl)
        cost_basis = float(p.avg_cost) * float(p.qty)
        pl_pcts.append(pl / cost_basis * 100 if cost_basis else 0)

    bar_colors = ["#2ECC71" if v >= 0 else "#E74C3C" for v in pls]
    bars = ax_pl.barh(symbols, pls, color=bar_colors, edgecolor="white", height=0.6)

    for bar, pct in zip(bars, pl_pcts):
        w = bar.get_width()
        x_pos = w + (max(abs(v) for v in pls) * 0.02 if w >= 0 else -max(abs(v) for v in pls) * 0.02)
        ax_pl.text(x_pos, bar.get_y() + bar.get_height() / 2,
                   f"{pct:+.1f}%", va="center", ha="left" if w >= 0 else "right", fontsize=9)

    ax_pl.axvline(x=0, color="gray", linewidth=0.8)
    ax_pl.set_xlabel("Unrealized P&L ($)")
    ax_pl.set_title("Position P&L", fontsize=11, fontweight="bold")
    ax_pl.grid(axis="x", alpha=0.3)

    # --- 3. Position size bars ---
    ax_size = axes[2]
    symbols_sized = []
    values = []
    for p in sorted(account.positions, key=lambda x: float(x.market_value), reverse=True):
        symbols_sized.append(p.symbol)
        values.append(float(p.market_value))

    equity = float(account.equity)
    pcts = [v / equity * 100 for v in values]

    bars = ax_size.barh(symbols_sized, pcts, color="#4A90D9", edgecolor="white", height=0.6)
    ax_size.axvline(x=5, color="red", linewidth=1, linestyle="--", alpha=0.7, label="5% limit")

    for bar, val in zip(bars, values):
        ax_size.text(bar.get_width() + 0.1, bar.get_y() + bar.get_height() / 2,
                     f"${val:,.0f}", va="center", fontsize=9)

    ax_size.set_xlabel("% of Equity")
    ax_size.set_title("Position Size", fontsize=11, fontweight="bold")
    ax_size.legend(fontsize=8)
    ax_size.grid(axis="x", alpha=0.3)

    plt.tight_layout()
    fig.savefig(CHART_PATH, dpi=150, bbox_inches="tight")
    plt.close()

    print(f"  Chart saved to {CHART_PATH}")
    return CHART_PATH


def build_equity_chart() -> str:
    """Equity over time — needs 2+ daily snapshots."""
    history = get_equity_history()
    if len(history) < 2:
        return ""

    dates = [datetime.fromisoformat(h["timestamp"]) for h in history]
    equity = [h["equity"] for h in history]
    cash = [h["cash"] for h in history]
    invested = [h["positions_value"] for h in history]

    fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(12, 8), height_ratios=[3, 1])
    fig.suptitle("Trading Agent — Equity Over Time", fontsize=14, fontweight="bold")

    ax1.plot(dates, equity, "b-", linewidth=2, label="Total Equity")
    ax1.axhline(y=100_000, color="gray", linestyle="--", alpha=0.5, label="Starting ($100k)")
    ax1.fill_between(dates, cash, alpha=0.2, color="green", label="Cash")
    ax1.fill_between(dates, [0] * len(dates), invested, alpha=0.2, color="blue", label="Invested")
    ax1.set_ylabel("Value ($)")
    ax1.legend(loc="upper left")
    ax1.grid(True, alpha=0.3)
    ax1.xaxis.set_major_formatter(mdates.DateFormatter("%m/%d"))

    peak = max(equity)
    drawdowns = [(peak - e) / peak * 100 for e in equity]
    ax2.fill_between(dates, drawdowns, color="red", alpha=0.3)
    ax2.plot(dates, drawdowns, "r-", linewidth=1)
    ax2.set_ylabel("Drawdown (%)")
    ax2.set_xlabel("Date")
    ax2.invert_yaxis()
    ax2.grid(True, alpha=0.3)
    ax2.xaxis.set_major_formatter(mdates.DateFormatter("%m/%d"))

    plt.tight_layout()
    equity_path = "logs/equity_chart.png"
    fig.savefig(equity_path, dpi=150, bbox_inches="tight")
    plt.close()

    print(f"  Equity chart saved to {equity_path}")
    return equity_path


def main() -> None:
    config = Config.from_env()
    init_db()

    account = show_portfolio(config)
    build_snapshot_chart(account, config.starting_cash)
    build_equity_chart()


if __name__ == "__main__":
    main()
