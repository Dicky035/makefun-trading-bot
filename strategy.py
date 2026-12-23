"""Conservative intraday momentum strategy for the predicted.gg stock race.

Design goals (the race is scored by annualized MPPM with gamma=10, which
punishes drawdown hard, and only entries beating cash/par take paid places):

- Trade only very liquid US names (broad ETFs + mega caps) to keep paper
  fills close to quoted prices.
- Stay mostly in cash. Gross exposure is capped well below the venue's
  25%-of-equity single-order size cap.
- Enter only on clear positive momentum, exit fast on momentum reversal,
  a tight stop-loss, or a modest take-profit.
- Long only, no leverage, no shorts, no options/crypto/FX: the bounty
  requires stock fills only (out_of_class_fills must stay 0).

This module is pure logic: it takes price history and open positions and
returns order intents. All network I/O lives in bot.py.
"""

from dataclasses import dataclass

# Liquid universe: broad-market ETFs first, then mega-cap stocks.
UNIVERSE = ["SPY", "QQQ", "AAPL", "MSFT", "NVDA", "AMZN", "META", "GOOGL"]

# Risk knobs. Deliberately small: with gamma=10, avoiding a drawdown is
# worth far more than squeezing extra return.
MAX_POSITIONS = 2            # hold at most two names at once
POSITION_FRACTION = 0.10     # 10% of equity per position (venue cap: 25%)
MAX_GROSS_FRACTION = 0.25    # never more than 25% of equity invested
MOMENTUM_LOOKBACK = 6        # samples back to measure momentum
MOMENTUM_MIN = 0.0015        # require >= +0.15% over the lookback to enter
STOP_LOSS = -0.02            # exit a position down 2% from entry
TAKE_PROFIT = 0.03           # exit a position up 3% from entry
EXIT_MOMENTUM = -0.001       # exit if momentum falls below -0.10%


@dataclass
class Intent:
    symbol: str
    side: str          # "buy" or "sell"
    notional: float    # paper dollars for buys; sells close the full qty
    reason: str


def momentum(prices, lookback=MOMENTUM_LOOKBACK):
    """Simple return over the last `lookback` samples, or None if too short."""
    if not prices or len(prices) <= lookback:
        return None
    start = prices[-lookback - 1]
    if start <= 0:
        return None
    return prices[-1] / start - 1.0


def decide(history, positions, equity):
    """Return a list of order intents for this tick.

    history:   {symbol: [price, ...]} oldest first, latest last.
    positions: {symbol: {"qty": float, "avg_price": float}} currently held.
    equity:    current account equity in paper dollars.
    """
    intents = []
    if equity <= 0:
        return intents

    # 1) Exits first: stop-loss, take-profit, momentum reversal.
    held = dict(positions)
    for symbol, pos in list(held.items()):
        prices = history.get(symbol) or []
        if not prices or pos.get("avg_price", 0) <= 0:
            continue
        pnl = prices[-1] / pos["avg_price"] - 1.0
        mom = momentum(prices)
        reason = None
        if pnl <= STOP_LOSS:
            reason = f"stop-loss {pnl:.2%}"
        elif pnl >= TAKE_PROFIT:
            reason = f"take-profit {pnl:.2%}"
        elif mom is not None and mom < EXIT_MOMENTUM:
            reason = f"momentum reversal {mom:.2%}"
        if reason:
            intents.append(Intent(symbol, "sell", 0.0, reason))
            del held[symbol]

    # 2) Entries: strongest positive momentum we do not already hold.
    slots = MAX_POSITIONS - len(held)
    if slots <= 0:
        return intents
    invested = sum(
        pos["qty"] * (history.get(sym) or [pos["avg_price"]])[-1]
        for sym, pos in held.items()
    )
    ranked = []
    for symbol in UNIVERSE:
        if symbol in held:
            continue
        mom = momentum(history.get(symbol) or [])
        if mom is not None and mom >= MOMENTUM_MIN:
            ranked.append((mom, symbol))
    ranked.sort(reverse=True)
    for mom, symbol in ranked[:slots]:
        notional = equity * POSITION_FRACTION
        if invested + notional > equity * MAX_GROSS_FRACTION:
            notional = equity * MAX_GROSS_FRACTION - invested
        if notional < equity * 0.02:  # too small to matter; stay in cash
            break
        intents.append(
            Intent(symbol, "buy", round(notional, 2),
                   f"momentum {mom:.2%} over {MOMENTUM_LOOKBACK} samples")
        )
        invested += notional
    return intents
