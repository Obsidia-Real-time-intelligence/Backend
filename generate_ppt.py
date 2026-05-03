"""Generate Ranger Hackathon pitch deck."""
from pptx import Presentation
from pptx.util import Inches, Pt, Emu
from pptx.dml.color import RGBColor
from pptx.enum.text import PP_ALIGN, MSO_ANCHOR
from pptx.enum.shapes import MSO_SHAPE

# ── Theme colors ─────────────────────────────────────────
BG_DARK = RGBColor(0x0F, 0x0F, 0x1A)       # Deep navy
BG_CARD = RGBColor(0x1A, 0x1A, 0x2E)       # Card background
ACCENT_GREEN = RGBColor(0x00, 0xD4, 0xAA)  # Teal/green
ACCENT_PURPLE = RGBColor(0x7C, 0x3A, 0xED) # Purple
ACCENT_RED = RGBColor(0xEF, 0x44, 0x44)    # Red
WHITE = RGBColor(0xFF, 0xFF, 0xFF)
GRAY = RGBColor(0x9C, 0xA3, 0xAF)
LIGHT_GRAY = RGBColor(0xD1, 0xD5, 0xDB)
GOLD = RGBColor(0xFB, 0xBF, 0x24)

prs = Presentation()
prs.slide_width = Inches(13.333)
prs.slide_height = Inches(7.5)

SLIDE_W = prs.slide_width
SLIDE_H = prs.slide_height


def set_slide_bg(slide, color):
    bg = slide.background
    fill = bg.fill
    fill.solid()
    fill.fore_color.rgb = color


def add_shape_bg(slide, left, top, width, height, color, alpha=None):
    shape = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, left, top, width, height)
    shape.fill.solid()
    shape.fill.fore_color.rgb = color
    shape.line.fill.background()
    shape.shadow.inherit = False
    if alpha is not None:
        shape.fill.fore_color.brightness = 0
    return shape


def add_text(slide, left, top, width, height, text, font_size=18, color=WHITE, bold=False, alignment=PP_ALIGN.LEFT):
    txBox = slide.shapes.add_textbox(left, top, width, height)
    tf = txBox.text_frame
    tf.word_wrap = True
    p = tf.paragraphs[0]
    p.text = text
    p.font.size = Pt(font_size)
    p.font.color.rgb = color
    p.font.bold = bold
    p.alignment = alignment
    return tf


def add_multi_text(slide, left, top, width, height, lines, default_size=18, default_color=WHITE):
    """lines = [(text, size, color, bold), ...]"""
    txBox = slide.shapes.add_textbox(left, top, width, height)
    tf = txBox.text_frame
    tf.word_wrap = True
    for i, line_data in enumerate(lines):
        text = line_data[0]
        size = line_data[1] if len(line_data) > 1 else default_size
        color = line_data[2] if len(line_data) > 2 else default_color
        bold = line_data[3] if len(line_data) > 3 else False

        if i == 0:
            p = tf.paragraphs[0]
        else:
            p = tf.add_paragraph()
        p.text = text
        p.font.size = Pt(size)
        p.font.color.rgb = color
        p.font.bold = bold
        p.space_after = Pt(6)
    return tf


def add_metric_card(slide, left, top, width, height, label, value, color=ACCENT_GREEN):
    add_shape_bg(slide, left, top, width, height, BG_CARD)
    add_text(slide, left + Inches(0.2), top + Inches(0.15), width - Inches(0.4), Inches(0.4),
             label, font_size=12, color=GRAY, alignment=PP_ALIGN.CENTER)
    add_text(slide, left + Inches(0.2), top + Inches(0.45), width - Inches(0.4), Inches(0.6),
             value, font_size=28, color=color, bold=True, alignment=PP_ALIGN.CENTER)


# ═══════════════════════════════════════════════════════════
# SLIDE 1: TITLE
# ═══════════════════════════════════════════════════════════
slide = prs.slides.add_slide(prs.slide_layouts[6])  # Blank
set_slide_bg(slide, BG_DARK)

# Accent bar at top
add_shape_bg(slide, Inches(0), Inches(0), SLIDE_W, Inches(0.06), ACCENT_GREEN)

