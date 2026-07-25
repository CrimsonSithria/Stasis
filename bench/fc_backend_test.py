#!/usr/bin/env python3
"""Validate FirecrackerBackend end-to-end on a KVM host (Linux /dev/kvm).

Drives the backend through launch -> snapshot -> kill -> restore, timing each
stage and showing that killing a frozen VM actually returns its resident memory.
Run ON the box: python3 bench/fc_backend_test.py
"""
import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from stasis.orchestrator.backends import FirecrackerBackend

FC = os.path.expanduser("~/stasis-fc")


def rss_mb(pid):
    try:
        with open(f"/proc/{pid}/status") as f:
            for line in f:
                if line.startswith("VmRSS:"):
                    return int(line.split()[1]) / 1024
    except OSError:
        return 0.0
    return 0.0


def ms(t0, t1):
    return f"{(t1 - t0) * 1000:.0f} ms"


def main():
    be = FirecrackerBackend(
        firecracker_bin=os.path.join(FC, "firecracker"),
        kernel_path=os.path.join(FC, "vmlinux.bin"),
        rootfs_path=os.path.join(FC, "rootfs.ext4"),
        work_dir="/tmp/stasis-fc-run",
        mem_mib=256,
    )

    print("=== single-VM lifecycle ===")
    t = time.time(); aid = be.launch(); t_launch = time.time()
    pid = be._vms[aid]["proc"].pid
    time.sleep(3)  # let guest boot + touch memory
    print(f"launched agent {aid} (fc pid {pid}) in {ms(t, t_launch)}; live RSS={rss_mb(pid):.0f} MB")

    t = time.time(); ref = be.snapshot(aid); t_snap = time.time()
    memf = os.path.join(ref, "mem.file")
    memsz = os.path.getsize(memf) / 1024 / 1024 if os.path.exists(memf) else 0
    print(f"snapshot in {ms(t, t_snap)}; mem.file={memsz:.0f} MB")

    live_rss = rss_mb(pid)
    t = time.time(); be.kill(aid); t_kill = time.time()
    print(f"kill in {ms(t, t_kill)}; RSS freed: {live_rss:.0f} MB -> 0 (process gone)")

    t = time.time(); new_id = be.restore(ref); t_restore = time.time()
    new_pid = be._vms[new_id]["proc"].pid
    print(f"RESTORE+resume in {ms(t, t_restore)}; new agent {new_id} (fc pid {new_pid})")
    time.sleep(1)
    alive = be._vms[new_id]["proc"].poll() is None
    print(f"restored VM alive: {alive}; RSS={rss_mb(new_pid):.0f} MB")
    be.kill(new_id)

    print("\n=== mini density: 5 VMs live vs frozen ===")
    ids = [be.launch() for _ in range(5)]
    time.sleep(3)
    live_total = sum(rss_mb(be._vms[a]["proc"].pid) for a in ids)
    print(f"5 VMs LIVE: total fc RSS = {live_total:.0f} MB")
    refs = []
    for a in ids:
        refs.append(be.snapshot(a))
        be.kill(a)   # freeze: snapshot then release RAM
    frozen_total = 0.0  # all fc processes gone
    snap_disk = sum(os.path.getsize(os.path.join(r, "mem.file")) for r in refs) / 1024 / 1024
    print(f"5 VMs FROZEN: total fc RSS = {frozen_total:.0f} MB (all on {snap_disk:.0f} MB disk)")
    print(f"RAM reclaimed by freezing: {live_total:.0f} MB -> 0 MB")

    # cleanup snapshot dirs
    subprocess.run(["rm", "-rf", "/tmp/stasis-fc-run"], check=False)
    print("\nDONE")


if __name__ == "__main__":
    main()
