# Stasis Firecracker freeze — first working step

Freeze a black-box agent at the LLM-call boundary, on real KVM hardware.

## What runs
- `Dockerfile.agent` → guest rootfs (Ubuntu + Node + Claude Code + shim), exported to ext4.
- `guest/guest_shim.py` — in-guest HTTP gateway; the agent's `ANTHROPIC_BASE_URL`
  points here. Frames each LLM request over **vsock** to the host and returns the reply.
- `guest/up_lo.py` — brings the guest loopback up via ioctl (minimal image has no `ip`).
- `guest/stasis-init.sh` — PID1: loopback up, start shim, run the agent.
- `host_ctl.py` — boots the microVM (Firecracker API + vsock), listens on the vsock
  uds, and on each guest LLM call: **PATCH /vm Paused** (freeze, ~60µs, 0 CPU) →
  complete the call off-box via DeepSeek → **PATCH /vm Resumed** (~120µs) → return
  the response over vsock.

## Validated on Azure D16s_v6 (nested-virt KVM), 2026-07-25
```
guest call /v1/messages (114B) -> FREEZE
FROZEN 1497ms total | pause 1ms, deepseek(offbox) 1496ms, resume 1ms
```
The VM was paused for the full 1.5s the LLM took — vCPU fully reclaimed during I/O
wait — then resumed and delivered the answer. Agent unaware it was frozen.

## Next
- Full snapshot+kill+restore (reclaim RAM too, not just pause the vCPU).
- Scale to N concurrent agents; measure load with freezing vs the unfrozen baseline
  (100 unfrozen = load 169 on 16 cores).
- Stream (SSE) responses; per-VM auth injection is already host-side (guest holds no key).
