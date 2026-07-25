"""The key test of Stasis: prove the freeze -> complete -> thaw lifecycle drives
a REAL OS process through SIGSTOP/SIGCONT with zero KVM.
"""
import os
import signal
import subprocess
import sys
import time
import unittest

from stasis.orchestrator.backends import FirecrackerBackend, LocalProcessBackend
from stasis.orchestrator.machine import Orchestrator
from stasis.types import Continuation


def _proc_state(pid: int) -> str:
    """Single-char process state from `ps` (e.g. 'S' running/sleep, 'T' stopped)."""
    out = subprocess.run(
        ["ps", "-o", "state=", "-p", str(pid)],
        capture_output=True, text=True,
    ).stdout.strip()
    return out[:1] if out else ""


def _wait_state(pid: int, want: str, timeout: float = 2.0) -> str:
    """Poll until the process's state starts with `want`, or timeout."""
    deadline = time.time() + timeout
    last = ""
    while time.time() < deadline:
        last = _proc_state(pid)
        if last.startswith(want):
            return last
        time.sleep(0.02)
    return last


class FreezeThawCycleTest(unittest.TestCase):
    def setUp(self):
        # A trivial child that just sleeps forever, catching signals softly so
        # SIGSTOP/SIGCONT are the only things that move it.
        self.child = subprocess.Popen(
            [sys.executable, "-c",
             "import signal, time\n"
             "while True:\n"
             "    time.sleep(0.05)\n"],
        )
        self.pid = self.child.pid
        # Register teardown IMMEDIATELY so the child can never leak, even if the
        # rest of setUp raises (addCleanup runs regardless; tearDown would not).
        self.addCleanup(self._reap_child)
        # Ensure it's actually running before we start.
        state = _wait_state(self.pid, "S")
        self.assertTrue(state.startswith("S") or state.startswith("R"),
                        f"child not running at start: state={state!r}")

    def _reap_child(self):
        # Guarantee no orphan: continue (in case left stopped) then kill.
        try:
            os.kill(self.pid, signal.SIGCONT)
        except ProcessLookupError:
            pass
        try:
            self.child.kill()
        except ProcessLookupError:
            pass
        try:
            self.child.wait(timeout=2)
        except Exception:
            pass

    def test_full_freeze_complete_thaw_cycle(self):
        completer_calls = []

        def fake_completer(cont):
            # While this runs, the child MUST be frozen (stopped).
            self.assertEqual("T", _wait_state(self.pid, "T"),
                             "child not SIGSTOP-stopped during completion")
            completer_calls.append(cont)
            return b"DONE"

        fired = []
        orch = Orchestrator(
            backend=LocalProcessBackend(),
            completer=fake_completer,
            on_event=lambda ev: fired.append(ev[1]),
        )

        cont = Continuation(
            id="c1", path="/v1/messages", headers={}, body=b"{}", ts=time.time(),
        )

        result = orch.freeze_cycle(str(self.pid), cont)

        # Completer ran and its bytes came back out.
        self.assertEqual(b"DONE", result)
        self.assertEqual(1, len(completer_calls))
        self.assertIs(cont, completer_calls[0])
        self.assertEqual("complete", cont.status)
        self.assertEqual(b"DONE", cont.response)

        # Process is running again after SIGCONT (state back to S/R, not T).
        state = _wait_state(self.pid, "S")
        self.assertFalse(state.startswith("T"),
                         f"child still stopped after thaw: state={state!r}")
        self.assertTrue(state.startswith("S") or state.startswith("R"),
                        f"child not running after thaw: state={state!r}")

        # Transition events fired in the right order.
        self.assertEqual(
            ["freeze_requested", "quiescent", "snapshot", "frozen",
             "completed", "restored", "running"],
            fired,
        )


class FirecrackerBackendTest(unittest.TestCase):
    def test_requires_firecracker_kernel_rootfs(self):
        # FirecrackerBackend is now a real KVM backend (see firecracker/host_ctl5.py
        # for the validated end-to-end path); it requires firecracker_bin, kernel,
        # and rootfs. The full lifecycle is exercised on a KVM host, not in unit CI.
        with self.assertRaises(TypeError):
            FirecrackerBackend()
        be = FirecrackerBackend("/bin/firecracker", "/vmlinux", "/rootfs.ext4")
        self.assertTrue(be.is_quiescent("x"))  # v1: always safe to freeze


if __name__ == "__main__":
    unittest.main()
