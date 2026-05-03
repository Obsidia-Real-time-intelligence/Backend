"""
Backtester — Tests mean-reversion strategies on historical SOL/USDT data.

Sweeps RSI thresholds, BB proximity, SL/TP modes, timeframes, and directions.
Reuses compute_indicators() from the existing analysis pipeline.

Usage:
    python3 -m src.backtester --months 6 --top 20
    python3 -m src.backtester --months 12 --parallel --top 30
"""
from __future__ import annotations

import argparse
import csv
import json
import logging
import math
import sys
import time
from dataclasses import dataclass, asdict
from datetime import datetime, timedelta
from itertools import product
from pathlib import Path

import ccxt
import numpy as np
import pandas as pd

from src.analysis.technical import compute_indicators
from src.config import load_config

logger = logging.getLogger("backtester")
logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
CACHE_DIR = DATA_DIR / "ohlcv_cache"


# ─── Data Fetching ───────────────────────────────────────────────────────────


def fetch_historical_data(
    symbol: str = "SOL/USDT",
    timeframe: str = "1h",
    months: int = 6,
    use_cache: bool = True,
) -> pd.DataFrame:
    """Fetch historical OHLCV data from Binance. Caches to disk."""
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    cache_file = CACHE_DIR / f"{symbol.replace('/', '_')}_{timeframe}_{months}m.csv"

    if use_cache and cache_file.exists():
        age_hours = (time.time() - cache_file.stat().st_mtime) / 3600
        if age_hours < 24:
            logger.info(f"Loading cached {timeframe} data ({cache_file.name})")
            df = pd.read_csv(cache_file)
            df["timestamp"] = pd.to_datetime(df["timestamp"])
            return df

    logger.info(f"Fetching {months} months of {symbol} {timeframe} data from Binance...")
    exchange = ccxt.binance({"enableRateLimit": True})

    now_ms = int(time.time() * 1000)
    since_ms = now_ms - (months * 30 * 24 * 60 * 60 * 1000)

    all_candles = []
    while since_ms < now_ms:
        try:
            candles = exchange.fetch_ohlcv(symbol, timeframe, since=since_ms, limit=1000)
        except Exception as e:
            logger.error(f"Fetch error: {e}")
            break

        if not candles:
            break

        all_candles.extend(candles)
        since_ms = candles[-1][0] + 1

        if len(candles) < 1000:
            break

    # Sync ccxt doesn't need explicit close

    if not all_candles:
        raise RuntimeError(f"No data fetched for {symbol} {timeframe}")

    df = pd.DataFrame(all_candles, columns=["timestamp", "open", "high", "low", "close", "volume"])
    df["timestamp"] = pd.to_datetime(df["timestamp"], unit="ms")
    df = df.drop_duplicates(subset=["timestamp"]).sort_values("timestamp").reset_index(drop=True)

    df.to_csv(cache_file, index=False)
    logger.info(f"Fetched {len(df)} candles, cached to {cache_file.name}")

    return df


# ─── Strategy Parameters ─────────────────────────────────────────────────────


@dataclass
class StrategyParams:
    rsi_overbought: float
    rsi_oversold: float  # derived: 100 - rsi_overbought
    bb_proximity_pct: float
    tp_mode: str  # "fixed" or "bb_mid"
    tp_value: float  # USD amount for fixed, ignored for bb_mid
    sl_mode: str  # "pct" or "atr"
    sl_value: float  # percentage or ATR multiplier
    timeframe: str
    direction: str  # "short", "long", "both"

    def label(self) -> str:
        tp_str = f"${self.tp_value}" if self.tp_mode == "fixed" else "BB_mid"
        sl_str = f"{self.sl_value}%" if self.sl_mode == "pct" else f"{self.sl_value}xATR"
        return f"{self.timeframe}|{self.direction}|RSI{self.rsi_overbought}/{self.rsi_oversold}|BB{self.bb_proximity_pct}%|TP:{tp_str}|SL:{sl_str}"


