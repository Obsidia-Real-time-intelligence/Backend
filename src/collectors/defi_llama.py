from .base import BaseCollector, create_session


class DefiLlamaCollector(BaseCollector):
    """Collects Solana DeFi metrics from DefiLlama (free, no API key)."""

    def __init__(self):
        super().__init__("defi_llama")

    async def collect(self) -> dict:
        async with create_session() as session:
            tvl = await self._fetch_sol_tvl(session)
            stables = await self._fetch_stablecoin_mcap(session)
            dex_volume = await self._fetch_dex_volume(session)

        return {
            **tvl,
            **stables,
            **dex_volume,
        }

    async def _fetch_sol_tvl(self, session) -> dict:
        """Fetch Solana chain TVL and 24h/7d changes."""
        url = "https://api.llama.fi/v2/chains"
        async with session.get(url) as resp:
            if resp.status != 200:
                return {"tvl_usd": None, "tvl_change_1d": None, "tvl_change_7d": None}
            chains = await resp.json()

        sol = next((c for c in chains if c.get("name", "").lower() == "solana"), None)
        if not sol:
            return {"tvl_usd": None, "tvl_change_1d": None, "tvl_change_7d": None}

        return {
            "tvl_usd": sol.get("tvl"),
            "tvl_change_1d": sol.get("change_1d"),
            "tvl_change_7d": sol.get("change_7d"),
        }

    async def _fetch_stablecoin_mcap(self, session) -> dict:
        """Fetch stablecoin market cap on Solana (liquidity proxy)."""
        url = "https://stablecoins.llama.fi/stablecoins?includePrices=false"
        try:
            async with session.get(url) as resp:
                if resp.status != 200:
                    return {"stablecoin_mcap": None}
                data = await resp.json()

            # Sum stablecoins that have Solana chain data
            total = 0.0
            for coin in data.get("peggedAssets", []):
                chains = coin.get("chainCirculating", {})
                sol_data = chains.get("Solana", {})
                usd_val = sol_data.get("current", {}).get("peggedUSD", 0)
                if usd_val:
                    total += float(usd_val)

            return {"stablecoin_mcap": total if total > 0 else None}
        except Exception:
            return {"stablecoin_mcap": None}

    async def _fetch_dex_volume(self, session) -> dict:
        """Fetch Solana DEX volume (24h)."""
        url = "https://api.llama.fi/overview/dexs/solana?excludeTotalDataChart=true&excludeTotalDataChartBreakdown=true&dataType=dailyVolume"
        try:
            async with session.get(url) as resp:
                if resp.status != 200:
                    return {"dex_volume_24h": None, "dex_volume_change": None}
                data = await resp.json()

            return {
                "dex_volume_24h": data.get("total24h"),
                "dex_volume_change": data.get("change_1d"),
            }
        except Exception:
            return {"dex_volume_24h": None, "dex_volume_change": None}
