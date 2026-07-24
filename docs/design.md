# Stasis v1 — Architecture & Interface Contract

Language: **Python 3** (I/O-bound; extends the working PoC). Fast host daemon is a
later optimization, not a v1 concern.

## The lifecycle (one agent turn)

```
agent --HTTP--> shim --freeze-req--> orchestrator --snapshot+stop--> [backend]
                                          |
                              continuation (ledger)
                                          |
                       executor --> provider (retry, SSE buffer)
                                          |
orchestrator <--response-- executor
     |
  restore/thaw --> shim --replay stream--> agent (unaware)
```

## Components (one directory each, non-overlapping ownership)

### `stasis/shim/` — in-guest capturing gateway
Productized `poc/shim.py`. The agent's `ANTHROPIC_BASE_URL` / `OPENAI_BASE_URL`
points here.
- Receives the LLM HTTP request; redacts secret headers (`x-api-key`,
  `authorization`, `anthropic-api-key`) for the ledger record.
- Emits a **freeze request** to the orchestrator over a **control channel**
  (v1: a Unix domain socket = stub for vsock; the interface must not assume which).
- Blocks the agent's HTTP connection until it receives the buffered response, then
  streams it back on the same socket (SSE passthrough).
- **Interface it depends on:** `ControlChannel.send_freeze(request_record) -> response_stream`.

### `stasis/executor/` — host-side continuation completer
Productized `poc/replay.py` + a real ledger.
- `Ledger`: SQLite store. Schema: `continuations(id, ts, path, headers_json,
  body_blob, status, response_blob)`. NEVER stores raw credentials.
- `complete(continuation, credentials) -> response`: issue the provider call with
  retry + exponential backoff; buffer SSE event-stream to `response_blob`; handle
  both `x-api-key` (raw) and `Authorization: Bearer` (oauth `sk-ant-oat*`) auth.
- Credentials come from a `CredentialProvider` (env in v1, vault later) — never the ledger.

### `stasis/orchestrator/` — freeze/thaw state machine + backend interface
The heart. Owns the state machine: `RUNNING -> FREEZE_REQUESTED -> quiescence-check
-> SNAPSHOT -> FROZEN -> (executor completes) -> RESTORE -> RUNNING`.
- **`FreezeBackend` (ABC):**
  - `snapshot(agent_id) -> snapshot_ref`
  - `kill(agent_id)` — free the resources
  - `restore(snapshot_ref) -> agent_id` — must be < ~50 ms for the real backend
  - `is_quiescent(agent_id) -> bool` — no non-LLM socket in flight (never freeze mid-download)
- **`LocalProcessBackend`** — SIGSTOP/SIGCONT + `/proc` (Linux) or `kill -STOP` (mac).
  Proves the state machine end-to-end. Does NOT free RAM (process stays resident,
  stopped) — that's expected; it's the correctness harness, not the density win.
- **`FirecrackerBackend`** — stub in v1 (raises `NotImplementedError` with a clear
  message). Implemented on the KVM host later; frees RAM for real.

### `stasis/api/` — control plane
- `POST /runs {agent_cmd, env}` -> `202 {run_id}` (milliseconds; never holds the request).
- `GET /runs/{run_id}` -> status projection.
- `GET /runs/{run_id}/events` -> SSE progress (freeze/thaw transitions, completion).
- Deliberately boring HTTP. Any front door (ALB, Tailscale) sits in front.

## Test strategy (all runnable on macOS today)
- `shim`: unit — capture + redaction; integration — real `claude -p` via base-url.
- `executor`: unit — ledger round-trip; integration — replay a captured continuation.
- `orchestrator`: **the key one** — full freeze→complete→thaw cycle with
  `LocalProcessBackend` and a mock LLM. Proves the lifecycle with zero KVM.
- `api`: `POST /runs` returns 202 fast; SSE emits transitions.

## Explicitly deferred (needs KVM Linux host)
- `FirecrackerBackend` real implementation, vsock (replace the Unix-socket stub),
  guest TAP/NAT restore, the RAM-density benchmark's "after" number.
