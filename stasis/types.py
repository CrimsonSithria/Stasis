"""Shared contracts for Stasis v1. All components build against THESE signatures.

Kept dependency-free (stdlib only) so every component and its tests run on macOS.
"""
from __future__ import annotations

import abc
from dataclasses import dataclass, field
from typing import Iterator, Optional

SECRET_HEADERS = frozenset({"x-api-key", "authorization", "anthropic-api-key"})


@dataclass
class Continuation:
    """A pending external call bound to a (future) snapshot — the novel primitive.

    `headers` has secrets redacted to '<REDACTED>'; real credentials are injected
    at completion time by a CredentialProvider and MUST NOT be stored here.
    """
    id: str
    path: str
    headers: dict          # secrets redacted
    body: bytes
    ts: float
    status: str = "pending"        # pending | completing | complete | failed
    response: Optional[bytes] = None   # buffered provider response (may be SSE)


class ControlChannel(abc.ABC):
    """Guest shim <-> host orchestrator transport. v1 impl = Unix domain socket;
    on a KVM host this becomes vsock. Callers must not assume which."""

    @abc.abstractmethod
    def send_freeze(self, cont: Continuation) -> Iterator[bytes]:
        """Signal the orchestrator to freeze this agent and complete `cont`.
        Returns an iterator over the response bytes to stream back to the agent."""


class CredentialProvider(abc.ABC):
    """Supplies real credentials to the executor at completion time. Never the ledger."""

    @abc.abstractmethod
    def auth_headers(self, cont: Continuation) -> dict:
        """Return headers to inject (e.g. {'authorization': 'Bearer sk-ant-oat...'} )."""


class FreezeBackend(abc.ABC):
    """Pluggable freeze substrate. LocalProcessBackend (SIGSTOP) proves the state
    machine on any OS; FirecrackerBackend frees RAM for real on a KVM host."""

    @abc.abstractmethod
    def snapshot(self, agent_id: str) -> str:
        """Capture agent state, return an opaque snapshot ref."""

    @abc.abstractmethod
    def kill(self, agent_id: str) -> None:
        """Release the agent's live resources (RAM/CPU)."""

    @abc.abstractmethod
    def restore(self, snapshot_ref: str) -> str:
        """Bring the agent back; return its (possibly new) agent_id. Target <50ms real."""

    @abc.abstractmethod
    def is_quiescent(self, agent_id: str) -> bool:
        """True iff no non-LLM socket is in flight (safe to freeze)."""


@dataclass
class RunRecord:
    """Control-plane projection of one agent run."""
    run_id: str
    agent_cmd: list
    status: str = "queued"   # queued | running | frozen | done | failed
    events: list = field(default_factory=list)  # (ts, kind, detail)
