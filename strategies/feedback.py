"""Feedback loop — evaluate past trades, record outcomes, extract learnings."""

import json
import time

import anthropic

from core.broker import BaseBroker, get_price
from core.llm import DEFAULT_MODEL
from data.knowledge import get_recent_trades, record_outcome, _get_conn, get_rule_check_summary, get_trades_per_week

REVIEW_PROMPT = """\
You are reviewing past trade outcomes to extract learnings. Each trade includes:
- The original thesis and confidence breakdown (macro/sector/momentum/fundamentals/catalyst weights)
- Trade classification (alpha = company-specific, beta = macro/sector exposure)
- Catalyst tier (tier_1 = high conviction, tier_2 = moderate, tier_3 = narrative-only)
- Entry trigger (the specific condition that justified entry)
- Exit criteria (the planned exit strategy with dollar levels)
- Market regime at entry (bullish/neutral/bearish)

For each trade, evaluate:
1. Was the thesis correct? (correct / partially_correct / wrong)
2. Did the entry trigger fire correctly, or was it premature/late?
3. Was the confidence score justified given what happened?
4. What actually happened and why?
5. A concise, actionable lesson for future trades

Use the submit_reviews tool with your evaluations.
"""


REVIEW_TOOL = {
    "name": "submit_reviews",
    "description": "Submit trade outcome reviews and learnings.",
    "input_schema": {
        "type": "object",
        "properties": {
            "reviews": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "trade_id": {"type": "integer"},
                        "verdict": {"type": "string", "enum": ["correct", "partially_correct", "wrong"]},
                        "entry_quality": {"type": "string", "enum": ["good", "premature", "late"]},
                        "confidence_justified": {"type": "boolean"},
                        "actual_outcome": {"type": "string"},
                        "lesson": {"type": "string"},
                    },
                    "required": ["trade_id", "verdict", "entry_quality", "confidence_justified", "actual_outcome", "lesson"],
                },
            },
        },
        "required": ["reviews"],
    },
}


def _extract_json(text: str) -> dict:
    import re
    match = re.search(r"```(?:json)?\s*(.*?)\s*```", text, re.DOTALL)
    if match:
        text = match.group(1)
    return json.loads(text.strip())


def evaluate_trades(client: anthropic.Anthropic, broker: BaseBroker) -> list[dict]:
    trades = get_recent_trades(limit=20)
    unreviewed = [t for t in trades if t["outcome_pl"] is None and t["order_id"] and t.get("trade_type") != "dca"]

    if not unreviewed:
        print("No trades to review.")
        return []

    trade_summaries = []
    for t in unreviewed:
        try:
            current_price = float(get_price(t["symbol"]))
        except (ValueError, KeyError, Exception):
            continue

        entry_price = t["price"]
        if t["side"] == "buy":
            pl = (current_price - entry_price) * t["qty"]
        else:
            pl = (entry_price - current_price) * t["qty"]

        record_outcome(t["id"], round(pl, 2), f"current price: ${current_price:.2f}")

        bd = t.get("confidence_breakdown")
        if bd and isinstance(bd, str):
            bd = json.loads(bd)
        bd_str = " + ".join(f"{k}:{v}" for k, v in bd.items()) if bd else "n/a"

        trade_summaries.append(
            f"Trade #{t['id']}: {t['side']} {t['qty']} {t['symbol']} @ ${entry_price:.2f} "
            f"(now ${current_price:.2f}, P&L: ${pl:+,.2f})\n"
            f"  Thesis: {t['thesis']}\n"
            f"  Confidence: {t['confidence']} ({bd_str})\n"
            f"  Type: {t.get('trade_type', 'n/a')} | Catalyst: {t.get('catalyst_tier', 'n/a')}\n"
            f"  Entry trigger: {t.get('entry_trigger', 'n/a')}\n"
            f"  Exit criteria: {t.get('exit_criteria', 'n/a')}\n"
            f"  Regime at entry: {t.get('regime', 'n/a')}"
        )

    if not trade_summaries:
        print("No trades with price data to review.")
        return []

    print(f"Reviewing {len(trade_summaries)} trade(s)...\n")

    for attempt in range(3):
        try:
            response = client.messages.create(
                model=DEFAULT_MODEL,
                max_tokens=4096,
                timeout=120.0,
                system=[{"type": "text", "text": REVIEW_PROMPT, "cache_control": {"type": "ephemeral"}}],
                tools=[REVIEW_TOOL],
                tool_choice={"type": "tool", "name": "submit_reviews"},
                messages=[{"role": "user", "content": "\n\n".join(trade_summaries)}],
            )
            break
        except (anthropic.APITimeoutError, anthropic.APIConnectionError) as e:
            if attempt == 2:
                raise
            print(f"  API timeout (attempt {attempt + 1}/3), retrying in 10s...")
            time.sleep(10)

    tool_block = next((b for b in response.content if b.type == "tool_use"), None)
    if tool_block:
        raw = tool_block.input
    else:
        raw = _extract_json(response.content[0].text)

    trade_by_id = {t["id"]: t for t in unreviewed}

    conn = _get_conn()
    for review in raw.get("reviews", []):
        conn.execute(
            "INSERT INTO learnings (timestamp, trade_id, predicted_direction, actual_direction, lesson) "
            "VALUES (datetime('now'), ?, ?, ?, ?)",
            (
                review["trade_id"],
                review["verdict"],
                review["actual_outcome"],
                review["lesson"],
            ),
        )
        t = trade_by_id.get(review["trade_id"], {})
        sym = t.get("symbol", "???")
        entry_q = review.get("entry_quality", "")
        conf_ok = review.get("confidence_justified", "")
        print(f"  {sym} (#{review['trade_id']}): {review['verdict']} (entry: {entry_q}, confidence justified: {conf_ok})")
        print(f"    {review['lesson']}\n")
    conn.commit()
    conn.close()

    return raw.get("reviews", [])


