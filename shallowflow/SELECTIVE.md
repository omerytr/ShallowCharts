# ShallowFlow v4 · Selective order flow research

Run from the research branch with Python 3.12, NumPy and Polars after extracting the v2 dataset into data/v2.

```powershell
python -m unittest discover -s tests -p "test_*.py"
python -m shallowflow.selective data/v2 data/research-v4
```

Use a new output directory. The command is offline. It writes selector.json before loading the validation period, then validation.json, validation_events.csv and validation_daily.csv. There is no broker interface. The trading rules are testable adaptations of the public [direction, location and aggression framework](https://www.chartacademy.com/masterclass/complete-order-flow-trading-system). The numerical definitions and BTCUSDT implementation are project choices.

## Information available at a decision

At t, the candle covers [t−5 min, t). The reference hour is the 12 five-minute bars immediately before that candle. Reconstruct the profile from executed volume in $10 buckets. Starting at the highest-volume bucket (POC), grow left or right by the larger adjacent volume to 70% coverage. Resolve ties downward. VAL and VAH are the outer edges. Direction is hourly displacement divided by total absolute close-to-close travel including the first open. A magnitude of at least 0.35 marks directional conditions.

The code reads minutes, footprints and quality flags directly. The v2 supervised table had an ex-post outcome-quality exclusion. This version skips a decision only for missing history or flags already in the 65-minute input. No outcome quality filter is used. Flags are retrospective data checks and might not be available in real time. The scan stops early enough to fit the entire maximum outcome horizon before each time split.

## Candidate rules

- **Failed auction.** Price crosses and reclaims an hourly extreme, closes at least 55% of the way back across the candle, and shows delta divergence, trapped aggression, absorption or a stack. Fades against a directional hour are excluded.
- **Absorption.** A value edge is reclaimed toward the prior POC. Volume reaches 1.25 times the previous hourly average five-minute volume, opposing delta reaches 10% of volume, the candle closes in the favorable 40% and the body does not move against the signal. Failed auctions take priority.
- **Continuation.** The prior hour is directional and its last price is on the same side of VWAP. Price crosses outward through the value edge, closes in the favorable 40% and shows aligned delta of at least 10% plus at least three consecutive diagonal imbalances at 3:1. The compared price buckets must be adjacent and present.

The short rules mirror the long rules. Discard conflicting directions. A sweep here means crossing an observed price extreme. Trapped aggression uses opposing candle delta with a favorable final minute. The divergence proxy compares CVD at the signal close with CVD at the close of the earlier extreme bar. These are inferences from executions, not observations of individual traders or queued orders.

## Labels and evaluation

A trade enters at the open one minute after the decision. Stop distance is 1.25 times the mean high-low range of the preceding hour's bars as a fraction of signal close, with a 15 bp floor. Target is 1.5 times the stop distance. Exit after 20 minutes at the latest. Stop gaps use the opening price and favorable gaps use the target. If both levels are hit within a minute and its open resolves neither, the stop is assumed first. Positions stay reserved until the exit minute ends. Charge a fixed 12 bp round trip for every trade. No funding, liquidation, queue position, intrabar path or account compounding is simulated.

Each opportunity is labeled 1 for a strictly positive net return and 0 otherwise. A ridge logistic classifier with 25 features and a training-only scaler ranks the opportunities. The intercept is unpenalized. Training spans September 1–October 5, 2026. The 75th percentile of scores on October 6–15 fixes the cutoff without using calibration outcomes. This is a rank cutoff rather than a guaranteed success probability. The share accepted can change. Decisions from October 16–31 use frozen weights and cutoff. All dates use UTC. The same October window was used in earlier research, so it is development evidence.

Both simulations enforce one position at a time independently. A skipped trade can free capacity for a later trade. The event ledger distinguishes score pass, execution under rules alone, and execution after selection. Pre-execution event summaries may overlap. Daily confidence intervals resample UTC days with replacement 5,000 times. They are descriptive for this short sample. A research screen requires at least 30 selected trades, positive net sum and positive lower daily interval. It is not a live deployment criterion.

Calling decision_at with closed bars, ladders, flags and a UTC five-minute boundary scores one window without future prices. It returns a candidate or skip. A separate simulation manages overlap. November is reserved. The optional --test mode reads November using saved parameters. Use it only after freezing a viable strategy. Do not tune on those results.
