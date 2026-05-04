"""AI Paper Trading Engine — uses AI analyst trade setups to make decisions.

Models real fees (0.20% RT) and enforces hold/cooldown windows so the AI
can't whipsaw on every cycle.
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
AI_STATE_FILE = DATA_DIR / "ai_paper_trades.json"

# ── Fee + cooldown constants ─────────────────────────────────────────
FEE_PER_FILL_PCT = 0.10           # 0.20% RT — matches real Jupiter Perps
AI_MIN_HOLD_MINUTES = 60          # AI moves slower; let thesis play out
AI_REENTRY_COOLDOWN_MIN = 15      # Cooldown after any close
AI_FLIP_CONFIDENCE_THRESHOLD = 7  # Was 6 — tighten so AI doesn't churn


@dataclass
class AIPosition:
    side: str  # "long" or "short"
    entry_price: float
    size_sol: float
    entry_time: str
    stop_loss: float | None = None
    take_profit_1: float | None = None
    take_profit_2: float | None = None
    take_profit_3: float | None = None
    tp1_hit: bool = False                # True after we scaled out at TP1
    ai_confidence: int = 0  # 1-10
    ai_reasoning: str = ""
    provider: str = ""


@dataclass
class AIClosedTrade:
    side: str
    entry_price: float
    exit_price: float
    size_sol: float
    pnl_usd: float
    pnl_pct: float
    entry_time: str
    exit_time: str
    exit_reason: str  # "stop_loss", "take_profit", "ai_flip", "ai_wait"
    ai_confidence: int = 0
    provider: str = ""


class AIPaperTrader:
    """Paper trader driven entirely by AI analyst trade_setup decisions."""

    MAX_DAILY_LOSS_PCT = 5.0  # Stop trading after 5% daily drawdown

    def __init__(self, initial_balance_sol: float = 100.0, trade_memory=None, strategy_context=None):
        self.initial_balance_sol = initial_balance_sol
        self.balance_sol: float = initial_balance_sol
        self.position: AIPosition | None = None
        self.closed_trades: list[AIClosedTrade] = []
        self.total_trades: int = 0
        self.trade_memory = trade_memory
        self.strategy_context = strategy_context
        self._last_market_context: str = ""
        self._daily_start_balance: float = initial_balance_sol
        self._daily_start_date: str = datetime.utcnow().strftime("%Y-%m-%d")
        self._last_close_time: datetime | None = None
        self._load_state()

    def _load_state(self):
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        if AI_STATE_FILE.exists():
            try:
                data = json.loads(AI_STATE_FILE.read_text())
                self.initial_balance_sol = data.get("initial_balance_sol", self.initial_balance_sol)
                self.balance_sol = data.get("balance_sol", self.initial_balance_sol)
                self.total_trades = data.get("total_trades", 0)

                pos = data.get("position")
                if pos:
                    self.position = AIPosition(**pos)

                logger.info(f"AI paper trader loaded: {self.balance_sol:.2f} SOL")
            except Exception as e:
                logger.error(f"Failed to load AI paper trading state: {e}")

        # Trade history lives in Supabase
        rows = persistence.load_recent_trades(strategy_key="ai", limit=200)
        self.closed_trades = [
            AIClosedTrade(
                side=r["side"],
                entry_price=float(r["entry_price"]),
                exit_price=float(r.get("exit_price") or 0),
                size_sol=float(r.get("qty") or 0),
                pnl_usd=float(r.get("pnl_usd") or 0),
                pnl_pct=float(r.get("pnl_pct") or 0),
                entry_time=r.get("opened_at") or "",
                exit_time=r.get("closed_at") or "",
                exit_reason=r.get("exit_reason") or "manual",
                ai_confidence=0,
                provider="",
            )
            for r in rows
        ]
        logger.info(f"Loaded {len(self.closed_trades)} historical AI trades from Supabase")

    def _save_state(self):
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        data = {
            "initial_balance_sol": self.initial_balance_sol,
            "balance_sol": self.balance_sol,
            "total_trades": self.total_trades,
            "position": asdict(self.position) if self.position else None,
        }
        AI_STATE_FILE.write_text(json.dumps(data, indent=2))

    def process(self, price: float, ai_analysis: dict | None):
        """Process AI analyst output and manage positions accordingly.

        The AI analysis dict should contain:
        - bias: "bullish" | "bearish" | "neutral"
        - confidence: 1-10
        - trade_setup: {action, entry, stop_loss, take_profit_1, take_profit_2, reasoning}
        """
        if ai_analysis is None or ai_analysis.get("error"):
            # No AI analysis available — just check SL/TP on existing position
            if self.position:
                self._check_sl_tp(price)
            self._save_state()
            return

        setup = ai_analysis.get("trade_setup", {})
        action = setup.get("action", "wait")
        confidence = ai_analysis.get("confidence", 0)
        provider = ai_analysis.get("_provider", "unknown")

        if self.position:
            self._manage_position(price, action, confidence, ai_analysis)
        else:
            self._check_entry(price, action, confidence, setup, provider)

        self._save_state()

    def _check_daily_loss_limit(self) -> bool:
        """Check if daily loss limit has been hit. Returns True if trading is blocked."""
        today = datetime.utcnow().strftime("%Y-%m-%d")
        if today != self._daily_start_date:
            self._daily_start_balance = self.balance_sol + (self.position.size_sol if self.position else 0)
            self._daily_start_date = today

        current_portfolio = self.balance_sol + (self.position.size_sol if self.position else 0)
        if self._daily_start_balance > 0:
            daily_drawdown_pct = ((self._daily_start_balance - current_portfolio) / self._daily_start_balance) * 100
            if daily_drawdown_pct >= self.MAX_DAILY_LOSS_PCT:
                logger.warning(f"🤖 ⛔ AI daily loss limit hit: -{daily_drawdown_pct:.1f}% (limit: {self.MAX_DAILY_LOSS_PCT}%)")
                return True
        return False

    def _check_entry(self, price: float, action: str, confidence: int,
                     setup: dict, provider: str):
        """Enter a position if AI recommends it with sufficient confidence."""
        # Daily loss limit check
        if self._check_daily_loss_limit():
            return

        # Re-entry cooldown — prevents whipsaw after a recent close
        if self._last_close_time is not None:
            since_close = datetime.utcnow() - self._last_close_time
            if since_close < timedelta(minutes=AI_REENTRY_COOLDOWN_MIN):
                return

        # Need at least 6/10 AI confidence to enter — balanced selectivity
        if confidence < 6:
            return

        if action not in ("long", "short"):
            return

        # 10% position — AI is unproven, keep moderate
        trade_size = self.balance_sol * 0.10

        # Use AI's levels if provided, otherwise use ATR-like defaults
        sl = setup.get("stop_loss")
        tp1 = setup.get("take_profit_1")
        tp2 = setup.get("take_profit_2")
        tp3 = setup.get("take_profit_3")

        # Fallback SL if AI didn't provide one (wider stops to survive volatility)
        if not sl:
            sl = price * 0.96 if action == "long" else price * 1.04

        # ── Sanity-check / fix the AI's TP levels ──
        # TP1 should be TIGHT (0.3-0.8% from entry) — covers fees + small profit.
        # If AI gave a TP1 that's > 1.5% from entry, it's not really a TP1 (it's TP2).
        # In that case, REPLACE TP1 with a 0.5% target.
        if tp1:
            tp1_distance_pct = abs(tp1 - price) / price * 100
            if tp1_distance_pct > 1.5:
                # AI gave a too-far TP1, replace with proper tight TP1
                logger.info(f"🤖 AI gave TP1 {tp1_distance_pct:.1f}% away — too wide. Replacing with 0.5%.")
                if action == "long":
                    tp1 = price * 1.005
                else:
                    tp1 = price * 0.995
        else:
            # No TP1 from AI — synthesize one at 0.5%
            tp1 = price * 1.005 if action == "long" else price * 0.995

        # TP2 fallback if not provided
        if not tp2:
            tp2 = price * 1.025 if action == "long" else price * 0.975

        # Reject trade if SL is too tight (< 3% from entry) — SOL needs room to breathe
        sl_distance_pct = abs(price - sl) / price * 100
        if sl_distance_pct < 3.0:
            if action == "long":
                sl = price * 0.96
            else:
                sl = price * 1.04
            logger.info(f"🤖 AI: SL widened from {sl_distance_pct:.1f}% to 4% — SOL volatility requires it")

        self.position = AIPosition(
            side=action,
            entry_price=price,
            size_sol=trade_size,
            entry_time=datetime.utcnow().isoformat(),
            stop_loss=sl,
            take_profit_1=tp1,
            take_profit_2=tp2,
            take_profit_3=tp3,
            ai_confidence=confidence,
            ai_reasoning=setup.get("reasoning", ""),
            provider=provider,
        )
        self.balance_sol -= trade_size
        self.total_trades += 1

        # Capture market context for learning
        self._last_market_context = setup.get("reasoning", "")

        side_str = "LONG" if action == "long" else "SHORT"
        logger.info(
            f"🤖 AI PAPER {side_str}: {trade_size:.2f} SOL @ ${price:.2f} | "
            f"SL: ${sl:.2f} | TP1: ${tp1:.2f} (50% out) | TP2: ${tp2:.2f} | "
            f"Confidence: {confidence}/10 | Provider: {provider}"
        )

    def _manage_position(self, price: float, action: str, confidence: int,
                         ai_analysis: dict):
        """Manage open position: check SL/TP, max hold, and AI signal changes.

        Scale-out: at TP1, close 50% and trail SL to entry. Remaining 50%
        rides to TP2 or new breakeven SL.
        """
        pos = self.position
        exit_reason = None

        # Compute hold duration
        try:
            entry_dt = datetime.fromisoformat(pos.entry_time)
            hold_minutes = (datetime.utcnow() - entry_dt).total_seconds() / 60
        except (ValueError, TypeError):
            hold_minutes = 0

        # 0. Max hold time (48 hours)
        if hold_minutes >= 48 * 60:
            exit_reason = "max_hold_time"

        # 1a. TP1 SCALE-OUT (close 50%, trail SL to entry)
        if not pos.tp1_hit and not exit_reason and pos.take_profit_1 is not None:
            hit_tp1 = (
                (pos.side == "long" and price >= pos.take_profit_1) or
                (pos.side == "short" and price <= pos.take_profit_1)
            )
            if hit_tp1:
                self._scale_out_tp1(pos.take_profit_1)
                return  # don't process further exits this cycle

        # 1b. SL / TP2 — always honored
        if not exit_reason:
            if pos.side == "long":
                if pos.stop_loss and price <= pos.stop_loss:
                    exit_reason = "stop_loss"
                elif pos.take_profit_2 and price >= pos.take_profit_2:
                    exit_reason = "take_profit_2"
            elif pos.side == "short":
                if pos.stop_loss and price >= pos.stop_loss:
                    exit_reason = "stop_loss"
                elif pos.take_profit_2 and price <= pos.take_profit_2:
                    exit_reason = "take_profit_2"

        # 2. AI flipped direction — only after MIN hold + with HIGH confidence (was 6)
        if (not exit_reason
                and confidence >= AI_FLIP_CONFIDENCE_THRESHOLD
                and hold_minutes >= AI_MIN_HOLD_MINUTES):
            if pos.side == "long" and action == "short":
                exit_reason = "ai_flip"
            elif pos.side == "short" and action == "long":
                exit_reason = "ai_flip"

        # NOTE: removed "ai_wait at conf >= 8" exit — it kept closing winning trades
        # before they could play out. SL/TP/max_hold are the safety nets.

        if exit_reason:
            self._close_position(price, exit_reason)

    def _check_sl_tp(self, price: float):
        """Check SL/TP when no AI analysis is available."""
        pos = self.position
        if not pos:
            return

        # TP1 scale-out check first
        if not pos.tp1_hit and pos.take_profit_1:
            if (pos.side == "long" and price >= pos.take_profit_1) or \
               (pos.side == "short" and price <= pos.take_profit_1):
                self._scale_out_tp1(pos.take_profit_1)
                return

        if pos.side == "long":
            if pos.stop_loss and price <= pos.stop_loss:
                self._close_position(price, "stop_loss")
            elif pos.take_profit_2 and price >= pos.take_profit_2:
                self._close_position(price, "take_profit_2")
        elif pos.side == "short":
            if pos.stop_loss and price >= pos.stop_loss:
                self._close_position(price, "stop_loss")
            elif pos.take_profit_2 and price <= pos.take_profit_2:
                self._close_position(price, "take_profit_2")

    def _scale_out_tp1(self, tp1_price: float):
        """Close 50% at TP1 + trail SL to breakeven on remaining 50%."""
        pos = self.position
        if not pos or pos.tp1_hit:
            return

        half_size = pos.size_sol / 2

        # Compute partial-exit PnL with fees
        if pos.side == "long":
            gross_pnl_usd = half_size * (tp1_price - pos.entry_price)
            gross_pnl_pct = (tp1_price - pos.entry_price) / pos.entry_price * 100
        else:
            gross_pnl_usd = half_size * (pos.entry_price - tp1_price)
            gross_pnl_pct = (pos.entry_price - tp1_price) / pos.entry_price * 100

        entry_fee = half_size * pos.entry_price * (FEE_PER_FILL_PCT / 100)
        exit_fee = half_size * tp1_price * (FEE_PER_FILL_PCT / 100)
        pnl_usd = gross_pnl_usd - entry_fee - exit_fee
        fee_pct = ((entry_fee + exit_fee) / (half_size * pos.entry_price)) * 100
        pnl_pct = gross_pnl_pct - fee_pct

        sol_return = half_size + (pnl_usd / tp1_price)
        self.balance_sol += sol_return

        # Record the partial exit as a closed trade
        exit_time_iso = datetime.utcnow().isoformat()
        self.closed_trades.append(AIClosedTrade(
            side=pos.side,
            entry_price=pos.entry_price,
            exit_price=tp1_price,
            size_sol=half_size,
            pnl_usd=round(pnl_usd, 2),
            pnl_pct=round(pnl_pct, 2),
            entry_time=pos.entry_time,
            exit_time=exit_time_iso,
            exit_reason="take_profit_1",
            ai_confidence=pos.ai_confidence,
            provider=pos.provider,
        ))
        persistence.record_trade(
            strategy_key="ai",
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

        # Update position: half remaining, SL trails to breakeven
        pos.size_sol = half_size
        pos.tp1_hit = True
        pos.stop_loss = pos.entry_price  # breakeven stop on the remainder

        logger.info(
            f"🤖 ✅ AI TP1 HIT @ ${tp1_price:.2f} | closed 50% | "
            f"PnL: ${pnl_usd:+.2f} ({pnl_pct:+.2f}%) | "
            f"trailing remaining 50% to TP2 ${pos.take_profit_2:.2f} | "
            f"SL moved to entry ${pos.entry_price:.2f}"
        )

    def _close_position(self, exit_price: float, reason: str):
        pos = self.position
        if not pos:
            return

        # Gross PnL (price move only)
        if pos.side == "long":
            gross_pnl_pct = ((exit_price - pos.entry_price) / pos.entry_price) * 100
            gross_pnl_usd = pos.size_sol * (exit_price - pos.entry_price)
        else:
            gross_pnl_pct = ((pos.entry_price - exit_price) / pos.entry_price) * 100
            gross_pnl_usd = pos.size_sol * (pos.entry_price - exit_price)

        # Apply real-world fees: 0.10% per fill = 0.20% RT (matches Jupiter Perps)
        entry_fee_usd = pos.size_sol * pos.entry_price * (FEE_PER_FILL_PCT / 100)
        exit_fee_usd = pos.size_sol * exit_price * (FEE_PER_FILL_PCT / 100)
        total_fees_usd = entry_fee_usd + exit_fee_usd

        pnl_usd = gross_pnl_usd - total_fees_usd
        fee_pct = (total_fees_usd / (pos.size_sol * pos.entry_price)) * 100
        pnl_pct = gross_pnl_pct - fee_pct

        sol_return = pos.size_sol + (pnl_usd / exit_price)
        self.balance_sol += sol_return

        # Record close time for re-entry cooldown
        self._last_close_time = datetime.utcnow()

        exit_time_iso = datetime.utcnow().isoformat()
        trade = AIClosedTrade(
            side=pos.side,
            entry_price=pos.entry_price,
            exit_price=exit_price,
            size_sol=pos.size_sol,
            pnl_usd=round(pnl_usd, 2),
            pnl_pct=round(pnl_pct, 2),
            entry_time=pos.entry_time,
            exit_time=exit_time_iso,
            exit_reason=reason,
            ai_confidence=pos.ai_confidence,
            provider=pos.provider,
        )
        self.closed_trades.append(trade)
        persistence.record_trade(
            strategy_key="ai",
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

        # Record to AI trade memory for learning
        trade_record = {
            "side": pos.side,
            "entry_price": pos.entry_price,
            "exit_price": exit_price,
            "pnl_pct": round(pnl_pct, 2),
            "pnl_usd": round(pnl_usd, 2),
            "exit_reason": reason,
            "ai_confidence": pos.ai_confidence,
            "provider": pos.provider,
            "market_context": self._last_market_context,
            "entry_time": pos.entry_time,
            "exit_time": datetime.utcnow().isoformat(),
        }
        if self.trade_memory:
            self.trade_memory.record_trade(trade_record)

        # Update persistent strategy context file
        if self.strategy_context:
            self.strategy_context.update_after_trade(
                trade=trade_record,
                balance=self.balance_sol + sol_return,  # Post-close balance
                market_snapshot=self._last_market_context[:100] if self._last_market_context else "",
            )

        self.position = None

        emoji = "✅" if pnl_usd >= 0 else "❌"
        logger.info(
            f"{emoji} AI PAPER CLOSE ({reason}): {trade.side} | "
            f"Entry: ${trade.entry_price:.2f} → Exit: ${exit_price:.2f} | "
            f"PnL: ${pnl_usd:+.2f} ({pnl_pct:+.1f}%) | Balance: {self.balance_sol:.2f} SOL"
        )

    def get_stats(self, current_price: float) -> dict:
        """Get comprehensive AI paper trading statistics."""
        wins = [t for t in self.closed_trades if t.pnl_usd > 0]
        losses = [t for t in self.closed_trades if t.pnl_usd <= 0]

        total_pnl_usd = sum(t.pnl_usd for t in self.closed_trades)
        win_rate = (len(wins) / len(self.closed_trades) * 100) if self.closed_trades else 0

        avg_win = (sum(t.pnl_pct for t in wins) / len(wins)) if wins else 0
        avg_loss = (sum(t.pnl_pct for t in losses) / len(losses)) if losses else 0

        portfolio_sol = self.balance_sol
        if self.position:
            if self.position.side == "long":
                unrealized = self.position.size_sol * ((current_price - self.position.entry_price) / self.position.entry_price)
            else:
                unrealized = self.position.size_sol * ((self.position.entry_price - current_price) / self.position.entry_price)
            portfolio_sol += self.position.size_sol + unrealized

        total_return_pct = ((portfolio_sol - self.initial_balance_sol) / self.initial_balance_sol) * 100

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
                "take_profit_1": self.position.take_profit_1,
                "unrealized_pnl": round(open_pnl, 2) if open_pnl else None,
                "unrealized_pnl_pct": round(open_pnl_pct, 2) if open_pnl_pct else None,
                "ai_confidence": self.position.ai_confidence,
                "provider": self.position.provider,
            } if self.position else None,
            "recent_trades": [asdict(t) for t in self.closed_trades[-10:]],
        }
