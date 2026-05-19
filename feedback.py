"""Review past trades, record P&L, extract learnings."""

from core.config import Config
from core.llm import get_client
from data.knowledge import init_db
from strategies.feedback import (
    evaluate_trades,
    print_performance_summary,
    print_rule_violation_summary,
    print_overtrading_check,
    print_entry_quality,
)


def main() -> None:
    config = Config.from_env()
    init_db()

    broker = config.create_broker()
    client = get_client(config)
    account = broker.get_account()

    print(f"Portfolio: equity=${account.equity:,.2f}  cash=${account.cash:,.2f}\n")

    reviews = evaluate_trades(client, broker)

    if reviews:
        correct = sum(1 for r in reviews if r["verdict"] == "correct")
        total = len(reviews)
        print(f"Score: {correct}/{total} correct ({correct/total:.0%} hit rate)")

    print_performance_summary()
    print_rule_violation_summary()
    print_overtrading_check()
    print_entry_quality()


if __name__ == "__main__":
    main()
