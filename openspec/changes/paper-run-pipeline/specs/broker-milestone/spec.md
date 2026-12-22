# Spec Delta

## Purpose

The next milestone is one stock order and one dated futures order on the IBKR paper account. It waits for the user's yes before anything connects.

## ADDED Requirements

### Requirement: The milestone waits for a yes
Nothing SHALL connect to IB Gateway, and no paper order SHALL be placed, until the user has said yes to that run. Tests SHALL never reach a gateway.

#### Scenario: No yes yet
- **WHEN** the milestone code runs in a test
- **THEN** it uses a fake connection and opens no socket

### Requirement: Two orders, each reconciled
The milestone SHALL place one stock order and one dated futures order on the paper account and reconcile each simulated fill to its recorded order. The futures contract's expiry, multiplier, tick value, currency and exchange session SHALL be verified first. The futures position SHALL end flat before the cutoff, with no roll.

#### Scenario: Both fills match
- **WHEN** both orders fill
- **THEN** each fill matches one recorded order by id, side, quantity and price

#### Scenario: A disconnect after submission
- **WHEN** the connection drops after an order is submitted
- **THEN** the runtime reconciles before it resumes
