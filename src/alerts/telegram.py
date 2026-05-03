from __future__ import annotations
import logging
from telegram import Bot
from telegram.constants import ParseMode

logger = logging.getLogger(__name__)


class TelegramAlert:
    def __init__(self, bot_token: str, chat_id: str):
        self.bot_token = bot_token
        self.chat_id = chat_id
        self.bot = Bot(token=bot_token) if bot_token else None

    @property
    def is_configured(self) -> bool:
        return bool(self.bot_token and self.chat_id)

    async def send(self, message: str) -> bool:
        if not self.is_configured:
            logger.info(f"[TELEGRAM DISABLED] {message}")
            return False

        try:
            await self.bot.send_message(
                chat_id=self.chat_id,
                text=message,
                parse_mode=ParseMode.HTML,
            )
            return True
        except Exception as e:
            logger.error(f"Telegram send failed: {e}")
            return False

    def format_alert(self, confluence_result, ticker: dict | None = None, ai_analysis: dict | None = None, alert_type: str = "strong") -> str:
        confidence = getattr(confluence_result, 'confidence_pct', 0)

        if alert_type == "watch":
            return self._format_watch_alert(confluence_result, ticker, confidence)

        return self._format_strong_alert(confluence_result, ticker, ai_analysis, confidence)

    def _format_watch_alert(self, confluence_result, ticker, confidence) -> str:
        """Lighter alert for 30-50% confidence — just a heads up."""
        tier_emoji = {"yellow": "⚠️", "orange": "🔶", "red": "🔴"}.get(confluence_result.tier, "⚪")

        lines = [
            f"👀 <b>WATCHLIST — SOL {confluence_result.direction.upper()}</b>",
            f"{tier_emoji} Confidence: {confidence:.0f}% | Score: {confluence_result.total_score}",
        ]

        if ticker:
            lines.append(f"Price: ${ticker.get('last', 0):,.2f} | 24h: {ticker.get('change_24h', 0):+.1f}%")

        signal_names = [s.name for s in confluence_result.active_signals]
        lines.append(f"Signals: {', '.join(signal_names)}")
        lines.append("")
        lines.append("<i>Monitor — not yet actionable</i>")

        return "\n".join(lines)

    def _format_strong_alert(self, confluence_result, ticker, ai_analysis, confidence) -> str:
        """Full alert for 50%+ confidence — actionable signal."""
        tier_emoji = {"yellow": "⚠️", "orange": "🔶", "red": "🔴"}.get(confluence_result.tier, "⚪")

        lines = [
            f"🚨 <b>STRONG SIGNAL — SOL {confluence_result.direction.upper()}</b>",
            f"{tier_emoji} <b>Confidence: {confidence:.0f}%</b> | Score: {confluence_result.total_score} | Tier: {confluence_result.tier.upper()}",
        ]

        if ticker:
            lines.append(f"<b>Price:</b> ${ticker.get('last', 0):,.2f} | <b>24h:</b> {ticker.get('change_24h', 0):+.1f}%")

        lines.append("")
        lines.append("<b>Active Signals:</b>")
        for s in confluence_result.active_signals:
            lines.append(f"  +{s.score} {s.name}")
            if s.details:
                lines.append(f"      <i>{s.details}</i>")

        if ai_analysis and ai_analysis.get("market_commentary"):
            lines.append("")
            lines.append(f"🤖 <b>AI Analysis:</b>")
            lines.append(f"<i>{ai_analysis['market_commentary']}</i>")

            if ai_analysis.get("confidence"):
                lines.append(f"Confidence: {ai_analysis['confidence']}/10")

            setup = ai_analysis.get("trade_setup", {})
            if setup and setup.get("action") != "wait" and setup.get("entry"):
                lines.append("")
                lines.append(f"📊 <b>Trade Setup ({setup['action'].upper()}):</b>")
                lines.append(f"  Entry: ${setup['entry']:,.2f}")
                if setup.get("stop_loss"):
                    lines.append(f"  Stop Loss: ${setup['stop_loss']:,.2f}")
                if setup.get("take_profit_1"):
                    lines.append(f"  TP1: ${setup['take_profit_1']:,.2f}")
                if setup.get("take_profit_2"):
                    lines.append(f"  TP2: ${setup['take_profit_2']:,.2f}")
                if setup.get("risk_reward"):
                    lines.append(f"  R:R = {setup['risk_reward']:.1f}")

        lines.append("")
        if confluence_result.tier == "red":
            action = "ACT NOW" if confluence_result.direction == "bearish" else "STRONG OPPORTUNITY"
            lines.append(f"⚡ <b>{action}</b>")
        elif confluence_result.tier == "orange":
            lines.append("📋 <b>PREPARE — High probability setup forming</b>")
        else:
            lines.append("🎯 <b>ALERT — Setup developing, prepare entry</b>")

        return "\n".join(lines)
