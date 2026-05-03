from .base import BaseCollector, create_session


class OpenInterestCollector(BaseCollector):
    """Collects open interest data."""

    def __init__(self, symbol: str = "SOL", api_key: str = ""):
        super().__init__("open_interest")
        self.symbol = symbol
        self.api_key = api_key

    async def collect(self) -> dict:
        # Try CoinGlass first
        headers = {}
        if self.api_key:
            headers["coinglassSecret"] = self.api_key

        try:
            url = f"https://open-api.coinglass.com/public/v2/open_interest?symbol={self.symbol}"
            async with create_session() as session:
                async with session.get(url, headers=headers) as resp:
                    if resp.status == 200:
                        data = await resp.json()
                        if data.get("code") == "0" and data.get("data"):
                            return self._parse_coinglass(data["data"])
        except Exception:
            pass

        # Fallback: Binance public API
        return await self._fallback_oi()

    def _parse_coinglass(self, data: list) -> dict:
        total_oi = 0.0
        exchange_oi = {}
        for item in data:
            oi_val = float(item.get("openInterest", 0))
            total_oi += oi_val
            exchange_oi[item.get("exchangeName", "unknown")] = oi_val

        return {
            "symbol": self.symbol,
            "total_oi_usd": total_oi,
            "exchange_breakdown": exchange_oi,
            "num_exchanges": len(exchange_oi),
        }

    async def _fallback_oi(self) -> dict:
        url = f"https://fapi.binance.com/fapi/v1/openInterest?symbol={self.symbol}USDT"
        async with create_session() as session:
            async with session.get(url) as resp:
                data = await resp.json()

        oi = float(data.get("openInterest", 0)) if data else 0.0
        return {
            "symbol": self.symbol,
            "total_oi_usd": oi,
            "exchange_breakdown": {"binance": oi},
            "num_exchanges": 1,
        }
