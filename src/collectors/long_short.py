from .base import BaseCollector, create_session


class LongShortCollector(BaseCollector):
    """Collects long/short ratio from Binance futures (free, no API key needed)."""

    def __init__(self, symbol: str = "SOL"):
        super().__init__("long_short")
        self.symbol = symbol

    async def collect(self) -> dict:
        base_symbol = f"{self.symbol}USDT"

        async with create_session() as session:
            # Top trader long/short account ratio
            top_url = f"https://fapi.binance.com/futures/data/topLongShortAccountRatio?symbol={base_symbol}&period=1h&limit=1"
            # Global long/short account ratio
            global_url = f"https://fapi.binance.com/futures/data/globalLongShortAccountRatio?symbol={base_symbol}&period=1h&limit=1"

            top_data = None
            global_data = None

            async with session.get(top_url) as resp:
                if resp.status == 200:
                    data = await resp.json()
                    if data and isinstance(data, list):
                        top_data = data[0]

            async with session.get(global_url) as resp:
                if resp.status == 200:
                    data = await resp.json()
                    if data and isinstance(data, list):
                        global_data = data[0]

        top_ratio = float(top_data.get("longShortRatio", 1.0)) if top_data else 1.0
        global_ratio = float(global_data.get("longShortRatio", 1.0)) if global_data else 1.0

        # Convert ratio to percentage (ratio > 1 means more longs)
        top_long_pct = (top_ratio / (1 + top_ratio)) * 100
        global_long_pct = (global_ratio / (1 + global_ratio)) * 100

        # Determine bias
        skew_threshold = 65  # 65% on one side = skewed
        if top_long_pct > skew_threshold:
            bias = "long_heavy"
        elif top_long_pct < (100 - skew_threshold):
            bias = "short_heavy"
        else:
            bias = "balanced"

        return {
            "symbol": self.symbol,
            "top_trader_ratio": top_ratio,
            "top_long_pct": round(top_long_pct, 1),
            "global_ratio": global_ratio,
            "global_long_pct": round(global_long_pct, 1),
            "bias": bias,
            "skew_warning": bias != "balanced",
        }
