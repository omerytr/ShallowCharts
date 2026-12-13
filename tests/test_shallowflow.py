"""python -m unittest discover -s tests -p test_shallowflow.py"""
import json
from pathlib import Path
import tempfile
import unittest

import polars as pl

from shallowflow.features import build_features, footprint, day_samples
from shallowflow.model import fit, predict, decide
from shallowflow.__main__ import evaluate, metrics


def tape():
    ts = list(range(600))
    prices = [1000 + i % 20 for i in ts]
    bars = pl.DataFrame(dict(ts=ts, o=prices, h=prices, l=prices, c=prices, bv=[2]*600,
                             sv=[1]*600, n=[2]*600, dhi=[2]*600, dlo=[1]*600))
    grid = bars.select("ts", p="o", b="bv", s="sv", n="n")
    return bars, grid


class Features(unittest.TestCase):
    def test_future_and_input_order(self):
        bars, grid = tape()
        full = build_features(bars.reverse(), grid.reverse(), 1, 1)
        prefix = build_features(bars.head(300), grid.head(300), 1, 1)
        self.assertEqual(full[300], prefix[300])
        base, flow = full[300]
        self.assertEqual((len(base), len(flow)), (12, 31))
        self.assertAlmostEqual(flow["delta_share_60"], 1/3)
        self.assertAlmostEqual(flow["cvd_peak_15"], 16/45)
        self.assertAlmostEqual(flow["cvd_peak_300"], 301/900)
        self.assertAlmostEqual(full[600][1]["cvd_peak_300"], 301/900)

    def test_aggressor_swap_preserves_baseline(self):
        bars, grid = tape()
        old = build_features(bars, grid, 1, 1)[300]
        bars = bars.with_columns(bv=pl.col("sv"), sv=pl.col("bv"),
                                 dhi=-pl.col("dlo"), dlo=-pl.col("dhi"))
        new = build_features(bars, grid.with_columns(b=pl.col("s"), s=pl.col("b")), 1, 1)[300]
        self.assertEqual(old[0], new[0])
        self.assertEqual(old[1]["delta_share_300"], -new[1]["delta_share_300"])

    def test_stack_breaks_at_gaps(self):
        p = footprint({1: (9, 0), 2: (9, 0), 4: (9, 0)},
                      {"bv": 27, "sv": 0, "h": 49, "l": 10, "c": 44}, 1)
        self.assertEqual(p["stacked_buy"], 2)

    def test_v3_files_latency_and_corruption(self):
        bars, grid = tape()
        # An isolated late print marks the last second of this tiny fixture.
        bars = pl.concat([bars, bars.tail(1).with_columns(ts=pl.lit(86399, dtype=pl.Int64))])
        grid = pl.concat([grid, grid.tail(1).with_columns(ts=pl.lit(86399, dtype=pl.Int64))])
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp) / "1970-01-01"
            d.mkdir()
            bars.write_parquet(d / "seconds.parquet")
            grid.write_parquet(d / "grid.parquet")
            meta = dict(symbol="BTCUSDT", day=d.name, format=3, trades=1202,
                        buy_units=1202, sell_units=601, price_decimals=1, qty_decimals=2)
            path = d / "meta.json"
            path.write_text(json.dumps(meta))
            # Second 600 is a decision with no subsequent nearby price.
            with self.assertRaisesRegex(ValueError, "Missing execution"):
                day_samples(d)
            # Move the two consecutive windows to the very end while preserving first print.
            for frame, name in ((bars, "seconds"), (grid, "grid")):
                frame = frame.head(600).with_columns(ts=pl.col("ts") + 85800)
                frame = pl.concat([frame.head(1).with_columns(ts=pl.lit(0, dtype=pl.Int64)), frame])
                frame.write_parquet(d / (name + ".parquet"))
            rows, _ = day_samples(d)
            self.assertEqual(len(rows), 1)
            self.assertEqual((rows[0]["entry_ts"], rows[0]["exit_ts"]), (86101, 86341))
            self.assertAlmostEqual(rows[0]["entry"], 100.1)
            meta["trades"] += 1
            path.write_text(json.dumps(meta))
            with self.assertRaisesRegex(ValueError, "volume"):
                day_samples(d)


class Learning(unittest.TestCase):
    def test_fit_roundtrip(self):
        xs = [{"x": i % 2} for i in range(100)]
        model = json.loads(json.dumps(fit(xs, [-20, 20] * 50)))
        self.assertLess(predict(model, xs[0]), -12)
        self.assertGreater(predict(model, xs[1]), 12)

    def test_cost_gate_and_accounting(self):
        self.assertEqual([decide(s, 12) for s in (-13, -12, 0, 12, 13)], [-1, 0, 0, 0, 1])
        for v in [float("inf"), float("nan")]:
            with self.assertRaises(ValueError):
                decide(v, 12)
        def sample(t, move):
            return dict(t=t, entry_ts=t+1, exit_ts=t+241, entry=100, exit=100+move/100,
                        base={"x": 0}, flow={"d": 1}, y=move)
        train = [sample(i*300, -15) for i in range(50)]
        _, rows = evaluate(train, [sample(15000, -20), sample(15300, 10)], 12, True)
        self.assertEqual([r["net_bp"] for r in rows], [8, -22])
        result = metrics(rows, 12)
        self.assertEqual(result["net_bp"], -14)
        self.assertEqual(result["closed_drawdown_bp"], 22)
        self.assertEqual(result["double_cost_same_trades_bp"], -38)
        with self.assertRaisesRegex(ValueError, "leakage"):
            evaluate(train, [sample(14800, 4)], 12, False)
