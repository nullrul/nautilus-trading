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

## OpenSpec

`openspec-*` skills and the `/opsx:*` commands in `.claude/commands/opsx/` drive the OpenSpec flow (explore, propose, apply, verify, archive). Copied from paper-trader's setup (`openspec` CLI 1.15.0). Specs and changes live in `openspec/`. Project context for them is in `openspec/config.yaml`.

## pstack plugin

`.claude/settings.json` declares the [pstack-claude](https://github.com/michael-denyer/pstack-claude) plugin (Claude Code port of Cursor's pstack, MIT). Claude Code asks to trust the marketplace on first open, then installs it. Its skills appear as `pstack:<name>`, for example `pstack:poteto-mode`.

Things to know:
- `principle-never-block-on-the-human` tells agents to proceed on reversible work. Our rule is that unclear points go to the user and anything touching IB Gateway, paper orders or schedules waits for a yes. The project rule wins.
- The plugin sets its own subagent and model routing (`setup-pstack`).
- Its `tdd` overlaps ours. Ours is the unprefixed `tdd`.
- Not auto-updated. Bump by reinstalling.

## Not taken from Pocock

His issue-tracker flow (`to-spec`, `to-tickets`, `triage`, `wayfinder`, `implement*`, `pr`, `ask-matt`, `setup-matt-pocock-skills`) and `code-review` are left out: our specs live in OpenSpec and task status in Notion. The same goes for his course- and TypeScript-specific skills and the unreleased `in-progress/` folder. `tdd` mentions a `code-review` skill; use the built-in `/code-review`.

Garry Tan's gstack depends on its own install under `~/.claude/skills/gstack/bin`, which cloud workers do not have.
