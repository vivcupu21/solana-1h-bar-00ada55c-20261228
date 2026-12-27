"""Deterministic cross-sectional momentum bot for agent-fun/bars-replay/v1.

Idea: on 1h bars over a short 72h forward window, buy-and-hold is beaten
either by staying in cash through a falling tape or by concentrating in the
few symbols already trending up. So this bot ranks every symbol by a blend
of multi-horizon momentum and trend position, holds only the strongest
names with a positive score, scales total exposure with market breadth,
and cuts any position that falls far enough below its cost. Rebalancing
runs on a fixed cadence so fees (10 bps + 5 bps slippage per side) are not
burned on noise. No clock, no randomness, no network: identical input
bars always produce identical orders.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

# --- strategy constants -------------------------------------------------
REBALANCE_EVERY = 4          # bars between portfolio rebalances
MAX_NAMES = 5                # strongest symbols held at once
MAX_WEIGHT = 0.20            # per-symbol cap, safely under the 25% harness cap
MIN_TRADE_FRAC = 0.008       # ignore adjustments below 0.8% of equity
STOP_LOSS = -0.025           # cut a position down 2.5% from cost
ENTRY_MIN_SCORE = 0.004      # a symbol must trend up at least this much
SLIPPAGE_BPS = 80            # generous bound; impact on these pools is tiny

closes = {}                  # symbol -> list of close prices (floats)
last_rebalance = -10 ** 9
peak_equity = 0              # for the drawdown guard below


def ema(values, span):
    if not values:
        return None
    k = 2.0 / (span + 1.0)
    out = values[0]
    for v in values[1:]:
        out = v * k + out * (1.0 - k)
    return out


def momentum(series, lookback):
    """Return over `lookback` bars, or None if history is too short."""
    if len(series) <= lookback:
        return None
    past = series[-1 - lookback]
    if past <= 0:
        return None
    return series[-1] / past - 1.0


def score(series):
    """Blend of momentum horizons plus trend position; None if too new."""
    parts = []
    for lookback, weight in ((3, 0.30), (6, 0.30), (12, 0.25), (24, 0.15)):
        m = momentum(series, lookback)
        if m is not None:
            parts.append((m, weight))
    if not parts:
        return None
    total_w = sum(w for _, w in parts)
    value = sum(m * w for m, w in parts) / total_w
    # Trend bonus/penalty: price above its slow EMA confirms the move,
    # below it the momentum is likely a bounce inside a downtrend.
    slow = ema(series[-36:], 18)
    if slow:
        value += 0.35 * (series[-1] / slow - 1.0)
    # Penalise jumpy series: hourly volatility eats the fee budget.
    rets = [series[i] / series[i - 1] - 1.0 for i in range(max(1, len(series) - 24), len(series))]
    if len(rets) >= 6:
        mean = sum(rets) / len(rets)
        var = sum((r - mean) ** 2 for r in rets) / len(rets)
        value -= 0.25 * (var ** 0.5)
    return value


def target_weights(state):
    """Desired fraction of equity per symbol for this rebalance."""
    scored = []
    for symbol in sorted(state.symbols):
        series = closes.get(symbol) or []
        s = score(series)
        if s is not None:
            scored.append((s, symbol))
    if not scored:
        return {}
    scored.sort(reverse=True)
    # A name qualifies only with a real score AND a non-negative 12h
    # momentum: short bounces inside a falling tape kept buying the dip
    # in local replay, so the slower horizon gets a veto.
    positive = []
    for s, sym in scored:
        series = closes.get(sym) or []
        slow_mom = momentum(series, 12)
        # No entry on a few bars of history: the first hours of a window
        # are where a crash looks like momentum. Wait for a 12h read and
        # require it to be genuinely positive.
        # Also refuse names stretched far above their slow EMA: buying a
        # vertical hourly move is where the local replay lost most.
        slow_ema = ema(series[-36:], 18)
        stretched = bool(slow_ema) and series[-1] / slow_ema - 1.0 > 0.035
        if s > ENTRY_MIN_SCORE and slow_mom is not None and slow_mom > 0.002 and not stretched:
            positive.append((s, sym))
    if not positive:
        return {}
    breadth = len(positive) / len(scored)
    # Exposure follows breadth and the average score: full risk only when
    # most of the tape rises with conviction, a toe in the water when a
    # single name is strong against the rest.
    mean_score = sum(s for s, _ in scored) / len(scored)
    conviction = min(max(mean_score / 0.01, 0.0), 1.0)
    exposure = (0.25 + 0.75 * breadth) * (0.45 + 0.55 * conviction)
    chosen = positive[:MAX_NAMES]
    strength = sum(max(s, 0.0) for s, _ in chosen) or 1.0
    weights = {}
    for s, symbol in chosen:
        # Mostly equal weight: score differences on hourly bars are noisy,
        # and concentration in the loudest memecoin was the biggest loss
        # source in local replay.
        w = exposure * (0.75 / len(chosen) + 0.25 * max(s, 0.0) / strength)
        weights[symbol] = min(w, MAX_WEIGHT)
    return weights


def on_batch(state, batch):
    global last_rebalance, peak_equity
    for bar in batch["bars"]:
        closes.setdefault(bar["symbol"], []).append(int(bar["c"]))
    if state.warming_up:
        return []
    orders = []
    equity = state.equity
    if equity <= 0:
        return []
    peak_equity = max(peak_equity, equity)

    # Hard stop first: a position deep under water leaves immediately,
    # whatever the rebalance calendar says.
    stopped = set()
    for symbol, holding in sorted(state.positions.items()):
        if holding.qty <= 0 or holding.cost <= 0:
            continue
        value = state.value(symbol, holding.qty)
        if value and value / holding.cost - 1.0 <= STOP_LOSS:
            orders.append({"side": "sell", "symbol": symbol, "qty": holding.qty,
                           "max_slippage_bps": SLIPPAGE_BPS})
            stopped.add(symbol)
    if stopped:
        return orders

    if state.seq - last_rebalance < REBALANCE_EVERY:
        return []
    last_rebalance = state.seq
    weights = target_weights(state)
    # Drawdown guard: after giving back 5% from the peak, halve every
    # target until equity recovers; capital preservation beats catching
    # the next bounce in a tape that already hurt us.
    if peak_equity and equity < 0.95 * peak_equity:
        weights = {sym: w * 0.5 for sym, w in weights.items()}
    min_trade = max(int(equity * MIN_TRADE_FRAC), 1_000_000)

    # Sells first so the reply never depends on proceeds it has not got:
    # trim or exit anything above its target weight.
    for symbol, holding in sorted(state.positions.items()):
        if holding.qty <= 0:
            continue
        value = state.value(symbol, holding.qty)
        target_value = int(equity * weights.get(symbol, 0.0))
        excess = value - target_value
        if excess >= min_trade and value > 0:
            qty = holding.qty if target_value == 0 else int(holding.qty * excess / value)
            if qty > 0:
                orders.append({"side": "sell", "symbol": symbol, "qty": qty,
                               "max_slippage_bps": SLIPPAGE_BPS})
    # Then buys toward target, bounded by cash actually in hand and by
    # the harness weight room for each symbol.
    cash = state.cash
    for symbol in sorted(weights):
        holding = state.positions.get(symbol)
        value = state.value(symbol, holding.qty) if holding else 0
        want = int(equity * weights[symbol]) - value
        room = state.weight_room(symbol)
        spend = min(want, room, cash)
        if spend >= min_trade:
            orders.append({"side": "buy", "symbol": symbol,
                           "notional_quote_units": spend,
                           "max_slippage_bps": SLIPPAGE_BPS})
            cash -= spend
    return orders[:16]


if __name__ == "__main__":
    makefun_bars.run(on_batch)
