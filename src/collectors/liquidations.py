from .base import BaseCollector, create_session


class LiquidationsCollector(BaseCollector):
    """Collects liquidation data."""

    def __init__(self, symbol: str = "SOL", api_key: str = ""):
        super().__init__("liquidations")
        self.symbol = symbol
        self.api_key = api_key

    async def collect(self) -> dict:
        headers = {}
        if self.api_key:
            headers["coinglassSecret"] = self.api_key

        try:
            url = f"https://open-api.coinglass.com/public/v2/liquidation?symbol={self.symbol}"
            async with create_session() as session:
                async with session.get(url, headers=headers) as resp:
                    if resp.status == 200:
                        data = await resp.json()
                        if data.get("code") == "0" and data.get("data"):
                            return self._parse(data["data"])
        except Exception:
            pass

        # Fallback: Binance forced liquidation orders
        return await self._fallback()

    def _parse(self, data: list) -> dict:
        total_long_liq = 0.0
        total_short_liq = 0.0
        for item in data:
            total_long_liq += float(item.get("longLiquidationUsd", 0))
            total_short_liq += float(item.get("shortLiquidationUsd", 0))

        total = total_long_liq + total_short_liq
        return {
            "symbol": self.symbol,
            "total_liquidations_usd": total,
            "long_liquidations_usd": total_long_liq,
            "short_liquidations_usd": total_short_liq,
            "bias": "long_pain" if total_long_liq > total_short_liq else "short_pain",
        }

    async def _fallback(self) -> dict:
        url = f"https://fapi.binance.com/fapi/v1/forceOrders?symbol={self.symbol}USDT&limit=100"
        async with create_session() as session:
            async with session.get(url) as resp:
                if resp.status != 200:
                    return self._empty()
                data = await resp.json()

        if not data:
            return self._empty()

        long_liq = sum(float(o.get("origQty", 0)) * float(o.get("avgPrice", 0)) for o in data if o.get("side") == "SELL")
        short_liq = sum(float(o.get("origQty", 0)) * float(o.get("avgPrice", 0)) for o in data if o.get("side") == "BUY")

        return {
            "symbol": self.symbol,
            "total_liquidations_usd": long_liq + short_liq,
            "long_liquidations_usd": long_liq,
            "short_liquidations_usd": short_liq,
            "bias": "long_pain" if long_liq > short_liq else "short_pain",
        }

    def _empty(self) -> dict:
        return {
            "symbol": self.symbol,
            "total_liquidations_usd": 0,
            "long_liquidations_usd": 0,
            "short_liquidations_usd": 0,
            "bias": "neutral",
        }
