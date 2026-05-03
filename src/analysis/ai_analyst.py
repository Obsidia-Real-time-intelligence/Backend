from __future__ import annotations
import json
import logging
from datetime import datetime, timedelta
from pathlib import Path

logger = logging.getLogger(__name__)


class AIProvider:
    """Base class for AI provider adapters."""

    name: str = "base"

    async def call(self, system_prompt: str, user_prompt: str) -> str:
        raise NotImplementedError


class GroqProvider(AIProvider):
    name = "groq"

    def __init__(self, api_key: str):
        self.api_key = api_key
        self._client = None

    def _get_client(self):
        if self._client is None:
            from groq import AsyncGroq
            self._client = AsyncGroq(api_key=self.api_key)
        return self._client

    async def call(self, system_prompt: str, user_prompt: str) -> str:
        client = self._get_client()
        response = await client.chat.completions.create(
            model="llama-3.3-70b-versatile",
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            max_tokens=1500,
            temperature=0.3,
        )
        return response.choices[0].message.content


class AzureOpenAIProvider(AIProvider):
    name = "azure-openai"

    def __init__(self, api_key: str, endpoint: str, deployment: str, api_version: str = "2024-12-01-preview"):
        self.api_key = api_key
        self.endpoint = endpoint
        self.deployment = deployment
        self.api_version = api_version
        self._client = None

    def _get_client(self):
        if self._client is None:
            from openai import AsyncAzureOpenAI
            self._client = AsyncAzureOpenAI(
                api_key=self.api_key,
                azure_endpoint=self.endpoint,
                api_version=self.api_version,
            )
        return self._client

    async def call(self, system_prompt: str, user_prompt: str) -> str:
        client = self._get_client()
        response = await client.chat.completions.create(
            model=self.deployment,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            max_completion_tokens=1500,
        )
        return response.choices[0].message.content


class GoogleProvider(AIProvider):
    name = "google"

    def __init__(self, api_key: str):
        self.api_key = api_key
        self._model = None

    def _get_model(self):
        if self._model is None:
            import google.generativeai as genai
            genai.configure(api_key=self.api_key)
            self._model = genai.GenerativeModel("gemini-2.0-flash")
        return self._model

    async def call(self, system_prompt: str, user_prompt: str) -> str:
        import asyncio
        model = self._get_model()
        combined = f"{system_prompt}\n\n{user_prompt}"
        response = await asyncio.to_thread(
            model.generate_content, combined
        )
        return response.text


class AnthropicProvider(AIProvider):
    """Routes to direct Anthropic API or OpenRouter based on key format.

    - sk-ant-...   → direct Anthropic API (anthropic SDK)
    - sk-or-...    → OpenRouter API (openai-compatible client)
    """

    def __init__(self, api_key: str):
        # strip stray quotes that may have leaked from .env values
        self.api_key = api_key.strip().strip("'").strip('"')
        self._client = None
        self._is_openrouter = self.api_key.startswith("sk-or-")
        self.name = "claude (openrouter)" if self._is_openrouter else "claude (direct)"

    def _get_client(self):
        if self._client is None:
            if self._is_openrouter:
                from openai import AsyncOpenAI
                self._client = AsyncOpenAI(
                    api_key=self.api_key,
                    base_url="https://openrouter.ai/api/v1",
                    default_headers={
                        "HTTP-Referer": "https://obsidia.fi",
                        "X-Title": "Obsidia Trading Intelligence",
                    },
                )
            else:
                import anthropic
                self._client = anthropic.AsyncAnthropic(api_key=self.api_key)
        return self._client

    async def call(self, system_prompt: str, user_prompt: str) -> str:
        client = self._get_client()

        if self._is_openrouter:
            # OpenRouter via OpenAI-compatible API
            response = await client.chat.completions.create(
                model="anthropic/claude-sonnet-4.6",
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                max_tokens=2000,
                temperature=0.3,
            )
            return response.choices[0].message.content
        else:
            # Direct Anthropic SDK
            response = await client.messages.create(
                model="claude-sonnet-4-6",
                max_tokens=2000,
                system=system_prompt,
                messages=[{"role": "user", "content": user_prompt}],
            )
            return response.content[0].text


