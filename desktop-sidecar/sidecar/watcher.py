#!/usr/bin/env python3
"""Antigravity App Sidecar: Zero-token quota recovery watcher & auto-resumer.

Runs as a managed background Sidecar under `~/.gemini/config/sidecars/quota-auto-resume/`.
Consumes ZERO LLM tokens while idle or waiting for quota reset:
1. Watches `~/.gemini/antigravity/quota_resume_queue.json` populated by the
   `Stop` lifecycle hook (`record_quota_stop.py`).
2. When the queue is empty, sleeps silently.
3. When interrupted conversations exist:
   - If `agy` CLI is installed, calls `agy usage --json` (zero-token official
     CLI command) to check live remaining quota and exact reset time.
   - Otherwise falls back to each entry's `resumeAfter` timestamp.
4. Once quota recovers, invokes `agentapi send-message <conversation_id> <prompt>`
   for every queued interrupted conversation (staggered by a few seconds) so all
   interrupted threads continue automatically with their original context intact.
"""

from __future__ import annotations

from contextlib import contextmanager
import json
import logging
import os
import shutil
import subprocess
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

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [quota-auto-resume] %(levelname)s %(message)s",
)
log = logging.getLogger("quota-auto-resume")

QUEUE_PATH = Path(
    os.environ.get(
        "ANTIGRAVITY_QUOTA_QUEUE_PATH",
        str(Path.home() / ".gemini" / "antigravity" / "quota_resume_queue.json"),
    )
)
POLL_SECONDS = int(os.environ.get("ANTIGRAVITY_QUOTA_POLL_SECONDS", "120"))
MIN_GRACE_SECONDS = int(os.environ.get("ANTIGRAVITY_QUOTA_MIN_GRACE_SECONDS", "90"))
MIN_REMAINING_PCT = float(os.environ.get("ANTIGRAVITY_QUOTA_MIN_REMAINING_PCT", "5"))
STAGGER_SECONDS = float(os.environ.get("ANTIGRAVITY_QUOTA_STAGGER_SECONDS", "3"))
MAX_ATTEMPTS = int(os.environ.get("ANTIGRAVITY_QUOTA_MAX_ATTEMPTS", "6"))
RETRY_BACKOFF_SECONDS = int(os.environ.get("ANTIGRAVITY_QUOTA_RETRY_BACKOFF", "600"))
AGY_BIN = os.environ.get("ANTIGRAVITY_AGY_BIN", "agy")
AGENTAPI_BIN = os.environ.get("ANTIGRAVITY_AGENTAPI_BIN", "agentapi")

