Development — running and exploring the PoC

Quick setup

- This repository is a small PoC; Python 3 is required. No additional dependencies are needed beyond the standard library.
- For bench scripts you will need a `claude` CLI available in PATH if you want to run the density harness against a real agent binary.

Environment variables used in the repo
- ANTHROPIC_BASE_URL: used by guest agents to point at the shim (for bench/density.sh the mock LLM uses MOCK_PORT).
- ANTHROPIC_API_KEY: used by poc/replay.py to inject credentials at replay time (the ledger does not store raw credentials).
- LLM_DELAY / MOCK_PORT: used by bench/mock_llm.py and bench/density.sh to control mock server behavior.

Running the PoC shim
1. Start the shim: python3 poc/shim.py
   - Default: listens on 127.0.0.1:9911 and writes ledger.jsonl in poc/.
2. Point a client at it: ANTHROPIC_BASE_URL="http://127.0.0.1:9911" claude -p "reply STASIS-OK"
3. Verify a new line is appended to poc/ledger.jsonl with a redacted headers set and a body_b64 field.

Replaying a captured continuation
1. Ensure ANTHROPIC_API_KEY is set in the environment (executor injects host-held key):
   - export ANTHROPIC_API_KEY="<key>"
2. Run: python3 poc/replay.py
3. The script reads the last ledger entry, re-issues the captured call to api.anthropic.com with the env key, and prints the reassembled response.

Running the bench
- Example: bench/density.sh 100
- The script starts a mock LLM server, launches N agents, samples memory for 30s, and writes results to bench/results/density_N.txt.

Caveats & safety
- Do not store real secrets in poc/ledger.jsonl. The PoC intentionally redacts headers, but developers must be careful when testing.
- poc/shim.py forwards calls to api.anthropic.com; if you run it live it will send requests to the real upstream. Use mock_llm.py when you want to run isolated tests.

Where to start adding the snapshot engine
- Create a new top-level directory (suggested: engine/ or host/) for the Firecracker-based orchestrator and vsock bridge.
- Consider adding a minimal integration test that starts a microVM, launches the guest shim inside it, captures a continuation, performs a snapshot, and verifies the executor can replay a call while the guest is stopped.

Source references
- /poc/shim.py, /poc/replay.py, /bench/*
