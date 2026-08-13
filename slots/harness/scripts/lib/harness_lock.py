#!/usr/bin/env python3
"""harness_lock.py — advisory shared-state lock for harness writers (S6).

A writer of the ratchet's shared state takes `_bmad/.harness.lock` before
mutating; a second writer REFUSES, naming the current holder (PID + acquired-at).
The lock is ADVISORY / PROTOTYPE-GRADE (single-dev local scope) — a footgun guard,
not a distributed mutex.

WHO ACTUALLY TAKES IT (QA Iter4 H4 — this list is the truth, not an aspiration):
  * `scripts/quality/rebaseline.py` — the only current caller. It writes BOTH
    `_bmad/quality-baseline.json` and `_bmad/rebaseline-log.md`.
Scripts that do NOT take it, and why that is correct rather than a gap:
  * `scripts/quality/ratchet_check.py` — read-only comparator, writes no state.
  * `scripts/orchestrator/derive_dar.py`, `scripts/orchestrator/validate_run.py` —
    read-only (derive/verify/validate); they emit verdicts, they mutate nothing.
  * `scripts/handoff/inject_handoff.py` — writes only a per-session dedupe scratch
    file and runs as a SessionStart hook that must never block or fail; taking a
    blocking advisory lock there would trade a harmless duplicate for a broken
    session start.
Any FUTURE writer of `_bmad/` shared state must take this lock — extend the list
above when one lands, and do not claim a writer takes it before it does.

Protocol: `acquire()` then `release()` in a `try/finally` (see rebaseline.py).
There is deliberately no context-manager sugar — the acquire failure (LockHeld)
maps to a distinct exit code the caller must return, so the caller owns the
try/except around acquisition anyway.

Staleness: a lock older than STALE_SECONDS (default 15 min) is considered
abandoned (a crashed writer) and may be broken with a note. PID liveness is also
checked (a dead PID ⇒ stale regardless of age) where the platform supports it.
"""

from __future__ import annotations

import json
import os
import time
from contextlib import contextmanager
from pathlib import Path

try:  # pragma: no cover - absent only on non-POSIX platforms
    import fcntl
except ImportError:  # pragma: no cover
    fcntl = None  # type: ignore[assignment]

STALE_SECONDS = 15 * 60  # 15 minutes

# Serialises acquire()/release() themselves. Separate from `.harness.lock` so the
# durable holder record stays a plain readable JSON file.
_GUARD_NAME = ".harness.lock.guard"


@contextmanager
def _guard(path: Path):
    """Hold an exclusive flock on `path` for the enclosing check-and-set.

    Degrades to a no-op where flock is unavailable (non-POSIX): the advisory lock
    is then back to its previous best-effort behaviour rather than unusable.
    """
    handle = None
    try:
        handle = open(path, "a+")
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
    except (OSError, AttributeError, NameError):
        if handle is not None:
            handle.close()
            handle = None
    try:
        yield
    finally:
        if handle is not None:
            try:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
            except OSError:
                pass
            handle.close()


class LockHeld(Exception):
    """Raised when a live, non-stale lock is held by another writer."""

    def __init__(self, holder: dict):
        self.holder = holder
        super().__init__(
            f"harness state is locked by PID {holder.get('pid')} since "
            f"{holder.get('acquired_at_iso')} ({holder.get('purpose')}) — refusing "
            "to write concurrently (advisory single-dev lock)"
       )


def _pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True  # exists, owned by another user
    except OSError:
        return True
    return True


def _read_holder(lock_path: Path):
    try:
        return json.loads(lock_path.read_text())
    except (OSError, json.JSONDecodeError):
        return None


def _is_stale(holder: dict) -> bool:
    """A lock is STALE only when its holder is provably gone (dead PID). Age
    ALONE never steals a LIVE holder (QA F7) — a long-running writer (a big
    stryker rebaseline) must not be evicted out from under itself; we log a
    warning instead. A PID we cannot verify (missing/non-int) falls back to age,
    since we cannot prove it is alive."""
    if not holder:
        return True
    acquired = holder.get("acquired_at", 0)
    aged = bool(acquired) and (time.time() - acquired > STALE_SECONDS)
    pid = holder.get("pid")
    if isinstance(pid, int):
        if not _pid_alive(pid):
            return True  # holder crashed — safe to break
        if aged:
            import sys
            sys.stderr.write(
                f"harness_lock: warning — lock held >{STALE_SECONDS // 60}min by LIVE "
                f"PID {pid} ({holder.get('purpose')}); not evicting a live holder\n"
           )
        return False
    # PID unknown/unverifiable — cannot prove liveness; use age as last resort.
    return aged


class HarnessLock:
    """`lock = HarnessLock(root, "rebaseline"); lock.acquire()` — raises LockHeld
    naming the holder if a live lock is already held; `lock.release()` in a
    `finally`."""

    def __init__(self, project_root, purpose: str = "write"):
        self.dir = Path(project_root) / "_bmad"
        self.lock_path = self.dir / ".harness.lock"
        self.purpose = purpose
        self._acquired = False

    def acquire(self):
        self.dir.mkdir(parents=True, exist_ok=True)
        # The holder check and the holder write are separate syscalls, so on their
        # own they race: two writers both read "no live holder" and both write their
        # own payload, neither raising LockHeld — the one guarantee this class
        # exists to provide. `O_EXCL` alone does not close it either, because
        # breaking a stale lock is itself an unlink+create pair that a second
        # breaker can interleave with. So the whole check-and-set runs under an
        # flock on a separate guard file; the flock is held only for that critical
        # section, while `.harness.lock` remains the durable holder record.
        with _guard(self.dir / _GUARD_NAME):
            holder = _read_holder(self.lock_path)
            if self.lock_path.exists() and holder is not None and not _is_stale(holder):
                raise LockHeld(holder)
            payload = {
                "pid": os.getpid(),
                "acquired_at": time.time(),
                "acquired_at_iso": time.strftime("%Y-%m-%dT%H:%M:%S%z", time.localtime()),
                "purpose": self.purpose,
            }
            # PID-scoped temp name: a single shared `.lock.tmp` means two
            # concurrent acquires collide on the staging file itself and one
            # `os.replace` fails with FileNotFoundError — a crash, not a refusal.
            tmp = self.lock_path.with_suffix(f".lock.{os.getpid()}.tmp")
            tmp.write_text(json.dumps(payload, indent=2) + "\n")
            os.replace(tmp, self.lock_path)
            self._acquired = True
        return self

    def release(self):
        if self._acquired:
            # Same guard as acquire(): read-then-unlink is a check-and-set too, and
            # releasing must never delete a lock a later writer already took over.
            with _guard(self.dir / _GUARD_NAME):
                try:
                    # Only remove if WE still hold it.
                    holder = _read_holder(self.lock_path)
                    if holder and holder.get("pid") == os.getpid():
                        self.lock_path.unlink(missing_ok=True)
                except OSError:
                    pass
            self._acquired = False
