"""Host-side continuation completer: re-issue a frozen agent's pending provider
call with real credentials, retrying transient failures, and buffer the full
response (which may be an SSE event-stream) as raw bytes."""
from __future__ import annotations

import functools
import socket
import ssl
import time
import urllib.error
import urllib.request

from stasis.types import Continuation, CredentialProvider

UPSTREAM = "https://api.anthropic.com"


class TransientError(Exception):
    """A retryable failure (timeout, 429, or 5xx)."""

    def __init__(self, message, status=None):
        super().__init__(message)
        self.status = status


def _default_transport(url: str, data: bytes, headers: dict, timeout: float) -> bytes:
    """Issue one real HTTPS call via urllib. Raises TransientError on retryable
    failures; returns the full raw response body on success."""
    req = urllib.request.Request(url, data=data, headers=headers, method="POST")
    try:
        resp = urllib.request.urlopen(req, timeout=timeout, context=ssl.create_default_context())
        return resp.read()
    except urllib.error.HTTPError as e:
        if e.code == 429 or 500 <= e.code < 600:
            raise TransientError(f"HTTP {e.code}", status=e.code) from e
        raise
    except (urllib.error.URLError, socket.timeout, TimeoutError) as e:
        raise TransientError(f"transport error: {e}") from e


def complete(
    cont: Continuation,
    creds: CredentialProvider,
    *,
    transport=_default_transport,
    max_retries: int = 5,
    base_delay: float = 0.5,
    timeout: float = 600.0,
    sleep=time.sleep,
) -> bytes:
    """Complete `cont` against the provider and return the buffered raw response.

    `transport(url, data, headers, timeout) -> bytes` is injectable for testing;
    it must raise TransientError for retryable failures.
    """
    headers = dict(cont.headers)
    headers.update(creds.auth_headers(cont))  # both x-api-key and Bearer styles pass through
    headers.setdefault("content-type", "application/json")
    headers.setdefault("anthropic-version", "2023-06-01")

    url = UPSTREAM + cont.path
    last_exc = None
    for attempt in range(max_retries):
        try:
            return transport(url, cont.body, headers, timeout)
        except TransientError as e:
            last_exc = e
            if attempt == max_retries - 1:
                break
            sleep(base_delay * (2 ** attempt))
    raise last_exc


def make_completer(creds: CredentialProvider, **kw):
    """Adapt `complete` into the orchestrator's `Completer` contract.

    The orchestrator expects `Callable[[Continuation], bytes]`, but `complete`
    also needs a CredentialProvider (and optional knobs). Bind them here so the
    result takes exactly one Continuation argument.
    """
    return functools.partial(complete, creds=creds, **kw)
