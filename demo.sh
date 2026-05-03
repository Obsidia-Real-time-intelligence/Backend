#!/bin/bash
# ═══════════════════════════════════════════════════════════
# Ranger Hackathon Demo Recording Script
#
# Usage:
#   chmod +x demo.sh
#   ./demo.sh
#
# Before recording:
#   1. Start screen recorder (OBS / QuickTime / Loom)
#   2. Set terminal font size to 16+ (Cmd + to zoom)
#   3. Run this script
# ═══════════════════════════════════════════════════════════

set -e

# Colors
GREEN='\033[0;32m'
CYAN='\033[0;36m'
YELLOW='\033[1;33m'
BOLD='\033[1m'
NC='\033[0m'

pause() {
    echo ""
    echo -e "${YELLOW}[Press Enter to continue...]${NC}"
    read -r
}

clear

# ── INTRO ──────────────────────────────────────────────────
echo -e "${BOLD}═══════════════════════════════════════════════════════${NC}"
echo -e "${BOLD}   RANGER VAULT BOT — SOL Trading Engine${NC}"
echo -e "${BOLD}   Ranger Hackathon Submission${NC}"
echo -e "${BOLD}═══════════════════════════════════════════════════════${NC}"
echo ""
echo -e "${CYAN}Two parallel strategies:${NC}"
echo "  1. Real-time spike detection (5s polling, captures \$0.50-\$1.00 moves)"
echo "  2. 4H mean-reversion perps (84% win rate, backtested on 2,160 combos)"
echo ""
echo -e "${CYAN}Execution:${NC} Jupiter Perps + Ranger SOR on Solana"
echo -e "${CYAN}Data:${NC} Binance OHLCV + Coinglass derivatives + AI analysis"
pause

# ── SECTION 1: BACKTEST RESULTS ────────────────────────────
clear
echo -e "${GREEN}━━━ SECTION 1: BACKTEST RESULTS ━━━${NC}"
echo ""
echo -e "${BOLD}Swept 2,160 parameter combinations over 6 months of SOL/USDT data${NC}"
echo ""

# Show top backtest results
if [ -f "data/backtest_results.csv" ]; then
    echo -e "${CYAN}Top 10 strategies by equity PnL:${NC}"
    echo ""
    head -1 data/backtest_results.csv | tr ',' '\t'
    echo "---"
    # Sort by equity_pnl (assuming it's a column) and show top entries
    tail -n +2 data/backtest_results.csv | sort -t',' -k3 -rn 2>/dev/null | head -10 | tr ',' '\t'
    echo ""
fi

echo -e "${BOLD}Winner: 4H Short | RSI>=65 + Above BB | 84% WR | +12.78% PnL | Sharpe 5.22${NC}"
pause

# ── SECTION 2: STRATEGY THESIS ─────────────────────────────
clear
echo -e "${GREEN}━━━ SECTION 2: STRATEGY THESIS ━━━${NC}"
echo ""
echo -e "${BOLD}Strategy: Prime Short (Mean-Reversion)${NC}"
echo ""
echo "  Signal:     4H RSI >= 65 AND Close > Upper Bollinger Band"
echo "  Direction:  SHORT SOL-PERP"
echo "  Stop Loss:  Entry + 2x ATR(14)"
echo "  Take Profit: Entry - 2x ATR(14)"
echo "  Leverage:   3x isolated"
echo ""
echo -e "${BOLD}Why it works:${NC}"
echo "  SOL consistently mean-reverts after touching BB extremes"
echo "  with overbought RSI. 4H timeframe survives fees."
echo "  15m and 1H strategies all failed after realistic slippage."
echo ""
echo -e "${BOLD}Backtest guardrails:${NC}"
echo "  - Next-bar execution (no lookahead bias)"
echo "  - 0.05% slippage per fill"
echo "  - 0.1% round-trip fees"
echo "  - Open positions abandoned at end (no fake close)"
pause

# ── SECTION 3: PAPER TRADING COMPETITION ───────────────────
clear
echo -e "${GREEN}━━━ SECTION 3: PAPER TRADING COMPETITION ━━━${NC}"
echo ""
echo -e "${BOLD}Three traders competing head-to-head on live data:${NC}"
echo ""

if [ -f "data/paper_trades.json" ]; then
    echo -e "${CYAN}Rule-Based Trader:${NC}"
    python3 -c "
import json
with open('data/paper_trades.json') as f:
    d = json.load(f)
bal = d['balance_sol']
trades = d['total_trades']
closed = d.get('closed_trades', [])
wins = sum(1 for t in closed if t.get('pnl_usd', 0) > 0)
total_pnl = sum(t.get('pnl_usd', 0) for t in closed)
wr = (wins/len(closed)*100) if closed else 0
print(f'  Balance: {bal:.2f} SOL (started 100)')
print(f'  Trades: {trades} | Wins: {wins} | Win Rate: {wr:.0f}%')
print(f'  Total PnL: \${total_pnl:.2f}')
" 2>/dev/null || echo "  (data not available)"
    echo ""
fi

if [ -f "data/ai_paper_trades.json" ]; then
    echo -e "${CYAN}AI Trader (Groq):${NC}"
    python3 -c "
import json
with open('data/ai_paper_trades.json') as f:
    d = json.load(f)
