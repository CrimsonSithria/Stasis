import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from stasis.types import Continuation
from stasis.executor.ledger import Ledger
from stasis.executor.creds import EnvCredentialProvider
from stasis.executor import executor
from stasis.executor.executor import complete, make_completer, TransientError


def _cont(**kw):
    base = dict(
        id="c1",
        path="/v1/messages",
        headers={"content-type": "application/json", "x-api-key": "<REDACTED>"},
        body=b'{"model":"claude"}',
        ts=1234.5,
    )
    base.update(kw)
    return Continuation(**base)


class TestLedger(unittest.TestCase):
    def test_round_trip(self):
        led = Ledger(":memory:")
        c = _cont()
        led.put(c)
        got = led.get("c1")
        self.assertEqual(got, c)

    def test_set_response(self):
        led = Ledger(":memory:")
        led.put(_cont())
        led.set_response("c1", b"event: done\n\n", "complete")
        got = led.get("c1")
        self.assertEqual(got.response, b"event: done\n\n")
        self.assertEqual(got.status, "complete")

    def test_get_missing_raises(self):
        led = Ledger(":memory:")
        with self.assertRaises(KeyError):
            led.get("nope")


class TestCreds(unittest.TestCase):
    def test_oat_token_bearer(self):
        os.environ["ANTHROPIC_API_KEY"] = "sk-ant-oat01-abc"
        try:
            h = EnvCredentialProvider().auth_headers(_cont())
        finally:
            del os.environ["ANTHROPIC_API_KEY"]
        self.assertEqual(h, {"authorization": "Bearer sk-ant-oat01-abc"})

    def test_plain_key_x_api_key(self):
        os.environ["ANTHROPIC_API_KEY"] = "sk-ant-api03-xyz"
        try:
            h = EnvCredentialProvider().auth_headers(_cont())
        finally:
            del os.environ["ANTHROPIC_API_KEY"]
        self.assertEqual(h, {"x-api-key": "sk-ant-api03-xyz"})


class _FakeCreds:
    def auth_headers(self, cont):
        return {"x-api-key": "injected"}


class TestExecutorRetry(unittest.TestCase):
    def test_retries_then_succeeds(self):
        calls = {"n": 0}
        seen_headers = {}

        def transport(url, data, headers, timeout):
            calls["n"] += 1
            seen_headers.update(headers)
            if calls["n"] <= 2:
                raise TransientError("boom", status=503)
            return b"OK-BODY"

        out = complete(
            _cont(),
            _FakeCreds(),
            transport=transport,
            base_delay=0,
            sleep=lambda _s: None,
        )
        self.assertEqual(out, b"OK-BODY")
        self.assertEqual(calls["n"], 3)
        # credentials were injected into the outgoing headers
        self.assertEqual(seen_headers["x-api-key"], "injected")

    def test_gives_up_after_max_retries(self):
        def transport(url, data, headers, timeout):
            raise TransientError("always", status=500)

        with self.assertRaises(TransientError):
            complete(
                _cont(),
                _FakeCreds(),
                transport=transport,
                max_retries=3,
                base_delay=0,
                sleep=lambda _s: None,
            )

    def test_default_transport_classifies_http_errors(self):
        import urllib.error

        def raise_http(code):
            def _t(url, data, headers, timeout):
                raise urllib.error.HTTPError(url, code, "err", {}, None)
            return _t

        # 429 -> transient (retried and eventually surfaced as TransientError)
        with self.assertRaises(TransientError):
            self._run_default(raise_http(429))
        # 400 -> non-transient, propagated as-is
        with self.assertRaises(urllib.error.HTTPError):
            self._run_default(raise_http(400))

    def _run_default(self, urlopen_fn):
        import urllib.request
        orig = urllib.request.urlopen
        urllib.request.urlopen = lambda req, timeout=None, context=None: urlopen_fn(
            req.full_url, req.data, {}, timeout
        )
        try:
            complete(
                _cont(),
                _FakeCreds(),
                transport=executor._default_transport,
                max_retries=2,
                base_delay=0,
                sleep=lambda _s: None,
            )
        finally:
            urllib.request.urlopen = orig


class TestMakeCompleter(unittest.TestCase):
    def test_binds_creds_into_one_arg_callable(self):
        # make_completer must satisfy the orchestrator's Completer contract:
        # Callable[[Continuation], bytes]. It binds creds (and transport knobs)
        # so the returned callable takes exactly one Continuation argument.
        seen_headers = {}

        def transport(url, data, headers, timeout):
            seen_headers.update(headers)
            return b"COMPLETED-BODY"

        completer = make_completer(
            _FakeCreds(),
            transport=transport,
            base_delay=0,
            sleep=lambda _s: None,
        )

        out = completer(_cont())          # exactly one positional Continuation
        self.assertIsInstance(out, bytes)
        self.assertEqual(out, b"COMPLETED-BODY")
        # creds were injected through the bound complete() call
        self.assertEqual(seen_headers["x-api-key"], "injected")

        # and it genuinely accepts a single argument (no creds needed at call time)
        with self.assertRaises(TypeError):
            completer(_cont(), object())


if __name__ == "__main__":
    unittest.main()
