"""Trading agent: ingest an event, analyze it, risk-check, and execute or skip."""

from core.config import Config
from core.llm import get_client
from core import risk
from data.knowledge import init_db, log_event, log_trade
from strategies.analyst import analyze


def run(event_text: str) -> None:
    config = Config.from_env()
    init_db()

    broker = config.create_broker()
    client = get_client(config)
    account = broker.get_account()

    print(f"\n{'='*60}")
    print(f"PORTFOLIO  equity=${account.equity:,.2f}  cash=${account.cash:,.2f}  positions={len(account.positions)}")
    print(f"{'='*60}")

    log_event(source="manual", headline=event_text)

    regime_check = risk.check_market_regime()
    if not regime_check.allowed:
        print(f"\n  HALTED: {regime_check.reason}")
        return
    print(f"  Regime: {regime_check.reason}")

    print(f"\nEVENT: {event_text}")
    print("\nAnalyzing...")
    result = analyze(client, event_text, account, regime=regime_check.regime)

    print(f"\nASSESSMENT: {result.summary}")

    if not result.theses:
        print("\nNo trades recommended. Standing pat.")
        return

    neutral_regime = regime_check.regime == "neutral"
    starting_equity = account.equity

    for thesis in result.theses:
        effective_qty = thesis.qty
        if neutral_regime:
            effective_qty = effective_qty // 2
        if effective_qty < 1:
            continue

        max_qty = risk.max_position_qty(thesis.price, account)
        if effective_qty > max_qty:
            effective_qty = max_qty
            if effective_qty < 1:
                print(f"  {thesis.symbol}: skipped — even 1 share exceeds 5% of equity")
                continue
            print(f"  {thesis.symbol}: auto-sized to {effective_qty} shares to fit 5% cap")

        tag = f"[{thesis.trade_type}|{thesis.catalyst_tier}]"
        print(f"\n--- TRADE THESIS {tag} ---")
        print(f"  {thesis.side.upper()} {effective_qty} {thesis.symbol} @ ${thesis.price}")
        bd = thesis.confidence_breakdown
        score_str = " + ".join(f"{k}:{v}" for k, v in bd.items()) if bd else ""
        print(f"  Confidence: {thesis.confidence:.0%} ({score_str})")
        print(f"  Entry: {thesis.entry_trigger}")
        print(f"  Catalyst: {thesis.catalyst}")
        print(f"  Hold: {thesis.holding_period}")
        print(f"  Thesis: {thesis.thesis}")
        print(f"  Exit: {thesis.exit_criteria}")

        size_check = risk.check_position_size(
            thesis.symbol, effective_qty, thesis.price, account,
        )
        loss_check = risk.check_daily_loss(account, starting_equity)
        cash_check = risk.check_cash_reserve(effective_qty, thesis.price, account)

        if not size_check.allowed:
            print(f"  BLOCKED by risk: {size_check.reason}")
            continue
        if not loss_check.allowed:
            print(f"  BLOCKED by risk: {loss_check.reason}")
            continue
        if not cash_check.allowed and thesis.side == "buy":
            print(f"  BLOCKED by risk: {cash_check.reason}")
            continue

        if thesis.side == "buy":
            extension_check = risk.check_momentum_extension(thesis.symbol)
            if not extension_check.allowed:
                print(f"  BLOCKED by risk: {extension_check.reason}")
                continue

        theme_check = risk.check_theme_concentration(
            thesis.symbol, effective_qty, thesis.price, account,
        )
        if not theme_check.allowed and thesis.side == "buy":
            print(f"  BLOCKED by risk: {theme_check.reason}")
            continue

        if thesis.confidence < 0.6:
            print(f"  SKIPPED: confidence {thesis.confidence:.0%} below 60% threshold")
            continue

        confirm = input(f"  Execute? (y/n): ").strip().lower()
        if confirm != "y":
            print("  Skipped by user.")
            continue

        thesis.qty = effective_qty

        if thesis.side == "buy":
            order_id = broker.buy(thesis.symbol, thesis.qty)
        else:
            order_id = broker.sell(thesis.symbol, thesis.qty)

        log_trade(
            symbol=thesis.symbol,
            side=thesis.side,
            qty=thesis.qty,
            thesis=thesis.thesis,
            confidence=thesis.confidence,
            order_id=order_id,
            price=float(thesis.price),
        )

        print(f"  EXECUTED: order {order_id}")

    account = broker.get_account()
    print(f"\n{'='*60}")
    print(f"UPDATED  equity=${account.equity:,.2f}  cash=${account.cash:,.2f}  positions={len(account.positions)}")
    for p in account.positions:
        print(f"  {p.symbol}: {p.qty} shares @ ${p.avg_cost:.2f} (P&L: ${p.unrealized_pl:,.2f})")
    print(f"{'='*60}")


if __name__ == "__main__":
    import sys
    if len(sys.argv) > 1:
        run(" ".join(sys.argv[1:]))
    else:
        event = input("Enter market event: ")
        run(event)
