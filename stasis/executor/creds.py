"""Credential providers for the executor. v1 reads from the environment.
Credentials come from here at completion time — NEVER from the ledger."""
from __future__ import annotations

import os

from stasis.types import Continuation, CredentialProvider


class EnvCredentialProvider(CredentialProvider):
    """Reads a token from an env var (default ANTHROPIC_API_KEY).

    OAuth tokens (`sk-ant-oat*`) authenticate as `Authorization: Bearer`;
    raw API keys authenticate as `x-api-key`.
    """

    def __init__(self, env_var: str = "ANTHROPIC_API_KEY"):
        self._env_var = env_var

    def auth_headers(self, cont: Continuation) -> dict:
        token = os.environ.get(self._env_var)
        if not token:
            raise RuntimeError(f"{self._env_var} not set")
        if token.startswith("sk-ant-oat"):
            return {"authorization": "Bearer " + token}
        return {"x-api-key": token}
