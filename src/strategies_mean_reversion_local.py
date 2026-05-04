"""
Backtested Mean-Reversion Strategies — live paper trading + alerts.

Based on 6-month backtest of 2,160 parameter combinations on SOL/USDT.
Now with REALISTIC backtest (next-bar execution, slippage, fees).

Strategy 1 "Scalper":  1h Short, RSI>=65, BB<=1.0%, TP $0.50, SL 4%
Strategy 2 "Sniper":   1h Short, RSI>=65, BB<=0.5%, TP $1.00, SL 1.5xATR
Strategy 3 "Swing":    4h Both,  RSI>=65/35, BB<=0.5%, TP BB-mid, SL 4%

These strategies run INDEPENDENTLY from the confluence paper trader.
They have their own position management and paper balance.
"""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field, asdict
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd

from src.services import persistence

logger = logging.getLogger(__name__)

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
MR_STATE_FILE = DATA_DIR / "mean_reversion_trades.json"

# Real Jupiter Perps fee — applied on each fill (entry + exit)
MR_FEE_PER_FILL_PCT = 0.10  # 0.20% RT total — matches what we observed on the live trade


@dataclass
class StrategySignal:
    name: str          # "scalper", "sniper", "swing"
    side: str          # "short" or "long"
    confidence: str    # "high", "medium"
    price: float
    rsi: float
    bb_proximity_pct: float
    stop_loss: float
    take_profit: float
    risk_reward: float
    timeframe: str
    details: str


@dataclass
class MRPosition:
    strategy: str      # "scalper", "sniper", "swing"
    side: str          # "short" or "long"
    entry_price: float
    size_sol: float
    stop_loss: float
    take_profit: float
    entry_time: str


@dataclass
class MRClosedTrade:
    strategy: str
    side: str
    entry_price: float
    exit_price: float
    size_sol: float
    pnl_usd: float
    pnl_pct: float
    entry_time: str
    exit_time: str
    exit_reason: str


