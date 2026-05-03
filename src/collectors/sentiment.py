from .base import BaseCollector, create_session


class SentimentCollector(BaseCollector):
    """Collects Fear & Greed Index from alternative.me."""

    def __init__(self):
        super().__init__("sentiment")

    async def collect(self) -> dict:
        url = "https://api.alternative.me/fng/?limit=7&format=json"
        async with create_session() as session:
            async with session.get(url) as resp:
                data = await resp.json()

        entries = data.get("data", [])
        if not entries:
            return {"value": 50, "label": "Neutral", "history": []}

        current = entries[0]
        value = int(current.get("value", 50))
        label = current.get("value_classification", "Neutral")

        history = [{"value": int(e["value"]), "label": e["value_classification"], "timestamp": e["timestamp"]} for e in entries]

        return {
            "value": value,
            "label": label,
            "history": history,
        }
