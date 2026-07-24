Proof-of-Concept (PoC) walkthrough

This repo contains a minimal PoC that demonstrates the capture and independent completion of an LLM request initiated by a black-box agent (e.g., claude -p). The snapshot/freeze engine is not implemented here; the PoC focuses on the networking and ledger mechanics.

Files to inspect
- /poc/shim.py — a small HTTP shim that a guest agent can point its ANTHROPIC_BASE_URL at. It captures full requests (method, path, headers, base64-encoded body) to an append-only ledger (poc/ledger.jsonl), redacting secrets first, then proxies the call to api.anthropic.com and returns the response to the agent.
- /poc/replay.py — a host-side executor tool that reads the last ledger record, re-injects API credentials from the environment (ANTHROPIC_API_KEY), re-issues the request to the upstream provider, and reassembles streamed SSE replies into a single text result.
- /poc/ledger.jsonl — sample captured records (redacted sensitive headers).

How the capture flow works (shim)
1. The guest agent configures ANTHROPIC_BASE_URL to point at the shim (poc/shim.py) running on the guest's loopback.
2. When the agent issues an LLM request, the shim reads the request body, constructs a JSON record with:
   - ts: timestamp
   - method, path
   - headers: with secret headers redacted (x-api-key, authorization, anthropic-api-key)
   - body_b64: base64-encoded raw request body
   The shim appends this JSON object as a single line to poc/ledger.jsonl.
3. The shim immediately forwards the request upstream to api.anthropic.com, streams or buffers the response, and returns the response to the agent. In the PoC the shim buffers the whole SSE body as a simple stand-in for the stream buffer.

How the executor replay works (replay)
1. The host executor reads the last record from the ledger (poc/ledger.jsonl).
2. It requires ANTHROPIC_API_KEY in the environment; the key is injected into the outgoing request headers at replay time (ledger never contains the raw key).
3. The executor re-issues the request to the upstream provider and reads the response. If it's an SSE event-stream, it attempts to reassemble text deltas from data: events.
4. The executor prints the reassembled model reply. In a full implementation, the executor would write the result into the continuation's stream buffer and mark the continuation completed so the restored guest can receive the buffered stream.

Running the PoC locally (quick)
- Start the shim: python3 poc/shim.py (it listens on 127.0.0.1:9911 by default and writes ledger.jsonl)
- Point a client at it: ANTHROPIC_BASE_URL="http://127.0.0.1:9911" claude -p "reply STASIS-OK"
- Observe that a ledger entry is appended and the agent receives a reply (the shim forwards the call to the real upstream).
- Simulate independent completion: remove or kill the agent and run: ANTHROPIC_API_KEY="<key>" python3 poc/replay.py to re-issue the captured call.

Security notes
- The PoC purposefully redacts secret headers in the ledger. Executors must keep credentials out of ledger records and inject them from a secure store.
- Do not commit real credentials or API keys to the repository.

Source references
- /poc/shim.py lines: capture & redact logic
- /poc/replay.py lines: replay and SSE reassembly

Open questions for implementers
- Stream buffering: the PoC buffers SSE responses in memory; a production design needs a durable stream buffer that can be appended to as events arrive and read by the restored guest.
- Snapshot size and storage model: how large are guest snapshots, and where to store them efficiently? Consider incremental snapshots and deduplication.
