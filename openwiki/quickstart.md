Stasis — OpenWiki quickstart

This repository implements a proof-of-concept runtime called Stasis: a host-level system that "freezes" black-box agents at the LLM-call boundary so they don't hold RAM/CPU while waiting for remote model responses.

Start here:
- quickstart (this page)
- architecture (openwiki/architecture.md)
- proof-of-concept (openwiki/poc.md)
- bench (openwiki/bench.md)
- development (openwiki/development.md)
- source map (openwiki/source-map.md)

High-level overview

- Goal: reduce memory/CPU cost of many in-flight black-box agents by snapshotting (freezing) the agent process/VM while the LLM provider completes the request. The host later resumes the agent and delivers the response.
- Primary primitives (from README):
  - Continuation: a persisted pending external call bound to a snapshot (snapshot_id, request, stream_buffer).
  - Resurrectable connection: an in-guest socket bridged to the host so connections survive freeze/restore.
- Status: early proof-of-concept — networking capture & replay is implemented in poc/. A Firecracker-backed snapshot substrate (FirecrackerBackend) is implemented in stasis/orchestrator/backends.py, but full end-to-end integration (vsock bridge, guest reattachment, control-plane glue, and production-grade secrets/storage) is still incomplete.

What you can do with this repo now

- Explore the PoC capture/replay flow: poc/shim.py captures requests and persists a redacted ledger; poc/replay.py replays a captured continuation by injecting credentials from env and reissuing the upstream call.
- Run the bench harness (bench/) to measure the memory cost of many unfrozen agents against a mock slow LLM.

Where to look first (recommended order)

1. README.md — project motivation and status (source of truth for goals and primitives).
2. openwiki/poc.md — step-through of the shim and replay PoC with code references.
3. openwiki/bench.md — how the density benchmark works and how to run it.
4. openwiki/architecture.md — design notes and where the missing freeze engine would be implemented.
5. openwiki/development.md — quick run instructions for the PoC and bench, env vars, and safety notes about secrets.

Important files (quick links)
- /README.md — project overview and motivation
- /poc/shim.py — PoC request-capture shim (captures to ledger.jsonl, relays to Anthropic)
- /poc/replay.py — PoC executor that replays captures and reassembles streamed responses
- /poc/ledger.jsonl — sample captured continuation ledger (redacted secrets)
- /bench/* — density benchmark scripts and mock LLM

Next actions for contributors
- Read openwiki/poc.md and run the PoC locally to understand the capture/replay lifecycle.
- Design and add the snapshot engine: a host-side Firecracker snapshot orchestrator and a guest shim to support resurrectable vsock bridged connections.
- Add tests and CI that exercise the capturing and replaying flow and (later) the snapshot lifecycle.

Notes for future agents
- Source references in each openwiki page point to specific files (poc, bench). Use those files for authoritative behavioral details.
- The freeze engine is intentionally absent; design and integration of a snapshot orchestrator should live in a new host/ or engine/ directory (documented in architecture.md).

Last updated Git HEAD: 8823eb6f82661c30bf7f43b91aea9ba01302bcda
