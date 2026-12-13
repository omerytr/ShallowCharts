# ShallowFlow v5 · Large-print impact study

Offline research on BTCUSDT USD-M perpetual executions. A large print is a record in Binance's aggregate trade feed. The data has no customer ID, parent order ID or resting queue. The model cannot attribute executions to a particular trader or infer that a position was opened.

## Reproduce

The v2 files and the v5 cache are private inputs, excluded from Git. Use the root of the project with Python 3.12, Polars 2.1.0 and NumPy 2.3.5. Extract the v2 data to data/v2. The v5 research bundle contains the prepared data/v5flow equivalent. With the prepared cache skip the first command. To regenerate it instead, place the original September and October 2026 [aggregate trade ZIPs](https://data.binance.vision/?prefix=data/futures/um/monthly/aggTrades/BTCUSDT/) in data/raw/BTCUSDT. Use fresh output directories.

```powershell
python -m shallowflow.large_flow data/raw/BTCUSDT data/v2 data/v5flow
python -m shallowflow.impact_study data/v2 data/v5flow data/v5run
python -m unittest discover -s tests -p "test_*.py"
```

The first command streams whole days from ZIP files without writing extracted CSVs. Archive digests, counts and first/last IDs are compared to v2. Minute rows include the first print between one second inclusive and eleven seconds exclusive, used exclusively as a label price. Each day's notional cutoff is the previous completed UTC day's 99.9th percentile using the higher order statistic. September 1 supplies the first threshold. No day's own final distribution is used for its signals.

## Protocol

1. On a closed minute, require two or more large prints, at least 10% share of turnover and absolute signed large turnover of at least 60% of the large-print total. The last condition means at least 80% of that total is on one side. This is a volume-weighted condition. Skip missing print minutes in the trailing hour and reference discrepancies in the last five completed minutes. Earlier footprints may include discrepancies. Aggregate prices and reference bars can differ. A daily threshold derived after an outage can be affected the next day.
2. A continuation needs the prior 15-minute move, the candle body and the close relative to prior VWAP to agree with the large flow, with a close in the favorable 40% of the candle. A rejection needs a close in the opposite 40% plus an opposing body or failure to hold a 15-minute extreme. Signals with neither pattern are skipped.
3. Create separate models for the two patterns at 5, 15, 30 and 60 minutes. Model signed gross movement in units of trailing hourly one-minute volatility scaled by the square root of the horizon. Clip standardized training targets to ±4. Blend ridge and a 40-round depth-wise gradient booster equally. Convert the forecast to bp and subtract a fixed cost for the decision. This regularized score is an estimate, not a calibrated probability or guaranteed fill.
4. The 15-feature control has the same burst candidates, signal direction and clock, then uses price/volume context. The 31-feature model adds signed flow, concentration, persistence, short-window reaction, and prior-hour volume profile. The profile uses the last 12 completed five-minute buckets preceding the burst. The control isolates the contribution of extra predictors after preselection. It is not an independent comparison against a price-only strategy on all minutes.
5. Train on past events only. Refit at September 16, October 1 and October 16 UTC. The first fit starts September 2. Purge 62 minutes at the end of each training and evaluation block. September and October have appeared in prior studies, so these are development estimates. Model targets overlap during fitting. Execution permits a single position and an exit must have occurred by the next decision. The candidate ledger includes overlapping opportunities and must not be summed as a portfolio.
6. Pick the highest forecast above 12 bp among horizons not crossing 00:00, 08:00 or 16:00 UTC. This schedule is a funding proxy, not an actual funding history. If no score clears the cost, abstain. The delay is at least one second at both ends. A missing exit uses the next minute open and is flagged. The complete transaction cost is charged once per position. No stop, leverage, liquidation, funding debits, queue simulation or market impact model is included. The 15-minute rule reference takes all qualifying setups subject to overlap and time constraints.
7. Stress the identical trades at alternative costs. The [Binance fee example](https://www.binance.com/en-BT/support/faq/detail/360033544231) motivates maker/taker scenarios of 4, 7 and 10 bp before other costs. The 12 bp main case adds 2 bp to the two-taker example. Neither the fee tier nor the slippage of a specific account is known. Passive fills are never assumed for the main test.
8. Capacity is a diagnostic, separate from model training. The precheck allows up to 1% of the trailing 60-minute median turnover per hypothetical order. The second check uses 1% of actual same-side executed quote volume in both entry and exit minutes, after the fact. It cannot be a pre-trade predictor. Same-side minute VWAP is an alternative price reference. No calculation here identifies executable depth, queue position, or the impact of our own order.
9. Report a circular three-day block bootstrap of 46 daily sums including inactive days. Use 5,000 resamples and the paired difference to the control. The screening criteria in protocol.json are internal research gates. Short periods, earlier experimentation and sampling error limit inference. Passing does not authorize live orders.

## Files

- models.json contains the final refit for future research. It was trained after the walk-forward study. Its predictions cannot reproduce the older folds. Use scored_events.parquet or rerun the deterministic study to reproduce them.
- protocol.json records costs, date boundaries, source hashes and acceptance criteria. results.json reports each policy, fold, horizon, setup, session and diagnostic.
- flow_trades.csv, base_trades.csv and rule15_trades.csv are independent policy ledgers. daily.csv includes zero-trade dates. capacity.csv is for ex-post analysis only. Timestamps are UTC in seconds unless suffixed _ms. USDT is quote notional. Summed bp assume equal transaction sizes, never compound account returns.
- Clock, spread and depth limitations should be evaluated with contemporaneous quotes and actual fee tiers before interpreting an economic advantage.

For a separately authorized frozen test, --include-test on the cache builder also requires November. Use that larger cache with --frozen pointing to an existing development output folder in the study command and a fresh test output folder. The normal study never scores November. A failed development model should remain in research.