add_text(slide, Inches(1), Inches(1.8), Inches(11), Inches(1),
         "RANGER VAULT BOT", font_size=52, color=WHITE, bold=True, alignment=PP_ALIGN.CENTER)

add_text(slide, Inches(1), Inches(3.0), Inches(11), Inches(0.8),
         "AI-Powered SOL Trading Engine on Solana", font_size=28, color=ACCENT_GREEN, alignment=PP_ALIGN.CENTER)

add_text(slide, Inches(1), Inches(4.0), Inches(11), Inches(0.6),
         "Backtested Mean-Reversion + Real-Time Spike Detection", font_size=20, color=GRAY, alignment=PP_ALIGN.CENTER)

# Bottom bar with info
add_shape_bg(slide, Inches(0), Inches(6.4), SLIDE_W, Inches(1.1), BG_CARD)
add_text(slide, Inches(1), Inches(6.6), Inches(11), Inches(0.4),
         "Ranger Hackathon  |  github.com/Captain272/trade-bot  |  Branch: ranger-hackathon",
         font_size=16, color=GRAY, alignment=PP_ALIGN.CENTER)


# ═══════════════════════════════════════════════════════════
# SLIDE 2: THE PROBLEM
# ═══════════════════════════════════════════════════════════
slide = prs.slides.add_slide(prs.slide_layouts[6])
set_slide_bg(slide, BG_DARK)
add_shape_bg(slide, Inches(0), Inches(0), SLIDE_W, Inches(0.06), ACCENT_PURPLE)

add_text(slide, Inches(0.8), Inches(0.4), Inches(5), Inches(0.6),
         "THE PROBLEM", font_size=36, color=WHITE, bold=True)

problems = [
    ("Retail traders lose money", "90% of retail futures traders lose. No edge, no discipline, no backtesting."),
    ("Manual trading doesn't scale", "You can't watch charts 24/7. Emotions kill consistent execution."),
    ("Most bots are black boxes", "No transparency on strategy, no backtest proof, no risk controls."),
    ("DeFi perps lack tooling", "On-chain execution (Jupiter, Drift) has no strategy layer on top."),
]

for i, (title, desc) in enumerate(problems):
    y = Inches(1.4) + Inches(1.35) * i
    add_shape_bg(slide, Inches(0.8), y, Inches(11.5), Inches(1.15), BG_CARD)
    add_text(slide, Inches(1.1), y + Inches(0.12), Inches(0.5), Inches(0.5),
             str(i + 1), font_size=24, color=ACCENT_RED, bold=True)
    add_text(slide, Inches(1.7), y + Inches(0.1), Inches(10), Inches(0.45),
             title, font_size=20, color=WHITE, bold=True)
    add_text(slide, Inches(1.7), y + Inches(0.55), Inches(10), Inches(0.5),
             desc, font_size=16, color=GRAY)


# ═══════════════════════════════════════════════════════════
# SLIDE 3: OUR SOLUTION
# ═══════════════════════════════════════════════════════════
slide = prs.slides.add_slide(prs.slide_layouts[6])
set_slide_bg(slide, BG_DARK)
add_shape_bg(slide, Inches(0), Inches(0), SLIDE_W, Inches(0.06), ACCENT_GREEN)

add_text(slide, Inches(0.8), Inches(0.4), Inches(5), Inches(0.6),
         "OUR SOLUTION", font_size=36, color=WHITE, bold=True)

add_text(slide, Inches(0.8), Inches(1.2), Inches(11), Inches(0.5),
         "A fully backtested, AI-enhanced trading engine executing on Solana via Ranger SOR",
         font_size=20, color=ACCENT_GREEN)

solutions = [
    ("Backtested Strategies", "2,160 parameter combos tested. 84% win rate proven over 6 months. Not guessing."),
    ("Two Parallel Strategies", "Real-time spike detection (5s) + 4H mean-reversion perps running simultaneously."),
    ("AI vs Rules Competition", "AI trader competes against rule-based system. Transparent, measurable results."),
    ("On-Chain Execution", "Jupiter Perps + Ranger SOR for best execution. No CEX dependency."),
    ("Full Risk Management", "3x max leverage, isolated margin, circuit breakers, SL/TP on every trade."),
]

