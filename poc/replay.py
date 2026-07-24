#!/usr/bin/env python3
"""Stasis PoC executor: replay a captured continuation independently.

Simulates the host executor completing a frozen agent's pending call: read the
last ledger record, re-inject the API key from env (NOT from the ledger — it was
redacted), re-issue the request to Anthropic, print the model's reply. This is
the "the call outlives the caller" half — run with the agent already gone.
"""
import base64
import json
import os
import ssl
import sys
import urllib.request

LEDGER = sys.argv[1] if len(sys.argv) > 1 else "ledger.jsonl"
UPSTREAM = "https://api.anthropic.com"

records = [json.loads(l) for l in open(LEDGER) if l.strip()]
if not records:
    sys.exit("[replay] ledger empty")
rec = records[-1]
body = base64.b64decode(rec["body_b64"])

key = os.environ.get("ANTHROPIC_API_KEY")
if not key:
    sys.exit("[replay] set ANTHROPIC_API_KEY (executor injects it, ledger never holds it)")

headers = {k: v for k, v in rec["headers"].items() if v != "<REDACTED>"}
# oauth tokens (sk-ant-oat*) authenticate as Bearer; raw api keys as x-api-key.
if key.startswith("sk-ant-oat"):
    headers["authorization"] = "Bearer " + key
else:
    headers["x-api-key"] = key
headers["content-type"] = "application/json"
headers.setdefault("anthropic-version", "2023-06-01")

print(f"[replay] re-issuing captured call to {rec['path']} ({len(body)} bytes), key from env", flush=True)
req = urllib.request.Request(UPSTREAM + rec["path"], data=body, headers=headers, method="POST")
resp = urllib.request.urlopen(req, timeout=600, context=ssl.create_default_context())
raw = resp.read().decode("utf-8", "replace")

# claude -p requests streaming, so the executor buffers an SSE event-stream —
# exactly the "ledger stream buffer" the design describes. Reassemble text deltas.
if "text/event-stream" in resp.headers.get("Content-Type", "") or raw.lstrip().startswith("event:"):
    text = ""
    for line in raw.splitlines():
        if line.startswith("data:"):
            try:
                ev = json.loads(line[5:].strip())
            except ValueError:
                continue
            if ev.get("type") == "content_block_delta":
                text += ev.get("delta", {}).get("text", "")
else:
    data = json.loads(raw)
    text = "".join(b.get("text", "") for b in data.get("content", []))

print(f"[replay] upstream {resp.status}; reassembled model reply:")
print("  " + (text.strip() or raw[:400]))
