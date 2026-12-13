"""Signal, label and model layers for the ShallowFlow large-print experiment."""
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
import json
import numpy as np
import polars as pl

from . import boost
from .setups import profile
from .tape import digest

DAY = 86400
HORIZONS = (5, 15, 30, 60)
COST_BP = 12.
SLEEVES = ("continuation", "rejection")
BANDS = ("00-08", "08-16", "16-24")
BASE = ["side", "weekend", "session_1", "session_2", "volatility", "notional_ratio",
        "range_ratio", "location", "price_move", "ret_5", "ret_15", "ret_60",
        "prior_vwap_gap", "high_break", "low_break"]
FLOW = ["pressure", "participation", "peak_share", "large_seconds", "log_count",
        "last_large", "other_flow", "last15", "prior_large", "max_multiple",
        "large_price_gap", "flow_response", "delta_5", "delta_15", "poc_gap", "value_position"]
ALL = BASE + FLOW


def save(file, data):
    file.write_text(json.dumps(data, indent=2, allow_nan=False, default=lambda x: x.item()), encoding="utf-8")


def utc(t):
    return datetime.fromtimestamp(int(t), timezone.utc).isoformat()


def inputs(root, cache, end):
    meta = json.loads((root/"manifest.json").read_text(encoding="utf-8"))
    info = json.loads((cache/"flow.json").read_text(encoding="utf-8"))
    if (info["before"] != end or digest(cache/"flow.parquet") != info["sha256"] or
            info["sources"] != [s["sha256"] for s in meta["tape_sources"]][:len(info["sources"])]):
        raise ValueError("Unexpected print cache or evaluation boundary")
    tape = pl.read_parquet(cache/"flow.parquet").sort("ts")
    first = tape["ts"][0]
    raw = {}
    for file in ["minutes.parquet","footprints.parquet","audit_flags.csv"]:
        path = root/file
        if digest(path) != meta["checksums"][file]:
            raise ValueError(file)
        scan = pl.scan_csv(path) if file.endswith(".csv") else pl.scan_parquet(path)
        raw[file] = scan.filter((pl.col("ts") >= first-7200) & (pl.col("ts") < end)).collect()
    bars = raw["minutes.parquet"].filter(pl.col("ts") >= first).sort("ts")
    times = bars["ts"].to_numpy()
    if (not np.array_equal(times, np.arange(first,end,60)) or
            not np.array_equal(times, tape["ts"].to_numpy())):
        raise ValueError("Minute clocks differ")
    ladders = defaultdict(dict)
    for t,lo,buy,sell,n,a,b in raw["footprints.parquet"].iter_rows():
        if not t*1000 <= a <= b < (t+300)*1000:
            raise ValueError("Bad ladder timestamp")
        ladders[t][round(lo/10)] = (buy,sell)
    flags = set(raw["audit_flags.csv"]["ts"])
    return {name:frame[name].to_numpy() for frame in (bars,tape) for name in frame.columns},ladders,flags,info


def classify(impulse, op, hi, lo, close, previous, vwap15, hi15, lo15):
    """Classify an observed burst, before accessing any outcome prices."""
    pos = ((close-lo) if impulse > 0 else (hi-close)) / max(.01, hi-lo)
    move = impulse*(close-op)
    aligned = impulse*previous > 0 and impulse*(close-vwap15)>0
    if aligned and move>0 and pos>=.60:
        return "continuation",impulse
    failed = ((hi>hi15 and close<hi15) if impulse>0 else (lo<lo15 and close>lo15))
    if pos<=.40 and (move<0 or failed):
        return "rejection",-impulse
    return None


