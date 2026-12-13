import json
import unittest
import numpy as np
import polars as pl

from shallowflow.large_flow import minute_summary
from shallowflow.impact import (ALL, BASE, HORIZONS, assign, classify, fit, forecast,
                                label, opportunities)
from shallowflow.impact_study import block_ci, choose, execute, summary


def make_tape():
    return pl.DataFrame(dict(id=[5,6,7,8],ms=[100,1000,1570,45678],
        p=[100000,100000,100000,120000],q=[2000,500,500,1000],
        sell=[False,False,True,True]))


def sample(t):
    return dict(t=t,fold=1,session="00-08",setup="continuation",side=1,large_usdt=500,
                large_prints=2,largest=300,biggest=300,print_cutoff=80,prior_median_usdt=10000,
                entry=100.,entry_ms=t*1000+1200,**{
                    f"{prefix}_{h}":v for h in HORIZONS for prefix,v in
                    (("flow",13 if h==15 else 12),("gross",15),("exit",100.15),
                     ("exit_ms",(t+h*60)*1000+1500),("fallback",0))})


class TapeTests(unittest.TestCase):
    def test_aggregates(self):
        out,_=minute_summary(make_tape(),10.)
        first=out.row(0,named=True)
        self.assertEqual(first["large_count"],2)
        self.assertAlmostEqual(first["large_net"],8.)
        self.assertAlmostEqual(first["large_usdt"],32.)
        self.assertEqual(first["proxy_ms"],1000)
        self.assertEqual(first["large_seconds"],2)
        self.assertEqual(first["final_net"],-12.)

    def test_quantile_is_for_tomorrow(self):
        raw=make_tape()
        a,ref=minute_summary(raw,None)
        self.assertIsNone(a)
        b,future=minute_summary(raw.with_columns(q=pl.col("q")*100),ref)
        self.assertEqual(ref,20.)
        self.assertEqual(b["cutoff"][0],20.)
        self.assertEqual(future,2000.)

    def test_broken_sequence_fails(self):
        with self.assertRaises(ValueError):
            minute_summary(make_tape().filter(pl.col("id")!=7),10.)

    def test_no_future_bars_or_labels(self):
        n=140
        d=dict(ts=np.arange(n)*60,open=np.arange(n,dtype=float)+100,
               close=np.arange(n,dtype=float)+101,low=np.arange(n,dtype=float)+99,
               high=np.arange(n,dtype=float)+101)
        for k,v in dict(volume=1,turnover=100,net=30,delta=1,large_count=3,large_usdt=30,
                        large_net=29,prints=10,large_seconds=2,peak_second=25,final_net=10,
                        last15=9,largest=20,cutoff=5,large_cross=5400).items():
            d[k]=np.full(n,float(v))
        d["quote_volume"]=d["close"].copy()
        ladders={s:{10:(20,30)} for s in range(0,n*60,300)}
        a,_=opportunities(d,ladders,set(),3900,5401)
        self.assertTrue(a)
        for k in ("open","close","high","large_net","turnover"):
            d[k][90:]=1e6
        b,_=opportunities(d,ladders,{5400},3900,5401)
        self.assertEqual(a,b)
        self.assertTrue(set(ALL).isdisjoint({"proxy","proxy_ms","entry","t","gross_5"}))

    def test_trend_and_rejection(self):
        self.assertEqual(classify(1,100,102,99,102,1,101,101,98),("continuation",1))
        self.assertEqual(classify(1,100,102,99,99,-1,101,101,98),("rejection",-1))
        self.assertEqual(classify(-1,100,102,99,102,1,101,101,99),("rejection",1))
        self.assertIsNone(classify(-1,100,102,99,100.5,1,101,101,98))


class PricingTests(unittest.TestCase):
    def test_gate_and_no_overlap(self):
        e=sample(3600)
        self.assertEqual(choose(e),15)
        self.assertIsNone(choose(e,fixed=5))
        self.assertIsNone(choose(sample(28740)))
        book=execute([e,sample(3660),sample(4500),sample(4560)])
        self.assertEqual(len(book),2)
        self.assertEqual(summary(book)["net_bp"],6)
        self.assertEqual(summary(book)["costs"]["18"],-6)
        self.assertEqual(summary([])["net_bp"],0.)

    def test_gap_exit_retained(self):
        d=dict(ts=np.arange(80)*60,proxy=np.arange(80)+100.,open=np.arange(80)+98.,
               proxy_ms=np.arange(80)*60000+1000)
        d["proxy_ms"][6]=-1
        row=label([{"t":60,"side":1}],d)[0]
        self.assertEqual(row["fallback_5"],1)
        self.assertEqual(row["exit_5"],105.)
        self.assertEqual(row["entry"],101.)

    def test_block_bootstrap(self):
        np.testing.assert_allclose(block_ci(np.full(10,2.)),[2.,2.])

    def test_model_roundtrip(self):
        rows=[]
        for i in range(80):
            e={col:(i%2) for col in ALL}
            e.update(setup="continuation",exit_ms_60=i+1,t=1)
            for h in HORIZONS:
                e[f"gross_{h}"]=1 if i%2 else -1
            rows.append(e)
        m=fit(rows,BASE)
        x=forecast(rows,m)
        self.assertEqual(x.shape,(80,4))
        self.assertGreater(x[1,0],x[0,0])
        for r in rows:
            r.update(gross_60=999,exit_ms_60=-1)
        np.testing.assert_allclose(x,forecast(rows,json.loads(json.dumps(m))))
        r=rows[0].copy()
        r["t"]=0
        with self.assertRaises(ValueError):
            assign([r],{"continuation":{"flow":m,"base":m}})
