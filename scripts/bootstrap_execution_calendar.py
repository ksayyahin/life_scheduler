"""Bootstrap Execution Outlook calendar and store its ID locally."""

from __future__ import annotations

from app.calendar_service import CalendarService
from app.config import get_settings
from app.graph_auth import GraphAuthenticator
from app.graph_client import GraphClient
from app.storage import SQLiteStorage


def main() -> None:
    settings = get_settings()
    storage = SQLiteStorage(settings.sqlite_path)
    storage.initialize()
    auth = GraphAuthenticator(settings)
    graph = GraphClient(auth)
    service = CalendarService(graph_client=graph, storage=storage, settings=settings)

    calendar_id = service.ensure_execution_calendar_id()
    print(f"Execution calendar ready: {calendar_id}")


if __name__ == "__main__":
    main()