def opportunities(d, ladders, flags, start, stop):
    """Each row is a completed one-minute window. No forward-quality screen."""
    times = d["ts"]
    c,h,l,o = d["close"],d["high"],d["low"],d["open"]
    candidate = ((d["large_count"]>=2) & (np.abs(d["large_net"])>=.60*d["large_usdt"])
                 & (d["large_usdt"]>=.10*d["turnover"]) & (times+60>=start) & (times+60<stop))
    profiles = {}
    audit = dict(bursts=int(candidate.sum()),invalid=0,unclassified=0)
    events = []
    for i in np.flatnonzero(candidate):
        t = int(times[i]+60)
        # The prior profile ends on the last five-minute boundary before the impulse.
        boundary = (t-60)//300*300
        if i < 61 or any(s in flags for s in range(t-300,t,60)) or np.any(d["prints"][i-60:i+1]<=0):
            audit["invalid"]+=1
            continue
        prev = slice(i-15,i)
        p15 = d["quote_volume"][prev].sum()/d["volume"][prev].sum()
        hi15,lo15 = h[prev].max(),l[prev].min()
        impulse = int(np.sign(d["large_net"][i]))
        kind = classify(impulse,o[i],h[i],l[i],c[i],c[i-1]-c[i-16],p15,hi15,lo15)
        if kind is None:
            audit["unclassified"]+=1
            continue
        setup,side = kind
        if boundary not in profiles:
            rows = [ladders.get(s) for s in range(boundary-3600,boundary,300)]
            profiles[boundary] = profile(rows) if all(rows) else None
        if profiles[boundary] is None:
            audit["invalid"]+=1
            continue
        poc,val,vah = profiles[boundary]
        past = slice(i-60,i)
        sigma = max(1.,np.std(np.diff(np.log(c[i-61:i])))*1e4)
        amount = d["large_usdt"][i]
        turnover = d["turnover"][i]
        cross = d["large_cross"][i]/amount
        p = c[i]
        spread = max(.01,h[i]-l[i])
        sign = lambda diff: side * diff*1e4/(p*sigma)
        session = t%DAY//28800
        features = dict(side=side,weekend=int((t//DAY+3)%7>=5),session_1=int(session==1),
            session_2=int(session==2),volatility=np.log(sigma),
            notional_ratio=np.log(turnover/d["quote_volume"][past].mean()),
            range_ratio=spread/max(.01,(h[past]-l[past]).mean()),
            location=side*((p-l[i])/spread-.5),price_move=sign(p-o[i]),
            ret_5=sign(c[i-1]-c[i-6]),ret_15=sign(c[i-1]-c[i-16]),ret_60=sign(c[i-1]-c[i-61]),
            prior_vwap_gap=sign(p-p15),high_break=sign(p-hi15),low_break=sign(p-lo15),
            pressure=side*d["large_net"][i]/amount,participation=amount/turnover,
            peak_share=d["peak_second"][i]/amount,large_seconds=d["large_seconds"][i],
            log_count=np.log1p(d["large_count"][i]),last_large=side*d["final_net"][i]/amount,
            other_flow=side*(d["net"][i]-d["large_net"][i])/turnover,
            last15=side*d["last15"][i]/turnover,
            prior_large=side*d["large_net"][prev].sum()/d["turnover"][prev].sum(),
            max_multiple=np.log(d["largest"][i]/d["cutoff"][i]),
            large_price_gap=sign(p-cross),flow_response=sign(p-o[i])*turnover/amount,
            delta_5=side*d["delta"][i-5:i].sum()/d["volume"][i-5:i].sum(),
            delta_15=side*d["delta"][prev].sum()/d["volume"][prev].sum(),
            poc_gap=sign(p-poc),value_position=side*(p-(vah+val)/2)/(vah-val))
        events.append(dict(t=t,setup=setup,session=BANDS[session],impulse=impulse,
            large_usdt=amount,print_cutoff=d["cutoff"][i],biggest=d["largest"][i],
            large_prints=int(d["large_count"][i]),prior_minute_usdt=turnover,
            prior_median_usdt=float(np.median(d["turnover"][past])),**features))
    return events,audit


def label(events, d):
    """Separate outcomes. Observe the first print 1-11 s after a boundary."""
    for e in events:
        i = (e["t"]-int(d["ts"][0]))//60
        if d["proxy_ms"][i] < 0:
            raise ValueError("Missing entry proxy")
        entry = d["proxy"][i]
        e.update(entry=entry,entry_ms=int(d["proxy_ms"][i]))
        for h in HORIZONS:
            j = i+h
            if j>=len(d["ts"]):
                raise ValueError("Unpurged horizon")
            # Missing exits must not delete a losing position. Use next minute's bar open.
            if d["proxy_ms"][j]<0:
                px,ms = d["open"][j+1],(d["ts"][j]+60)*1000
                e[f"fallback_{h}"]=1
            else:
                px,ms = d["proxy"][j], d["proxy_ms"][j]
                e[f"fallback_{h}"]=0
            e.update({f"exit_{h}":px,f"exit_ms_{h}":int(ms),f"gross_{h}":e["side"]*(px/entry-1)*1e4})
    return events


def design(rows,columns):
    x=np.asarray([[r[c] for c in columns] for r in rows],dtype=float)
    if not np.isfinite(x).all():
        raise ValueError("Non-finite feature")
    return x


def fit(rows, columns=ALL):
    """Multi-horizon standardized return regressions, separate for each signal family."""
    if len(rows)<60 or len(set(r["setup"] for r in rows))!=1:
        raise ValueError("Need a single signal family and at least 60 events")
    x=design(rows,columns)
    mu,sd=x.mean(0),x.std(0).clip(1e-5)
    z=((x-mu)/sd).clip(-4,4)
    v=np.exp([r["volatility"] for r in rows])
    models={}
    for h in HORIZONS:
        scale=v*np.sqrt(h)
        y=(np.array([e[f"gross_{h}"] for e in rows])/scale).clip(-4,4)
        bias=y.mean()
        beta=np.linalg.solve(z.T@z+np.eye(z.shape[1])*.20*len(y),z.T@(y-bias))
        trees=boost.train(z,y,"DepthWise",rounds=40)
        models[str(h)]=dict(intercept=bias,beta=beta.tolist(),trees=trees)
    return dict(features=columns,mean=mu.tolist(),std=sd.tolist(),heads=models,train=len(rows),
                setup=rows[0]["setup"],last_label_ms=max(e["exit_ms_60"] for e in rows))


def forecast(rows,model):
    if not rows:
        return np.empty((0,len(HORIZONS)))
    if model["features"] not in (ALL,BASE) or any(e["setup"]!=model["setup"] for e in rows):
        raise ValueError("Wrong inputs for model")
    z=((design(rows,model["features"])-model["mean"])/model["std"]).clip(-4,4)
    vol=np.exp([r["volatility"] for r in rows])
    scores=[]
    for h in HORIZONS:
        head=model["heads"][str(h)]
        ridge=head["intercept"]+z@head["beta"]
        tree=boost.predict(head["trees"],z)
        scores.append((ridge+tree)*.5*vol*np.sqrt(h))
    return np.column_stack(scores)


def assign(rows, models):
    for key in SLEEVES:
        group=[e for e in rows if e["setup"]==key]
        for mode in ("base","flow"):
            model=models[key][mode]
            if group and model["last_label_ms"] >= 1000*group[0]["t"]:
                raise ValueError("Future outcome in training")
            values=forecast(group,model)
            for e,v in zip(group,values):
                for j,h in enumerate(HORIZONS):
                    e[f"{mode}_{h}"]=float(v[j])
    return rows
