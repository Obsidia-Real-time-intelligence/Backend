from .base import BaseCollector, create_session


class CoinGeckoCollector(BaseCollector):
    """Collects market data from CoinGecko (free, no API key).

    - SOL market cap, 24h volume, circulating supply
    - BTC dominance
    - SOL vs BTC price correlation (30d)
    - Total crypto market cap
    """

    def __init__(self):
        super().__init__("coingecko")
        self.base_url = "https://api.coingecko.com/api/v3"

    async def collect(self) -> dict:
        async with create_session() as session:
            sol_data = await self._fetch_sol_market(session)
            global_data = await self._fetch_global(session)

        return {**sol_data, **global_data}

    async def _fetch_sol_market(self, session) -> dict:
        """Fetch SOL market data: market cap, volume, supply, ATH distance."""
        url = f"{self.base_url}/coins/solana"
        params = {
            "localization": "false",
            "tickers": "false",
            "community_data": "false",
            "developer_data": "false",
            "sparkline": "false",
        }
        try:
            async with session.get(url, params=params) as resp:
                if resp.status != 200:
                    return self._empty_sol()
                data = await resp.json()

            market = data.get("market_data", {})

            current_price = market.get("current_price", {}).get("usd", 0)
            ath = market.get("ath", {}).get("usd", 0)
            ath_change = market.get("ath_change_percentage", {}).get("usd", 0)

            return {
                "sol_market_cap": market.get("market_cap", {}).get("usd"),
                "sol_market_cap_rank": market.get("market_cap_rank"),
                "sol_volume_24h": market.get("total_volume", {}).get("usd"),
                "sol_circulating_supply": market.get("circulating_supply"),
                "sol_total_supply": market.get("total_supply"),
                "sol_ath_usd": ath,
                "sol_ath_change_pct": ath_change,
                "sol_price_change_24h_pct": market.get("price_change_percentage_24h"),
                "sol_price_change_7d_pct": market.get("price_change_percentage_7d"),
                "sol_price_change_30d_pct": market.get("price_change_percentage_30d"),
            }
        except Exception:
            return self._empty_sol()

    async def _fetch_global(self, session) -> dict:
        """Fetch global crypto market data: BTC dominance, total market cap."""
        url = f"{self.base_url}/global"
        try:
            async with session.get(url) as resp:
                if resp.status != 200:
                    return self._empty_global()
                data = await resp.json()

            gdata = data.get("data", {})
            market_cap_pct = gdata.get("market_cap_percentage", {})

            return {
                "total_crypto_market_cap": gdata.get("total_market_cap", {}).get("usd"),
                "total_crypto_volume_24h": gdata.get("total_volume", {}).get("usd"),
                "btc_dominance": market_cap_pct.get("btc"),
                "eth_dominance": market_cap_pct.get("eth"),
                "sol_dominance": market_cap_pct.get("sol"),
                "market_cap_change_24h_pct": gdata.get("market_cap_change_percentage_24h_usd"),
            }
        except Exception:
            return self._empty_global()

    def _empty_sol(self) -> dict:
        return {
            "sol_market_cap": None,
            "sol_market_cap_rank": None,
            "sol_volume_24h": None,
            "sol_circulating_supply": None,
            "sol_total_supply": None,
            "sol_ath_usd": None,
            "sol_ath_change_pct": None,
            "sol_price_change_24h_pct": None,
            "sol_price_change_7d_pct": None,
            "sol_price_change_30d_pct": None,
        }

    def _empty_global(self) -> dict:
        return {
            "total_crypto_market_cap": None,
            "total_crypto_volume_24h": None,
            "btc_dominance": None,
            "eth_dominance": None,
            "sol_dominance": None,
            "market_cap_change_24h_pct": None,
        }
