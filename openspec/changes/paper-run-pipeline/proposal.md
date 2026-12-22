# Proposal

## Why

The design page "Design: paper trader (C4)", approved on 22 December 2026, splits the work in two. Agent Trader proposes strategies and owns validation, promotion and the scorecard. NautilusTrader defines the strategy interface, runs backtests, executes, and connects directly to IBKR. Nothing runs yet. This change builds the smallest Nautilus side that can prove the loop end to end without touching IB Gateway.

## What Changes

- **Manifest.** A file that records exactly what passed validation: strategy entry point, config hash, code commit, Nautilus version, catalog version and instrument. A new capability, `run-manifest`.
- **Thin runtime.** The paper node builder in `paper_trade/node_config.py` gets IBKR clients instead of Binance. It loads only from a manifest, refuses to start on any difference, and refuses to start unless the connection is a paper account. A new capability, `paper-runtime`.
- **Per-pot risk layer.** A base strategy class whose `submit_order` checks every order (daily loss, drawdown stop, position cap, kill switch) and writes an audit log. It replaces the `RiskGuard` mixin. A new capability, `pot-risk-layer`.
- **Validation for the futures pilot.** A frozen candidate is scored once against staying flat and against fixed one-contract exposure, with a cost stress and a single-use approval record. A new capability, `validation`.
- **Broker milestone.** One stock order and one dated futures order on the paper account, with each simulated fill reconciled to its recorded order. A new capability, `broker-milestone`. It needs the user's yes before anything connects.
- **One pinned Nautilus version** in every repo: 1.231.0, with the `nautilus_trader[ib]` extra.

## Out of scope

- The ten-agent competition and any second simulator.
- Automatic futures rolling, multiple pots running together, and a separate guard process (before real money).
- Anything against live accounts, and any scheduling.
- paper-trader: it leaves the dependency chain and stays in its repository.
- Notion writing. Notion stays where the user approves; the publisher that writes to it is a separate change.

## Impact

New code in `nautilus/src/nautilus_trading/` and `strategies/`. The `RiskGuard` mixin in `strategies/crypto/risk_guard.py` is replaced. `nautilus/pyproject.toml` pins one Nautilus version and adds the `ib` extra.
