"""Fit a CPU baseline on train and check validation only. Never score test here."""
import argparse
import json
from pathlib import Path
from statistics import fmean

import polars as pl

from .model import fit, predict
from .tape import digest


def validate(folder, table, dest):
    meta = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    name = table + ".parquet"
    if digest(folder / name) != meta["checksums"][name]:
        raise ValueError("File checksum mismatch")
    cols = meta[table]["features"]
    banned = {"t", "entry_ts", "exit_ts", "entry", "exit", "y_bp", "split"}
    if set(cols) & banned or len(set(cols)) != len(cols):
        raise ValueError("Unsafe predictor list")
    source = pl.scan_parquet(folder / name)
    train = source.filter(pl.col("split") == "train").collect()
    valid = source.filter(pl.col("split") == "validation").collect()
    if train["exit_ts"].max() >= valid["t"].min() or valid["exit_ts"].max() >= meta["test_from"]:
        raise ValueError("Overlapping splits")
    model = fit(train.select(cols).to_dicts(), train["y_bp"].to_list())
    truth = valid["y_bp"].to_list()
    estimates = [predict(model, x) for x in valid.select(cols).iter_rows(named=True)]
    result = dict(table=table, train=train.height, validation=valid.height,
                  features=len(cols), validation_mae_bp=fmean(abs(a-b) for a,b in zip(truth, estimates)),
                  zero_mae_bp=fmean(map(abs, truth)), test_scored=False)
    if dest:
        with dest.open("x", encoding="utf-8") as out:
            json.dump(dict(metrics=result, model=model), out, allow_nan=False)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--table", choices=("minute_flow", "tape_flow"), default="tape_flow")
    parser.add_argument("--save", type=Path)
    args = parser.parse_args()
    print(validate(args.folder, args.table, args.save))
