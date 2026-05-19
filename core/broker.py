from abc import ABC, abstractmethod
from dataclasses import dataclass
from decimal import Decimal

import yfinance as yf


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
    ticker = yf.Ticker(symbol)
    try:
        price = ticker.fast_info.get("lastPrice")
    except KeyError:
        hist = ticker.history(period="5d")
        if hist.empty:
            raise ValueError(f"${symbol}: possibly delisted; no price data found")
        price = float(hist["Close"].iloc[-1])
    if price is None:
        raise ValueError(f"Could not fetch price for {symbol}")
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
