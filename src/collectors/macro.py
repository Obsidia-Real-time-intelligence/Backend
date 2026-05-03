from datetime import datetime, timedelta
from .base import BaseCollector, create_session


class MacroCollector(BaseCollector):
    """Collects macro data: DXY from FRED API."""

    def __init__(self, fred_api_key: str = ""):
        super().__init__("macro")
        self.fred_api_key = fred_api_key

    async def collect(self) -> dict:
        dxy = await self._fetch_dxy()
        return {"dxy": dxy}

    async def _fetch_dxy(self) -> dict:
        # FRED series DTWEXBGS is the trade-weighted dollar index
        end = datetime.utcnow()
        start = end - timedelta(days=30)

        if self.fred_api_key:
            url = (
                f"https://api.stlouisfed.org/fred/series/observations"
                f"?series_id=DTWEXBGS&api_key={self.fred_api_key}"
                f"&observation_start={start.strftime('%Y-%m-%d')}"
                f"&observation_end={end.strftime('%Y-%m-%d')}"
                f"&file_type=json"
            )
            async with create_session() as session:
                async with session.get(url) as resp:
                    data = await resp.json()

            observations = data.get("observations", [])
            values = [float(o["value"]) for o in observations if o.get("value") != "."]

            if len(values) >= 2:
                current = values[-1]
                prev = values[-2]
                change = ((current - prev) / prev) * 100
                return {"current": current, "previous": prev, "change_pct": change, "trend": "rising" if change > 0 else "falling"}

        # Without FRED key, return placeholder
        return {"current": None, "previous": None, "change_pct": 0, "trend": "unknown"}
