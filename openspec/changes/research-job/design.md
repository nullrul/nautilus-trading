# Design

## Flow

```mermaid
flowchart TD
    A[Candidate list] --> B[Backtest on develop window with costs]
    B --> C[Freeze the best per strategy]
    C --> D[Score once on the held-out window]
    D --> E{Beats flat and baseline after cost stress?}
    E -- no --> F[Trial record only]
    E -- yes --> G[Pitch file]
    G --> H[Claude session adds the row to Pot proposals]
    H --> I[Rul approves when it suits him]
```

## Decisions

- **One simulator.** Backtests run the real strategy in Nautilus's backtest engine with the slippage fill model. The simple scorer in `validation.py` only compares positions already produced by that run.
- **Honest numbers.** The held-out window is later in time than the develop window and is scored once per frozen candidate. The number of candidates tried is recorded and shown in the pitch, so a lucky winner out of many tries is visible. A cost stress of twice the costs must still win.
- **Small and reviewable.** One instrument and one bar size to start (SPY, daily and 1-minute where a catalog exists). Parameters come from an explicit list in a file, not from a search that grows by itself.
- **Pot key.** A winner gets the next free pot key of its strategy (for example Mom-001) and its pitch file carries the manifest id, so approval and the manifest match.
- **Where it runs.** On any machine with the catalog. It needs no Gateway and no Notion token.

## Open questions

- The first catalog: where SPY history comes from. Proposal: IBKR historical bars with delayed data, downloaded by a separate read-only step on the Mac.
- How many tries a pitch may come out of before it needs a stricter bar (proposal: report the count, no hard cap in the first version).

## Idea skills (checked 23 Dec)
Anthropic's `idea-generation` and `catalyst-calendar` skills (equity-research plugin, "Anthropic FSI", v0.1.2) are plain prompt files of 3 to 4 KB. The plugin ships no data connector, so they work from what the session can search or read; the catalyst skill itself says to verify dates against Bloomberg or FactSet, which we do not have. They are written to be asked questions, so a headless run must give every parameter up front. Their screens (value, growth, quality, short) need fundamentals we do not hold, so for now they only produce hypotheses. Each hypothesis must be turned into a price rule and tested like any other, with inputs dated on or before each test point. The plugin copy on disk carries no licence file; check the licence of the source repository before the skill text is copied into our tree. Until then the job calls the installed skill and copies nothing.
