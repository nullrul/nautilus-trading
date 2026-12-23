# Spec Delta

## Purpose

Every order from a pot is checked before it is submitted, and every decision is logged. The checks do not depend on Nautilus's own balance or notional checks.

## ADDED Requirements

### Requirement: Every order passes the pot's checks
Every pot strategy SHALL extend one base class whose `submit_order` runs the checks. A refused order SHALL NOT reach the broker. Each pot's equity SHALL come from its own start money and its own positions.

#### Scenario: A refused order
- **WHEN** a pot submits an order that breaks a check
- **THEN** nothing is sent to the broker and the audit log has the order with the reason

### Requirement: Daily loss limit
When a pot's loss for the day reaches its limit, it SHALL refuse new orders for the rest of that trading day and SHALL accept them again the next trading day. Orders that only close positions SHALL still pass.

#### Scenario: A losing day
- **WHEN** the pot loses more than its daily limit on day two
- **THEN** its orders are refused for the rest of day two and accepted on day three

### Requirement: Drawdown stop
When a pot loses a set share of its start money, it SHALL refuse new orders until a person resumes it.

#### Scenario: A deep loss
- **WHEN** the pot's equity falls the set share below its start money
- **THEN** its orders are refused on every later day until it is resumed

### Requirement: Position cap
An order that would take a pot's open notional past its cap SHALL be refused.

#### Scenario: Over the cap
- **WHEN** an order would take the pot past its cap
- **THEN** it is refused with the reason `position_cap`

### Requirement: Kill switch
A kill switch SHALL stop every pot's orders, and SHALL survive a restart.

#### Scenario: Restart
- **WHEN** the kill switch is on and the runtime restarts
- **THEN** every order is still refused

### Requirement: Audit log
Every order, accepted or refused, SHALL be written to an SQLite audit log with the time, the pot, the side, the quantity, the result and the reason.

#### Scenario: Three decisions
- **WHEN** one order is accepted and two are refused
- **THEN** the log has three rows with the right reasons

### Requirement: Exits close the pot's own position
Pots run in hedging mode, so a strategy SHALL exit with `close_all_positions` or `close_position`. A test SHALL show that a plain opposite-side order opens a separate short.

#### Scenario: Plain opposite order
- **WHEN** a pot sells 10 after buying 10 with a plain order
- **THEN** it holds a long and a short, and a close call leaves it flat

### Requirement: A person's yes before an entry order
When a pot has `approval` set, an entry order SHALL wait for a person's yes and be sent only after it. No answer, a refusal or no way to ask SHALL mean no order. No Claude session SHALL answer a request.

#### Scenario: A yes
- **WHEN** the person approves an entry order through the system's own authentication prompt
- **THEN** the order is sent, after the limits are checked again, and the request and outcome are in the audit log

#### Scenario: No yes
- **WHEN** the request is refused, expires, or no approval source is installed
- **THEN** no order is sent and the audit log says why

#### Scenario: Closing a position
- **WHEN** a pot closes its position
- **THEN** no request is made

#### Scenario: Two orders at once
- **WHEN** a pot submits two entry orders together
- **THEN** the person is asked about them one at a time, in order

### Requirement: A pot trades only while its proposal is approved
A pot with `approval` set to `pot` SHALL send an entry order only while the person's Decision on its proposal row says Approved. An empty, Rejected or Retired Decision, a table that cannot be read, or a read older than five minutes SHALL mean no entry order. A closing order SHALL always be allowed. The Decision SHALL have no expiry and SHALL be read, never written, by the trading program. No Claude session SHALL write the Decision field.

#### Scenario: Approved
- **WHEN** the Decision of a pot's row is Approved
- **THEN** the pot enters trades within its limits, and nobody is asked per trade

#### Scenario: Not approved
- **WHEN** the Decision is empty, Rejected or Retired, or the table cannot be read
- **THEN** the pot sends no entry order and the audit log says `pot_not_approved`

#### Scenario: Retired while running
- **WHEN** the Decision changes from Approved to Retired during the day
- **THEN** the pot sends no new entry order from the next read, and still closes its position