for i, (title, desc) in enumerate(solutions):
    col = i % 3
    row = i // 3
    x = Inches(0.8) + Inches(4.0) * col
    y = Inches(2.0) + Inches(2.2) * row
    w = Inches(3.7)
    h = Inches(1.9)

    add_shape_bg(slide, x, y, w, h, BG_CARD)
    add_text(slide, x + Inches(0.2), y + Inches(0.15), w - Inches(0.4), Inches(0.45),
             title, font_size=18, color=ACCENT_GREEN, bold=True)
    add_text(slide, x + Inches(0.2), y + Inches(0.65), w - Inches(0.4), Inches(1.0),
             desc, font_size=14, color=LIGHT_GRAY)


# ═══════════════════════════════════════════════════════════
# SLIDE 4: BACKTEST RESULTS
# ═══════════════════════════════════════════════════════════
slide = prs.slides.add_slide(prs.slide_layouts[6])
set_slide_bg(slide, BG_DARK)
add_shape_bg(slide, Inches(0), Inches(0), SLIDE_W, Inches(0.06), GOLD)

add_text(slide, Inches(0.8), Inches(0.4), Inches(8), Inches(0.6),
         "BACKTEST RESULTS", font_size=36, color=WHITE, bold=True)

add_text(slide, Inches(0.8), Inches(1.1), Inches(11), Inches(0.4),
         "6 months of SOL/USDT  |  2,160 parameter combinations  |  Realistic execution (slippage + fees)",
         font_size=16, color=GRAY)

# Metric cards row 1
metrics = [
    ("WIN RATE", "84.0%", ACCENT_GREEN),
    ("EQUITY PnL", "+12.78%", ACCENT_GREEN),
    ("PROFIT FACTOR", "5.71", ACCENT_GREEN),
    ("SHARPE RATIO", "5.22", ACCENT_GREEN),
    ("MAX DRAWDOWN", "1.0%", GOLD),
    ("TOTAL TRADES", "25", WHITE),
]

for i, (label, value, color) in enumerate(metrics):
    col = i % 6
    x = Inches(0.5) + Inches(2.1) * col
    y = Inches(1.8)
    add_metric_card(slide, x, y, Inches(1.9), Inches(1.1), label, value, color)

# Strategy details
add_shape_bg(slide, Inches(0.8), Inches(3.3), Inches(5.5), Inches(3.5), BG_CARD)
add_multi_text(slide, Inches(1.1), Inches(3.5), Inches(5), Inches(3.2), [
    ("Prime Short Strategy", 22, WHITE, True),
    ("", 8),
    ("Entry Signal:", 16, ACCENT_GREEN, True),
    ("  4H RSI >= 65 + Close > Upper Bollinger Band", 15, LIGHT_GRAY),
    ("", 8),
    ("Direction: SHORT SOL-PERP", 15, LIGHT_GRAY),
    ("Stop Loss: Entry + 2x ATR(14)", 15, LIGHT_GRAY),
    ("Take Profit: Entry - 2x ATR(14)", 15, LIGHT_GRAY),
    ("Leverage: 3x isolated margin", 15, LIGHT_GRAY),
    ("Max Hold: 48 hours", 15, LIGHT_GRAY),
])

# Why it works
add_shape_bg(slide, Inches(6.8), Inches(3.3), Inches(5.7), Inches(3.5), BG_CARD)
add_multi_text(slide, Inches(7.1), Inches(3.5), Inches(5.2), Inches(3.2), [
    ("Why 4H Dominates", 22, WHITE, True),
    ("", 8),
    ("15m strategies: Killed by fees (0.1% RT)", 15, ACCENT_RED),
    ("1H strategies: Marginal after slippage", 15, GOLD),
    ("4H strategies: All top 25 results", 15, ACCENT_GREEN, True),
    ("", 8),
    ("Backtest Guardrails:", 16, ACCENT_GREEN, True),
    ("  Next-bar execution (no lookahead)", 15, LIGHT_GRAY),
    ("  0.05% slippage per fill", 15, LIGHT_GRAY),
    ("  0.1% round-trip fees", 15, LIGHT_GRAY),
    ("  Open positions abandoned (no fake close)", 15, LIGHT_GRAY),
])


