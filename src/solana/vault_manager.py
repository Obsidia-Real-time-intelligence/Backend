"""
Vault Manager — USDC NAV tracking, APY calculation, vault reporting.

Tracks the vault's net asset value over time for performance reporting.
"""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass, asdict
from datetime import datetime, timezone
from pathlib import Path

logger = logging.getLogger("vault")

DATA_DIR = Path(__file__).resolve().parent.parent.parent / "data"
NAV_FILE = DATA_DIR / "vault_nav_history.json"


@dataclass
class NavSnapshot:
    timestamp: str
    nav_usdc: float
    positions_value: float
    idle_usdc: float
    total_trades: int
    win_rate: float


class VaultManager:
    """Tracks vault performance in USDC terms."""

    def __init__(self, initial_deposit_usdc: float = 0):
        self.initial_deposit = initial_deposit_usdc
        self.nav_history: list[NavSnapshot] = []
        self._load()

    def record_nav(self, nav_usdc: float, positions_value: float,
                   idle_usdc: float, total_trades: int, win_rate: float):
        """Record a NAV snapshot (call every cycle or every hour)."""
        snap = NavSnapshot(
            timestamp=datetime.now(timezone.utc).isoformat(),
            nav_usdc=round(nav_usdc, 2),
            positions_value=round(positions_value, 2),
            idle_usdc=round(idle_usdc, 2),
            total_trades=total_trades,
            win_rate=round(win_rate, 1),
        )
        self.nav_history.append(snap)
        self._save()

    def get_performance(self) -> dict:
        """Calculate vault performance metrics."""
        if not self.nav_history:
            return {"apy": 0, "total_return_pct": 0, "current_nav": 0, "max_drawdown": 0}

        current_nav = self.nav_history[-1].nav_usdc
        initial = self.initial_deposit if self.initial_deposit > 0 else self.nav_history[0].nav_usdc

        if initial <= 0:
            return {"apy": 0, "total_return_pct": 0, "current_nav": current_nav, "max_drawdown": 0}

        total_return_pct = ((current_nav - initial) / initial) * 100

        # Calculate days elapsed
        first_ts = datetime.fromisoformat(self.nav_history[0].timestamp.replace("Z", "+00:00"))
        last_ts = datetime.fromisoformat(self.nav_history[-1].timestamp.replace("Z", "+00:00"))
        days_elapsed = max((last_ts - first_ts).total_seconds() / 86400, 1)

        # Annualized return
        daily_return = total_return_pct / days_elapsed
        apy = daily_return * 365

        # Max drawdown
        peak = initial
        max_dd = 0
        for snap in self.nav_history:
            if snap.nav_usdc > peak:
                peak = snap.nav_usdc
            dd = (peak - snap.nav_usdc) / peak * 100
            max_dd = max(max_dd, dd)

        return {
            "apy": round(apy, 2),
            "total_return_pct": round(total_return_pct, 2),
            "current_nav": round(current_nav, 2),
            "initial_deposit": round(initial, 2),
            "max_drawdown": round(max_dd, 2),
            "days_running": round(days_elapsed, 1),
            "snapshots": len(self.nav_history),
        }

    def _load(self):
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        if NAV_FILE.exists():
            try:
                data = json.loads(NAV_FILE.read_text())
                self.nav_history = [NavSnapshot(**s) for s in data.get("history", [])]
                self.initial_deposit = data.get("initial_deposit", self.initial_deposit)
            except Exception as e:
                logger.error(f"Failed to load vault NAV: {e}")

    def _save(self):
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        data = {
            "initial_deposit": self.initial_deposit,
            "history": [asdict(s) for s in self.nav_history[-10000:]],  # Keep ~1 year hourly
        }
        NAV_FILE.write_text(json.dumps(data, indent=2))
