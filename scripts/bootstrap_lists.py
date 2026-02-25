"""Bootstrap required Microsoft To Do lists and store IDs locally."""

from __future__ import annotations

from app.config import get_settings
from app.graph_auth import GraphAuthenticator
from app.graph_client import GraphClient
from app.storage import SQLiteStorage
from app.todo_service import TodoService


def main() -> None:
    settings = get_settings()
    storage = SQLiteStorage(settings.sqlite_path)
    storage.initialize()
    auth = GraphAuthenticator(settings)
    graph = GraphClient(auth)
    service = TodoService(graph_client=graph, storage=storage, settings=settings)

    mapping = service.ensure_required_lists()
    print("Bootstrapped To Do lists:")
    for name, list_id in mapping.items():
        print(f"- {name}: {list_id}")


if __name__ == "__main__":
    main()
