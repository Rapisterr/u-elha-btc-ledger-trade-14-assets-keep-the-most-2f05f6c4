#!/usr/bin/env python3
"""BTC Ledger trend bot: trades ETH, SOL and RAY against BTC on 15-minute
candles. Reads one JSON candle line per stdin line, answers each with one
JSON decision line, exits on EOF. Fully deterministic: no randomness, no
network, no clock, no file I/O. All money is integer pBTC (10^-12 BTC).

Strategy (see STRATEGY.md): a disciplined trend follower. Per asset it
tracks a fast/slow EMA crossover, 24h and 6h momentum, and a trailing stop
off the peak close since entry. It only enters on a confirmed trend
(EMA crossover + 24h momentum + 6h momentum all positive), holds one
third of total holdings per asset, and exits on trend reversal, trailing
stop, or a portfolio drawdown guard (2% from the equity peak). RAY is
noisier than ETH/SOL, so a RAY entry also needs another asset's fast EMA
clearly above its slow EMA (a broad alt move, not an idiosyncratic spike).
If no trade has filled by step 240, it takes a minimum-size (20%)
position in the strongest asset so the entry ranks (at least one filled
trade is required). Orders fill at the next candle's open with a 0.3%
fee, so the bot simulates its own pending orders and balances exactly.
"""
import sys
import json

ASSETS = ['ETH', 'SOL', 'RAY']
PBTC = 10 ** 12
STEP_MS = 900000

# Tuned on the practice window (2026-12-01..04, house DEX data) and nine
# other 72h windows of ETH/BTC, SOL/BTC, RAY/BTC: practice score 1.028 BTC
# (final 1.049, worst drawdown 1.96%), worst window 0.988, mean 1.002.
PARAMS = dict(
    fast=16, slow=24, mom_n=96,
    enter_trend=0.004, enter_mom=0.015,
    enter_mom_ray=0.015, confirm_ray=True,
    enter_mom_s=0.002, enter_mom_s_ray=0.01, mom_s_n=24,
    exit_trend=-0.002, exit_mom=-0.005,
    trail=0.06, dd_soft=1.0, dd_hard=0.02,
    target_w=0.33, warmup_extra=0,
    min_hold=12, cooldown=12,
    break_n=0, break_margin=0.002,
    fallback_step=240, fallback_w=0.20,
)


