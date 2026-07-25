#!/usr/bin/env python3
"""Stasis shim: the in-guest capturing gateway.

The agent's ANTHROPIC_BASE_URL / OPENAI_BASE_URL points here. On an inbound LLM
POST we build a `Continuation` (secrets redacted), hand it to a `ControlChannel`,
and stream the response bytes the channel yields straight back to the agent on the
same connection (SSE passthrough — chunked, never buffered-then-dumped).
"""
from __future__ import annotations

import sys
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Optional

from stasis.types import SECRET_HEADERS, ControlChannel, Continuation

# Headers the shim owns / rewrites; never forwarded verbatim into the ledger.
HOP_BY_HOP = frozenset({"host", "content-length", "connection", "accept-encoding"})


def _prepend(first, rest):
    """Yield an already-pulled first item, then the remainder of a generator."""
    yield first
    yield from rest


def _looks_sse(chunk) -> bool:
    """True iff the first response bytes look like a Server-Sent Events stream.

    Anthropic/OpenAI streaming responses open with an `event:` or `data:` line;
    non-streaming ("stream": false) responses are plain JSON.
    """
    if not chunk:
        return False
    return chunk[:6] == b"event:" or chunk[:5] == b"data:"


def redact_headers(raw) -> dict:
    """Drop hop-by-hop headers and replace SECRET_HEADERS values with '<REDACTED>'.

    Accepts anything with `.items()` (http.client message or plain dict).
    """
    out = {}
    for k, v in raw.items():
        lk = k.lower()
        if lk in HOP_BY_HOP:
            continue
        out[k] = "<REDACTED>" if lk in SECRET_HEADERS else v
    return out


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    # Injected by make_handler().
    channel: ControlChannel = None            # type: ignore[assignment]
    # Content-Type used for a non-SSE (plain JSON) response. An SSE-looking
    # response is relabeled text/event-stream on the fly.
    content_type: str = "application/json"

    def log_message(self, fmt, *args):
        sys.stderr.write("[shim] %s\n" % (fmt % args))

    def _handle(self):
        length = int(self.headers.get("Content-Length", 0) or 0)
        body = self.rfile.read(length) if length else b""

        cont = Continuation(
            id=str(uuid.uuid4()),
            path=self.path,
            headers=redact_headers(self.headers),
            body=body,
            ts=time.time(),
        )
        self.log_message("FREEZE %s (%d bytes) id=%s", cont.path, len(body), cont.id)

        # send_freeze is a lazy generator: the socket connect/send only runs on
        # the first next(). PRIME it here, inside the try, so a control-channel
        # failure (orchestrator down, socket missing) becomes a clean 502 BEFORE
        # we commit a 200 — otherwise the agent gets 200 + a truncated body.
        _SENTINEL = object()
        try:
            stream = self.channel.send_freeze(cont)
            first = next(stream, _SENTINEL)
        except Exception as e:  # boundary: control channel unreachable
            self._fail(502, f"control channel error: {e}")
            return

        # Content-Type must reflect the actual upstream response: a streaming
        # (SSE) reply opens with an `event:`/`data:` line; a non-streaming
        # ("stream": false) reply is plain JSON and must NOT be mislabeled
        # text/event-stream (OpenAI-style clients fronted here rely on this).
        ctype = "text/event-stream" if (first is not _SENTINEL and _looks_sse(first)) else self.content_type

        # Stream back chunked so we neither buffer the whole SSE body nor need a
        # Content-Length up front.
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Transfer-Encoding", "chunked")
        self.end_headers()
        try:
            if first is not _SENTINEL:
                for chunk in _prepend(first, stream):
                    if not chunk:
                        continue
                    self.wfile.write(b"%X\r\n" % len(chunk))
                    self.wfile.write(chunk)
                    self.wfile.write(b"\r\n")
            self.wfile.write(b"0\r\n\r\n")
            self.wfile.flush()
        except Exception as e:
            self.log_message("STREAM ABORTED %s: %s", cont.id, e)

    def _fail(self, code: int, msg: str):
        payload = msg.encode()
        self.send_response(code)
        self.send_header("Content-Type", "text/plain")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    do_POST = _handle
    do_GET = _handle


def make_handler(channel: ControlChannel, content_type: str = "application/json"):
    """Build a handler class bound to a specific ControlChannel."""
    return type(
        "ShimHandler",
        (_Handler,),
        {"channel": channel, "content_type": content_type},
    )


def run(channel: ControlChannel, host: str = "127.0.0.1", port: int = 9911,
        content_type: str = "application/json") -> ThreadingHTTPServer:
    """Start (and return) the gateway server bound to `channel`. Blocks in serve_forever."""
    server = ThreadingHTTPServer((host, port), make_handler(channel, content_type))
    print(f"[shim] listening on {host}:{port}", flush=True)
    server.serve_forever()
    return server


def _main(argv):
    from stasis.shim.control import UnixSocketControlChannel

    sock_path = argv[1] if len(argv) > 1 else "/tmp/stasis-control.sock"
    port = int(argv[2]) if len(argv) > 2 else 9911
    run(UnixSocketControlChannel(sock_path), port=port)


if __name__ == "__main__":
    _main(sys.argv)
