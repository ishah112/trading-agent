"""Alpaca broker — plug in when ready for real trading.

Setup:
1. pip install alpaca-py
2. Add to .env:
     ALPACA_API_KEY=...
     ALPACA_SECRET_KEY=...
     BROKER=alpaca
3. That's it — the rest of the agent works unchanged.
"""

from datetime import datetime, timezone
from decimal import Decimal

from core.broker import BaseBroker, AccountInfo, Position


class AlpacaBroker(BaseBroker):
    def __init__(self, api_key: str, secret_key: str, paper: bool = True) -> None:
        from alpaca.trading.client import TradingClient
        self._client = TradingClient(
            api_key=api_key, secret_key=secret_key, paper=paper,
        )

    def get_account(self) -> AccountInfo:
        from alpaca.trading.client import TradingClient
        acct = self._client.get_account()
        raw_positions = self._client.get_all_positions()

        now = datetime.now(timezone.utc)
        positions = []
        for p in raw_positions:
            qty = Decimal(str(p.qty))
            avg_cost = Decimal(str(p.avg_entry_price))
            market_value = Decimal(str(p.market_value))
            unrealized_pl = Decimal(str(p.unrealized_pl))
            opened_at = str(p.avg_entry_price)  # Alpaca doesn't expose open date per position
            holding_days = 0  # would need order history to calculate
            positions.append(Position(
                symbol=p.symbol,
                qty=qty,
                avg_cost=avg_cost,
                market_value=market_value,
                unrealized_pl=unrealized_pl,
                opened_at=opened_at,
                holding_days=holding_days,
            ))

        return AccountInfo(
            equity=Decimal(str(acct.equity)),
            cash=Decimal(str(acct.cash)),
            buying_power=Decimal(str(acct.buying_power)),
            positions=positions,
        )

    def buy(self, symbol: str, qty: float) -> str:
        from alpaca.trading.enums import OrderSide, TimeInForce
        from alpaca.trading.requests import MarketOrderRequest
        order = self._client.submit_order(
            MarketOrderRequest(
                symbol=symbol, qty=qty,
                side=OrderSide.BUY, time_in_force=TimeInForce.DAY,
            )
        )
        return str(order.id)

    def sell(self, symbol: str, qty: float) -> str:
        from alpaca.trading.enums import OrderSide, TimeInForce
        from alpaca.trading.requests import MarketOrderRequest
        order = self._client.submit_order(
            MarketOrderRequest(
                symbol=symbol, qty=qty,
                side=OrderSide.SELL, time_in_force=TimeInForce.DAY,
            )
        )
        return str(order.id)

    def get_order(self, order_id: str) -> dict | None:
        order = self._client.get_order_by_id(order_id)
        if not order:
            return None
        return {
            "order_id": str(order.id),
            "symbol": order.symbol,
            "side": str(order.side),
            "qty": float(order.qty),
            "status": str(order.status),
        }
