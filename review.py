"""Review pending trade recommendations and approve/reject them."""

from core.config import Config
from core.broker import get_price
from data.knowledge import (
    init_db, get_pending_recommendations, update_recommendation_status, log_trade,
)

MAX_PRICE_DRIFT_PCT = 0.05


def main() -> None:
    config = Config.from_env()
    init_db()

    broker = config.create_broker()
    account = broker.get_account()

    print(f"Portfolio: equity=${account.equity:,.2f}  cash=${account.cash:,.2f}  positions={len(account.positions)}")
    for p in account.positions:
        print(f"  {p.symbol}: {p.qty} shares @ ${p.avg_cost:.2f} (P&L: ${p.unrealized_pl:,.2f})")

    pending = get_pending_recommendations()
    if not pending:
        print("\nNo pending recommendations.")
        return

    print(f"\n{len(pending)} pending recommendation(s):\n")

    for rec in pending:
        try:
            live_price = float(get_price(rec["symbol"]))
            drift = (live_price - rec["price"]) / rec["price"]
            drift_str = f"${live_price:.2f} ({drift:+.1%})"
            if abs(drift) > MAX_PRICE_DRIFT_PCT:
                drift_str += f" ⚠ STALE (>{MAX_PRICE_DRIFT_PCT:.0%} drift)"
        except Exception:
            live_price = None
            drift = 0
            drift_str = "unavailable"

        print(f"  [{rec['id']}] {rec['side'].upper()} {rec['qty']:.0f} {rec['symbol']} @ ${rec['price']:.2f}  (now: {drift_str})")
        print(f"      Confidence: {rec['confidence']:.0%}")
        print(f"      Thesis: {rec['thesis']}")
        print(f"      Exit: {rec['exit_criteria']}")
        print(f"      Scanned: {rec['timestamp'][:16]}")
        print()

    print("Options: 'a' approve all, 'r' reject all, or comma-separated IDs to approve (e.g. '1,3')")
    choice = input("> ").strip().lower()

    if choice == "r":
        for rec in pending:
            update_recommendation_status(rec["id"], "rejected")
        print("All rejected.")
        return

    if choice == "a":
        approve_ids = {rec["id"] for rec in pending}
    else:
        approve_ids = set()
        for part in choice.split(","):
            part = part.strip()
            if part.isdigit():
                approve_ids.add(int(part))

    for rec in pending:
        if rec["id"] not in approve_ids:
            update_recommendation_status(rec["id"], "rejected")
            continue

        try:
            live_price = float(get_price(rec["symbol"]))
            drift = (live_price - rec["price"]) / rec["price"]
        except Exception:
            live_price = None
            drift = 0

        if live_price and abs(drift) > MAX_PRICE_DRIFT_PCT:
            update_recommendation_status(rec["id"], "stale")
            print(f"  STALE: {rec['symbol']} moved {drift:+.1%} since scan (${rec['price']:.2f} → ${live_price:.2f}) — skipping, re-scan needed")
            continue

        try:
            if rec["side"] == "buy":
                order_id = broker.buy(rec["symbol"], rec["qty"])
            else:
                order_id = broker.sell(rec["symbol"], rec["qty"])

            fill_price = float(get_price(rec["symbol"]))

            log_trade(
                symbol=rec["symbol"],
                side=rec["side"],
                qty=rec["qty"],
                thesis=rec["thesis"],
                confidence=rec["confidence"],
                order_id=order_id,
                price=fill_price,
            )
            update_recommendation_status(rec["id"], "executed")
            print(f"  EXECUTED: {rec['side'].upper()} {rec['qty']:.0f} {rec['symbol']} @ ${fill_price:.2f} — order {order_id}")

        except ValueError as e:
            update_recommendation_status(rec["id"], "failed")
            print(f"  FAILED: {rec['symbol']} — {e}")

    account = broker.get_account()
    print(f"\nUpdated: equity=${account.equity:,.2f}  cash=${account.cash:,.2f}  positions={len(account.positions)}")


if __name__ == "__main__":
    main()