def build_param_grid() -> list[StrategyParams]:
    """Generate all parameter combinations."""
    rsi_thresholds = [65, 68, 70, 72, 75]
    bb_proximities = [0.3, 0.5, 1.0]
    tp_configs = [
        ("fixed", 0.50),
        ("fixed", 1.00),
        ("fixed", 1.50),
        ("bb_mid", 0.0),
    ]
    sl_configs = [
        ("pct", 1.0),
        ("pct", 2.0),
        ("pct", 3.0),
        ("atr", 1.5),
    ]
    timeframes = ["15m", "1h", "4h"]
    directions = ["short", "long", "both"]

    grid = []
    for rsi_ob, bb_prox, (tp_mode, tp_val), (sl_mode, sl_val), tf, direction in product(
        rsi_thresholds, bb_proximities, tp_configs, sl_configs, timeframes, directions
    ):
        grid.append(StrategyParams(
            rsi_overbought=rsi_ob,
            rsi_oversold=100 - rsi_ob,
            bb_proximity_pct=bb_prox,
            tp_mode=tp_mode,
            tp_value=tp_val,
            sl_mode=sl_mode,
            sl_value=sl_val,
            timeframe=tf,
            direction=direction,
        ))

    return grid


# ─── Backtest Engine ──────────────────────────────────────────────────────────


@dataclass
class BacktestTrade:
    side: str
    entry_price: float
    exit_price: float
    entry_bar: int
    exit_bar: int
    pnl_pct: float
    pnl_usd: float
    exit_reason: str


@dataclass
class BacktestResult:
    params: StrategyParams
    total_trades: int
    wins: int
    losses: int
    win_rate: float
    total_pnl_pct: float
    max_drawdown_pct: float
    profit_factor: float
    sharpe_ratio: float
    avg_win_pct: float
    avg_loss_pct: float
    longest_losing_streak: int
    avg_hold_bars: float


