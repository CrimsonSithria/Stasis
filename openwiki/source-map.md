Source map — important files and their purpose

This file points maintainers and future agents to the small set of files that embody the repository's behavior.

Root files
- README.md — high-level project goals, primitives, status, and motivation. Read this first.

poc/
- poc/shim.py — guest-side HTTP shim that captures outbound LLM requests to a ledger (redacts secret headers) and proxies them upstream. Important lines: capture and redact (lines ~30-45), ledger write.
- poc/replay.py — host-side executor tool that reads ledger captures, injects ANTHROPIC_API_KEY from env, re-issues the request, and reassembles SSE streams.
- poc/ledger.jsonl — sample ledger lines produced by the shim.

bench/
- bench/mock_llm.py — mock HTTP server simulating a slow LLM; holds requests for LLM_DELAY seconds then returns a minimal response. Useful for density testing.
- bench/density.sh — driver script to measure peak RSS when launching many unfrozen agents.
- bench/rss_sample.py — helper for aggregating RSS across process trees.

Where to extend
- stasis/orchestrator/backends.py — contains two freeze substrates: LocalProcessBackend (SIGSTOP/SIGCONT correctness harness) and FirecrackerBackend (a Firecracker microVM-based RAM-freeing substrate). FirecrackerBackend implements launch/snapshot/kill/restore and requires a runnable firecracker binary and /dev/kvm. See that file for operational details and constraints.
- docs/ or openwiki/ — this OpenWiki contains the initial documentation; extend with runbooks and design docs as the snapshot engine is added.

Useful quick grep targets
- "ANTHROPIC_BASE_URL" — used conceptually by the shim and bench scripts.
- "ledger" — poc/shim.py writes ledger.jsonl; poc/replay.py reads it.

Git HEAD used for this documentation: 8823eb6f82661c30bf7f43b91aea9ba01302bcda
