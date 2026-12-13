"""Stream a Binance USD-M BTCUSDT aggTrades month. Keep a compact footprint and sample table."""
import argparse
import calendar
import hashlib
import io
import json
from datetime import datetime, timezone
from pathlib import Path
from zipfile import ZipFile

import polars as pl

from .features import HOLD, LATENCY, STEP, build_features

PRICE = 10000


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def read_days(path):
    # Read bounded blocks without extracting a multi-GB CSV or splitting a line.
    expected = ["agg_trade_id", "price", "quantity", "first_trade_id", "last_trade_id",
                "transact_time", "is_buyer_maker"]
    with ZipFile(path) as z, z.open(path.stem + ".csv") as src:
        if src.readline().decode().strip().split(",") != expected:
            raise ValueError("Unexpected Binance aggTrades header")
        pending, current = [], None
        while block := src.read(16 << 20):
            if not block.endswith(b"\n"):
                block += src.readline()
            df = pl.read_csv(io.BytesIO(block), has_header=False,
                schema={"id": pl.Int64, "price": pl.Float64, "qty": pl.Float64,
                        "first": pl.Int64, "last": pl.Int64, "ms": pl.Int64, "sell": pl.Boolean})
            if sum(df.null_count().row(0)) or df.filter(
                ~pl.col("qty").is_finite() | ~pl.col("price").is_finite() |
                (pl.col("price") <= 0) | (pl.col("qty") <= 0) |
                (pl.col("last") < pl.col("first")) |
                ((pl.col("price") * PRICE - (pl.col("price") * PRICE).round()).abs() > 1e-5) |
                ((pl.col("qty") * 1000 - (pl.col("qty") * 1000).round()).abs() > 1e-5)
            ).height:
                raise ValueError("Invalid price, quantity or trade range")
            df = df.select("id", "ms", "sell", p=(pl.col("price") * PRICE).round().cast(pl.Int64),
                           q=(pl.col("qty") * 1000).round().cast(pl.Int64),
                           day=pl.col("ms") // 86400000)
            for part in df.partition_by("day", maintain_order=True):
                d = part["day"][0]
                if pending and d != current:
                    yield current, pl.concat(pending)
                    pending = []
                current = d
                pending.append(part)
        if pending:
            yield current, pl.concat(pending)


def summarize(df):
    t = df.with_columns(ts=pl.col("ms") // 1000,
        signed=pl.when(pl.col("sell")).then(-pl.col("q")).otherwise(pl.col("q")))
    buy = pl.col("q").filter(~pl.col("sell")).sum()
    sell = pl.col("q").filter(pl.col("sell")).sum()
    seconds = t.group_by("ts", maintain_order=True).agg(
        o=pl.col("p").first(), h=pl.col("p").max(), l=pl.col("p").min(), c=pl.col("p").last(),
        bv=buy, sv=sell, n=pl.len(), dhi=pl.col("signed").cum_sum().max(),
        dlo=pl.col("signed").cum_sum().min())
    # Store each five-minute footprint at $10 spacing, plus first/last execution times.
    grid = (t.group_by(ts=pl.col("ts") // STEP * STEP, p=pl.col("p") // (10 * PRICE) * (10 * PRICE))
            .agg(b=buy, s=sell, n=pl.len(), first_ms=pl.col("ms").min(), last_ms=pl.col("ms").max())
            .sort("ts", "p"))
    if (grid["b"].sum(), grid["s"].sum(), grid["n"].sum()) != (
            seconds["bv"].sum(), seconds["sv"].sum(), df.height):
        raise ValueError("Footprint conservation failed")
    return seconds, grid


def samples(seconds, grid, end):
    blocks = build_features(seconds, grid, PRICE, 1000)
    opens = dict(seconds.select("ts", "o").iter_rows())
    present = {s // 60 for s in opens}
    out = []
    for t, (base, flow) in blocks.items():
        if t + LATENCY + HOLD + 9 >= end:
            continue
        if not all(m in present for m in range(t // 60 - 5, t // 60 + 5)):
            continue
        def tick(at):
            return next((i for i in range(at, at + 10) if i in opens), None)
        a, b = tick(t + LATENCY), tick(t + LATENCY + HOLD)
        if a is None or b is None:
            continue
        out.append(dict(t=t, **base, **flow, entry_ts=a, exit_ts=b, entry=opens[a]/PRICE,
                        exit=opens[b]/PRICE, y_bp=(opens[b] / opens[a] - 1) * 10000))
    return pl.DataFrame(out)


def process(path, out):
    month = path.stem.removeprefix("BTCUSDT-aggTrades-")
    start = datetime.strptime(month, "%Y-%m").replace(tzinfo=timezone.utc)
    first_day = int(start.timestamp()) // 86400
    days = calendar.monthrange(start.year, start.month)[1]
    if path.name != f"BTCUSDT-aggTrades-{month}.zip":
        raise ValueError("BTCUSDT only")
    sha = digest(path)
    check = path.with_suffix(".zip.CHECKSUM")
    if check.exists() and sha != check.read_text().split()[0].lower():
        raise ValueError("Publisher checksum mismatch")
    target = out / month
    target.mkdir(parents=True, exist_ok=False)
    stats = []
    for d, df in read_days(path):
        if d != first_day + len(stats) or (df["ms"].diff() < 0).any():
            raise ValueError("Calendar or timestamp order mismatch")
        if (df["id"].diff() != 1).any() or (stats and df["id"][0] != stats[-1]["last"] + 1):
            raise ValueError(f"Aggregate ID gap on day {d}")
        secs, grid = summarize(df)
        data = samples(secs, grid, (d + 1) * 86400)
        day = datetime.fromtimestamp(d * 86400, timezone.utc).date().isoformat()
        minute = secs.group_by(ts=pl.col("ts") // 60 * 60, maintain_order=True).agg(
            pl.col("o").first(), pl.col("h").max(), pl.col("l").min(), pl.col("c").last(),
            pl.col("bv").sum(), pl.col("sv").sum())
        absent = sorted(set(range(d * 1440, (d + 1) * 1440)) - set(minute["ts"] // 60))
        for file, frame in [("samples", data), ("profile", grid), ("minute", minute)]:
            frame.write_parquet(target / f"{file}-{day}.parquet", compression="zstd")
        stats.append(dict(day=day, trades=df.height, first=df["id"][0], last=df["id"][-1],
                          samples=data.height, missing=287 - data.height,
                          missing_minutes=[m * 60 for m in absent]))
        print(day, df.height, data.height, flush=True)
    if len(stats) != days:
        raise ValueError("Incomplete month")
    (target / "manifest.json").write_text(json.dumps(dict(source=path.name, sha256=sha,
        publisher_checksum=check.exists(), days=stats), indent=2), encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archives", type=Path, nargs="+")
    parser.add_argument("--out", type=Path, default=Path("data/shallowflow/tape"))
    args = parser.parse_args()
    for archive in args.archives:
        process(archive, args.out)
