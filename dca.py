"""Daily DCA — buy fixed dollar amounts of structural conviction plays. Run daily via cron."""

import sys
from decimal import Decimal

import yfinance as yf

from core.config import Config
from core.broker import get_price
from core import risk
from data.knowledge import (
    init_db, get_active_dca_plans, add_dca_plan, pause_dca_plan,
    resume_dca_plan, remove_dca_plan, log_trade, snapshot_equity,
)


def _get_market_scaling() -> tuple[float, str]:
    """Regime-aware scaling: buy more on dips, pause on breakdowns, less at highs."""
    try:
        spy = yf.Ticker("SPY")
        hist = spy.history(period="3mo")
        if hist.empty:
            return 1.0, "no data"

        close = hist["Close"]
        current = close.iloc[-1]
        prev_close = close.iloc[-2] if len(close) > 1 else current
        daily_change = (current / prev_close - 1) * 100

        dma20 = close.rolling(20).mean().iloc[-1]
        dma50 = close.rolling(50).mean().iloc[-1]
        extension = (current / dma20 - 1) * 100

        smh = yf.Ticker("SMH")
        smh_hist = smh.history(period="1mo")
        smh_change_5d = 0.0
        if len(smh_hist) >= 5:
            smh_change_5d = (smh_hist["Close"].iloc[-1] / smh_hist["Close"].iloc[-5] - 1) * 100

        # PAUSE: SPY below 20DMA AND semis down >3% over 5 days — breakdown in progress
        if current < dma20 and smh_change_5d <= -3.0:
            return 0.0, f"PAUSED: SPY below 20DMA ({extension:+.1f}%) + semis {smh_change_5d:+.1f}% over 5d — waiting for stabilization"

        # DIP BUY: SPY drops >2% in a day but still above 20DMA — buy the dip aggressively
        if daily_change <= -2.0 and current >= dma20:
            return 2.0, f"DIP BUY: SPY {daily_change:+.1f}% today but holding 20DMA — doubling amounts"

        # BOUNCE: SPY above 20DMA and semis recovering after a dip — gift entry
        if current > dma20 and -5.0 <= smh_change_5d <= -1.0 and daily_change > 0:
            return 1.5, f"BOUNCE BUY: SPY holding 20DMA + semis dipped {smh_change_5d:+.1f}% but bouncing — 1.5x amounts"

        # EXTENDED: SPY >5% above 20DMA — slow down
        if extension > 5.0:
            return 0.5, f"EXTENDED: SPY {extension:+.1f}% above 20DMA — halving amounts"

        return 1.0, f"NORMAL: SPY {extension:+.1f}% above 20DMA, semis 5d: {smh_change_5d:+.1f}%"
    except Exception:
        return 1.0, "scaling check failed, using 1x"


