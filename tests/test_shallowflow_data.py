import unittest
import polars as pl

from shallowflow.dataset import minute_samples, minute_signals, partition
from shallowflow.tape import PRICE, samples, summarize


class Dataset(unittest.TestCase):
    def test_chronology_and_price_proxy(self):
        df = pl.DataFrame({"ts": [60*i for i in range(130)], "open": [100+i for i in range(130)]})
        df = df.with_columns(high=pl.col("open")+1, low=pl.col("open")-1, close=pl.col("open"),
                             volume=pl.lit(3.), quote_volume=3.*pl.col("open"), count=pl.lit(2),
                             delta=pl.lit(1.), buy_quote=2.*pl.col("open"))
        first = minute_signals(df.head(60)).row(-1, named=True)
        self.assertEqual(first, minute_signals(df).row(59, named=True))
        self.assertEqual(first["flow_delta_60m"], 60)
        row = minute_samples(df).row(0, named=True)
        self.assertEqual((row["t"], row["entry_ts"], row["exit_ts"]), (3600, 3660, 3900))
        self.assertEqual((row["entry"], row["exit"]), (161, 165))

    def test_purge(self):
        frame = pl.DataFrame({"t": [0, 300, 600, 900, 1200], "exit_ts": [300, 600, 900, 1200, 1500]})
        result = partition(frame, 600, 1200)
        self.assertEqual(result["t"].to_list(), [0, 600, 1200])
        self.assertEqual(result["split"].to_list(), ["train", "validation", "test"])

    def test_gap_quarantine_and_precision(self):
        data = pl.DataFrame({"ms": [1000*i for i in range(600)], "sell": [True, False]*300,
                             "p": [570868300]*600, "q": [3]*600})
        seconds, grid = summarize(data)
        self.assertEqual(seconds["o"][0]/PRICE, 57086.83)
        self.assertEqual(grid["s"].sum(), 900)
        self.assertEqual(samples(seconds, grid, 600).height, 1)
        for minute in (1, 7):
            s, g = summarize(data.filter(pl.col("ms") // 60000 != minute))
            self.assertTrue(samples(s, g, 600).is_empty())
