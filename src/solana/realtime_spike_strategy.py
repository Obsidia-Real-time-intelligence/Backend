"""
Real-Time Spike Correction Strategy

Monitors SOL price every few seconds via Jupiter Price API.
Detects spikes in real-time, sells at the top, buys back $1 lower.

NOT based on candles — tracks live price tick by tick.

Flow:
1. Poll Jupiter Price API every 5 seconds
2. Track running high (rolling window)
3. When price drops 0.3%+ from running high → SELL (spike top confirmed)
4. Wait for $1 drop from sell price → BUY back
5. Pocket the $1 difference minus fees

Backtest evidence (15m candles, conservative):
  - 85% win rate on 277 trades over 6 months
  - Signal: wick > 0.5% + range > 1%
  - Real-time execution will be better than candle-based
"""
from __future__ import annotations

import asyncio
import json
import logging
import time
from collections import deque
from dataclasses import dataclass, asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from src.services import persistence

import httpx

logger = logging.getLogger("realtime_spike")

DATA_DIR = Path(__file__).resolve().parent.parent.parent / "data"
SPIKE_LOG = DATA_DIR / "realtime_spike_trades.json"

# Jupiter Price API
JUPITER_PRICE_URL = "https://datapi.jup.ag/v1/price"
SOL_MINT = "So11111111111111111111111111111111111111112"
USDC_MINT = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"


@dataclass
class SpikePosition:
    direction: str          # "sold_top" or "bought_dip"
    sell_price: float
    target_buy_price: float  # sell_price - $1
    sol_amount: float
    usdc_amount: float
    entry_time: str
    running_high_at_sell: float


@dataclass
class SpikeClosedTrade:
    direction: str
    sell_price: float
    buy_price: float
    sol_amount: float
    pnl_sol: float
    pnl_usd: float
    pnl_pct: float
    entry_time: str
    exit_time: str
    hold_seconds: int
    exit_reason: str  # "target_hit", "timeout", "stop_loss"


