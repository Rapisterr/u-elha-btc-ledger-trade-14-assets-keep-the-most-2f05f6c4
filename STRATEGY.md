# STRATEGY.md — BTC Ledger trend bot

## Goal
Maximise `Final BTC × (1 − worst drawdown)` on 72 hours of 15-minute
candles of ETH, SOL and RAY quoted in BTC. The bot starts with 1 BTC of
paper money, pays 0.3% per trade, and every order fills at the next
candle's open. The score punishes drawdown as hard as it rewards gains,
so the bot is built to sit out chop and only ride confirmed trends.

## How the bot decides
One decision per candle line, per asset, in the order the lines arrive
(ETH, SOL, RAY per step). All decisions are deterministic: no randomness,
no clock, no network. All money is integer pBTC; signals are floats.

**State kept per asset**
- Close history (pBTC per unit), fast EMA (16 candles = 4h) and slow EMA
  (24 candles = 6h).
- Position quantity, pending order, peak close since entry (trailing stop),
  last fill step/side (cooldown / minimum hold).

**Bookkeeping (mirrors the grader exactly)**
- The bot simulates its own fills: a buy decided on step *k* fills at the
  asset's next candle open, quantity `floor(floor(spend × 9970/10000) ×
  10^12 / open)`; a sell fills at the next open with proceeds after the
  0.3% fee. BTC available is reduced at decision time by pending buys, so
  an order is never rejected for insufficient BTC.
- Total holdings E = BTC balance + positions at latest closes (+ pending
  buys at after-fee value). Equity peak is tracked every line.

**Entry (per asset, target = 33% of total holdings)**
All of these must hold, after a 96-candle (24h) warm-up:
- Fast EMA above slow EMA by more than 0.4% (trend).
- 24h momentum (close vs 96 candles ago) above +1.5%.
- 6h momentum (close vs 24 candles ago) above +0.2% (+1% for RAY).
- RAY only: another asset's fast EMA must also be clearly above its slow
  EMA — RAY spikes alone are usually noise, so a RAY entry needs a broad
  alt move, not an idiosyncratic spike.
- No re-entry within 12 candles of a sell of the same asset.
- No new entries while equity is 2% or more below its peak (drawdown guard).

**Exit (target = 0, sell 100% so no dust is left behind)**
- Trailing stop: close more than 6% below the peak close since entry.
- Trend reversal: fast EMA below slow EMA by more than 0.2%, or 24h
  momentum below −0.5%, but only after holding at least 12 candles.
- Drawdown guard: equity 2% or more below its peak — exit everything.
- On the last step (287) the bot holds: orders there never fill.

**Position sizing**
- Each asset targets 33% of total holdings, so at most ~99% is invested.
- Trades are at least 20% of total holdings (the minimum the rules allow);
  smaller top-ups/trims are skipped rather than forced, which avoids
  buy/sell oscillation around the target.
- Sells use pct 100 to close the whole position: a pct computed from the
  position's value can leave a dust remainder that re-triggers a buy.

**Eligibility fallback**
At least one filled trade is required to rank. If no trade has filled by
step 240, the bot takes a minimum-size (20%) position in the asset with
the strongest 24h momentum, so the entry ranks even in a flat window.

## Backtests
Simulated with an exact integer replica of the house `btc-ledger` engine
(validated byte-identical against the kit's own TypeScript replay):
- Practice window (house data, 2026-12-01–04): **score 1.028 BTC**
  (final 1.049 BTC, worst drawdown 1.96%, 3 trades). The bot sat out the
  flat first three days and bought ETH, SOL and RAY into the final rally.
- Nine other 72h windows (Nov 8 – Dec 1, Binance data): worst 0.988,
  mean 1.002 — the bot loses little in flat/down windows and captures
  real trends when they appear.

## Limits
- The bot cannot short; in a sustained alt downtrend the best it can do
  is stay in BTC (plus the one minimum-size eligibility trade).
- Fills lag one candle, so very sharp reversals inside a single candle
  cannot be dodged; the trailing stop and drawdown guard cap the damage.
