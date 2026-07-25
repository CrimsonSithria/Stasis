"""The freeze/thaw state machine — the heart of Stasis.

Drives one agent through a freeze cycle:

    RUNNING -> FREEZE_REQUESTED -> (quiescence check) -> SNAPSHOT -> kill
    -> FROZEN -> (injected completer finishes the continuation) -> restore
    -> RUNNING

The backend (a `FreezeBackend`) and the `completer` are injected. The
orchestrator never talks to a provider itself: while the agent is FROZEN, the
host-side completer issues the real LLM call and returns the buffered response
bytes, which the orchestrator hands back after thawing.
"""
from __future__ import annotations

import time
from typing import Callable, List, Optional, Tuple

from stasis.types import Continuation, FreezeBackend

# States
RUNNING = "RUNNING"
FREEZE_REQUESTED = "FREEZE_REQUESTED"
FROZEN = "FROZEN"

Event = Tuple[float, str, str]          # (ts, kind, detail)
Completer = Callable[[Continuation], bytes]
EventSink = Callable[[Event], None]


class NotQuiescentError(RuntimeError):
    """Raised when the agent is mid non-LLM work and cannot be safely frozen."""


class Orchestrator:
    def __init__(
        self,
        backend: FreezeBackend,
        completer: Completer,
        on_event: Optional[EventSink] = None,
    ):
        self.backend = backend
        self.completer = completer
        self._on_event = on_event
        self.state = RUNNING
        self.events: List[Event] = []

    def _emit(self, kind: str, detail: str = "") -> None:
        ev: Event = (time.time(), kind, detail)
        self.events.append(ev)
        if self._on_event is not None:
            self._on_event(ev)

    def freeze_cycle(self, agent_id: str, cont: Continuation) -> bytes:
        """Run one full freeze -> complete -> thaw cycle. Returns the response
        bytes produced by the completer for `cont`."""
        # RUNNING -> FREEZE_REQUESTED
        self.state = FREEZE_REQUESTED
        self._emit("freeze_requested", agent_id)

        # Quiescence gate: never freeze a process mid non-LLM work.
        if not self.backend.is_quiescent(agent_id):
            self.state = RUNNING
            self._emit("freeze_aborted", "not quiescent")
            raise NotQuiescentError(agent_id)
        self._emit("quiescent", agent_id)

        # Snapshot, then release the live resources (SIGSTOP for local).
        snapshot_ref = self.backend.snapshot(agent_id)
        self._emit("snapshot", snapshot_ref)
        self.backend.kill(agent_id)

        # FROZEN — process is paused; the continuation is completed off-box.
        self.state = FROZEN
        self._emit("frozen", snapshot_ref)

        # Complete the continuation off-box. CRITICAL: the agent is SIGSTOP'd /
        # snapshot-killed right now — if the completer raises (transient network,
        # bad/expired key), we MUST still thaw it or the process is stranded
        # frozen forever. Restore in a finally, always.
        cont.status = "completing"
        try:
            response = self.completer(cont)
            cont.response = response
            cont.status = "complete"
            self._emit("completed", cont.id)
        except Exception as e:
            cont.status = "failed"
            self._emit("completion_failed", f"{type(e).__name__}: {e}")
            raise
        finally:
            restored_id = self.backend.restore(snapshot_ref)
            self._emit("restored", restored_id)
            self.state = RUNNING
            self._emit("running", restored_id)

        return response
