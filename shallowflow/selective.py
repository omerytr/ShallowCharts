"""ShallowFlow v4. Offline directional setups and cost-aware binary meta-labels."""
import argparse
from collections import defaultdict
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path

import numpy as np
import polars as pl

from .setups import BAR, HISTORY, SETUPS, scan

COST_BP = 12.
HOLD = 20
DELAY = 60
REWARD = 1.5
DAY = 86400
TRAIN_CAL_DAYS = 10
KEEP = .25


def write(path, obj):
    path.write_text(json.dumps(obj, indent=2, allow_nan=False,
        default=lambda v: v.item()), encoding="utf-8")


def load_inputs(root, begin, end):
    manifest = json.loads((root/"manifest.json").read_text(encoding="utf-8"))
    frames = {}
    for name in ("minutes.parquet","footprints.parquet","audit_flags.csv"):
        path = root/name
        with path.open("rb") as f:
            if hashlib.file_digest(f,"sha256").hexdigest() != manifest["checksums"][name]:
                raise ValueError(f"Hash mismatch for {name}")
        src = pl.scan_csv(path) if name.endswith("csv") else pl.scan_parquet(path)
        frames[name] = src.filter((pl.col("ts") >= begin-(HISTORY+1)*BAR) & (pl.col("ts") < end)).collect()
    bars = frames["minutes.parquet"].sort("ts")
    ladders = defaultdict(dict)
    for t,price,buy,sell,n,a,b in frames["footprints.parquet"].iter_rows():
        key = round(price/10)
        if not (t*1000 <= a <= b < (t+BAR)*1000) or key in ladders[t] or min(buy,sell)<0:
            raise ValueError("Invalid footprint row")
        ladders[t][key] = (buy, sell)
    flags = {ts//BAR*BAR for ts in frames["audit_flags.csv"]["ts"]}
    return bars,ladders,flags


def outcome(event, path):
    """Resolve known-open gaps first. When both barriers touch intrabar, stop wins."""
    if len(path)!=HOLD:
        raise ValueError("Incomplete horizon")
    side, risk = event["side"], event["stop_bp"]
    entry = float(path[0,0])
    stop = entry*(1-side*risk/10000)
    target = entry*(1+side*risk*REWARD/10000)
    reason, ambiguous, price = "timeout", False, float(path[-1,3])
    for i,(op,hi,lo,_) in enumerate(path):
        if side*(op-stop)<=0:
            reason, price = "gap_stop", float(op)
            break
        if side*(op-target)>=0:
            reason, price = "gap_target", target
            break
        loss = lo<=stop if side==1 else hi>=stop
        win = hi>=target if side==1 else lo<=target
        if loss or win:
            ambiguous = bool(loss and win)
            reason, price = ("stop",stop) if loss else ("target",target)
            break
    gross = side*(price/entry-1)*10000
    net = gross-COST_BP
    start = event["t"]+DELAY
    return dict(entry_time=start, exit_bound=start+(i+1)*60, entry=entry, exit=price, reason=reason,
                ambiguous=int(ambiguous), gross_bp=gross, net_bp=net, label=int(net>0))


def candidates(bars, ladders, flags, begin, end):
    # Purge the full possible horizon before each boundary, regardless of realized exit.
    events,audit = scan(bars,ladders,flags,begin,end-DELAY-HOLD*60)
    path = bars.select("open","high","low","close").to_numpy()
    clock = int(bars["ts"][0])
    rows = []
    for event in events:
        i = (event["t"]+DELAY-clock)//60
        rows.append({**event,**outcome(event,path[i:i+HOLD])})
    return rows,audit


FEATURES = ("is_continuation","is_absorption","trend","directional","prior_range","volatility_bp",
    "range_ratio","volume_ratio","close_location","body","vwap_gap","poc_gap","value_width",
    "value_reclaim","sweep","overshoot","delta","delta_last","prior_delta","cvd_change",
    "divergence","absorbed","trapped","stack","opposing_stack")


def matrix(rows):
    return np.array([[r[k] for k in FEATURES] for r in rows], dtype=float)


def sigmoid(z):
    return 1/(1+np.exp(-np.clip(z,-35,35)))


def fit(rows):
    """Ridge-logistic, penalizing standardized slopes only."""
    x = matrix(rows)
    y = np.array([r["label"] for r in rows])
    if len(rows)<50 or len(np.unique(y))<2 or not np.isfinite(x).all():
        raise ValueError("Not enough valid training data")
    mu, sd = x.mean(0), x.std(0).clip(1e-6)
    design = np.column_stack([np.ones(len(rows)),np.clip((x-mu)/sd,-5,5)])
    penalty = np.eye(design.shape[1])*15
    penalty[0,0] = 0
    beta = np.zeros(design.shape[1])
    for _ in range(40):
        p = sigmoid(design@beta)
        h = design.T@((p*(1-p))[:,None]*design) + penalty
        step = np.linalg.solve(h,design.T@(p-y)+penalty@beta)
        beta -= step
        if abs(step).max()<1e-8:
            break
    return dict(features=list(FEATURES), mean=mu.tolist(), sd=sd.tolist(), coefficients=beta.tolist(),
                train_rows=len(rows), positive_rate=float(y.mean()))


def predict(model, rows):
    if model["features"] != list(FEATURES):
        raise ValueError("Feature mismatch")
    if not rows:
        return np.array([])
    x = np.clip((matrix(rows)-model["mean"])/model["sd"],-5,5)
    return sigmoid(model["coefficients"][0]+x@model["coefficients"][1:])


def decision_at(model, bars, ladders, flags, t):
    """Score one completed window. This function never looks up an exit or places an order."""
    if t % BAR:
        raise ValueError("Use a five-minute UTC boundary")
    lo = t-(HISTORY+1)*BAR
    prefix = bars.filter((pl.col("ts")>=lo) & (pl.col("ts")<t)).sort("ts")
    if prefix.height != (HISTORY+1)*5:
        return {"t":t,"signal":"skip","reason":"incomplete"}
    rows,audit = scan(prefix,ladders,flags,t,t+1)
    if not rows:
        return {"t":t,"signal":"skip","reason":"no_setup" if audit["eligible"] else "quality"}
    score = float(predict(model, rows)[0])
    return {**rows[0],"score":score,"signal":"candidate" if score>=model["cutoff"] else "skip"}


def simulate(rows, cutoff):
    busy = 0
    trades = []
    for r in rows:
        if r["t"] < busy or r["score"] < cutoff:
            continue
        trades.append(r)
        busy = r["exit_bound"]
    return trades


def metrics(rows, cost=COST_BP):
    gross = np.array([r["gross_bp"] for r in rows],dtype=float)
    net = gross - cost
    line = np.r_[0.,net.cumsum()]
    down = -net[net<0].sum()
    return dict(trades=len(net), wins=int((net>0).sum()),longs=sum(r["side"]==1 for r in rows),
        gross_bp=float(gross.sum()),net_bp=float(net.sum()),win_pct=float(100*(net>0).mean()) if len(net) else None,
        net_per_trade=float(net.mean()) if len(net) else None, gross_per_trade=float(gross.mean()) if len(net) else None,
        profit_factor=float(net[net>0].sum()/down) if down>0 else None,
        max_drawdown_bp=float((np.maximum.accumulate(line)-line).max()),
        double_cost_bp=float(net.sum()-cost*len(net)), ambiguous=sum(r["ambiguous"] for r in rows))


def compare(rows, cutoff, begin, end):
    rules, filtered = simulate(rows,0.),simulate(rows,cutoff)
    daily = []
    for t in range(begin,end,DAY):
        sums = [sum(r["net_bp"] for r in group if t<=r["t"]<t+DAY) for group in (rules,filtered)]
        daily.append(dict(day=datetime.fromtimestamp(t,timezone.utc).date().isoformat(),
                          rules_bp=sums[0],selected_bp=sums[1]))
    rng = np.random.default_rng(461)
    def bootstrap(values):
        if len(values)==0:
            return None
        samples = rng.choice(values,size=(5000,len(values))).mean(1)
        return np.quantile(samples,[.025,.975]).tolist()
    def flag(group):
        return {r["t"] for r in group}
    base,chosen = flag(rules),flag(filtered)
    for r in rows:
        r.update(rules_taken=int(r["t"] in base),selected=int(r["t"] in chosen),
                 passes=int(r["score"]>=cutoff))
    kept = [r for r in rows if r["passes"]]
    skipped = [r for r in rows if not r["passes"]]
    # These two groups are event-level comparisons, before position overlap suppression.
    return dict(rules=metrics(rules), selected=metrics(filtered), passed_events=metrics(kept),
        rejected_events=metrics(skipped), daily=daily, selected_daily_ci=bootstrap([d["selected_bp"] for d in daily]),
        paired_daily_change_ci=bootstrap([d["selected_bp"]-d["rules_bp"] for d in daily]),
        by_setup={k:dict(events=sum(r["setup"]==k for r in rows),
            rules=metrics([r for r in rules if r["setup"]==k]),
            selected=metrics([r for r in filtered if r["setup"]==k])) for k in SETUPS})


def score_period(model, rows, audit, begin, end, out, name):
    if not rows:
        raise ValueError("No qualifying setups")
    scores = predict(model,rows)
    for r,p in zip(rows,scores):
        r["score"] = float(p)
    result = compare(rows,model["cutoff"],begin,end)
    y = np.array([r["label"] for r in rows])
    result.update(audit=audit, begin=begin, end_exclusive=end, brier=float(np.mean((y-scores)**2)),
                  reference_brier=float(np.mean((y-model["positive_rate"])**2)))
    result["screen_pass"] = bool(result["selected"]["trades"]>=30 and
        result["selected"]["net_bp"]>0 and result["selected_daily_ci"][0]>0)
    for r in rows:
        r["decision_utc"] = datetime.fromtimestamp(r["t"],timezone.utc).isoformat()
    pl.DataFrame(rows).write_csv(out/f"{name}_events.csv")
    pl.DataFrame(result["daily"]).write_csv(out/f"{name}_daily.csv")
    write(out/f"{name}.json",result)
    return result


def run(root, out, test=False):
    manifest = json.loads((root/"manifest.json").read_text(encoding="utf-8"))
    start = int(datetime.fromisoformat(manifest["tape_sources"][0]["days"][0]["day"])
                .replace(tzinfo=timezone.utc).timestamp())
    valid, holdout = manifest["validation_from"],manifest["test_from"]
    calibration = valid-TRAIN_CAL_DAYS*DAY
    if test:
        model = json.loads((out/"selector.json").read_text(encoding="utf-8"))
        if model["checksums"] != manifest["checksums"] or (out/"test.json").exists():
            raise ValueError("Wrong inputs or already scored")
        end = manifest["through_ts"]+60
        inputs = load_inputs(root,holdout,end)
        rows,audit = candidates(*inputs,holdout,end)
        return score_period(model,rows,audit,holdout,end,out,"test")
    out.mkdir(parents=True,exist_ok=False)
    inputs = load_inputs(root,start,valid)
    training,train_audit = candidates(*inputs,start,calibration)
    calibrate,cal_audit = candidates(*inputs,calibration,valid)
    if len(calibrate)<20:
        raise ValueError("Insufficient calibration data")
    model = fit(training)
    model.update(cutoff=float(np.quantile(predict(model,calibrate),1-KEEP)),
                 training_audit=train_audit,calibration_audit=cal_audit,checksums=manifest["checksums"],
                 training_from=start,calibration_from=calibration,validation_from=valid,test_from=holdout,
                 round_trip_bp=COST_BP,hold_minutes=HOLD,delay_seconds=DELAY,reward=REWARD)
    # Write the frozen model before loading any validation price or label.
    write(out/"selector.json",model)
    inputs = load_inputs(root,valid,holdout)
    rows,audit = candidates(*inputs,valid,holdout)
    return score_period(model,rows,audit,valid,holdout,out,"validation")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("root",type=Path)
    p.add_argument("output",type=Path)
    p.add_argument("--test",action="store_true",help="Unlock the reserved period for an existing model")
    args = p.parse_args()
    result = run(args.root,args.output,args.test)
    print(json.dumps({k:v for k,v in result.items() if k!="daily"}, indent=2))

