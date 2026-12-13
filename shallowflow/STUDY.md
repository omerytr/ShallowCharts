# ShallowFlow CPU benchmark

A reproducible research comparison for the two v2 datasets. No API keys, order routing, live polling or exchange connections. Training is isolated from the chart server. The local benchmark uses NumPy 2.3.5 and Polars 2.1.0 on Python 3.12.

## Run from the repository root

Extract the v2 archive into data/v2. Run in a separate environment with NumPy and Polars.

```powershell
python -m unittest discover -s tests -p "test_*.py"
python -m shallowflow.study data/v2 data/research-v3
```

The output directory must be new. Training and validation use only the train and validation partitions. The default run keeps the November 2026 holdout unscored. To compare official library implementations in a new run, install lightgbm, xgboost and catboost in the research environment and use the optional command below. This path requires all three libraries and raises an error on import failure.

```powershell
python -m shallowflow.study data/v2 data/research-vendor --vendor
```

The local tree learners are independent histogram boosting implementations. LeafWise splits the best available leaf. DepthWise grows a level at a time with regularization. Symmetric uses one shared condition per level. They do not implement the full LightGBM, XGBoost or CatBoost packages. The optional vendor path is separate and was not used for the local benchmark.

## Method

- Use the manifest feature allowlist. Fit all scalers, quantiles and weights on training only. Ignore metadata, entry and exit prices, and labels as features.
- Trees use 80 rounds, learning rate 0.06, training targets clipped to ±80 bp, and training-only histogram cuts. Each tree learner has a separate price and volume control using 20 features for tape and 16 for minutes.
- TCN uses causal convolutions with dilations 1, 2 and 4. The one-block Transformer uses two causal attention heads, learned position vectors, a feed-forward network and residual connections. Both use 16 channels, five epochs of Adam and Huber loss. Eight five-minute steps are left-padded at missing intervals. Weights and scalers use NPZ without pickle.
- Ensemble is the arithmetic mean of three flow tree predictions, TCN and Transformer. Matched controls compare trees separately. No neural models are included in the tree-only control mean.
- The target is the gross four-minute price change in basis points. Both tables have five-minute decisions. Minute data enters at the next minute open. Tape uses the first observed trade at least one second after the decision. See DATASET.md for quality filters and limitations. Never add the two tables' results together.
- On October 16–31, forecasts must exceed 12 bp in absolute value to trade. Each equal-notional position incurs 12 bp round trip once. This is a scenario, not a quoted fee. No funding, leverage or exchange matching. Net bp sums are not compounded portfolio returns.
- The candidate screen requires at least 30 simulated trades and positive net bp on validation. This is a research choice, not a significance threshold. The error leader is distinct from the candidate. A model can win on error while abstaining on all decisions.
- An exploratory activity check sets each model's threshold at its own 95th percentile of absolute forecasts on October 16–19. It tests the remaining October 20–31 days at the same 12 bp cost. This threshold uses validation forecasts and does not determine the candidate.
- Positive paired gain means lower MAE after adding flow. Percentile intervals resample matched UTC days 5,000 times. Just sixteen days and a retrospective tape quality filter limit inference. The intervals do not account for model selection.
- Validation output includes a forecast ledger, diagnostic results, control metrics and weights. Only after freezing the rules for a future test should a researcher invoke the existing directory with --test. This computes holdout diagnostics for all frozen models. Never use the holdout to tune the next round.

```powershell
python -m shallowflow.study data/v2 data/research-v3 --test
```
