# Spike Strategy → Jupiter Perps Refactor

> Status: Planned. Not yet implemented.

## Current State

The spike strategy at `src/solana/realtime_spike_strategy.py` operates as a
**spot SOL ↔ USDC swap** through Jupiter Swap. It captures one direction
of a price spike:

- Sees price spike up → SELL all SOL at top → wait for drop → BUY back lower
- Captures the **down move** of the reversal
- Misses the **up spike** that came before it

## The Opportunity

If the spike strategy used Jupiter **Perps** instead of spot Swap, it could
capture **both** legs of a spike+reversal:

```
Spot (current)                              Perps (proposed)
───────────────                             ─────────────────
spot @ $84  →  spot @ $85   (no profit)     LONG  @ $84  →  $85  (+$1)
sell @ $85  →  buy  @ $84   (+$1 captured)  SHORT @ $85  →  $84  (+$1)
                                            Total: +$2
```

Same price action, **2× the captured edge per spike**.

## Why It Wasn't Built This Way Originally

1. **Spot is simpler** — just a token swap, no leverage / liquidation / margin
2. **No Solana wallet integration needed** for swap (just signed tx)
3. **MVP-first**: get spot working, validate the spike-detection logic, then
   add perps on top

## What The Refactor Requires

| Component | Change |
|---|---|
| `RealtimeSpikeStrategy` class | Add `direction` parameter to entry/exit logic |
| Position state | Add `side: long\|short`, `leverage`, `liquidation_price` |
| Execution layer | Replace Jupiter Swap calls with Jupiter Perps service calls |
| Risk management | Add liquidation monitoring, margin checks |
| Backtester | Allow shorting (currently spot-long-only assumption) |

## Concrete Steps

### 1. Detect spike DIRECTION
Currently the strategy only fires on "spike-top → drop". Extend to also fire on:
- **"spike-bottom → bounce"** — short-side spike that reverses up

The detection logic is mirror-symmetric:
- Spike-top: high makes new local high → close drops 0.5%+ → SHORT entry
- Spike-bottom: low makes new local low → close pumps 0.5%+ → LONG entry

### 2. Add side-aware entry to RealtimeSpikeStrategy
```python
@dataclass
class SpikePosition:
    side: Literal["long", "short"]
    entry_price: float
    leverage: int
    notional_usd: float
    target_price: float
    stop_price: float
    entry_time: datetime
```

### 3. Wire to Jupiter Perps service
Replace the Jupiter Swap HTTP call with the Jupiter Perps TS service:
```python
# OLD (spot)
result = await jupiter_swap("SOL", "USDC", amount=10)

# NEW (perps)
result = await jupiter_perps.open(
    side="short",  # or "long"
    collateral_usdc=collateral,
    leverage=10,
    sl_price=stop,
    tp_price=target,
)
```

### 4. Add liquidation monitor
At 10x leverage, ~10% adverse move = liquidation. The bot must:
- Compute liquidation price at entry
- Monitor every 5s (already does this for price)
- If price approaches liquidation (e.g., within 30%), force-close before liquidation triggers

### 5. Update backtester to support both sides
Currently `simulate()` in `backtester_v2.py` allows long+short, but the
spike strategy specifically tested only spot-long. New backtester variant
needed for perps spike, with realistic fee modeling at 0.14% RT.

## Risk: This Doubles Liquidation Risk

The current spot strategy has zero liquidation risk (you can't be liquidated
holding spot SOL). Moving to perps introduces:
- Liquidation at ~10% adverse move (10x leverage)
- Funding payments (variable, can be ±0.01%/hour)
- Need real-time margin monitoring

**Mitigation:** start with **5x leverage** (16-20% safe before liquidation),
not 10x. Iterate up only after confirming the perps path works.

## Estimated Effort

| Phase | Time |
|---|---|
| Add direction detection | 2 hours |
| Refactor entry/exit logic for perps | 3 hours |
| Wire to Jupiter Perps TS service | 2 hours |
| Add liquidation monitor | 2 hours |
| Update backtester for perps spikes | 2 hours |
| Live test with $50 collateral | iterative |
| **Total dev** | **~11 hours** |

## When To Build It

**Not yet.** Sequence:
1. ✅ Fix bot bugs (done)
2. ✅ Validate strategies on 24mo data (done)
3. ✅ Wire OmniSweep into live trading (done)
4. ⬜ **Run live for 1-2 weeks with current fixes** — validate behavior
5. ⬜ Re-run backtest with new tiered TPs to confirm improvement
6. ⬜ THEN refactor spike → perps

The user expressed this idea on 2026-05-01 after seeing the AI miss a clear
sweep+reversal trade. Adding perps to spike is the right long-term move,
but jumping it before validating current fixes risks over-engineering.

---

*Created: 2026-05-01 · Origin: user request after live trade analysis*
