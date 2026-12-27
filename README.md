# Antigravity 5-Hour Quota Auto-Resume Kit (Desktop App & Cloud)

Quota-saving setup to automatically resume interrupted large tasks across both **Antigravity Desktop App** and **Antigravity Cloud (Remote Agents)** without burning quota on idle LLM polling.

## Why This Design Saves Quota

| Environment | Mechanism | Idle / Waiting Token Cost | Resumes All Interrupted Threads? |
| :--- | :--- | :--- | :--- |
| **Desktop App** | `Stop` Hook + Background `Sidecar` + `agy usage --json` + `agentapi send-message` | **0 tokens** (pure local Python process + zero-token CLI quota probe) | **Yes** — sends resume directly to every interrupted `conversationId` with full original context |
| **Cloud (Remote Agents)** | `one_off` trigger at reset time **or** self-pausing `cron` trigger (`skip_if_still_running: true`) + `TASKS.md` ledger | **0 tokens** after tasks complete (auto-pauses itself) | **Yes** — all large tasks tracked in `TASKS.md` continue sequentially from checkpoints |

---

## 1. Desktop Antigravity App Setup (Zero-Token Exact Auto-Resume)

Clone or pull this repository on your desktop computer, then run:

```bash
chmod +x desktop-sidecar/install.sh
./desktop-sidecar/install.sh
```

What `install.sh` installs (non-destructively):
1. **Stop Lifecycle Hook** (`~/.gemini/config/hooks.json` -> `hooks/quota-auto-resume/record_quota_stop.py`):
   - Whenever *any* conversation terminates with a quota/rate-limit error, records its `conversationId` into `~/.gemini/antigravity/quota_resume_queue.json`.
   - Removes the `conversationId` if the conversation completes normally.
2. **Background Sidecar** (`~/.gemini/config/sidecars/quota-auto-resume/`):
   - Managed automatically by the Antigravity App (**0 LLM tokens while waiting**).
   - When the queue is non-empty, checks live quota recovery via `agy usage --json` (zero-token official CLI command) — or falls back to the parsed reset timestamp / 5h5m cooldown if `agy` is not installed.
   - As soon as quota recovers, calls `agentapi send-message <conversation_id> "..."` to wake up **every interrupted conversation in place**.

### Required Desktop App Settings
1. Open **Automations** in the left sidebar and enable **Quota Auto-Resume Watcher**.
2. Open **Settings > General** and enable **Prevent sleep** (and **Keep in menu bar** if you close windows).
3. Ensure your project uses an unattended-friendly permission preset (e.g. **Auto** or scoped allowlists) so resumed runs do not stall on approval dialogs.

---

## 2. Cloud Remote Agents Setup (Lowest-Quota Auto-Resume)

Cloud sessions already have the global **`quota-auto-resume`** skill installed and workspace rules in [`GEMINI.md`](./GEMINI.md):

1. **Before starting a large task**, list milestones in [`TASKS.md`](./TASKS.md) (or ask Antigravity to initialize it with `/plan`).
2. **Choose the most quota-saving resume mode**:
   - **Zero idle waste (best)**: Check your reset countdown in **Settings > Usage**, then tell Antigravity: *"Set a one-off resume trigger for 5 minutes after reset."*
   - **Unattended multi-cycle**: Enable the paused **self-stopping** scheduled trigger in **Scheduled Tasks** (or ask Antigravity to activate it). It uses `skip_if_still_running: true` and automatically pauses itself once all items in `TASKS.md` are checked `[x]`.

---

## 3. Extra Official Quota-Stretching Tips
- Use **Orchestrator** (frontier planner + fast **Gemini Helium** executor) for large coding runs.
- Run `/plan` before `/goal` to bound scope and verification commands.
- Optionally enable **Settings > Usage > Enable AI credit overages** (personal paid Pro/Ultra) or organization PAYG credits (Workspace Team) if you want zero pauses during peak runs.
