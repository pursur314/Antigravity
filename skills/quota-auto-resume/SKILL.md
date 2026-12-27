---
name: quota-auto-resume
description: Quota-saving auto-resume workflow for large long-running tasks in Google Antigravity (both Desktop App and Cloud Remote Agents). Use whenever the user starts a large multi-hour task, asks to prevent 5-hour quota interruptions, wants interrupted tasks to resume automatically after quota resets, or asks to configure quota-efficient scheduled resume rules.
---

# Quota-Saving Auto-Resume Workflow (Desktop App & Cloud Remote Agents)

Use this workflow whenever running a large project or multi-hour task that may hit Antigravity's rolling 5-hour quota limit, to ensure zero lost progress, minimal wasted quota, and automatic continuation once quota resets.

## 1. Mandatory Checkpoint Discipline (Both Desktop & Cloud)

Before starting heavy implementation on a large task:

1. Maintain a root-level task ledger `TASKS.md` (or update the existing one) with atomic, verifiable checklist items:
   - `[ ]` Pending
   - `[~]` In Progress (include current file/branch/step note)
   - `[x]` Done (verified by build/tests)
   - `[!]` Blocked (note exact reason)
2. After completing each atomic milestone:
   - Run the relevant verification command (tests/build/lint).
   - Update `TASKS.md` immediately and record the next concrete step under `## Current Checkpoint`.
   - Create a clean local `git commit` checkpoint when working in a Git repository.
3. Keep quota burn efficient:
   - Run `/plan` first on large changes to lock down exact files, scope, and verification commands before invoking `/goal`.
   - Prefer **Orchestrator** (planner + Gemini Helium/Hydrogen executor) or lighter models for repetitive edits/searches.
   - Do not spawn redundant parallel workers when quota headroom is low.

## 2. Cloud Remote Agents — Lowest-Quota Auto-Resume

Cloud environments do not run local desktop Sidecars, so use Antigravity's built-in triggers (`create_trigger` / `update_trigger` / `delete_trigger`) or Automations in the most quota-efficient mode:

### Mode A (Zero Idle Waste — Recommended when reset time is known)
If the user provides their next 5-hour quota reset time (from **Settings > Usage**), create a **one-off** trigger (`schedule_type: "one_off"`) set to **3–5 minutes after reset** with `resume_current_conversation: true`:
- Fires exactly once right after quota refreshes.
- Consumes **zero** idle polling tokens.

### Mode B (Unattended Multi-Cycle Cloud Automation)
When running unattended across multiple 5-hour cycles:
- Keep the cloud automation **Paused** when idle and toggle **Active** when a large task starts.
- Ensure the prompt checks `TASKS.md` first: if all items are `[x]` complete (or only `[!]` blockers remain), exit immediately without extra tool calls and remind the user to pause the automation (or call `update_trigger(state="paused")` if permitted).

## 3. Desktop Antigravity App — Zero-Token Exact Auto-Resume

For the Desktop App, polling with an LLM wastes quota. Instead, use Antigravity's native zero-token primitives (compatible with macOS, Linux, and Windows):

1. **Lifecycle `Stop` Hook** (`~/.gemini/config/hooks.json`):
   - Triggered on `Stop` events.
   - If `terminationReason == "ERROR"` and `error` indicates quota/rate-limit exhaustion, records `conversationId` in `~/.gemini/antigravity/quota_resume_queue.json`.
   - Removes `conversationId` on normal completion (`NO_TOOL_CALL`).
2. **Background `Sidecar`** (`~/.gemini/config/sidecars/quota-auto-resume/`):
   - Runs a lightweight local Python watcher (**0 LLM tokens while waiting**).
   - Uses `agy usage --json` (zero-token CLI quota probe) when `agy` is installed, or falls back to the parsed reset timestamp / default cooldown.
   - Once quota recovers, resumes every queued conversation in place via `agentapi send-message <conversation_id> "<resume prompt>"`.
3. **Unattended Desktop Prerequisites**:
   - Enable **Settings > General > Prevent sleep** in Antigravity App.
   - Configure an unattended-friendly permission preset (e.g. **Auto** or scoped allowlists).
