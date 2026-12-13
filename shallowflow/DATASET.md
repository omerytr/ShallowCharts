# ShallowFlow dataset v2

Use the public Binance USD-M perpetual **BTCUSDT** monthly [aggTrades](https://data.binance.vision/?prefix=data/futures/um/monthly/aggTrades/BTCUSDT/) and [1-minute klines](https://data.binance.vision/?prefix=data/futures/um/monthly/klines/BTCUSDT/1m/) ZIPs. Keep signed-volume bars separate from price-level footprints. A minute bar cannot recover a price ladder or the sequence of trades. Neither source provides historical resting orders.

## Rebuild offline

Run from a ShallowCharts checkout on the research branch with its regular Python environment. Put the original monthly ZIP archives in a dedicated directory. Place matching publisher .CHECKSUM files beside them when available. Local SHA-256 records and ZIP CRC checks provide reproducibility and corruption checks. Only entries marked publisher_checksum have been compared to an external digest.

```powershell
$py = ".\.venv\Scripts\python.exe"
$raw = "D:\BTCUSDT"
$archives = (Get-ChildItem -Path $raw -Filter "BTCUSDT-aggTrades-????-??.zip").FullName
& $py -m shallowflow.tape @archives --out data/tape
& $py -m shallowflow.dataset --archives $raw --tape data/tape --output data/v2 --valid 2026-10-16 --test 2026-11-01
& $py -m shallowflow.validate_data data/v2 --table tape_flow
& $py -m shallowflow.validate_data data/v2 --table minute_flow
& $py -m unittest discover -s tests -p "test_shallowflow*.py"
```

To use a prepared dataset, extract it to data/v2 and run the validation commands only. This does not change the original chart replay or the v1 launcher. The optional --save option takes a fresh JSON path for a demonstration model. Never give a live agent access to these targets.

The v2 release uses October 2025 through November 2026 for minutes and September through November 2026 for tape. Use contiguous months for each series. Tape needs minute coverage and at least 60 minutes of earlier context. The loader checks the sequence of aggregate IDs, timestamps and volume conservation. Only month directories with a completed manifest are included. For interrupted builds, use a fresh output folder. Prices accept four decimal places and quantities three. The $10 bucket is a feature setting.

## Files

- minutes.parquet contains minute start ts (UTC epoch seconds), OHLC in USDT, volume in BTC, quote_volume in USDT, trade count, taker buy and sell quantities, buy_quote and signed BTC delta. No interpolation.
- footprints.parquet contains observed trades by five-minute **start** ts and lower-inclusive $10 price bucket. The bucket becomes available at ts + 300. first_ms and last_ms are transaction timestamps. This is the unfiltered audit table. Always check audit_flags.csv before using it.
- minute_flow.parquet uses 1, 5, 15 and 60 completed minutes. The entry proxy is the open at t + 60 seconds and the exit proxy the open at t + 300.
- tape_flow.parquet uses 15, 60 and 300 seconds, price-level volume profiles, cumulative delta excursions, and 15 and 60 minutes of prior context. Entry and exit proxies use the first trade from t + 1 and t + 241 respectively with at most 9 additional seconds of delay. The last decision of each UTC day is omitted. Long gaps do not get forward-filled.
- manifest.json lists feature columns, split boundaries, sources, missing windows and SHA-256 fingerprints. Read only the named features as predictors. Decision t and all *_ts fields use epoch seconds. The label y_bp is 10,000 times the exit-to-entry ratio minus 10,000. It excludes transaction costs, funding and impact. Neither label is an executable quote.
- audit_flags.csv records missing tape minutes, volume or taker-buy discrepancies over 1% of minute volume, or close discrepancies above 0.10 USDT. The raw o/h/l/c columns use 1/10000 USDT and bv/sv use 1/1000 BTC. Windows containing a flagged minute in the five-minute input or outcome interval are quarantined from the tape training table. This retrospective quality screen can bias evaluation. Do not treat it as a live decision filter. The reference minute series is left intact.

Both datasets use non-overlapping five-minute decision intervals. Their horizons use different price proxies. Do not concatenate rows across the two tables or count them as independent observations. Use the same time cuts for both. Targets crossing a boundary are purged. Validation fits a small gradient boosted regression model only on train. Compare its validation MAE in basis points against predicting zero. Keep test untouched until the rules and cost model are frozen. The results are for pipeline checks only.
