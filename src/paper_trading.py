"""Paper Trading Engine — simulates trades with virtual SOL balance.

Models real fees (0.20% round-trip) and enforces hold/cooldown windows
to prevent the whipsaw trading that wrecked the v1 implementation.
"""
from __future__ import annotations
import json
import logging
from dataclasses import dataclass, field, asdict
from datetime import datetime, timedelta
from pathlib import Path

from src.services import persistence

logger = logging.getLogger(__name__)

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
STATE_FILE = DATA_DIR / "paper_trades.json"

# ── Fee + cooldown constants ─────────────────────────────────────────
FEE_PER_FILL_PCT = 0.10  # 0.10% per fill = 0.20% round-trip (matches real Jupiter)
MIN_HOLD_MINUTES = 30    # Position must be held this long before signal-flip allowed
REENTRY_COOLDOWN_MIN = 15  # After any close, wait this long before new entry


@dataclass
class Position:
    side: str  # "long" or "short"
    entry_price: float
    size_sol: float
    entry_time: str
    stop_loss: float | None = None
    take_profit: float | None = None       # main target = TP2 (kept for compat)
    tp1: float | None = None               # tight first profit-take (~0.5% or 1× ATR)
    tp2: float | None = None               # main thesis target (~3× ATR)
    tp1_hit: bool = False                  # True after we scaled out at TP1
    confluence_score: int = 0
    confidence_pct: float = 0.0
    signals: list[str] = field(default_factory=list)


@dataclass
class ClosedTrade:
    side: str
    entry_price: float
    exit_price: float
    size_sol: float
    pnl_usd: float
    pnl_pct: float
    entry_time: str
    exit_time: str
    exit_reason: str  # "stop_loss", "take_profit", "signal_flip", "manual"
    confluence_score: int = 0
    confidence_pct: float = 0.0


