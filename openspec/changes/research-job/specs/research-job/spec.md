# Spec Delta

## Purpose

A command tests candidate strategies honestly on past prices and produces pitch files only for winners, with the number of tries on record.

## ADDED Requirements

### Requirement: Test candidates on past prices with costs
The research job SHALL run each candidate (a registered strategy and a parameter set) in the Nautilus backtest engine on a develop window of a local catalog, with the same slippage and fee model as validation. It SHALL NOT connect to IB Gateway, place orders, or write to Notion.

#### Scenario: A candidate is run
- **WHEN** a candidate is on the list and the catalog covers the develop window
- **THEN** one backtest runs and its net result after costs is recorded

#### Scenario: Missing data
- **WHEN** the catalog does not cover a window
- **THEN** no result is produced for that candidate and the reason is recorded

### Requirement: Every try is recorded
The job SHALL write a trial record for every candidate it runs, winners and losers, with the parameters, windows, result and reason. A pitch SHALL state how many candidates were tried in the same run.

#### Scenario: A losing candidate
- **WHEN** a candidate loses to staying flat after costs
- **THEN** it appears in the trial record with the reason and no pitch file is written

### Requirement: Score once on a later window
A candidate that passes on the develop window SHALL be frozen and scored once on a later window that was not used to choose its parameters. It SHALL be pitched only if it beats staying flat and the baseline after a cost stress of twice the costs.

#### Scenario: Passes on develop, fails later
- **WHEN** a frozen candidate loses on the held-out window
- **THEN** no pitch file is written and a second scoring of the same candidate is refused

### Requirement: Pitch files, never decisions
For each winner the job SHALL write one pitch file in the strategy tear sheet format of Pot proposals (thesis, rules, risk limits, backtest after costs, when it fails), plus the manifest id and the number of candidates tried in the same run kept beside it in the file. The job SHALL NOT set a Decision, write to Notion, or start a pot.

#### Scenario: A winner
- **WHEN** a candidate wins on the held-out window
- **THEN** one pitch file exists and nothing trades until the person sets Decision to Approved

### Requirement: Idea skills only propose candidates
The job MAY take candidate ideas from Anthropic's idea-generation and catalyst-calendar skills (equity-research plugin). An idea from a skill SHALL be written to the candidate list as a rule with fixed parameters, and SHALL then go through the same backtest, freeze, single scoring and rejection rules as any other candidate. A skill SHALL NOT run orders, write Notion, set a Decision or skip a check.

#### Scenario: A skill idea loses
- **WHEN** a skill proposes a candidate that does not beat flat and the baseline after cost stress
- **THEN** it is recorded as tried and rejected with the reason, and no pitch file is written

#### Scenario: No later information
- **WHEN** a candidate uses an event date, a screen result or any figure from a skill
- **THEN** the backtest SHALL use only values dated on or before each test point, and a candidate whose inputs cannot be dated is rejected

### Requirement: Runs only when started
The research job SHALL run only when the command is started. No schedule SHALL be created without the person's yes.

#### Scenario: Nothing scheduled
- **WHEN** the change is merged
- **THEN** no scheduled job exists
