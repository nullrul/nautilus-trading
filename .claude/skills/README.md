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

## pstack plugin

`.claude/settings.json` declares the [pstack-claude](https://github.com/michael-denyer/pstack-claude) plugin (Claude Code port of Cursor's pstack, MIT). Claude Code asks to trust the marketplace on first open, then installs it. Its skills appear as `pstack:<name>`, for example `pstack:poteto-mode`.

Things to know:
- `principle-never-block-on-the-human` tells agents to proceed on reversible work. Our rule is that unclear points go to the user and anything touching IB Gateway, paper orders or schedules waits for a yes. The project rule wins.
- The plugin sets its own subagent and model routing (`setup-pstack`).
- Its `tdd` overlaps ours. Ours is the unprefixed `tdd`.
- Not auto-updated. Bump by reinstalling.

## Rest of Pocock's pack

Also vendored, but they overlap with how we already work, so use them on purpose:
- Issue-tracker flow (`to-spec`, `to-tickets`, `triage`, `wayfinder`, `implement`, `implement-spec`, `pr`): they publish to an issue tracker. Run `setup-matt-pocock-skills` first, and note our specs live in OpenSpec and our task status in Notion. `ask-matt` routes between them.
- `pocock-code-review`: renamed from `code-review` so it does not shadow the built-in `/code-review`. Internal references were updated.
- `pr`: our PR bodies must start with the attribution lines from the project instructions. Those win.
- `git-guardrails-claude-code`: installs hooks that block `git push` and similar. Cloud workers push to their branch, so do not run it there.
- Course- or TypeScript-specific, low value here: `scaffold-exercises`, `migrate-to-shoehorn`, `teach`, `wizard`.
- Left out: Pocock's `in-progress/` folder, which he has not released.

Garry Tan's gstack depends on its own install under `~/.claude/skills/gstack/bin`, which cloud workers do not have.