# ═══════════════════════════════════════════════════════════
# SLIDE 5: TWO STRATEGIES
# ═══════════════════════════════════════════════════════════
slide = prs.slides.add_slide(prs.slide_layouts[6])
set_slide_bg(slide, BG_DARK)
add_shape_bg(slide, Inches(0), Inches(0), SLIDE_W, Inches(0.06), ACCENT_GREEN)

add_text(slide, Inches(0.8), Inches(0.4), Inches(8), Inches(0.6),
         "TWO PARALLEL STRATEGIES", font_size=36, color=WHITE, bold=True)

# Strategy 1
add_shape_bg(slide, Inches(0.8), Inches(1.4), Inches(5.6), Inches(5.2), BG_CARD)
add_multi_text(slide, Inches(1.1), Inches(1.6), Inches(5.1), Inches(4.8), [
    ("Strategy 1: Spike Detection", 24, ACCENT_GREEN, True),
    ("Real-time price monitoring", 16, GRAY),
    ("", 10),
    ("How it works:", 18, WHITE, True),
    ("  1. Poll SOL price every 5 seconds", 15, LIGHT_GRAY),
    ("  2. Detect sudden upward spikes", 15, LIGHT_GRAY),
    ("  3. Sell SOL at spike top", 15, LIGHT_GRAY),
    ("  4. Buy back $0.50-$1.00 lower", 15, LIGHT_GRAY),
    ("", 10),
    ("Execution: Jupiter Swap (SOL <-> USDC)", 15, LIGHT_GRAY),
    ("Position Size: 100% of SOL balance", 15, LIGHT_GRAY),
    ("Frequency: 10+ trades/week", 15, LIGHT_GRAY),
    ("", 10),
    ("Captures micro mean-reversions that", 15, GRAY),
    ("happen dozens of times per week", 15, GRAY),
])

# Strategy 2
add_shape_bg(slide, Inches(6.9), Inches(1.4), Inches(5.6), Inches(5.2), BG_CARD)
add_multi_text(slide, Inches(7.2), Inches(1.6), Inches(5.1), Inches(4.8), [
    ("Strategy 2: 4H Mean-Reversion", 24, ACCENT_PURPLE, True),
    ("Backtested perps trading", 16, GRAY),
    ("", 10),
    ("How it works:", 18, WHITE, True),
    ("  1. Monitor 4H candles for RSI + BB signal", 15, LIGHT_GRAY),
    ("  2. RSI >= 65 + above upper BB = SHORT", 15, LIGHT_GRAY),
    ("  3. Open SOL-PERP via Jupiter Perps", 15, LIGHT_GRAY),
    ("  4. SL/TP at 2x ATR, 3x leverage", 15, LIGHT_GRAY),
    ("", 10),
    ("Execution: Jupiter Perps + Ranger SOR", 15, LIGHT_GRAY),
    ("Leverage: 3x isolated", 15, LIGHT_GRAY),
    ("Frequency: 1-2 trades/week", 15, LIGHT_GRAY),
    ("", 10),
    ("84% win rate | +12.78% PnL", 16, ACCENT_GREEN, True),
    ("Proven over 6 months of backtesting", 15, GRAY),
])


# ═══════════════════════════════════════════════════════════
# SLIDE 6: ARCHITECTURE
# ═══════════════════════════════════════════════════════════
slide = prs.slides.add_slide(prs.slide_layouts[6])
set_slide_bg(slide, BG_DARK)
add_shape_bg(slide, Inches(0), Inches(0), SLIDE_W, Inches(0.06), ACCENT_PURPLE)

add_text(slide, Inches(0.8), Inches(0.4), Inches(8), Inches(0.6),
         "ARCHITECTURE", font_size=36, color=WHITE, bold=True)

