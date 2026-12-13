"""Causal BTCUSDT setup detection from completed five-minute footprints and minute bars."""
from collections import defaultdict
from math import log1p

import numpy as np

BAR = 300
STEP = 10.0
HISTORY = 12
SETUPS = ("failed_auction", "absorption", "continuation")


def profile(rows):
    """Prior POC and contiguous 70% value area. Resolve ties toward the lower bucket."""
    volumes = defaultdict(float)
    for ladder in rows:
        for tick, (buy, sell) in ladder.items():
            volumes[tick] += buy + sell
    left = right = poc = min(volumes, key=lambda k: (-volumes[k], k))
    bottom, top = min(volumes), max(volumes)
    target, filled = .7 * sum(volumes.values()), volumes[poc]
    while filled < target and (left > bottom or right < top):
        if right == top or (left > bottom and volumes[left-1] >= volumes[right+1]):
            left -= 1
            filled += volumes[left]
        else:
            right += 1
            filled += volumes[right]
    return (poc+.5)*STEP, left*STEP, (right+1)*STEP


def stacks(ladder):
    """Compare traded sides at adjacent $10 levels. Empty neighbors cannot confirm."""
    best_up = best_down = up = down = 0
    prev = None
    floor = .01 * max(max(pair) for pair in ladder.values())
    for k in sorted(ladder):
        if prev is None or prev+1 != k:
            up = down = 0
        buy, sell = ladder[k]
        a = k-1 in ladder and buy >= 3*max(ladder[k-1][1], floor)
        b = k+1 in ladder and sell >= 3*max(ladder[k+1][0], floor)
        up = up + 1 if a and not b else 0
        down = down + 1 if b and not a else 0
        best_up, best_down = max(best_up, up), max(best_down, down)
        prev = k
    return best_up, best_down


def summarize(block, ladder):
    """Input columns are open, high, low, close, volume, quote_volume and signed volume."""
    return dict(o=block[0,0], h=block[:,1].max(), l=block[:,2].min(), c=block[-1,3],
                volume=block[:,4].sum(), quote=block[:,5].sum(), delta=block[:,6].sum(),
                last_delta=block[-1,6]/block[-1,4], ladder=ladder)


def detect(history, now):
    """Pure decision function. History ends just before the signal candle opens."""
    if len(history) != HISTORY:
        raise ValueError("Need one full prior hour")
    poc, val, vah = profile([b["ladder"] for b in history])
    hi, lo = max(b["h"] for b in history), min(b["l"] for b in history)
    close, op, high, low = (now[k] for k in ("c","o","h","l"))
    span = max(high-low, .1)
    total = sum(b["volume"] for b in history)
    vwap = sum(b["quote"] for b in history)/total
    atr = max(.1, sum(b["h"]-b["l"] for b in history)/HISTORY)
    path = [history[0]["o"]] + [b["c"] for b in history]
    displacement = path[-1]-path[0]
    trend = displacement/max(.1, sum(abs(b-a) for a,b in zip(path,path[1:])))
    directional = abs(trend) >= .35
    relative = now["volume"] * HISTORY/total
    delta = now["delta"]/now["volume"]
    up, down = stacks(now["ladder"])
    cvd = np.cumsum([b["delta"] for b in history])
    cvd_end = cvd[-1] + now["delta"]
    choices = []
    for side in (1,-1):
        long = side == 1
        extreme = low if long else high
        boundary = lo if long else hi
        near = val if long else vah
        far = vah if long else val
        position = ((close-low) if long else (high-close))/span
        sweep = side*(extreme-boundary) < 0
        reclaimed = side*(close-boundary) > 0
        pressure = side * delta
        body = side*(close-op)/span
        stack, opposite = (up,down) if long else (down,up)
        # Compare running delta at this close to the prior close of the hour's price extreme.
        pivot = np.argmin([b["l"] for b in history]) if long else np.argmax([b["h"] for b in history])
        divergence = sweep and side*(cvd_end-cvd[pivot]) > 0
        absorbed = relative >= 1.25 and pressure <= -.10 and position >= .60 and body >= 0
        trapped = sweep and reclaimed and pressure < 0 and side * now["last_delta"] > 0
        value_reclaim = side*(extreme-near) <= 0 and side*(close-near) > 0
        aligned = side*trend >= .35 and side*(path[-1]-vwap) >= 0
        breaks = side*(close-far) > 0 and side*(extreme-far) <= 0
        # A location, regime and at least one order-flow confirmation must coincide.
        fade_ok = not directional or side*trend > 0
        if fade_ok and sweep and reclaimed and position >= .55 and (divergence or trapped or absorbed or stack >= 3):
            kind = "failed_auction"
        elif fade_ok and value_reclaim and absorbed and side*(poc-close) > 0:
            kind = "absorption"
        elif aligned and breaks and pressure >= .10 and stack >= 3 and position >= .60:
            kind = "continuation"
        else:
            continue
        f = dict(is_continuation=int(kind=="continuation"), is_absorption=int(kind=="absorption"),
                 trend=side*trend, directional=int(directional), prior_range=(hi-lo)/atr,
                 volatility_bp=1e4*atr/close, range_ratio=span/atr, volume_ratio=log1p(relative),
                 close_location=position, body=body, vwap_gap=side*(close-vwap)/atr,
                 poc_gap=side*(poc-close)/atr, value_width=(vah-val)/atr,
                 value_reclaim=int(value_reclaim), sweep=int(sweep), overshoot=side*(boundary-extreme)/atr,
                 delta=pressure, delta_last=side*now["last_delta"], prior_delta=side*cvd[-1]/total,
                 cvd_change=side*(cvd_end-cvd[pivot])/total, divergence=int(divergence),
                 absorbed=int(absorbed), trapped=int(trapped), stack=stack, opposing_stack=opposite)
        choices.append(dict(setup=kind, side=side, prior_poc=poc, prior_val=val, prior_vah=vah,
                            stop_bp=max(15.,1.25*f["volatility_bp"]), **f))
    return choices[0] if len(choices)==1 else None


def scan(bars, ladders, flagged, begin, end):
    """Check only flags available at decision time. Never condition on outcome-period quality."""
    times = bars["ts"].to_numpy()
    if np.any(np.diff(times) != 60):
        raise ValueError("Missing minute")
    prices = bars.select("open","high","low","close","volume","quote_volume","delta").to_numpy()
    start = int(times[0])
    if start % BAR or (prices[:,4] <= 0).any():
        raise ValueError("Bad volume or alignment")
    history, events = [], []
    audit = dict(decisions=0, missing_history=0, flagged_input=0, eligible=0, setups=0)
    for i in range(0, len(prices)-4, 5):
        t = start+(i+5)*60
        if t >= end:
            break
        ladder = ladders.get(t-BAR)
        now = summarize(prices[i:i+5], ladder) if ladder else None
        if t >= begin:
            audit["decisions"] += 1
            if len(history) < HISTORY or now is None or any(b is None for b in history):
                audit["missing_history"] += 1
            elif any(t-j*BAR in flagged for j in range(1, HISTORY+2)):
                audit["flagged_input"] += 1
            else:
                audit["eligible"] += 1
                event = detect(history, now)
                if event is not None:
                    audit["setups"] += 1
                    events.append(dict(t=t, **event))
        history = (history+[now])[-HISTORY:]
    return events, audit