def print_performance_summary() -> None:
    """Print win rate, average win/loss, and profit factor from completed trades."""
    trades = get_recent_trades(limit=100)
    closed = [t for t in trades if t["outcome_pl"] is not None]

    if not closed:
        print("No completed trades to summarize.")
        return

    wins = [t for t in closed if t["outcome_pl"] > 0]
    losses = [t for t in closed if t["outcome_pl"] < 0]
    breakeven = [t for t in closed if t["outcome_pl"] == 0]

    total_won = sum(t["outcome_pl"] for t in wins)
    total_lost = sum(abs(t["outcome_pl"]) for t in losses)
    net_pl = sum(t["outcome_pl"] for t in closed)

    win_rate = len(wins) / len(closed) if closed else 0
    avg_win = total_won / len(wins) if wins else 0
    avg_loss = total_lost / len(losses) if losses else 0
    profit_factor = total_won / total_lost if total_lost > 0 else float("inf")

    print(f"\n{'='*40}")
    print(f"PERFORMANCE SUMMARY ({len(closed)} trades)")
    print(f"{'='*40}")
    print(f"  Win rate:      {win_rate:.0%} ({len(wins)}W / {len(losses)}L / {len(breakeven)}BE)")
    print(f"  Net P&L:       ${net_pl:+,.2f}")
    print(f"  Avg win:       ${avg_win:+,.2f}")
    print(f"  Avg loss:      ${avg_loss:,.2f}")
    print(f"  Profit factor: {profit_factor:.2f}")

    if win_rate < 0.4 and len(closed) >= 5:
        print(f"  ⚠ Win rate below 40% — consider tightening entry criteria")
    if avg_loss > avg_win * 1.5 and losses:
        print(f"  ⚠ Avg loss > 1.5x avg win — tighten stop losses")
    print(f"{'='*40}")


def print_rule_violation_summary() -> None:
    """Show which rules block trades most often."""
    stats = get_rule_check_summary(days=30)
    if not stats:
        print("\nNo rule check data yet.")
        return

    print(f"\n{'='*40}")
    print("RULE VIOLATION REPORT (last 30 days)")
    print(f"{'='*40}")

    total_evals = 0
    total_blocks = 0
    for rule, s in sorted(stats.items(), key=lambda x: x[1]["blocked"], reverse=True):
        total = s["total"]
        passed = s["passed"]
        blocked = s["blocked"]
        fail_rate = (total - passed) / total if total else 0
        total_evals += total
        total_blocks += blocked
        status = f"  BLOCKED {blocked}x" if blocked else ""
        print(f"  {rule:<25} {passed}/{total} passed ({fail_rate:.0%} fail){status}")

    if total_evals:
        clean_pct = (total_evals - total_blocks) / total_evals
        print(f"\n  Rule compliance rate: {clean_pct:.0%}")
        if clean_pct < 0.8:
            print(f"  ⚠ >20% of evaluations hit violations — review failing rules")
    print(f"{'='*40}")


def print_overtrading_check() -> None:
    """Warn if trading frequency is too high."""
    weeks = get_trades_per_week(weeks=4)
    if not weeks:
        print("\nNo trade history for overtrading check.")
        return

    print(f"\n{'='*40}")
    print("TRADING FREQUENCY (last 4 weeks)")
    print(f"{'='*40}")
    for w in weeks:
        flag = " ⚠ HIGH" if w["count"] > 6 else ""
        print(f"  {w['week']}: {w['count']} trades{flag}")

    avg = sum(w["count"] for w in weeks) / len(weeks)
    print(f"\n  Avg: {avg:.1f} trades/week (target: 3-6)")
    if avg > 6:
        print(f"  ⚠ Overtrading detected — tighten entry criteria or raise confidence floor")
    print(f"{'='*40}")


def print_entry_quality() -> None:
    """Check how many trades went negative immediately (within entry P&L)."""
    trades = get_recent_trades(limit=50)
    closed = [t for t in trades if t["outcome_pl"] is not None and t["price"]]

    if not closed:
        print("\nNo trades for entry quality analysis.")
        return

    immediate_losers = 0
    total_checked = 0
    for t in closed:
        try:
            current_price = float(get_price(t["symbol"]))
        except (ValueError, Exception):
            continue
        total_checked += 1
        entry = t["price"]
        if t["side"] == "buy" and current_price < entry * 0.97:
            immediate_losers += 1
        elif t["side"] == "sell" and current_price > entry * 1.03:
            immediate_losers += 1

    if not total_checked:
        return

    bad_entry_rate = immediate_losers / total_checked
    print(f"\n{'='*40}")
    print("ENTRY QUALITY")
    print(f"{'='*40}")
    print(f"  Trades checked: {total_checked}")
    print(f"  Immediate losers (>3% against): {immediate_losers} ({bad_entry_rate:.0%})")
    if bad_entry_rate > 0.4:
        print(f"  ⚠ >40% bad entries — entries are too loose, tighten triggers")
    elif bad_entry_rate < 0.2:
        print(f"  Entry quality is solid")
    print(f"{'='*40}")