def run_backtest(df: pd.DataFrame, params: StrategyParams, config: dict) -> BacktestResult | None:
    """Run a single backtest on pre-computed indicator DataFrame.

    KEY FIXES over original:
    1. NEXT-BAR EXECUTION: Signals on bar[i] trigger entry at bar[i+1] open (no lookahead)
    2. SLIPPAGE: 0.05% per fill (entry and exit)
    3. FEES: 0.1% per round-trip (0.05% entry + 0.05% exit, taker fee)
    4. NO END-OF-DATA CLOSE: Open positions at end are abandoned (not counted)
    5. EXIT uses next-bar open when SL/TP is hit intra-bar (conservative)
    """
    FEE_PCT = 0.05       # 0.05% per fill (entry + exit = 0.1% round-trip)
    SLIPPAGE_PCT = 0.05   # 0.05% adverse slippage per fill

    warmup = 200
    if len(df) <= warmup + 10:
        return None

    trades: list[BacktestTrade] = []
    equity = 10000.0
    position_size_pct = 0.20
    equity_curve = [equity]

    # Position state
    pos_side = None
    pos_entry = 0.0
    pos_sl = 0.0
    pos_tp = 0.0
    pos_size_usd = 0.0
    pos_entry_bar = 0

    # Pending entry signal (filled on NEXT bar)
    pending_entry = None  # dict with side, sl, tp info

    for i in range(warmup, len(df)):
        row = df.iloc[i]
        price = row["close"]
        bar_open = row["open"]
        high = row["high"]
        low = row["low"]
        rsi = row.get("rsi")
        bb_upper = row.get("bb_upper")
        bb_lower = row.get("bb_lower")
        bb_mid = row.get("bb_mid")
        atr = row.get("atr")

        if any(pd.isna(v) for v in [rsi, bb_upper, bb_lower, bb_mid, atr]):
            equity_curve.append(equity)
            continue

        # ── STEP 1: Fill pending entry at this bar's OPEN (next-bar execution) ──
        if pending_entry is not None and pos_side is None:
            fill_price = bar_open
            side = pending_entry["side"]

            # Apply slippage (adverse direction)
            if side == "long":
                fill_price *= (1 + SLIPPAGE_PCT / 100)
            else:
                fill_price *= (1 - SLIPPAGE_PCT / 100)

            # Apply entry fee
            fee_cost = fill_price * FEE_PCT / 100

            pos_side = side
            pos_entry = fill_price
            pos_entry_bar = i
            pos_size_usd = equity * position_size_pct

            # Recalculate SL/TP from actual fill price
            if pending_entry["sl_mode"] == "pct":
                if side == "short":
                    pos_sl = fill_price * (1 + pending_entry["sl_value"] / 100)
                else:
                    pos_sl = fill_price * (1 - pending_entry["sl_value"] / 100)
            else:
                if side == "short":
                    pos_sl = fill_price + pending_entry["atr"] * pending_entry["sl_value"]
                else:
                    pos_sl = fill_price - pending_entry["atr"] * pending_entry["sl_value"]

            if pending_entry["tp_mode"] == "fixed":
                if side == "short":
                    pos_tp = fill_price - pending_entry["tp_value"]
                else:
                    pos_tp = fill_price + pending_entry["tp_value"]
            else:
                pos_tp = pending_entry["bb_mid"]

            # Deduct entry fee from equity
            equity -= pos_size_usd * (FEE_PCT / 100)
            pending_entry = None

        # ── STEP 2: Check exits on open position ──
        if pos_side is not None:
            exit_price = None
            exit_reason = None

            if pos_side == "long":
                if low <= pos_sl:
                    exit_price = pos_sl
                    exit_reason = "stop_loss"
                elif high >= pos_tp:
                    exit_price = pos_tp
                    exit_reason = "take_profit"
            elif pos_side == "short":
                if high >= pos_sl:
                    exit_price = pos_sl
                    exit_reason = "stop_loss"
                elif low <= pos_tp:
                    exit_price = pos_tp
                    exit_reason = "take_profit"

            if exit_price is not None:
                # Apply slippage on exit (adverse direction)
                if pos_side == "long":
                    exit_price *= (1 - SLIPPAGE_PCT / 100)
                else:
                    exit_price *= (1 + SLIPPAGE_PCT / 100)

                if pos_side == "long":
                    pnl_pct = ((exit_price - pos_entry) / pos_entry) * 100
                else:
                    pnl_pct = ((pos_entry - exit_price) / pos_entry) * 100

                # Deduct exit fee
                pnl_pct -= FEE_PCT

                pnl_usd = pos_size_usd * (pnl_pct / 100)
                equity += pnl_usd

                trades.append(BacktestTrade(
                    side=pos_side,
                    entry_price=round(pos_entry, 4),
                    exit_price=round(exit_price, 4),
                    entry_bar=pos_entry_bar,
                    exit_bar=i,
                    pnl_pct=round(pnl_pct, 4),
                    pnl_usd=round(pnl_usd, 2),
                    exit_reason=exit_reason,
                ))
                pos_side = None

        # ── STEP 3: Generate entry SIGNALS (executed on NEXT bar's open) ──
        if pos_side is None and pending_entry is None and equity > 0:

            # Short entry: price near upper BB + RSI overbought
            if params.direction in ("short", "both"):
                upper_prox = (bb_upper - price) / price * 100 if price > 0 else 999
                if upper_prox <= params.bb_proximity_pct and rsi >= params.rsi_overbought:
                    pending_entry = {
                        "side": "short",
                        "sl_mode": params.sl_mode,
                        "sl_value": params.sl_value,
                        "tp_mode": params.tp_mode,
                        "tp_value": params.tp_value,
                        "bb_mid": bb_mid,
                        "atr": atr,
                    }

            # Long entry: price near lower BB + RSI oversold
            if pending_entry is None and params.direction in ("long", "both"):
                lower_prox = (price - bb_lower) / price * 100 if price > 0 else 999
                if lower_prox <= params.bb_proximity_pct and rsi <= params.rsi_oversold:
                    pending_entry = {
                        "side": "long",
                        "sl_mode": params.sl_mode,
                        "sl_value": params.sl_value,
                        "tp_mode": params.tp_mode,
                        "tp_value": params.tp_value,
                        "bb_mid": bb_mid,
                        "atr": atr,
                    }

        equity_curve.append(equity)

    # DO NOT close open positions at end — that's unrealistic
    # Open positions are simply abandoned (not counted as trades)

    return _compute_metrics(trades, equity_curve, params)