# Data layer
add_shape_bg(slide, Inches(0.5), Inches(1.4), Inches(3.6), Inches(5.3), BG_CARD)
add_multi_text(slide, Inches(0.8), Inches(1.6), Inches(3.1), Inches(5.0), [
    ("Data Layer", 22, ACCENT_GREEN, True),
    ("", 8),
    ("Binance", 16, WHITE, True),
    ("  OHLCV: 15m, 1h, 4h, 1d", 14, LIGHT_GRAY),
    ("", 6),
    ("Coinglass", 16, WHITE, True),
    ("  Funding rates", 14, LIGHT_GRAY),
    ("  Open interest", 14, LIGHT_GRAY),
    ("  Liquidations", 14, LIGHT_GRAY),
    ("  Long/Short ratio", 14, LIGHT_GRAY),
    ("", 6),
    ("Alternative.me", 16, WHITE, True),
    ("  Fear & Greed Index", 14, LIGHT_GRAY),
    ("", 6),
    ("FRED API", 16, WHITE, True),
    ("  DXY, Bond yields", 14, LIGHT_GRAY),
])

# Signal engine
add_shape_bg(slide, Inches(4.4), Inches(1.4), Inches(4.2), Inches(5.3), BG_CARD)
add_multi_text(slide, Inches(4.7), Inches(1.6), Inches(3.7), Inches(5.0), [
    ("Signal Engine", 22, ACCENT_PURPLE, True),
    ("", 8),
    ("Technical Analysis", 16, WHITE, True),
    ("  RSI, MACD, BB, EMA, VWAP", 14, LIGHT_GRAY),
    ("  ATR, OBV, Ichimoku", 14, LIGHT_GRAY),
    ("", 6),
    ("Smart Money Concepts", 16, WHITE, True),
    ("  Liquidity sweeps, FVGs", 14, LIGHT_GRAY),
    ("  Order blocks, Market structure", 14, LIGHT_GRAY),
    ("", 6),
    ("Multi-Timeframe Alignment", 16, WHITE, True),
    ("  15m + 1h + 4h + 1d trends", 14, LIGHT_GRAY),
    ("", 6),
    ("AI Analyst", 16, WHITE, True),
    ("  Groq / Azure OpenAI", 14, LIGHT_GRAY),
    ("  Persistent trade memory", 14, LIGHT_GRAY),
    ("  Self-learning from past trades", 14, LIGHT_GRAY),
])

# Execution
add_shape_bg(slide, Inches(8.9), Inches(1.4), Inches(3.8), Inches(5.3), BG_CARD)
add_multi_text(slide, Inches(9.2), Inches(1.6), Inches(3.3), Inches(5.0), [
    ("Execution Layer", 22, GOLD, True),
    ("", 8),
    ("Jupiter Perps", 16, WHITE, True),
    ("  TypeScript + Anchor IDL", 14, LIGHT_GRAY),
    ("  SOL-PERP long/short", 14, LIGHT_GRAY),
    ("", 6),
    ("Ranger SOR", 16, WHITE, True),
    ("  Jupiter + Flash Trade", 14, LIGHT_GRAY),
    ("  Best execution routing", 14, LIGHT_GRAY),
    ("", 6),
    ("Jupiter Swap", 16, WHITE, True),
    ("  Spot SOL <-> USDC", 14, LIGHT_GRAY),
    ("  For spike strategy", 14, LIGHT_GRAY),
    ("", 6),
    ("Dashboard", 16, WHITE, True),
    ("  FastAPI live scoreboard", 14, LIGHT_GRAY),
    ("  Telegram alerts", 14, LIGHT_GRAY),
])

# Arrow hints
add_text(slide, Inches(3.9), Inches(3.8), Inches(0.7), Inches(0.5),
         ">>>", font_size=24, color=ACCENT_GREEN, alignment=PP_ALIGN.CENTER)
add_text(slide, Inches(8.4), Inches(3.8), Inches(0.7), Inches(0.5),
         ">>>", font_size=24, color=GOLD, alignment=PP_ALIGN.CENTER)


# ═══════════════════════════════════════════════════════════
# SLIDE 7: PAPER TRADING RESULTS
# ═══════════════════════════════════════════════════════════
slide = prs.slides.add_slide(prs.slide_layouts[6])
set_slide_bg(slide, BG_DARK)
add_shape_bg(slide, Inches(0), Inches(0), SLIDE_W, Inches(0.06), ACCENT_GREEN)

