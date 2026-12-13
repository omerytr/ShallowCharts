"""Causal, UTC-aligned features from the verified ShallowCharts v3 day store."""
from datetime import date, datetime, time, timezone
from math import log1p
from pathlib import Path
import json

import polars as pl

STEP = 300
HOLD = 240
LATENCY = 1
BUCKET_USD = 10
WINDOWS = (15, 60, 300)


def _bars(seconds, width):
    # bucket t uses only seconds in [t-width,t). The store skips empty seconds.
    frame = seconds.filter(pl.col("ts") % STEP >= STEP - width)
    return frame.group_by("t").agg(
        pl.col("o").first(), pl.col("c").last(), pl.col("h").max(), pl.col("l").min(),
        pl.col("bv").sum(), pl.col("sv").sum(), pl.col("n").sum(),
        busiest=(pl.col("bv") + pl.col("sv")).max(),
        positive=(pl.col("bv") > pl.col("sv")).sum(),
        negative=(pl.col("bv") < pl.col("sv")).sum(),
        cvd_high=(pl.col("prior") + pl.col("dhi")).max() - pl.col("prior").first(),
        cvd_low=(pl.col("prior") + pl.col("dlo")).min() - pl.col("prior").first(),
    )


def _profiles(grid, price_scale):
    step = BUCKET_USD * price_scale
    rows = (grid.group_by("t", bucket=pl.col("p") // step)
            .agg(pl.col("b").sum(), pl.col("s").sum())
            .sort("t", "bucket"))
    profiles = {}
    for t, bucket, buy, sell in rows.iter_rows():
        profiles.setdefault(t, {})[bucket] = (buy, sell)
    return profiles


def footprint(rows, bar, price_scale):
    """Stack adjacent diagonal imbalances only across occupied neighboring buckets."""
    total = bar["bv"] + bar["sv"]
    high, low = bar["h"], bar["l"]
    step = BUCKET_USD * price_scale
    poc = min(rows, key=lambda k: (-sum(rows[k]), k))
    floor = max(max(pair) for pair in rows.values()) * 0.01
    up = down = longest_up = longest_down = 0
    prev = None
    bottom = top = concentration = 0.0
    for k, (buy, sell) in sorted(rows.items()):
        if prev is None or prev + 1 != k:
            up = down = 0
        strong_buy = buy >= 3 * max(floor, rows.get(k - 1, (0, 0))[1])
        strong_sell = sell >= 3 * max(floor, rows.get(k + 1, (0, 0))[0])
        up = up + 1 if strong_buy and not strong_sell else 0
        down = down + 1 if strong_sell and not strong_buy else 0
        longest_up, longest_down = max(longest_up, up), max(longest_down, down)
        prev = k
        center = (k + 0.5) * step
        if center <= low + (high - low) / 4:
            bottom += sell - buy
        if center >= high - (high - low) / 4:
            top += buy - sell
        concentration += ((buy + sell) / total) ** 2
    return {
        "poc_distance_bp": 10000 * (bar["c"] - (poc + 0.5) * step) / bar["c"],
        "poc_share": sum(rows[poc]) / total, "concentration": concentration,
        "lower_sell_pressure": bottom / total, "upper_buy_pressure": top / total,
        "stacked_buy": longest_up, "stacked_sell": longest_down,
    }


def build_features(seconds, grid, price_scale, qty_scale):
    """Return decision timestamps and two feature blocks. No forward prices here."""
    bucket = (pl.col("ts") // STEP + 1) * STEP
    seconds = seconds.sort("ts").with_columns(t=bucket).with_columns(
        prior=(pl.col("bv") - pl.col("sv")).cum_sum().shift(1).fill_null(0))
    profiles = _profiles(grid.with_columns(t=bucket), price_scale)
    windows = {w: {r["t"]: r for r in _bars(seconds, w).iter_rows(named=True)} for w in WINDOWS}
    signals = {}
    for t in sorted(windows[STEP]):
        if any(t not in windows[w] for w in WINDOWS):
            continue
        base, flow = {}, {}
        for w in WINDOWS:
            b = windows[w][t]
            vol = b["bv"] + b["sv"]
            delta = (b["bv"] - b["sv"]) / vol
            span = max(1, b["h"] - b["l"])
            move = (b["c"] - b["o"]) / span
            base.update({
                f"return_{w}": 10000 * (b["c"] / b["o"] - 1),
                f"range_{w}": 10000 * span / b["o"],
                f"close_location_{w}": (b["c"] - b["l"]) / span,
                f"volume_{w}": log1p(vol / qty_scale),
            })
            flow.update({
                f"delta_share_{w}": delta,
                f"cvd_peak_{w}": max(0, b["cvd_high"]) / vol,
                f"cvd_trough_{w}": min(0, b["cvd_low"]) / vol,
                f"active_balance_{w}": (b["positive"] - b["negative"]) / w,
                f"volume_burst_{w}": b["busiest"] / vol,
                f"agg_trade_count_{w}": log1p(b["n"]),
                f"absorption_proxy_{w}": delta * (1 - abs(move)),
                f"flow_price_conflict_{w}": delta * move,
            })
        flow.update(footprint(profiles[t], windows[STEP][t], price_scale))
        signals[t] = (base, flow)
    return signals


def day_samples(folder: Path):
    day = date.fromisoformat(folder.name)
    start = int(datetime.combine(day, time.min, timezone.utc).timestamp())
    meta = json.loads((folder / "meta.json").read_text(encoding="utf-8"))
    if (meta["format"], meta["day"], meta["symbol"]) != (3, day.isoformat(), "BTCUSDT"):
        raise ValueError(f"Expected a BTCUSDT v3 day at {folder}")
    seconds = pl.read_parquet(folder / "seconds.parquet").sort("ts")
    grid = pl.read_parquet(folder / "grid.parquet")
    for frame, b, s in ((seconds, "bv", "sv"), (grid, "b", "s")):
        if (frame[b].sum(), frame[s].sum(), frame["n"].sum()) != (
                meta["buy_units"], meta["sell_units"], meta["trades"]):
            raise ValueError(f"Bad volume totals for {day}")
        if frame["ts"].min() < start or frame["ts"].max() >= start + 86400:
            raise ValueError(f"Unexpected timestamps for {day}")
    if (seconds["ts"].n_unique() != seconds.height or seconds["ts"][0] > start + 60
            or seconds["ts"][-1] < start + 86340):
        raise ValueError(f"Duplicate seconds or incomplete day: {day}")
    ps = 10 ** meta["price_decimals"]
    signals = build_features(seconds, grid, ps, 10 ** meta["qty_decimals"])
    opens = dict(seconds.select("ts", "o").iter_rows())
    samples = []
    for t, (base, flow) in signals.items():
        if t + LATENCY + HOLD >= start + 86400:
            continue
        # A fill proxy is the first print in/after the specified UTC second.
        # Fail the entire run if no nearby print exists, never cherry-pick labels.
        def fill(target):
            for tick in range(target, target + 10):
                if tick in opens:
                    return tick, opens[tick] / ps
            raise ValueError(f"Missing execution proxy at {target} for {day}")
        entry_ts, entry = fill(t + LATENCY)
        exit_ts, exit_price = fill(t + LATENCY + HOLD)
        samples.append(dict(t=t, entry_ts=entry_ts, exit_ts=exit_ts, entry=entry, exit=exit_price,
                            base=base, flow=flow, y=10000 * (exit_price / entry - 1)))
    if not samples:
        raise ValueError(f"No usable windows for {day}")
    return samples, meta["trades"]
