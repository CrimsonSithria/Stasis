Architecture — Stasis (overview)

Purpose

Stasis aims to reduce the cost of running many black-box agents by snapshotting them while they wait on slow external LLM calls. Instead of keeping a full process/VM consuming RAM and CPU during the I/O wait, Stasis: capture -> snapshot -> kill -> complete call externally -> restore -> resume.

Key concepts (from README and PoC)

- Continuation: a persisted record representing a pending external call tied to a snapshot (in the PoC this is a ledger entry containing headers and a base64-encoded body). See poc/shim.py which writes JSON lines with a redacted header set and body_b64.
- Resurrectable connection: the idea that sockets inside the guest remain valid across freeze/restore via a vsock bridge and a tiny in-guest shim a guest process points its *_BASE_URL at. The PoC demonstrates the capture side and independent replay; the actual vsock/Firecracker snapshot plumbing is not present.

Logical components and where they'd live

- Guest shim (PoC: poc/shim.py): a small HTTP proxy inside the guest that captures outbound LLM requests, writes continuation records to a ledger, then relays the call upstream and returns the response to the guest. It redacts secret headers before persisting them.
- Ledger (PoC: poc/ledger.jsonl): append-only JSONL of captured continuations (redacted). Real implementation should store minimal metadata and a chunked stream buffer for SSE events.
- Host executor (PoC replay: poc/replay.py): reads ledger records, injects secrets from a host vault or env, re-issues the request to the upstream provider, reassembles streamed replies if needed, and records the final result into the continuation's stream buffer.
- Snapshot engine: A Firecracker-backed substrate is implemented in stasis/orchestrator/backends.py as FirecrackerBackend (and a LocalProcessBackend correctness harness). FirecrackerBackend provides launch(), snapshot(), kill(), restore(), and shutdown_all() to manage per-agent microVMs and their full snapshots. It requires a Linux host with /dev/kvm and a runnable firecracker binary; see the source for details and operational constraints (mem size, reflink rootfs copy, API socket handling). Full integration with a vsock-based bridge and guest reattachment remains to be added.
- Bridge transport (missing): the vsock or re-attachable socket bridge that lets the guest's in-guest shim expose a service address that remains valid across restore.

Security model and secrets handling

- The PoC intentionally redacts secret headers before writing them to the ledger (see poc/shim.py). Executors must inject credentials at replay time from a host-only secret store; the ledger must never contain raw credentials.
- The real system must treat continuation records and snapshot storage as sensitive. Access controls, encryption-at-rest, and secrets management are required in any production deployment.

Failure modes and considerations

- Upstream provider failures (HTTP errors, timeouts): PoC shim relays immediate upstream errors. Host executor must handle retries, exponential backoff, and replay idempotency.
- Long-running snapshots and storage cost: snapshots trade RAM for stable storage; evaluate snapshot size and lifetime.
- Connection semantics: preserving TCP vs. re-creating logical connections post-resume has many edge cases (timeouts, servers closing sockets). The resurrectable connection design must consider keepalive and reconnection strategies.

Source references
- /README.md (project motivation and primitives)
- /poc/shim.py (guest-side capture shim)
- /poc/replay.py (host-side replay/executor)

Where to add the snapshot engine

Create a new top-level directory (suggested: engine/ or host/) to implement the Firecracker orchestrator and vsock bridge. Document design decisions and compatibility constraints in openwiki/architecture.md when implemented.