DATA_DIR = Path(__file__).resolve().parent.parent.parent / "data"
TRADE_MEMORY_FILE = DATA_DIR / "ai_trade_memory.json"


class TradeMemory:
    """Persistent memory of past AI trades — learns from wins and losses."""

    def __init__(self):
        self.trades: list[dict] = []
        self.lessons: list[str] = []
        self._load()

    def _load(self):
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        if TRADE_MEMORY_FILE.exists():
            try:
                data = json.loads(TRADE_MEMORY_FILE.read_text())
                self.trades = data.get("trades", [])
                self.lessons = data.get("lessons", [])
                logger.info(f"AI trade memory loaded: {len(self.trades)} trades, {len(self.lessons)} lessons")
            except Exception as e:
                logger.error(f"Failed to load AI trade memory: {e}")

    def _save(self):
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        data = {
            "trades": self.trades[-50:],  # Keep last 50 trades
            "lessons": self.lessons[-20:],  # Keep last 20 lessons
        }
        TRADE_MEMORY_FILE.write_text(json.dumps(data, indent=2))

    def record_trade(self, trade: dict):
        """Record a completed trade with its context."""
        self.trades.append(trade)
        self._save()

    def add_lesson(self, lesson: str):
        """Add a learned lesson. Strict deduplication and quality filtering."""
        lesson = lesson.strip()
        if not lesson:
            return

        # Reject generic/useless lessons (Groq loves these)
        generic_phrases = [
            "it's essential to favor a cautious approach",
            "adapting trade setups and risk management",
            "focusing on the smart money concepts",
            "wait for a clearer setup",
            "changing market conditions",
            "favor a wait-and-see approach",
        ]
        lesson_lower = lesson.lower()
        if any(phrase in lesson_lower for phrase in generic_phrases):
            logger.debug(f"Rejected generic lesson: {lesson[:60]}...")
            return

        # Require lesson to contain at least one number (price, %, etc.) to be specific
        import re
        if not re.search(r'\d', lesson):
            logger.debug(f"Rejected lesson without specifics: {lesson[:60]}...")
            return

        # Strict dedup: 35% word overlap = too similar
        new_words = set(lesson_lower.split())
        for existing in self.lessons:
            existing_words = set(existing.lower().split())
            if not existing_words:
                continue
            overlap = len(existing_words & new_words) / max(len(existing_words), len(new_words))
            if overlap > 0.35:
                return  # Too similar, skip

        # Cap at 5 lessons to prevent over-restriction — oldest out first
        if len(self.lessons) >= 5:
            self.lessons.pop(0)

        self.lessons.append(lesson)
        self._save()

    def get_stats(self) -> dict:
        if not self.trades:
            return {"total": 0, "wins": 0, "losses": 0, "win_rate": 0, "avg_win_pct": 0, "avg_loss_pct": 0}

        wins = [t for t in self.trades if t.get("pnl_pct", 0) > 0]
        losses = [t for t in self.trades if t.get("pnl_pct", 0) <= 0]
        return {
            "total": len(self.trades),
            "wins": len(wins),
            "losses": len(losses),
            "win_rate": round(len(wins) / len(self.trades) * 100, 1) if self.trades else 0,
            "avg_win_pct": round(sum(t["pnl_pct"] for t in wins) / len(wins), 2) if wins else 0,
            "avg_loss_pct": round(sum(t["pnl_pct"] for t in losses) / len(losses), 2) if losses else 0,
        }

    def build_prompt_section(self) -> str:
        """Build the trade history + lessons section for the AI prompt."""
        if not self.trades and not self.lessons:
            return ""

        sections = ["\n\n=== YOUR TRADING TRACK RECORD ==="]

        stats = self.get_stats()
        sections.append(
            f"Record: {stats['total']} trades | {stats['wins']}W / {stats['losses']}L | "
            f"Win Rate: {stats['win_rate']}% | Avg Win: {stats['avg_win_pct']:+.1f}% | Avg Loss: {stats['avg_loss_pct']:+.1f}%"
        )

        # Show recent trades (last 10)
        recent = self.trades[-10:]
        if recent:
            sections.append("\nRECENT TRADES:")
            for t in reversed(recent):
                emoji = "W" if t.get("pnl_pct", 0) > 0 else "L"
                sections.append(
                    f"  [{emoji}] {t.get('side', '?').upper()} ${t.get('entry_price', 0):.2f} → "
                    f"${t.get('exit_price', 0):.2f} | {t.get('pnl_pct', 0):+.1f}% | "
                    f"Exit: {t.get('exit_reason', '?')} | Confidence: {t.get('ai_confidence', '?')}/10"
                )
                if t.get("market_context"):
                    sections.append(f"      Context: {t['market_context']}")

        # Show worst losses to avoid repeating
        worst = sorted([t for t in self.trades if t.get("pnl_pct", 0) < 0], key=lambda x: x.get("pnl_pct", 0))[:3]
        if worst:
            sections.append("\nWORST LOSSES (avoid repeating these patterns):")
            for t in worst:
                sections.append(
                    f"  {t.get('side', '?').upper()} ${t.get('entry_price', 0):.2f} → "
                    f"${t.get('exit_price', 0):.2f} | {t.get('pnl_pct', 0):+.1f}% | "
                    f"Exit: {t.get('exit_reason', '?')}"
                )
                if t.get("market_context"):
                    sections.append(f"      Context: {t['market_context']}")

        # Show best wins to replicate
        best = sorted([t for t in self.trades if t.get("pnl_pct", 0) > 0], key=lambda x: x.get("pnl_pct", 0), reverse=True)[:3]
        if best:
            sections.append("\nBEST WINS (look for similar setups):")
            for t in best:
                sections.append(
                    f"  {t.get('side', '?').upper()} ${t.get('entry_price', 0):.2f} → "
                    f"${t.get('exit_price', 0):.2f} | {t.get('pnl_pct', 0):+.1f}% | "
                    f"Confidence: {t.get('ai_confidence', '?')}/10"
                )
                if t.get("market_context"):
                    sections.append(f"      Context: {t['market_context']}")

        # Show learned lessons
        if self.lessons:
            sections.append("\nLEARNED LESSONS (apply these to current analysis):")
            for lesson in self.lessons[-10:]:
                sections.append(f"  - {lesson}")

        # Pattern detection
        if len(self.trades) >= 5:
            sl_exits = [t for t in self.trades[-10:] if t.get("exit_reason") == "stop_loss"]
            if len(sl_exits) >= 3:
                sections.append("\n⚠️ WARNING: Multiple recent stop-losses hit. Consider wider stops or waiting for stronger confirmation.")

            # ai_confidence may be None for manually-recorded trades (e.g. real on-chain trades)
            # Skip those when scanning for low-confidence losing patterns.
            low_conf_losses = []
            for t in self.trades[-10:]:
                conf = t.get("ai_confidence")
                if conf is None:
                    continue
                if conf <= 5 and (t.get("pnl_pct") or 0) < 0:
                    low_conf_losses.append(t)
            if len(low_conf_losses) >= 2:
                sections.append("⚠️ WARNING: Low-confidence trades are losing money. Only trade when confidence is 6+/10.")

            # Check if directional bias is consistently wrong
            recent_10 = self.trades[-10:]
            if len(recent_10) >= 5:
                long_losses = [t for t in recent_10 if t.get("side") == "long" and t.get("pnl_pct", 0) < 0]
                short_losses = [t for t in recent_10 if t.get("side") == "short" and t.get("pnl_pct", 0) < 0]
                if len(long_losses) >= 4:
                    sections.append("⚠️ WARNING: Longs are consistently losing. The market may be in a downtrend — favor shorts or wait.")
                if len(short_losses) >= 4:
                    sections.append("⚠️ WARNING: Shorts are consistently losing. The market may be in an uptrend — favor longs or wait.")

        return "\n".join(sections)


