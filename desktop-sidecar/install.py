#!/usr/bin/env python3
"""Cross-platform installer for Antigravity Quota Auto-Resume Kit.

Works natively on macOS, Linux, and Windows:
- Installs the zero-token `Stop` lifecycle hook and safely merges it into
  `~/.gemini/config/hooks.json` (preserving any existing hooks).
- Installs the background `quota-auto-resume` Sidecar into
  `~/.gemini/config/sidecars/quota-auto-resume/`, pinning the active Python
  interpreter (`sys.executable`) so it works reliably on Windows and Unix.
- Installs the reusable `quota-auto-resume` global skill into
  `~/.gemini/config/skills/quota-auto-resume/SKILL.md`.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import stat
import sys
from pathlib import Path


def make_executable(path: Path) -> None:
    if os.name == "nt":
        return
    mode = path.stat().st_mode
    path.chmod(mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def install(config_dir: Path, python_exe: str) -> None:
    script_dir = Path(__file__).resolve().parent
    repo_root = script_dir.parent

    hook_src = script_dir / "hooks" / "record_quota_stop.py"
    sidecar_manifest_src = script_dir / "sidecar" / "sidecar.json"
    watcher_src = script_dir / "sidecar" / "watcher.py"
    skill_src = repo_root / "skills" / "quota-auto-resume" / "SKILL.md"

    hook_install_dir = config_dir / "hooks" / "quota-auto-resume"
    sidecar_install_dir = config_dir / "sidecars" / "quota-auto-resume"
    skill_install_dir = config_dir / "skills" / "quota-auto-resume"
    hooks_json_path = config_dir / "hooks.json"

    hook_install_dir.mkdir(parents=True, exist_ok=True)
    sidecar_install_dir.mkdir(parents=True, exist_ok=True)
    skill_install_dir.mkdir(parents=True, exist_ok=True)

    # 1. Install Stop hook script
    hook_dst = hook_install_dir / "record_quota_stop.py"
    shutil.copy2(hook_src, hook_dst)
    make_executable(hook_dst)

    # 2. Install Sidecar watcher & write sidecar.json with exact Python interpreter
    watcher_dst = sidecar_install_dir / "watcher.py"
    shutil.copy2(watcher_src, watcher_dst)
    make_executable(watcher_dst)

    manifest = json.loads(sidecar_manifest_src.read_text(encoding="utf-8"))
    manifest["command"] = python_exe
    (sidecar_install_dir / "sidecar.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    # 3. Safely merge Stop hook entry into ~/.gemini/config/hooks.json
    hooks_data = {}
    if hooks_json_path.exists():
        raw = hooks_json_path.read_text(encoding="utf-8").strip()
        if raw:
            hooks_data = json.loads(raw)

    hooks_data["quota-auto-resume-recorder"] = {
        "enabled": True,
        "Stop": [
            {
                "type": "command",
                "command": f'"{python_exe}" "{hook_dst}"',
                "timeout": 10,
            }
        ],
    }
    hooks_json_path.write_text(
        json.dumps(hooks_data, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    # 4. Install global reusable Skill for desktop App & CLI
    skill_dst = skill_install_dir / "SKILL.md"
    if skill_src.exists():
        shutil.copy2(skill_src, skill_dst)

    print("Installation complete!")
    print(f"  - Python interpreter: {python_exe}")
    print(f"  - Stop Hook installed: {hook_dst}")
    print(f"  - Hooks registry updated: {hooks_json_path}")
    print(f"  - Sidecar installed: {sidecar_install_dir}")
    if skill_src.exists():
        print(f"  - Global Skill installed: {skill_dst}")
    print("")
    print("Next steps in Antigravity Desktop App:")
    print("  1. Open the Automations tab in the left sidebar and turn ON 'Quota Auto-Resume Watcher'.")
    print("  2. Enable Settings > General > Prevent sleep (so your machine stays awake during reset).")
    print("  3. Set an unattended-friendly permission preset (e.g. Auto) or allowlist for your project.")
    print("  4. (Optional, recommended) Install & sign in to Antigravity CLI ('agy') so the watcher")
    print("     reads live quota via 'agy usage --json' with zero LLM tokens.")


def main() -> int:
    default_cfg = os.environ.get(
        "ANTIGRAVITY_CONFIG_DIR", str(Path.home() / ".gemini" / "config")
    )
    parser = argparse.ArgumentParser(
        description="Install Antigravity zero-token Quota Auto-Resume kit (macOS/Linux/Windows)."
    )
    parser.add_argument(
        "--config-dir",
        default=default_cfg,
        help=f"Target Antigravity config directory (default: {default_cfg})",
    )
    parser.add_argument(
        "--python",
        default=sys.executable,
        help="Python executable path recorded in hooks.json and sidecar.json",
    )
    args = parser.parse_args()
    install(Path(args.config_dir).expanduser().resolve(), args.python)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
