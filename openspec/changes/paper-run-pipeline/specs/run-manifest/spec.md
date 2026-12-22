# Spec Delta

## Purpose

A manifest records exactly what passed validation, so the runtime can run that and nothing else.

## ADDED Requirements

### Requirement: The manifest names everything that passed
A manifest SHALL record the strategy entry-point name, the config and its hash, the code commit, the Nautilus version, the catalog version, the instrument id, and the pot's strategy id. The backtest that validates a strategy SHALL write the manifest together with its order and fill log.

#### Scenario: A passing backtest
- **WHEN** a backtest of the reference strategy passes
- **THEN** a manifest exists with all of those fields, and the fill log sits beside it

### Requirement: The manifest is checked field by field
Loading a manifest SHALL recompute the config hash, the code commit, the Nautilus version, the catalog version and the instrument id, and SHALL fail on any difference, naming the field. A manifest with a missing field SHALL fail.

#### Scenario: Config changed after validation
- **WHEN** one config value differs from the one in the manifest
- **THEN** loading fails and names the config hash

#### Scenario: Matching manifest
- **WHEN** every field matches
- **THEN** loading returns the strategy and config the manifest names
