"""
Spike Correction Swap Strategy

Detects sudden price spikes on SOL and trades the correction using Jupiter swaps.
No leverage, no perps — just buy/sell SOL ↔ USDC at the right moment.

Two modes:
1. UP SPIKE: SOL pumps → sell SOL for USDC → buy back after correction
2. DOWN SPIKE: SOL dumps → buy SOL with USDC → sell after bounce

Backtest: 4+ trades/week, profitable on both directions.
Based on real manual trading results (60 SOL → 100 SOL).
"""
from __future__ import annotations

import json
import logging
import time
from collections import deque
from dataclasses import dataclass, asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

logger = logging.getLogger("spike_swap")

DATA_DIR = Path(__file__).resolve().parent.parent.parent / "data"
SWAP_LOG = DATA_DIR / "spike_swap_trades.json"


@dataclass
class SwapPosition:
    direction: str          # "sold_spike" (holding USDC) or "bought_dip" (holding extra SOL)
    trigger_price: float    # price when spike detected
    entry_price: float      # price at which swap executed
    sol_amount: float       # SOL involved
    usdc_amount: float      # USDC involved
    entry_time: str
    max_hold_candles: int


@dataclass
class SwapClosedTrade:
    direction: str
    entry_price: float
    exit_price: float
    sol_amount: float
    pnl_sol: float
    pnl_pct: float
    entry_time: str
    exit_time: str
    hold_seconds: int
    exit_reason: str        # "correction", "bounce", "timeout"


