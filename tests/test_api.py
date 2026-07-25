"""Tests for the Stasis control-plane API. Stdlib only."""
import http.client
import json
import os
import sys
import tempfile
import threading
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from stasis.api.server import make_server
from stasis.api.store import RunStore


class ApiTestCase(unittest.TestCase):
    def setUp(self):
        self.store = RunStore()
        self.httpd = make_server("127.0.0.1", 0, store=self.store)
        self.host, self.port = self.httpd.server_address
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=5)

    def _conn(self):
        return http.client.HTTPConnection(self.host, self.port, timeout=5)

    def _post(self, path, obj):
        c = self._conn()
        body = json.dumps(obj).encode()
        c.request("POST", path, body=body, headers={"Content-Type": "application/json"})
        r = c.getresponse()
        data = r.read()
        c.close()
        return r.status, json.loads(data or b"{}")

    def _get(self, path):
        c = self._conn()
        c.request("GET", path)
        r = c.getresponse()
        data = r.read()
        c.close()
        return r.status, data

    # -- POST /runs -----------------------------------------------------------
    def test_post_runs_is_fast_and_does_not_execute(self):
        marker = os.path.join(tempfile.mkdtemp(), "marker")
        self.assertFalse(os.path.exists(marker))

        start = time.time()
        status, body = self._post("/runs", {"agent_cmd": ["touch", marker], "env": {}})
        elapsed = time.time() - start

        self.assertEqual(status, 202)
        self.assertIn("run_id", body)
        self.assertLess(elapsed, 1.0, "POST /runs must return in milliseconds")

        # The POST handler must NOT have run agent_cmd.
        time.sleep(0.1)
        self.assertFalse(os.path.exists(marker), "agent_cmd was executed by POST — anti-pattern")

        # And the run is registered as queued.
        rec = self.store.get(body["run_id"])
        self.assertIsNotNone(rec)
        self.assertEqual(rec.status, "queued")

    def test_post_runs_rejects_bad_body(self):
        status, body = self._post("/runs", {"env": {}})
        self.assertEqual(status, 400)

    # -- GET /runs/{id} -------------------------------------------------------
    def test_get_run_returns_record(self):
        _, body = self._post("/runs", {"agent_cmd": ["echo", "hi"]})
        run_id = body["run_id"]

        status, data = self._get(f"/runs/{run_id}")
        self.assertEqual(status, 200)
        rec = json.loads(data)
        self.assertEqual(rec["run_id"], run_id)
        self.assertEqual(rec["agent_cmd"], ["echo", "hi"])
        self.assertEqual(rec["status"], "queued")
        self.assertEqual(rec["events"], [])

    def test_get_unknown_run_404(self):
        status, _ = self._get("/runs/does-not-exist")
        self.assertEqual(status, 404)

    # -- GET /runs/{id}/events (SSE) -----------------------------------------
    def test_events_stream_emits_appended_events(self):
        rec = self.store.create_run(["sleep", "1"])
        run_id = rec.run_id

        c = self._conn()
        c.request("GET", f"/runs/{run_id}/events")
        resp = c.getresponse()
        self.assertEqual(resp.status, 200)
        self.assertEqual(resp.getheader("Content-Type"), "text/event-stream")

        # By now the subscription is registered (headers were sent after it).
        # Append a live event, then close the run so the stream terminates.
        self.store.append_event(run_id, "frozen", "snapshot-ref-1")
        self.store.set_status(run_id, "done")

        body = resp.read().decode()
        c.close()

        # SSE framing: "data: {...}\n\n"
        self.assertIn("data:", body)
        self.assertIn("frozen", body)
        self.assertIn("snapshot-ref-1", body)

        frames = [ln for ln in body.split("\n\n") if ln.strip()]
        self.assertTrue(frames)
        payload = json.loads(frames[0].split("data:", 1)[1].strip())
        self.assertEqual(payload["kind"], "frozen")
        self.assertEqual(payload["detail"], "snapshot-ref-1")

    def test_events_replays_existing_then_ends_when_terminal(self):
        rec = self.store.create_run(["sleep", "1"])
        run_id = rec.run_id
        self.store.append_event(run_id, "running", None)
        self.store.set_status(run_id, "done")

        status, data = self._get(f"/runs/{run_id}/events")
        self.assertEqual(status, 200)
        self.assertIn("running", data.decode())

    def test_events_unknown_run_404(self):
        status, _ = self._get("/runs/nope/events")
        self.assertEqual(status, 404)

    def test_subscriber_unregistered_on_client_disconnect(self):
        # A run that never terminates: the SSE reader would block on q.get
        # forever if it didn't heartbeat. Shrink the heartbeat so the dead-socket
        # write fires quickly.
        from stasis.api import server as server_mod

        old_hb = server_mod._Handler.heartbeat_timeout
        server_mod._Handler.heartbeat_timeout = 0.05
        self.addCleanup(setattr, server_mod._Handler, "heartbeat_timeout", old_hb)

        rec = self.store.create_run(["sleep", "100"])
        run_id = rec.run_id

        c = self._conn()
        c.request("GET", f"/runs/{run_id}/events")
        resp = c.getresponse()
        self.assertEqual(resp.status, 200)

        # subscribe() runs before the headers are sent, so by now the queue is
        # registered.
        self.assertEqual(len(self.store._subs[run_id]), 1)

        # Disconnect uncleanly — drop the socket without draining the stream.
        # Close the response too so the underlying fd is fully released (the
        # response's makefile holds a ref; without this the peer never sees the
        # close and no RST is sent).
        resp.close()
        c.close()

        # A keepalive write soon hits the dead socket, raises BrokenPipeError,
        # and the handler's finally unsubscribes. The subscriber set shrinks back.
        deadline = time.time() + 5
        while time.time() < deadline and len(self.store._subs[run_id]) != 0:
            time.sleep(0.05)
        self.assertEqual(len(self.store._subs[run_id]), 0,
                         "subscriber leaked after client disconnect")


if __name__ == "__main__":
    unittest.main()