DEFAULT_RESUME_PROMPT = os.environ.get(
    "ANTIGRAVITY_QUOTA_RESUME_PROMPT",
    (
        "5 小时配额已恢复，请自动从上次中断处继续完成剩余任务。"
        "如果工作区存在 TASKS.md，请先核对进度并更新检查点；"
        "全部完成后进行验证并汇总结果。"
    ),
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


def load_and_mutate_queue(mutator) -> Any:
    """Atomically read, optionally mutate, and persist the queue JSON."""
    QUEUE_PATH.parent.mkdir(parents=True, exist_ok=True)
    lock_path = QUEUE_PATH.with_suffix(".lock")
    with file_lock(lock_path):
        data: dict[str, Any] = {"version": 1, "items": {}}
        if QUEUE_PATH.exists():
            try:
                loaded = json.loads(QUEUE_PATH.read_text(encoding="utf-8"))
                if isinstance(loaded, dict) and isinstance(loaded.get("items"), dict):
                    data = loaded
            except (OSError, json.JSONDecodeError):
                log.warning("Queue file unreadable; resetting empty structure.")

        before = json.dumps(data, sort_keys=True)
        result = mutator(data)
        after = json.dumps(data, sort_keys=True)

        if after != before:
            tmp_fd, tmp_name = tempfile.mkstemp(
                dir=str(QUEUE_PATH.parent), prefix=".queue.", suffix=".tmp"
            )
            try:
                with os.fdopen(tmp_fd, "w", encoding="utf-8") as tmp_f:
                    json.dump(data, tmp_f, ensure_ascii=False, indent=2)
                os.replace(tmp_name, QUEUE_PATH)
            except Exception:
                if os.path.exists(tmp_name):
                    os.unlink(tmp_name)
                raise
        return result


def _parse_iso_timestamp(value: Any) -> float | None:
    if isinstance(value, (int, float)) and value > 1_000_000_000:
        return float(value)
    if not isinstance(value, str) or not value.strip():
        return None
    raw = value.strip()
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(raw)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.timestamp()
    except ValueError:
        return None


def _extract_quota_records(node: Any, out: list[dict[str, Any]]) -> None:
    """Recursively discover quota bucket objects inside `agy usage --json`."""
    if isinstance(node, list):
        for item in node:
            _extract_quota_records(item, out)
        return
    if not isinstance(node, dict):
        return

    pct: float | None = None
    for key in (
        "remainingPercent",
        "remaining_percent",
        "percentRemaining",
        "percent_remaining",
        "remainingPct",
    ):
        val = node.get(key)
        if isinstance(val, (int, float)):
            pct = float(val)
            break

    if pct is None:
        for key in ("remainingFraction", "remaining_fraction", "fractionRemaining"):
            val = node.get(key)
            if isinstance(val, (int, float)):
                pct = float(val) * 100.0 if float(val) <= 1.0 else float(val)
                break

    if pct is None:
        for key in ("usedPercent", "used_percent", "percentUsed", "percent_used"):
            val = node.get(key)
            if isinstance(val, (int, float)):
                pct = max(0.0, 100.0 - float(val))
                break

    reset_ts: float | None = None
    for key in ("resetTime", "reset_time", "resetsAt", "resets_at", "resetAt"):
        parsed = _parse_iso_timestamp(node.get(key))
        if parsed is not None:
            reset_ts = parsed
            break

    label_parts = [
        str(node.get(k))
        for k in ("model", "modelName", "modelGroup", "model_group", "group", "name", "id", "label")
        if node.get(k)
    ]
    if pct is not None or reset_ts is not None:
        out.append(
            {
                "label": " ".join(label_parts).lower(),
                "remaining_pct": pct,
                "reset_ts": reset_ts,
            }
        )

    for v in node.values():
        if isinstance(v, (dict, list)):
            _extract_quota_records(v, out)


def probe_agy_quota() -> list[dict[str, Any]] | None:
    """Call `agy usage --json` (zero LLM tokens). Returns None if CLI unavailable."""
    agy_path = shutil.which(AGY_BIN)
    if not agy_path:
        return None
    try:
        proc = subprocess.run(
            [agy_path, "usage", "--json"],
            capture_output=True,
            text=True,
            timeout=25,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        log.warning("Failed to run `agy usage --json`: %s", exc)
        return None

    if proc.returncode != 0 or not proc.stdout.strip():
        log.debug("`agy usage --json` exited %s", proc.returncode)
        return None

    try:
        parsed = json.loads(proc.stdout)
    except json.JSONDecodeError:
        log.debug("`agy usage --json` output was not pure JSON")
        return None

    records: list[dict[str, Any]] = []
    _extract_quota_records(parsed, records)
    return records if records else None


def is_quota_ready_for_entry(
    entry: dict[str, Any],
    quota_records: list[dict[str, Any]] | None,
    now_ts: float,
) -> tuple[bool, str]:
    """Decide whether an interrupted conversation is ready to resume."""
    interrupted_at = float(entry.get("interruptedAt") or 0)
    next_retry_at = float(entry.get("nextRetryAt") or 0)

    if now_ts < next_retry_at:
        return False, "waiting for retry backoff"

    if now_ts - interrupted_at < MIN_GRACE_SECONDS:
        return False, "in initial grace period"

    # Prefer live zero-token quota telemetry from `agy usage --json` when available.
    if quota_records:
        model_hint = str(entry.get("modelName") or "").lower()
        matched = [
            r for r in quota_records
            if model_hint and model_hint != "auto" and model_hint in r["label"]
        ]
        target = matched if matched else quota_records
        pcts = [r["remaining_pct"] for r in target if r["remaining_pct"] is not None]
        if pcts:
            # Conservative: ensure the bottleneck (min remaining %) for the relevant
            # bucket(s) has recovered above MIN_REMAINING_PCT.
            min_pct = min(pcts)
            if min_pct >= MIN_REMAINING_PCT:
                return True, f"agy usage reports {min_pct:.1f}% remaining"
            return False, f"agy usage reports {min_pct:.1f}% remaining (< {MIN_REMAINING_PCT}%)"

    # Fallback: wait until the recorded `resumeAfter` timestamp.
    resume_after = float(entry.get("resumeAfter") or 0)
    if resume_after <= now_ts:
        return True, "cooldown timer reached"
    remaining_min = int((resume_after - now_ts) // 60)
    return False, f"waiting ~{remaining_min}m until fallback cooldown"


def send_resume_message(conversation_id: str, prompt: str) -> tuple[bool, str]:
    agentapi_path = shutil.which(AGENTAPI_BIN)
    if not agentapi_path:
        return False, f"`{AGENTAPI_BIN}` not found in PATH (must run inside Antigravity Sidecar)"
    try:
        proc = subprocess.run(
            [agentapi_path, "send-message", conversation_id, prompt],
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        if proc.returncode == 0:
            return True, proc.stdout.strip() or "ok"
        err = (proc.stderr or proc.stdout or f"exit {proc.returncode}").strip()
        return False, err[:300]
    except (OSError, subprocess.SubprocessError) as exc:
        return False, str(exc)


def process_once() -> int:
    """Check queue once and resume all ready conversations. Returns resumed count."""
    snapshot: dict[str, dict[str, Any]] = load_and_mutate_queue(
        lambda data: dict(data.get("items") or {})
    )
    if not snapshot:
        return 0

    now_ts = time.time()
    quota_records = probe_agy_quota()
    if quota_records is not None:
        log.info("Live quota check via `agy usage --json` returned %d bucket(s).", len(quota_records))

    resumed_count = 0
    for cid, entry in snapshot.items():
        ready, reason = is_quota_ready_for_entry(entry, quota_records, now_ts)
        if not ready:
            log.info("Skipping %s: %s", cid, reason)
            continue

        log.info("Resuming conversation %s (%s)...", cid, reason)
        ok, detail = send_resume_message(cid, DEFAULT_RESUME_PROMPT)
        if ok:
            log.info("Successfully resumed %s.", cid)
            load_and_mutate_queue(lambda data, k=cid: data["items"].pop(k, None))
            resumed_count += 1
            if STAGGER_SECONDS > 0:
                time.sleep(STAGGER_SECONDS)
        else:
            attempts = int(entry.get("attempts") or 0) + 1
            log.warning("Failed to resume %s (attempt %d/%d): %s", cid, attempts, MAX_ATTEMPTS, detail)

            def _mark_retry(data: dict[str, Any], k: str = cid, att: int = attempts, err: str = detail):
                item = data["items"].get(k)
                if not item:
                    return
                if att >= MAX_ATTEMPTS:
                    log.error("Dropping %s after %d failed attempts.", k, att)
                    data["items"].pop(k, None)
                else:
                    item["attempts"] = att
                    item["lastError"] = err
                    item["nextRetryAt"] = time.time() + RETRY_BACKOFF_SECONDS

            load_and_mutate_queue(_mark_retry)

    return resumed_count


def main() -> int:
    if "--once" in sys.argv:
        process_once()
        return 0

    log.info(
        "Started Quota Auto-Resume Sidecar (queue=%s, poll=%ss).",
        QUEUE_PATH,
        POLL_SECONDS,
    )
    while True:
        try:
            process_once()
        except Exception as exc:  # pragma: no cover - defensive daemon loop
            log.exception("Unexpected error in watcher loop: %s", exc)
        time.sleep(POLL_SECONDS)


if __name__ == "__main__":
    raise SystemExit(main())