class SpikeSwapStrategy:
    """Detects price spikes and trades corrections using Jupiter swaps."""

    def __init__(self, config: dict):
        self.config = config

        # Spike detection params
        self.up_spike_pct = config.get("up_spike_pct", 2.0)    # +2% wick = sell signal
        self.down_spike_pct = config.get("down_spike_pct", 2.0) # -2% dip = buy signal
        self.sell_pct = config.get("sell_pct", 0.5)             # sell 50% of SOL on spike
        self.buy_pct = config.get("buy_pct", 0.5)              # buy with 50% of USDC on dip
        self.max_hold_minutes = config.get("max_hold_minutes", 60)  # 1h max hold

        # Correction targets
        self.up_correction_target = config.get("up_correction_target", -0.5)  # buy back after -0.5%
        self.down_bounce_target = config.get("down_bounce_target", 0.5)       # sell after +0.5%

        # Jupiter swap fee
        self.swap_fee_pct = config.get("swap_fee_pct", 0.3)  # ~0.3% round trip

        # Price history for spike detection (rolling window)
        self._price_history: deque = deque(maxlen=20)  # last 20 price points

        # State
        self.position: Optional[SwapPosition] = None
        self.closed_trades: list[SwapClosedTrade] = []
        self.total_trades: int = 0

        # Cooldown to prevent rapid re-entry
        self._last_trade_time: float = 0
        self._cooldown_seconds = config.get("cooldown_seconds", 300)  # 5 min cooldown

        self._load_state()

    def update_price(self, price: float, high: float = 0, low: float = 0,
                     prev_close: float = 0) -> Optional[dict]:
        """Feed a new price point. Returns signal dict if spike detected.

        For candle data: pass close, high, low, prev_close
        For real-time: pass price (high=low=price)
        """
        self._price_history.append({
            "price": price, "high": high or price,
            "low": low or price, "time": time.time()
        })

        signal = None

        # Check if we have an open position to manage
        if self.position:
            signal = self._check_exit(price)
            return signal

        # Cooldown check
        if time.time() - self._last_trade_time < self._cooldown_seconds:
            return None

        # Detect UP spike (wick above previous close)
        if prev_close > 0 and high > 0:
            up_wick = (high / prev_close - 1) * 100
            correction = (price / high - 1) * 100  # how much it's pulled back from high

            if up_wick >= self.up_spike_pct and correction < -0.3:
                signal = {
                    "type": "sell_spike",
                    "trigger": "up_spike",
                    "wick_pct": round(up_wick, 2),
                    "correction_from_high": round(correction, 2),
                    "price": price,
                    "high": high,
                }

        # Detect DOWN spike (wick below previous close)
        if prev_close > 0 and low > 0:
            down_wick = (low / prev_close - 1) * 100
            bounce = (price / low - 1) * 100  # how much it's bounced from low

            if down_wick <= -self.down_spike_pct and bounce > 0.3:
                signal = {
                    "type": "buy_dip",
                    "trigger": "down_spike",
                    "wick_pct": round(down_wick, 2),
                    "bounce_from_low": round(bounce, 2),
                    "price": price,
                    "low": low,
                }

        return signal

    def execute_signal(self, signal: dict, sol_balance: float,
                       usdc_balance: float) -> Optional[SwapPosition]:
        """Execute a swap based on the signal. Returns position if opened."""

        if self.position:
            return None

        now = datetime.now(timezone.utc).isoformat()

        if signal["type"] == "sell_spike":
            # Sell SOL → USDC
            sell_sol = sol_balance * self.sell_pct
            if sell_sol < 0.01:
                return None
            usdc_received = sell_sol * signal["price"] * (1 - self.swap_fee_pct / 200)

            self.position = SwapPosition(
                direction="sold_spike",
                trigger_price=signal["high"],
                entry_price=signal["price"],
                sol_amount=sell_sol,
                usdc_amount=usdc_received,
                entry_time=now,
                max_hold_candles=self.max_hold_minutes,
            )
            self.total_trades += 1
            self._last_trade_time = time.time()
            self._save_state()

            logger.info(
                f"SPIKE SELL: {sell_sol:.2f} SOL @ ${signal['price']:.2f} | "
                f"Wick: +{signal['wick_pct']}% | Got ${usdc_received:.2f} USDC"
            )
            return self.position

        elif signal["type"] == "buy_dip":
            # Buy SOL with USDC
            buy_usdc = usdc_balance * self.buy_pct
            if buy_usdc < 1:
                # Use SOL value as USDC proxy
                buy_usdc = sol_balance * signal["price"] * self.buy_pct
            sol_bought = buy_usdc / signal["price"] * (1 - self.swap_fee_pct / 200)

            self.position = SwapPosition(
                direction="bought_dip",
                trigger_price=signal["low"],
                entry_price=signal["price"],
                sol_amount=sol_bought,
                usdc_amount=buy_usdc,
                entry_time=now,
                max_hold_candles=self.max_hold_minutes,
            )
            self.total_trades += 1
            self._last_trade_time = time.time()
            self._save_state()

            logger.info(
                f"DIP BUY: {sol_bought:.2f} SOL @ ${signal['price']:.2f} | "
                f"Dip: {signal['wick_pct']}% | Spent ${buy_usdc:.2f} USDC"
            )
            return self.position

        return None

    def _check_exit(self, current_price: float) -> Optional[dict]:
        """Check if position should be closed."""
        if not self.position:
            return None

        pos = self.position
        entry_time = datetime.fromisoformat(pos.entry_time.replace("Z", "+00:00"))
        hold_secs = (datetime.now(timezone.utc) - entry_time).total_seconds()
        hold_mins = hold_secs / 60

        exit_reason = None

        if pos.direction == "sold_spike":
            # We sold SOL, waiting for price to drop to buy back cheaper
            correction = (current_price / pos.entry_price - 1) * 100
            if correction <= self.up_correction_target:
                exit_reason = "correction"
            elif hold_mins >= pos.max_hold_candles:
                exit_reason = "timeout"

        elif pos.direction == "bought_dip":
            # We bought SOL, waiting for price to bounce to sell higher
            bounce = (current_price / pos.entry_price - 1) * 100
            if bounce >= self.down_bounce_target:
                exit_reason = "bounce"
            elif hold_mins >= pos.max_hold_candles:
                exit_reason = "timeout"

        if exit_reason:
            return self._close_position(current_price, exit_reason, int(hold_secs))

        return None

    def _close_position(self, exit_price: float, reason: str,
                        hold_seconds: int) -> dict:
        """Close position and record trade."""
        pos = self.position
        if not pos:
            return {}

        if pos.direction == "sold_spike":
            # Buy back SOL with the USDC we got
            sol_bought_back = pos.usdc_amount / exit_price * (1 - self.swap_fee_pct / 200)
            pnl_sol = sol_bought_back - pos.sol_amount
            pnl_pct = (sol_bought_back / pos.sol_amount - 1) * 100
        else:
            # Sell the SOL we bought at dip
            usdc_received = pos.sol_amount * exit_price * (1 - self.swap_fee_pct / 200)
            pnl_sol = (usdc_received - pos.usdc_amount) / exit_price
            pnl_pct = (usdc_received / pos.usdc_amount - 1) * 100

        trade = SwapClosedTrade(
            direction=pos.direction,
            entry_price=pos.entry_price,
            exit_price=exit_price,
            sol_amount=pos.sol_amount,
            pnl_sol=round(pnl_sol, 4),
            pnl_pct=round(pnl_pct, 2),
            entry_time=pos.entry_time,
            exit_time=datetime.now(timezone.utc).isoformat(),
            hold_seconds=hold_seconds,
            exit_reason=reason,
        )
        self.closed_trades.append(trade)

        emoji = "+" if pnl_sol >= 0 else "-"
        logger.info(
            f"SWAP CLOSE ({reason}): {pos.direction} | "
            f"${pos.entry_price:.2f} → ${exit_price:.2f} | "
            f"PnL: {pnl_sol:+.4f} SOL ({pnl_pct:+.2f}%) | Hold: {hold_seconds//60}min"
        )

        self.position = None
        self._save_state()
        self._log_trade(trade)

        return {"closed": True, "pnl_sol": pnl_sol, "reason": reason}

    def get_stats(self) -> dict:
        wins = [t for t in self.closed_trades if t.pnl_sol > 0]
        losses = [t for t in self.closed_trades if t.pnl_sol <= 0]
        total_pnl = sum(t.pnl_sol for t in self.closed_trades)

        return {
            "total_trades": len(self.closed_trades),
            "wins": len(wins),
            "losses": len(losses),
            "win_rate": round(len(wins) / len(self.closed_trades) * 100, 1) if self.closed_trades else 0,
            "total_pnl_sol": round(total_pnl, 4),
            "has_position": self.position is not None,
            "position_direction": self.position.direction if self.position else None,
            "avg_hold_mins": round(np.mean([t.hold_seconds / 60 for t in self.closed_trades]), 1) if self.closed_trades else 0,
        }

    def _load_state(self):
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        state_file = DATA_DIR / "spike_swap_state.json"
        if state_file.exists():
            try:
                data = json.loads(state_file.read_text())
                if data.get("position"):
                    self.position = SwapPosition(**data["position"])
                self.closed_trades = [SwapClosedTrade(**t) for t in data.get("closed_trades", [])]
                self.total_trades = data.get("total_trades", 0)
            except Exception as e:
                logger.error(f"Failed to load spike swap state: {e}")

    def _save_state(self):
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        state_file = DATA_DIR / "spike_swap_state.json"
        data = {
            "position": asdict(self.position) if self.position else None,
            "closed_trades": [asdict(t) for t in self.closed_trades[-200:]],
            "total_trades": self.total_trades,
        }
        state_file.write_text(json.dumps(data, indent=2))

    def _log_trade(self, trade: SwapClosedTrade):
        trades = []
        if SWAP_LOG.exists():
            try:
                trades = json.loads(SWAP_LOG.read_text())
            except Exception:
                pass
        trades.append(asdict(trade))
        SWAP_LOG.write_text(json.dumps(trades, indent=2))


# numpy import for get_stats
import numpy as np
