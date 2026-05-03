from .base import BaseCollector, create_session

COINGLASS_BASE = "https://open-api.coinglass.com/public/v2/funding"


class FundingCollector(BaseCollector):
    """Collects funding rate data from CoinGlass."""

    def __init__(self, symbol: str = "SOL", api_key: str = ""):
        super().__init__("funding")
        self.symbol = symbol
        self.api_key = api_key

    async def collect(self) -> dict:
        headers = {}
        if self.api_key:
            headers["coinglassSecret"] = self.api_key

        async with create_session() as session:
            # Current funding rates across exchanges
            url = f"{COINGLASS_BASE}?symbol={self.symbol}"
            async with session.get(url, headers=headers) as resp:
                if resp.status != 200:
                    # Fallback: use ccxt to get Binance funding rate
                    return await self._fallback_funding()
                data = await resp.json()

        if data.get("code") != "0" or not data.get("data"):
            return await self._fallback_funding()

        rates = data["data"]
        # Average across exchanges
        all_rates = []
        for exchange_data in rates:
            rate = exchange_data.get("uMarginList", [{}])
            if rate and rate[0].get("rate") is not None:
                all_rates.append(float(rate[0]["rate"]))

        avg_rate = sum(all_rates) / len(all_rates) if all_rates else 0.0

        return {
            "symbol": self.symbol,
            "avg_funding_rate": avg_rate,
            "num_exchanges": len(all_rates),
            "rates": all_rates,
            "max_rate": max(all_rates) if all_rates else 0.0,
        }

    async def _fallback_funding(self) -> dict:
        """Fallback: get funding rate from Binance public API."""
        url = f"https://fapi.binance.com/fapi/v1/fundingRate?symbol={self.symbol}USDT&limit=1"
        async with create_session() as session:
            async with session.get(url) as resp:
                data = await resp.json()

        if data and isinstance(data, list) and len(data) > 0:
            rate = float(data[0].get("fundingRate", 0))
            return {
                "symbol": self.symbol,
                "avg_funding_rate": rate,
                "num_exchanges": 1,
                "rates": [rate],
                "max_rate": rate,
            }

        return {
            "symbol": self.symbol,
            "avg_funding_rate": 0.0,
            "num_exchanges": 0,
            "rates": [],
            "max_rate": 0.0,
        }
