"""CPU model tests. No market data, network or exchange credentials required."""
import json
import unittest

import numpy as np

from shallowflow import boost
from shallowflow.sequence import init, objective, sequences
from shallowflow.study import paired, stats


class SequenceTests(unittest.TestCase):
    def test_no_future_and_no_bridge(self):
        x = np.arange(18).reshape(6,3)
        t = np.array([0,300,600,1200,1500,1800])
        seq, valid = sequences(x,t)
        self.assertEqual(valid.sum(1).tolist(), [1,2,3,1,2,3])
        self.assertFalse(seq[3,:-1].any())
        np.testing.assert_array_equal(seq[:4], sequences(x[:4],t[:4])[0])

    def test_gradient_checks(self):
        for kind in ("TCN","Transformer"):
            p = {k:w.astype("d") for k,w in init(kind,6).items()}
            rng = np.random.default_rng(23)
            x, valid = sequences(rng.normal(size=(11,6)),np.arange(11)*300)
            y = rng.normal(size=11)
            _, g = objective(p,x,valid,y)
            for k,w in p.items():
                d = rng.standard_normal(w.shape)
                d /= np.linalg.norm(d)
                a = objective(dict(p,**{k:w+1e-5*d}),x,valid,y)[0]
                b = objective(dict(p,**{k:w-1e-5*d}),x,valid,y)[0]
                self.assertAlmostEqual((a-b)/2e-5,(d*g[k]).sum(),places=6,msg=kind+"/"+k)


class StudyTests(unittest.TestCase):
    def test_implementation_roundtrip(self):
        x = np.random.default_rng(13).normal(size=(500,5))
        y = np.sign(x[:,0])*20
        for k in boost.LOCAL:
            obj = boost.train(x,y,k,rounds=12)
            pred = boost.predict(json.loads(json.dumps(obj)),x)
            self.assertLess(np.mean(abs(y-pred)),16)
            np.testing.assert_allclose(pred,boost.predict(obj,x))

    def test_gate_accounting(self):
        y = np.array([30,-20,20,-40])
        s = stats(y,np.array([12,-12,13,14]),np.arange(4)*300)
        self.assertEqual(s["trades"],2)
        self.assertEqual(s["gross_bp"],-20)
        self.assertEqual(s["net_bp"],-44)
        self.assertEqual(s["double_cost_bp"],-68)
        self.assertEqual(s["closed_drawdown_bp"],52)

    def test_matched_gain_sign(self):
        times = np.arange(8)*86400
        truth = np.ones(8)
        r = paired(truth, truth, np.zeros(8), times)
        self.assertEqual(r["gain_bp"],1)
        self.assertEqual(r["ci95_bp"],[1,1])
