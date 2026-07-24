# Stasis

**A self-hosted compute runtime that freezes black-box agents at the LLM-call boundary.**

When an agent calls an LLM, it spends minutes blocked on I/O while pinning full RAM.
Stasis snapshots the agent's microVM and kills it — zero RAM, zero CPU while the model
thinks — completes the provider call on the frozen agent's behalf, then restores it in
milliseconds and hands over the response. The agent never knows it was gone.

> Temporal-style continuations for programs that will never be Temporal workflows.

## Why

Agent work is I/O-bound: minutes waiting on tokens, milliseconds of local compute. Tools
that hold a thread/process open force you to size the box for *agents-in-flight*. Stasis
sizes it for *agents-actively-computing* — a tiny fraction at any instant. Frozen agents
cost only cheap snapshot storage, not RAM, so a small box holds hundreds of in-flight
agents instead of tens.

## Two primitives it introduces

- **Continuation** — a pending external call bound to a snapshot: `(snapshot_id, request,
  stream_buffer)`. The call outlives the caller's existence. Unlike Temporal/Restate/DBOS,
  no SDK, no determinism rule, no rewrite — the actual process is captured, not reconstructed.
- **Resurrectable connection** — the agent's socket terminates *inside* the guest (a tiny
  shim its `*_BASE_URL` points at) and bridges to the host over re-attachable vsock, so TCP
  survives the freeze/restore boundary by being part of the snapshot.

## When NOT to use Stasis

If you own the agent's code and can structure it, **Temporal / Restate / DBOS are strictly
better** — their journals are tiny, portable, and can wait years. Stasis exists only for
black boxes (`claude -p`, `codex exec`, closed harnesses) you cannot rewrite as workflows.

## Status

Early. Proof-of-concept validates the networking half end-to-end (see `poc/`). The freeze
engine (Firecracker snapshot orchestrator, guest shim, vsock bridge) is the work ahead.

### Proven so far (`poc/`)

- **Capture** — a real, unmodified `claude -p` pointed at a local shim via
  `ANTHROPIC_BASE_URL`; its LLM call is captured as a re-issuable continuation record
  (credentials redacted) and relayed upstream. The agent completes, none the wiser.
- **Independent completion** — the executor (`replay.py`) re-issues a captured continuation
  *after the agent process is gone*, injecting the key from env (never the ledger), and
  reassembles the streamed reply. Real `200` from Anthropic. The call outlives the caller.

### Baseline (`bench/`)

A `claude -p` agent costs **~1.1 GB RSS while merely waiting** on an LLM call. 100 unfrozen
agents ≈ 114 GB — they can't fit on a small box. That gap is what Stasis closes. The
`bench/` harness measures agents-per-GB against a mock slow-LLM; the frozen "after" number
lands once the snapshot engine exists (needs a KVM host — bare metal or `*.metal`).

## Requirements

A Linux host with `/dev/kvm` (bare metal, EC2 `*.metal`, or nested virt). It's a host-level
runtime like Docker Engine — front-door networking is yours; the freeze machinery lives
entirely inside the box.

## License

MIT
