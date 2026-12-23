# Tasks

Write the test first in every task. Tests use fakes and never reach IB Gateway, Notion or `claude`. `make lint` and `make test` pass at the end of every group. Groups 1 to 5 need no account and no network beyond installing packages.

## 1. Pin the version

- [x] 1.1 Pin `nautilus_trader[ib]==1.231.0` in `nautilus/pyproject.toml` and lock it. Add a test that fails when the installed version differs. Verify "One Nautilus version"
- [x] 1.2 Re-run `spike_two_pots.py` and `spike_pot_risk.py` as tests and keep them as the starting point for groups 3 and 4

## 2. Manifest

- [x] 2.1 Write the manifest writer and loader with its field-by-field check. Verify every scenario in `specs/run-manifest/spec.md`

## 3. Per-pot risk layer

- [x] 3.1 Write `PotStrategy` with daily loss, drawdown stop, position cap and the SQLite audit log, from `spike_pot_risk.py`. Verify every scenario in `specs/pot-risk-layer/spec.md` except the kill switch
- [x] 3.2 Add the kill switch that survives a restart, and the test that a plain opposite order opens a separate short
- [ ] 3.3 Replace the `RiskGuard` mixin in `strategies/crypto/risk_guard.py` and move its users to `PotStrategy`. Re-verify on the pinned version that the layer does not rely on Nautilus's own balance or notional checks

## 4. Thin runtime

- [x] 4.1 Add the IBKR node builder beside `paper_trade/node_config.py`, built but not started, with a fake connection
- [x] 4.2 Start only from a manifest. Verify "The runtime starts only from a matching manifest"
- [x] 4.3 Add the hard paper check with a fake connection. Verify both "refuses a non-paper account" scenarios
- [x] 4.4 Let the runtime load one manifest per pot (a baseline and one other strategy) into one node, with per-pot ids and risk layers. Verify the two-pot scenarios in `specs/paper-runtime/spec.md` with fakes

## 5. Validation

- [x] 5.1 Add the reference strategy as an entry point and the synthetic futures contract. Verify both known-answer scenarios with `FillModel(prob_slippage=1.0)`
- [x] 5.2 Add the baselines, the cost stress, freeze-then-score-once and the single-use approval. Verify every scenario in `specs/validation/spec.md`

- [x] 5.3 Add the two pots for the initial goal: the baseline `hold_one` and the trend pot `ema_trend`, both on the risk-layer base class. Verify them side by side in one backtest, with costs charged per pot

## 6. Broker milestone (waits for the user's yes)

- [x] 6.1 Write the stock and dated futures order code against the fake connection, with reconciliation and the restart check. Verify the scenarios in `specs/broker-milestone/spec.md` with fakes
- [ ] 6.2 Ask the user for a yes, then run the milestone on the paper account. Do not start this task without it
  - Driver ready, not yet run: `cd nautilus && uv run python -m nautilus_trading.pipeline.milestone_run`

## 7. Approvals and the always-on service

- [x] 7.1 Add the approval gate to `PotStrategy` with a swappable source, the Mac dialog with Touch ID or password, and a fake for tests. Verify the three scenarios in `specs/pot-risk-layer/spec.md`
- [x] 7.2 Add the paper service, the pots run and `scripts/paper_service.sh on|off|status`. Verify the two service scenarios in `specs/paper-runtime/spec.md` with fakes
- [x] 7.4 Replace the per-trade ask with approval of each pot in a Notion proposals table (read-only, fails closed); the per-trade Mac dialog stays as an opt-in source
- [x] 7.5 Render a pitch row for the Pot proposals table that never sets Decision and refuses account numbers (`pipeline/pitch.py`)
- [ ] 7.3 Rul turns the service on and answers the first requests on the Mac
