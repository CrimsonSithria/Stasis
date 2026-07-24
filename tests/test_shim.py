"""Tests for stasis/shim — capture+redaction and control-channel streaming.

Stdlib only. Uses a fake in-memory ControlChannel; no real socket, no real agent.
Run: python3 -m pytest tests/test_shim.py
"""
import http.client
import threading
import unittest
from http.server import ThreadingHTTPServer

from stasis.types import ControlChannel, Continuation
from stasis.shim.control import decode_freeze, encode_freeze
from stasis.shim.gateway import make_handler, redact_headers


class FakeChannel(ControlChannel):
    """Records the Continuation it was handed and streams back preset chunks."""

    def __init__(self, chunks):
        self.chunks = chunks
        self.received = None

    def send_freeze(self, cont: Continuation):
        self.received = cont
        for c in self.chunks:
            yield c


class RedactionTest(unittest.TestCase):
    def test_secret_headers_redacted_others_preserved(self):
        raw = {
            "x-api-key": "sk-ant-secret",
            "Authorization": "Bearer sk-ant-oat-xyz",
            "anthropic-api-key": "also-secret",
            "anthropic-version": "2023-06-01",
            "content-type": "application/json",
            # hop-by-hop are dropped entirely, not forwarded
            "Host": "api.anthropic.com",
            "Connection": "keep-alive",
        }
        out = redact_headers(raw)
        self.assertEqual(out["x-api-key"], "<REDACTED>")
        self.assertEqual(out["Authorization"], "<REDACTED>")
        self.assertEqual(out["anthropic-api-key"], "<REDACTED>")
        self.assertEqual(out["anthropic-version"], "2023-06-01")
        self.assertEqual(out["content-type"], "application/json")
        self.assertNotIn("Host", out)
        self.assertNotIn("Connection", out)


class GatewayStreamingTest(unittest.TestCase):
    def _serve(self, channel):
        server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(channel))
        t = threading.Thread(target=server.serve_forever, daemon=True)
        t.start()
        self.addCleanup(server.shutdown)
        return server.server_address

    def test_forwards_continuation_and_streams_channel_output(self):
        chunks = [b"event: message_start\n\n", b"event: content_block\n\n", b"data: done\n\n"]
        channel = FakeChannel(chunks)
        host, port = self._serve(channel)

        body = b'{"model":"claude","messages":[]}'
        conn = http.client.HTTPConnection(host, port, timeout=5)
        conn.request("POST", "/v1/messages", body=body, headers={
            "x-api-key": "sk-ant-secret",
            "anthropic-version": "2023-06-01",
            "content-type": "application/json",
        })
        resp = conn.getresponse()
        received_body = resp.read()
        conn.close()

        # streamed back exactly what the channel yielded
        self.assertEqual(received_body, b"".join(chunks))

        # gateway handed the channel a Continuation built from the request
        cont = channel.received
        self.assertIsInstance(cont, Continuation)
        self.assertEqual(cont.path, "/v1/messages")
        self.assertEqual(cont.body, body)
        self.assertEqual(cont.status, "pending")
        # redaction applied on the way into the channel
        self.assertEqual(cont.headers["x-api-key"], "<REDACTED>")
        self.assertEqual(cont.headers["anthropic-version"], "2023-06-01")
        self.assertNotIn("<REDACTED>", str(cont.body))  # body untouched


class WireFrameTest(unittest.TestCase):
    def test_encode_decode_roundtrip_preserves_body_and_redaction(self):
        cont = Continuation(
            id="abc",
            path="/v1/messages",
            headers={"x-api-key": "<REDACTED>", "content-type": "application/json"},
            body=b"\x00\x01binary\xff",
            ts=123.5,
        )
        back = decode_freeze(encode_freeze(cont))
        self.assertEqual(back.id, cont.id)
        self.assertEqual(back.path, cont.path)
        self.assertEqual(back.headers, cont.headers)
        self.assertEqual(back.body, cont.body)
        self.assertEqual(back.ts, cont.ts)


if __name__ == "__main__":
    unittest.main()