class MeanReversionTrader:
    """Paper trader specifically for mean-reversion strategies.

    Runs the backtested strategies live with their own balance.
    Max 1 position per strategy at a time.
    """

    def __init__(self, initial_balance_sol: float = 100.0):
        self.initial_balance_sol = initial_balance_sol
        self.balance_sol: float = initial_balance_sol
        self.positions: dict[str, MRPosition] = {}  # strategy_name -> position
        self.closed_trades: list[MRClosedTrade] = []
        self.total_trades: int = 0
        self._load_state()

    def _load_state(self):
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        if MR_STATE_FILE.exists():
            try:
                data = json.loads(MR_STATE_FILE.read_text())
                self.initial_balance_sol = data.get("initial_balance_sol", self.initial_balance_sol)
                self.balance_sol = data.get("balance_sol", self.initial_balance_sol)
                self.total_trades = data.get("total_trades", 0)
                for name, pos in data.get("positions", {}).items():
                    self.positions[name] = MRPosition(**pos)
                logger.info(f"MR trader loaded: {self.balance_sol:.2f} SOL, {len(self.positions)} open")
            except Exception as e:
                logger.error(f"Failed to load MR state: {e}")

        # Trade history from Supabase
        rows = persistence.load_recent_trades(strategy_key="mean_reversion", limit=200)
        self.closed_trades = [
            MRClosedTrade(
                strategy="bb_revert",
                side=r["side"],
                entry_price=float(r["entry_price"]),
                exit_price=float(r.get("exit_price") or 0),
                size_sol=float(r.get("qty") or 0),
                pnl_usd=float(r.get("pnl_usd") or 0),
                pnl_pct=float(r.get("pnl_pct") or 0),
                entry_time=r.get("opened_at") or "",
                exit_time=r.get("closed_at") or "",
                exit_reason=r.get("exit_reason") or "manual",
            )
            for r in rows
        ]
        logger.info(f"Loaded {len(self.closed_trades)} historical MR trades from Supabase")

    def _save_state(self):
        """Persist live runtime state only (no trade history)."""
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        data = {
            "initial_balance_sol": self.initial_balance_sol,
            "balance_sol": self.balance_sol,
            "total_trades": self.total_trades,
            "positions": {name: asdict(pos) for name, pos in self.positions.items()},
        }
        MR_STATE_FILE.write_text(json.dumps(data, indent=2))

    def process_signals(self, signals: list[StrategySignal], current_price: float):
        """Process strategy signals: check exits on open positions + enter new ones."""
        # First check exits on all open positions
        for name in list(self.positions.keys()):
            self._check_exit(name, current_price)

        # Then check for new entries
        for sig in signals:
            if sig.name not in self.positions and self.balance_sol > 5:
                self._enter(sig)

        self._save_state()

    def check_exits_only(self, current_price: float):
        """Check SL/TP on open positions (called every cycle even without new signals)."""
        for name in list(self.positions.keys()):
            self._check_exit(name, current_price)
        self._save_state()

    def _enter(self, sig: StrategySignal):
        """Enter a new position from a strategy signal."""
        trade_size = min(self.balance_sol * 0.60, self.balance_sol - 1)  # 60% per trade — this is the proven strategy
        if trade_size < 1:
            return

        self.positions[sig.name] = MRPosition(
            strategy=sig.name,
            side=sig.side,
            entry_price=sig.price,
            size_sol=trade_size,
            stop_loss=sig.stop_loss,
            take_profit=sig.take_profit,
            entry_time=datetime.utcnow().isoformat(),
        )
        self.balance_sol -= trade_size
        self.total_trades += 1

        side_str = sig.side.upper()
        logger.info(
            f"MR {sig.name.upper()} {side_str}: {trade_size:.2f} SOL @ ${sig.price:.2f} | "
            f"SL: ${sig.stop_loss:.2f} | TP: ${sig.take_profit:.2f} | R:R: {sig.risk_reward:.1f}"
        )

    def _check_exit(self, strategy_name: str, price: float):
        """Check if a position should be closed."""
        pos = self.positions.get(strategy_name)
        if not pos:
            return

        exit_reason = None

        # Check max hold time (24h for scalper, 48h for others)
        max_hold = 24 if strategy_name == "scalper" else 48
        try:
            entry_dt = datetime.fromisoformat(pos.entry_time)
            hold_hours = (datetime.utcnow() - entry_dt).total_seconds() / 3600
            if hold_hours >= max_hold:
                exit_reason = "max_hold_time"
        except (ValueError, TypeError):
            pass

        if not exit_reason:
            if pos.side == "short":
                if price >= pos.stop_loss:
                    exit_reason = "stop_loss"
                elif price <= pos.take_profit:
                    exit_reason = "take_profit"
            elif pos.side == "long":
                if price <= pos.stop_loss:
                    exit_reason = "stop_loss"
                elif price >= pos.take_profit:
                    exit_reason = "take_profit"

        if exit_reason:
            self._close(strategy_name, price, exit_reason)

    def _close(self, strategy_name: str, exit_price: float, reason: str):
        pos = self.positions.pop(strategy_name, None)
        if not pos:
            return

        # Gross PnL (price move only)
        if pos.side == "long":
            gross_pnl_pct = ((exit_price - pos.entry_price) / pos.entry_price) * 100
            gross_pnl_usd = pos.size_sol * (exit_price - pos.entry_price)
        else:
            gross_pnl_pct = ((pos.entry_price - exit_price) / pos.entry_price) * 100
            gross_pnl_usd = pos.size_sol * (pos.entry_price - exit_price)

        # Real fees (0.10% per fill = 0.20% RT) — matches Jupiter Perps reality
        entry_fee_usd = pos.size_sol * pos.entry_price * (MR_FEE_PER_FILL_PCT / 100)
        exit_fee_usd = pos.size_sol * exit_price * (MR_FEE_PER_FILL_PCT / 100)
        total_fees_usd = entry_fee_usd + exit_fee_usd

        pnl_usd = gross_pnl_usd - total_fees_usd
        fee_pct = (total_fees_usd / (pos.size_sol * pos.entry_price)) * 100
        pnl_pct = gross_pnl_pct - fee_pct

        sol_return = pos.size_sol + (pnl_usd / exit_price)
        self.balance_sol += sol_return

        exit_time_iso = datetime.utcnow().isoformat()
        trade = MRClosedTrade(
            strategy=pos.strategy,
            side=pos.side,
            entry_price=pos.entry_price,
            exit_price=exit_price,
            size_sol=pos.size_sol,
            pnl_usd=round(pnl_usd, 2),
            pnl_pct=round(pnl_pct, 2),
            entry_time=pos.entry_time,
            exit_time=exit_time_iso,
            exit_reason=reason,
        )
        self.closed_trades.append(trade)
        persistence.record_trade(
            strategy_key="mean_reversion",
            side=pos.side,
            entry_price=pos.entry_price,
            exit_price=exit_price,
            qty=pos.size_sol,
            pnl_usd=round(pnl_usd, 2),
            pnl_pct=round(pnl_pct, 2),
            opened_at=pos.entry_time,
            closed_at=exit_time_iso,
            exit_reason=reason,
        )

        emoji = "+" if pnl_usd >= 0 else "-"
        logger.info(
            f"MR {pos.strategy.upper()} CLOSE ({reason}): {pos.side} | "
            f"${pos.entry_price:.2f} -> ${exit_price:.2f} | "
            f"PnL: ${pnl_usd:+.2f} ({pnl_pct:+.1f}%) | Balance: {self.balance_sol:.2f} SOL"
        )

    def get_stats(self, current_price: float) -> dict:
        wins = [t for t in self.closed_trades if t.pnl_usd > 0]
        losses = [t for t in self.closed_trades if t.pnl_usd <= 0]
        total_pnl_usd = sum(t.pnl_usd for t in self.closed_trades)
        win_rate = (len(wins) / len(self.closed_trades) * 100) if self.closed_trades else 0

        portfolio_sol = self.balance_sol
        for pos in self.positions.values():
            if pos.side == "long":
                unrealized = pos.size_sol * ((current_price - pos.entry_price) / pos.entry_price)
            else:
                unrealized = pos.size_sol * ((pos.entry_price - current_price) / pos.entry_price)
            portfolio_sol += pos.size_sol + unrealized

        total_return_pct = ((portfolio_sol - self.initial_balance_sol) / self.initial_balance_sol) * 100

        # Per-strategy breakdown
        strategy_stats = {}
        for strat_name in ("prime_short", "tight_short", "oversold_long"):
            strat_trades = [t for t in self.closed_trades if t.strategy == strat_name]
            strat_wins = [t for t in strat_trades if t.pnl_usd > 0]
            strategy_stats[strat_name] = {
                "trades": len(strat_trades),
                "wins": len(strat_wins),
                "win_rate": round(len(strat_wins) / len(strat_trades) * 100, 1) if strat_trades else 0,
                "pnl_usd": round(sum(t.pnl_usd for t in strat_trades), 2),
                "open": strat_name in self.positions,
            }

        return {
            "balance_sol": round(portfolio_sol, 4),
            "total_return_pct": round(total_return_pct, 2),
            "total_trades": self.total_trades,
            "wins": len(wins),
            "losses": len(losses),
            "win_rate": round(win_rate, 1),
            "total_pnl_usd": round(total_pnl_usd, 2),
            "open_positions": len(self.positions),
            "strategy_stats": strategy_stats,
            "recent_trades": [asdict(t) for t in self.closed_trades[-10:]],
        }


