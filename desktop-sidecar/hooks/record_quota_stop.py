#!/usr/bin/env python3
"""Antigravity Stop Lifecycle Hook: record quota-interrupted conversations.

Zero LLM tokens consumed. Reads the Stop hook JSON payload from stdin:
- If the conversation stopped due to a quota/rate-limit error, queues its
  `conversationId` in `~/.gemini/antigravity/quota_resume_queue.json` so the
  background `quota-auto-resume` Sidecar can automatically send a resume
  message once quota recovers.
- If the conversation completed normally without a quota error, removes its
  `conversationId` from the queue so completed threads are never re-triggered.
"""

from __future__ import annotations

from contextlib import contextmanager
import json
import os
import re
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

try:
    import fcntl  # type: ignore[import-not-found]
except ImportError:
    fcntl = None  # type: ignore[assignment]

try:
    import msvcrt  # type: ignore[import-not-found]
except ImportError:
    msvcrt = None  # type: ignore[assignment]

QUEUE_PATH = Path(
    os.environ.get(
        "ANTIGRAVITY_QUOTA_QUEUE_PATH",
        str(Path.home() / ".gemini" / "antigravity" / "quota_resume_queue.json"),
    )
)
DEFAULT_COOLDOWN_SECONDS = int(
    os.environ.get("ANTIGRAVITY_QUOTA_DEFAULT_COOLDOWN", str(5 * 3600 + 300))
)

QUOTA_PATTERNS = [
    re.compile(r"\bquota\b", re.IGNORECASE),
    re.compile(r"rate[\s_-]*limit", re.IGNORECASE),
    re.compile(r"resource[\s_-]*exhausted", re.IGNORECASE),
    re.compile(r"\b429\b"),
    re.compile(r"5[\s-]*hour", re.IGNORECASE),
    re.compile(r"five[\s-]*hour", re.IGNORECASE),
    re.compile(r"limit\s+reached", re.IGNORECASE),
    re.compile(r"usage\s+limit", re.IGNORECASE),
    re.compile(r"too\s+many\s+requests", re.IGNORECASE),
    re.compile(r"配额|限额|额度用尽|频率限制"),
]

ISO_TS_RE = re.compile(
    r"(\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:?\d{2})?)"
)
REL_DURATION_RE = re.compile(
    r"(?:in|after|wait)\s+(?:(\d+)\s*(?:h|hr|hrs|hour|hours))?\s*(?:(\d+)\s*(?:m|min|mins|minute|minutes))?",
    re.IGNORECASE,
)


@contextmanager
def file_lock(lock_path: Path):
    """Cross-platform exclusive file lock (macOS/Linux fcntl + Windows msvcrt)."""
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with open(lock_path, "a+b") as lock_file:
        if fcntl is not None:
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)
        elif msvcrt is not None:
            lock_file.seek(0, os.SEEK_END)
            if lock_file.tell() == 0:
                lock_file.write(b"\0")
                lock_file.flush()
            locked = False
            for _ in range(50):
                try:
                    lock_file.seek(0)
                    msvcrt.locking(lock_file.fileno(), msvcrt.LK_NBLCK, 1)
                    locked = True
                    break
                except OSError:
                    time.sleep(0.1)
            try:
                yield
            finally:
                if locked:
                    try:
                        lock_file.seek(0)
                        msvcrt.locking(lock_file.fileno(), msvcrt.LK_UNLCK, 1)
                    except OSError:
                        pass
        else:
            yield


def is_quota_error(termination_reason: str, error_text: str) -> bool:
    if not error_text:
        return False
    reason_upper = (termination_reason or "").upper()
    if reason_upper not in ("ERROR", "MAX_TOKEN_BUDGET_EXCEEDED", ""):
        return False
    return any(pattern.search(error_text) for pattern in QUOTA_PATTERNS)


