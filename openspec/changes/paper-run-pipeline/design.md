# Design

## Context

- The Binance paper wiring already shows the shape: `build_paper_trade_node_config` builds a `TradingNodeConfig` with `ImportableStrategyConfig` (`paper_trade/node_config.py:59-126`), and `run_paper_trade` builds the node and installs SIGINT and SIGTERM handlers (`:129-147`). The IBKR runtime reuses this and swaps the clients.
- Strategies are found through entry points (`nautilus/pyproject.toml:50-58`), loaded by `_discover_strategy_specs` (`cli/_strategy_specs.py:321-354`). A `StrategySpec` carries the strategy and config import paths (`specs.py:80-105`).
- Two backtest spikes on Nautilus 1.224.0 and 1.231.0 showed that pots with their own strategy ids keep separate positions in hedging mode, that the IBKR node config builds without starting, and that daily loss, drawdown stop, position cap, kill switch and audit log work in a backtest. The scripts are `spike_two_pots.py` and `spike_pot_risk.py`.

## Decisions

1. **Pin Nautilus 1.231.0.** It is the latest stable. 2.0.0 is still a release candidate. Both spike scripts pass on it. The IBKR adapter needs the `nautilus_trader[ib]` extra (it imports `ibapi`).
2. **The manifest is a YAML file.** The runtime recomputes each field and compares. Any difference stops the start before a connection is opened.
3. **The paper check is a hard check.** The port must be a paper port (4002 or 7497) and the account id must start with `DU`. The check runs on connect, before any order, and fails closed. paper-trader's two checks disagree (`books.py:60-62` uses a "D" prefix, `place.py:107` uses "DU"); this change uses "DU".
4. **Risk checks live in the base class.** Every pot strategy extends `PotStrategy`, whose `submit_order` runs the checks, so a strategy cannot skip them. Each pot's equity comes from its own start money and its own positions. The layer does not rely on Nautilus's own balance or notional checks: Astra's review found that 1.224's margin path skips them, and they are re-verified on the pinned version before any paper connection.
5. **Hedging mode and exits.** Pots run in hedging mode so each keeps its own positions on the shared account. A plain opposite-side order then opens a separate short, so strategies exit with `close_all_positions` or `close_position`.
6. **The scorecard reads Nautilus's order and fill log.** It does not recompute fills.
7. **Futures.** Dated contracts only. Expiry, multiplier, tick value, currency and exchange session are verified before use. Continuous prices are research only. Positions end flat before the cutoff, with no roll.

## Open points

- Where the manifest file lives and who writes it when validation moves into Agent Trader. This change writes it from a backtest in this repo.
- Whether the reconciliation code in agentic-trader (`bridge/reconcile.py`) is reused or rewritten for the milestone.