class StrategyEvaluator:
    """Evaluates the 3 backtested strategies against current market data."""

    # Updated from 24-month backtest with REAL Jupiter Perps fees (0.14% RT) — May 2026
    # See docs/BACKTEST_VERDICT_2026-05-01.md for the data
    COOLDOWN_MINUTES = {
        # NOTE: prime_short claimed 84% WR over 6mo cherry-picked, but only 49% over 2yr.
        # We keep it as a signal since recent regimes are favorable, but it's no longer
        # treated as the headline strategy.
        "prime_short": 240,           # 4H RSI>65 above BB short
        "oversold_long": 60,          # 1H 5 down candles + RSI<35 long
        # NEW — backtest winner: positive Sharpe on both 1H (+1.02) and 4H (+0.72)
        "omnisweep_4h": 240,          # 4H liquidity-sweep reversal — +6.32% over 2yr
        "omnisweep_1h": 60,           # 1H liquidity-sweep reversal — +3.98% over 2yr
    }

    def __init__(self):
        self._last_alert_time: dict[str, datetime] = {}

    def evaluate(
        self,
        ohlcv_frames: dict[str, pd.DataFrame | None],
        config: dict,
    ) -> list[StrategySignal]:
        """Evaluate all live strategies against current data."""
        signals = []

        df_1h = ohlcv_frames.get("1h")
        if df_1h is not None and len(df_1h) > 200:
            signals.extend(self._evaluate_1h_oversold(df_1h))
            signals.extend(self._evaluate_omnisweep(df_1h, "1h"))

        df_4h = ohlcv_frames.get("4h")
        if df_4h is not None and len(df_4h) > 200:
            signals.extend(self._evaluate_4h(df_4h))
            signals.extend(self._evaluate_omnisweep(df_4h, "4h"))

        signals = [s for s in signals if self._can_alert(s.name)]
        return signals

    def _evaluate_omnisweep(self, df: pd.DataFrame, tf: str) -> list[StrategySignal]:
        """Run OmniSweep liquidity-sweep detection. Only fire if the signal
        was emitted on the MOST RECENT confirmed bar.

        Backtest: 1h +3.98% (Sharpe +1.02), 4h +6.32% (Sharpe +0.72) over
        24 months with real fees. The current backtest WINNER.
        """
        from src.strategies_omnisweep import generate_signals as gen_om

        # Pivot strength matches what we used in backtester_v2 for this TF
        strength = 5 if tf in ("4h", "1d") else 10

        # Run on last ~200 bars for performance; we only care about the
        # most recent signal anyway.
        window = df.tail(200).reset_index(drop=True)
        sigs = gen_om(window, {"pivot_strength": strength})
        if not sigs:
            return []

        # Only emit if most recent bar produced a signal
        last_bar_idx = len(window) - 1
        latest = [s for s in sigs if s.bar == last_bar_idx]
        if not latest:
            return []
        s = latest[0]

        rr = s.risk_reward
        sl_dist = abs(s.stop_loss - s.entry_price)
        return [StrategySignal(
            name=f"omnisweep_{tf}",
            side=s.side,
            confidence="high",
            price=round(s.entry_price, 2),
            rsi=float(window["rsi"].iloc[-1]) if "rsi" in window.columns else 0.0,
            bb_proximity_pct=0,
            stop_loss=round(s.stop_loss, 2),
            take_profit=round(s.take_profit, 2),
            risk_reward=round(rr, 2),
            timeframe=tf,
            details=(
                f"OmniSweep {s.side.upper()} | swept ${s.pivot_level:.2f} "
                f"({s.pivot_age_bars} bars old) | wick {s.sweep_distance:.2f} | "
                f"R:R {rr:.1f} | 24mo backtest: {'+3.98%' if tf == '1h' else '+6.32%'} PnL"
            ),
        )]

    def mark_alerted(self, strategy_name: str):
        self._last_alert_time[strategy_name] = datetime.utcnow()

    def _can_alert(self, strategy_name: str) -> bool:
        last = self._last_alert_time.get(strategy_name)
        if not last:
            return True
        cooldown = self.COOLDOWN_MINUTES.get(strategy_name, 60)
        return (datetime.utcnow() - last) >= timedelta(minutes=cooldown)

    def _evaluate_1h_oversold(self, df: pd.DataFrame) -> list[StrategySignal]:
        """1H Oversold bounce: 5 consecutive down candles + RSI<35 LONG.
        Backtest: 40% WR, +2.44% equity, 2xATR SL, 3xATR TP, 24h hold.
        """
        signals = []
        if len(df) < 10:
            return signals

        last = df.iloc[-1]
        price = float(last["close"])
        rsi = last.get("rsi")
        atr = last.get("atr")

        if any(pd.isna(v) for v in [rsi, atr]):
            return signals

        rsi = float(rsi)
        atr = float(atr)

        # Check for 5 consecutive down candles
        recent = df.tail(5)
        down_count = (recent["close"] < recent["open"]).sum()

        if down_count >= 5 and rsi < 35:
            sl = price - atr * 2.0
            tp = price + atr * 3.0
            sl_dist = price - sl
            rr = (tp - price) / sl_dist if sl_dist > 0 else 0

            signals.append(StrategySignal(
                name="oversold_long", side="long", confidence="high",
                price=price, rsi=rsi, bb_proximity_pct=0,
                stop_loss=round(sl, 2), take_profit=round(tp, 2),
                risk_reward=round(rr, 2), timeframe="1h",
                details=f"5 down candles + RSI {rsi:.0f} | 2xATR SL, 3xATR TP | Oversold bounce",
            ))

        return signals

    def _evaluate_4h(self, df: pd.DataFrame) -> list[StrategySignal]:
        """4H strategies from optimization sweep.

        Prime SHORT: RSI>65, close > BB upper, 2xATR SL, 2xATR TP
            Backtest: 84% WR, +12.78% equity, PF 5.71, 1% max DD
        Tight SHORT: Same signal, 2xATR SL, 2xATR TP, 6-bar hold
            Backtest: 80% WR, +8.43% equity, PF 5.30
        """
        signals = []
        last = df.iloc[-1]

        price = float(last["close"])
        rsi = last.get("rsi")
        bb_upper = last.get("bb_upper")
        bb_lower = last.get("bb_lower")
        bb_mid = last.get("bb_mid")
        atr = last.get("atr")

        if any(pd.isna(v) for v in [rsi, bb_upper, bb_lower, bb_mid, atr]):
            return signals

        rsi = float(rsi)
        bb_upper = float(bb_upper)
        atr = float(atr)

        # PRIME SHORT: RSI>65 + price above upper BB
        # Best performer: 84% WR, +12.78%, PF 5.71
        if rsi >= 65 and price > bb_upper:
            sl = price + atr * 2.0
            tp = price - atr * 2.0
            sl_dist = sl - price
            rr = (price - tp) / sl_dist if sl_dist > 0 else 0

            signals.append(StrategySignal(
                name="prime_short", side="short", confidence="high",
                price=price, rsi=rsi, bb_proximity_pct=0,
                stop_loss=round(sl, 2), take_profit=round(tp, 2),
                risk_reward=round(rr, 2), timeframe="4h",
                details=f"RSI {rsi:.0f} above BB upper | 2xATR SL/TP | 84% backtest WR, PF 5.7",
            ))

        return signals


def format_strategy_telegram(signal: StrategySignal) -> str:
    """Format a strategy signal for Telegram."""
    emoji = {"scalper": "S", "sniper": "T", "swing": "W"}.get(signal.name, "S")
    side_emoji = "RED" if signal.side == "short" else "GREEN"
    confidence_label = "HIGH" if signal.confidence == "high" else "MEDIUM"

    lines = [
        f"<b>MR STRATEGY: {signal.name.upper()} -- {signal.side.upper()} SOL</b>",
        f"Confidence: {confidence_label} | Timeframe: {signal.timeframe}",
        f"",
        f"<b>Entry:</b> ${signal.price:,.2f}",
        f"<b>Stop Loss:</b> ${signal.stop_loss:,.2f}",
        f"<b>Take Profit:</b> ${signal.take_profit:,.2f}",
        f"<b>R:R =</b> {signal.risk_reward:.1f}",
        f"",
        f"<i>{signal.details}</i>",
    ]

    return "\n".join(lines)
