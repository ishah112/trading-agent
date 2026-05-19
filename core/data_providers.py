"""Data provider abstraction with automatic fallback for reliability."""

from abc import ABC, abstractmethod
from decimal import Decimal

import httpx
import yfinance as yf


class DataProvider(ABC):
    @abstractmethod
    def get_price(self, symbol: str) -> float | None: ...

    @abstractmethod
    def get_fundamentals(self, symbol: str) -> dict | None: ...

    @abstractmethod
    def get_historical(self, symbol: str, period: str) -> list[dict] | None: ...


class YFinanceProvider(DataProvider):
    def get_price(self, symbol: str) -> float | None:
        ticker = yf.Ticker(symbol)
        try:
            price = ticker.fast_info.get("lastPrice")
            if price:
                return float(price)
        except KeyError:
            pass
        hist = ticker.history(period="5d")
        if not hist.empty:
            return float(hist["Close"].iloc[-1])
        return None

    def get_fundamentals(self, symbol: str) -> dict | None:
        try:
            info = yf.Ticker(symbol).info
            return {
                "pe": info.get("trailingPE"),
                "forward_pe": info.get("forwardPE"),
                "peg": info.get("pegRatio"),
                "ps": info.get("priceToSalesTrailing12Months"),
                "pb": info.get("priceToBook"),
                "revenue_growth": info.get("revenueGrowth"),
                "earnings_growth": info.get("earningsGrowth"),
                "profit_margin": info.get("profitMargins"),
                "operating_margin": info.get("operatingMargins"),
                "fcf": info.get("freeCashflow"),
                "debt_equity": info.get("debtToEquity"),
                "roe": info.get("returnOnEquity"),
                "fifty_two_week_high": info.get("fiftyTwoWeekHigh"),
                "current_price": info.get("currentPrice"),
            }
        except Exception:
            return None

    def get_historical(self, symbol: str, period: str) -> list[dict] | None:
        try:
            hist = yf.Ticker(symbol).history(period=period)
            if hist.empty:
                return None
            return [
                {"date": idx.strftime("%Y-%m-%d"), "close": float(row["Close"]),
                 "high": float(row["High"]), "low": float(row["Low"]), "volume": int(row["Volume"])}
                for idx, row in hist.iterrows()
            ]
        except Exception:
            return None


class FMPProvider(DataProvider):
    """Financial Modeling Prep — free tier: 250 calls/day."""

    BASE_URL = "https://financialmodelingprep.com/stable"

    def __init__(self, api_key: str):
        self._api_key = api_key
        self._client = httpx.Client(timeout=10.0)

    def _get(self, endpoint: str, params: dict | None = None) -> list | dict | None:
        params = params or {}
        params["apikey"] = self._api_key
        try:
            resp = self._client.get(f"{self.BASE_URL}/{endpoint}", params=params)
            if resp.status_code == 200:
                return resp.json()
        except Exception:
            pass
        return None

    def get_price(self, symbol: str) -> float | None:
        data = self._get("quote", params={"symbol": symbol})
        if data and isinstance(data, list) and data:
            return float(data[0].get("price", 0)) or None
        return None

    def get_fundamentals(self, symbol: str) -> dict | None:
        data = self._get("ratios-ttm", params={"symbol": symbol})
        if not data or not isinstance(data, list) or not data:
            return None
        r = data[0]
        profile = self._get("profile", params={"symbol": symbol})
        p = profile[0] if profile and isinstance(profile, list) and profile else {}
        return {
            "pe": r.get("peRatioTTM"),
            "forward_pe": None,
            "peg": r.get("pegRatioTTM"),
            "ps": r.get("priceToSalesRatioTTM"),
            "pb": r.get("priceToBookRatioTTM"),
            "revenue_growth": None,
            "earnings_growth": None,
            "profit_margin": r.get("netProfitMarginTTM"),
            "operating_margin": r.get("operatingProfitMarginTTM"),
            "fcf": None,
            "debt_equity": r.get("debtEquityRatioTTM"),
            "roe": r.get("returnOnEquityTTM"),
            "fifty_two_week_high": p.get("range", "").split("-")[-1].strip() if p.get("range") else None,
            "current_price": p.get("price"),
        }

    def get_historical(self, symbol: str, period: str) -> list[dict] | None:
        period_map = {"1mo": 30, "3mo": 90, "6mo": 180, "1y": 365, "5d": 5, "10d": 10}
        days = period_map.get(period, 90)
        data = self._get("historical-price-full", params={"symbol": symbol, "timeseries": days})
        if not data or not isinstance(data, list):
            if isinstance(data, dict) and "historical" in data:
                hist = data["historical"]
            else:
                return None
        else:
            hist = data
        return [
            {"date": d["date"], "close": d["close"], "high": d["high"], "low": d["low"], "volume": d["volume"]}
            for d in reversed(hist)
        ]


class FallbackProvider(DataProvider):
    """Try primary provider, fall back to secondary on failure."""

    def __init__(self, primary: DataProvider, secondary: DataProvider | None = None):
        self._primary = primary
        self._secondary = secondary

    def get_price(self, symbol: str) -> float | None:
        result = self._primary.get_price(symbol)
        if result is not None:
            return result
        if self._secondary:
            return self._secondary.get_price(symbol)
        return None

    def get_fundamentals(self, symbol: str) -> dict | None:
        result = self._primary.get_fundamentals(symbol)
        if result is not None:
            return result
        if self._secondary:
            return self._secondary.get_fundamentals(symbol)
        return None

    def get_historical(self, symbol: str, period: str) -> list[dict] | None:
        result = self._primary.get_historical(symbol, period)
        if result is not None:
            return result
        if self._secondary:
            return self._secondary.get_historical(symbol, period)
        return None


_provider: FallbackProvider | None = None


def get_provider(fmp_api_key: str = "") -> FallbackProvider:
    global _provider
    if _provider is None:
        from os import environ
        key = fmp_api_key or environ.get("FMP_API_KEY", "")
        primary = YFinanceProvider()
        secondary = FMPProvider(key) if key else None
        _provider = FallbackProvider(primary, secondary)
    return _provider