class RealtimeSpikeStrategy:
    """Real-time spike detection and correction trading."""

    def __init__(self, config: dict):
        self.config = config

        # Price tracking
        self._price_history: deque = deque(maxlen=600)  # ~50 min at 5s intervals
        self._running_high: float = 0
        self._running_high_time: float = 0
        self._running_low: float = float("inf")
        self._running_low_time: float = 0

        # Strategy params
        self.drop_from_high_pct = config.get("drop_from_high_pct", 0.3)  # 0.3% drop = top confirmed
        self.target_drop_usd = config.get("target_drop_usd", 1.0)       # buy back $1 lower
        self.sell_pct = config.get("sell_pct", 1.0)                      # sell 100% of SOL
        self.max_hold_seconds = config.get("max_hold_seconds", 3600)     # 1 hour max
        self.stop_loss_usd = config.get("stop_loss_usd", 1.5)           # cut loss if price goes $1.50 ABOVE sell
        self.cooldown_seconds = config.get("cooldown_seconds", 120)      # 2 min between trades
        self.min_range_usd = config.get("min_range_usd", 0.50)          # need $0.50 range in window to trade
        self.high_reset_seconds = config.get("high_reset_seconds", 300)  # reset running high after 5min

        # State
        self.position: Optional[SpikePosition] = None
        self.closed_trades: list[SpikeClosedTrade] = []
        self.total_trades: int = 0
        self._last_trade_time: float = 0
        self._last_price: float = 0

        # HTTP client for price API
        self._client: Optional[httpx.AsyncClient] = None

        self._load_state()

    async def get_client(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(timeout=10.0)
        return self._client

    async def fetch_price(self) -> Optional[float]:
        """Fetch SOL price from Binance (fast, free, no key needed)."""
        try:
            client = await self.get_client()
            resp = await client.get("https://api.binance.com/api/v3/ticker/price",
                                     params={"symbol": "SOLUSDT"})
            return float(resp.json()["price"])
        except Exception as e:
            logger.debug(f"Price fetch failed: {e}")
            return None

    def process_price(self, price: float, sol_balance: float) -> Optional[dict]:
        """Process a new price tick. Returns action dict if trade should happen.

        Call this every few seconds with the latest price.
        Returns:
            None — no action
            {"action": "sell", "price": X, "amount": Y} — sell signal
            {"action": "buy", "price": X, "reason": "target"} — buy back signal
        """
        now = time.time()
        self._last_price = price
        self._price_history.append({"price": price, "time": now})

        # Update running high/low
        if price > self._running_high or now - self._running_high_time > self.high_reset_seconds:
            self._running_high = price
            self._running_high_time = now

        if price < self._running_low or now - self._running_low_time > self.high_reset_seconds:
            self._running_low = price
            self._running_low_time = now

        # If we have a position, check exit
        if self.position:
            return self._check_exit(price, now)

        # Cooldown
        if now - self._last_trade_time < self.cooldown_seconds:
            return None

        # Need enough price history
        if len(self._price_history) < 10:
            return None

        # Check range: is the market moving enough?
        recent_prices = [p["price"] for p in list(self._price_history)[-60:]]  # last ~5 min
        price_range = max(recent_prices) - min(recent_prices)
        if price_range < self.min_range_usd:
            return None

        # SELL SIGNAL: price dropped X% from running high (top is in)
        drop_from_high = self._running_high - price
        drop_pct = drop_from_high / self._running_high * 100

        if drop_pct >= self.drop_from_high_pct and drop_from_high >= 0.30:
            sell_amount = sol_balance * self.sell_pct

            if sell_amount < 0.1:
                return None

            return {
                "action": "sell",
                "price": price,
                "amount_sol": sell_amount,
                "running_high": self._running_high,
                "drop_from_high": round(drop_from_high, 2),
                "drop_pct": round(drop_pct, 2),
            }

        return None

    def record_sell(self, sell_price: float, sol_amount: float, usdc_received: float):
        """Record that a sell was executed."""
        self.position = SpikePosition(
            direction="sold_top",
            sell_price=sell_price,
            target_buy_price=sell_price - self.target_drop_usd,
            sol_amount=sol_amount,
            usdc_amount=usdc_received,
            entry_time=datetime.now(timezone.utc).isoformat(),
            running_high_at_sell=self._running_high,
        )
        self.total_trades += 1
        self._last_trade_time = time.time()
        self._running_high = sell_price  # reset
        self._save_state()

        logger.info(
            f"SPIKE SELL: {sol_amount:.2f} SOL @ ${sell_price:.2f} | "
            f"High was ${self._running_high:.2f} | "
            f"Target buy: ${sell_price - self.target_drop_usd:.2f}"
        )

    def _check_exit(self, price: float, now: float) -> Optional[dict]:
        """Check if we should buy back."""
        pos = self.position
        if not pos:
            return None

        entry_time = datetime.fromisoformat(pos.entry_time.replace("Z", "+00:00"))
        hold_secs = (datetime.now(timezone.utc) - entry_time).total_seconds()

        # TARGET HIT: price dropped $1 from sell price
        if price <= pos.target_buy_price:
            return {
                "action": "buy",
                "price": price,
                "reason": "target_hit",
                "hold_seconds": int(hold_secs),
            }

        # STOP LOSS: price went $1.50 ABOVE sell price (wrong direction)
        if price >= pos.sell_price + self.stop_loss_usd:
            return {
                "action": "buy",
                "price": price,
                "reason": "stop_loss",
                "hold_seconds": int(hold_secs),
            }

        # TIMEOUT
        if hold_secs >= self.max_hold_seconds:
            return {
                "action": "buy",
                "price": price,
                "reason": "timeout",
                "hold_seconds": int(hold_secs),
            }

        return None

    def record_buy(self, buy_price: float, sol_received: float, reason: str, hold_seconds: int):
        """Record that a buy-back was executed."""
        pos = self.position
        if not pos:
            return

        pnl_sol = sol_received - pos.sol_amount
        pnl_usd = pnl_sol * buy_price
        pnl_pct = (sol_received / pos.sol_amount - 1) * 100

        exit_time_iso = datetime.now(timezone.utc).isoformat()
        trade = SpikeClosedTrade(
            direction=pos.direction,
            sell_price=pos.sell_price,
            buy_price=buy_price,
            sol_amount=pos.sol_amount,
            pnl_sol=round(pnl_sol, 6),
            pnl_usd=round(pnl_usd, 2),
            pnl_pct=round(pnl_pct, 4),
            entry_time=pos.entry_time,
            exit_time=exit_time_iso,
            hold_seconds=hold_seconds,
            exit_reason=reason,
        )
        self.closed_trades.append(trade)
        # Spike sells high then buys back lower → it's effectively a short.
        # Map to (entry_price, exit_price) on the short side.
        if pos.direction == "sold_top":
            spike_side = "short"
            entry_p, exit_p = pos.sell_price, buy_price
        else:
            spike_side = "long"
            entry_p, exit_p = buy_price, pos.sell_price
        persistence.record_trade(
            strategy_key="spike",
            side=spike_side,
            entry_price=entry_p,
            exit_price=exit_p,
            qty=pos.sol_amount,
            pnl_usd=round(pnl_usd, 2),
            pnl_pct=round(pnl_pct, 4),
            opened_at=pos.entry_time,
            closed_at=exit_time_iso,
            exit_reason=reason,
        )

        emoji = "+" if pnl_sol > 0 else "-"
        logger.info(
            f"SPIKE BUY BACK ({reason}): ${pos.sell_price:.2f} → ${buy_price:.2f} | "
            f"PnL: {pnl_sol:+.4f} SOL (${pnl_usd:+.1f}) | "
            f"Hold: {hold_seconds}s"
        )

        self.position = None
        self._save_state()
        self._log_trade(trade)

    def get_stats(self) -> dict:
        wins = [t for t in self.closed_trades if t.pnl_sol > 0]
        losses = [t for t in self.closed_trades if t.pnl_sol <= 0]
        total_pnl_sol = sum(t.pnl_sol for t in self.closed_trades)
        total_pnl_usd = sum(t.pnl_usd for t in self.closed_trades)

        return {
            "total_trades": len(self.closed_trades),
            "wins": len(wins),
            "losses": len(losses),
            "win_rate": round(len(wins) / len(self.closed_trades) * 100, 1) if self.closed_trades else 0,
            "total_pnl_sol": round(total_pnl_sol, 4),
            "total_pnl_usd": round(total_pnl_usd, 2),
            "has_position": self.position is not None,
            "current_price": self._last_price,
            "running_high": self._running_high,
        }

    async def run_loop(self, sol_balance_fn, on_sell_fn, on_buy_fn,
                       poll_interval: float = 5.0):
        """Main loop: fetch price, detect spikes, execute trades.

        Args:
            sol_balance_fn: async callable returning current SOL balance
            on_sell_fn: async callable(amount_sol, price) → usdc_received
            on_buy_fn: async callable(usdc_amount, price) → sol_received
            poll_interval: seconds between price checks
        """
        logger.info(f"Spike strategy loop starting (poll every {poll_interval}s)")

        while True:
            try:
                price = await self.fetch_price()
                if price is None:
                    await asyncio.sleep(poll_interval)
                    continue

                sol_balance = await sol_balance_fn()
                signal = self.process_price(price, sol_balance)

                if signal and signal["action"] == "sell" and not self.position:
                    amount = signal["amount_sol"]
                    usdc = await on_sell_fn(amount, price)
                    if usdc and usdc > 0:
                        self.record_sell(price, amount, usdc)

                elif signal and signal["action"] == "buy" and self.position:
                    usdc_to_spend = self.position.usdc_amount
                    sol_back = await on_buy_fn(usdc_to_spend, price)
                    if sol_back and sol_back > 0:
                        self.record_buy(price, sol_back, signal["reason"], signal["hold_seconds"])

            except Exception as e:
                logger.error(f"Spike loop error: {e}")

            await asyncio.sleep(poll_interval)

    def _load_state(self):
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        state_file = DATA_DIR / "realtime_spike_state.json"
        if state_file.exists():
            try:
                data = json.loads(state_file.read_text())
                if data.get("position"):
                    self.position = SpikePosition(**data["position"])
                self.total_trades = data.get("total_trades", 0)
            except Exception as e:
                logger.error(f"Failed to load spike state: {e}")

        # Trade history from Supabase
        rows = persistence.load_recent_trades(strategy_key="spike", limit=500)
        self.closed_trades = []
        for r in rows:
            entry_p = float(r["entry_price"])
            exit_p = float(r.get("exit_price") or 0)
            qty = float(r.get("qty") or 0)
            # Reverse the side→direction mapping done in record_trade
            if r["side"] == "short":
                direction = "sold_top"
                sell_p, buy_p = entry_p, exit_p
            else:
                direction = "bought_bottom"
                sell_p, buy_p = exit_p, entry_p
            self.closed_trades.append(
                SpikeClosedTrade(
                    direction=direction,
                    sell_price=sell_p,
                    buy_price=buy_p,
                    sol_amount=qty,
                    pnl_sol=0.0,
                    pnl_usd=float(r.get("pnl_usd") or 0),
                    pnl_pct=float(r.get("pnl_pct") or 0),
                    entry_time=r.get("opened_at") or "",
                    exit_time=r.get("closed_at") or "",
                    hold_seconds=0,
                    exit_reason=r.get("exit_reason") or "manual",
                )
            )
        logger.info(f"Loaded {len(self.closed_trades)} historical spike trades from Supabase")

    def _save_state(self):
        """Persist live runtime state only (no trade history)."""
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        state_file = DATA_DIR / "realtime_spike_state.json"
        data = {
            "position": asdict(self.position) if self.position else None,
            "total_trades": self.total_trades,
        }
        state_file.write_text(json.dumps(data, indent=2))

    def _log_trade(self, trade: SpikeClosedTrade):
        # No-op — trade history lives in Supabase via persistence.record_trade
        return

    async def close(self):
        if self._client:
            await self._client.aclose()
            self._client = None
