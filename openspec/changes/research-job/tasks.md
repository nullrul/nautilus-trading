# Tasks

## 1. Core

- [x] 1.1 Candidate list file and trial record (`pipeline/research.py`). Verify the missing-data and losing-candidate scenarios with a tiny synthetic catalog
- [ ] 1.2 Backtest one candidate with costs through the Nautilus engine and score it against flat and the baseline. Verify against the known answer in `known_answer.py`
- [ ] 1.3 Freeze, score once on the later window, cost stress, and the pitch decision. Verify the pass-then-fail scenario and the refusal to score twice
- [ ] 1.4 Write pitch files in the agreed pitch format (with the proposal-template thread) and `nt research run`. Verify that no Notion or Gateway call is possible from the command

- [ ] 1.5 Idea skills as a candidate source: headless step that runs idea-generation and catalyst-calendar with fixed parameters (the skills ask for direction, cap, sector, style, universe and horizon, so the job supplies them) and turns each idea into a dated rule on the candidate list. Verify that an input dated after the test point rejects the candidate

## 2. Later, with Rul's yes

- [ ] 2.1 A read-only historical data step for SPY on the Mac
- [ ] 2.2 A schedule for `nt research run`
