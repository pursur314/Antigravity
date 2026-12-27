#!/usr/bin/env bash
set -euo pipefail

# Convenience wrapper for macOS / Linux; delegates to cross-platform install.py.
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec python3 "$SCRIPT_DIR/install.py" "$@"
