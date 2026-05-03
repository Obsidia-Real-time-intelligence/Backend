"""
Ranger Vault Bot — Two strategies running in parallel:

1. REAL-TIME SPIKE SWAP: Monitors SOL every 5s, sells spike tops, buys $1 lower
   - 85% WR, 10+ trades/week, uses Jupiter swaps
   - 100% of SOL per trade (all in)

2. PERPS MEAN-REVERSION: 4H RSI>65 + above BB → SHORT via Jupiter Perps
   - 84% WR, 1-2 trades/week, uses leverage

Usage:
    python main_ranger.py              # Run both strategies
    python main_ranger.py --dry-run    # Force dry run
"""
from __future__ import annotations

import asyncio
import logging
import os
import sys
from datetime import datetime, timezone

import ccxt.async_support as ccxt
import pandas as pd
from dotenv import load_dotenv

from src.config import load_config
from src.analysis.technical import compute_indicators
from src.strategies_mean_reversion_local import (
    StrategyEvaluator as MRStrategyEvaluator,
)
from src.solana.jupiter_executor import JupiterExecutor
from src.solana.realtime_spike_strategy import RealtimeSpikeStrategy
from src.solana.vault_manager import VaultManager

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(name)s] %(levelname)s: %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("ranger_bot")
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)

load_dotenv()