class Bot:
    def __init__(self, params=None):
        p = dict(PARAMS)
        p.update(params or {})
        self.p = p
        self.closes = {a: [] for a in ASSETS}
        self.ema_f = {}
        self.ema_s = {}
        self.qty = {a: 0 for a in ASSETS}          # int 1e-12 units
        self.btc_avail = PBTC                       # BTC after deducting pending buy spends
        self.pending = {}                           # asset -> dict(side, amount, decided_t)
        self.pending_sell_qty = {a: 0 for a in ASSETS}
        self.latest = {}                            # asset -> latest close (int pBTC)
        self.peak_equity = PBTC
        self.peak_close = {a: 0.0 for a in ASSETS}  # peak close since entry (float pBTC)
        self.last_fill_step = {a: -10 ** 9 for a in ASSETS}
        self.last_side = {a: None for a in ASSETS}
        self.fills = 0  # filled orders of our own (need >= 1 to rank)
        self.first_t = None
        self.step_idx = -1

    def _ema(self, prev, x, span):
        k = 2.0 / (span + 1.0)
        return x if prev is None else prev + k * (x - prev)

    def equity(self):
        e = self.btc_avail
        for a, q in self.qty.items():
            if q > 0:
                e += q * self.latest[a] // PBTC
        # pending buys are worth ~their after-fee spend at latest close
        for a, o in self.pending.items():
            if o['side'] == 'buy':
                e += o['amount'] * 9970 // 10000
        return e

    def _cancel_stale(self, t):
        for a in list(self.pending):
            o = self.pending[a]
            if t > o['decided_t'] + STEP_MS:
                # missed its fill step (no candle) -> engine rejected it
                if o['side'] == 'buy':
                    self.btc_avail += o['amount']
                else:
                    self.pending_sell_qty[a] -= o['amount']
                del self.pending[a]

    def _apply_fill(self, asset, open_px, t, step):
        o = self.pending.get(asset)
        if o is None:
            return
        if o['side'] == 'buy':
            q = (o['amount'] * 9970 // 10000) * PBTC // open_px
            if q > 0:
                self.qty[asset] += q
                self.last_fill_step[asset] = step
                self.last_side[asset] = 'buy'
                self.fills += 1
            else:
                self.btc_avail += o['amount']  # zero-qty reject refunds
        else:
            q = o['amount']
            gross = q * open_px // PBTC
            self.btc_avail += gross * 9970 // 10000
            self.qty[asset] -= q
            self.pending_sell_qty[asset] -= q
            self.last_fill_step[asset] = step
            self.last_side[asset] = 'sell'
            self.fills += 1
        del self.pending[asset]

    def decide(self, line):
        """line: dict asset,t,open,high,low,close,volume (close/open ints pBTC).
        Returns a decision dict."""
        asset = line['asset']
        t = line['t']
        close = line['close']
        open_px = line['open']
        if self.first_t is None:
            self.first_t = t
        step = (t - self.first_t) // STEP_MS
        if step != self.step_idx:
            self.step_idx = step
        self._cancel_stale(t)
        self._apply_fill(asset, open_px, t, step)
        self.latest[asset] = close
        hist = self.closes[asset]
        hist.append(float(close))
        p = self.p
        # update EMAs
        self.ema_f[asset] = self._ema(self.ema_f.get(asset), float(close), p['fast'])
        self.ema_s[asset] = self._ema(self.ema_s.get(asset), float(close), p['slow'])
        # trailing peak for this asset
        if self.qty[asset] > 0:
            if float(close) > self.peak_close[asset]:
                self.peak_close[asset] = float(close)
        else:
            self.peak_close[asset] = float(close)
        # equity peak (step-close approximation: update on every line)
        e = self.equity()
        if e > self.peak_equity:
            self.peak_equity = e
        # last step: orders never fill
        if step >= 287:
            return {'action': 'hold'}
        warmup = max(p['slow'], p['mom_n']) + p['warmup_extra']
        if len(hist) <= warmup:
            return {'action': 'hold'}
        fast = self.ema_f[asset]
        slow = self.ema_s[asset]
        trend = fast / slow - 1.0
        mom = float(close) / hist[-1 - p['mom_n']] - 1.0
        dd = 1.0 - e / self.peak_equity
        # target weight: binary in/out per asset (the 20%-of-E minimum trade
        # size makes fine trims impossible, so positions are ~target_w or 0).
        target = 0.0
        holding = self.qty[asset] > 0
        steps_since_fill = step - self.last_fill_step[asset]
        if dd >= p['dd_hard']:
            target = 0.0
        elif holding:
            trail_hit = float(close) < self.peak_close[asset] * (1.0 - p['trail'])
            trend_exit = trend < p['exit_trend'] or mom < p['exit_mom']
            past_min_hold = steps_since_fill >= p['min_hold']
            if trail_hit or (trend_exit and past_min_hold):
                target = 0.0
            else:
                target = p['target_w']
        else:
            if dd < p['dd_soft']:
                breakout_ok = True
                if p['break_n'] > 0 and len(hist) > p['break_n']:
                    prev_high = max(hist[-1 - p['break_n']:-1])
                    breakout_ok = float(close) > prev_high * (1.0 + p['break_margin'])
                cooldown_ok = self.last_side[asset] != 'sell' or steps_since_fill >= p['cooldown']
                mom_s = float(close) / hist[-1 - p['mom_s_n']] - 1.0
                mom_thr = p['enter_mom_ray'] if asset == 'RAY' else p['enter_mom']
                mom_s_thr = p['enter_mom_s_ray'] if asset == 'RAY' else p['enter_mom_s']
                confirm_ok = True
                if p['confirm_ray'] and asset == 'RAY':
                    # RAY spikes alone are usually noise: require another
                    # asset's fast EMA to be clearly above its slow EMA
                    # (a broad alt move, not an idiosyncratic RAY spike)
                    confirm_ok = False
                    for a in ASSETS:
                        if a == 'RAY':
                            continue
                        if a in self.ema_f and a in self.ema_s:
                            tr = self.ema_f[a] / self.ema_s[a] - 1.0
                            if tr > 0.002:
                                confirm_ok = True
                                break
                if trend > p['enter_trend'] and mom > mom_thr and mom_s > mom_s_thr and breakout_ok and cooldown_ok and confirm_ok:
                    target = p['target_w']
            # eligibility fallback: if we have never traded and the window is
            # nearly over, take a minimum-size position in the strongest asset
            # so the entry ranks (needs >= 1 filled trade).
            if target == 0.0 and self.fills == 0 and step >= p['fallback_step'] and dd < p['dd_hard']:
                best = None
                best_mom = None
                for a in ASSETS:
                    h = self.closes[a]
                    if len(h) > p['mom_n'] and a in self.latest:
                        m = float(self.latest[a]) / h[-1 - p['mom_n']] - 1.0
                        if best_mom is None or m > best_mom:
                            best_mom = m
                            best = a
                if best == asset:
                    target = p['fallback_w']
        # convert target to an order
        cur_val = self.qty[asset] * close // PBTC  # pBTC at latest close
        tgt_val = int(target * e)
        if tgt_val > cur_val:
            spend = tgt_val - cur_val
            # must fit in available BTC
            spend = min(spend, self.btc_avail)
            if spend <= 0:
                return {'action': 'hold'}
            pct = int(round(100.0 * spend / e))
            if pct < 20:
                return {'action': 'hold'}
            pct = min(pct, 100)
            # re-check spend after rounding/clamping
            want = e * pct // 100
            if want > self.btc_avail:
                pct = self.btc_avail * 100 // e
                if pct < 20:
                    return {'action': 'hold'}
                want = e * pct // 100
            self.pending[asset] = {'side': 'buy', 'amount': want, 'decided_t': t}
            self.btc_avail -= want
            return {'action': 'buy', 'pct': pct}
        elif tgt_val < cur_val:
            want = cur_val - tgt_val
            pct = int(round(100.0 * want / e))
            if target == 0.0:
                # full exit: pct 100 always closes the whole position
                # (a pct from the position's value can leave dust behind,
                # which then re-triggers an immediate re-buy)
                pct = 100
            elif pct < 20:
                # a trim smaller than the minimum trade size: hold instead
                # of forcing a 20% sale (that caused buy/sell oscillation)
                return {'action': 'hold'}
            pct = min(pct, 100)
            left = self.qty[asset] - self.pending_sell_qty[asset]
            if left <= 0:
                return {'action': 'hold'}
            # mirror the engine: qty from pct, not from want
            want_eng = e * pct // 100
            q = want_eng * PBTC // close
            if q >= left:
                q = left
            if q <= 0:
                return {'action': 'hold'}
            self.pending[asset] = {'side': 'sell', 'amount': q, 'decided_t': t}
            self.pending_sell_qty[asset] += q
            return {'action': 'sell', 'pct': pct}
        return {'action': 'hold'}


def main():
    bot = Bot()
    out = sys.stdout
    last_t = None
    for raw in sys.stdin:
        raw = raw.strip()
        if not raw:
            continue
        try:
            line = json.loads(raw)
            asset = line['asset']
            close = int(line['close'])
            open_px = int(line['open'])
            high = int(line['high'])
            low = int(line['low'])
            t = int(line['t'])
        except (ValueError, KeyError, TypeError):
            out.write('{"action":"hold"}\n')
            out.flush()
            continue
        # Defensive: the engine sends one line per candle, with t never
        # going backwards (the three assets of one step share the same t).
        if asset not in ASSETS or close <= 0 or open_px <= 0 or high <= 0 or low <= 0:
            out.write('{"action":"hold"}\n')
            out.flush()
            continue
        if last_t is not None and t < last_t:
            out.write('{"action":"hold"}\n')
            out.flush()
            continue
        last_t = t
        d = bot.decide({'asset': asset, 't': t, 'open': open_px,
                        'high': high, 'low': low, 'close': close, 'volume': '0'})
        out.write(json.dumps(d, separators=(',', ':')) + '\n')
        out.flush()


if __name__ == '__main__':
    main()
