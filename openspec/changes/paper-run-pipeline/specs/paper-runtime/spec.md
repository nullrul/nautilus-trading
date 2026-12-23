# Spec Delta

## Purpose

A thin runtime starts the validated strategy on IBKR prices and sends its orders to the paper account, and refuses everything else.

## ADDED Requirements

### Requirement: The runtime starts only from a matching manifest
The runtime SHALL load the strategy and config from a manifest and SHALL NOT accept a strategy or config from anywhere else. A failed manifest check SHALL stop the start before any connection is opened.

#### Scenario: Changed commit
- **WHEN** the code commit differs from the manifest
- **THEN** the runtime exits with the field named and has opened no connection

### Requirement: The runtime refuses a non-paper account
After connecting, and before any order, the runtime SHALL check that the gateway port is a paper port and that the account id starts with `DU`. It SHALL log the account type and the port, never the account number. On any other result it SHALL shut down without sending an order.

#### Scenario: A live account id
- **WHEN** a fake connection reports an account id that does not start with `DU`
- **THEN** the runtime shuts down and no order was sent

#### Scenario: A live port
- **WHEN** a fake connection reports a live port
- **THEN** the runtime shuts down and no order was sent

### Requirement: The node config builds without starting
The IBKR node config SHALL be buildable and testable without IB Gateway. Tests SHALL use a fake connection and SHALL NOT reach a gateway.

#### Scenario: Building the config
- **WHEN** the config is built in a test
- **THEN** it holds IBKR data and execution clients and the manifest's strategy, and nothing has connected

### Requirement: A baseline and one other strategy run side by side
The initial goal is a baseline pot and one other strategy pot, both trading on the paper account at the same time. The runtime SHALL load one manifest per pot into one node. Each pot SHALL have its own strategy id, its own start money and its own risk layer, and one pot's refused order or pause SHALL NOT stop the other. A manifest that fails its check SHALL stop the start for both.

#### Scenario: Two pots, one node
- **WHEN** the runtime starts with a baseline manifest and a second manifest
- **THEN** the node config holds both strategies with different strategy ids, and positions and audit rows are kept per pot

#### Scenario: One manifest fails
- **WHEN** the second manifest differs from what is running
- **THEN** the runtime exits naming the field and neither pot starts

### Requirement: One Nautilus version
Every repo SHALL pin the same Nautilus version, 1.231.0, with the `ib` extra. A test SHALL fail if the installed version differs.

#### Scenario: Version drift
- **WHEN** the installed Nautilus version is not 1.231.0
- **THEN** the version test fails

### Requirement: An always-on paper service the person turns on and off
The person SHALL turn the service on once and off with one command each. While on, it SHALL wait for US market hours, run the two-order milestone, and run the baseline and trend pots only after the milestone has passed. A refusal for a non-paper account, three failed milestone tries, or a `KILL` file SHALL stop it. The pots run SHALL start only the pots whose proposal is Approved, and the milestone SHALL wait for its own approval. No Claude session SHALL install, start or trigger it.

#### Scenario: The milestone has not passed
- **WHEN** the market is open and the milestone has not passed
- **THEN** only the milestone runs, and the pots do not start

#### Scenario: Kill file
- **WHEN** the `KILL` file exists
- **THEN** nothing runs

### Requirement: The service follows the US market calendar
The service SHALL treat US market holidays as closed days and 13:00 early closes as the day's end, and the pots SHALL stop 10 minutes before the day's actual close so they end flat.

#### Scenario: Early close
- **WHEN** the day is an early-close day such as 24 December 2026
- **THEN** the pots stop at 12:50 New York time

#### Scenario: Holiday
- **WHEN** the day is a market holiday such as 25 December 2026
- **THEN** no program starts a node
