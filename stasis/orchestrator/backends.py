"""Freeze substrates for the orchestrator.

`LocalProcessBackend` proves the freeze/thaw state machine end-to-end on any
POSIX host using SIGSTOP/SIGCONT. `FirecrackerBackend` is the real RAM-freeing
substrate, deferred until a KVM Linux host exists.
"""
from __future__ import annotations

import http.client
import json
import os
import shutil
import signal
import socket
import subprocess
import time
import uuid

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


class _UnixHTTP(http.client.HTTPConnection):
    """http.client connection over an AF_UNIX socket (the firecracker API sock)."""

    def __init__(self, sock_path: str, timeout: float = 10.0):
        super().__init__("localhost", timeout=timeout)
        self._sock_path = sock_path

    def connect(self):
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.settimeout(self.timeout)
        s.connect(self._sock_path)
        self.sock = s


def _fc_api(sock_path: str, method: str, path: str, body: dict | None = None):
    conn = _UnixHTTP(sock_path)
    data = json.dumps(body).encode() if body is not None else None
    conn.request(method, path, body=data,
                 headers={"Content-Type": "application/json", "Accept": "application/json"})
    resp = conn.getresponse()
    payload = resp.read()
    conn.close()
    if resp.status >= 400:
        raise RuntimeError(f"firecracker {method} {path} -> {resp.status}: {payload[:200]!r}")
    return resp.status, payload


class FirecrackerBackend(FreezeBackend):
    """Real RAM-freeing substrate. Each agent is a Firecracker microVM.

    freeze cycle mapping:
      launch()   -> boot a microVM, return agent_id (extra to the ABC — the
                    orchestrator freezes an already-running agent)
      snapshot() -> pause the VM + write a Full snapshot (state + guest RAM)
      kill()     -> terminate the firecracker process; guest RAM is reclaimed
      restore()  -> spawn a fresh firecracker, load the snapshot, resume; the
                    restored VM gets a NEW agent_id

    Validated on Azure nested-virt (D16s_v6): boot OK, snapshot ~1.9s (256MB),
    restore+resume ~18ms. Requires /dev/kvm and the caller in the kvm group
    (no sudo) or firecracker_bin runnable as root.
    """

    def __init__(self, firecracker_bin: str, kernel_path: str, rootfs_path: str,
                 work_dir: str = "/tmp/stasis-fc-run", mem_mib: int = 256, vcpus: int = 1,
                 boot_args: str = "console=ttyS0 reboot=k panic=1 pci=off"):
        self.firecracker_bin = firecracker_bin
        self.kernel_path = kernel_path
        self.rootfs_path = rootfs_path
        self.work_dir = work_dir
        self.mem_mib = mem_mib
        self.vcpus = vcpus
        self.boot_args = boot_args
        os.makedirs(work_dir, exist_ok=True)
        self._vms: dict = {}   # agent_id -> {proc, sock, dir}

    def _spawn_fc(self, agent_id: str):
        vm_dir = os.path.join(self.work_dir, agent_id)
        os.makedirs(vm_dir, exist_ok=True)
        sock = os.path.join(vm_dir, "fc.sock")
        if os.path.exists(sock):
            os.remove(sock)
        proc = subprocess.Popen(
            [self.firecracker_bin, "--api-sock", sock],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(100):
            if os.path.exists(sock):
                break
            time.sleep(0.02)
        else:
            proc.kill()
            raise RuntimeError("firecracker API socket never appeared")
        return proc, sock, vm_dir

    def launch(self, agent_id: str | None = None) -> str:
        """Boot a microVM with its own rootfs copy; return its agent_id."""
        agent_id = agent_id or uuid.uuid4().hex[:12]
        proc, sock, vm_dir = self._spawn_fc(agent_id)
        # If any config step fails, don't leak the firecracker process (a leaked
        # VM pins RAM — the exact thing this project exists to avoid).
        try:
            rootfs = os.path.join(vm_dir, "rootfs.ext4")
            # per-VM rootfs so concurrent guests don't corrupt a shared image
            # (reflink where the FS supports it; falls back to a full copy).
            try:
                subprocess.run(["cp", "--reflink=auto", self.rootfs_path, rootfs], check=True)
            except Exception:
                shutil.copyfile(self.rootfs_path, rootfs)
            _fc_api(sock, "PUT", "/boot-source",
                    {"kernel_image_path": self.kernel_path, "boot_args": self.boot_args})
            _fc_api(sock, "PUT", "/drives/rootfs",
                    {"drive_id": "rootfs", "path_on_host": rootfs,
                     "is_root_device": True, "is_read_only": False})
            _fc_api(sock, "PUT", "/machine-config",
                    {"vcpu_count": self.vcpus, "mem_size_mib": self.mem_mib})
            _fc_api(sock, "PUT", "/actions", {"action_type": "InstanceStart"})
        except Exception:
            proc.kill()
            try:
                proc.wait(timeout=5)
            except Exception:
                pass
            raise
        self._vms[agent_id] = {"proc": proc, "sock": sock, "dir": vm_dir}
        return agent_id

    def snapshot(self, agent_id: str) -> str:
        vm = self._vms[agent_id]
        _fc_api(vm["sock"], "PATCH", "/vm", {"state": "Paused"})
        snap = os.path.join(vm["dir"], "snap.file")
        mem = os.path.join(vm["dir"], "mem.file")
        _fc_api(vm["sock"], "PUT", "/snapshot/create",
                {"snapshot_type": "Full", "snapshot_path": snap, "mem_file_path": mem})
        # ref carries everything restore needs: the snapshot dir.
        return vm["dir"]

    def kill(self, agent_id: str) -> None:
        vm = self._vms.pop(agent_id, None)
        if vm is None:
            return
        vm["proc"].kill()
        vm["proc"].wait(timeout=5)
        try:
            os.remove(vm["sock"])
        except OSError:
            pass

    def restore(self, snapshot_ref: str) -> str:
        snap = os.path.join(snapshot_ref, "snap.file")
        mem = os.path.join(snapshot_ref, "mem.file")
        new_id = uuid.uuid4().hex[:12]
        proc, sock, _ = self._spawn_fc(new_id)
        _fc_api(sock, "PUT", "/snapshot/load",
                {"snapshot_path": snap,
                 "mem_backend": {"backend_type": "File", "backend_path": mem},
                 "resume_vm": True})
        self._vms[new_id] = {"proc": proc, "sock": sock, "dir": snapshot_ref}
        return new_id

    def is_quiescent(self, agent_id: str) -> bool:
        return True  # v1: see LocalProcessBackend TODO for the real socket check

    def shutdown_all(self) -> None:
        for aid in list(self._vms):
            self.kill(aid)
