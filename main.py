#!/usr/bin/env python3
"""
SOL Trading Alert Bot — Main Orchestrator

Collects data from multiple sources, computes confluence scores,
runs AI analysis, sends alerts via Telegram, and serves a web dashboard.
"""

import asyncio
import logging
import os
import signal
import sys
import time
from datetime import datetime

import uvicorn

from src.config import (
    CONFIG, TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID, COINGLASS_API_KEY, FRED_API_KEY,
    ANTHROPIC_API_KEY, GROQ_API_KEY, OPENAI_API_KEY, GOOGLE_API_KEY,
    AZURE_OPENAI_API_KEY, AZURE_OPENAI_ENDPOINT, AZURE_OPENAI_DEPLOYMENT, AZURE_OPENAI_API_VERSION,
    BINANCE_FUTURES_API_KEY, BINANCE_FUTURES_API_SECRET,
)
from src.database import init_db
from src.collectors.exchange import ExchangeCollector
from src.collectors.funding import FundingCollector
from src.collectors.open_interest import OpenInterestCollector
from src.collectors.liquidations import LiquidationsCollector
from src.collectors.sentiment import SentimentCollector
from src.collectors.macro import MacroCollector
from src.collectors.long_short import LongShortCollector
from src.collectors.defi_llama import DefiLlamaCollector
from src.collectors.coingecko import CoinGeckoCollector
from src.collectors.crypto_news import CryptoNewsCollector
from src.analysis.technical import (
    compute_indicators, detect_rsi_divergence, detect_macd_divergence,
    check_bollinger_signal, check_ema_crossover, check_vwap_signal,
    detect_volume_anomaly, check_ichimoku_signal,
    detect_support_resistance, compute_fibonacci_levels, check_sr_proximity,
    detect_vcp,
)
from src.analysis.derivatives import analyze_funding_rate, analyze_open_interest, analyze_liquidations, analyze_long_short_ratio
from src.analysis.smc import detect_liquidity_sweep, detect_fair_value_gaps, detect_market_structure, detect_order_blocks
from src.analysis.confluence import compute_confluence
from src.analysis.fundamental import analyze_fundamentals
from src.analysis.mtf import analyze_multi_timeframe
from src.analysis.ai_analyst import AIAnalyst
from src.sr_detector import detect_sr as detect_sr_v2, to_dashboard_levels
from src.alerts.telegram import TelegramAlert
from src.alerts.manager import AlertManager
from src.paper_trading import PaperTrader
from src.ai_paper_trading import AIPaperTrader
from src.ai_strategy_context import AIStrategyContext
from src.scoreboard import build_scoreboard, format_scoreboard_telegram
from src.strategies import StrategyEvaluator, format_strategy_telegram
from src.strategies_mean_reversion_local import (
    StrategyEvaluator as MRStrategyEvaluator,
    MeanReversionTrader,
    format_strategy_telegram as format_mr_telegram,
)
from src.futures_executor import FuturesExecutor
from src.solana.realtime_spike_strategy import RealtimeSpikeStrategy
from src.dashboard.app import app as dashboard_app, update_state, update_spike_state

# Logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    handlers=[logging.StreamHandler(sys.stdout)],
)
logger = logging.getLogger("main")


