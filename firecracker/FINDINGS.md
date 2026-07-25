# Firecracker freeze — findings & the multi-call wall

## What works (proven on Azure D16s_v6 nested-virt KVM)
- Boot microVM, snapshot (Full, ~1.9s/256MB), kill, restore+resume (~18ms). [host_ctl.py path]
- Guest→host **vsock** channel (HELLO probe).
- A real `claude -p` coding agent inside the microVM, frozen at its **first** LLM call:
  host pauses the VM (~60µs, 0 CPU) for the full off-box DeepSeek completion (1.5s),
  resumes (~120µs). vCPU reclaimed during I/O wait. [host_ctl.py / host_ctl2.py call#1]

## The wall: vsock does NOT survive pause/resume
Multi-call freezing fails, and the redesign exposed *why*:

1. A vsock connection held open across `PATCH /vm Paused` → `Resumed` does **not**
   deliver data written during/after the pause. The peer hangs.
2. Worse: after **one** pause/resume cycle, the guest can no longer open **new**
   guest→host vsock connections — `connect((2,5000))` returns
   `TimeoutError(110)`. The vsock device is left non-functional post-resume.

So the first freeze works; the second freeze cycle has no working control channel.
Confirmed with a no-pause control (both calls deliver fine) vs pause (call#2 dead).

## Files
- `host_ctl.py` — single-freeze controller (works for one call).
- `host_ctl2.py` — multi-call loop, response on the held connection (fails: hang).
- `host_ctl4.py` — two-connection redesign (request guest→host, response host→guest
  on a fresh post-resume conn). Correct instinct, but blocked by (2): the guest
  can't reconnect after the first resume.
- `guest/guest_shim.py` — in-guest HTTP→vsock gateway + response listener.

## Options to actually fix (next session)
1. **Pause-durable control channel instead of vsock.** Candidates:
   - Guest networking over **TAP + host bridge**: a TCP control connection. TCP is
     built to tolerate the pause (frozen guest, host holds the socket), and new
     TCP connects after resume should work if the virtio-net device survives
     resume better than vsock. Needs guest IP/net setup.
   - A **shared-memory / virtio-block mailbox** polled by both sides.
2. **Re-initialize the vsock device after each resume** (if firecracker allows
   re-PUT /vsock or a device reset — likely not via API).
3. **snapshot + kill + restore** instead of pause (fresh vsock device on restore),
   with the guest re-establishing the control channel and the in-flight call
   correlated by id. Reclaims RAM too, but restore-mid-call correlation is complex.

## Recommendation
Try option 1 (TAP/TCP control channel) first — most likely to survive pause/resume,
and it's the same pattern real deployments use. If TCP-over-TAP also breaks across
pause, escalate to the snapshot+restore model (option 3).

---

## RESOLVED (2026-07-25): TCP-over-TAP control channel

The vsock-doesn't-survive-pause wall is fixed by replacing vsock with a **TCP
control channel over guest TAP networking** (host_ctl5.py + TCP guest_shim.py).

- Host: `ip tuntap add tap0`, 172.16.0.1/24; firecracker `network-interfaces/eth0`.
- Guest: `up_eth.py` sets eth0 172.16.0.2/24 via ioctl (no `ip` in image).
- Control: guest shim opens ONE TCP conn per LLM call to 172.16.0.1:9000, sends the
  request, and receives the response ON THE SAME CONNECTION — held across the pause.
  **TCP survives firecracker pause/resume** (both held connections AND new post-resume
  connects work), where vsock does not.

### Proven: a real claude coding session, frozen at every LLM call
```
call#1 req 2342B  resp 34442B FROZEN 3071ms
call#2 req 87799B resp 24575B FROZEN 2977ms
call#3 req 88953B resp 10258B FROZEN 1891ms
SESSION: 3 calls, wall 41.5s, frozen 7.9s (19% vCPU reclaimed while waiting)
CODING DONE; fib.py exists: yes
```
The agent wrote and ran fib.py while paused (0 CPU) during each off-box DeepSeek call.
19% reclaimed here reflects fast flash turns; long-wait workloads reclaim far more.

host_ctl.py/2/3/4 + the vsock guest_shim are superseded by host_ctl5.py + the TCP shim.
