from abc import ABC, abstractmethod
from dataclasses import dataclass
from decimal import Decimal

from core.data_providers import get_provider


@dataclass
class Position:
    symbol: str
    qty: Decimal
    avg_cost: Decimal
    market_value: Decimal
    unrealized_pl: Decimal
    opened_at: str
    holding_days: int


@dataclass
class AccountInfo:
    equity: Decimal
    cash: Decimal
    buying_power: Decimal
    positions: list[Position]


def get_price(symbol: str) -> Decimal:
    provider = get_provider()
    price = provider.get_price(symbol)
    if price is None:
        raise ValueError(f"${symbol}: possibly delisted; no price data found")
    return Decimal(str(round(price, 2)))


class BaseBroker(ABC):
    @abstractmethod
    def get_account(self) -> AccountInfo: ...

    @abstractmethod
    def buy(self, symbol: str, qty: float) -> str: ...

    @abstractmethod
    def sell(self, symbol: str, qty: float) -> str: ...

    @abstractmethod
    def get_order(self, order_id: str) -> dict | None: ...