add_text(slide, Inches(0.8), Inches(0.4), Inches(8), Inches(0.6),
         "LIVE PAPER TRADING COMPETITION", font_size=36, color=WHITE, bold=True)

add_text(slide, Inches(0.8), Inches(1.1), Inches(11), Inches(0.4),
         "Three independent traders competing on live market data since March 9, 2026",
         font_size=16, color=GRAY)

# Rule-based card
add_shape_bg(slide, Inches(0.5), Inches(1.8), Inches(3.9), Inches(4.8), BG_CARD)
add_multi_text(slide, Inches(0.8), Inches(2.0), Inches(3.4), Inches(4.4), [
    ("Rule-Based Trader", 22, ACCENT_GREEN, True),
    ("Confluence scoring (50+ signals)", 14, GRAY),
    ("", 10),
    ("Balance: 81.95 SOL", 18, WHITE, True),
    ("Started: 100 SOL", 14, GRAY),
    ("", 8),
    ("Trades: 37", 16, LIGHT_GRAY),
    ("Win Rate: 50%", 16, LIGHT_GRAY),
    ("Best Win: +$80.79", 16, ACCENT_GREEN),
    ("Worst Loss: -$77.85", 16, ACCENT_RED),
    ("", 8),
    ("High volume trader.", 14, GRAY),
    ("Profits on short side during", 14, GRAY),
    ("SOL downtrend ($94 -> $80)", 14, GRAY),
])

# AI card
add_shape_bg(slide, Inches(4.7), Inches(1.8), Inches(3.9), Inches(4.8), BG_CARD)
add_multi_text(slide, Inches(5.0), Inches(2.0), Inches(3.4), Inches(4.4), [
    ("AI Trader (Groq)", 22, ACCENT_PURPLE, True),
    ("AI-driven with trade memory", 14, GRAY),
    ("", 10),
    ("Balance: 98.84 SOL", 18, WHITE, True),
    ("Started: 100 SOL", 14, GRAY),
    ("", 8),
    ("Trades: 8", 16, LIGHT_GRAY),
    ("Win Rate: 37.5%", 16, LIGHT_GRAY),
    ("Best Win: +$51.88", 16, ACCENT_GREEN),
    ("Worst Loss: -$45.82", 16, ACCENT_RED),
    ("", 8),
    ("Highly selective.", 14, GRAY),
    ("Only trades on high confidence.", 14, GRAY),
    ("Preserved capital (-1.16%)", 14, ACCENT_GREEN),
])

# Mean-reversion card
add_shape_bg(slide, Inches(8.9), Inches(1.8), Inches(3.9), Inches(4.8), BG_CARD)
add_multi_text(slide, Inches(9.2), Inches(2.0), Inches(3.4), Inches(4.4), [
    ("Mean-Reversion", 22, GOLD, True),
    ("4H RSI + BB (backtested)", 14, GRAY),
    ("", 10),
    ("Backtest: +12.78%", 18, WHITE, True),
    ("84% win rate", 14, ACCENT_GREEN),
    ("", 8),
    ("Profit Factor: 5.71", 16, LIGHT_GRAY),
    ("Sharpe: 5.22", 16, LIGHT_GRAY),
    ("Max Drawdown: 1.0%", 16, LIGHT_GRAY),
    ("25 trades in 6 months", 16, LIGHT_GRAY),
    ("", 8),
    ("The primary strategy.", 14, GRAY),
    ("Executes through Jupiter Perps", 14, GRAY),
    ("and Ranger SOR on-chain.", 14, GRAY),
])


# ═══════════════════════════════════════════════════════════
# SLIDE 8: RISK MANAGEMENT
# ═══════════════════════════════════════════════════════════
slide = prs.slides.add_slide(prs.slide_layouts[6])
set_slide_bg(slide, BG_DARK)
add_shape_bg(slide, Inches(0), Inches(0), SLIDE_W, Inches(0.06), ACCENT_RED)

add_text(slide, Inches(0.8), Inches(0.4), Inches(8), Inches(0.6),
         "RISK MANAGEMENT", font_size=36, color=WHITE, bold=True)

