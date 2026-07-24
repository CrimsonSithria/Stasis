"""RunStore — in-memory registry of RunRecords with live event subscriptions.

v1 backing is a plain dict guarded by a lock. Other components (an executor,
the orchestrator) append events and flip status; the API's SSE endpoint
subscribes to get them as they land.
"""
from __future__ import annotations

import queue
import threading
import time
from typing import Optional
from uuid import uuid4

from stasis.types import RunRecord

TERMINAL = frozenset({"done", "failed"})

# Pushed onto a subscriber queue when the run reaches a terminal status so the
# SSE loop knows to close the stream.
_SENTINEL = object()


def record_json(rec: RunRecord) -> dict:
    """JSON-serializable projection of a RunRecord."""
    return {
        "run_id": rec.run_id,
        "agent_cmd": list(rec.agent_cmd),
        "status": rec.status,
        "events": [list(e) for e in rec.events],
    }


class RunStore:
    def __init__(self):
        self._runs: dict[str, RunRecord] = {}
        self._subs: dict[str, list[queue.Queue]] = {}
        self._lock = threading.Lock()

    def create_run(self, agent_cmd) -> RunRecord:
        run_id = uuid4().hex
        rec = RunRecord(run_id=run_id, agent_cmd=list(agent_cmd))
        with self._lock:
            self._runs[run_id] = rec
            self._subs[run_id] = []
        return rec

    def get(self, run_id: str) -> Optional[RunRecord]:
        with self._lock:
            return self._runs.get(run_id)

    def append_event(self, run_id: str, kind: str, detail=None):
        """Append an (ts, kind, detail) event and fan it out to subscribers."""
        ev = (time.time(), kind, detail)
        with self._lock:
            if run_id not in self._runs:
                raise KeyError(run_id)
            self._runs[run_id].events.append(ev)
            for q in self._subs[run_id]:
                q.put(ev)
        return ev

    def set_status(self, run_id: str, status: str) -> None:
        with self._lock:
            rec = self._runs.get(run_id)
            if rec is None:
                raise KeyError(run_id)
            rec.status = status
            if status in TERMINAL:
                for q in self._subs[run_id]:
                    q.put(_SENTINEL)

    def subscribe(self, run_id: str):
        """Atomically snapshot existing events and register a live queue.

        Returns (events_snapshot, queue_or_None, terminal_bool), or None if the
        run is unknown. When the run is already terminal, queue is None (nothing
        more will arrive) — the caller just replays the snapshot.
        """
        with self._lock:
            rec = self._runs.get(run_id)
            if rec is None:
                return None
            snapshot = list(rec.events)
            if rec.status in TERMINAL:
                return snapshot, None, True
            q: queue.Queue = queue.Queue()
            self._subs[run_id].append(q)
            return snapshot, q, False

    def unsubscribe(self, run_id: str, q: queue.Queue) -> None:
        with self._lock:
            subs = self._subs.get(run_id)
            if subs and q in subs:
                subs.remove(q)
