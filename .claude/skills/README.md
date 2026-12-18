# Shared skills

Project skills that Claude Code loads in every session, including cloud workers.

Vendored from [mattpocock/skills](https://github.com/mattpocock/skills) at commit `349eb10` (MIT, see `LICENSE-mattpocock-skills`). Only the agent-specific `agents/openai.yaml` files were dropped.

Also vendored from [pstack](https://github.com/backnotprop/pstack) (a mirror of Cursor's pstack by Poteto, MIT, see `LICENSE-pstack`) at commit `9e96163`: seven standalone skills, listed below, plus seven more taken from the Claude Code port [michael-denyer/pstack-claude](https://github.com/michael-denyer/pstack-claude) (same MIT license) at commit `e7a3384`: `principle-explain-the-number`, `principle-make-operations-idempotent`, `principle-prove-it-works`, `principle-test-behavior-not-implementation`, `principle-model-the-domain`, `principle-type-system-discipline` and `blast-radius`. They are marked user-invoked only (`disable-model-invocation`).

| Skill | Why we have it |
| --- | --- |
| `tdd` | Test-first strategy work and bug fixes |
| `diagnosing-bugs` | Disciplined loop for failing backtests, wrong fills, flaky runs |
| `research` | Background agent gathers primary-source facts (APIs, papers) into a file |
| `domain-modeling` | Glossary and ADRs for trading terms (pot, proposal, fill) |
| `codebase-design` | Vocabulary for deep modules and clear interfaces |
| `grilling`, `grill-me`, `grill-with-docs` | Stress-test a design before building; the last one records decisions as ADRs |
| `handoff` | Compact a session for the next agent |
| `principle-fix-root-causes` | Debugging: fix the first wrong decision, not the symptom (pstack) |
| `principle-foundational-thinking` | Get core types and data shape right before logic (pstack) |
| `principle-guard-the-context-window` | Keep bulk output in subagents (pstack) |
| `unslop` | Strip AI tells from docs and Notion write-ups (pstack) |
| `no-comments` | Delete needless code comments, fix the workaround behind each, offer lint/type encodings for real constraints (pstack) |
| `why` | Cited read on design rationale and regressions; `no-comments` calls it (pstack) |
| `principle-explain-the-number` | Honest numbers: find what limits a backtest or speedup before trusting it (pstack) |
| `principle-make-operations-idempotent` | Order and loop steps that survive crashes and retries (pstack) |
| `principle-prove-it-works` | Run it before calling it done (pstack) |
| `principle-test-behavior-not-implementation` | Tests that survive refactors (pstack) |
| `principle-model-the-domain` | Types that mirror trading concepts (pstack) |
| `principle-type-system-discipline` | Lean on mypy strict (pstack) |
| `blast-radius` | Find what else a change could break, by running code (pstack) |
| `bro` | Restate the last message in plain words (pstack) |

Not vendored: Pocock's issue-tracker skills (`to-spec`, `to-tickets`, `triage`, `wayfinder`, `implement*`, `code-review`, `pr`) need the tracker setup skill and overlap with our OpenSpec flow and `/code-review`. `no-comments` also cites pstack's `poteto-mode`, `architect` and `principle-redesign-from-first-principles`, which are not vendored; it works without them. pstack-claude's plugin install (`/plugin marketplace add michael-denyer/pstack-claude`) carries the full set, including the router `poteto-mode`; we vendored only skills that stand alone. The rest of pstack is Cursor-specific (`Task` subagent types, `.cursor/` paths, model setup via `setup-pstack`), and `principle-never-block-on-the-human` contradicts our rule that unclear points go to the user. Garry Tan's gstack depends on its own install under `~/.claude/skills/gstack/bin`, which cloud workers do not have.
