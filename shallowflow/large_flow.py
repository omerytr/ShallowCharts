"""Causal minute summaries of USD-M BTCUSDT aggregate prints. No customer IDs."""
import argparse
from datetime import datetime, timezone
from pathlib import Path
import json

import numpy as np
import polars as pl

from .tape import PRICE, digest, read_days

PCTL = .999
DAY = 86400


def minute_summary(frame, cutoff):
    """Use a threshold known *before* the first record of this UTC day."""
    ms = frame["ms"].to_numpy()
    if not len(ms) or np.any(np.diff(ms) < 0) or np.any(np.diff(frame["id"].to_numpy()) != 1):
        raise ValueError("Trade timestamp or ID discontinuity")
    price = frame["p"].to_numpy() / PRICE
    value = price * frame["q"].to_numpy() / 1000
    sign = np.where(frame["sell"].to_numpy(), -1., 1.)
    # Only the caller can forward this quantile to tomorrow. It is never used today.
    tomorrow = float(np.quantile(value, PCTL, method="higher"))
    start = int(ms[0] // 86400000) * DAY
    minute = ((ms // 1000 - start) // 60).astype(np.int32)
    if minute[-1] >= 1440 or not np.isfinite(value).all() or value.min() <= 0:
        raise ValueError("Invalid day or notional")
    ts = start + 60*np.arange(1440)
    secs = ms // 1000 - start
    first = np.searchsorted(ms, (ts + 1)*1000)
    ii = np.minimum(first, len(ms)-1)
    executable = (first < len(ms)) & (ms[ii] < (ts+11)*1000)
    def totals(w):
        return np.bincount(minute, weights=w, minlength=1440)
    turnover = totals(value)
    net = totals(value*sign)
    qty = totals(frame["q"].to_numpy()) / 1000
    if cutoff is None:
        return None, tomorrow
    if not np.isfinite(cutoff) or cutoff <= 0:
        raise ValueError("Invalid threshold")
    big = value >= cutoff
    big_amount = value[big]
    big_min = minute[big]
    big_sign = sign[big]
    big_sec = secs[big]
    def large(w):
        return np.bincount(big_min, weights=w, minlength=1440)
    top = np.zeros(1440)
    np.maximum.at(top, big_min, big_amount)
    bursts = np.bincount(big_sec, weights=big_amount, minlength=DAY).reshape(1440,60)
    f = pl.DataFrame(dict(ts=ts, cutoff=np.full(1440,cutoff), turnover=turnover, net=net,
        vwap=np.divide(turnover, qty, out=np.zeros(1440), where=qty>0),
        large_usdt=large(big_amount), large_net=large(big_amount*big_sign),
        large_count=large(np.ones(len(big_amount))).astype(np.int32), largest=top,
        large_seconds=np.count_nonzero(bursts,axis=1), peak_second=bursts.max(axis=1),
        large_cross=large(big_amount*price[big]), # notional-weighted execution price numerator
        final_net=large(big_amount*big_sign*(big_sec%60>=45)),
        last15=totals(value*sign*(secs%60>=45)),
        prints=np.bincount(minute,minlength=1440),
        proxy=np.where(executable,price[ii],np.nan), proxy_ms=np.where(executable,ms[ii],-1)))
    return f,tomorrow


def build(raw, dataset, dest, include_test=False):
    meta = json.loads((dataset/"manifest.json").read_text(encoding="utf-8"))
    before = meta["through_ts"]+60 if include_test else meta["test_from"]
    cutoff, last_id, last_day = None, None, None
    frames, audit = [], []
    for src in meta["tape_sources"]:
        name=src["source"]
        t0=int(datetime.fromisoformat(src["days"][0]["day"]).replace(tzinfo=timezone.utc).timestamp())
        if t0>=before:
            continue
        path=raw/name
        if digest(path)!=src["sha256"]:
            raise ValueError(f"Unexpected source hash: {name}")
        for d,frame in read_days(path):
            if d*DAY >= before:
                break
            day=datetime.fromtimestamp(d*DAY,timezone.utc).date().isoformat()
            record=src["days"][d-(t0//DAY)]
            if (record["day"]!=day or record["trades"]!=frame.height or
                record["first"]!=frame["id"][0] or record["last"]!=frame["id"][-1] or
                (last_day is not None and (d!=last_day+1 or frame["id"][0]!=last_id+1))):
                raise ValueError(f"Incomplete archive day {day}")
            result, nxt = minute_summary(frame,cutoff)
            audit.append(dict(day=day,prints=frame.height,cutoff=cutoff,large_count=(
                int(result["large_count"].sum()) if result is not None else None)))
            if result is not None:
                frames.append(result)
            print(day,frame.height,"warmup" if cutoff is None else round(cutoff,1),flush=True)
            cutoff,last_id,last_day=nxt,frame["id"][-1],d
            del frame
    if not frames or (last_day+1)*DAY!=before:
        raise ValueError("Missing archive coverage")
    dest.mkdir(parents=True,exist_ok=False)
    merged=pl.concat(frames)
    merged.write_parquet(dest/"flow.parquet",compression="zstd")
    info=dict(days=audit, next_cutoff=cutoff, before=before, quantile=PCTL,
              sources=[s["sha256"] for s in meta["tape_sources"] if s["days"][0]["day"]<=audit[-1]["day"]],
              sha256=digest(dest/"flow.parquet"))
    (dest/"flow.json").write_text(json.dumps(info,indent=2),encoding="utf-8")
    print(merged.shape,merged["large_count"].sum())


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    for key in ("raw","dataset","dest"):
        p.add_argument(key,type=Path)
    p.add_argument("--include-test",action="store_true")
    args=p.parse_args()
    build(args.raw,args.dataset,args.dest,args.include_test)
