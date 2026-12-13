# ShallowFlow

An offline BTCUSDT experiment. Does adding signed volume and a price-level footprint improve simulated net results over a matched OHLCV baseline? Both arms use the same deterministic CPU gradient boosting code, target, decision times, expanding training splits and cost assumptions. No account, network connection, GPU, order routing or extra packages are required once the data is cached.

## Run on Windows

1. In ShallowCharts, load at least three complete BTCUSDT archive days. Prefer a long contiguous sample. The default first two days are only a smoke test.
2. Double-click **ShallowFlow.bat** in the repository root.
3. Open **ShallowFlow.html** inside the printed folder under `data/shallowflow/`. Each run gets a new folder. Existing files are never overwritten.

For an existing data directory or a longer experiment, run from the repository root in PowerShell. The examples below require more than 30 complete days in the selected directory.

```powershell
.\.venv\Scripts\python.exe -m shallowflow --days "D:\Charts\data\days\BTCUSDT" --warmup 30 --block 7 --cost-bp 12
.\.venv\Scripts\python.exe -m unittest discover -s tests -p test_shallowflow.py -v
```

## Protocol

- Read complete ShallowCharts format 3 folders with `meta.json`, `seconds.parquet` and `grid.parquet`. Check dates, aggregate trade counts, and buy/sell totals. Only cached dates are evaluated. Missing dates can create a large gap between training and test. Inspect the report before interpreting results.
- Every five minutes UTC, build 12 OHLCV-derived features from the previous 15, 60 and 300 seconds. The second arm adds 31 features, including signed trade volume, cumulative delta extremes, activity, proxies for absorption, volume concentration, point of control and diagonal imbalances across $10 buckets. Missing short windows are skipped. No full-day rankings or future prices enter features.
- Fit 32 depth-two regression trees sequentially to residuals using up to 16 bins fitted on training samples only. This small implementation is intended for pilots. Each test block is predicted once using only older dates. Earlier test dates become eligible for subsequent training. The last evaluation model for each arm is saved as JSON. Models are experimental.
- Estimate the move in basis points from the first recorded price at or after decision + 1 second to the first price at or after decision + 241 seconds. A 10-second gap at either proxy aborts the run. No overlapping positions, overnight trades, stops, take-profit orders or leverage. The first and last minutes of a day do not wrap across dates.
- Take a simulated long or short only when the absolute forecast exceeds the assumed round-trip cost. Default 12 bp (0.12%) is a scenario combining fees, spread and slippage. It is not an exchange fee quote. A print is only a price proxy. Historical book depth, actual fills, funding, market impact and liquidation mechanics are absent.
- Read `report.json` for each split and totals. Both CSV ledgers include flat decisions with counterfactual entry/exit prices. Net bp is the sum of signed price moves minus cost at equal notional, not a compounded account return. Drawdown uses closed trades only. The stress metric doubles costs on the same trades without changing which forecasts qualify.

A handful of days cannot establish an edge. Predefine the rules and hold back a fresh contiguous period before any comparison. Do not optimize parameters on this pilot and treat it as a new test. Compare against staying flat and monitor forecast error versus a zero forecast.
