"""Dashboard aggregation tests: counts, rates, overdue math, client_date."""
from datetime import date, timedelta

from conftest import register_user


def _make(client, headers, **overrides):
    payload = {"title": "Dash task"}
    payload.update(overrides)
    res = client.post("/api/tasks", json=payload, headers=headers)
    assert res.status_code == 201, res.text
    return res.json()


def test_empty_dashboard(client):
    headers = register_user(client, "empty@example.com")
    s = client.get("/api/dashboard/summary", headers=headers).json()
    assert s["total_tasks"] == 0
    assert s["completion_rate"] == 0.0
    assert s["overdue"] == 0 and s["due_today"] == 0
    assert len(s["completed_last_7_days"]) == 7
    assert s["by_priority"] == {"low": 0, "medium": 0, "high": 0, "urgent": 0}


def test_summary_counts_and_rate(client):
    headers = register_user(client, "counts@example.com")
    _make(client, headers, title="A", status="completed", priority="urgent")
    _make(client, headers, title="B", status="completed", priority="high")
    _make(client, headers, title="C", status="in_progress")
    _make(client, headers, title="D")  # pending

    s = client.get("/api/dashboard/summary", headers=headers).json()
    assert s["total_tasks"] == 4
    assert s["completed"] == 2 and s["in_progress"] == 1 and s["pending"] == 1
    assert s["completion_rate"] == 50.0
    assert s["by_priority"]["urgent"] == 1 and s["by_priority"]["high"] == 1
    assert s["by_priority"]["medium"] == 2


def test_overdue_and_due_today(client):
    headers = register_user(client, "overdue@example.com")
    today = date.today()
    _make(client, headers, title="Late", due_date=(today - timedelta(days=2)).isoformat())
    _make(client, headers, title="Today", due_date=today.isoformat())
    _make(client, headers, title="Future", due_date=(today + timedelta(days=2)).isoformat())
    # Completed overdue tasks must NOT count as overdue.
    _make(client, headers, title="Late but done", status="completed",
          due_date=(today - timedelta(days=2)).isoformat())

    s = client.get("/api/dashboard/summary", headers=headers).json()
    assert s["overdue"] == 1
    assert s["due_today"] == 1


def test_client_date_param_controls_overdue(client):
    """The browser's local date — not server time — defines 'today'."""
    headers = register_user(client, "tz@example.com")
    due = date.today().isoformat()  # due "today" in server time
    _make(client, headers, title="Boundary task", due_date=due)

    # From the perspective of *tomorrow* (client ahead of server), it's overdue.
    tomorrow = (date.today() + timedelta(days=1)).isoformat()
    s = client.get(f"/api/dashboard/summary?client_date={tomorrow}", headers=headers).json()
    assert s["overdue"] == 1 and s["due_today"] == 0

    # From *yesterday* (client behind server), it's neither.
    yesterday = (date.today() - timedelta(days=1)).isoformat()
    s = client.get(f"/api/dashboard/summary?client_date={yesterday}", headers=headers).json()
    assert s["overdue"] == 0 and s["due_today"] == 0


def test_completed_last_7_days_shape(client):
    headers = register_user(client, "weekly@example.com")
    _make(client, headers, title="Done today", status="completed")

    s = client.get("/api/dashboard/summary", headers=headers).json()
    days = s["completed_last_7_days"]
    assert len(days) == 7
    assert days[-1]["count"] >= 1  # completed today lands on the last bar
    assert sum(d["count"] for d in days) == 1


def test_week_counts_normalizes_driver_key_types():
    """SQLite's date() returns TEXT; psycopg returns datetime.date. Both must
    feed the date.isoformat() lookups in summary(), or the weekly chart
    silently renders all zeros on the advertised PostgreSQL path (bug M2)."""
    from backend.app.routers.dashboard import _week_counts

    for rows in (
        [("2026-12-11", 2)],        # SQLite driver: TEXT days
        [(date(2026, 12, 11), 2)],  # PostgreSQL/psycopg: datetime.date days
    ):
        counts = _week_counts(rows)
        # This is exactly how summary() probes the dict:
        assert counts.get(date(2026, 12, 11).isoformat(), 0) == 2


def test_recent_tasks_limit(client):
    headers = register_user(client, "recent@example.com")
    for i in range(8):
        _make(client, headers, title=f"T{i}")
    s = client.get("/api/dashboard/summary", headers=headers).json()
    assert len(s["recent_tasks"]) == 5