class PaperTrader:
    MAX_DAILY_LOSS_PCT = 5.0  # Stop trading after 5% daily drawdown

    def __init__(self, initial_balance_sol: float = 100.0):
        self.initial_balance_sol = initial_balance_sol
        self.balance_sol: float = initial_balance_sol
        self.position: Position | None = None
        self.closed_trades: list[ClosedTrade] = []
        self.total_trades: int = 0
        self._daily_start_balance: float = initial_balance_sol
        self._daily_start_date: str = datetime.utcnow().strftime("%Y-%m-%d")
        self._last_close_time: datetime | None = None  # for re-entry cooldown
        self._load_state()

    def _load_state(self):
        """Load runtime state from disk (balance + open position only).

        Closed-trade history is sourced from Supabase via persistence layer.
        """
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        if STATE_FILE.exists():
            try:
                data = json.loads(STATE_FILE.read_text())
                self.initial_balance_sol = data.get("initial_balance_sol", self.initial_balance_sol)
                self.balance_sol = data.get("balance_sol", self.initial_balance_sol)
                self.total_trades = data.get("total_trades", 0)

                pos = data.get("position")
                if pos:
                    self.position = Position(**pos)

                logger.info(f"Paper trader loaded: {self.balance_sol:.2f} SOL")
            except Exception as e:
                logger.error(f"Failed to load paper trading state: {e}")

        # Closed-trade history lives in Supabase — rebuild dataclass list from rows.
        rows = persistence.load_recent_trades(strategy_key="rules", limit=200)
        self.closed_trades = [
            ClosedTrade(
                side=r["side"],
                entry_price=float(r["entry_price"]),
                exit_price=float(r.get("exit_price") or 0),
                size_sol=float(r.get("qty") or 0),
                pnl_usd=float(r.get("pnl_usd") or 0),
                pnl_pct=float(r.get("pnl_pct") or 0),
                entry_time=r.get("opened_at") or "",
                exit_time=r.get("closed_at") or "",
                exit_reason=r.get("exit_reason") or "manual",
                confluence_score=0,
                confidence_pct=0.0,
            )
            for r in rows
        ]
        logger.info(f"Loaded {len(self.closed_trades)} historical trades from Supabase")

    def _save_state(self):
        """Persist live runtime state to disk (no trade history).

        Trade ledger is the responsibility of Supabase. We only persist what
        the bot needs to resume mid-trade after a restart.
        """
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        data = {
            "initial_balance_sol": self.initial_balance_sol,
            "balance_sol": self.balance_sol,
            "total_trades": self.total_trades,
            "position": asdict(self.position) if self.position else None,
        }
        STATE_FILE.write_text(json.dumps(data, indent=2))

    def process(self, price: float, direction: str, tier: str, confidence_pct: float,
                confluence_score: int, active_signals: list[str],
                atr: float | None = None,
                sr_levels: list[dict] | None = None):
        """Process a new signal cycle. Auto-manage positions.

        sr_levels: optional list of {"level": float, "type": "support"|"resistance",
                   "strength": int} — used to snap TP1 to real chart structure
                   instead of a fixed % rule.
        """

        # 8% position size — meaningful enough to beat fees on wins
        trade_size = self.balance_sol * 0.08

        # ATR-based stop loss (wider than v1 — SOL needs room)
        if atr is None or atr <= 0:
            atr = price * 0.03  # Fallback: 3% of price

        # SL stays wide so SOL noise doesn't take us out
        sl_distance = atr * 2.0

        # ── TP placement: prefer chart STRUCTURE over fixed % ──
        # If S/R levels were provided, snap TP1 to the nearest level in the
        # trade direction (within 0.3-1.5% of entry). Otherwise fall back to
        # a 0.5%/ATR formula.
        tp1_distance = self._compute_tp1_distance(price, direction, atr, sr_levels)

        # TP2 = main thesis target (3× ATR, or next stronger S/R level if available)
        tp2_distance = self._compute_tp2_distance(price, direction, atr, sr_levels, tp1_distance)

        if self.position:
            self._manage_position(price, direction, tier, confidence_pct, sl_distance)
        else:
            self._check_entry(price, direction, tier, confidence_pct, confluence_score,
                            active_signals, trade_size, sl_distance,
                            tp1_distance, tp2_distance)

        self._save_state()

    def _compute_tp1_distance(self, price: float, direction: str, atr: float,
                              sr_levels: list[dict] | None) -> float:
        """TP1 distance — snap to nearest valid S/R if available."""
        # Default: tighter of (0.5% of price, 1× ATR)
        fallback = min(price * 0.005, atr * 1.0)
        if not sr_levels:
            return fallback

        # For SHORT (bearish): want nearest SUPPORT below current price
        # For LONG (bullish):  want nearest RESISTANCE above current price
        target_type = "support" if direction == "bearish" else "resistance"
        candidates = []
        for lvl in sr_levels:
            if lvl.get("type") != target_type:
                continue
            level_price = lvl.get("level", 0)
            distance = abs(level_price - price)
            distance_pct = distance / price * 100
            # Only valid if it's in the right direction AND within 0.3-1.5% of entry
            if direction == "bearish" and level_price >= price:
                continue
            if direction == "bullish" and level_price <= price:
                continue
            if 0.3 <= distance_pct <= 1.5:
                candidates.append((distance, lvl))

        if not candidates:
            return fallback

        # Use the nearest valid level
        candidates.sort(key=lambda x: x[0])
        chosen_distance, chosen_level = candidates[0]
        logger.info(
            f"📊 TP1 snapped to {chosen_level['type']} at "
            f"${chosen_level['level']:.2f} "
            f"(distance ${chosen_distance:.2f}, strength {chosen_level.get('strength', '?')}) "
            f"vs fallback ${fallback:.2f}"
        )
        return chosen_distance

    def _compute_tp2_distance(self, price: float, direction: str, atr: float,
                              sr_levels: list[dict] | None,
                              tp1_distance: float) -> float:
        """TP2 distance — prefer next-stronger S/R level beyond TP1, else 3× ATR."""
        fallback = atr * 3.0
        if not sr_levels:
            return fallback

        target_type = "support" if direction == "bearish" else "resistance"
        # We want a level FURTHER than TP1 in the trade direction
        for lvl in sr_levels:
            if lvl.get("type") != target_type:
                continue
            level_price = lvl.get("level", 0)
            distance = abs(level_price - price)
            distance_pct = distance / price * 100
            if direction == "bearish" and level_price >= price:
                continue
            if direction == "bullish" and level_price <= price:
                continue
            # Must be FURTHER than TP1 and within reasonable bounds (1-5%)
            if distance > tp1_distance + (atr * 0.5) and 1.0 <= distance_pct <= 5.0:
                return distance

        return fallback

    def _check_daily_loss_limit(self) -> bool:
        """Check if daily loss limit has been hit. Returns True if trading is blocked."""
        today = datetime.utcnow().strftime("%Y-%m-%d")
        if today != self._daily_start_date:
            # New day — reset daily tracking
            self._daily_start_balance = self.balance_sol + (self.position.size_sol if self.position else 0)
            self._daily_start_date = today

        current_portfolio = self.balance_sol + (self.position.size_sol if self.position else 0)
        if self._daily_start_balance > 0:
            daily_drawdown_pct = ((self._daily_start_balance - current_portfolio) / self._daily_start_balance) * 100
            if daily_drawdown_pct >= self.MAX_DAILY_LOSS_PCT:
                logger.warning(f"⛔ Daily loss limit hit: -{daily_drawdown_pct:.1f}% (limit: {self.MAX_DAILY_LOSS_PCT}%)")
                return True
        return False

    def _check_entry(self, price: float, direction: str, tier: str, confidence_pct: float,
                     confluence_score: int, active_signals: list[str],
                     trade_size: float, sl_distance: float,
                     tp1_distance: float, tp2_distance: float):
        """Check if we should enter a new position."""
        # Daily loss limit check
        if self._check_daily_loss_limit():
            return

        # Re-entry cooldown — prevent whipsaw after a recent close
        if self._last_close_time is not None:
            since_close = datetime.utcnow() - self._last_close_time
            if since_close < timedelta(minutes=REENTRY_COOLDOWN_MIN):
                return

        # Tier ≥ yellow with confidence ≥ 33% (was 40% — too restrictive,
        # missed valid orange-tier signals like the 33%-conf 6-signal short
        # that played out perfectly on 2026-05-01).
        # The cooldown fix alone prevents the whipsaw — confidence threshold
        # only filters obvious noise.
        if tier == "green" or confidence_pct < 33:
            return

        # Need at least 4 active signals — stronger thesis required
        if len(active_signals) < 4:
            return

        if direction == "bearish":
            self.position = Position(
                side="short",
                entry_price=price,
                size_sol=trade_size,
                entry_time=datetime.utcnow().isoformat(),
                stop_loss=price + sl_distance,
                take_profit=price - tp2_distance,    # legacy field = TP2
                tp1=price - tp1_distance,            # tight first take-profit
                tp2=price - tp2_distance,            # main thesis target
                confluence_score=confluence_score,
                confidence_pct=confidence_pct,
                signals=active_signals,
            )
            self.balance_sol -= trade_size
            self.total_trades += 1
            logger.info(
                f"📝 PAPER SHORT: {trade_size:.2f} SOL @ ${price:.2f} | "
                f"SL: ${price + sl_distance:.2f} | "
                f"TP1: ${price - tp1_distance:.2f} (50% out) | "
                f"TP2: ${price - tp2_distance:.2f} | Conf: {confidence_pct:.0f}%"
            )

        elif direction == "bullish":
            self.position = Position(
                side="long",
                entry_price=price,
                size_sol=trade_size,
                entry_time=datetime.utcnow().isoformat(),
                stop_loss=price - sl_distance,
                take_profit=price + tp2_distance,    # legacy field = TP2
                tp1=price + tp1_distance,            # tight first take-profit
                tp2=price + tp2_distance,            # main thesis target
                confluence_score=confluence_score,
                confidence_pct=confidence_pct,
                signals=active_signals,
            )
            self.balance_sol -= trade_size
            self.total_trades += 1
            logger.info(
                f"📝 PAPER LONG: {trade_size:.2f} SOL @ ${price:.2f} | "
                f"SL: ${price - sl_distance:.2f} | "
                f"TP1: ${price + tp1_distance:.2f} (50% out) | "
                f"TP2: ${price + tp2_distance:.2f} | Conf: {confidence_pct:.0f}%"
            )

    def _manage_position(self, price: float, direction: str, tier: str,
                         confidence_pct: float, sl_distance: float):
        """Check SL/TP/signal flip/max hold time for open position.

        Scale-out logic: when TP1 hits, close 50% and trail stop to entry.
        Remaining 50% rides to TP2 or new SL (entry).
        """
        pos = self.position
        exit_reason = None

        # Compute hold duration once
        try:
            entry_dt = datetime.fromisoformat(pos.entry_time)
            hold_minutes = (datetime.utcnow() - entry_dt).total_seconds() / 60
        except (ValueError, TypeError):
            hold_minutes = 0

        # Max hold (48h)
        if hold_minutes >= 48 * 60:
            exit_reason = "max_hold_time"

        # ── 1. Check TP1 (scale-out 50%, trail stop to breakeven) ──
        if not pos.tp1_hit and not exit_reason:
            tp1 = pos.tp1
            if tp1 is not None:
                hit_tp1 = (
                    (pos.side == "long" and price >= tp1) or
                    (pos.side == "short" and price <= tp1)
                )
                if hit_tp1:
                    self._scale_out_tp1(tp1)
                    return  # don't process further exits this cycle

        # ── 2. Check final exits ──
        if pos.side == "long" and not exit_reason:
            if pos.stop_loss and price <= pos.stop_loss:
                exit_reason = "stop_loss"
            elif pos.take_profit and price >= pos.take_profit:
                exit_reason = "take_profit_2"
            elif (direction == "bearish"
                  and tier != "green"
                  and confidence_pct >= 50
                  and hold_minutes >= MIN_HOLD_MINUTES):
                exit_reason = "signal_flip"

        elif pos.side == "short" and not exit_reason:
            if pos.stop_loss and price >= pos.stop_loss:
                exit_reason = "stop_loss"
            elif pos.take_profit and price <= pos.take_profit:
                exit_reason = "take_profit_2"
            elif (direction == "bullish"
                  and tier != "green"
                  and confidence_pct >= 50
                  and hold_minutes >= MIN_HOLD_MINUTES):
                exit_reason = "signal_flip"

        if exit_reason:
            self._close_position(price, exit_reason)

    def _scale_out_tp1(self, tp1_price: float):
        """Close 50% of position at TP1 and trail stop to breakeven on remainder."""
        pos = self.position
        if not pos or pos.tp1_hit:
            return

        half_size = pos.size_sol / 2

        # Compute PnL on the half we're closing (with fees)
        if pos.side == "long":
            gross_pnl_usd = half_size * (tp1_price - pos.entry_price)
        else:
            gross_pnl_usd = half_size * (pos.entry_price - tp1_price)

        entry_fee = half_size * pos.entry_price * (FEE_PER_FILL_PCT / 100)
        exit_fee = half_size * tp1_price * (FEE_PER_FILL_PCT / 100)
        pnl_usd = gross_pnl_usd - entry_fee - exit_fee
        sol_return = half_size + (pnl_usd / tp1_price)
        self.balance_sol += sol_return

        # Record the partial exit as a closed trade
        if pos.side == "long":
            pnl_pct = (tp1_price - pos.entry_price) / pos.entry_price * 100
        else:
            pnl_pct = (pos.entry_price - tp1_price) / pos.entry_price * 100
        fee_pct = ((entry_fee + exit_fee) / (half_size * pos.entry_price)) * 100
        pnl_pct -= fee_pct

        exit_time_iso = datetime.utcnow().isoformat()
        self.closed_trades.append(ClosedTrade(
            side=pos.side,
            entry_price=pos.entry_price,
            exit_price=tp1_price,
            size_sol=half_size,
            pnl_usd=round(pnl_usd, 2),
            pnl_pct=round(pnl_pct, 2),
            entry_time=pos.entry_time,
            exit_time=exit_time_iso,
            exit_reason="take_profit_1",
            confluence_score=pos.confluence_score,
            confidence_pct=pos.confidence_pct,
        ))
        persistence.record_trade(
            strategy_key="rules",
            side=pos.side,
            entry_price=pos.entry_price,
            exit_price=tp1_price,
            qty=half_size,
            pnl_usd=round(pnl_usd, 2),
            pnl_pct=round(pnl_pct, 2),
            opened_at=pos.entry_time,
            closed_at=exit_time_iso,
            exit_reason="take_profit_1",
        )

        # Update position: half size remaining, SL trailed to breakeven
        pos.size_sol = half_size
        pos.tp1_hit = True
        pos.stop_loss = pos.entry_price  # breakeven stop on remainder
        logger.info(
            f"✅ TP1 HIT @ ${tp1_price:.2f} | closed 50% | "
            f"PnL: ${pnl_usd:+.2f} ({pnl_pct:+.2f}%) | "
            f"trailing remaining 50% to TP2 ${pos.tp2:.2f}, SL moved to entry ${pos.entry_price:.2f}"
        )

    def _close_position(self, exit_price: float, reason: str):
        """Close the current position and record the trade.

        Applies real-world fees (0.10% per fill = 0.20% RT) so paper P&L
        matches what would actually happen on Jupiter Perps.
        """
        pos = self.position
        if not pos:
            return

        # Gross PnL (price move only)
        if pos.side == "long":
            gross_pnl_pct = ((exit_price - pos.entry_price) / pos.entry_price) * 100
            gross_pnl_usd = pos.size_sol * (exit_price - pos.entry_price)
        else:  # short
            gross_pnl_pct = ((pos.entry_price - exit_price) / pos.entry_price) * 100
            gross_pnl_usd = pos.size_sol * (pos.entry_price - exit_price)

        # Apply fees: entry fee on size at entry price + exit fee on size at exit price
        entry_fee_usd = pos.size_sol * pos.entry_price * (FEE_PER_FILL_PCT / 100)
        exit_fee_usd = pos.size_sol * exit_price * (FEE_PER_FILL_PCT / 100)
        total_fees_usd = entry_fee_usd + exit_fee_usd

        # Net PnL after fees
        pnl_usd = gross_pnl_usd - total_fees_usd
        # Convert to %: fees as % of position notional
        fee_pct = (total_fees_usd / (pos.size_sol * pos.entry_price)) * 100
        pnl_pct = gross_pnl_pct - fee_pct

        # Return SOL to balance (original size + net profit/loss in SOL terms)
        sol_return = pos.size_sol + (pnl_usd / exit_price)
        self.balance_sol += sol_return

        # Record close time for re-entry cooldown
        self._last_close_time = datetime.utcnow()

        exit_time_iso = datetime.utcnow().isoformat()
        trade = ClosedTrade(
            side=pos.side,
            entry_price=pos.entry_price,
            exit_price=exit_price,
            size_sol=pos.size_sol,
            pnl_usd=round(pnl_usd, 2),
            pnl_pct=round(pnl_pct, 2),
            entry_time=pos.entry_time,
            exit_time=exit_time_iso,
            exit_reason=reason,
            confluence_score=pos.confluence_score,
            confidence_pct=pos.confidence_pct,
        )
        self.closed_trades.append(trade)
        persistence.record_trade(
            strategy_key="rules",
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
        self.position = None

        emoji = "✅" if pnl_usd >= 0 else "❌"
        logger.info(f"{emoji} PAPER CLOSE ({reason}): {trade.side} | Entry: ${trade.entry_price:.2f} → Exit: ${exit_price:.2f} | PnL: ${pnl_usd:+.2f} ({pnl_pct:+.1f}%) | Balance: {self.balance_sol:.2f} SOL")

    def get_stats(self, current_price: float) -> dict:
        """Get comprehensive paper trading statistics."""
        wins = [t for t in self.closed_trades if t.pnl_usd > 0]
        losses = [t for t in self.closed_trades if t.pnl_usd <= 0]

        total_pnl_usd = sum(t.pnl_usd for t in self.closed_trades)
        win_rate = (len(wins) / len(self.closed_trades) * 100) if self.closed_trades else 0

        avg_win = (sum(t.pnl_pct for t in wins) / len(wins)) if wins else 0
        avg_loss = (sum(t.pnl_pct for t in losses) / len(losses)) if losses else 0

        # Current portfolio value in USD
        portfolio_sol = self.balance_sol
        if self.position:
            if self.position.side == "long":
                unrealized_pnl = self.position.size_sol * ((current_price - self.position.entry_price) / self.position.entry_price)
                portfolio_sol += self.position.size_sol + unrealized_pnl
            else:
                unrealized_pnl = self.position.size_sol * ((self.position.entry_price - current_price) / self.position.entry_price)
                portfolio_sol += self.position.size_sol + unrealized_pnl

        portfolio_usd = portfolio_sol * current_price
        initial_usd = self.initial_balance_sol * current_price
        total_return_pct = ((portfolio_sol - self.initial_balance_sol) / self.initial_balance_sol) * 100

        # Unrealized P&L for open position
        open_pnl = None
        open_pnl_pct = None
        if self.position:
            if self.position.side == "long":
                open_pnl = self.position.size_sol * (current_price - self.position.entry_price)
                open_pnl_pct = ((current_price - self.position.entry_price) / self.position.entry_price) * 100
            else:
                open_pnl = self.position.size_sol * (self.position.entry_price - current_price)
                open_pnl_pct = ((self.position.entry_price - current_price) / self.position.entry_price) * 100

        return {
            "balance_sol": round(portfolio_sol, 4),
            "balance_usd": round(portfolio_usd, 2),
            "initial_sol": self.initial_balance_sol,
            "total_return_pct": round(total_return_pct, 2),
            "total_trades": self.total_trades,
            "closed_trades": len(self.closed_trades),
            "wins": len(wins),
            "losses": len(losses),
            "win_rate": round(win_rate, 1),
            "total_pnl_usd": round(total_pnl_usd, 2),
            "avg_win_pct": round(avg_win, 2),
            "avg_loss_pct": round(avg_loss, 2),
            "open_position": {
                "side": self.position.side,
                "entry_price": self.position.entry_price,
                "size_sol": self.position.size_sol,
                "stop_loss": self.position.stop_loss,
                "take_profit": self.position.take_profit,
                "unrealized_pnl": round(open_pnl, 2) if open_pnl else None,
                "unrealized_pnl_pct": round(open_pnl_pct, 2) if open_pnl_pct else None,
                "confidence_pct": self.position.confidence_pct,
            } if self.position else None,
            "recent_trades": [asdict(t) for t in self.closed_trades[-10:]],
        }
