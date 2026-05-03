"""Telegram delivery service.

Two channels:
- Founder admin (env: TELEGRAM_ADMIN_CHAT_ID) — waitlist + system events
- Per-user alerts — chat_id stored on profiles.tg_chat_id
"""
from __future__ import annotations

import logging
import os
from typing import Optional

import httpx

logger = logging.getLogger("telegram")

API_BASE = "https://api.telegram.org"


def _bot_token() -> Optional[str]:
    return os.environ.get("TELEGRAM_BOT_TOKEN")


def _admin_chat_id() -> Optional[str]:
    return os.environ.get("TELEGRAM_ADMIN_CHAT_ID")


async def send_message(chat_id: str, text: str, parse_mode: str = "Markdown") -> bool:
    """Send a Telegram message. Returns True on success, False otherwise.

    Silently no-ops if TELEGRAM_BOT_TOKEN isn't configured — useful in dev.
    """
    token = _bot_token()
    if not token:
        logger.debug("TELEGRAM_BOT_TOKEN not set — skipping send")
        return False

    url = f"{API_BASE}/bot{token}/sendMessage"
    payload = {
        "chat_id": chat_id,
        "text": text,
        "parse_mode": parse_mode,
        "disable_web_page_preview": True,
    }
    try:
        async with httpx.AsyncClient(timeout=8.0) as client:
            r = await client.post(url, json=payload)
            if r.status_code != 200:
                logger.warning(f"Telegram non-200 ({r.status_code}): {r.text[:200]}")
                return False
            return True
    except httpx.HTTPError as e:
        logger.warning(f"Telegram send failed: {e}")
        return False


async def notify_admin(text: str) -> bool:
    """Send to the founder admin chat (e.g. waitlist signup, system alerts)."""
    chat_id = _admin_chat_id()
    if not chat_id:
        logger.debug("TELEGRAM_ADMIN_CHAT_ID not set — skipping admin notify")
        return False
    return await send_message(chat_id, text)


def format_alert_message(alert: dict, strategy_name: str) -> str:
    """Format an alert row into a Telegram-Markdown message."""
    side_icon = "📈" if alert["side"] == "long" else "📉"
    sl_str = f"\n*Stop:* `${alert['suggested_sl']:.2f}`" if alert.get("suggested_sl") else ""
    tp_str = f"\n*Target:* `${alert['suggested_tp']:.2f}`" if alert.get("suggested_tp") else ""
    summary = alert.get("ai_summary", "")
    confidence = alert.get("ai_confidence")
    conf_str = f"\n*AI:* {confidence}/10" if confidence is not None else ""

    return (
        f"{side_icon} *{strategy_name}* fired\n"
        f"`{alert['symbol']}`  *{alert['side'].upper()}*\n"
        f"*Trigger:* `${alert['price']:.2f}`"
        f"{sl_str}{tp_str}{conf_str}\n\n"
        f"_{summary}_" if summary else f""
    ).strip()


def format_waitlist_message(email: str, source: str = "landing") -> str:
    return (
        f"🟢 *New waitlist signup*\n"
        f"`{email}`\n"
        f"_source: {source}_"
    )
