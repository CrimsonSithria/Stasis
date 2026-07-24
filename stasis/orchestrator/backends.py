"""Freeze substrates for the orchestrator.

`LocalProcessBackend` proves the freeze/thaw state machine end-to-end on any
POSIX host using SIGSTOP/SIGCONT. `FirecrackerBackend` is the real RAM-freeing
substrate, deferred until a KVM Linux host exists.
"""
from __future__ import annotations

import os
import signal

from stasis.types import FreezeBackend


class LocalProcessBackend(FreezeBackend):
    """Freeze a local process by pausing it with SIGSTOP; thaw with SIGCONT.

    This is the correctness harness, NOT the density win. SIGSTOP only pauses
    the process — it stays resident in RAM, just descheduled by the kernel
    (state 'T' / stopped). No memory is freed. That is expected: freeing RAM is
    FirecrackerBackend's job on a KVM host. Here we only need to prove that the
    orchestrator's RUNNING -> FROZEN -> RUNNING lifecycle drives a real OS
    process correctly.

    `agent_id` is the process PID as a string. Snapshot refs encode the PID so
    `restore` can act on the same process (SIGSTOP/SIGCONT are in-place; there
    is no separate saved image to reload).
    """

    def snapshot(self, agent_id: str) -> str:
        pid = int(agent_id)
        # A local process snapshot is just a reference to the live, paused
        # process — SIGSTOP freezes it in place, so state lives in the kernel,
        # not in a saved image. Encode the PID so restore() can find it.
        return f"local:{pid}"

    def kill(self, agent_id: str) -> None:
        # "kill" is the FreezeBackend verb for "release live resources". For a
        # local process we PAUSE it with SIGSTOP, we do NOT destroy it — the
        # whole point of Stasis is freezing, not killing. Firecracker actually
        # frees RAM here; SIGSTOP only stops CPU scheduling.
        os.kill(int(agent_id), signal.SIGSTOP)

    def restore(self, snapshot_ref: str) -> str:
        pid = self._pid_from_ref(snapshot_ref)
        os.kill(pid, signal.SIGCONT)
        # Same process, same PID — nothing was destroyed, so the agent_id is
        # unchanged. A real backend may return a fresh id after reload.
        return str(pid)

    def is_quiescent(self, agent_id: str) -> bool:
        # v1: always safe to freeze.
        # TODO: the real check inspects the process's open sockets (via `lsof
        # -p <pid>` on macOS, or /proc/<pid>/fd + /proc/net/{tcp,udp} on Linux)
        # to confirm no non-LLM connection is mid-transfer — never freeze a
        # process partway through a download or an unrelated network write.
        return True

    @staticmethod
    def _pid_from_ref(snapshot_ref: str) -> int:
        if not snapshot_ref.startswith("local:"):
            raise ValueError(f"not a LocalProcessBackend snapshot ref: {snapshot_ref!r}")
        return int(snapshot_ref.split(":", 1)[1])


class FirecrackerBackend(FreezeBackend):
    """Real RAM-freeing substrate — deferred to the KVM host phase.

    Kept present so the FreezeBackend interface has a second, honest
    implementation stub. Every method raises until the KVM host lands.
    """

    _MSG = "requires a KVM host — see docs/design.md deferred section"

    def snapshot(self, agent_id: str) -> str:
        raise NotImplementedError(self._MSG)

    def kill(self, agent_id: str) -> None:
        raise NotImplementedError(self._MSG)

    def restore(self, snapshot_ref: str) -> str:
        raise NotImplementedError(self._MSG)

    def is_quiescent(self, agent_id: str) -> bool:
        raise NotImplementedError(self._MSG)
