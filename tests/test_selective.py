import unittest
import numpy as np
import polars as pl

from shallowflow.selective import (
    FEATURES, HOLD, compare, decision_at, fit, outcome, predict, simulate,
)
from shallowflow.setups import detect, profile, stacks


def candle(**changes):
    bar = dict(o=1000., h=1010., l=990., c=1000., volume=10., quote=10000.,
               delta=0., last_delta=0., ladder={99:(1.,1.),100:(3.,3.),101:(1.,1.)})
    return {**bar, **changes}


class SetupTests(unittest.TestCase):
    def test_profile_and_true_adjacency(self):
        self.assertEqual(profile([{98:(1,1),100:(4,4),101:(1,0)}]), (1005.,1000.,1010.))
        self.assertEqual(stacks({1:(9,1),2:(9,1),4:(9,1),5:(9,1)}), (1,0))
        self.assertEqual(stacks({1:(9,1),2:(9,1),3:(9,1),4:(9,1)}), (3,0))

    def test_rejection_and_trapped_flow(self):
        r = detect([candle()]*12, candle(l=985.,c=1008.,delta=-2.,last_delta=.4))
        self.assertEqual((r["side"], r["setup"],r["trapped"]),(1,"failed_auction",1))
        self.assertIsNone(detect([candle()]*12,candle()))
        r = detect([candle()]*12,candle(h=1015.,c=993.,delta=2.,last_delta=-.4))
        self.assertEqual(r["side"],-1)

    def test_absorption(self):
        hist = [candle(h=1040.,l=970.)]*12
        r = detect(hist, candle(o=991.,l=985.,c=1001.,h=1005.,delta=-4.,volume=18.))
        self.assertEqual((r["setup"],r["side"]),("absorption",1))

    def test_breakout(self):
        hist = [candle(o=980.+i*2,c=982.+i*2) for i in range(12)]
        r = detect(hist,candle(l=1000.,h=1035.,c=1030.,delta=3.,
                               ladder={i:(9,1) for i in range(100,104)}))
        self.assertEqual((r["setup"],r["side"]),("continuation",1))

    def test_no_outcome_in_score(self):
        model = dict(features=list(FEATURES),mean=[0]*len(FEATURES),sd=[1]*len(FEATURES),
                     coefficients=[0]*(1+len(FEATURES)),cutoff=.4)
        bars = pl.DataFrame(dict(ts=np.arange(100)*60, open=[1000.]*100, high=[1010.]*100,
            low=[990.]*64+[985.]+[990.]*35, close=[1000.]*64+[1008.]+[1000.]*35,
            volume=[10.]*100,quote_volume=[10000.]*100,delta=[0.]*60+[-3.]*4+[2.]+[0.]*35))
        ladders = {i*300:candle()["ladder"] for i in range(14)}
        a = decision_at(model,bars.head(65),ladders,set(),3900)
        self.assertEqual(a["signal"],"candidate")
        self.assertEqual(a,decision_at(model,bars,ladders,{3900},3900))
        self.assertEqual(decision_at(model,bars,ladders,{3600},3900)["reason"],"quality")


class MetaTests(unittest.TestCase):
    def test_stop_first_cost_and_gap(self):
        path = np.tile([100.,100.,100.,100.],(HOLD,1))
        event = dict(t=0,side=1,stop_bp=100.)
        self.assertAlmostEqual(outcome(event,path)["net_bp"],-12.)
        path[1] = [100,102,98,100]
        self.assertEqual(outcome(event,path)["ambiguous"],1)
        for side in [1,-1]:
            event["side"] = side
            self.assertAlmostEqual(outcome(event,path)["net_bp"],-112.)
        path[1] = [103,104,102,104]
        self.assertEqual(outcome(event,path)["reason"],"gap_stop")
        self.assertAlmostEqual(outcome(event,path)["gross_bp"],-300.)

    def test_one_position(self):
        rows = [dict(t=t,exit_bound=t+600,score=p) for t,p in [(0,.2),(300,.8),(600,.9)]]
        self.assertEqual([r["t"] for r in simulate(rows,0.)],[0,600])
        self.assertEqual([r["t"] for r in simulate(rows,.5)],[300])

    def test_selector_ignores_future_columns(self):
        rows = [{**dict.fromkeys(FEATURES,0.),"trend":i%2,"label":i%2} for i in range(100)]
        model = fit(rows)
        before = predict(model,rows)
        self.assertGreater(before[1],before[0])
        for r in rows:
            r.update(entry=100,exit=1000,label=1-r["label"],net_bp=1e6)
        np.testing.assert_array_equal(before,predict(model,rows))