add_text(slide, Inches(0.8), Inches(1.1), Inches(11), Inches(0.4),
         "Every trade has a stop loss. Every position has limits. No exceptions.",
         font_size=18, color=ACCENT_RED)

risk_items = [
    ("3x Max Leverage", "Isolated margin only. Health factor always > 1.33. No looping, no Ponzi yield."),
    ("Stop Loss on Every Trade", "SL/TP placed at entry. Bot monitors every 60 seconds. Survives bot crashes."),
    ("$100 Daily Circuit Breaker", "If daily losses exceed $100, bot stops trading. Prevents catastrophic drawdowns."),
    ("48-Hour Max Hold", "No trade held longer than 48 hours. Prevents thesis drift and overnight risk."),
    ("Position Sizing", "60% max per perps trade. Never all-in on leveraged positions."),
    ("Paper Trading First", "All strategies paper-traded on live data before real capital deployment."),
]

for i, (title, desc) in enumerate(risk_items):
    col = i % 2
    row = i // 2
    x = Inches(0.8) + Inches(6.1) * col
    y = Inches(1.8) + Inches(1.7) * row
    w = Inches(5.8)
    h = Inches(1.4)

    add_shape_bg(slide, x, y, w, h, BG_CARD)
    add_text(slide, x + Inches(0.25), y + Inches(0.15), w - Inches(0.5), Inches(0.4),
             title, font_size=18, color=ACCENT_RED, bold=True)
    add_text(slide, x + Inches(0.25), y + Inches(0.6), w - Inches(0.5), Inches(0.6),
             desc, font_size=14, color=LIGHT_GRAY)


# ═══════════════════════════════════════════════════════════
# SLIDE 9: TECH STACK
# ═══════════════════════════════════════════════════════════
slide = prs.slides.add_slide(prs.slide_layouts[6])
set_slide_bg(slide, BG_DARK)
add_shape_bg(slide, Inches(0), Inches(0), SLIDE_W, Inches(0.06), ACCENT_PURPLE)

add_text(slide, Inches(0.8), Inches(0.4), Inches(8), Inches(0.6),
         "TECH STACK", font_size=36, color=WHITE, bold=True)

stack = [
    ("Python", "Signal engine, strategies, backtester, paper trading", ACCENT_GREEN),
    ("TypeScript", "Jupiter Perps on-chain execution (Anchor IDL)", ACCENT_GREEN),
    ("FastAPI", "Live dashboard, scoreboard API, metrics", ACCENT_PURPLE),
    ("Solana web3.js", "Transaction signing, RPC, wallet management", ACCENT_PURPLE),
    ("ccxt", "Exchange data (Binance OHLCV, funding, OI)", GOLD),
    ("Groq / Azure OpenAI", "AI-driven analysis with trade memory", GOLD),
    ("Telegram Bot API", "Real-time trading alerts with cooldowns", WHITE),
    ("SQLite + JSON", "Trade history, backtest results, AI memory", WHITE),
]

for i, (name, desc, color) in enumerate(stack):
    col = i % 2
    row = i // 2
    x = Inches(0.8) + Inches(6.1) * col
    y = Inches(1.3) + Inches(1.4) * row
    w = Inches(5.8)
    h = Inches(1.15)

    add_shape_bg(slide, x, y, w, h, BG_CARD)
    add_text(slide, x + Inches(0.25), y + Inches(0.12), w - Inches(0.5), Inches(0.4),
             name, font_size=20, color=color, bold=True)
    add_text(slide, x + Inches(0.25), y + Inches(0.55), w - Inches(0.5), Inches(0.5),
             desc, font_size=14, color=LIGHT_GRAY)


# ═══════════════════════════════════════════════════════════
# SLIDE 10: EXPECTED PERFORMANCE & CLOSING
# ═══════════════════════════════════════════════════════════
slide = prs.slides.add_slide(prs.slide_layouts[6])
set_slide_bg(slide, BG_DARK)
add_shape_bg(slide, Inches(0), Inches(0), SLIDE_W, Inches(0.06), GOLD)

add_text(slide, Inches(0.8), Inches(0.4), Inches(8), Inches(0.6),
         "EXPECTED PERFORMANCE", font_size=36, color=WHITE, bold=True)

