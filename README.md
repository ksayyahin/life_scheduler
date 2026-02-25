# life_scheduler

`life_scheduler` is a local Windows-first FastAPI service that:

- Authenticates a personal Microsoft account using Microsoft Graph delegated permissions (MSAL device code flow)
- Reads incomplete tasks from exactly five Microsoft To Do lists: `Physical`, `Dietary`, `Academics`, `Jobs`, `Misc`
- Reads fixed events from all Outlook calendars except `Execution`
- Builds a dynamic daily schedule around fixed events (with 15-minute buffers)
- Writes only app-managed `[AUTO]` events into the `Execution` calendar
- Supports dry-run mode that computes plans without writing events

## Requirements

- Windows
- Python 3.12+
- Microsoft Azure app registration for delegated Graph auth

## PowerShell Setup

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
```

```powershell
Copy-Item .env.example .env
```

Edit `.env` and set at least:

- `GRAPH_CLIENT_ID`
- `GRAPH_TENANT_ID` (keep `common` for personal Microsoft accounts)
- `TIMEZONE`
- `EXECUTION_CALENDAR_NAME`
- `LOG_LEVEL`

## Bootstrap Resources

```powershell
python scripts/bootstrap_lists.py
python scripts/bootstrap_execution_calendar.py
```

## Run API

```powershell
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

## Build Today (Writes to Execution)

```powershell
python scripts/build_today.py
```

## Dry Run Today (No Writes)

```powershell
python scripts/dry_run_today.py
```

## Run Tests

```powershell
pytest -q
```

## Troubleshooting (PowerShell)

```powershell
python -c "import app.models; print('models import ok')"
python -c "import fastapi; print(fastapi.__version__)"
```

## Local API Endpoints

- `POST /task/capture`
- `POST /plan/today`
- `POST /plan/rebuild`
- `POST /log/day`
- `GET /plan/today`

### Example capture payload

```json
{
  "text": "Thermo homework 60 priority high today category Academics"
}
```

If parsing fails, the API returns `422` with a helpful validation message.

## Scheduling Notes

- Default day window: `07:00` to `22:00` in `TIMEZONE`
- Fixed events are buffered by 15 minutes on both sides
- Category preferences:
  - `Academics` earlier windows
  - `Physical` late afternoon/evening
  - `Jobs` short slots
  - `Misc` evening
  - `Dietary` injects `Protein plan` (morning) and `Protein check` (7 PM)
- Idempotent rebuild for a date:
  - Deletes only app-managed events for that date in `Execution`
  - Recreates schedule blocks from the computed plan
- App-managed event marker:
  - Subject prefix: `[AUTO]`
  - Body marker: `LIFE_SCHEDULER_MANAGED_V1`
  - Category marker: `LifeScheduler-Auto`

## Manual Azure App Registration Steps

1. Open Azure Portal and create a new App registration.
2. Set supported account types to personal Microsoft accounts or multi-tenant accounts.
3. Enable **Allow public client flows**.
4. Add delegated Microsoft Graph permissions:
   - `User.Read`
   - `Calendars.Read`
   - `Calendars.ReadWrite`
   - `Tasks.Read`
   - `Tasks.ReadWrite`
5. Use device-code sign-in to consent with your account.
6. Copy **Application (client) ID** into `GRAPH_CLIENT_ID` and set `GRAPH_TENANT_ID=common` unless you need a tenant-specific value.
