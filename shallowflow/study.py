"""Offline two-stage comparison. Freeze validation choices before unlocking test."""
import argparse
import hashlib
import json
from pathlib import Path

import numpy as np
import polars as pl

from .sequence import fit_sequence, forecast, sequences
from . import boost

TABLES = ("tape_flow", "minute_flow")
COST = 12.0
NEURAL = ("TCN", "Transformer")


def save(path, obj):
    path.write_text(json.dumps(obj, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load(root, name, stage):
    meta = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    path = root / (name + ".parquet")
    if sha(path) != meta["checksums"][path.name]:
        raise ValueError("Dataset hash mismatch")
    features = meta[name]["features"]
    if set(features) & {"t","entry_ts","exit_ts","entry","exit","y_bp","split"}:
        raise ValueError("Outcome or metadata column in features")
    src = pl.scan_parquet(path)
    if stage != "test":
        src = src.filter(pl.col("split") != "test")
    data = src.collect().sort("t")
    n, nv = [meta[name]["splits"][p] for p in ("train", "validation")]
    split = data["split"].to_list()
    expected = ["train"]*n + ["validation"]*nv
    if stage == "test":
        expected += ["test"]*meta[name]["splits"]["test"]
    if split != expected or (data["entry_ts"] - data["exit_ts"].shift()).min() <= 0:
        raise ValueError("Split or position overlap")
    if data["exit_ts"][n-1] >= meta["validation_from"] or data["exit_ts"][n+nv-1] >= meta["test_from"]:
        raise ValueError("Boundary leak")
    x = data.select(features).to_numpy().astype(np.float32)
    y = data["y_bp"].to_numpy().astype(np.float64)
    if not np.isfinite(x).all() or not np.isfinite(y).all():
        raise ValueError("Non-finite training data")
    plain = [i for i,k in enumerate(features) if k.startswith(
        ("price_", "volume_", "close_location_", "return_", "range_"))
        and not k.startswith("volume_burst_")]
    return data, features, plain, x, y, n, n+nv


def deep(root, folder, table):
    data, names, plain, x, y, n, end = load(root, table, "validation")
    folder.mkdir(parents=True, exist_ok=False)
    mean = x[:n].mean(axis=0, dtype="d").astype("f")
    stdev = x[:n].std(axis=0, dtype="d").clip(1e-6).astype("f")
    np.savez(folder/"scale.npz", mean=mean, stdev=stdev)
    seq, mask = sequences(np.clip((x-mean)/stdev, -5, 5), data["t"].to_numpy())
    log = {}
    for kind in NEURAL:
        p, curve = fit_sequence(kind, seq[:n], mask[:n], y[:n].astype("f"))
        np.savez(folder/(kind+".npz"), **p)
        pv = forecast(p, seq[n:end], mask[n:end]).astype("d")
        log[kind] = dict(training_loss=curve, validation_mae=float(np.mean(abs(y[n:end]-pv))))
        print(table, kind, log[kind], flush=True)
    save(folder/"training.json", dict(log=log, features=names, ohlcv_indices=plain,
                                     train=n, validation=end-n, data=sha(root/(table+".parquet"))))

def fit_trees(root, folder, table, vendor=False):
    data, names, plain, x, y, n, _ = load(root, table, "validation")
    for label, inputs in (("full", x[:n]), ("price", x[:n, plain])):
        inputs = np.ascontiguousarray(inputs)
        targets = y[:n].clip(-80, 80)
        for kind in (boost.VENDOR if vendor else boost.LOCAL):
            print(table, label, kind, flush=True)
            if vendor:
                boost.library(kind, folder/f"{label}-{kind}.model", inputs, targets)
            else:
                save(folder/f"{label}-{kind}.json", boost.train(inputs, targets, kind))



def stats(y, pred, times, gate=COST):
    if not np.isfinite(pred).all() or not len(y) or len(y) != len(pred):
        raise ValueError("Invalid forecasts")
    side = np.sign(pred) * (np.abs(pred) > gate)
    used = side != 0
    gross = side*y
    net = gross - COST * used
    curve = np.r_[0., net.cumsum()]
    count = int(used.sum())
    daily = np.bincount(np.unique(times//86400, return_inverse=True)[1], net)
    # Resample whole UTC days, keeping each day's intraday dependency.
    rng = np.random.default_rng(448)
    draws = rng.choice(daily, size=(5000,len(daily)), replace=True).mean(1)
    return dict(rows=len(y), mae_bp=float(np.mean(abs(y-pred))),
                mae_gain_bp=float(np.mean(abs(y)-abs(y-pred))),
                rmse_bp=float(np.sqrt(np.mean((y-pred)**2))),
                direction_pct=float(100*np.mean(np.sign(y[y!=0])==np.sign(pred[y!=0]))),
                max_abs_bp=float(np.max(abs(pred))), gate_bp=float(gate),
                trades=count, longs=int((side>0).sum()), shorts=int((side<0).sum()),
                winning_trades=int((net>0).sum()), gross_bp=float(gross.sum()),
                net_bp=float(net.sum()), net_per_trade_bp=float(net.sum()/count) if count else None,
                break_even_cost_bp=float(gross.sum()/count) if count else None,
                double_cost_bp=float(net.sum()-count*COST),
                closed_drawdown_bp=float(np.max(np.maximum.accumulate(curve)-curve)),
                daily_net_bp_ci95=np.quantile(draws,[.025,.975]).tolist())


def paired(y, with_flow, price, times):
    """Positive gain means less error with flow. Resample matched days as units."""
    delta = np.abs(y-price)-np.abs(y-with_flow)
    days = np.unique(times//86400, return_inverse=True)[1]
    size = np.bincount(days)
    sums = np.bincount(days, delta)
    draw = np.random.default_rng(714).integers(0, len(size), size=(5000, len(size)))
    gains = sums[draw].sum(1)/size[draw].sum(1)
    return dict(gain_bp=float(delta.mean()), ci95_bp=np.quantile(gains,[.025,.975]).tolist())


def scores(root, folder, table, stage="validation", vendor=False):
    data, names, plain, x, y, n, end = load(root, table, stage)
    record = json.loads((folder/"training.json").read_text())
    if record["features"] != names or record["data"] != sha(root/(table+".parquet")):
        raise ValueError("Wrong training data")
    start = n if stage == "validation" else end
    out = data.slice(start).select("t", "entry_ts", "exit_ts", "entry", "exit", "y_bp")
    scale = np.load(folder/"scale.npz")
    # At most seven historical rows precede the first prediction.
    left = max(0, start-7)
    seq, mask = sequences(np.clip((x[left:]-scale["mean"])/scale["stdev"], -5, 5),
                          data["t"].to_numpy()[left:])
    preds = {}
    controls = {}
    for kind in (boost.VENDOR if vendor else boost.LOCAL):
        for label, inputs, dest in (("price", x[start:,plain], controls), ("full", x[start:], preds)):
            if vendor:
                values = boost.library(kind, folder/f"{label}-{kind}.model", np.ascontiguousarray(inputs))
            else:
                values = boost.predict(json.loads((folder/f"{label}-{kind}.json").read_text()), inputs)
            dest[kind] = np.asarray(values, dtype="d")
    for kind in NEURAL:
        p = dict(np.load(folder/(kind+".npz"), allow_pickle=False))
        preds[kind] = forecast(p, seq[start-left:], mask[start-left:]).astype("d")
    preds["Ensemble"] = np.mean(list(preds.values()), axis=0)
    y = y[start:]
    times = out["t"].to_numpy()
    rows, diagnostic, baseline = {}, {}, {}
    # A secondary, non-deployable comparison freezes a gate at the first 4 validation days'
    # 95th percentile, then measures only later days. It is independent of realized returns.
    prefix = times < (times[0]//86400 + 4)*86400
    if stage == "test":
        selection = json.loads((folder/"validation.json").read_text())
        prefix[:] = False
    for k, pred in preds.items():
        rows[k] = stats(y, pred, times)
        gate = (np.quantile(abs(pred[prefix]), .95) if stage == "validation"
                else selection["diagnostic"][k]["gate_bp"])
        diagnostic[k] = stats(y[~prefix], pred[~prefix], times[~prefix], gate)
        out = out.with_columns(pl.Series(k, pred))
    for k, pred in controls.items():
        baseline[k] = stats(y, pred, times)
        out = out.with_columns(pl.Series("OHLCV_"+k, pred))
    comparison = {k: paired(y, preds[k], controls[k], times) for k in controls}
    comparison["TreeMean"] = paired(y, np.mean([preds[k] for k in controls], axis=0),
                                     np.mean(list(controls.values()), axis=0), times)
    if stage == "validation":
        best = min(rows, key=lambda k: rows[k]["mae_bp"])
        qualified = [k for k,s in rows.items() if s["trades"]>=30 and s["net_bp"]>0]
        pick = max(qualified, key=lambda k: rows[k]["net_bp"], default=None)
    else:
        best, pick = selection["lowest_mae"], selection["candidate"]
    summary = dict(table=table, stage=stage, cost_bp=COST, train_rows=n, scored=len(y),
                   zero_mae_bp=float(np.mean(abs(y))), lowest_mae=best, candidate=pick,
                   models=rows, diagnostic=diagnostic, controls=baseline, paired=comparison)
    save(folder/f"{stage}.json", summary)
    out.write_csv(folder/f"{stage}.csv")
    print(table, stage, "zero",summary["zero_mae_bp"],"MAE",best,"candidate",pick)
    for k,r in rows.items():
        print(k, round(r["mae_bp"],5),round(r["direction_pct"],2),round(r["max_abs_bp"],2),
              r["trades"],round(r["net_bp"],2),"diagnostic",diagnostic[k]["trades"],
              round(diagnostic[k]["net_bp"],2))
    return summary


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("root", type=Path)
    p.add_argument("output", type=Path)
    p.add_argument("--vendor", action="store_true", help="Use official LightGBM, XGBoost and CatBoost")
    p.add_argument("--test", action="store_true", help="Score saved frozen models on the last month")
    args = p.parse_args()
    if not args.test:
        args.output.mkdir(parents=True, exist_ok=False)
        save(args.output/"protocol.json", dict(vendor=args.vendor, cost_bp=COST, min_validation_trades=30))
    else:
        args.vendor = json.loads((args.output/"protocol.json").read_text())["vendor"]
    for table in TABLES:
        folder = args.output/table
        if args.test:
            scores(args.root, folder, table, "test", args.vendor)
        else:
            deep(args.root, folder, table)
            fit_trees(args.root, folder, table, args.vendor)
            scores(args.root, folder, table, "validation", args.vendor)


if __name__ == "__main__":
    main()