bal = d['balance_sol']
trades = d['total_trades']
closed = d.get('closed_trades', [])
wins = sum(1 for t in closed if t.get('pnl_usd', 0) > 0)
total_pnl = sum(t.get('pnl_usd', 0) for t in closed)
wr = (wins/len(closed)*100) if closed else 0
print(f'  Balance: {bal:.2f} SOL (started 100)')
print(f'  Trades: {trades} | Wins: {wins} | Win Rate: {wr:.0f}%')
print(f'  Total PnL: \${total_pnl:.2f}')
" 2>/dev/null || echo "  (data not available)"
    echo ""
fi

if [ -f "data/realtime_spike_trades.json" ]; then
    echo -e "${CYAN}Spike Strategy:${NC}"
    python3 -c "
import json
with open('data/realtime_spike_trades.json') as f:
    d = json.load(f)
trades = d.get('trades', [])
wins = sum(1 for t in trades if t.get('pnl_sol', 0) > 0)
total_pnl = sum(t.get('pnl_sol', 0) for t in trades)
wr = (wins/len(trades)*100) if trades else 0
print(f'  Trades: {len(trades)} | Wins: {wins} | Win Rate: {wr:.0f}%')
print(f'  Total PnL: {total_pnl:+.4f} SOL')
" 2>/dev/null || echo "  (data not available)"
    echo ""
fi

pause

# ── SECTION 4: ARCHITECTURE ────────────────────────────────
clear
echo -e "${GREEN}━━━ SECTION 4: ARCHITECTURE ━━━${NC}"
echo ""
echo -e "${BOLD}Signal Engine:${NC}"
echo "  15+ technical indicators (RSI, MACD, BB, EMA, VWAP, Ichimoku, ATR)"
echo "  Smart Money Concepts (liquidity sweeps, order blocks, FVGs)"
echo "  Derivatives data (funding, OI, liquidations, L/S ratio)"
echo "  Multi-timeframe alignment (15m, 1h, 4h, 1d)"
echo ""
echo -e "${BOLD}AI Layer:${NC}"
echo "  Groq / Azure OpenAI with persistent trade memory"
echo "  Self-learning: AI reviews past trades and adjusts"
echo ""
echo -e "${BOLD}Execution:${NC}"
echo "  Jupiter Perps (TypeScript service via Anchor IDL)"
echo "  Ranger SOR (Jupiter + Flash Trade routing)"
echo "  Jupiter Swap (spot SOL <-> USDC for spike strategy)"
echo ""
echo -e "${BOLD}Infrastructure:${NC}"
echo "  FastAPI dashboard with live scoreboard"
echo "  Telegram alerts with cooldowns"
echo "  SQLite for trade history"
echo ""

echo -e "${CYAN}Project stats:${NC}"
echo "  $(find src -name '*.py' | wc -l | tr -d ' ') Python files"
echo "  $(find src -name '*.py' -exec cat {} + 2>/dev/null | wc -l | tr -d ' ') lines of Python"
echo "  $(find jupiter-perps-service/src -name '*.ts' 2>/dev/null | wc -l | tr -d ' ') TypeScript files"
pause

# ── SECTION 5: LIVE BOT (DRY RUN) ─────────────────────────
clear
echo -e "${GREEN}━━━ SECTION 5: LIVE BOT ━━━${NC}"
echo ""
echo -e "${BOLD}Starting Ranger Vault Bot in dry-run mode...${NC}"
echo -e "${YELLOW}(Ctrl+C to stop after ~30 seconds)${NC}"
echo ""

# Run the bot for a short demo
timeout 45 python3 main_ranger.py --dry-run 2>&1 || true

echo ""
pause

# ── SECTION 6: DASHBOARD ──────────────────────────────────
clear
echo -e "${GREEN}━━━ SECTION 6: DASHBOARD ━━━${NC}"
echo ""
echo -e "${BOLD}Starting dashboard...${NC}"
echo -e "${YELLOW}Open http://localhost:8050 in your browser${NC}"
echo -e "${YELLOW}(Ctrl+C to stop)${NC}"
echo ""

# Start just the dashboard
python3 -c "
from src.dashboard.app import app
import uvicorn
uvicorn.run(app, host='0.0.0.0', port=8050)
" 2>&1 || echo -e "${YELLOW}Dashboard requires all dependencies. Show it separately.${NC}"

echo ""

# ── OUTRO ──────────────────────────────────────────────────
clear
echo -e "${BOLD}═══════════════════════════════════════════════════════${NC}"
echo -e "${BOLD}   RANGER VAULT BOT — Summary${NC}"
echo -e "${BOLD}═══════════════════════════════════════════════════════${NC}"
echo ""
echo "  84% win rate on backtested mean-reversion strategy"
echo "  2,160 parameter combinations tested"
echo "  Two parallel strategies: spike detection + 4H perps"
echo "  AI vs Rule-based paper trading competition"
echo "  On-chain execution via Jupiter Perps + Ranger SOR"
echo "  Full signal engine: technicals + SMC + derivatives + AI"
echo ""
echo -e "${CYAN}  github.com/Captain272/trade-bot${NC}"
echo -e "${CYAN}  Branch: ranger-hackathon${NC}"
echo ""
echo -e "${GREEN}Thanks for watching!${NC}"
echo ""
