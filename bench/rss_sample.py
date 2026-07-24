#!/usr/bin/env python3
"""Sample aggregate RSS of a set of PIDs (their whole process trees) over 30s.

Reports peak total resident memory — the "cost of N agents all waiting at once",
which is exactly what Stasis drives toward zero by freezing them.
"""
import subprocess
import sys
import time


def tree_rss_kb(pids):
    total, seen = 0, set()
    frontier = list(pids)
    # collect descendants
    try:
        out = subprocess.check_output(["ps", "-eo", "pid=,ppid=,rss="], text=True)
    except Exception:
        return 0, 0
    kids, rss = {}, {}
    for line in out.splitlines():
        parts = line.split()
        if len(parts) < 3:
            continue
        pid, ppid, r = int(parts[0]), int(parts[1]), int(parts[2])
        kids.setdefault(ppid, []).append(pid)
        rss[pid] = r
    while frontier:
        p = frontier.pop()
        if p in seen or p not in rss:
            continue
        seen.add(p)
        total += rss[p]
        frontier.extend(kids.get(p, []))
    return total, len(seen)


def main():
    pids = [int(x) for x in sys.argv[1:]]
    peak_kb, peak_n = 0, 0
    for _ in range(15):
        kb, n = tree_rss_kb(pids)
        if kb > peak_kb:
            peak_kb, peak_n = kb, n
        time.sleep(2)
    gb = peak_kb / 1024 / 1024
    print(f"agents_requested={len(pids)} live_procs={peak_n} "
          f"peak_total_rss={gb:.2f} GB "
          f"per_agent={peak_kb/max(len(pids),1)/1024:.1f} MB")


if __name__ == "__main__":
    main()
