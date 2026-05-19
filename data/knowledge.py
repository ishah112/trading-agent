import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

DB_PATH = Path(__file__).parent.parent / "knowledge.db"


def _get_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


def init_db() -> None:
    conn = _get_conn()
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS account (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            cash REAL NOT NULL,
            starting_equity REAL NOT NULL
        );

        CREATE TABLE IF NOT EXISTS positions (
            symbol TEXT PRIMARY KEY,
            qty REAL NOT NULL DEFAULT 0,
            avg_cost REAL NOT NULL DEFAULT 0,
            opened_at TEXT NOT NULL DEFAULT (datetime('now'))
        );

        CREATE TABLE IF NOT EXISTS orders (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            order_id TEXT UNIQUE NOT NULL,
            timestamp TEXT NOT NULL DEFAULT (datetime('now')),
            symbol TEXT NOT NULL,
            side TEXT NOT NULL,
            qty REAL NOT NULL,
            price REAL NOT NULL,
            status TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            timestamp TEXT NOT NULL,
            source TEXT NOT NULL,
            headline TEXT NOT NULL,
            body TEXT,
            symbols TEXT,
            metadata TEXT
        );

        CREATE TABLE IF NOT EXISTS trades (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            timestamp TEXT NOT NULL,
            symbol TEXT NOT NULL,
            side TEXT NOT NULL,
            qty REAL NOT NULL,
            price REAL,
            order_id TEXT,
            thesis TEXT,
            confidence REAL,
            outcome_pl REAL,
            outcome_notes TEXT
        );

        CREATE TABLE IF NOT EXISTS learnings (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            timestamp TEXT NOT NULL,
            trade_id INTEGER REFERENCES trades(id),
            predicted_direction TEXT,
            actual_direction TEXT,
            lesson TEXT
        );

        CREATE TABLE IF NOT EXISTS rule_checks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            timestamp TEXT NOT NULL,
            symbol TEXT NOT NULL,
            rule_name TEXT NOT NULL,
            passed INTEGER NOT NULL,
            reason TEXT NOT NULL,
            blocked INTEGER NOT NULL DEFAULT 0
        );

        CREATE TABLE IF NOT EXISTS equity_snapshots (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            timestamp TEXT NOT NULL,
            equity REAL NOT NULL,
            cash REAL NOT NULL,
            positions_value REAL NOT NULL,
            num_positions INTEGER NOT NULL
        );

        CREATE TABLE IF NOT EXISTS price_alerts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            symbol TEXT NOT NULL,
            buy_below REAL NOT NULL,
            buy_above REAL,
            thesis TEXT NOT NULL,
            created_at TEXT NOT NULL,
            triggered_at TEXT,
            status TEXT NOT NULL DEFAULT 'watching'
        );

        CREATE TABLE IF NOT EXISTS dca_plans (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            symbol TEXT NOT NULL UNIQUE,
            daily_amount REAL NOT NULL,
            thesis TEXT NOT NULL,
            exit_criteria TEXT NOT NULL DEFAULT 'hold until thesis breaks',
            created_at TEXT NOT NULL,
            paused INTEGER NOT NULL DEFAULT 0
        );

        CREATE TABLE IF NOT EXISTS recommendations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            timestamp TEXT NOT NULL,
            symbol TEXT NOT NULL,
            side TEXT NOT NULL,
            qty REAL NOT NULL,
            price REAL NOT NULL,
            confidence REAL NOT NULL,
            thesis TEXT NOT NULL,
            exit_criteria TEXT NOT NULL,
            scan_summary TEXT,
            status TEXT NOT NULL DEFAULT 'pending'
        );
    """)

    # Migrate: add columns for full decision context (safe to re-run — ignores if exists)
    migrations = [
        "ALTER TABLE trades ADD COLUMN confidence_breakdown TEXT",
        "ALTER TABLE trades ADD COLUMN trade_type TEXT",
        "ALTER TABLE trades ADD COLUMN catalyst_tier TEXT",
        "ALTER TABLE trades ADD COLUMN entry_trigger TEXT",
        "ALTER TABLE trades ADD COLUMN exit_criteria TEXT",
        "ALTER TABLE trades ADD COLUMN regime TEXT",
        "ALTER TABLE trades ADD COLUMN market_snapshot TEXT",
        "ALTER TABLE recommendations ADD COLUMN confidence_breakdown TEXT",
        "ALTER TABLE recommendations ADD COLUMN trade_type TEXT",
        "ALTER TABLE recommendations ADD COLUMN catalyst_tier TEXT",
        "ALTER TABLE recommendations ADD COLUMN entry_trigger TEXT",
        "ALTER TABLE recommendations ADD COLUMN regime TEXT",
        "ALTER TABLE dca_plans ADD COLUMN exit_criteria TEXT NOT NULL DEFAULT 'hold until thesis breaks'",
    ]
    for sql in migrations:
        try:
            conn.execute(sql)
        except sqlite3.OperationalError:
            pass
    conn.commit()
    conn.close()


def log_event(source: str, headline: str, body: str | None = None,
              symbols: list[str] | None = None, metadata: dict | None = None) -> int:
    conn = _get_conn()
    cur = conn.execute(
        "INSERT INTO events (timestamp, source, headline, body, symbols, metadata) VALUES (?, ?, ?, ?, ?, ?)",
        (
            datetime.now(timezone.utc).isoformat(),
            source,
            headline,
            body,
            json.dumps(symbols) if symbols else None,
            json.dumps(metadata) if metadata else None,
        ),
    )
    conn.commit()
    event_id = cur.lastrowid
    conn.close()
    return event_id


def log_trade(symbol: str, side: str, qty: float, thesis: str,
              confidence: float, order_id: str | None = None,
              price: float | None = None,
              confidence_breakdown: dict | None = None,
              trade_type: str | None = None,
              catalyst_tier: str | None = None,
              entry_trigger: str | None = None,
              exit_criteria: str | None = None,
              regime: str | None = None,
              market_snapshot: str | None = None) -> int:
    conn = _get_conn()
    cur = conn.execute(
        "INSERT INTO trades (timestamp, symbol, side, qty, price, order_id, thesis, confidence, "
        "confidence_breakdown, trade_type, catalyst_tier, entry_trigger, exit_criteria, regime, market_snapshot) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            datetime.now(timezone.utc).isoformat(),
            symbol, side, qty, price, order_id, thesis, confidence,
            json.dumps(confidence_breakdown) if confidence_breakdown else None,
            trade_type, catalyst_tier, entry_trigger, exit_criteria, regime, market_snapshot,
        ),
    )
    conn.commit()
    trade_id = cur.lastrowid
    conn.close()
    return trade_id


def record_outcome(trade_id: int, outcome_pl: float, notes: str) -> None:
    conn = _get_conn()
    conn.execute(
        "UPDATE trades SET outcome_pl = ?, outcome_notes = ? WHERE id = ?",
        (outcome_pl, notes, trade_id),
    )
    conn.commit()
    conn.close()


def get_recent_trades(limit: int = 20) -> list[dict]:
    conn = _get_conn()
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        "SELECT * FROM trades ORDER BY timestamp DESC LIMIT ?", (limit,)
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def save_recommendation(symbol: str, side: str, qty: float, price: float,
                        confidence: float, thesis: str, exit_criteria: str,
                        scan_summary: str,
                        confidence_breakdown: dict | None = None,
                        trade_type: str | None = None,
                        catalyst_tier: str | None = None,
                        entry_trigger: str | None = None,
                        regime: str | None = None) -> int:
    conn = _get_conn()
    cur = conn.execute(
        "INSERT INTO recommendations (timestamp, symbol, side, qty, price, confidence, thesis, exit_criteria, scan_summary, "
        "confidence_breakdown, trade_type, catalyst_tier, entry_trigger, regime) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            datetime.now(timezone.utc).isoformat(),
            symbol, side, qty, price, confidence, thesis, exit_criteria, scan_summary,
            json.dumps(confidence_breakdown) if confidence_breakdown else None,
            trade_type, catalyst_tier, entry_trigger, regime,
        ),
    )
    conn.commit()
    rec_id = cur.lastrowid
    conn.close()
    return rec_id


def get_pending_recommendations() -> list[dict]:
    conn = _get_conn()
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        "SELECT * FROM recommendations WHERE status = 'pending' ORDER BY confidence DESC"
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def update_recommendation_status(rec_id: int, status: str) -> None:
    conn = _get_conn()
    conn.execute(
        "UPDATE recommendations SET status = ? WHERE id = ?", (status, rec_id),
    )
    conn.commit()
    conn.close()


def log_rule_checks(symbol: str, checks: list[tuple[str, bool, str]], blocked_by: str | None = None) -> None:
    """Log all rule check results for a symbol. blocked_by is the rule that caused rejection."""
    conn = _get_conn()
    ts = datetime.now(timezone.utc).isoformat()
    for rule_name, passed, reason in checks:
        conn.execute(
            "INSERT INTO rule_checks (timestamp, symbol, rule_name, passed, reason, blocked) VALUES (?, ?, ?, ?, ?, ?)",
            (ts, symbol, rule_name, int(passed), reason, int(rule_name == blocked_by)),
        )
    conn.commit()
    conn.close()


def get_rule_check_summary(days: int = 30) -> dict:
    """Aggregate rule check stats over the last N days."""
    conn = _get_conn()
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        "SELECT rule_name, "
        "  COUNT(*) as total, "
        "  SUM(passed) as passed, "
        "  SUM(blocked) as blocked "
        "FROM rule_checks "
        "WHERE timestamp > datetime('now', ?)"
        "GROUP BY rule_name",
        (f"-{days} days",),
    ).fetchall()
    conn.close()
    return {r["rule_name"]: dict(r) for r in rows}


def get_trades_per_week(weeks: int = 4) -> list[dict]:
    """Return trade count per week for overtrading detection."""
    conn = _get_conn()
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        "SELECT strftime('%Y-W%W', timestamp) as week, COUNT(*) as count "
        "FROM trades "
        "WHERE timestamp > datetime('now', ?) AND (trade_type IS NULL OR trade_type != 'dca') "
        "GROUP BY week ORDER BY week DESC",
        (f"-{weeks * 7} days",),
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def snapshot_equity(equity: float, cash: float, positions_value: float, num_positions: int) -> None:
    conn = _get_conn()
    conn.execute(
        "INSERT INTO equity_snapshots (timestamp, equity, cash, positions_value, num_positions) VALUES (?, ?, ?, ?, ?)",
        (datetime.now(timezone.utc).isoformat(), equity, cash, positions_value, num_positions),
    )
    conn.commit()
    conn.close()


def get_equity_history() -> list[dict]:
    conn = _get_conn()
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        "SELECT * FROM equity_snapshots ORDER BY timestamp ASC"
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def add_price_alert(symbol: str, buy_below: float, thesis: str, buy_above: float | None = None) -> int:
    conn = _get_conn()
    cur = conn.execute(
        "INSERT INTO price_alerts (symbol, buy_below, buy_above, thesis, created_at) VALUES (?, ?, ?, ?, ?)",
        (symbol, buy_below, buy_above, thesis, datetime.now(timezone.utc).isoformat()),
    )
    conn.commit()
    alert_id = cur.lastrowid
    conn.close()
    return alert_id


def get_active_alerts() -> list[dict]:
    conn = _get_conn()
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        "SELECT * FROM price_alerts WHERE status = 'watching' ORDER BY symbol"
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def trigger_alert(alert_id: int) -> None:
    conn = _get_conn()
    conn.execute(
        "UPDATE price_alerts SET status = 'triggered', triggered_at = ? WHERE id = ?",
        (datetime.now(timezone.utc).isoformat(), alert_id),
    )
    conn.commit()
    conn.close()


def dismiss_alert(alert_id: int) -> None:
    conn = _get_conn()
    conn.execute(
        "UPDATE price_alerts SET status = 'dismissed' WHERE id = ?", (alert_id,),
    )
    conn.commit()
    conn.close()


def count_empty_scans(lookback: int = 5) -> int:
    """Count recent scans that produced zero recommendations."""
    conn = _get_conn()
    rows = conn.execute(
        "SELECT body FROM events WHERE source = 'scan_result' ORDER BY timestamp DESC LIMIT ?",
        (lookback,),
    ).fetchall()
    conn.close()
    count = 0
    for (body,) in rows:
        if body == "0":
            count += 1
        else:
            break
    return count


def get_recent_learnings(limit: int = 10) -> list[dict]:
    conn = _get_conn()
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        "SELECT * FROM learnings ORDER BY timestamp DESC LIMIT ?", (limit,)
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def add_dca_plan(symbol: str, daily_amount: float, thesis: str, exit_criteria: str = "hold until thesis breaks") -> int:
    conn = _get_conn()
    cur = conn.execute(
        "INSERT OR REPLACE INTO dca_plans (symbol, daily_amount, thesis, exit_criteria, created_at) VALUES (?, ?, ?, ?, ?)",
        (symbol.upper(), daily_amount, thesis, exit_criteria, datetime.now(timezone.utc).isoformat()),
    )
    conn.commit()
    plan_id = cur.lastrowid
    conn.close()
    return plan_id


def get_active_dca_plans() -> list[dict]:
    conn = _get_conn()
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        "SELECT * FROM dca_plans WHERE paused = 0 ORDER BY symbol"
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def pause_dca_plan(symbol: str) -> None:
    conn = _get_conn()
    conn.execute("UPDATE dca_plans SET paused = 1 WHERE symbol = ?", (symbol.upper(),))
    conn.commit()
    conn.close()


def resume_dca_plan(symbol: str) -> None:
    conn = _get_conn()
    conn.execute("UPDATE dca_plans SET paused = 0 WHERE symbol = ?", (symbol.upper(),))
    conn.commit()
    conn.close()


def remove_dca_plan(symbol: str) -> None:
    conn = _get_conn()
    conn.execute("DELETE FROM dca_plans WHERE symbol = ?", (symbol.upper(),))
    conn.commit()
    conn.close()
