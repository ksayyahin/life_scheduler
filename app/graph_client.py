"""Microsoft Graph HTTP client wrapper."""

from __future__ import annotations

import time
from typing import Any

import httpx

from app.graph_auth import GraphAuthenticator


class GraphAPIError(RuntimeError):
    """Raised when the Graph API returns a non-success response."""


class GraphClient:
    """Minimal Graph client with retries and paging support."""

    BASE_URL = "https://graph.microsoft.com/v1.0"

    def __init__(self, authenticator: GraphAuthenticator, timeout_seconds: float = 20.0) -> None:
        self.authenticator = authenticator
        self.timeout_seconds = timeout_seconds

    def _headers(self) -> dict[str, str]:
        token = self.authenticator.get_access_token()
        return {
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        }

    def _request(
        self,
        method: str,
        path_or_url: str,
        *,
        params: dict[str, Any] | None = None,
        json_payload: dict[str, Any] | None = None,
        extra_headers: dict[str, str] | None = None,
        retries: int = 3,
    ) -> dict[str, Any]:
        url = path_or_url if path_or_url.startswith("http") else f"{self.BASE_URL}{path_or_url}"
        last_error: Exception | None = None

        for attempt in range(retries + 1):
            try:
                headers = self._headers()
                if extra_headers:
                    headers.update(extra_headers)
                response = httpx.request(
                    method=method,
                    url=url,
                    headers=headers,
                    params=params,
                    json=json_payload,
                    timeout=self.timeout_seconds,
                )
            except httpx.HTTPError as exc:  # pragma: no cover - network error branch
                last_error = exc
                if attempt < retries:
                    time.sleep(0.5 * (attempt + 1))
                    continue
                raise GraphAPIError(f"Graph request failed: {exc}") from exc

            if response.status_code in (429, 500, 502, 503, 504) and attempt < retries:
                retry_after = float(response.headers.get("Retry-After", "1"))
                time.sleep(retry_after)
                continue

            if response.status_code >= 400:
                try:
                    error_json = response.json()
                except ValueError:
                    error_json = {"raw": response.text}
                raise GraphAPIError(
                    f"Graph API error {response.status_code}: {error_json}"
                )

            if not response.text:
                return {}
            return response.json()

        if last_error:
            raise GraphAPIError(f"Graph request failed: {last_error}")
        raise GraphAPIError("Graph request failed with unknown error")

    def _get_paged(
        self,
        path: str,
        params: dict[str, Any] | None = None,
        extra_headers: dict[str, str] | None = None,
    ) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        next_url: str | None = path
        current_params = params

        while next_url:
            payload = self._request(
                "GET",
                next_url,
                params=current_params,
                extra_headers=extra_headers,
            )
            items.extend(payload.get("value", []))
            next_url = payload.get("@odata.nextLink")
            current_params = None

        return items

    def list_calendars(self) -> list[dict[str, Any]]:
        return self._get_paged("/me/calendars")

    def create_calendar(self, name: str) -> dict[str, Any]:
        return self._request("POST", "/me/calendars", json_payload={"name": name})

    def list_events_in_range(
        self,
        calendar_id: str,
        start_dt: str,
        end_dt: str,
        timezone_name: str,
    ) -> list[dict[str, Any]]:
        path = f"/me/calendars/{calendar_id}/calendarView"
        return self._get_paged(
            path,
            params={
                "startDateTime": start_dt,
                "endDateTime": end_dt,
                "$top": 200,
            },
            extra_headers={"Prefer": f'outlook.timezone="{timezone_name}"'},
        )

    def create_event(self, calendar_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        return self._request("POST", f"/me/calendars/{calendar_id}/events", json_payload=payload)

    def update_event(self, calendar_id: str, event_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        return self._request(
            "PATCH",
            f"/me/calendars/{calendar_id}/events/{event_id}",
            json_payload=payload,
        )

    def delete_event(self, calendar_id: str, event_id: str) -> None:
        self._request("DELETE", f"/me/calendars/{calendar_id}/events/{event_id}")

    def list_todo_lists(self) -> list[dict[str, Any]]:
        return self._get_paged("/me/todo/lists")

    def create_todo_list(self, display_name: str) -> dict[str, Any]:
        return self._request("POST", "/me/todo/lists", json_payload={"displayName": display_name})

    def list_tasks(self, list_id: str) -> list[dict[str, Any]]:
        return self._get_paged(
            f"/me/todo/lists/{list_id}/tasks",
            params={"$filter": "status ne 'completed'", "$top": 200},
        )

    def create_task(self, list_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        return self._request("POST", f"/me/todo/lists/{list_id}/tasks", json_payload=payload)

    def update_task(self, list_id: str, task_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        return self._request(
            "PATCH",
            f"/me/todo/lists/{list_id}/tasks/{task_id}",
            json_payload=payload,
        )
