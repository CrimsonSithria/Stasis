"""SQLite-backed ledger of continuations. Never stores raw credentials —
`headers` arrives with secrets already redacted and is persisted as-is."""
from __future__ import annotations

import json
import sqlite3

from stasis.types import Continuation

_SCHEMA = """
CREATE TABLE IF NOT EXISTS continuations (
    id            TEXT PRIMARY KEY,
    ts            REAL,
    path          TEXT,
    headers_json  TEXT,
    body_blob     BLOB,
    status        TEXT,
    response_blob BLOB
)
"""


class Ledger:
    def __init__(self, db_path=":memory:"):
        self._conn = sqlite3.connect(db_path)
        self._conn.execute(_SCHEMA)
        self._conn.commit()

    def put(self, cont: Continuation) -> None:
        self._conn.execute(
            "INSERT OR REPLACE INTO continuations "
            "(id, ts, path, headers_json, body_blob, status, response_blob) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                cont.id,
                cont.ts,
                cont.path,
                json.dumps(cont.headers),
                cont.body,
                cont.status,
                cont.response,
            ),
        )
        self._conn.commit()

    def get(self, id: str) -> Continuation:
        row = self._conn.execute(
            "SELECT id, ts, path, headers_json, body_blob, status, response_blob "
            "FROM continuations WHERE id = ?",
            (id,),
        ).fetchone()
        if row is None:
            raise KeyError(id)
        cid, ts, path, headers_json, body_blob, status, response_blob = row
        return Continuation(
            id=cid,
            path=path,
            headers=json.loads(headers_json),
            body=bytes(body_blob) if body_blob is not None else b"",
            ts=ts,
            status=status,
            response=bytes(response_blob) if response_blob is not None else None,
        )

    def set_response(self, id: str, response: bytes, status: str) -> None:
        cur = self._conn.execute(
            "UPDATE continuations SET response_blob = ?, status = ? WHERE id = ?",
            (response, status, id),
        )
        self._conn.commit()
        if cur.rowcount == 0:
            raise KeyError(id)

    def close(self) -> None:
        self._conn.close()