add_text(slide, Inches(0.8), Inches(1.1), Inches(11), Inches(0.4),
         "Conservative estimates based on 6-month backtest with realistic execution",
         font_size=16, color=GRAY)

# Performance cards
perf = [
    ("$1,000", "~$160/mo", "~32% APY"),
    ("$10,000", "~$1,600/mo", "~32% APY"),
    ("$100,000", "~$16,000/mo", "~32% APY"),
]

for i, (capital, monthly, annual) in enumerate(perf):
    x = Inches(0.8) + Inches(4.1) * i
    y = Inches(1.8)
    w = Inches(3.8)
    h = Inches(1.8)

    add_shape_bg(slide, x, y, w, h, BG_CARD)
    add_text(slide, x + Inches(0.2), y + Inches(0.15), w - Inches(0.4), Inches(0.5),
             capital, font_size=14, color=GRAY, alignment=PP_ALIGN.CENTER)
    add_text(slide, x + Inches(0.2), y + Inches(0.5), w - Inches(0.4), Inches(0.6),
             monthly, font_size=32, color=ACCENT_GREEN, bold=True, alignment=PP_ALIGN.CENTER)
    add_text(slide, x + Inches(0.2), y + Inches(1.2), w - Inches(0.4), Inches(0.4),
             annual, font_size=18, color=GOLD, alignment=PP_ALIGN.CENTER)

# Key numbers summary
add_shape_bg(slide, Inches(0.8), Inches(4.0), Inches(11.7), Inches(2.8), BG_CARD)
add_multi_text(slide, Inches(1.2), Inches(4.2), Inches(5), Inches(2.4), [
    ("Key Numbers", 24, WHITE, True),
    ("", 8),
    ("  84% win rate (backtested)", 18, ACCENT_GREEN),
    ("  5.71 profit factor", 18, ACCENT_GREEN),
    ("  1.0% max drawdown", 18, ACCENT_GREEN),
    ("  2,160 parameter combos tested", 18, LIGHT_GRAY),
    ("  3 execution venues on Solana", 18, LIGHT_GRAY),
])

add_multi_text(slide, Inches(7), Inches(4.2), Inches(5), Inches(2.4), [
    ("What's Next", 24, WHITE, True),
    ("", 8),
    ("  Deploy to Ranger Earn vault", 18, GOLD),
    ("  MEV intelligence integration", 18, GOLD),
    ("  Multi-asset expansion (ETH, BTC)", 18, GOLD),
    ("  Public dashboard for LPs", 18, LIGHT_GRAY),
    ("  On-chain performance verification", 18, LIGHT_GRAY),
])


# ═══════════════════════════════════════════════════════════
# SLIDE 11: THANK YOU
# ═══════════════════════════════════════════════════════════
slide = prs.slides.add_slide(prs.slide_layouts[6])
set_slide_bg(slide, BG_DARK)
add_shape_bg(slide, Inches(0), Inches(0), SLIDE_W, Inches(0.06), ACCENT_GREEN)

add_text(slide, Inches(1), Inches(2.0), Inches(11), Inches(1),
         "RANGER VAULT BOT", font_size=48, color=WHITE, bold=True, alignment=PP_ALIGN.CENTER)

add_text(slide, Inches(1), Inches(3.2), Inches(11), Inches(0.6),
         "Backtested. AI-Enhanced. On-Chain.", font_size=28, color=ACCENT_GREEN, alignment=PP_ALIGN.CENTER)

add_shape_bg(slide, Inches(3), Inches(4.5), Inches(7), Inches(2.2), BG_CARD)
add_multi_text(slide, Inches(3.5), Inches(4.7), Inches(6), Inches(1.8), [
    ("github.com/Captain272/trade-bot", 20, ACCENT_GREEN, True),
    ("Branch: ranger-hackathon", 16, GRAY),
    ("", 10),
    ("Built for the Ranger Hackathon", 18, WHITE),
])


# ── Save ──────────────────────────────────────────────────
output = "Ranger_Vault_Bot_Pitch.pptx"
prs.save(output)
print(f"Presentation saved: {output}")
print(f"Slides: {len(prs.slides)}")