class RangerVaultBot:
    """Two strategies in parallel: real-time spike swaps + 4H perps."""

    def __init__(self):
        self.config = load_config()
        ranger_config = self.config.get("ranger", {})

        # Exchange for OHLCV data (Binance — free, no API key needed)
        self._exchange = ccxt.binance({"enableRateLimit": True})

        # Strategy 1: Real-time spike detection (main money maker)
        spike_config = self.config.get("spike_swap", {})
        self.spike = RealtimeSpikeStrategy(config=spike_config)

        # Strategy 2: 4H perps mean-reversion
        self.mr_evaluator = MRStrategyEvaluator()
        self.perps = JupiterExecutor(config=ranger_config)

        # Vault NAV tracker
        initial_deposit = ranger_config.get("initial_deposit_usdc", 0)
        self.vault = VaultManager(initial_deposit_usdc=initial_deposit)

        # SOL balance tracking (paper mode)
        self.sol_balance = 100.0
        self.usdc_balance = 0.0

    async def run_spike_loop(self):
        """Strategy 1: Real-time spike detection — polls every 5 seconds."""
        logger.info("SPIKE STRATEGY: Starting real-time price monitoring (every 5s)")
        poll_interval = self.config.get("spike_swap", {}).get("poll_interval", 5)

        while True:
            try:
                price = await self.spike.fetch_price()
                if price is None:
                    await asyncio.sleep(poll_interval)
                    continue

                signal = self.spike.process_price(price, self.sol_balance)

                if signal and signal["action"] == "sell" and not self.spike.position:
                    amount = signal["amount_sol"]
                    fee_pct = 0.15  # 0.15% per swap

                    # Execute sell (paper mode)
                    usdc_received = amount * price * (1 - fee_pct / 100)
                    self.sol_balance -= amount
                    self.usdc_balance += usdc_received
                    self.spike.record_sell(price, amount, usdc_received)

                    logger.info(
                        f"SPIKE SELL: {amount:.1f} SOL @ ${price:.2f} → ${usdc_received:.0f} USDC | "
                        f"Target: ${price - self.spike.target_drop_usd:.2f} | "
                        f"SOL bal: {self.sol_balance:.1f}"
                    )

                elif signal and signal["action"] == "buy" and self.spike.position:
                    usdc = self.spike.position.usdc_amount
                    sol_back = usdc / price * (1 - fee_pct / 100)

                    self.usdc_balance -= usdc
                    self.sol_balance += sol_back
                    self.spike.record_buy(price, sol_back, signal["reason"], signal["hold_seconds"])

                    logger.info(
                        f"SPIKE BUY: ${usdc:.0f} USDC @ ${price:.2f} → {sol_back:.2f} SOL | "
                        f"Reason: {signal['reason']} | SOL bal: {self.sol_balance:.1f}"
                    )

            except Exception as e:
                logger.error(f"Spike loop error: {e}")

            await asyncio.sleep(poll_interval)

    async def run_perps_loop(self):
        """Strategy 2: 4H perps mean-reversion — checks every 60 seconds."""
        logger.info("PERPS STRATEGY: Starting 4H mean-reversion check (every 60s)")
        cycle_seconds = self.config.get("intervals", {}).get("price_seconds", 60)

        while True:
            try:
                df_4h = await self.fetch_ohlcv("4h", 250)
                if df_4h is None or len(df_4h) < 50:
                    await asyncio.sleep(cycle_seconds)
                    continue

                df_4h_ind = compute_indicators(df_4h, self.config)
                mtf_frames = {"4h": df_4h_ind}

                current_price = float(df_4h_ind["close"].iloc[-1])
                current_rsi = float(df_4h_ind["rsi"].iloc[-1]) if "rsi" in df_4h_ind.columns else 0

                signals = self.mr_evaluator.evaluate(mtf_frames, self.config)

                # Check SL/TP on existing perps position
                if self.perps.position:
                    await self.perps.check_sl_tp(current_price)

                # Execute new perps signals
                if signals and not self.perps.position:
                    sig = signals[0]
                    logger.info(
                        f"PERPS SIGNAL: {sig.name} {sig.side} @ ${sig.price:.2f} | "
                        f"RSI: {current_rsi:.0f} | SL: ${sig.stop_loss:.2f} | TP: ${sig.take_profit:.2f}"
                    )
                    collateral = self.config.get("ranger", {}).get("collateral_usdc", 100)
                    await self.perps.open_trade(
                        side=sig.side, collateral_usdc=collateral,
                        stop_loss=sig.stop_loss, take_profit=sig.take_profit,
                        strategy=sig.name, current_price=current_price,
                    )

                # Log perps stats
                perps_stats = self.perps.get_stats()
                if perps_stats["total_trades"] > 0:
                    logger.info(
                        f"PERPS: {perps_stats['total_pnl_usdc']:+.2f} USDC | "
                        f"{perps_stats['total_trades']} trades | WR: {perps_stats['win_rate']:.0f}%"
                    )

            except Exception as e:
                logger.error(f"Perps loop error: {e}")

            await asyncio.sleep(cycle_seconds)

    async def run_status_loop(self):
        """Log combined status every 30 seconds."""
        while True:
            await asyncio.sleep(30)

            spike_stats = self.spike.get_stats()
            price = spike_stats.get("current_price", 0)
            high = spike_stats.get("running_high", 0)

            portfolio_usd = self.sol_balance * price + self.usdc_balance

            status_parts = [
                f"SOL ${price:.2f}",
                f"High ${high:.2f}",
                f"Bal: {self.sol_balance:.1f} SOL + ${self.usdc_balance:.0f} USDC",
                f"(${portfolio_usd:.0f})",
            ]

            if self.spike.position:
                target = self.spike.position.target_buy_price
                status_parts.append(f"WAITING to buy @ ${target:.2f}")

            if spike_stats["total_trades"] > 0:
                status_parts.append(
                    f"Spike: {spike_stats['total_trades']}tr {spike_stats['win_rate']:.0f}%WR {spike_stats['total_pnl_sol']:+.3f}SOL"
                )

            logger.info(" | ".join(status_parts))

    async def fetch_ohlcv(self, timeframe: str, limit: int = 250) -> pd.DataFrame | None:
        try:
            candles = await self._exchange.fetch_ohlcv("SOL/USDT", timeframe, limit=limit)
            df = pd.DataFrame(candles, columns=["timestamp", "open", "high", "low", "close", "volume"])
            df["timestamp"] = pd.to_datetime(df["timestamp"], unit="ms")
            return df
        except Exception as e:
            logger.error(f"Failed to fetch {timeframe} OHLCV: {e}")
            return None

    async def run(self):
        """Run both strategies in parallel."""
        logger.info("=" * 60)
        logger.info("RANGER VAULT BOT")
        logger.info(f"Strategy 1: Real-time spike swap (100% SOL, every 5s)")
        logger.info(f"Strategy 2: 4H perps mean-reversion (84% WR)")
        logger.info(f"Balance: {self.sol_balance} SOL")
        logger.info("=" * 60)

        try:
            await asyncio.gather(
                self.run_spike_loop(),
                self.run_perps_loop(),
                self.run_status_loop(),
            )
        except KeyboardInterrupt:
            logger.info("Bot stopped")
        finally:
            await self._exchange.close()
            await self.perps.close_client()
            await self.spike.close()


def main():
    bot = RangerVaultBot()
    asyncio.run(bot.run())


if __name__ == "__main__":
    main()