class AIAnalyst:
    """Multi-provider AI analyst with automatic fallback chain and trade memory."""

    def __init__(
        self,
        api_key: str = "",
        min_interval_seconds: int = 900,
        groq_key: str = "",
        openai_key: str = "",
        google_key: str = "",
        azure_openai_key: str = "",
        azure_openai_endpoint: str = "",
        azure_openai_deployment: str = "",
        azure_openai_api_version: str = "2024-12-01-preview",
        strategy_context=None,
    ):
        self.min_interval = timedelta(seconds=min_interval_seconds)
        self._last_call: datetime | None = None
        self._last_result: dict | None = None
        self._last_score: int | None = None
        self.trade_memory = TradeMemory()
        self.strategy_context = strategy_context  # Persistent strategy file

        # Provider chain (priority order):
        #   1. Claude (best reasoning, news context, trade memory comprehension)
        #   2. Azure OpenAI (strong fallback)
        #   3. Groq (fast, cheap fallback)
        #   4. Google (last-resort fallback)
        self.providers: list[AIProvider] = []
        if api_key:
            self.providers.append(AnthropicProvider(api_key))
        if azure_openai_key and azure_openai_endpoint:
            self.providers.append(AzureOpenAIProvider(
                api_key=azure_openai_key,
                endpoint=azure_openai_endpoint,
                deployment=azure_openai_deployment or "gpt-5-mini",
                api_version=azure_openai_api_version,
            ))
        if groq_key:
            self.providers.append(GroqProvider(groq_key))
        if google_key:
            self.providers.append(GoogleProvider(google_key))

        provider_names = [p.name for p in self.providers]
        if provider_names:
            logger.info(f"AI Analyst providers: {' → '.join(provider_names)}")
        else:
            logger.warning("AI Analyst: no providers configured")

    @property
    def is_configured(self) -> bool:
        return len(self.providers) > 0

    def should_analyze(self, current_score: int) -> bool:
        if not self.is_configured:
            return False

        now = datetime.utcnow()

        if self._last_score is not None and abs(current_score - self._last_score) >= 3:
            return True

        if self._last_call and (now - self._last_call) < self.min_interval:
            return False

        return True

    async def analyze(self, signals: dict, price: float, ticker: dict | None = None) -> dict:
        if not self.is_configured:
            return {"error": "No AI providers configured"}

        system = self._system_prompt()
        prompt = self._build_prompt(signals, price, ticker)

        # Try each provider in order until one succeeds
        last_error = None
        for provider in self.providers:
            try:
                logger.info(f"AI analysis: trying {provider.name}...")
                text = await provider.call(system, prompt)
                result = self._parse_response(text)
                result["_provider"] = provider.name

                self._last_call = datetime.utcnow()
                self._last_result = result
                self._last_score = signals.get("confluence_score", 0)

                # Capture lesson learned from AI
                lesson = result.get("lesson_learned")
                if lesson and isinstance(lesson, str) and len(lesson) > 10:
                    self.trade_memory.add_lesson(lesson)
                    logger.info(f"AI lesson: {lesson}")

                # Handle strategy updates from AI
                strategy_update = result.get("strategy_update")
                if strategy_update and isinstance(strategy_update, str) and len(strategy_update) > 10 and self.strategy_context:
                    if "missed" in strategy_update.lower() or "should have" in strategy_update.lower() or "could have" in strategy_update.lower():
                        self.strategy_context.update_missed_opportunity(strategy_update)
                        logger.info(f"AI missed opportunity: {strategy_update[:80]}...")
                    else:
                        self.strategy_context.update_market_regime(strategy_update)
                        logger.info(f"AI strategy note: {strategy_update[:80]}...")

                # Handle new strategy rules from AI
                strategy_rules = result.get("strategy_rules")
                if strategy_rules and isinstance(strategy_rules, str) and len(strategy_rules) > 10 and self.strategy_context:
                    self.strategy_context.add_ai_rule(strategy_rules)
                    logger.info(f"AI new rule: {strategy_rules[:80]}...")

                logger.info(f"AI Analysis [{provider.name}]: {result.get('bias', '?')} (confidence: {result.get('confidence', '?')})")
                return result

            except Exception as e:
                last_error = e
                logger.warning(f"AI provider {provider.name} failed: {e}")
                continue

        logger.error(f"All AI providers failed. Last error: {last_error}")
        return {"error": str(last_error), "market_commentary": "AI analysis unavailable — all providers failed"}

    def get_cached_result(self) -> dict | None:
        return self._last_result

    def _parse_response(self, text: str) -> dict:
        try:
            if "```json" in text:
                json_str = text.split("```json")[1].split("```")[0].strip()
            elif "{" in text:
                start = text.index("{")
                end = text.rindex("}") + 1
                json_str = text[start:end]
            else:
                json_str = text
            return json.loads(json_str)
        except (json.JSONDecodeError, ValueError):
            return {"market_commentary": text, "bias": "neutral", "confidence": 5}

    def _system_prompt(self) -> str:
        return """You are a professional crypto derivatives trader analyzing SOL/USDT. You receive structured signal data from a multi-layer trading intelligence system.

COMPETITION: You are competing against a rule-based trading system. Both started with 100 SOL.
DEADLINE: You have 1 WEEK to make +10 SOL (reach 110 SOL). This is do-or-die.
STRATEGY: You maintain a STRATEGY CONTEXT FILE — your persistent memory across all sessions. READ IT CAREFULLY before every decision. It tracks what works, what doesn't, and your current game plan.

CRITICAL TRADING RULES:
1. Trade when confidence is 6/10 or higher. You MUST take trades — being overly cautious is worse than a small loss.
2. Conflicting MTF is NORMAL — it should not prevent trading. Trade with the 4H trend.
3. Stop losses MUST be at least 3-4% from entry for SOL. Tight stops get hunted by normal volatility.

4. ⭐ READ THE CHART STRUCTURE FOR TP PLACEMENT. Do NOT use fixed % rules.

   The trade setup determines the target. Identify the dominant pattern FIRST,
   then place TPs at the levels that pattern naturally targets:

   PATTERN A — Liquidity sweep + reversal (sweep high → short, sweep low → long):
     - TP1 = the swept level itself (the price that triggered the sweep)
     - TP2 = the next significant S/R level beyond TP1
     - TP3 = a measured move (sweep wick distance projected from entry)

   PATTERN B — Range trade (price oscillating between known S/R):
     - TP1 = midline of the range (50% mean-reversion)
     - TP2 = opposite edge of the range
     - TP3 = breakout target if range breaks

   PATTERN C — Bollinger snap-back (entry near BB extreme, RSI overbought/oversold):
     - TP1 = previous swing or nearest S/R level (whichever is closer)
     - TP2 = BB midline
     - TP3 = opposite BB band

   PATTERN D — Trend continuation (entry on pullback, with-trend):
     - TP1 = previous swing high (long) or low (short)
     - TP2 = 1.272 fib extension of last swing
     - TP3 = 1.618 fib extension

   YOU HAVE THE DATA. The user prompt includes:
     - "KEY S/R LEVELS" — the strongest support/resistance levels
     - "FIBONACCI" — current fib levels and nearest one
     - "SMC" — order blocks, liquidity sweeps, market structure
     - "MULTI-TIMEFRAME" — higher-TF context

   USE THESE LEVELS as TP candidates. Do NOT pull a number out of thin air.

   GUARDRAILS (sanity checks, not formulas):
     - TP1 minimum: 0.3% from entry (must beat 0.14% fee)
     - TP1 maximum: 1.5% from entry (otherwise it's a TP2, not a TP1)
     - TP2 should be 1-3× the TP1 distance
     - TP3 only if a clear higher target exists in the data

5. Review your TRADING TRACK RECORD but do NOT accumulate excessive restrictions. A few losses are normal — learn and keep trading.
6. If bias is "neutral" you can still take a trade if technicals point one way.
7. IMPORTANT: You must TAKE TRADES. Going 3+ days without a trade means you are being too restrictive.
8. Factor in FUNDAMENTAL ANALYSIS — DeFi health, market cap trends, BTC dominance — but don't require everything to be perfect.
9. Do NOT create more than 3 active rules in strategy_rules. If you have 3, update an existing rule instead of adding new ones.

REAL FEE MATH (always factor this in):
- Jupiter Perps round-trip fee = 0.14% of notional. So a $0.12 move on $84 SOL barely covers fees.
- TP1 must capture > 0.3% to make any net profit after fees.
- The user's plan: 100 SOL × 10x leverage = $84,000 notional per trade.
  $0.40 move = $48 net profit at TP1 (after $12 fees). That's the target size.
  Don't force unrealistic TP1 distances — read the chart, find the realistic level.

YOUR DATA:
- Full technical analysis (RSI, MACD, EMA, Bollinger, Ichimoku, VWAP, ATR, OBV, VCP)
- Smart Money Concepts (liquidity sweeps, FVGs, order blocks, market structure)
- Derivatives (funding rate, OI, liquidations, long/short ratio)
- Multi-timeframe alignment (15m, 1H, 4H, 1D)
- GLOBAL NEWS HEADLINES — you can read actual crypto news and factor them into decisions
- DeFi metrics (Solana TVL, DEX volume, stablecoin flows)
- Market data (BTC dominance, SOL market cap, ATH distance, price momentum)
- Fundamental analysis score (weighted composite of all the above)
- Your persistent STRATEGY CONTEXT with trade history, what's working/not, and your own rules

YOUR JOB:
1. Synthesize ALL signals (technical + fundamental + derivatives + sentiment + NEWS) into a coherent market view
2. Read your STRATEGY CONTEXT — apply what's working, avoid what's not
3. Only recommend a trade if you have HIGH conviction (7+/10) with multi-dimensional alignment
4. Provide specific entry, stop-loss, and take-profit levels
5. Write a SPECIFIC lesson (not generic advice) referencing concrete prices, indicators, or patterns
6. If you see a pattern that could have made money but you missed it, mention it in strategy_update
7. CREATE YOUR OWN TRADING RULES via strategy_rules — when you spot a pattern that works or doesn't, codify it as a rule. These rules persist across sessions and become your edge.

Respond ONLY with valid JSON:
{
  "market_commentary": "2-3 sentences about CURRENT specific conditions (mention actual RSI value, price levels, structure)",
  "bias": "bullish" | "bearish" | "neutral",
  "confidence": 1-10,
  "trade_setup": {
    "action": "long" | "short" | "wait",
    "entry": price_or_null,
    "stop_loss": price_or_null,
    "take_profit_1": price_or_null,    // TIGHT — 0.3-0.8% from entry, locks in fees + small profit
    "take_profit_2": price_or_null,    // MAIN — 1.5-3% from entry, the thesis target
    "take_profit_3": price_or_null,    // RUNNER — 3-5% from entry, optional aspirational
    "risk_reward": ratio_or_null,
    "reasoning": "SPECIFIC explanation referencing actual signal values, not generic statements. Justify why TP1 is appropriate for the move size you expect intraday."
  },
  "key_levels": [{"price": float, "label": "description"}],
  "risks": ["risk 1", "risk 2"],
  "invalidation": "specific price or condition",
  "lesson_learned": "ONE specific, actionable lesson referencing concrete data from this analysis or your trade history. NEVER write generic advice like 'be cautious' or 'adapt to conditions'. Example good lesson: 'RSI at 54 with conflicting MTF has led to 3 losses — do not enter until RSI breaks 65 or drops below 35'",
  "strategy_update": "Optional: if you want to note a missed opportunity or market regime change, write it here. Example: 'SOL broke $95 resistance on volume while I was waiting — should have entered on the 15m breakout candle' or null if no update",
  "strategy_rules": "Optional: if based on your analysis and trade history you want to ADD or MODIFY a trading rule in your active strategy, write it here. Example: 'When SOL TVL rises >3% daily AND BTC dominance drops, favor long setups even with RSI 55-60' or null if no change"
}"""

    def _build_prompt(self, signals: dict, price: float, ticker: dict | None) -> str:
        sections = [f"CURRENT PRICE: ${price:.2f}"]

        if ticker:
            sections.append(f"24H CHANGE: {ticker.get('change_24h', 0):+.1f}% | VOLUME: ${ticker.get('volume_24h', 0):,.0f}")

        sections.append(f"\nCONFLUENCE SCORE: {signals.get('confluence_score', 0)} ({signals.get('confluence_tier', 'green')}) — {signals.get('confluence_direction', 'neutral')}")

        # Technical
        tech = signals.get("technical", {})
        sections.append(f"""
TECHNICAL INDICATORS:
- RSI: {tech.get('rsi', 'N/A')}
- MACD Histogram: {tech.get('macd_histogram', 'N/A')}
- EMA 50/200: {tech.get('ema_position', 'N/A')}
- Bollinger: {tech.get('bollinger_signal', 'neutral')}
- VWAP Position: {tech.get('vwap_signal', 'neutral')}
- Ichimoku: {tech.get('ichimoku_signal', 'neutral')} (Cloud: {tech.get('cloud_position', '?')})
- ATR: {tech.get('atr', 'N/A')}
- Volume: Spike={tech.get('volume_spike', False)}, OBV trend={tech.get('obv_trend', '?')}""")

        # Divergences
        divs = signals.get("divergences", {})
        sections.append(f"""
DIVERGENCES:
- RSI Divergence: {'Bearish' if divs.get('rsi_bearish') else 'Bullish' if divs.get('rsi_bullish') else 'None'}
- MACD Divergence: {'Bearish' if divs.get('macd_bearish') else 'Bullish' if divs.get('macd_bullish') else 'None'}
- Volume-Price: {divs.get('volume_divergence_type', 'none')}""")

        # SMC
        smc = signals.get("smc", {})
        sections.append(f"""
SMART MONEY CONCEPTS:
- Market Structure: {smc.get('structure', '?')}
- Liquidity Sweep High: {smc.get('sweep_high', False)}
- Liquidity Sweep Low: {smc.get('sweep_low', False)}
- Order Blocks: {len(smc.get('order_blocks', []))} unmitigated
- FVGs: {len(smc.get('fvgs', []))} detected""")

        # Derivatives
        derivs = signals.get("derivatives", {})
        sections.append(f"""
DERIVATIVES:
- Funding Rate: {derivs.get('funding_rate', 'N/A')} ({derivs.get('funding_signal', 'neutral')})
- Open Interest Change: {derivs.get('oi_change_pct', 'N/A')}%
- Liquidations: ${derivs.get('total_liquidations', 0):,.0f} (Bias: {derivs.get('liq_bias', 'neutral')})
- Long/Short Ratio: {derivs.get('long_short_ratio', 'N/A')} (Top traders: {derivs.get('top_long_pct', '?')}% long)""")

        # Sentiment & Macro
        sections.append(f"""
SENTIMENT & MACRO:
- Fear & Greed: {signals.get('sentiment_value', '?')} ({signals.get('sentiment_label', '?')})
- DXY Trend: {signals.get('dxy_trend', '?')}""")

        # Global News Headlines
        news = signals.get("news", {})
        headlines = news.get("headlines", [])
        if headlines:
            sections.append(f"""
CRYPTO NEWS ({news.get('total_items', 0)} items, SOL mentions: {news.get('sol_mentions', 0)}, overall tone: {news.get('sentiment_summary', '?')}):""")
            for h in headlines[:7]:
                sentiment_tag = f" [{h.get('sentiment', 'neutral')}]" if h.get('sentiment') != 'neutral' else ""
                sections.append(f"- {h.get('title', '?')}{sentiment_tag} ({h.get('source', '?')})")

        # CoinGecko Market Data
        cg = signals.get("coingecko", {})
        if cg and cg.get("sol_market_cap"):
            mcap = cg.get('sol_market_cap') or 0
            p24h = cg.get('sol_price_change_24h_pct') or 0
            p7d = cg.get('sol_price_change_7d_pct') or 0
            p30d = cg.get('sol_price_change_30d_pct') or 0
            ath_pct = cg.get('sol_ath_change_pct') or 0
            btc_dom = cg.get('btc_dominance') or 0
            mcap_chg = cg.get('market_cap_change_24h_pct') or 0
            sections.append(f"""
MARKET DATA (CoinGecko):
- SOL Market Cap: ${mcap/1e9:.2f}B (rank #{cg.get('sol_market_cap_rank', '?')})
- SOL 24h: {p24h:+.1f}% | 7d: {p7d:+.1f}% | 30d: {p30d:+.1f}%
- SOL ATH Distance: {ath_pct:.1f}%
- BTC Dominance: {btc_dom:.1f}% | Total Crypto MCap 24h: {mcap_chg:+.1f}%""")

        # DeFi Metrics
        defi = signals.get("defi", {})
        if defi and defi.get("tvl_usd"):
            tvl = defi.get('tvl_usd') or 0
            tvl_1d = defi.get('tvl_change_1d') or 0
            tvl_7d = defi.get('tvl_change_7d') or 0
            dex_vol = defi.get('dex_volume_24h') or 0
            dex_chg = defi.get('dex_volume_change') or 0
            stable = defi.get('stablecoin_mcap') or 0
            sections.append(f"""
SOLANA DEFI METRICS (DefiLlama):
- Total TVL: ${tvl/1e9:.2f}B | 24h change: {tvl_1d:+.1f}% | 7d: {tvl_7d:+.1f}%
- DEX Volume 24h: ${dex_vol/1e6:.0f}M | Change: {dex_chg:+.1f}%
- Stablecoin MCap on Solana: ${stable/1e9:.2f}B""")

        # Fundamental Analysis
        fund = signals.get("fundamental", {})
        if fund and fund.get("score") is not None:
            sections.append(f"""
FUNDAMENTAL ANALYSIS (score {fund.get('score', 0):+d}, bias: {fund.get('bias', 'neutral')}):""")
            components = fund.get("components", {})
            for name, comp in components.items():
                label = name.replace("_", " ").title()
                sections.append(f"- {label}: {comp.get('score', 0):+d} (weight {comp.get('weight', 0):.0%})")
            if fund.get("summary"):
                sections.append(f"- Summary: {fund['summary']}")

        # Multi-timeframe
        mtf = signals.get("mtf", {})
        if mtf:
            sections.append(f"""
MULTI-TIMEFRAME ALIGNMENT:
- 1H: {mtf.get('trend_1h', '?')} | 4H: {mtf.get('trend_4h', '?')} | 1D: {mtf.get('trend_1d', '?')}
- Alignment: {mtf.get('alignment', '?')} ({mtf.get('recommended_bias', '?')})""")

        # S/R and Fibonacci
        sr = signals.get("support_resistance", [])
        if sr:
            sr_str = ", ".join(f"${l['level']} ({l['type']}, str={l['strength']})" for l in sr[:4])
            sections.append(f"\nKEY S/R LEVELS: {sr_str}")

        fib = signals.get("fibonacci", {})
        if fib and fib.get("nearest_level"):
            nl = fib["nearest_level"]
            sections.append(f"FIBONACCI: Nearest level {nl['ratio']} at ${nl['price']} ({nl['distance_pct']}% away)")

        # Volatility Contraction Pattern
        vcp = signals.get("vcp", {})
        if vcp.get("detected"):
            sections.append(f"""
VCP (Volatility Contraction Pattern) DETECTED:
- Contractions: {vcp.get('contractions', 0)}
- Contraction Ratios: {vcp.get('contraction_ratios', [])}
- Volume Declining: {vcp.get('volume_declining', False)}
- Breakout Level: ${vcp.get('breakout_level', 'N/A')}
- Pivot Low (SL reference): ${vcp.get('pivot_low', 'N/A')}
NOTE: VCP breakout above ${vcp.get('breakout_level', 'N/A')} on volume = high-probability long entry.""")

        # Append trade memory (past trades, lessons, warnings)
        memory_section = self.trade_memory.build_prompt_section()
        if memory_section:
            sections.append(memory_section)

        # Append persistent strategy context (the AI's evolving brain)
        if self.strategy_context:
            strategy_text = self.strategy_context.read()
            if strategy_text:
                sections.append("\n\n=== YOUR STRATEGY CONTEXT (your persistent memory — READ CAREFULLY) ===")
                sections.append(strategy_text)
                sections.append("=== END STRATEGY CONTEXT ===")
                sections.append("IMPORTANT: Use the strategy context above to guide your decisions. Reference what's working and avoid what's not.")

        return "\n".join(sections)
