"""Run python -m shallowflow from the ShallowCharts root. Offline simulation only."""
import argparse
import csv
from datetime import date, datetime, timezone
import json
import math
from pathlib import Path
from statistics import fmean

from .features import day_samples, HOLD, LATENCY, STEP, BUCKET_USD
from .model import decide, fit, predict
from .report import scorecard


def utc(ts):
    return datetime.fromtimestamp(ts, timezone.utc).isoformat()


def inputs(sample, flow):
    return sample["base"] | sample["flow"] if flow else sample["base"]


def evaluate(train, test, cost, use_flow):
    if max(s["exit_ts"] for s in train) >= min(s["t"] for s in test):
        raise ValueError("Train/test leakage")
    model = fit([inputs(s, use_flow) for s in train], [s["y"] for s in train])
    ledger = []
    for s in test:
        score = predict(model, inputs(s, use_flow))
        side = decide(score, cost)
        gross = s["y"] * side
        ledger.append(dict(decision=utc(s["t"]), entry_proxy_ts=utc(s["entry_ts"]),
                           exit_proxy_ts=utc(s["exit_ts"]), entry=s["entry"], exit=s["exit"],
                           prediction_bp=score, realized_move_bp=s["y"],
                           action={1: "LONG", 0: "FLAT", -1: "SHORT"}[side],
                           gross_bp=gross, net_bp=gross - cost * abs(side)))
    return model, ledger


def metrics(rows, cost):
    used = [r for r in rows if r["action"] != "FLAT"]
    pnl = peak = dd = 0.0
    for r in used:
        pnl += r["net_bp"]
        peak = max(peak, pnl)
        dd = max(dd, peak - pnl)
    return dict(decisions=len(rows), trades=len(used),
                longs=sum(r["action"] == "LONG" for r in used),
                wins=sum(r["net_bp"] > 0 for r in used),
                gross_bp=sum(r["gross_bp"] for r in used),
                net_bp=pnl, net_per_trade_bp=pnl / len(used) if used else None,
                double_cost_same_trades_bp=pnl - cost * len(used),
                closed_drawdown_bp=dd,
                mae_bp=fmean(abs(r["realized_move_bp"] - r["prediction_bp"]) for r in rows),
                zero_forecast_mae_bp=fmean(abs(r["realized_move_bp"]) for r in rows))


def write_json(file, data):
    file.write_text(json.dumps(data, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def run(root, output, cost, warmup, block):
    days = sorted(p for p in root.iterdir() if p.is_dir() and (p / "meta.json").is_file()
                  and not p.name.endswith(".part"))
    if not math.isfinite(cost) or cost < 0 or block < 1 or warmup < 1 or len(days) <= warmup:
        raise ValueError("Need nonnegative costs, positive blocks and more complete days than warmup")
    report = dict(symbol="BTCUSDT", mode="offline", round_trip_bp=cost, step_s=STEP, hold_s=HOLD,
                  latency_s=LATENCY, footprint_usd=BUCKET_USD, days={}, folds=[], total={})
    samples = {}
    for folder in days:
        day = date.fromisoformat(folder.name).isoformat()
        samples[day], count = day_samples(folder)
        report["days"][day] = dict(aggTrades=count, windows=len(samples[day]))
        print(day, report["days"][day], flush=True)

    dates = list(samples)
    all_rows = {"ohlcv": [], "orderflow": []}
    models = {}
    for first in range(warmup, len(dates), block):
        train_days, test_days = dates[:first], dates[first:first + block]
        train = [s for d in train_days for s in samples[d]]
        test = [s for d in test_days for s in samples[d]]
        fold = dict(train_end=train_days[-1], train_count=len(train),
                    test_days=test_days, test_count=len(test))
        for name in all_rows:
            model, rows = evaluate(train, test, cost, name == "orderflow")
            models[name] = model
            fold[name] = metrics(rows, cost)
            for row in rows:
                row["train_end"] = train_days[-1]
            all_rows[name].extend(rows)
        report["folds"].append(fold)
        print("Test", test_days, flush=True)

    output.mkdir(parents=True, exist_ok=False)
    for name, rows in all_rows.items():
        report["total"][name] = metrics(rows, cost)
        with (output / f"{name}.csv").open("w", encoding="utf-8", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
        write_json(output / f"{name}.json", dict(train_end=report["folds"][-1]["train_end"],
                                                 round_trip_bp=cost, model=models[name]))
    write_json(output / "report.json", report)
    (output / "ShallowFlow.html").write_text(scorecard(report, all_rows), encoding="utf-8")
    print(json.dumps(report["total"], indent=2))
    print("Simulation only. Results in", output)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--days", type=Path, default=Path("data/days/BTCUSDT"))
    parser.add_argument("--output", type=Path, default=Path("data/shallowflow") /
                        datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ"))
    parser.add_argument("--cost-bp", type=float, default=12.0, help="All-in round trip assumption")
    parser.add_argument("--warmup", type=int, default=2, help="Initial number of cached days")
    parser.add_argument("--block", type=int, default=1, help="Test days per expanding split")
    args = parser.parse_args()
    if not args.days.is_dir():
        parser.error("Load BTCUSDT days in ShallowCharts first or pass --days")
    if args.output.exists():
        parser.error("Choose a new output directory")
    run(args.days, args.output, args.cost_bp, args.warmup, args.block)


if __name__ == "__main__":
    main()
