from __future__ import annotations
import logging
from datetime import datetime, timedelta

from src.analysis.confluence import ConfluenceResult
from src.alerts.telegram import TelegramAlert
from src.database import insert_alert, mark_alert_delivered

logger = logging.getLogger(__name__)


class AlertManager:
    def __init__(self, telegram: TelegramAlert, config: dict):
        self.telegram = telegram
        self.config = config.get("alerts", {})
        self.cooldown_minutes = self.config.get("cooldown_minutes", 60)
        self.watch_cooldown_minutes = self.config.get("watch_cooldown_minutes", 120)
        self.max_per_hour = self.config.get("max_per_hour", 4)
        self.strong_confidence = self.config.get("strong_confidence", 50)
        self.watch_confidence = self.config.get("watch_confidence", 30)
        self._last_strong_time: datetime | None = None
        self._last_watch_time: datetime | None = None
        self._alerts_this_hour: list[datetime] = []

    def _prune_hourly(self):
        cutoff = datetime.utcnow() - timedelta(hours=1)
        self._alerts_this_hour = [t for t in self._alerts_this_hour if t > cutoff]

    def _classify_alert(self, result: ConfluenceResult) -> str | None:
        """Classify alert as 'strong', 'watch', or None (skip)."""
        confidence = result.confidence_pct

        if confidence >= self.strong_confidence:
            return "strong"
        elif confidence >= self.watch_confidence:
            return "watch"
        return None

    def _can_send(self, tier: str, alert_type: str) -> bool:
        now = datetime.utcnow()

        # Red tier with strong confidence always sends
        if tier == "red" and alert_type == "strong":
            return True

        self._prune_hourly()
        if len(self._alerts_this_hour) >= self.max_per_hour:
            return False

        if alert_type == "strong":
            if self._last_strong_time and (now - self._last_strong_time) < timedelta(minutes=self.cooldown_minutes):
                return False
        elif alert_type == "watch":
            if self._last_watch_time and (now - self._last_watch_time) < timedelta(minutes=self.watch_cooldown_minutes):
                return False

        return True

    async def process(self, result: ConfluenceResult, ticker: dict | None = None,
                      ai_analysis: dict | None = None, scoreboard_msg: str | None = None):
        """Process a confluence result and send alerts if warranted."""
        if result.tier == "green":
            return

        alert_type = self._classify_alert(result)
        if alert_type is None:
            logger.debug(f"Skipped alert: confidence {result.confidence_pct:.0f}% below {self.watch_confidence}% threshold")
            return

        if not self._can_send(result.tier, alert_type):
            return

        message = self.telegram.format_alert(result, ticker, ai_analysis, alert_type=alert_type)

        # Append scoreboard to alert
        if scoreboard_msg:
            message += "\n\n" + scoreboard_msg

        signals_summary = {s.name: {"score": s.score, "details": s.details} for s in result.active_signals}
        alert_id = insert_alert(result.tier, result.total_score, message, signals_summary)

        sent = await self.telegram.send(message)
        if sent:
            mark_alert_delivered(alert_id)
        else:
            print(f"\n{'='*60}")
            print(message.replace("<b>", "").replace("</b>", "").replace("<i>", "").replace("</i>", ""))
            print(f"{'='*60}\n")

        now = datetime.utcnow()
        if alert_type == "strong":
            self._last_strong_time = now
        else:
            self._last_watch_time = now
        self._alerts_this_hour.append(now)

        logger.info(f"Alert sent: {alert_type.upper()} | {result.tier} score={result.total_score} confidence={result.confidence_pct:.0f}% direction={result.direction}")
