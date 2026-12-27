# Project Rules: Quota-Saving Auto-Resume & Checkpoints

When executing any multi-step or large engineering task in this repository:

## 1. Persistent Task Ledger (`TASKS.md`)
- Maintain [TASKS.md](./TASKS.md) as the single source of truth for active large tasks.
- Break work into small, verifiable items using:
  - `[ ]` Pending
  - `[~]` In Progress (note current file/step)
  - `[x]` Done (verified by build/tests)
  - `[!]` Blocked (note exact reason)
- After each atomic milestone, verify with tests/build, update `TASKS.md` (including `## Current Checkpoint`), and create a local `git commit` so work can resume cleanly after any 5-hour quota pause.

## 2. Quota-Efficient Execution
- For large changes, run `/plan` before `/goal` to define exact files, scope, and verification commands.
- Prefer **Orchestrator** (planner + Gemini Helium/Hydrogen executor) or lighter models for routine edits/searches.
- Avoid unnecessary parallel workers when remaining quota is low.

## 3. Cloud Trigger Self-Stopping Rule
- Whenever woken by a scheduled resume trigger, check `TASKS.md` first:
  - If pending (`[ ]`) or in-progress (`[~]`) items remain, continue executing from the checkpoint.
  - If all items are `[x]` complete (or all remaining items are `[!]` blocked requiring human input), immediately pause or delete the active resume trigger (`update_trigger(state="paused")` or `delete_trigger`) so zero quota is spent on idle runs.
