from .base import BaseCollector, create_session


class CryptoNewsCollector(BaseCollector):
    """Collects crypto news from CryptoPanic (free, no API key for public feed).

    Falls back to CoinGecko status updates if CryptoPanic is unavailable.
    """

    def __init__(self, api_key: str = ""):
        super().__init__("crypto_news")
        self.api_key = api_key

    async def collect(self) -> dict:
        news = await self._fetch_cryptopanic()
        if not news:
            news = await self._fetch_coingecko_news()

        return {
            "headlines": news[:10],
            "sol_mentions": sum(1 for n in news if "sol" in n.get("title", "").lower() or "solana" in n.get("title", "").lower()),
            "total_items": len(news),
            "sentiment_summary": self._summarize_sentiment(news[:10]),
        }

    async def _fetch_cryptopanic(self) -> list:
        """Fetch from CryptoPanic public API."""
        url = "https://cryptopanic.com/api/free/v1/posts/"
        params = {
            "auth_token": self.api_key or "free",
            "currencies": "SOL",
            "kind": "news",
            "filter": "important",
        }
        try:
            async with create_session() as session:
                async with session.get(url, params=params) as resp:
                    if resp.status != 200:
                        return []
                    data = await resp.json()

            results = []
            for item in data.get("results", [])[:15]:
                votes = item.get("votes", {})
                results.append({
                    "title": item.get("title", ""),
                    "source": item.get("source", {}).get("title", "unknown"),
                    "published_at": item.get("published_at", ""),
                    "sentiment": self._vote_sentiment(votes),
                    "url": item.get("url", ""),
                })
            return results
        except Exception:
            return []

    async def _fetch_coingecko_news(self) -> list:
        """Fallback: fetch SOL status updates from CoinGecko."""
        url = "https://api.coingecko.com/api/v3/coins/solana/status_updates"
        try:
            async with create_session() as session:
                async with session.get(url) as resp:
                    if resp.status != 200:
                        return []
                    data = await resp.json()

            results = []
            for item in data.get("status_updates", [])[:15]:
                results.append({
                    "title": item.get("user_title", "") or item.get("description", "")[:100],
                    "source": "CoinGecko",
                    "published_at": item.get("created_at", ""),
                    "sentiment": "neutral",
                    "url": "",
                })
            return results
        except Exception:
            return []

    def _vote_sentiment(self, votes: dict) -> str:
        """Derive sentiment from CryptoPanic community votes."""
        positive = votes.get("positive", 0)
        negative = votes.get("negative", 0)
        if positive > negative * 2:
            return "bullish"
        if negative > positive * 2:
            return "bearish"
        return "neutral"

    def _summarize_sentiment(self, headlines: list) -> str:
        """Quick sentiment summary from headlines."""
        if not headlines:
            return "no_data"
        bullish = sum(1 for h in headlines if h.get("sentiment") == "bullish")
        bearish = sum(1 for h in headlines if h.get("sentiment") == "bearish")
        if bullish > bearish * 2:
            return "bullish"
        if bearish > bullish * 2:
            return "bearish"
        return "mixed"
