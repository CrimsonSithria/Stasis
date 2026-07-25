"""Stasis control-plane HTTP API (stdlib http.server).

Deliberately boring. The cardinal rule: a request is milliseconds. POST /runs
registers the run and returns immediately — it NEVER executes the agent inline.
An executor picks the run up out-of-band via the `on_run` hook.
"""
from __future__ import annotations

import json
import queue
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Callable, Optional

from stasis.api.store import RunStore, _SENTINEL, record_json

# Hook signature: on_run(record, env) -> None. It MUST NOT block the POST — an
# executor should hand off to its own thread/process. Left None here so the
# control plane never runs an agent by itself.
OnRun = Callable[[object, dict], None]


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    # Seconds to block on q.get before emitting an SSE heartbeat comment. The
    # heartbeat write is what detects a client that disconnected uncleanly (the
    # write raises BrokenPipeError), so the reader thread and its subscriber
    # queue can never leak forever on a never-terminating run.
    heartbeat_timeout: float = 15.0

    # Quieter logging; the caller can override.
    def log_message(self, *args):
        pass

    @property
    def store(self) -> RunStore:
        return self.server.store  # type: ignore[attr-defined]

    @property
    def on_run(self) -> Optional[OnRun]:
        return self.server.on_run  # type: ignore[attr-defined]

    # -- routing --------------------------------------------------------------
    def do_POST(self):
        if self._match() == ["runs"]:
            self._create_run()
        else:
            self._send_json(404, {"error": "not found"})

    def do_GET(self):
        parts = self._match()
        if len(parts) == 2 and parts[0] == "runs":
            self._get_run(parts[1])
        elif len(parts) == 3 and parts[0] == "runs" and parts[2] == "events":
            self._stream_events(parts[1])
        else:
            self._send_json(404, {"error": "not found"})

    def _match(self):
        return [p for p in self.path.split("?", 1)[0].split("/") if p]

    # -- handlers -------------------------------------------------------------
    def _create_run(self):
        try:
            length = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(length) or b"{}")
        except (ValueError, json.JSONDecodeError):
            return self._send_json(400, {"error": "invalid json body"})

        agent_cmd = body.get("agent_cmd")
        if not isinstance(agent_cmd, list) or not agent_cmd:
            return self._send_json(400, {"error": "agent_cmd must be a non-empty list"})
        env = body.get("env") or {}

        rec = self.store.create_run(agent_cmd)
        # Hand off to the executor hook if wired. The agent is NEVER run here.
        if self.on_run is not None:
            self.on_run(rec, env)
        self._send_json(202, {"run_id": rec.run_id})

    def _get_run(self, run_id):
        rec = self.store.get(run_id)
        if rec is None:
            return self._send_json(404, {"error": "unknown run_id"})
        self._send_json(200, record_json(rec))

    def _stream_events(self, run_id):
        sub = self.store.subscribe(run_id)
        if sub is None:
            return self._send_json(404, {"error": "unknown run_id"})
        snapshot, q, terminal = sub

        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.flush()

        try:
            for ev in snapshot:
                self._sse(ev)
            if not terminal:
                while True:
                    try:
                        item = q.get(timeout=self.heartbeat_timeout)
                    except queue.Empty:
                        # No event for a while — poke the socket. On a dead
                        # client this write raises BrokenPipeError, which breaks
                        # us out so the finally can unsubscribe.
                        self.wfile.write(b": keepalive\n\n")
                        self.wfile.flush()
                        continue
                    if item is _SENTINEL:
                        break
                    self._sse(item)
        except (BrokenPipeError, ConnectionResetError):
            pass
        finally:
            if q is not None:
                self.store.unsubscribe(run_id, q)

    # -- io helpers -----------------------------------------------------------
    def _sse(self, ev):
        payload = json.dumps({"ts": ev[0], "kind": ev[1], "detail": ev[2]})
        self.wfile.write(f"data: {payload}\n\n".encode())
        self.wfile.flush()

    def _send_json(self, code, obj):
        data = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(data)


def make_server(host: str = "127.0.0.1", port: int = 0,
                store: Optional[RunStore] = None,
                on_run: Optional[OnRun] = None) -> ThreadingHTTPServer:
    """Build a control-plane server. port=0 picks a free port (httpd.server_address).

    Attach an executor by passing `on_run`; leave it None for a pure control
    plane that registers runs and does nothing else.
    """
    httpd = ThreadingHTTPServer((host, port), _Handler)
    httpd.store = store or RunStore()  # type: ignore[attr-defined]
    httpd.on_run = on_run              # type: ignore[attr-defined]
    return httpd


if __name__ == "__main__":
    srv = make_server("127.0.0.1", 8080)
    print(f"stasis api on http://{srv.server_address[0]}:{srv.server_address[1]}")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        srv.shutdown()
