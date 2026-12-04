# BTC Ledger — Disciplined Trend Bot

[![make.fun · u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4](https://make.fun/badge/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4.svg)](https://make.fun/bounty/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4?utm_source=github&utm_medium=readme&utm_campaign=u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4)
[![rank](https://make.fun/badge/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4/Rapisterr/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4/rank.svg)](https://make.fun/bounty/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4)
[![reward](https://make.fun/badge/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4/Rapisterr/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4/reward.svg)](https://make.fun/bounty/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4?utm_source=github&utm_medium=readme&utm_campaign=u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4)

A trading bot for the [BTC Ledger bounty](https://make.fun/bounty/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4): it starts with 1 BTC of paper money and trades ETH, SOL and RAY against BTC on 15-minute candles, judged on the BTC it keeps times one minus its worst drawdown.

## How it works

`main.py` reads one JSON candle line per stdin line and answers each with
one JSON decision (`hold`, `buy`/`sell` with a percent of total holdings),
then exits on EOF. Fully deterministic — no randomness, no network, no
clock, no file I/O. All money is integer pBTC.

It is a disciplined trend follower: per asset it tracks a fast/slow EMA
crossover, 24h and 6h momentum, and a trailing stop off the peak close
since entry. It only enters on a confirmed trend, holds a third of total
holdings per asset, and exits on trend reversal, trailing stop, or a 2%
portfolio drawdown guard. RAY entries need confirmation from another
asset (RAY spikes alone are usually noise). See [STRATEGY.md](STRATEGY.md)
for the full rules.

## Backtest

Simulated with an exact integer replica of the house `btc-ledger` engine
(validated against the kit's own TypeScript replay):

- Practice window (house data, 2026-12-01–04): **score 1.028 BTC**
  (final 1.049 BTC, worst drawdown 1.96%, 3 trades)
- Nine other 72h windows: worst 0.988, mean 1.002

## Run it

```sh
python3 main.py < candles.ndjson
```

Each input line is `{"asset":"ETH"|"SOL"|"RAY","t":<close ms>,
"open":"…","high":"…","low":"…","close":"…","volume":"0"}` with prices
as decimal integer strings in pBTC per whole unit; each answer is one
line: `{"action":"hold"}` or `{"action":"buy","pct":N}` /
`{"action":"sell","pct":N}`.

## License

MIT