def parse_resume_after(error_text: str, now_ts: float) -> float:
    """Extract an explicit reset time from error text if present, else fallback."""
    iso_match = ISO_TS_RE.search(error_text)
    if iso_match:
        raw = iso_match.group(1).replace(" ", "T")
        if raw.endswith("Z"):
            raw = raw[:-1] + "+00:00"
        try:
            dt = datetime.fromisoformat(raw)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            ts = dt.timestamp()
            if ts > now_ts:
                return ts + 60.0  # 1-minute safety buffer after advertised reset
        except ValueError:
            pass

    for match in REL_DURATION_RE.finditer(error_text):
        hours = int(match.group(1) or 0)
        minutes = int(match.group(2) or 0)
        total_sec = hours * 3600 + minutes * 60
        if total_sec >= 60:
            return now_ts + total_sec + 60.0

    return now_ts + DEFAULT_COOLDOWN_SECONDS


def update_queue(
    queue_path: Path,
    conversation_id: str,
    enqueue_entry: dict[str, Any] | None,
) -> None:
    queue_path.parent.mkdir(parents=True, exist_ok=True)
    lock_path = queue_path.with_suffix(".lock")
    with file_lock(lock_path):
        data: dict[str, Any] = {"version": 1, "items": {}}
        if queue_path.exists():
            try:
                loaded = json.loads(queue_path.read_text(encoding="utf-8"))
                if isinstance(loaded, dict) and isinstance(loaded.get("items"), dict):
                    data = loaded
            except (OSError, json.JSONDecodeError):
                pass

        if enqueue_entry is not None:
            data["items"][conversation_id] = enqueue_entry
        else:
            data["items"].pop(conversation_id, None)

        tmp_fd, tmp_name = tempfile.mkstemp(
            dir=str(queue_path.parent), prefix=".queue.", suffix=".tmp"
        )
        try:
            with os.fdopen(tmp_fd, "w", encoding="utf-8") as tmp_f:
                json.dump(data, tmp_f, ensure_ascii=False, indent=2)
            os.replace(tmp_name, queue_path)
        except Exception:
            if os.path.exists(tmp_name):
                os.unlink(tmp_name)
            raise


def main() -> int:
    try:
        raw_input = sys.stdin.read().strip()
        payload = json.loads(raw_input) if raw_input else {}
    except json.JSONDecodeError:
        payload = {}

    conversation_id = str(payload.get("conversationId") or "").strip()
    termination_reason = str(payload.get("terminationReason") or "").strip()
    error_text = str(payload.get("error") or "").strip()

    if conversation_id:
        now_ts = time.time()
        if is_quota_error(termination_reason, error_text):
            resume_after = parse_resume_after(error_text, now_ts)
            entry = {
                "conversationId": conversation_id,
                "workspacePaths": payload.get("workspacePaths") or [],
                "cwd": payload.get("cwd") or "",
                "modelName": payload.get("modelName") or "",
                "terminationReason": termination_reason,
                "error": error_text[:500],
                "interruptedAt": now_ts,
                "interruptedAtIso": datetime.fromtimestamp(
                    now_ts, tz=timezone.utc
                ).isoformat(),
                "resumeAfter": resume_after,
                "resumeAfterIso": datetime.fromtimestamp(
                    resume_after, tz=timezone.utc
                ).isoformat(),
                "attempts": 0,
            }
            try:
                update_queue(QUEUE_PATH, conversation_id, entry)
            except Exception:
                # Never block agent shutdown if disk write fails.
                pass
        elif termination_reason.upper() == "NO_TOOL_CALL" and not error_text:
            # Conversation completed normally; remove any stale queue entry.
            try:
                update_queue(QUEUE_PATH, conversation_id, None)
            except Exception:
                pass

    # Allow the Stop hook to finish cleanly without forcing immediate continuation.
    sys.stdout.write(json.dumps({"decision": "stop"}) + "\n")
    sys.stdout.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
