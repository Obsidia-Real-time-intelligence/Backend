"""AI Strategy Context — persistent strategy file that the AI reads and updates.

This is the AI's evolving brain. It reads the context before every decision
and updates it after every trade close, missed opportunity, or regime change.
"""
from __future__ import annotations
import logging
from datetime import datetime
from pathlib import Path

logger = logging.getLogger(__name__)

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
STRATEGY_FILE = DATA_DIR / "ai_strategy_context.md"

# Competition parameters
COMPETITION_TARGET_SOL = 10.0  # Must gain 10 SOL
COMPETITION_START_BALANCE = 100.0
COMPETITION_DURATION_DAYS = 7


class AIStrategyContext:
    """Manages the AI's persistent strategy context file."""

    def __init__(self):
        self.file_path = STRATEGY_FILE
        self._ensure_file()
        self.start_time: str | None = None
        self._consecutive_losses = 0

    def _ensure_file(self):
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        if not self.file_path.exists():
            self.file_path.write_text(self._default_content())

    def read(self) -> str:
        """Read the full strategy context for injection into AI prompt."""
        try:
            return self.file_path.read_text()
        except Exception:
            return ""

    def get_competition_status(self, current_balance: float) -> dict:
        """Get competition progress."""
        pnl = current_balance - COMPETITION_START_BALANCE
        target_pct = (pnl / COMPETITION_TARGET_SOL) * 100
        on_track = pnl >= 0

        return {
            "balance": current_balance,
            "pnl_sol": round(pnl, 4),
            "target_sol": COMPETITION_TARGET_SOL,
            "progress_pct": round(target_pct, 1),
            "on_track": on_track,
            "urgency": self._compute_urgency(pnl),
        }

    def _compute_urgency(self, pnl: float) -> str:
        """How aggressive should the AI be based on P&L vs target."""
        if pnl >= COMPETITION_TARGET_SOL:
            return "target_reached"
        if pnl >= COMPETITION_TARGET_SOL * 0.7:
            return "almost_there"  # Be conservative, protect gains
        if pnl >= COMPETITION_TARGET_SOL * 0.3:
            return "on_track"  # Normal trading
        if pnl >= 0:
            return "need_to_push"  # Look for more setups
        if pnl > -5:
            return "behind"  # Need recovery, but don't panic
        return "deep_hole"  # Down big — tighten up, only A+ setups

    def update_after_trade(self, trade: dict, balance: float, market_snapshot: str = ""):
        """Update strategy context after a trade closes."""
        pnl_pct = trade.get("pnl_pct", 0)
        pnl_usd = trade.get("pnl_usd", 0)
        side = trade.get("side", "?").upper()
        entry = trade.get("entry_price", 0)
        exit_p = trade.get("exit_price", 0)
        reason = trade.get("exit_reason", "?")
        confidence = trade.get("ai_confidence", 0)

        now = datetime.utcnow().strftime("%Y-%m-%d %H:%M")
        is_win = pnl_pct > 0

        # Track consecutive losses
        if is_win:
            self._consecutive_losses = 0
        else:
            self._consecutive_losses += 1

        try:
            content = self.file_path.read_text()

            # Update competition status
            pnl_sol = balance - COMPETITION_START_BALANCE
            content = self._update_section(content, "## Competition Status", self._build_competition_section(balance, pnl_sol))

            # Update What's Working or What's NOT Working
            trade_line = f"\n- [{now}] {side} ${entry:.2f}→${exit_p:.2f} | {pnl_pct:+.1f}% | Exit: {reason} | Conf: {confidence}/10"
            if market_snapshot:
                trade_line += f" | {market_snapshot}"

            if is_win:
                content = self._append_to_section(content, "## What's Working", trade_line)
            else:
                content = self._append_to_section(content, "## What's NOT Working", trade_line)

            # Add rule if consecutive losses
            if self._consecutive_losses >= 2:
                rule = f"\n- [{now}] After {self._consecutive_losses} consecutive losses — skip next marginal setup, wait for A+ only"
                content = self._append_to_section(content, "## Key Rules Learned", rule)

            self.file_path.write_text(content)
            logger.info(f"Strategy context updated after {'WIN' if is_win else 'LOSS'}: {side} {pnl_pct:+.1f}%")

        except Exception as e:
            logger.error(f"Failed to update strategy context: {e}")

    def update_missed_opportunity(self, description: str):
        """Record a move the AI could have caught but didn't."""
        now = datetime.utcnow().strftime("%Y-%m-%d %H:%M")
        try:
            content = self.file_path.read_text()
            line = f"\n- [{now}] {description}"
            content = self._append_to_section(content, "## Missed Opportunities", line)
            # Keep only last 10 missed opportunities
            content = self._trim_section(content, "## Missed Opportunities", max_items=10)
            self.file_path.write_text(content)
        except Exception as e:
            logger.error(f"Failed to record missed opportunity: {e}")

    def update_market_regime(self, regime_note: str):
        """Update current market regime observation."""
        now = datetime.utcnow().strftime("%Y-%m-%d %H:%M")
        try:
            content = self.file_path.read_text()
            line = f"\n- [{now}] {regime_note}"
            content = self._append_to_section(content, "## Market Regime Notes", line)
            # Keep only last 10 regime notes
            content = self._trim_section(content, "## Market Regime Notes", max_items=10)
            self.file_path.write_text(content)
        except Exception as e:
            logger.error(f"Failed to update market regime: {e}")

    def update_active_strategy(self, strategy_update: str):
        """AI can update its own active strategy."""
        try:
            content = self.file_path.read_text()
            content = self._update_section(content, "## Active Strategy", strategy_update)
            self.file_path.write_text(content)
        except Exception as e:
            logger.error(f"Failed to update active strategy: {e}")

    def add_ai_rule(self, rule: str):
        """AI creates its own trading rule based on observations."""
        now = datetime.utcnow().strftime("%Y-%m-%d %H:%M")
        try:
            content = self.file_path.read_text()

            # Check for duplicate rules (simple word overlap)
            existing_section = self._extract_section(content, "## AI-Created Strategies")
            if existing_section:
                rule_lower = rule.lower()
                for line in existing_section.split("\n"):
                    if line.strip().startswith("-"):
                        existing_words = set(line.lower().split())
                        new_words = set(rule_lower.split())
                        if existing_words and new_words:
                            overlap = len(existing_words & new_words) / max(len(existing_words), len(new_words))
                            if overlap > 0.5:
                                return  # Too similar, skip

            line = f"\n- [{now}] {rule}"
            content = self._append_to_section(content, "## AI-Created Strategies", line)
            content = self._trim_section(content, "## AI-Created Strategies", max_items=15)
            self.file_path.write_text(content)
            logger.info(f"AI created new strategy rule: {rule[:60]}...")
        except Exception as e:
            logger.error(f"Failed to add AI rule: {e}")

    def _extract_section(self, content: str, header: str) -> str:
        """Extract the text content of a section."""
        lines = content.split("\n")
        in_section = False
        section_lines = []
        for line in lines:
            if line.strip() == header:
                in_section = True
                continue
            if in_section:
                if line.startswith("## "):
                    break
                section_lines.append(line)
        return "\n".join(section_lines)

    # ─── Helpers ───────────────────────────────────────────────────

    def _build_competition_section(self, balance: float, pnl_sol: float) -> str:
        status = self.get_competition_status(balance)
        progress_bar = self._progress_bar(status["progress_pct"])
        return f"""- **Started**: Active
- **Deadline**: 1 week from start
- **Target**: +{COMPETITION_TARGET_SOL:.0f} SOL (100 → 110)
- **Current Balance**: {balance:.2f} SOL
- **Current P&L**: {pnl_sol:+.2f} SOL ({pnl_sol/COMPETITION_START_BALANCE*100:+.1f}%)
- **Progress**: {progress_bar} {status['progress_pct']:.0f}% of target
- **Urgency**: {status['urgency']}
- **Consecutive Losses**: {self._consecutive_losses}"""

    def _progress_bar(self, pct: float) -> str:
        filled = max(0, min(10, int(pct / 10)))
        return "[" + "#" * filled + "-" * (10 - filled) + "]"

    def _update_section(self, content: str, header: str, new_body: str) -> str:
        """Replace the body of a section (everything between header and next ##)."""
        lines = content.split("\n")
        result = []
        in_section = False
        replaced = False

        for line in lines:
            if line.strip() == header:
                result.append(line)
                result.append(new_body)
                in_section = True
                replaced = True
                continue

            if in_section and line.startswith("## "):
                in_section = False

            if not in_section:
                result.append(line)

        if not replaced:
            result.append(f"\n{header}")
            result.append(new_body)

        return "\n".join(result)

    def _append_to_section(self, content: str, header: str, new_line: str) -> str:
        """Append a line to the end of a section."""
        lines = content.split("\n")
        result = []
        found_section = False
        inserted = False

        for i, line in enumerate(lines):
            result.append(line)
            if line.strip() == header:
                found_section = True
                continue

            if found_section and not inserted:
                # Look ahead for next section header
                if line.startswith("## "):
                    # Insert before this new section header
                    result.insert(-1, new_line)
                    inserted = True
                    found_section = False

        # If we found the section but hit end of file
        if found_section and not inserted:
            result.append(new_line)

        # If section doesn't exist, create it
        if not found_section and not inserted:
            result.append(f"\n{header}")
            result.append(new_line)

        return "\n".join(result)

    def _trim_section(self, content: str, header: str, max_items: int = 10) -> str:
        """Keep only the last N bullet items in a section."""
        lines = content.split("\n")
        result = []
        section_lines = []
        in_section = False

        for line in lines:
            if line.strip() == header:
                in_section = True
                result.append(line)
                continue

            if in_section:
                if line.startswith("## "):
                    # End of section — trim and add
                    trimmed = [l for l in section_lines if l.strip().startswith("-")][-max_items:]
                    non_bullet = [l for l in section_lines if not l.strip().startswith("-") and l.strip()]
                    result.extend(non_bullet)
                    result.extend(trimmed)
                    result.append(line)
                    in_section = False
                    section_lines = []
                else:
                    section_lines.append(line)
            else:
                result.append(line)

        # Handle section at end of file
        if in_section:
            trimmed = [l for l in section_lines if l.strip().startswith("-")][-max_items:]
            non_bullet = [l for l in section_lines if not l.strip().startswith("-") and l.strip()]
            result.extend(non_bullet)
            result.extend(trimmed)

        return "\n".join(result)

    def _default_content(self) -> str:
        return """# AI Trading Strategy Context
> Auto-updated by AI after every trade and significant market observation.
> This file is the AI's persistent brain — read before every decision, updated after every outcome.

## Competition Status
- **Started**: Pending first cycle
- **Deadline**: 1 week from start
- **Target**: +10 SOL (100 → 110)
- **Current Balance**: 100.00 SOL
- **Current P&L**: 0.00 SOL (0.00%)

## Active Strategy
- Wait for high-confidence setups (7+/10) with multi-timeframe alignment
- Minimum SL distance: 2% (prefer 3-5% for SOL volatility)
- R:R minimum: 2.0
- Max position size: 20% of balance per trade
- Prefer trading WITH the trend on 1H+ timeframes

## What's Working
_(Updated after winning trades)_

## What's NOT Working
_(Updated after losing trades)_

## Missed Opportunities
_(Updated when AI observes a move it could have caught)_

## Market Regime Notes
_(Updated each cycle with regime observations)_

## Key Rules Learned
1. Do not enter during conflicting MTF alignment
2. SL must be wide enough to survive normal SOL volatility (3-5%)
3. After 2 consecutive losses, skip next marginal setup — wait for A+ only

## AI-Created Strategies
_(AI writes its own rules here based on what it observes in the market, news, and its trade results)_
"""
