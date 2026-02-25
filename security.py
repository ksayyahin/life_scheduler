from __future__ import annotations

import os
import secrets
from typing import Annotated

from fastapi import Header, HTTPException, status


def _required_token() -> str:
    token = os.getenv("LIFE_SCHEDULER_API_TOKEN", "").strip()
    if not token:
        # Fail closed once you enable protection
        raise RuntimeError("LIFE_SCHEDULER_API_TOKEN is not set")
    return token


def require_write_token(
    x_api_token: Annotated[str | None, Header(alias="X-API-Token")] = None,
) -> None:
    expected = _required_token()

    if not x_api_token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing X-API-Token",
        )

    if not secrets.compare_digest(x_api_token, expected):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Invalid API token",
        )