Bench — density measurement

Purpose

The bench/ directory contains a simple harness to measure the memory cost of many black-box agents while they block waiting for slow LLM responses. This represents the "UNFROZEN" baseline: every waiting agent consumes RAM.

Key files
- /bench/mock_llm.py — a local mock LLM HTTP server that holds each request open for LLM_DELAY seconds (default 600s) and then returns a minimal Anthropic-shaped JSON response.
- /bench/density.sh — a driver script that launches the mock server, then spawns N real black-box agents (claude -p) pointed at the mock LLM, samples total RSS for 30s, and reports peak memory usage.
- /bench/rss_sample.py — helper that samples the aggregate RSS of process trees for a set of PIDs and reports peak total RSS.

How density.sh works
1. Start mock_llm.py with LLM_DELAY and MOCK_PORT in the background.
2. Launch N agents (`claude -p`) each pointing their ANTHROPIC_BASE_URL at the mock LLM.
3. Sample total RSS across agent process trees for 30s using rss_sample.py; write results to bench/results/density_N.txt.
4. Clean up processes.

Why this matters for Stasis
- Each agent waiting on an LLM pins memory (~1.1GB RSS per claude process measured by the author). A snapshot-based approach aims to reduce this per-agent memory overhead to near-zero while the agents are frozen, increasing how many in-flight agents a small host can support.

Running the benchmark (example)
- Make sure you have the claude CLI available in PATH (the benchmark uses it to spawn real black-box agents).
- Run: bench/density.sh 100
- Results are written to bench/results/. See bench/results/mock.log for mock server logs.

Source references
- /bench/mock_llm.py — mocked LLM server
- /bench/density.sh — launcher script
- /bench/rss_sample.py — memory sampling utility