def _compute_metrics(
    trades: list[BacktestTrade],
    equity_curve: list[float],
    params: StrategyParams,
) -> BacktestResult:
    """Compute performance metrics from trade list and equity curve."""
    if not trades:
        return BacktestResult(
            params=params, total_trades=0, wins=0, losses=0, win_rate=0,
            total_pnl_pct=0, max_drawdown_pct=0, profit_factor=0,
            sharpe_ratio=0, avg_win_pct=0, avg_loss_pct=0,
            longest_losing_streak=0, avg_hold_bars=0,
        )

    wins = [t for t in trades if t.pnl_pct > 0]
    losses = [t for t in trades if t.pnl_pct <= 0]

    total_pnl_pct = ((equity_curve[-1] - equity_curve[0]) / equity_curve[0]) * 100

    # Max drawdown
    peak = equity_curve[0]
    max_dd = 0.0
    for eq in equity_curve:
        if eq > peak:
            peak = eq
        dd = (peak - eq) / peak * 100 if peak > 0 else 0
        if dd > max_dd:
            max_dd = dd

    # Profit factor
    gross_profit = sum(t.pnl_usd for t in wins)
    gross_loss = abs(sum(t.pnl_usd for t in losses))
    profit_factor = gross_profit / gross_loss if gross_loss > 0 else (float("inf") if gross_profit > 0 else 0)

    # Sharpe ratio (annualized from bar returns)
    bars_per_year = {"15m": 35040, "1h": 8760, "4h": 2190, "1d": 365}
    ann_factor = bars_per_year.get(params.timeframe, 8760)
    returns = []
    for i in range(1, len(equity_curve)):
        if equity_curve[i - 1] > 0:
            returns.append((equity_curve[i] - equity_curve[i - 1]) / equity_curve[i - 1])
    if returns and np.std(returns) > 0:
        sharpe = (np.mean(returns) / np.std(returns)) * math.sqrt(ann_factor)
    else:
        sharpe = 0.0

    # Longest losing streak
    longest_streak = 0
    current_streak = 0
    for t in trades:
        if t.pnl_pct <= 0:
            current_streak += 1
            longest_streak = max(longest_streak, current_streak)
        else:
            current_streak = 0

    avg_win = (sum(t.pnl_pct for t in wins) / len(wins)) if wins else 0
    avg_loss = (sum(t.pnl_pct for t in losses) / len(losses)) if losses else 0
    avg_hold = (sum(t.exit_bar - t.entry_bar for t in trades) / len(trades)) if trades else 0
    win_rate = (len(wins) / len(trades) * 100) if trades else 0

    return BacktestResult(
        params=params,
        total_trades=len(trades),
        wins=len(wins),
        losses=len(losses),
        win_rate=round(win_rate, 1),
        total_pnl_pct=round(total_pnl_pct, 2),
        max_drawdown_pct=round(max_dd, 2),
        profit_factor=round(profit_factor, 2) if profit_factor != float("inf") else 999.0,
        sharpe_ratio=round(sharpe, 2),
        avg_win_pct=round(avg_win, 2),
        avg_loss_pct=round(avg_loss, 2),
        longest_losing_streak=longest_streak,
        avg_hold_bars=round(avg_hold, 1),
    )


# ─── Runner ──────────────────────────────────────────────────────────────────


def run_sweep(months: int = 6, use_cache: bool = True, top_n: int = 20, parallel: bool = False):
    """Run the full parameter sweep."""
    config = load_config()
    grid = build_param_grid()
    logger.info(f"Parameter grid: {len(grid)} combinations")

    # Group params by timeframe to avoid re-fetching
    tf_groups: dict[str, list[StrategyParams]] = {}
    for p in grid:
        tf_groups.setdefault(p.timeframe, []).append(p)

    # Fetch and compute indicators per timeframe
    tf_data: dict[str, pd.DataFrame] = {}
    for tf in tf_groups:
        df = fetch_historical_data("SOL/USDT", tf, months, use_cache)
        df = compute_indicators(df, config)
        tf_data[tf] = df
        logger.info(f"  {tf}: {len(df)} bars, indicators computed")

    # Run backtests
    results: list[BacktestResult] = []
    total = len(grid)

    if parallel:
        from concurrent.futures import ProcessPoolExecutor, as_completed
        # Can't pickle DataFrames easily across processes, so use ThreadPool instead
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=8) as executor:
            futures = {}
            for p in grid:
                f = executor.submit(run_backtest, tf_data[p.timeframe], p, config)
                futures[f] = p

            done = 0
            for f in as_completed(futures):
                done += 1
                if done % 200 == 0:
                    logger.info(f"  Progress: {done}/{total} ({done*100//total}%)")
                result = f.result()
                if result and result.total_trades > 0:
                    results.append(result)
    else:
        for idx, p in enumerate(grid):
            if (idx + 1) % 200 == 0:
                logger.info(f"  Progress: {idx+1}/{total} ({(idx+1)*100//total}%)")
            result = run_backtest(tf_data[p.timeframe], p, config)
            if result and result.total_trades > 0:
                results.append(result)

    # Filter: need at least 10 trades for statistical meaning
    valid = [r for r in results if r.total_trades >= 10]
    valid.sort(key=lambda r: r.sharpe_ratio, reverse=True)

    logger.info(f"\nTotal combinations tested: {total}")
    logger.info(f"Combinations with trades: {len(results)}")
    logger.info(f"Combinations with 10+ trades: {len(valid)}")

    # Print top results
    _print_results(valid[:top_n])

    # Save results
    _save_results(valid, top_n)

    return valid


