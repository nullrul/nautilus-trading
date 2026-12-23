# Proposal

## Why

The goal is a system that keeps looking for strategies and puts the good ones in front of Rul to approve when it suits him. The pipeline can now trade approved pots on paper, and a pitch row can be rendered. Nothing yet finds candidates, tests them honestly or decides which to pitch. Rul does not want per-trade questions: research runs all the time, a pitch appears in the Pot proposals table, and he approves later.

## What Changes

- **Research job.** A command, `nt research run`, that takes a list of candidates (a registered strategy and a parameter set), tests each on past prices with costs, compares it with staying flat and with the baseline, and writes a pitch file only for candidates that win on a window they were not developed on. A new capability, `research-job`.
- **Trial record.** Every candidate tried is written down, winners and losers, so the number of tries is always known and a pitch states it.
- **Pitch files.** The job writes pitch files, not Notion rows. A Claude session adds each file to the Pot proposals table through the connector. The job never writes Notion and never sets Decision.

## Out of scope

- Turning on any schedule: the command is run by hand until Rul agrees to a schedule.
- Generating new strategy code by itself. Candidates are strategies already registered in the tree, with new parameters.
- Live or paper orders of any kind. The job only reads past prices.
- A historical data downloader for IBKR. The first version reads a local catalog; a downloader is a later change.

## Impact

New code in `nautilus/src/nautilus_trading/pipeline/research.py` and a `nt research` CLI group. It reuses `validation.py` (baselines, freeze, score once, decide), `known_answer.py` and `costs.py` (the Nautilus backtest with slippage) and `pitch.py`.
