# 03 — Local Quant Backtester

Local institutional-grade backtesting and statistical validation system.

## Structure
* `data/raw/` & `data/processed/` — Historical market data cache
* `engine/` — Core simulator, realistic execution/spread/commission/slippage model, and prop-firm account simulator
* `strategies/` — Local implementations mirroring StrategyTune logic
* `validation/` — Walk-forward analysis, Monte Carlo resampling, parameter sensitivity / heatmaps, regime testing, out-of-sample holdouts
* `reports/` — Tear sheets, equity/drawdown curves, and prop-challenge pass-rate simulations
* `tests/` — Unit tests and StrategyTune parity checks
