#!/usr/bin/env python3
"""Control channel implementations for the shim.

v1 transport is a Unix domain socket; on a KVM host this becomes vsock. The wire
framing here is transport-agnostic, so swapping AF_UNIX for AF_VSOCK is the only
change needed. Callers depend on the `ControlChannel` ABC from stasis.types, never
on the concrete class.
"""
from __future__ import annotations

import base64
import json
import socket
from typing import Iterator

from stasis.types import ControlChannel, Continuation

_RECV = 65536


def encode_freeze(cont: Continuation) -> bytes:
    """Serialize a Continuation to the wire frame: one JSON line, body base64'd."""
    return (json.dumps({
        "id": cont.id,
        "path": cont.path,
        "headers": cont.headers,
        "body_b64": base64.b64encode(cont.body).decode(),
        "ts": cont.ts,
        "status": cont.status,
    }) + "\n").encode()


def decode_freeze(line: bytes) -> Continuation:
    """Inverse of encode_freeze — for the orchestrator side / tests."""
    d = json.loads(line)
    return Continuation(
        id=d["id"],
        path=d["path"],
        headers=d["headers"],
        body=base64.b64decode(d["body_b64"]),
        ts=d["ts"],
        status=d.get("status", "pending"),
    )


class UnixSocketControlChannel(ControlChannel):
    """Sends the freeze request over a Unix domain socket and yields response bytes.

    Wire protocol per call: connect, write one JSON frame terminated by '\\n',
    half-close the write side (SHUT_WR) to signal end-of-request, then read the
    response stream to EOF, yielding each chunk as it arrives.
    """

    def __init__(self, socket_path: str, timeout: float = 600.0):
        self.socket_path = socket_path
        self.timeout = timeout

    def send_freeze(self, cont: Continuation) -> Iterator[bytes]:
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sock.settimeout(self.timeout)
        sock.connect(self.socket_path)
        try:
            sock.sendall(encode_freeze(cont))
            sock.shutdown(socket.SHUT_WR)
            while True:
                chunk = sock.recv(_RECV)
                if not chunk:
                    break
                yield chunk
        finally:
            sock.close()
