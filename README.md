# Antigravity 5-Hour Quota Auto-Resume Kit (macOS / Linux / Windows & Cloud)

Quota-saving, cross-platform setup to automatically resume interrupted large tasks across **Antigravity Desktop App (macOS, Linux, Windows)** and **Antigravity Cloud (Remote Agents)** without burning quota on idle LLM polling.

## Why This Design Saves Quota

| Environment | Mechanism | Idle / Waiting Token Cost | Resumes All Interrupted Threads? |
| :--- | :--- | :--- | :--- |
| **Desktop App (macOS / Linux / Windows)** | `Stop` Hook + Background `Sidecar` + `agy usage --json` + `agentapi send-message` | **0 tokens** (pure local Python process + zero-token CLI quota probe) | **Yes** — sends resume directly to every interrupted `conversationId` with full original context |
| **Cloud (Remote Agents)** | `one_off` trigger at reset time **or** paused-when-idle Cloud Automation + `TASKS.md` ledger | **0 tokens** when paused; fast zero-tool exit when all items are `[x]` | **Yes** — all large tasks tracked in `TASKS.md` continue sequentially from checkpoints |

---

## 1. Desktop Antigravity App Setup (One-Line Install on Any OS)

Clone or pull this repository on any computer, then run the universal Python installer:

### macOS / Linux
```bash
git clone https://github.com/pursur314/Antigravity.git && cd Antigravity
python3 desktop-sidecar/install.py
# (or: ./desktop-sidecar/install.sh)
```

### Windows (PowerShell / CMD)
```powershell
git clone https://github.com/pursur314/Antigravity.git
cd Antigravity
python desktop-sidecar\install.py
```

What `install.py` installs (safely & non-destructively into `~/.gemini/config/`):
1. **Cross-platform `Stop` Lifecycle Hook** (`hooks.json` -> `hooks/quota-auto-resume/record_quota_stop.py`):
   - Whenever *any* conversation stops due to a quota/rate-limit error, records its `conversationId` into `~/.gemini/antigravity/quota_resume_queue.json` using cross-platform file locking (`fcntl` on macOS/Linux, `msvcrt` on Windows).
   - Automatically removes `conversationId` on normal completion.
2. **Background `Sidecar`** (`sidecars/quota-auto-resume/`):
   - Uses your exact Python interpreter path (`sys.executable`) so it works reliably on Windows, macOS, and Linux.
   - Managed automatically by the Antigravity App (**0 LLM tokens while waiting**).
   - Probes live quota recovery via `agy usage --json` (zero-token official CLI command) when `agy` is installed, or falls back to the parsed reset timestamp / 5h 5m cooldown.
   - Once quota recovers, calls `agentapi send-message <conversation_id> "..."` to wake up **every interrupted conversation in place**.
3. **Global Reusable Skill** (`skills/quota-auto-resume/SKILL.md`):
   - Automatically discovered by Antigravity Desktop App and CLI across all projects on that machine.

### Required Desktop App Settings (Once Per Machine)
1. Open **Automations** in the left sidebar and enable **Quota Auto-Resume Watcher**.
2. Open **Settings > General** and enable **Prevent sleep** (and **Keep in menu bar** if you close windows).
3. Ensure your project uses an unattended-friendly permission preset (e.g. **Auto** or scoped allowlists) so resumed runs do not stall on approval dialogs.
4. *(Optional, recommended)* Install and sign in to Antigravity CLI (`agy`) for exact zero-token quota reset detection via `agy usage --json`.

---

## 2. Switching Between Multiple Computers

- **Cloud Remote Agents + Automations**: Synced automatically to your Google account — works seamlessly from any computer or mobile device.
- **Desktop Local Projects**: Keep [`TASKS.md`](./TASKS.md) and milestone commits pushed to Git so any machine can `git pull` and resume from the exact checkpoint.
- **Remote Control**: Enable **Settings > System > Environments > Enable Remote Control** on your primary workstation to steer its active local sessions from another laptop or phone.

---

## 3. Extra Official Quota-Stretching Tips
- Use **Orchestrator** (frontier planner + fast **Gemini Helium** executor) for large coding runs.
- Run `/plan` before `/goal` to bound scope and verification commands.
- Optionally enable **Settings > Usage > Enable AI credit overages** (personal paid Pro/Ultra) or organization PAYG credits (Workspace Team) if you want zero pauses during peak runs.
