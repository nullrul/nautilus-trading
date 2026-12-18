# Shared skills

Project skills that Claude Code loads in every session, including cloud workers.

Vendored from [mattpocock/skills](https://github.com/mattpocock/skills) at commit `349eb10` (MIT, see `LICENSE-mattpocock-skills`). Only the agent-specific `agents/openai.yaml` files were dropped.

| Skill | Why we have it |
| --- | --- |
| `tdd` | Test-first strategy work and bug fixes |
| `diagnosing-bugs` | Disciplined loop for failing backtests, wrong fills, flaky runs |
| `research` | Background agent gathers primary-source facts (APIs, papers) into a file |
| `domain-modeling` | Glossary and ADRs for trading terms (pot, proposal, fill) |
| `codebase-design` | Vocabulary for deep modules and clear interfaces |
| `grilling`, `grill-me`, `grill-with-docs` | Stress-test a design before building; the last one records decisions as ADRs |
| `handoff` | Compact a session for the next agent |

Not vendored: Pocock's issue-tracker skills (`to-spec`, `to-tickets`, `triage`, `wayfinder`, `implement*`, `code-review`, `pr`) need the tracker setup skill and overlap with our OpenSpec flow and `/code-review`. Garry Tan's gstack depends on its own install under `~/.claude/skills/gstack/bin`, which cloud workers do not have.
