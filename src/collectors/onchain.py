import aiohttp
from .base import BaseCollector


class OnChainCollector(BaseCollector):
    """Collects on-chain data. Placeholder for premium APIs (CryptoQuant, Nansen)."""

    def __init__(self, api_key: str = ""):
        super().__init__("onchain")
        self.api_key = api_key

    async def collect(self) -> dict:
        # CryptoQuant free tier is very limited
        # This is a placeholder — whale tracking & exchange flows
        # need premium APIs (Nansen, Arkham, CryptoQuant Pro)
        return {
            "exchange_inflow": None,
            "exchange_outflow": None,
            "whale_transactions": [],
            "note": "On-chain data requires premium API keys (Nansen, Arkham, CryptoQuant Pro)",
        }
