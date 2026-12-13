"""Run a purged expanding study on the development slice. No exchange, orders or credentials."""
import argparse
from collections import Counter
from pathlib import Path
import numpy as np
import polars as pl
import json

from .impact import (DAY, HORIZONS, COST_BP, SLEEVES, BANDS, BASE, ALL, assign, fit, inputs,
                     label, opportunities, save, utc)
from .tape import digest

PURGE = (max(HORIZONS)+2)*60
STRESS = (4,7,10,12,18,24)
SIZES = (10000,100000,1000000)
FRACTION = .01


def choose(event, mode="flow", fixed=None, cost=COST_BP):
    """Do not cross assumed 00, 08 or 16 UTC funding boundaries."""
    t = event["t"]
    possible = [h for h in HORIZONS if (fixed is None or h==fixed) and
                (t+h*60)//28800==t//28800]
    if not possible:
        return None
    if mode=="rule":
        if fixed is None:
            raise ValueError("Choose a fixed reference horizon")
        return fixed
    if mode not in ("flow","base"):
        raise ValueError("Unknown score")
    h=max(possible,key=lambda h:event[f"{mode}_{h}"])
    return h if event[f"{mode}_{h}"]>cost else None


def execute(events, mode="flow", fixed=None, cost=COST_BP):
    trades=[]
    busy=0
    for e in events:
        h=choose(e,mode,fixed,cost)
        if h is None or e["t"]*1000<busy:
            continue
        busy=e[f"exit_ms_{h}"]
        gross=e[f"gross_{h}"]
        pred=e.get(f"{mode}_{h}")
        trades.append(dict(t=e["t"],time_utc=utc(e["t"]),fold=e["fold"],session=e["session"],
            setup=e["setup"],side=e["side"],horizon=h,entry_ms=e["entry_ms"],exit_ms=busy,
            entry=e["entry"],exit=e[f"exit_{h}"],fallback=e[f"fallback_{h}"],
            large_usdt=e["large_usdt"],large_prints=e["large_prints"],biggest=e["biggest"],
            cutoff=e["print_cutoff"],expected_gross_bp=pred,expected_net_bp=None if pred is None else pred-cost,
            gross_bp=gross,net_bp=gross-cost,prior_median_usdt=e["prior_median_usdt"]))
    return trades


def summary(trades):
    gross=np.array([e["gross_bp"] for e in trades],float)
    net=np.array([e["net_bp"] for e in trades],float)
    path=np.r_[0.,net.cumsum()]
    loss=-net[net<0].sum()
    return dict(trades=len(trades),wins=int((net>0).sum()),longs=sum(e["side"]==1 for e in trades),
        gross_bp=gross.sum(),net_bp=net.sum(),gross_per_trade=gross.mean() if len(net) else None,
        net_per_trade=net.mean() if len(net) else None,win_pct=100*(net>0).mean() if len(net) else None,
        profit_factor=net[net>0].sum()/loss if loss else None,
        closed_drawdown_bp=(np.maximum.accumulate(path)-path).max(),
        fallback_exits=sum(e["fallback"] for e in trades),
        costs={str(k):float((gross-k).sum()) for k in STRESS})


def block_ci(values):
    """Circular 3-day block bootstrap; resample daily P&L including zero-trade days."""
    values=np.asarray(values,float)
    rng=np.random.default_rng(514)
    starts=rng.integers(0,len(values),size=(5000,(len(values)+2)//3,1))
    idx=((starts+np.arange(3))%len(values)).reshape(5000,-1)[:,:len(values)]
    return np.quantile(values[idx].mean(axis=1),[.025,.975]).tolist()


def evaluation(events, dates, out):
    strategies={"rule15":execute(events,"rule",15),"base":execute(events,"base"),"flow":execute(events)}
    daily=pl.DataFrame({"t":dates,"day":[utc(d)[:10] for d in dates]})
    totals={}
    for key,trades in strategies.items():
        totals[key]=summary(trades)
        sums=Counter()
        for e in trades:
            sums[e["t"]//DAY*DAY]+=e["net_bp"]
        daily=daily.with_columns(pl.Series(key,[float(sums[d]) for d in dates]))
        if trades:
            pl.DataFrame(trades).write_csv(out/f"{key}_trades.csv")
    orders=strategies["flow"]
    conservative=np.array([x["prior_median_usdt"] for x in orders])
    sizes={str(size):int((size<=FRACTION*conservative).sum()) for size in SIZES}
    def breakdown(k,vals):
        return {str(v):summary([e for e in orders if e[k]==v]) for v in vals}
    horizon={}
    for h in HORIZONS:
        actual=np.array([r[f"gross_{h}"] for r in events])
        base=np.array([r[f"base_{h}"] for r in events])
        full=np.array([r[f"flow_{h}"] for r in events])
        diff=np.abs(actual-base)-np.abs(actual-full)
        horizon[str(h)]=dict(fixed=summary(execute(events,"flow",h)),
            baseline=summary(execute(events,"rule",h)),
            zero_mae=np.mean(abs(actual)),price_mae=np.mean(abs(base-actual)),flow_mae=np.mean(abs(full-actual)),
            added_mae_gain=np.mean(diff))
    flow=daily["flow"].to_numpy()
    ci=block_ci(flow)
    gains=block_ci(flow-daily["base"].to_numpy())
    folds=breakdown("fold", sorted({r["fold"] for r in events}))
    # Fixed before examining walk-forward results. All criteria must pass.
    checks=dict(at_least_60=len(orders)>=60,
        positive_each_fold=all(r["trades"]>=10 and r["net_bp"]>0 for r in folds.values()),
        positive_daily_lower_bound=ci[0]>0,beats_price_control=gains[0]>0,
        positive_at_18bp=totals["flow"]["costs"]["18"]>0)
    pl.DataFrame(events).write_parquet(out/"scored_events.parquet",compression="zstd")
    daily.write_csv(out/"daily.csv")
    return dict(policies=totals,horizons=horizon,folds=folds,
        sessions=breakdown("session",BANDS),setups=breakdown("setup",SLEEVES),
        chosen_horizons=breakdown("horizon",HORIZONS),capacity_count=sizes,
        daily_ci=ci,paired_daily_change_ci=gains,checks=checks,qualified=all(checks.values()),
        candidates=len(events),passes_before_overlap=sum(choose(e) is not None for e in events),
        daily_count=len(dates))


def capacity_audit(d, out):
    """Ex-post diagnostic only. Never feed future turnover back into selection."""
    ledger = out/"flow_trades.csv"
    if not ledger.exists():
        return {"windows":0}
    rows = pl.read_csv(ledger).to_dicts()
    detail = []
    for r in rows:
        t, side = r["t"], r["side"]
        i = (t-int(d["ts"][0]))//60
        j = i+r["horizon"]
        def leg(idx, direction):
            buy, sell = d["buy"][idx], d["sell"][idx]
            quote, buy_quote = d["quote_volume"][idx], d["buy_quote"][idx]
            volume, amount = (buy, buy_quote) if direction>0 else (sell, quote-buy_quote)
            return float(amount), (float(amount/volume) if volume>0 else None)
        a,px = leg(i,side)
        b,ex = leg(j,-side)
        gross = None if px is None or ex is None else side*(ex/px-1)*10000
        detail.append(dict(t=t,utc=utc(t),side=side,horizon=r["horizon"],
                     prior_limit=FRACTION*r["prior_median_usdt"],entry_side_usdt=a,exit_side_usdt=b,
                     entry_vwap=px,exit_vwap=ex,side_vwap_gross_bp=gross,
                     proxy_gross_bp=r["gross_bp"],predicted_gross_bp=r["expected_gross_bp"]))
    pl.DataFrame(detail).write_csv(out/"capacity.csv")
    counts={}
    for size in SIZES:
        pre=[r for r in detail if r["prior_limit"]>=size]
        both=[r for r in pre if FRACTION*min(r["entry_side_usdt"],r["exit_side_usdt"])>=size]
        counts[str(size)]=dict(precheck=len(pre),both_sides=len(both))
    alternate=[r["side_vwap_gross_bp"] for r in detail if r["side_vwap_gross_bp"] is not None]
    return dict(windows=len(rows),counts=counts,priceable=len(alternate),
                alternate_gross_bp=np.mean(alternate) if alternate else None,
                mean_forecast_bp=np.mean([r["expected_gross_bp"] for r in rows]))


def train_models(rows):
    models={}
    for setup in SLEEVES:
        sub=[e for e in rows if e["setup"]==setup]
        models[setup]=dict(flow=fit(sub,ALL),base=fit(sub,BASE))
    return models


def study(root, cache, out):
    config=json.loads((root/"manifest.json").read_text(encoding="utf-8"))
    end=config["test_from"]
    d,ladders,flags,source=inputs(root,cache,end)
    start=int(d["ts"][0])
    splits=[start+14*DAY, start+29*DAY, config["validation_from"], end]
    if min(np.diff(splits))<DAY:
        raise ValueError("Unexpected calendar for v2 study")
    out.mkdir(parents=True,exist_ok=False)
    save(out/"protocol.json",dict(split_utc=list(map(utc,splits)),cutoff=source["quantile"],
        horizon_minutes=HORIZONS,purge_s=PURGE,round_trip_bp=COST_BP,cache_sha256=source["sha256"],
        training_data=config["checksums"],capacity_fraction=FRACTION,sizes=SIZES,
        criteria=["at least 60 trades","at least 10 and positive net each fold","daily lower bound > 0",
                  "paired daily lower bound vs price > 0","net positive under 18 bp friction"]))
    candidates,audit=opportunities(d,ladders,flags,start,end-PURGE)
    label(candidates,d)
    events=[]
    logs=[]
    for k,(left,right) in enumerate(zip(splits,splits[1:]),1):
        train=[e for e in candidates if e["t"]<left-PURGE]
        forward=[e.copy() for e in candidates if left<=e["t"]<right-PURGE]
        if not forward or max(e["exit_ms_60"] for e in train)>=left*1000:
            raise ValueError("Bad split")
        if max(e["exit_ms_60"] for e in forward)>=right*1000:
            raise ValueError("Invalid forward label")
        models=train_models(train)
        for r in forward:
            r["fold"]=k
        events.extend(assign(forward,models))
        logs.append(dict(fold=k,train=len(train),test=len(forward),first_utc=utc(left),end_exclusive=utc(right),
                         fit_counts=dict(Counter(e["setup"] for e in train)),
                         last_training_exit_ms=max(e["exit_ms_60"] for e in train)))
        print(logs[-1],flush=True)
    scores=evaluation(events,list(range(splits[0],end,DAY)),out)
    scores["capacity_audit"]=capacity_audit(d,out)
    # A refit for future use, never scored on rows used to fit it.
    final=train_models(candidates)
    save(out/"models.json",dict(models=final,after_utc=utc(end),round_trip_bp=COST_BP,
                                 trained_until_exclusive=end,eligible=scores["qualified"]))
    scores.update(training=logs,scan=audit,archive_records=sum(a["prints"] for a in source["days"]),
                  large_records=sum(a["large_count"] or 0 for a in source["days"]),
                  first_day=source["days"][0]["day"],last_day=source["days"][-1]["day"],
                  min_cutoff=float(d["cutoff"].min()),max_cutoff=float(d["cutoff"].max()),
                  fallback_labels={str(h):sum(r[f"fallback_{h}"] for r in events) for h in HORIZONS},
                  expected_cost=COST_BP,holdout_scored=False)
    save(out/"results.json",scores)
    print("Flow",scores["policies"]["flow"],scores["checks"])


def score_frozen(root, cache, frozen, out):
    """Explicit offline follow-up only. Never retrain on the holdout."""
    meta=json.loads((root/"manifest.json").read_text(encoding="utf-8"))
    package=json.loads((frozen/"models.json").read_text(encoding="utf-8"))
    protocol=json.loads((frozen/"protocol.json").read_text(encoding="utf-8"))
    start,end=meta["test_from"],meta["through_ts"]+60
    if (package["trained_until_exclusive"]!=start or package["round_trip_bp"]!=COST_BP or
        protocol["training_data"]!=meta["checksums"] or protocol["horizon_minutes"]!=list(HORIZONS)):
        raise ValueError("Inputs or cost assumptions do not match frozen development run")
    data,ladders,flags,source=inputs(root,cache,end)
    rows,audit=opportunities(data,ladders,flags,start,end-PURGE)
    for row in rows:
        row["fold"]=4
    assign(rows,package["models"])
    label(rows,data)
    out.mkdir(parents=True,exist_ok=False)
    result=evaluation(rows,list(range(start,end,DAY)),out)
    result.update(holdout_scored=True,scan=audit,development_qualified=package["eligible"],
                  model_hash=digest(frozen/"models.json"),cache_hash=source["sha256"],
                  capacity_audit=capacity_audit(data,out))
    save(out/"results.json",result)
    print(result["policies"]["flow"])


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    for k in ("root","cache","out"):
        parser.add_argument(k,type=Path)
    parser.add_argument("--frozen",type=Path,help="Explicitly score the reserved month with saved models")
    args=parser.parse_args()
    if args.frozen:
        score_frozen(args.root,args.cache,args.frozen,args.out)
    else:
        study(args.root,args.cache,args.out)
