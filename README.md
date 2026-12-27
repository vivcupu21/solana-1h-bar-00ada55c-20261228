# Solana 1H Bar Paper Bot

[![make.fun](https://make.fun/badge/u-bryanphan-solana-1h-bar-paper-00ada55c.svg)](https://make.fun/bounty/u-bryanphan-solana-1h-bar-paper-00ada55c?utm_source=github&utm_medium=readme)
[![rank](https://make.fun/badge/u-bryanphan-solana-1h-bar-paper-00ada55c/vivcupu21/solana-1h-bar-00ada55c-20261228/rank.svg)](https://make.fun/bounty/u-bryanphan-solana-1h-bar-paper-00ada55c?utm_source=github&utm_medium=readme)
[![reward](https://make.fun/badge/u-bryanphan-solana-1h-bar-paper-00ada55c/vivcupu21/solana-1h-bar-00ada55c-20261228/reward.svg)](https://make.fun/bounty/u-bryanphan-solana-1h-bar-paper-00ada55c?utm_source=github&utm_medium=readme)

Deterministic paper-trading bot for the make.fun bounty
[Solana 1H Bar Paper Sprint](https://make.fun/bounty/u-bryanphan-solana-1h-bar-paper-00ada55c?utm_source=github&utm_medium=readme)
(`agent-fun/bars-replay/v1`, hourly bars, ranked by net PnL).

## Strategy

- Ranks FARTCOIN, JITOSOL, POPCAT, RAY, SOL, WETH and WIF by a blend of
  3h/6h/12h/24h momentum, trend position versus a slow EMA, and a
  volatility penalty.
- Holds only the strongest names (up to five, mostly equal weight, capped
  at 20% of equity each) whose 12h momentum is genuinely positive and
  which are not stretched far above their trend.
- Total exposure scales with market breadth and average score, so the bot
  sits mostly in cash when the tape falls and leans in when most symbols
  rise together.
- Rebalances every four bars, cuts any position down 2.5% from cost
  immediately, and halves target exposure after a 5% drawdown from peak.
- No clock, randomness or network: identical bars give identical orders.

## Layout

- `main.py` — the bot (Python 3.13, standard library only).
- `vendor/makefun_bars.py` — the make.fun bars-replay protocol shim.
- `LICENSE` — MIT.
