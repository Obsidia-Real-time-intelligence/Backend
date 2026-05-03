"""AI brief generation — Claude reads market context + alert, writes plain-English summary.

Model: Claude Sonnet (cheap + good for this kind of structured analysis).
Cached: caches the system prompt to reduce per-call cost.
"""
from __future__ import annotations

import logging
import os
from typing import Optional

logger = logging.getLogger("ai_brief")

SYSTEM_PROMPT = """You are an experienced trading analyst writing alert briefs for crypto traders.

For every alert you receive, produce a 2-3 sentence brief that:
1. States WHAT just happened (the trigger condition that fired)
2. Explains the broader market CONTEXT (RSI, volume, S/R, MTF trend)
3. Gives a confidence read (0-10) on whether this setup typically resolves favorably

Style guide:
- Plain English. No jargon dumps.
- Tabular numbers in backticks: `$84.06`, `RSI 32`
- Be honest. If conditions are mixed, say so. If confidence is low, say so.
- Never promise outcomes. Frame as "historically resolves up X% of the time" not "will go up".

Return JSON only:
{
  "brief": "<the 2-3 sentence brief>",
  "confidence": <int 0-10>
}
"""


def generate_brief(alert: dict, context: dict) -> Optional[dict]:
    """Generate a brief for an alert. Returns {brief, confidence, model_used, cost_usd} or None.

    Args:
        alert: {symbol, side, price, suggested_entry/sl/tp, strategy_name, ...}
        context: {rsi, atr, ema50, ema200, close, recent_high, recent_low,
                  rv_16, vol_z, sr_zones, mtf_trend, ...}
    """
    api_key = os.environ.get("ANTHROPIC_API_KEY")
    if not api_key:
        logger.debug("ANTHROPIC_API_KEY not set — returning fallback brief")
        return _fallback_brief(alert, context)

    try:
        import anthropic  # type: ignore
    except ImportError:
        logger.warning("anthropic package not installed; pip install anthropic")
        return _fallback_brief(alert, context)

    client = anthropic.Anthropic(api_key=api_key)

    user_prompt = f"""Alert that just fired:
- Strategy: {alert.get('strategy_name', '?')}
- Symbol: {alert['symbol']}
- Side: {alert['side'].upper()}
- Trigger price: ${alert['price']:.2f}
- Suggested entry: ${alert.get('suggested_entry', alert['price']):.2f}
- Suggested stop: ${alert.get('suggested_sl', '?')}
- Suggested target: ${alert.get('suggested_tp', '?')}

Market context:
- RSI(14): {context.get('rsi', '?')}
- ATR: {context.get('atr', '?')}
- Close vs EMA50: {context.get('close_vs_ema50', '?')}
- Close vs EMA200: {context.get('close_vs_ema200', '?')}
- Volume z-score: {context.get('vol_z', '?')}
- Recent realized vol: {context.get('rv_16', '?')}
- Nearest support: {context.get('nearest_support', '?')}
- Nearest resistance: {context.get('nearest_resistance', '?')}
- 4H trend bias: {context.get('mtf_trend', 'unknown')}

Respond with JSON only.
"""

    try:
        response = client.messages.create(
            model="claude-sonnet-4-6",
            max_tokens=300,
            system=[
                {"type": "text", "text": SYSTEM_PROMPT, "cache_control": {"type": "ephemeral"}}
            ],
            messages=[{"role": "user", "content": user_prompt}],
        )
        text = response.content[0].text if response.content else "{}"

        # Parse JSON out — Claude may wrap in code block
        import json
        text = text.strip()
        if text.startswith("```"):
            text = text.split("```")[1]
            if text.startswith("json"):
                text = text[4:]
        data = json.loads(text.strip())

        cost_usd = (
            response.usage.input_tokens * 3 / 1_000_000
            + response.usage.output_tokens * 15 / 1_000_000
        )

        return {
            "brief": data.get("brief", "(no brief)"),
            "confidence": int(data.get("confidence", 5)),
            "model_used": "claude-sonnet-4-6",
            "cost_usd": round(cost_usd, 6),
        }
    except Exception as e:
        logger.warning(f"Claude brief failed: {e}")
        return _fallback_brief(alert, context)


def _fallback_brief(alert: dict, context: dict) -> dict:
    """Heuristic brief when Claude is unavailable. Honest fallback, not theater."""
    side = alert["side"]
    rsi = context.get("rsi")
    confidence = 5

    bits = []
    if alert.get("strategy_name"):
        bits.append(f"{alert['strategy_name']} fired on {alert['symbol']} at ${alert['price']:.2f}.")
    if isinstance(rsi, (int, float)):
        if side == "long" and rsi < 35:
            bits.append(f"RSI `{rsi:.0f}` (oversold) supports the setup.")
            confidence += 1
        elif side == "short" and rsi > 65:
            bits.append(f"RSI `{rsi:.0f}` (overbought) supports the setup.")
            confidence += 1
        else:
            bits.append(f"RSI `{rsi:.0f}` is mid-range — confluence is mixed.")
            confidence -= 1
    bits.append("AI brief unavailable; this is a fallback heuristic.")

    return {
        "brief": " ".join(bits),
        "confidence": max(1, min(10, confidence)),
        "model_used": "fallback",
        "cost_usd": 0.0,
    }