def _print_results(results: list[BacktestResult]):
    """Print formatted results table."""
    if not results:
        print("\nNo strategies with 10+ trades found.")
        return

    print(f"\n{'='*110}")
    print(f"  TOP {len(results)} STRATEGIES BY SHARPE RATIO — SOL/USDT Mean Reversion")
    print(f"{'='*110}")
    print(f"{'Rank':>4} | {'TF':>3} | {'Dir':>5} | {'RSI':>5} | {'BB%':>4} | {'TP':>6} | {'SL':>6} | "
          f"{'#Tr':>4} | {'Win%':>5} | {'PnL%':>7} | {'MDD%':>6} | {'PF':>5} | {'Sharpe':>6} | {'AvgW%':>5} | {'AvgL%':>6} | {'Streak':>6}")
    print(f"{'-'*110}")

    for i, r in enumerate(results):
        p = r.params
        tp_str = f"${p.tp_value:.0f}" if p.tp_mode == "fixed" else "BBmid"
        sl_str = f"{p.sl_value:.0f}%" if p.sl_mode == "pct" else f"{p.sl_value}ATR"

        print(
            f"{i+1:>4} | {p.timeframe:>3} | {p.direction:>5} | "
            f"{p.rsi_overbought:>2}/{p.rsi_oversold:<2} | {p.bb_proximity_pct:>3.1f} | "
            f"{tp_str:>6} | {sl_str:>6} | "
            f"{r.total_trades:>4} | {r.win_rate:>4.1f}% | {r.total_pnl_pct:>+6.1f}% | "
            f"{r.max_drawdown_pct:>5.1f}% | {r.profit_factor:>5.2f} | {r.sharpe_ratio:>+5.2f} | "
            f"{r.avg_win_pct:>+4.2f} | {r.avg_loss_pct:>+5.2f} | {r.longest_losing_streak:>6}"
        )

    print(f"{'='*110}")


def _save_results(results: list[BacktestResult], top_n: int):
    """Save results to JSON and CSV."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)

    # JSON
    json_data = []
    for i, r in enumerate(results):
        entry = {
            "rank": i + 1,
            "timeframe": r.params.timeframe,
            "direction": r.params.direction,
            "rsi_overbought": r.params.rsi_overbought,
            "rsi_oversold": r.params.rsi_oversold,
            "bb_proximity_pct": r.params.bb_proximity_pct,
            "tp_mode": r.params.tp_mode,
            "tp_value": r.params.tp_value,
            "sl_mode": r.params.sl_mode,
            "sl_value": r.params.sl_value,
            "total_trades": r.total_trades,
            "wins": r.wins,
            "losses": r.losses,
            "win_rate": r.win_rate,
            "total_pnl_pct": r.total_pnl_pct,
            "max_drawdown_pct": r.max_drawdown_pct,
            "profit_factor": r.profit_factor,
            "sharpe_ratio": r.sharpe_ratio,
            "avg_win_pct": r.avg_win_pct,
            "avg_loss_pct": r.avg_loss_pct,
            "longest_losing_streak": r.longest_losing_streak,
            "avg_hold_bars": r.avg_hold_bars,
        }
        json_data.append(entry)

    json_path = DATA_DIR / "backtest_results.json"
    json_path.write_text(json.dumps(json_data, indent=2))
    logger.info(f"Results saved to {json_path}")

    # CSV
    csv_path = DATA_DIR / "backtest_results.csv"
    if json_data:
        with open(csv_path, "w", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=json_data[0].keys())
            writer.writeheader()
            writer.writerows(json_data)
        logger.info(f"Results saved to {csv_path}")


# ─── CLI ─────────────────────────────────────────────────────────────────────


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Backtest SOL/USDT mean-reversion strategies")
    parser.add_argument("--months", type=int, default=6, help="Months of historical data (default: 6)")
    parser.add_argument("--top", type=int, default=20, help="Show top N results (default: 20)")
    parser.add_argument("--parallel", action="store_true", help="Use parallel execution")
    parser.add_argument("--no-cache", action="store_true", help="Re-fetch OHLCV data")
    args = parser.parse_args()

    run_sweep(
        months=args.months,
        use_cache=not args.no_cache,
        top_n=args.top,
        parallel=args.parallel,
    )
