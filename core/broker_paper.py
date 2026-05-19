from datetime import datetime, timezone
from decimal import Decimal
from uuid import uuid4

from core.broker import BaseBroker, AccountInfo, Position, get_price
from data.knowledge import _get_conn, init_db


class PaperBroker(BaseBroker):
    def __init__(self, starting_cash: float = 100_000.0) -> None:
        init_db()
        conn = _get_conn()
        row = conn.execute("SELECT cash FROM account LIMIT 1").fetchone()
        if row is None:
            conn.execute(
                "INSERT INTO account (cash, starting_equity) VALUES (?, ?)",
                (starting_cash, starting_cash),
            )
            conn.commit()
        conn.close()

    def get_account(self) -> AccountInfo:
        conn = _get_conn()
        cash = Decimal(str(conn.execute("SELECT cash FROM account").fetchone()[0]))

        rows = conn.execute(
            "SELECT symbol, qty, avg_cost, opened_at FROM positions WHERE qty > 0"
        ).fetchall()
        conn.close()

        now = datetime.now(timezone.utc)
        positions = []
        total_market_value = Decimal("0")
        for symbol, qty, avg_cost, opened_at in rows:
            qty = Decimal(str(qty))
            avg_cost = Decimal(str(avg_cost))
            try:
                price = get_price(symbol)
            except (ValueError, Exception) as e:
                print(f"  {symbol}: price unavailable ({e}), using avg cost")
                price = avg_cost
            market_value = qty * price
            unrealized_pl = market_value - (qty * avg_cost)
            total_market_value += market_value
            opened_dt = datetime.fromisoformat(opened_at).replace(tzinfo=timezone.utc)
            holding_days = (now - opened_dt).days
            positions.append(Position(
                symbol=symbol,
                qty=qty,
                avg_cost=avg_cost,
                market_value=market_value,
                unrealized_pl=unrealized_pl,
                opened_at=opened_at,
                holding_days=holding_days,
            ))

        equity = cash + total_market_value
        return AccountInfo(
            equity=equity,
            cash=cash,
            buying_power=cash,
            positions=positions,
        )

    def buy(self, symbol: str, qty: float) -> str:
        price = get_price(symbol)
        cost = Decimal(str(qty)) * price
        order_id = str(uuid4())

        conn = _get_conn()
        cash = Decimal(str(conn.execute("SELECT cash FROM account").fetchone()[0]))
        if cost > cash:
            conn.close()
            raise ValueError(f"Insufficient cash: need ${cost:.2f}, have ${cash:.2f}")

        conn.execute("UPDATE account SET cash = cash - ?", (float(cost),))

        existing = conn.execute(
            "SELECT qty, avg_cost FROM positions WHERE symbol = ?", (symbol,)
        ).fetchone()

        if existing:
            old_qty = Decimal(str(existing[0]))
            old_avg = Decimal(str(existing[1]))
            new_qty = old_qty + Decimal(str(qty))
            new_avg = ((old_qty * old_avg) + cost) / new_qty
            conn.execute(
                "UPDATE positions SET qty = ?, avg_cost = ? WHERE symbol = ?",
                (float(new_qty), float(new_avg), symbol),
            )
        else:
            conn.execute(
                "INSERT INTO positions (symbol, qty, avg_cost) VALUES (?, ?, ?)",
                (symbol, qty, float(price)),
            )

        conn.execute(
            "INSERT INTO orders (order_id, symbol, side, qty, price, status) VALUES (?, ?, ?, ?, ?, ?)",
            (order_id, symbol, "buy", qty, float(price), "filled"),
        )
        conn.commit()
        conn.close()
        return order_id

    def sell(self, symbol: str, qty: float) -> str:
        price = get_price(symbol)
        proceeds = Decimal(str(qty)) * price
        order_id = str(uuid4())

        conn = _get_conn()
        existing = conn.execute(
            "SELECT qty FROM positions WHERE symbol = ?", (symbol,)
        ).fetchone()
        if not existing or Decimal(str(existing[0])) < Decimal(str(qty)):
            conn.close()
            held = existing[0] if existing else 0
            raise ValueError(f"Insufficient shares: want to sell {qty}, hold {held}")

        conn.execute("UPDATE account SET cash = cash + ?", (float(proceeds),))
        conn.execute(
            "UPDATE positions SET qty = qty - ? WHERE symbol = ?", (qty, symbol),
        )

        conn.execute(
            "INSERT INTO orders (order_id, symbol, side, qty, price, status) VALUES (?, ?, ?, ?, ?, ?)",
            (order_id, symbol, "sell", qty, float(price), "filled"),
        )
        conn.commit()
        conn.close()
        return order_id

    def get_order(self, order_id: str) -> dict | None:
        conn = _get_conn()
        conn.row_factory = __import__("sqlite3").Row
        row = conn.execute(
            "SELECT * FROM orders WHERE order_id = ?", (order_id,)
        ).fetchone()
        conn.close()
        return dict(row) if row else None
