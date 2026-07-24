#!/usr/bin/env python3
"""Stasis PoC shim: capturing gateway between an agent and api.anthropic.com.

Proves: (1) a black-box harness (claude -p) can be pointed at us via
ANTHROPIC_BASE_URL, (2) the full request (incl. auth) can be persisted as a
continuation record, (3) the response streams back and the agent completes.
"""
import base64
import json
import ssl
import sys
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

UPSTREAM = "https://api.anthropic.com"
LEDGER = sys.argv[1] if len(sys.argv) > 1 else "ledger.jsonl"
PORT = 9911

HOP = {"host", "content-length", "connection", "accept-encoding"}
SECRET = {"x-api-key", "authorization", "anthropic-api-key"}


class Shim(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        sys.stderr.write("[shim] %s\n" % (fmt % args))

    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        headers = {k: v for k, v in self.headers.items() if k.lower() not in HOP}
        # Continuation record must NEVER hold raw creds. Redact secret headers
        # before persisting; a real executor injects them from a separate vault.
        safe_headers = {k: ("<REDACTED>" if k.lower() in SECRET else v) for k, v in headers.items()}
        record = {
            "ts": time.time(),
            "method": "POST",
            "path": self.path,
            "headers": safe_headers,
            "body_b64": base64.b64encode(body).decode(),
        }
        with open(LEDGER, "a") as f:
            f.write(json.dumps(record) + "\n")
        self.log_message("CAPTURED %s (%d bytes) -> ledger", self.path, len(body))

        req = urllib.request.Request(UPSTREAM + self.path, data=body, headers=headers, method="POST")
        try:
            resp = urllib.request.urlopen(req, timeout=600, context=ssl.create_default_context())
            payload = resp.read()  # buffer whole SSE body = "ledger buffering" stand-in
            self.send_response(resp.status)
            self.send_header("Content-Type", resp.headers.get("Content-Type", "application/json"))
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
            self.log_message("RELAYED %s <- %d (%d bytes)", self.path, resp.status, len(payload))
        except urllib.error.HTTPError as e:
            payload = e.read()
            self.send_response(e.code)
            self.send_header("Content-Type", e.headers.get("Content-Type", "application/json"))
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
            self.log_message("UPSTREAM ERROR %s <- %d", self.path, e.code)

    do_GET = do_POST


if __name__ == "__main__":
    print(f"[shim] listening on 127.0.0.1:{PORT}, ledger={LEDGER}", flush=True)
    ThreadingHTTPServer(("127.0.0.1", PORT), Shim).serve_forever()
