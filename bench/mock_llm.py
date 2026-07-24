#!/usr/bin/env python3
"""Mock LLM endpoint for Stasis density benchmarks.

Holds each request open for LLM_DELAY seconds (simulating a slow generation /
deep-research call), then returns a minimal Anthropic-shaped response. The point
of the density benchmark is to measure agent MEMORY while blocked on I/O — the
model's identity is irrelevant, so we don't call a real provider.
"""
import json
import os
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

DELAY = float(os.environ.get("LLM_DELAY", "600"))
PORT = int(os.environ.get("MOCK_PORT", "9922"))


class Mock(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def do_POST(self):
        self.rfile.read(int(self.headers.get("Content-Length", 0)))
        time.sleep(DELAY)  # the "thinking" window an agent blocks on
        body = json.dumps({
            "id": "msg_mock", "type": "message", "role": "assistant",
            "model": "mock", "content": [{"type": "text", "text": "STASIS-OK"}],
            "stop_reason": "end_turn",
            "usage": {"input_tokens": 1, "output_tokens": 1},
        }).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


if __name__ == "__main__":
    print(f"[mock-llm] :{PORT} delay={DELAY}s", flush=True)
    ThreadingHTTPServer(("127.0.0.1", PORT), Mock).serve_forever()
