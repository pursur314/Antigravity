#!/usr/bin/env bash
set -euo pipefail

# Safely installs the zero-token Quota Auto-Resume Stop Hook + Sidecar
# into ~/.gemini/config/ without overwriting existing hooks or sidecars.

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CONFIG_DIR="${ANTIGRAVITY_CONFIG_DIR:-$HOME/.gemini/config}"
HOOK_INSTALL_DIR="$CONFIG_DIR/hooks/quota-auto-resume"
SIDECAR_INSTALL_DIR="$CONFIG_DIR/sidecars/quota-auto-resume"
HOOKS_JSON="$CONFIG_DIR/hooks.json"

mkdir -p "$HOOK_INSTALL_DIR" "$SIDECAR_INSTALL_DIR"

cp "$SCRIPT_DIR/hooks/record_quota_stop.py" "$HOOK_INSTALL_DIR/record_quota_stop.py"
chmod +x "$HOOK_INSTALL_DIR/record_quota_stop.py"

cp "$SCRIPT_DIR/sidecar/sidecar.json" "$SIDECAR_INSTALL_DIR/sidecar.json"
cp "$SCRIPT_DIR/sidecar/watcher.py" "$SIDECAR_INSTALL_DIR/watcher.py"
chmod +x "$SIDECAR_INSTALL_DIR/watcher.py"

# Safely merge the Stop hook into ~/.gemini/config/hooks.json
python3 - "$HOOKS_JSON" "$HOOK_INSTALL_DIR/record_quota_stop.py" <<'PY'
import json
import os
import sys
from pathlib import Path

hooks_path = Path(sys.argv[1])
script_path = sys.argv[2]

data = {}
if hooks_path.exists():
    raw = hooks_path.read_text(encoding="utf-8").strip()
    if raw:
        data = json.loads(raw)

data["quota-auto-resume-recorder"] = {
    "enabled": True,
    "Stop": [
        {
            "type": "command",
            "command": f'python3 "{script_path}"',
            "timeout": 10,
        }
    ],
}

hooks_path.parent.mkdir(parents=True, exist_ok=True)
hooks_path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
print(f"Updated {hooks_path}")
PY

echo ""
echo "Installation complete!"
echo "  - Stop Hook installed: $HOOK_INSTALL_DIR/record_quota_stop.py"
echo "  - Hooks registry updated: $HOOKS_JSON"
echo "  - Sidecar installed: $SIDECAR_INSTALL_DIR/"
echo ""
echo "Next steps in Antigravity Desktop App:"
echo "  1. Open the Automations tab in the left sidebar and turn ON 'Quota Auto-Resume Watcher'."
echo "  2. Enable Settings > General > Prevent sleep (so your machine stays awake during reset)."
echo "  3. Set an unattended-friendly permission preset (e.g. Auto) or allowlist for your project."
echo "  4. (Optional, recommended) Install & sign in to Antigravity CLI ('agy') so the watcher"
echo "     reads live quota via 'agy usage --json' with zero LLM tokens."
