"""Build separate minute-flow and footprint training tables from local Binance archives."""
import argparse
import calendar
from datetime import datetime, timezone
import io
import json
from pathlib import Path
from zipfile import ZipFile

import polars as pl

from .tape import PRICE, digest

c = pl.col


def unix(day):
    return int(datetime.fromisoformat(day).replace(tzinfo=timezone.utc).timestamp())


def minutes(path):
    month = path.stem.removeprefix("BTCUSDT-1m-")
    day = datetime.strptime(month, "%Y-%m")
    start = unix(f"{month}-01")
    count = 1440 * calendar.monthrange(day.year, day.month)[1]
    if path.name != f"BTCUSDT-1m-{month}.zip":
        raise ValueError("Unexpected symbol or timeframe")
    sidecar = path.with_suffix(".zip.CHECKSUM")
    if sidecar.exists() and digest(path) != sidecar.read_text().split()[0].lower():
        raise ValueError("Publisher checksum mismatch")
    with ZipFile(path) as z:
        df = pl.read_csv(io.BytesIO(z.read(path.stem + ".csv")))
    if (df.height != count or df["open_time"][0] != start * 1000 or
            (df["open_time"].diff() != 60000).any() or sum(df.null_count().row(0))):
        raise ValueError(f"Missing or unordered minutes in {month}")
    df = df.select((c("open_time") // 1000).alias("ts"), "open", "high", "low", "close",
        "volume", "quote_volume", "count", buy=c("taker_buy_volume"),
        sell=c("volume") - c("taker_buy_volume"), buy_quote=c("taker_buy_quote_volume"))
    if not df.select(pl.all_horizontal(pl.all().is_finite()).all()).item() or df.filter(
        (c("low") <= 0) | (c("high") < pl.max_horizontal("open", "close")) |
        (c("low") > pl.min_horizontal("open", "close")) |
        (c("buy") < 0) | (c("sell") < -1e-9) | (c("count") < 1) |
        (c("volume") <= 0) | (c("buy_quote") < 0) | (c("buy_quote") > c("quote_volume")) |
        (c("quote_volume") / c("volume") < c("low") - 0.01) |
        (c("quote_volume") / c("volume") > c("high") + 0.01)).height:
        raise ValueError(f"Invalid bars in {month}")
    return df.with_columns(delta=c("buy") - c("sell"))


def minute_signals(df):
    # At decision t the last available bar opened at t-60 and has just closed.
    expr = []
    for w in (1, 5, 15, 60):
        start = c("open").shift(w - 1)
        hi, lo = c("high").rolling_max(w), c("low").rolling_min(w)
        volume = c("volume").rolling_sum(w)
        signed = c("delta").rolling_sum(w)
        close = c("close")
        span = (hi - lo).clip(lower_bound=0.01)
        ret = 10000 * (close / start - 1)
        profile = {
            "price_return": ret, "price_range": 10000 * span / start,
            "price_location": (close - lo) / span, "price_log_volume": volume.log1p(),
            "flow_delta": signed, "flow_delta_share": signed / volume,
            "flow_taker_pressure": (2 * c("buy_quote") - c("quote_volume")).rolling_sum(w)
                / c("quote_volume").rolling_sum(w),
            "flow_vwap_distance": 10000 * (close * volume / c("quote_volume").rolling_sum(w) - 1),
            "flow_count": c("count").rolling_sum(w).log1p(),
            "flow_avg_size": volume / c("count").rolling_sum(w),
            "flow_response": signed / volume * (close - start) / span,
            "flow_stalled": signed / volume * (1 - (close - start).abs() / span),
        }
        expr.extend(v.alias(f"{k}_{w}m") for k, v in profile.items())
    return df.select((c("ts") + 60).alias("t"), *expr)


def minute_samples(df):
    # Wait one full minute before the entry proxy, exit four minutes later.
    return (minute_signals(df).with_columns(
        entry_ts=c("t") + 60, exit_ts=c("t") + 300,
        entry=df["open"].shift(-2), exit=df["open"].shift(-6))
        .filter(c("t") % 300 == 0).drop_nulls()
        .with_columns(y_bp=10000 * (c("exit") / c("entry") - 1)))


def partition(df, valid, test):
    if not valid < test:
        raise ValueError("Validation must precede test")
    # Drop all labels straddling a split. Historical inputs may cross into a later fold.
    return (df.filter(~(((c("t") < valid) & (c("exit_ts") >= valid)) |
                        ((c("t") < test) & (c("exit_ts") >= test))))
            .with_columns(split=pl.when(c("t") < valid).then(pl.lit("train"))
                          .when(c("t") < test).then(pl.lit("validation")).otherwise(pl.lit("test"))))


def publish(df, folder, name, valid, test):
    df = partition(df, valid, test)
    features = [n for n in df.columns if n not in {"t", "entry_ts", "exit_ts", "entry", "exit", "y_bp", "split"}]
    counts = {p: df.filter(c("split") == p).height for p in ("train", "validation", "test")}
    if not all(counts.values()) or not df["t"].is_sorted() or df["t"].n_unique() != df.height:
        raise ValueError(f"Invalid split in {name}")
    if (sum(df.null_count().row(0)) or not df.select(
            pl.all_horizontal(pl.exclude("split").is_finite()).all()).item()
            or df.filter((c("entry_ts") <= c("t")) | (c("exit_ts") <= c("entry_ts"))).height):
        raise ValueError("Invalid predictors or execution order")
    df.write_parquet(folder / f"{name}.parquet", compression="zstd")
    return dict(rows=df.height, splits=counts, features=features)


def assemble(paths, tape_root, out, valid, test):
    paths = sorted(paths)
    bars = pl.concat([minutes(p) for p in paths])
    if (bars["ts"].diff() != 60).any():
        raise ValueError("Duplicate month or missing calendar interval")
    manifests = [json.loads(p.read_text()) for p in sorted(tape_root.glob("*/manifest.json"))]
    days = [d for m in manifests for d in m["days"]]
    if not days or any(a["last"] + 1 != b["first"] or unix(b["day"]) - unix(a["day"]) != 86400
                       for a, b in zip(days, days[1:])):
        raise ValueError("Non-contiguous tape months")
    def frames(name):
        return pl.read_parquet([tape_root / d["day"][:7] / f"{name}-{d['day']}.parquet" for d in days])
    tape = frames("minute").sort("ts")
    if tape["ts"].n_unique() != tape.height:
        raise ValueError("Duplicate tape minute")
    ref = bars.filter(c("ts").is_between(unix(days[0]["day"]), unix(days[-1]["day"]) + 86399))
    if ref.height != 1440 * len(days):
        raise ValueError("Missing reference minutes")
    compare = ref.join(tape, on="ts", how="left").with_columns(
        volume_error=((c("bv")+c("sv"))/1000 - c("volume")).abs(),
        buy_error=(c("bv")/1000 - c("buy")).abs(),
        close_error=(c("c")/PRICE - c("close")).abs())
    # Flag materially different minutes. Do not impute missing order flow from bars.
    flags = compare.filter(c("bv").is_null() | (c("volume_error") > 0.01 * c("volume")) |
                           (c("close_error") > 0.1 + 1e-7) | (c("buy_error") > 0.01 * c("volume")))
    affected = {ts // 300 * 300 + offset for ts in flags["ts"] for offset in (0, 300)}
    examples = frames("samples").sort("t")
    clean = examples.filter(~c("t").is_in(sorted(affected)))
    # Context contains no next-bar prices, realized returns or quality flags.
    context = minute_signals(bars).filter(c("t") % 300 == 0)
    context = context.select("t", *[n for n in context.columns if n.endswith(("_15m", "_60m"))])
    clean = clean.join(context, on="t", how="left", validate="1:1").sort("t")
    clean = clean.select(pl.exclude("entry_ts", "exit_ts", "entry", "exit", "y_bp"),
                         "entry_ts", "exit_ts", "entry", "exit", "y_bp")
    profiles = frames("profile").sort("ts", "p").select(
        "ts", price_lo_usdt=c("p") / PRICE, buy_btc=c("b") / 1000,
        sell_btc=c("s") / 1000, agg_count=c("n"), first_ms="first_ms", last_ms="last_ms")
    out.mkdir(parents=True, exist_ok=False)
    bars.write_parquet(out / "minutes.parquet", compression="zstd")
    profiles.write_parquet(out / "footprints.parquet", compression="zstd")
    flags.write_csv(out / "audit_flags.csv")
    report = dict(symbol="BTCUSDT", market="Binance USD-M perpetual", time_zone="UTC",
        minutes=bars.height, calendar_days=bars.height//1440, from_ts=bars["ts"][0], through_ts=bars["ts"][-1],
        validation_from=valid, test_from=test, tape_days=len(days), agg_trades=sum(d["trades"] for d in days),
        tape_missing_minutes=compare["bv"].null_count(), flagged_minutes=flags.height,
        tape_samples_before_audit=examples.height, tape_excluded_by_audit=examples.height-clean.height,
        price_buckets=profiles.height, tape_sources=manifests,
        kline_sources=[dict(file=p.name, sha256=digest(p), publisher_checksum=p.with_suffix(".zip.CHECKSUM").exists())
                       for p in paths],
        minute_flow=publish(minute_samples(bars), out, "minute_flow", valid, test),
        tape_flow=publish(clean, out, "tape_flow", valid, test))
    report["checksums"] = {p.name: digest(p) for p in sorted(out.iterdir())}
    (out/"manifest.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print({k:v for k,v in report.items() if not isinstance(v,(list,dict))})
    for key in ("minute_flow", "tape_flow"):
        print(key, report[key]["splits"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archives", type=Path, required=True)
    parser.add_argument("--tape", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--valid", required=True)
    parser.add_argument("--test", required=True)
    a = parser.parse_args()
    assemble(list(a.archives.glob("BTCUSDT-1m-????-??.zip")), a.tape, a.output, unix(a.valid), unix(a.test))
