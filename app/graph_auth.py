"""MSAL device-code authentication helpers for Microsoft Graph."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import msal

from app.config import Settings
from app.logging_setup import get_logger


class GraphAuthError(RuntimeError):
    """Raised when Graph authentication fails."""


def _format_msal_error_payload(payload: Any) -> str:
    """Return a safe, compact error string from an MSAL result payload."""

    if not isinstance(payload, dict):
        return f"payload_type={type(payload).__name__}"

    fields = [
        "error",
        "error_description",
        "suberror",
        "correlation_id",
        "trace_id",
        "timestamp",
    ]
    details = [f"{field}={payload.get(field)!r}" for field in fields]
    details.append(f"payload_keys={sorted(payload.keys())!r}")
    return ", ".join(details)


class GraphAuthenticator:
    """Device-code based delegated auth for Microsoft Graph."""

    scopes = [
        "User.Read",
        "Calendars.Read",
        "Calendars.ReadWrite",
        "Tasks.Read",
        "Tasks.ReadWrite",
    ]

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.logger = get_logger("life_scheduler.graph_auth")
        self._cache_path = self._resolve_cache_path()
        self._cache = msal.SerializableTokenCache()
        self._load_cache()
        self._app = msal.PublicClientApplication(
            client_id=self.settings.graph_client_id,
            authority=f"https://login.microsoftonline.com/{self.settings.graph_tenant_id}",
            token_cache=self._cache,
        )

    def _resolve_cache_path(self) -> Path:
        local_app_data = os.getenv("LOCALAPPDATA")
        if local_app_data:
            base_dir = Path(local_app_data) / "life_scheduler"
        else:
            base_dir = Path.home() / ".life_scheduler"
        base_dir.mkdir(parents=True, exist_ok=True)
        return base_dir / "token_cache.bin"

    def _load_cache(self) -> None:
        if self._cache_path.exists():
            self._cache.deserialize(self._cache_path.read_text(encoding="utf-8"))

    def _save_cache(self) -> None:
        if self._cache.has_state_changed:
            self._cache_path.write_text(self._cache.serialize(), encoding="utf-8")

    def _acquire_token_silent(self) -> dict[str, Any] | None:
        accounts = self._app.get_accounts()
        if not accounts:
            return None
        token = self._app.acquire_token_silent(self.scopes, account=accounts[0])
        self._save_cache()
        return token

    def get_access_token(self) -> str:
        """Return an access token, prompting via device code when needed."""

        token_result = self._acquire_token_silent()
        if token_result and "access_token" in token_result:
            return str(token_result["access_token"])

        flow = self._app.initiate_device_flow(scopes=self.scopes)
        has_expected_fields = isinstance(flow, dict) and "user_code" in flow and (
            "verification_uri" in flow or "message" in flow
        )
        if not has_expected_fields:
            raise GraphAuthError(
                "Failed to start device code flow: "
                f"{_format_msal_error_payload(flow)}"
            )

        message = str(flow.get("message", ""))
        if message:
            self.logger.info("device_code_prompt", extra={"message": message})
            print(message)

        token_result = self._app.acquire_token_by_device_flow(flow)
        self._save_cache()

        if not isinstance(token_result, dict) or "access_token" not in token_result:
            raise GraphAuthError(
                "Authentication failed: "
                f"{_format_msal_error_payload(token_result)}"
            )

        return str(token_result["access_token"])