class TradingBot:
    def __init__(self):
        self.config = CONFIG
        self.running = False

        # Collectors
        symbol = self.config.get("token", "SOL")
        pair = self.config.get("pair", "SOL/USDT")
        self.exchange = ExchangeCollector(pair)
        self.funding = FundingCollector(symbol, COINGLASS_API_KEY)
        self.oi = OpenInterestCollector(symbol, COINGLASS_API_KEY)
        self.liquidations = LiquidationsCollector(symbol, COINGLASS_API_KEY)
        self.sentiment = SentimentCollector()
        self.macro = MacroCollector(FRED_API_KEY)
        self.long_short = LongShortCollector(symbol)
        self.defi_llama = DefiLlamaCollector()
        self.coingecko = CoinGeckoCollector()
        self.crypto_news = CryptoNewsCollector()

        # AI Strategy Context (persistent strategy file)
        self.ai_strategy_context = AIStrategyContext()

        # AI Analyst (multi-provider: Groq → Azure OpenAI → Google → Anthropic)
        ai_config = self.config.get("ai", {})
        self.ai_analyst = AIAnalyst(
            api_key=ANTHROPIC_API_KEY,
            min_interval_seconds=ai_config.get("min_interval_seconds", 900),
            groq_key=GROQ_API_KEY,
            openai_key=OPENAI_API_KEY,
            google_key=GOOGLE_API_KEY,
            azure_openai_key=AZURE_OPENAI_API_KEY,
            azure_openai_endpoint=AZURE_OPENAI_ENDPOINT,
            azure_openai_deployment=AZURE_OPENAI_DEPLOYMENT,
            azure_openai_api_version=AZURE_OPENAI_API_VERSION,
            strategy_context=self.ai_strategy_context,
        )

        # Paper Trading — Rule-Based vs AI competition
        paper_config = self.config.get("paper_trading", {})
        self.paper_trader = PaperTrader(
            initial_balance_sol=paper_config.get("initial_balance_sol", 100.0),
        )
        self.ai_paper_trader = AIPaperTrader(
            initial_balance_sol=paper_config.get("initial_balance_sol", 100.0),
            trade_memory=self.ai_analyst.trade_memory,
            strategy_context=self.ai_strategy_context,
        )

        # Alerts
        telegram = TelegramAlert(TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID)
        self.alert_manager = AlertManager(telegram, self.config)

        # Backtested strategy evaluator
        self.strategy_evaluator = StrategyEvaluator()

        # Mean-reversion paper trader (runs backtested strategies live)
        self.mr_evaluator = MRStrategyEvaluator()
        self.mr_trader = MeanReversionTrader(
            initial_balance_sol=paper_config.get("initial_balance_sol", 100.0),
        )

        # Real-time spike swap strategy
        spike_config = self.config.get("spike_swap", {
            "drop_from_high_pct": 0.3,
            "target_drop_usd": 0.50,
            "sell_pct": 1.0,
            "max_hold_seconds": 3600,
            "stop_loss_usd": 1.0,
            "cooldown_seconds": 120,
            "min_range_usd": 0.30,
            "high_reset_seconds": 180,
        })
        self.spike = RealtimeSpikeStrategy(config=spike_config)
        self._spike_sol_balance = 100.0
        self._spike_usdc_balance = 0.0

        # Futures executor (real money when enabled)
        futures_config = self.config.get("futures", {})
        self.futures = None
        if BINANCE_FUTURES_API_KEY and BINANCE_FUTURES_API_SECRET:
            self.futures = FuturesExecutor(
                config=futures_config,
                api_key=BINANCE_FUTURES_API_KEY,
                api_secret=BINANCE_FUTURES_API_SECRET,
            )
            try:
                self.futures.connect()
                bal = self.futures.get_balance()
                logger.info(f"Futures balance: ${bal['total']:.2f} USDT (free: ${bal['free']:.2f})")
            except Exception as e:
                logger.warning(f"Futures connection failed: {e} — running without futures")
                self.futures = None
        else:
            logger.info("Futures disabled — no BINANCE_FUTURES_API_KEY in .env")
        self._telegram = telegram

        # State
        self._previous_oi: float | None = None
        self._last_sentiment: dict = {}
        self._last_macro: dict = {}
        self._last_funding: dict = {}
        self._last_liquidations: dict = {}
        self._last_long_short: dict = {}
        self._last_mtf: dict = {}
        self._last_ohlcv_frames: dict = {}
        self._last_defi: dict = {}
        self._last_coingecko: dict = {}
        self._last_news: dict = {}
        self._last_fundamental: dict = {}

    async def run_cycle(self):
        """Run one full analysis cycle."""
        try:
            # Collect data in parallel
            tasks = {
                "mtf": self.exchange.fetch_multi_timeframe(),
                "ticker": self.exchange.fetch_ticker(),
                "btc_ticker": self.exchange.fetch_btc_ticker(),
                "funding": self.funding.safe_collect(),
                "oi": self.oi.safe_collect(),
                "liq": self.liquidations.safe_collect(),
                "ls": self.long_short.safe_collect(),
            }
            results = await asyncio.gather(*tasks.values(), return_exceptions=True)
            data = dict(zip(tasks.keys(), results))

            # Handle MTF frames
            mtf_frames = data["mtf"] if not isinstance(data["mtf"], Exception) else {}
            if isinstance(mtf_frames, Exception):
                logger.error(f"MTF collection failed: {mtf_frames}")
                mtf_frames = {}

            # Get the 15m frame as primary (for faster trading)
            df_primary = mtf_frames.get("15m")
            if df_primary is None or len(df_primary) < 10:
                # Fallback to 4H if 15m not available
                df_primary = mtf_frames.get("4h")
                if df_primary is None or len(df_primary) < 10:
                    logger.warning("No 15m or 4H OHLCV data available")
                    return

            self._last_ohlcv_frames = mtf_frames

            ticker = data["ticker"] if not isinstance(data["ticker"], Exception) else None
            btc_ticker = data["btc_ticker"] if not isinstance(data["btc_ticker"], Exception) else None
            funding_data = data["funding"] if not isinstance(data["funding"], Exception) else None
            oi_data = data["oi"] if not isinstance(data["oi"], Exception) else None
            liq_data = data["liq"] if not isinstance(data["liq"], Exception) else None
            ls_data = data["ls"] if not isinstance(data["ls"], Exception) else None

            # Technical analysis on primary frame (15m)
            df = compute_indicators(df_primary, self.config)
            divergence = detect_rsi_divergence(df, self.config.get("technical", {}).get("divergence_lookback", 10))
            macd_div = detect_macd_divergence(df)
            bollinger = check_bollinger_signal(df)
            ema_cross = check_ema_crossover(df)
            vwap = check_vwap_signal(df)
            volume = detect_volume_anomaly(df)
            ichimoku = check_ichimoku_signal(df)
            # Multi-timeframe S/R via dedicated detector (15m/1h/4h/1d)
            sr_levels_by_tf: dict[str, list[dict]] = {}
            for _tf, _frame in (mtf_frames or {}).items():
                if _tf in ("15m", "1h", "4h", "1d") and _frame is not None and len(_frame) > 50:
                    try:
                        _zones = detect_sr_v2(_frame, _tf)
                        sr_levels_by_tf[_tf] = to_dashboard_levels(_zones, top_n=8)
                    except Exception as _e:
                        logger.warning(f"  sr_detector {_tf} failed: {_e}")
            # 15m levels feed paper trader & legacy single-list consumers
            sr_levels = sr_levels_by_tf.get("15m") or detect_support_resistance(df, config=self.config)
            fibonacci = compute_fibonacci_levels(df, self.config.get("technical", {}).get("fib_lookback", 100))
            sr_prox = check_sr_proximity(df, sr_levels)
            vcp = detect_vcp(df)

            # SMC analysis
            smc = detect_liquidity_sweep(df)
            fvgs = detect_fair_value_gaps(df)
            structure = detect_market_structure(df)
            order_blocks = detect_order_blocks(df)

            # Multi-timeframe analysis
            mtf_result = analyze_multi_timeframe(mtf_frames, self.config)
            self._last_mtf = mtf_result

            # Derivatives analysis
            funding_result = {}
            if funding_data:
                funding_result = analyze_funding_rate(funding_data, self.config)
                self._last_funding = funding_result

            oi_result = {}
            if oi_data:
                oi_result = analyze_open_interest(oi_data, self._previous_oi, self.config)
                self._previous_oi = oi_data.get("total_oi_usd")

            liq_result = {}
            if liq_data:
                current_oi_usd = oi_data.get("total_oi_usd", 0) if oi_data else 0
                liq_result = analyze_liquidations(liq_data, oi_usd=current_oi_usd)
                self._last_liquidations = liq_result

            ls_result = {}
            if ls_data:
                ls_result = analyze_long_short_ratio(ls_data, self.config)
                self._last_long_short = ls_result

            # Fundamental analysis (uses slow-collected data)
            fundamental_result = analyze_fundamentals(
                defi_data=self._last_defi,
                coingecko_data=self._last_coingecko,
                news_data=self._last_news,
                sentiment_data=self._last_sentiment,
                funding_data=funding_result,
                oi_data=oi_result,
                ls_data=ls_result,
            )
            self._last_fundamental = fundamental_result

            # Compute rapid price change from recent candles
            price_change = {}
            if len(df_primary) >= 3:
                recent_close = float(df_primary["close"].iloc[-1])
                older_close = float(df_primary["close"].iloc[-3])  # ~45 min ago on 15m
                if older_close > 0:
                    price_change = {"pct_change_4h": ((recent_close - older_close) / older_close) * 100}

            # Confluence scoring
            confluence = compute_confluence(
                technical={"bollinger": bollinger, "ema_cross": ema_cross, "structure": structure},
                divergence=divergence,
                funding=funding_result,
                oi=oi_result,
                liquidations=liq_result,
                sentiment=self._last_sentiment,
                macro=self._last_macro,
                smc=smc,
                config=self.config,
                macd_divergence=macd_div,
                vwap=vwap,
                volume=volume,
                ichimoku=ichimoku,
                sr_proximity=sr_prox,
                order_blocks=order_blocks,
                long_short=ls_result,
                mtf=mtf_result,
                price_change=price_change,
            )

            # AI Analysis (rate-limited)
            ai_result = self.ai_analyst.get_cached_result()
            if self.ai_analyst.should_analyze(confluence.total_score):
                ai_signals = self._build_ai_signals(
                    df, divergence, macd_div, vwap, volume, ichimoku,
                    smc, structure, fvgs, order_blocks,
                    funding_result, oi_result, liq_result, ls_result,
                    sr_levels, fibonacci, mtf_result, confluence,
                    vcp=vcp, fundamental=fundamental_result,
                    news=self._last_news, coingecko=self._last_coingecko,
                    defi=self._last_defi,
                )
                price = float(df["close"].iloc[-1])
                ai_result = await self.ai_analyst.analyze(ai_signals, price, ticker)

            # Paper Trading — Rule-Based
            current_price = float(df["close"].iloc[-1])
            current_atr = float(df["atr"].iloc[-1]) if "atr" in df.columns and not pd.isna(df["atr"].iloc[-1]) else None
            active_signal_names = [s.name for s in confluence.active_signals]
            self.paper_trader.process(
                price=current_price,
                direction=confluence.direction,
                tier=confluence.tier,
                confidence_pct=confluence.confidence_pct,
                confluence_score=confluence.total_score,
                active_signals=active_signal_names,
                atr=current_atr,
                sr_levels=sr_levels,  # NEW: structural TP placement
            )
            paper_stats = self.paper_trader.get_stats(current_price)

            # Paper Trading — AI-Driven
            self.ai_paper_trader.process(price=current_price, ai_analysis=ai_result)
            ai_paper_stats = self.ai_paper_trader.get_stats(current_price)

            # Scoreboard: Rule-Based vs AI
            scoreboard = build_scoreboard(paper_stats, ai_paper_stats, current_price)

            # Update dashboard state
            update_state(
                confluence_result=confluence,
                ticker=ticker if isinstance(ticker, dict) else None,
                btc_ticker=btc_ticker if isinstance(btc_ticker, dict) else None,
                last_update=datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S UTC"),
                ohlcv_frames=mtf_frames,
                sr_levels=sr_levels,
                sr_levels_by_tf=sr_levels_by_tf,
                fibonacci=fibonacci,
                order_blocks=order_blocks,
                mtf=mtf_result,
                ai_analysis=ai_result,
                config=self.config,
                paper_stats=paper_stats,
                ai_paper_stats=ai_paper_stats,
                scoreboard=scoreboard,
                fundamental=fundamental_result,
            )

            # Log status
            last_close = df["close"].iloc[-1]
            last_rsi = df["rsi"].iloc[-1] if "rsi" in df.columns else 0
            active_count = len(confluence.active_signals)
            logger.info(
                f"SOL ${last_close:.2f} | RSI {last_rsi:.1f} | "
                f"Confluence: {confluence.total_score} ({confluence.tier}) {confluence.direction} | "
                f"Signals: {active_count} active | "
                f"MTF: {mtf_result.get('alignment', '?')} | "
                f"Structure: {structure.get('structure', '?')} | "
                f"Fundamental: {fundamental_result.get('score', 0):+d} ({fundamental_result.get('bias', '?')})"
            )

            # Log scoreboard
            leader = scoreboard["leader"]
            margin = scoreboard["lead_margin_pct"]
            leader_str = "TIED" if leader == "tied" else f"{'Rules' if leader == 'rules' else 'AI'} +{margin:.1f}%"
            logger.info(
                f"📊 Scoreboard: Rules {paper_stats['total_return_pct']:+.2f}% ({paper_stats['total_trades']} trades) | "
                f"AI {ai_paper_stats['total_return_pct']:+.2f}% ({ai_paper_stats['total_trades']} trades) | "
                f"Leader: {leader_str}"
            )

            # Process alerts (include scoreboard in Telegram messages)
            scoreboard_msg = format_scoreboard_telegram(scoreboard)
            await self.alert_manager.process(
                confluence,
                ticker if isinstance(ticker, dict) else None,
                ai_result,
                scoreboard_msg=scoreboard_msg,
            )

            # Evaluate backtested strategies and send targeted alerts
            strategy_signals = self.strategy_evaluator.evaluate(mtf_frames, self.config)
            for sig in strategy_signals:
                msg = format_strategy_telegram(sig)
                sent = await self._telegram.send(msg)
                if sent:
                    self.strategy_evaluator.mark_alerted(sig.name)
                    logger.info(f"📊 Strategy alert: {sig.name.upper()} {sig.side} @ ${sig.price:.2f}")
                else:
                    logger.info(f"📊 Strategy signal: {sig.name.upper()} {sig.side} @ ${sig.price:.2f} | "
                               f"SL: ${sig.stop_loss:.2f} | TP: ${sig.take_profit:.2f} | R:R: {sig.risk_reward:.1f}")

            # Mean-Reversion paper trading (backtested strategies running live)
            mr_signals = self.mr_evaluator.evaluate(mtf_frames, self.config)
            if mr_signals:
                self.mr_trader.process_signals(mr_signals, current_price)
                for sig in mr_signals:
                    msg = format_mr_telegram(sig)
                    await self._telegram.send(msg)
                    self.mr_evaluator.mark_alerted(sig.name)
                    logger.info(f"MR TRADE: {sig.name.upper()} {sig.side} @ ${sig.price:.2f}")

                    # Execute on futures if enabled
                    if self.futures and not self.futures.position:
                        bal = self.futures.get_balance()
                        futures_cfg = self.config.get("futures", {})
                        min_bal = futures_cfg.get("min_balance_usdt", 50)
                        if bal["free"] >= min_bal:
                            pos_pct = futures_cfg.get("max_position_pct", 40) / 100
                            size_usdt = bal["free"] * pos_pct
                            size_sol = round(size_usdt / current_price, 2)
                            self.futures.open_trade(
                                side=sig.side,
                                size_sol=size_sol,
                                stop_loss=sig.stop_loss,
                                take_profit=sig.take_profit,
                                strategy=sig.name,
                            )
            else:
                # Still check exits on open MR positions every cycle
                self.mr_trader.check_exits_only(current_price)

            # Sync futures position state (detect SL/TP hits on exchange)
            if self.futures:
                self.futures.check_and_sync()
                f_stats = self.futures.get_stats()
                if f_stats["total_trades"] > 0:
                    logger.info(
                        f"FUTURES: {f_stats['total_pnl_usdt']:+.2f} USDT | "
                        f"{f_stats['total_trades']} trades | WR: {f_stats['win_rate']:.0f}% | "
                        f"{f_stats['leverage']}x | Daily loss: ${f_stats['daily_loss']:.0f}/${f_stats['daily_limit']}"
                    )

            mr_stats = self.mr_trader.get_stats(current_price)
            if mr_stats["total_trades"] > 0:
                logger.info(
                    f"MR Stats: {mr_stats['total_return_pct']:+.2f}% | "
                    f"{mr_stats['total_trades']} trades | WR: {mr_stats['win_rate']:.0f}% | "
                    f"Open: {mr_stats['open_positions']}"
                )

        except Exception as e:
            logger.error(f"Cycle error: {e}", exc_info=True)

    def _build_ai_signals(self, df, divergence, macd_div, vwap, volume, ichimoku,
                          smc, structure, fvgs, order_blocks,
                          funding, oi, liq, ls,
                          sr_levels, fibonacci, mtf, confluence,
                          vcp=None, fundamental=None, news=None,
                          coingecko=None, defi=None):
        """Build the signal dict for AI analysis."""
        last = df.iloc[-1]
        return {
            "confluence_score": confluence.total_score,
            "confluence_tier": confluence.tier,
            "confluence_direction": confluence.direction,
            "technical": {
                "rsi": float(last["rsi"]) if not pd.isna(last.get("rsi")) else None,
                "macd_histogram": float(last["macd_histogram"]) if not pd.isna(last.get("macd_histogram")) else None,
                "ema_position": "above" if last.get("ema_fast", 0) > last.get("ema_slow", 0) else "below",
                "bollinger_signal": "overbought" if last["close"] >= last.get("bb_upper", float('inf')) else "oversold" if last["close"] <= last.get("bb_lower", 0) else "neutral",
                "vwap_signal": vwap.get("signal", "neutral"),
                "ichimoku_signal": ichimoku.get("signal", "neutral"),
                "cloud_position": ichimoku.get("cloud_position", "unknown"),
                "atr": float(last["atr"]) if not pd.isna(last.get("atr")) else None,
                "volume_spike": bool(last.get("volume_spike", False)),
                "obv_trend": volume.get("obv_trend", "neutral"),
            },
            "divergences": {
                "rsi_bearish": divergence.get("bearish", False),
                "rsi_bullish": divergence.get("bullish", False),
                "macd_bearish": macd_div.get("bearish", False),
                "macd_bullish": macd_div.get("bullish", False),
                "volume_divergence_type": volume.get("divergence_type", "none"),
            },
            "smc": {
                "structure": structure.get("structure", "unknown"),
                "sweep_high": smc.get("sweep_high", False),
                "sweep_low": smc.get("sweep_low", False),
                "order_blocks": order_blocks,
                "fvgs": fvgs[-5:] if fvgs else [],
            },
            "derivatives": {
                "funding_rate": funding.get("rate", 0),
                "funding_signal": funding.get("signal", "neutral"),
                "oi_change_pct": oi.get("change_pct", 0),
                "total_liquidations": liq.get("total_usd", 0),
                "liq_bias": liq.get("bias", "neutral"),
                "long_short_ratio": ls.get("top_long_pct", 50),
                "top_long_pct": ls.get("top_long_pct", 50),
            },
            "sentiment_value": self._last_sentiment.get("value", 50),
            "sentiment_label": self._last_sentiment.get("label", "Neutral"),
            "dxy_trend": self._last_macro.get("dxy", {}).get("trend", "unknown"),
            "support_resistance": sr_levels,
            "fibonacci": fibonacci,
            "mtf": mtf,
            "fundamental": fundamental or self._last_fundamental,
            "vcp": vcp or {},
            "news": news or {},
            "coingecko": coingecko or {},
            "defi": defi or {},
        }

    async def run_slow_collectors(self):
        """Run slower collectors (sentiment, macro) on their own schedule."""
        while self.running:
            try:
                sentiment_data = await self.sentiment.safe_collect()
                if sentiment_data:
                    self._last_sentiment = sentiment_data
                    logger.info(f"Sentiment: Fear & Greed = {sentiment_data.get('value', '?')} ({sentiment_data.get('label', '?')})")

                macro_data = await self.macro.safe_collect()
                if macro_data:
                    self._last_macro = macro_data
                    dxy = macro_data.get("dxy", {})
                    if dxy.get("current"):
                        logger.info(f"Macro: DXY = {dxy['current']:.2f} ({dxy.get('trend', '?')})")

                # Fundamental data collectors
                defi_data = await self.defi_llama.safe_collect()
                if defi_data:
                    self._last_defi = defi_data
                    tvl = defi_data.get("tvl_usd")
                    if tvl:
                        tvl_chg = defi_data.get('tvl_change_1d') or 0
                        logger.info(f"DeFi: SOL TVL ${tvl/1e9:.2f}B | 24h change: {tvl_chg:.1f}%")

                cg_data = await self.coingecko.safe_collect()
                if cg_data:
                    self._last_coingecko = cg_data
                    btc_dom = cg_data.get("btc_dominance")
                    if btc_dom:
                        logger.info(f"Market: BTC dom {btc_dom:.1f}% | SOL rank #{cg_data.get('sol_market_cap_rank', '?')}")

                news_data = await self.crypto_news.safe_collect()
                if news_data:
                    self._last_news = news_data
                    logger.info(f"News: {news_data.get('total_items', 0)} items | SOL mentions: {news_data.get('sol_mentions', 0)} | Tone: {news_data.get('sentiment_summary', '?')}")

            except Exception as e:
                logger.error(f"Slow collector error: {e}")

            await asyncio.sleep(self.config.get("intervals", {}).get("sentiment_seconds", 3600))

    async def run_main_loop(self):
        """Main collection loop."""
        interval = self.config.get("intervals", {}).get("price_seconds", 60)
        while self.running:
            await self.run_cycle()
            await asyncio.sleep(interval)

    async def start(self):
        """Start all bot tasks."""
        logger.info("=" * 60)
        logger.info("  SOL Trading Alert Bot v2.0 — Multi-Layer Intelligence")
        logger.info(f"  Pair: {self.config.get('pair', 'SOL/USDT')}")
        logger.info(f"  Telegram: {'Configured' if TELEGRAM_BOT_TOKEN else 'Console mode'}")
        logger.info(f"  AI Analysis: {'Enabled' if self.ai_analyst.is_configured else 'Disabled (no API key)'}")
        logger.info(f"  Timeframes: 15m / 1H / 4H / 1D (primary: 15m)")
        logger.info(f"  📊 Competition: Rule-Based (100 SOL) vs AI (100 SOL)")
        logger.info("=" * 60)

        init_db()
        self.running = True

        # Run initial slow collectors
        sentiment_data = await self.sentiment.safe_collect()
        if sentiment_data:
            self._last_sentiment = sentiment_data
            logger.info(f"Initial Sentiment: {sentiment_data.get('value', '?')} ({sentiment_data.get('label', '?')})")

        macro_data = await self.macro.safe_collect()
        if macro_data:
            self._last_macro = macro_data

        # Start tasks
        tasks = [
            asyncio.create_task(self.run_main_loop()),
            asyncio.create_task(self.run_slow_collectors()),
            asyncio.create_task(self.run_spike_loop()),
        ]

        await asyncio.gather(*tasks)

    async def run_spike_loop(self):
        """Real-time spike detection — polls every 5 seconds."""
        logger.info("SPIKE STRATEGY: Starting real-time monitoring (every 5s)")
        fee_pct = 0.15

        while self.running:
            try:
                price = await self.spike.fetch_price()
                if price is None:
                    await asyncio.sleep(5)
                    continue

                signal = self.spike.process_price(price, self._spike_sol_balance)

                # Log spike status every 30 seconds
                if int(time.time()) % 30 < 6:
                    high = self.spike._running_high
                    drop = high - price
                    drop_pct = drop / high * 100 if high > 0 else 0
                    pos_status = "WAITING TO BUY" if self.spike.position else "watching"
                    logger.info(
                        f"SPIKE: ${price:.2f} | High: ${high:.2f} | Drop: ${drop:.2f} ({drop_pct:.2f}%) | {pos_status}"
                    )

                if signal and signal["action"] == "sell" and not self.spike.position:
                    amount = signal["amount_sol"]
                    usdc = amount * price * (1 - fee_pct / 100)
                    self._spike_sol_balance -= amount
                    self._spike_usdc_balance += usdc
                    self.spike.record_sell(price, amount, usdc)
                    logger.info(
                        f"SPIKE SELL: {amount:.1f} SOL @ ${price:.2f} | "
                        f"Target: ${price - self.spike.target_drop_usd:.2f}"
                    )

                elif signal and signal["action"] == "buy" and self.spike.position:
                    usdc = self.spike.position.usdc_amount
                    sol_back = usdc / price * (1 - fee_pct / 100)
                    self._spike_usdc_balance -= usdc
                    self._spike_sol_balance += sol_back
                    self.spike.record_buy(price, sol_back, signal["reason"], signal["hold_seconds"])
                    logger.info(
                        f"SPIKE BUY: @ ${price:.2f} | {signal['reason']} | "
                        f"Balance: {self._spike_sol_balance:.1f} SOL"
                    )

                # Update dashboard state
                spike_stats = self.spike.get_stats()
                spike_stats["sol_balance"] = round(self._spike_sol_balance, 2)
                spike_stats["usdc_balance"] = round(self._spike_usdc_balance, 2)
                spike_stats["recent_trades"] = [
                    {
                        "sell": t.sell_price, "buy": t.buy_price,
                        "pnl_sol": t.pnl_sol, "pnl_usd": t.pnl_usd,
                        "hold": t.hold_seconds, "reason": t.exit_reason,
                        "time": t.exit_time[:16],
                    }
                    for t in self.spike.closed_trades[-10:]
                ]
                update_spike_state(spike_stats=spike_stats)

            except Exception as e:
                logger.error(f"Spike loop error: {e}")

            await asyncio.sleep(5)

    async def stop(self):
        """Gracefully stop the bot."""
        logger.info("Shutting down...")
        self.running = False
        await self.exchange.close()


# Need pandas import for _build_ai_signals
import pandas as pd


async def run_bot_and_dashboard():
    """Run the trading bot and dashboard concurrently."""
    bot = TradingBot()

    dash_config = CONFIG.get("dashboard", {})
    host = dash_config.get("host", "0.0.0.0")
    # Railway / Heroku / Fly inject PORT — honor it, fall back to config/8000.
    port = int(os.environ.get("PORT", dash_config.get("port", 8000)))

    config = uvicorn.Config(dashboard_app, host=host, port=port, log_level="warning")
    server = uvicorn.Server(config)

    loop = asyncio.get_event_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, lambda: asyncio.create_task(bot.stop()))

    logger.info(f"Dashboard: http://localhost:{port}")

    # User-strategy alerts worker — evaluates `live` Supabase strategies every
    # 60s and fires Telegram alerts. Folded into the same process so one
    # Railway service runs everything (system bots + dashboard + user alerts).
    from src.workers.alerts_worker import loop_forever as alerts_loop

    await asyncio.gather(
        bot.start(),
        server.serve(),
        alerts_loop(60),
    )


if __name__ == "__main__":
    asyncio.run(run_bot_and_dashboard())
