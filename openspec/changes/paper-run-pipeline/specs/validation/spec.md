# Spec Delta

## Purpose

One frozen candidate is scored once against honest baselines, and an approval activates exactly what was scored.

## ADDED Requirements

### Requirement: One reference strategy with a known answer
The first validation SHALL use one reference strategy on a synthetic dated futures contract with a multiplier of 10 and a tick of 0.25. It SHALL use Nautilus's backtest engine with a fill model that slips one tick every time. No second simulator SHALL be added.

#### Scenario: One tick of slippage each side
- **WHEN** the strategy buys at 100 and sells at 101 with a fee of 1 on each side and one tick of slippage on each side
- **THEN** net P&L is 3: gross 10, minus fees 2, minus slippage 5

#### Scenario: Two ticks of slippage each side
- **WHEN** the same trade has two ticks of slippage on each side
- **THEN** net P&L is minus 2

### Requirement: Baselines and cost stress
A candidate SHALL be compared with staying flat and with fixed one-contract exposure over the same eligible sessions: net P&L, drawdown and time exposed, under the same collateral and costs. If inputs are missing, or the result fails a cost stress, validation SHALL produce no proposal.

#### Scenario: Costs erase the result
- **WHEN** the candidate beats the baselines before costs and loses to staying flat after the cost stress
- **THEN** no proposal is produced

### Requirement: Freeze, then score once
A candidate SHALL be frozen, then scored once on a chronological window that was not used to develop it.

#### Scenario: Rescoring
- **WHEN** the same frozen candidate is scored a second time
- **THEN** the second score is refused

### Requirement: Single-use approval
An approval SHALL cover the exact rule, parameters, versions, data, dated contract, costs and limits, and SHALL be kept locally. A second approval of the same manifest SHALL activate nothing again. Changed inputs SHALL need a new review.

#### Scenario: Duplicate approval
- **WHEN** the same manifest is approved twice
- **THEN** one activation exists

### Requirement: A restart duplicates no fills
After a restart, the pipeline SHALL reconcile its recorded orders with its fills before it resumes, and SHALL NOT book a fill twice.

#### Scenario: Restart mid-run
- **WHEN** the run restarts after a fill was recorded
- **THEN** the fill appears once