def run_dca() -> None:
    config = Config.from_env()
    init_db()

    broker = config.create_broker()
    account = broker.get_account()

    snapshot_equity(float(account.equity), float(account.cash), float(account.equity - account.cash), len(account.positions))

    plans = get_active_dca_plans()
    if not plans:
        print("No active DCA plans.")
        return

    print(f"Running DCA for {len(plans)} plan(s)...")
    print(f"Portfolio: equity=${account.equity:,.2f}  cash=${account.cash:,.2f}\n")

    scaling, scaling_reason = _get_market_scaling()
    print(f"  Market regime: {scaling_reason} (scaling: {scaling:.1f}x)\n")

    drawdown_check = risk.check_portfolio_drawdown(account, Decimal(str(config.starting_cash)))
    if not drawdown_check.allowed:
        print(f"HALTED: {drawdown_check.reason}")
        return

    loss_check = risk.check_daily_loss(account, account.equity)
    if not loss_check.allowed:
        print(f"HALTED: {loss_check.reason}")
        return

    executed = 0

    for plan in plans:
        symbol = plan["symbol"]
        daily_amount = plan["daily_amount"] * scaling

        try:
            price = get_price(symbol)
        except Exception as e:
            print(f"  {symbol}: price unavailable — {e}")
            continue

        qty = round(daily_amount / float(price), 4)
        if qty < 0.001:
            print(f"  {symbol}: ${daily_amount:.0f}/day too small for {symbol} @ ${price:.2f} — skipping")
            continue

        cash_check = risk.check_cash_reserve(qty, price, account)
        if not cash_check.allowed:
            print(f"  {symbol}: blocked by cash reserve — {cash_check.reason}")
            continue

        try:
            order_id = broker.buy(symbol, qty)
            fill_price = float(get_price(symbol))
            cost = qty * fill_price

            log_trade(
                symbol=symbol,
                side="buy",
                qty=qty,
                thesis=f"DCA: {plan['thesis']}",
                confidence=0.0,
                order_id=order_id,
                price=fill_price,
                trade_type="dca",
                exit_criteria=plan.get("exit_criteria", "hold until thesis breaks"),
                regime="n/a",
            )

            executed += 1
            print(f"  {symbol}: BUY {qty:.4g} @ ${fill_price:.2f} (${cost:,.2f}) — DCA")

            account = broker.get_account()

        except Exception as e:
            print(f"  {symbol}: FAILED — {e}")

    print(f"\n{executed}/{len(plans)} DCA buys executed.")
    account = broker.get_account()
    print(f"Portfolio: equity=${account.equity:,.2f}  cash=${account.cash:,.2f}  positions={len(account.positions)}")


def manage() -> None:
    """CLI for managing DCA plans."""
    init_db()

    if len(sys.argv) < 2:
        _show_plans()
        return

    cmd = sys.argv[1]

    if cmd == "add" and len(sys.argv) >= 5:
        symbol = sys.argv[2].upper()
        daily_amount = float(sys.argv[3])
        thesis = " ".join(sys.argv[4:])
        add_dca_plan(symbol, daily_amount, thesis)
        print(f"Added DCA plan: {symbol} ${daily_amount:.0f}/day")
        print(f"  Thesis: {thesis}")

    elif cmd == "pause" and len(sys.argv) >= 3:
        symbol = sys.argv[2].upper()
        pause_dca_plan(symbol)
        print(f"Paused DCA for {symbol}")

    elif cmd == "resume" and len(sys.argv) >= 3:
        symbol = sys.argv[2].upper()
        resume_dca_plan(symbol)
        print(f"Resumed DCA for {symbol}")

    elif cmd == "remove" and len(sys.argv) >= 3:
        symbol = sys.argv[2].upper()
        remove_dca_plan(symbol)
        print(f"Removed DCA plan for {symbol}")

    elif cmd == "run":
        run_dca()

    else:
        print("Usage:")
        print("  python dca.py                         — show active plans")
        print("  python dca.py add SYMBOL AMOUNT THESIS — add a DCA plan")
        print("  python dca.py pause SYMBOL            — pause a plan")
        print("  python dca.py resume SYMBOL           — resume a plan")
        print("  python dca.py remove SYMBOL           — delete a plan")
        print("  python dca.py run                     — execute today's DCA buys")
        print()
        print("Example:")
        print("  python dca.py add MU 500 'HBM demand, sole US supplier'")
        print("  python dca.py add AMD 300 'AI GPU + data center growth'")


def _show_plans() -> None:
    plans = get_active_dca_plans()
    if not plans:
        print("No active DCA plans. Use 'python dca.py add SYMBOL AMOUNT THESIS' to create one.")
        return

    print(f"\nActive DCA Plans:")
    print(f"  {'Symbol':<8} {'Daily $':>8} {'Thesis'}")
    print(f"  {'-'*60}")
    total_daily = 0
    for p in plans:
        print(f"  {p['symbol']:<8} ${p['daily_amount']:>7,.0f} {p['thesis']}")
        exit_c = p.get("exit_criteria", "hold until thesis breaks")
        print(f"  {'':8} {'':>8} Exit: {exit_c}")
        total_daily += p["daily_amount"]
    print(f"  {'-'*60}")
    print(f"  {'Total':<8} ${total_daily:>7,.0f}/day (${total_daily * 5:,.0f}/week)")


if __name__ == "__main__":
    manage()
