import asyncio
import ccxt.async_support as ccxt
import pandas as pd
from .base import BaseCollector


class ExchangeCollector(BaseCollector):
    """Collects OHLCV price data from Binance via ccxt."""

    def __init__(self, symbol: str = "SOL/USDT"):
        super().__init__("exchange")
        self.symbol = symbol
        self.exchange = ccxt.binance({"enableRateLimit": True})

    async def collect(self) -> dict:
        return await self.fetch_ohlcv("4h", 200)

    async def fetch_ohlcv(self, timeframe: str = "4h", limit: int = 200) -> dict:
        ohlcv = await self.exchange.fetch_ohlcv(self.symbol, timeframe, limit=limit)
        df = pd.DataFrame(ohlcv, columns=["timestamp", "open", "high", "low", "close", "volume"])
        df["timestamp"] = pd.to_datetime(df["timestamp"], unit="ms")
        return {"symbol": self.symbol, "timeframe": timeframe, "df": df}

    async def fetch_multi_timeframe(self) -> dict[str, pd.DataFrame]:
        """Fetch 15m, 1H, 4H, and 1D candles in parallel."""
        tasks = [
            self.fetch_ohlcv("15m", 200),
            self.fetch_ohlcv("1h", 200),
            self.fetch_ohlcv("4h", 200),
            self.fetch_ohlcv("1d", 200),
        ]
        results = await asyncio.gather(*tasks, return_exceptions=True)

        frames = {}
        for tf, result in zip(["15m", "1h", "4h", "1d"], results):
            if isinstance(result, Exception):
                self.logger.error(f"Failed to fetch {tf}: {result}")
                frames[tf] = None
            else:
                frames[tf] = result.get("df")

        return frames

    async def fetch_ticker(self) -> dict:
        ticker = await self.exchange.fetch_ticker(self.symbol)
        return {
            "symbol": self.symbol,
            "last": ticker["last"],
            "bid": ticker["bid"],
            "ask": ticker["ask"],
            "volume_24h": ticker["quoteVolume"],
            "change_24h": ticker["percentage"],
        }

    async def fetch_btc_ticker(self) -> dict:
        ticker = await self.exchange.fetch_ticker("BTC/USDT")
        return {
            "symbol": "BTC/USDT",
            "last": ticker["last"],
            "change_24h": ticker["percentage"],
        }

    async def close(self):
        await self.exchange.close()
