"""Scan the market, generate trade recommendations, save to DB. Run anytime or via cron."""

from decimal import Decimal

from core.config import Config
from core.llm import get_client
from core.scanner import scan_market
from core import risk
from core.broker import get_price
from data.knowledge import (
    init_db, log_event, save_recommendation, update_recommendation_status,
    get_recent_trades, log_trade,
    count_empty_scans, log_rule_checks, get_active_alerts, trigger_alert,
    snapshot_equity,
)
from strategies.analyst import analyze


def main() -> None:
    config = Config.from_env()
    init_db()

    broker = config.create_broker()
    client = get_client(config)
    account = broker.get_account()

    positions_value = float(account.equity - account.cash)
    snapshot_equity(float(account.equity), float(account.cash), positions_value, len(account.positions))

    print("Scanning market...")
    snapshot = scan_market(fred_api_key=config.fred_api_key)
    print(snapshot)

    log_event(source="scanner", headline="Market scan", body=snapshot)

    alerts = get_active_alerts()
    if alerts:
        print(f"\nChecking {len(alerts)} price alert(s)...")
        triggered = []
        for alert in alerts:
            try:
                price = float(get_price(alert["symbol"]))
                in_zone = price <= alert["buy_below"]
                if alert["buy_above"] and in_zone:
                    in_zone = price >= alert["buy_above"]
                zone_str = f"${alert['buy_above']:.0f}-${alert['buy_below']:.0f}" if alert["buy_above"] else f"<=${alert['buy_below']:.0f}"
                if in_zone:
                    trigger_alert(alert["id"])
                    triggered.append(alert)
                    print(f"  TRIGGERED: {alert['symbol']} @ ${price:.2f} hit buy zone {zone_str}")
                    print(f"    Thesis: {alert['thesis']}")
                else:
                    print(f"  {alert['symbol']}: ${price:.2f} — waiting for {zone_str}")
            except Exception:
                print(f"  {alert['symbol']}: price unavailable")

        if triggered:
            alert_text = "\n".join(
                f"PRICE ALERT TRIGGERED: {a['symbol']} is in buy zone. Thesis: {a['thesis']}"
                for a in triggered
            )
            snapshot = snapshot + "\n\n### Price Alerts\n" + alert_text

    macro_check = risk.check_macro_shock()
    if not macro_check.allowed:
        print(f"\n  HALTED: {macro_check.reason}")
        return
    print(f"  Macro: {macro_check.reason}")

    regime_check = risk.check_market_regime()
    if not regime_check.allowed:
        print(f"\n  HALTED: {regime_check.reason}")
        return
    print(f"  Regime: {regime_check.reason}")

    print("\nAnalyzing opportunities...")
    result = analyze(client, snapshot, account, regime=regime_check.regime)
    print(f"\nAssessment: {result.summary}")

    if not result.theses:
        log_event(source="scan_result", headline="Empty scan", body="0")
        print("No trades recommended. Standing pat.")
        return

    starting_equity = account.equity
    peak_equity = Decimal(str(config.starting_cash))
    recent_trades = get_recent_trades(limit=10)

    drawdown_check = risk.check_portfolio_drawdown(account, peak_equity)
    if not drawdown_check.allowed:
        print(f"\n  HALTED: {drawdown_check.reason}")
        return

    streak_check = risk.check_losing_streak(recent_trades)
    half_size = not streak_check.allowed
    if half_size:
        print(f"\n  WARNING: {streak_check.reason}")

    rate_rotation = "RATE ROTATION" in macro_check.reason
    if rate_rotation:
        print("  RATE ROTATION: halving position sizes for semiconductor names")

    neutral_regime = regime_check.regime == "neutral"
    if neutral_regime:
        print("  NEUTRAL REGIME: halving position sizes, favoring ETFs")

    dry_scans = count_empty_scans()
    confidence_floor = 0.55 if dry_scans >= 5 else 0.60
    if dry_scans >= 5:
        print(f"  SAFETY VALVE: {dry_scans} consecutive dry scans — lowering confidence threshold to {confidence_floor:.0%}")

    executed = 0

    for thesis in result.theses:
        effective_qty = thesis.qty
        if half_size:
            effective_qty = effective_qty // 2
        if neutral_regime:
            effective_qty = effective_qty // 2
        if rate_rotation and risk.THEME_MAP.get(thesis.symbol) == "AI":
            effective_qty = effective_qty // 2
        if effective_qty < 1:
            continue

        max_qty = risk.max_position_qty(thesis.price, account)
        if effective_qty > max_qty:
            original = effective_qty
            effective_qty = max_qty
            if effective_qty < 1:
                print(f"  {thesis.symbol}: skipped — even 1 share exceeds 5% of equity")
                continue
            print(f"  {thesis.symbol}: auto-sized {original} → {effective_qty} shares to fit 5% cap")

        from core.calendar import days_until_fomc
        fomc_days = days_until_fomc()
        if thesis.side == "buy" and fomc_days is not None and fomc_days <= risk.FOMC_REDUCTION_DAYS:
            fomc_max = risk.max_position_qty(thesis.price, account, cap=risk.FOMC_MAX_ALLOCATION_PCT)
            if effective_qty > fomc_max:
                effective_qty = fomc_max
                if effective_qty < 1:
                    print(f"  {thesis.symbol}: skipped — FOMC in {fomc_days}d, even 1 share exceeds 3% cap")
                    continue
                print(f"  {thesis.symbol}: auto-sized to {effective_qty} shares for pre-FOMC 3% cap")

        size_check = risk.check_position_size(
            thesis.symbol, effective_qty, thesis.price, account,
        )
        loss_check = risk.check_daily_loss(account, starting_equity)
        cash_check = risk.check_cash_reserve(effective_qty, thesis.price, account)
        theme_check = risk.check_theme_concentration(
            thesis.symbol, effective_qty, thesis.price, account,
        )

        checks: list[tuple[str, bool, str]] = [
            ("position_size", size_check.allowed, size_check.reason),
            ("daily_loss", loss_check.allowed, loss_check.reason),
            ("cash_reserve", cash_check.allowed or thesis.side != "buy", cash_check.reason),
            ("theme_concentration", theme_check.allowed or thesis.side != "buy", theme_check.reason),
        ]

        if thesis.side == "buy":
            extension_check = risk.check_momentum_extension(thesis.symbol)
            checks.append(("momentum_extension", extension_check.allowed, extension_check.reason))

            order_value = Decimal(str(effective_qty)) * thesis.price
            alloc_pct = order_value / account.equity
            fomc_check = risk.check_fomc_gate(executed, alloc_pct)
            checks.append(("fomc_gate", fomc_check.allowed, fomc_check.reason))

        conf_ok = thesis.confidence >= confidence_floor
        checks.append(("confidence", conf_ok, f"{thesis.confidence:.0%} vs {confidence_floor:.0%} floor"))

        blocked_by = None
        for rule_name, passed, reason in checks:
            if not passed:
                blocked_by = rule_name
                break

        log_rule_checks(thesis.symbol, checks, blocked_by)

        if blocked_by:
            fail_reason = next(r for n, p, r in checks if n == blocked_by)
            print(f"  {thesis.symbol}: blocked by {blocked_by} — {fail_reason}")
            continue

        thesis.qty = effective_qty

        regime = regime_check.regime

        rec_id = save_recommendation(
            symbol=thesis.symbol,
            side=thesis.side,
            qty=thesis.qty,
            price=float(thesis.price),
            confidence=thesis.confidence,
            thesis=thesis.thesis,
            exit_criteria=thesis.exit_criteria,
            scan_summary=result.summary,
            confidence_breakdown=thesis.confidence_breakdown,
            trade_type=thesis.trade_type,
            catalyst_tier=thesis.catalyst_tier,
            entry_trigger=thesis.entry_trigger,
            regime=regime,
        )

        try:
            if thesis.side == "buy":
                order_id = broker.buy(thesis.symbol, thesis.qty)
            else:
                order_id = broker.sell(thesis.symbol, thesis.qty)

            fill_price = float(get_price(thesis.symbol))

            log_trade(
                symbol=thesis.symbol,
                side=thesis.side,
                qty=thesis.qty,
                thesis=thesis.thesis,
                confidence=thesis.confidence,
                order_id=order_id,
                price=fill_price,
                confidence_breakdown=thesis.confidence_breakdown,
                trade_type=thesis.trade_type,
                catalyst_tier=thesis.catalyst_tier,
                entry_trigger=thesis.entry_trigger,
                exit_criteria=thesis.exit_criteria,
                regime=regime,
                market_snapshot=result.summary,
            )
            update_recommendation_status(rec_id, "executed")
            executed += 1

            bd = thesis.confidence_breakdown
            score_str = " + ".join(f"{k}:{v}" for k, v in bd.items()) if bd else ""
            tag = f"[{thesis.trade_type}|{thesis.catalyst_tier}|{thesis.strategy_bucket}]"
            print(f"  EXECUTED: {thesis.side.upper()} {thesis.qty} {thesis.symbol} @ ${fill_price:.2f} ({thesis.confidence:.0%} = {score_str}) {tag}")
            print(f"    Entry: {thesis.entry_trigger}")
            print(f"    Catalyst: {thesis.catalyst} | Hold: {thesis.holding_period}")

        except Exception as e:
            update_recommendation_status(rec_id, "failed")
            print(f"  FAILED: {thesis.symbol} — {e}")

    log_event(source="scan_result", headline=f"{executed} executed", body=str(executed))

    account = broker.get_account()
    print(f"\n{executed} trade(s) executed.")
    print(f"Portfolio: equity=${account.equity:,.2f}  cash=${account.cash:,.2f}  positions={len(account.positions)}")


if __name__ == "__main__":
    main()
