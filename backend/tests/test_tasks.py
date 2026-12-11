"""Task CRUD, ownership isolation, status-transition invariant, filters, pagination."""
from datetime import date, timedelta

from conftest import register_user


def _make(client, headers, **overrides):
    payload = {"title": "Sample task"}
    payload.update(overrides)
    res = client.post("/api/tasks", json=payload, headers=headers)
    assert res.status_code == 201, res.text
    return res.json()


# ------------------------------------------------------------------ CRUD
def test_create_get_update_delete(client):
    headers = register_user(client, "crud@example.com")

    created = _make(client, headers, title="Write tests", description="cover the basics")
    assert created["status"] == "pending" and created["priority"] == "medium"

    tid = created["id"]
    got = client.get(f"/api/tasks/{tid}", headers=headers)
    assert got.status_code == 200 and got.json()["title"] == "Write tests"

    patched = client.patch(f"/api/tasks/{tid}", json={"title": "Write more tests"}, headers=headers)
    assert patched.status_code == 200 and patched.json()["title"] == "Write more tests"

    assert client.delete(f"/api/tasks/{tid}", headers=headers).status_code == 204
    assert client.get(f"/api/tasks/{tid}", headers=headers).status_code == 404


def test_validation_rejects_bad_input(client):
    headers = register_user(client, "valid@example.com")
    assert client.post("/api/tasks", json={"title": ""}, headers=headers).status_code == 422
    assert client.post("/api/tasks", json={"title": "x", "status": "bogus"}, headers=headers).status_code == 422
    assert client.post("/api/tasks", json={"title": "x", "priority": "meh"}, headers=headers).status_code == 422
    assert client.post("/api/tasks", json={"title": "x" * 201}, headers=headers).status_code == 422


def test_patch_empty_title_rejected(client):
    headers = register_user(client, "notitle@example.com")
    t = _make(client, headers, title="Keep me")
    res = client.patch(f"/api/tasks/{t['id']}", json={"title": "   "}, headers=headers)
    assert res.status_code == 422


# ------------------------------------------------------------------ ownership / tenancy
def test_users_cannot_see_each_others_tasks(client):
    alice = register_user(client, "alice@example.com")
    bob = register_user(client, "bob@example.com")

    mine = _make(client, alice, title="Alice secret task")
    tid = mine["id"]

    # 404 (not 403) — the task's existence must not leak.
    assert client.get(f"/api/tasks/{tid}", headers=bob).status_code == 404
    assert client.patch(f"/api/tasks/{tid}", json={"title": "hijack"}, headers=bob).status_code == 404
    assert client.delete(f"/api/tasks/{tid}", headers=bob).status_code == 404

    bob_titles = [t["title"] for t in client.get("/api/tasks", headers=bob).json()]
    assert "Alice secret task" not in bob_titles


# ------------------------------------------------------------------ completed_at invariant
def test_status_transition_stamps_and_clears_completed_at(client):
    headers = register_user(client, "transitions@example.com")

    t = _make(client, headers, title="Lifecycle")
    assert t["completed_at"] is None

    done = client.patch(f"/api/tasks/{t['id']}", json={"status": "completed"}, headers=headers).json()
    assert done["completed_at"] is not None

    # Same-status PATCH must NOT re-stamp.
    again = client.patch(f"/api/tasks/{t['id']}", json={"status": "completed"}, headers=headers).json()
    assert again["completed_at"] == done["completed_at"]

    reopened = client.patch(f"/api/tasks/{t['id']}", json={"status": "in_progress"}, headers=headers).json()
    assert reopened["completed_at"] is None


def test_task_created_completed_is_stamped(client):
    headers = register_user(client, "born-done@example.com")
    t = _make(client, headers, title="Already done", status="completed")
    assert t["completed_at"] is not None


# ------------------------------------------------------------------ filters & sorting
def test_filters_and_search(client):
    headers = register_user(client, "filters@example.com")
    _make(client, headers, title="Fix the login bug", priority="urgent", status="in_progress")
    _make(client, headers, title="Write docs", priority="low")
    _make(client, headers, title="Bug triage", status="completed")

    r = client.get("/api/tasks?status=in_progress", headers=headers).json()
    assert [t["title"] for t in r] == ["Fix the login bug"]

    r = client.get("/api/tasks?priority=urgent", headers=headers).json()
    assert len(r) == 1 and r[0]["priority"] == "urgent"

    r = client.get("/api/tasks?q=bug", headers=headers).json()
    assert {t["title"] for t in r} == {"Fix the login bug", "Bug triage"}

    r = client.get("/api/tasks?sort=priority", headers=headers).json()
    assert [t["priority"] for t in r] == ["urgent", "medium", "low"]


def test_search_escapes_like_wildcards(client):
    """'100%' must match literally, not act as a LIKE pattern."""
    headers = register_user(client, "wildcards@example.com")
    _make(client, headers, title="100% coverage on the parser")
    _make(client, headers, title="1000 paper cranes")

    r = client.get("/api/tasks?q=100%25", headers=headers).json()  # URL-encoded "100%"
    assert [t["title"] for t in r] == ["100% coverage on the parser"]


# ------------------------------------------------------------------ pagination
def test_pagination_limit_offset(client):
    headers = register_user(client, "pages@example.com")
    for i in range(5):
        _make(client, headers, title=f"Task {i}")

    page1 = client.get("/api/tasks?limit=2&offset=0&sort=created_asc", headers=headers).json()
    page2 = client.get("/api/tasks?limit=2&offset=2&sort=created_asc", headers=headers).json()
    page3 = client.get("/api/tasks?limit=2&offset=4&sort=created_asc", headers=headers).json()

    assert len(page1) == len(page2) == 2 and len(page3) == 1
    ids = [t["id"] for t in page1 + page2 + page3]
    assert len(set(ids)) == 5  # no duplicates across pages

    assert client.get("/api/tasks?limit=0", headers=headers).status_code == 422
    assert client.get("/api/tasks?limit=501", headers=headers).status_code == 422
    assert client.get("/api/tasks?offset=-1", headers=headers).status_code == 422


# ------------------------------------------------------------------ due dates
def test_due_date_roundtrip(client):
    headers = register_user(client, "duedate@example.com")
    due = (date.today() + timedelta(days=3)).isoformat()
    t = _make(client, headers, title="Future task", due_date=due)
    assert t["due_date"] == due

    cleared = client.patch(f"/api/tasks/{t['id']}", json={"due_date": None}, headers=headers).json()
    assert cleared["due_date"] is None


# ------------------------------------------------------------------ blank titles (L1)
def test_blank_title_rejected_on_create_and_update(client):
    headers = register_user(client, "blank@example.com")

    # Whitespace-only passes pydantic's min_length=1 but must still 422…
    res = client.post("/api/tasks", json={"title": "   "}, headers=headers)
    assert res.status_code == 422

    # …and create/update must agree (PATCH used to 422, create to accept).
    t = _make(client, headers, title="Real title")
    res = client.patch(f"/api/tasks/{t['id']}", json={"title": "   "}, headers=headers)
    assert res.status_code == 422
    # Untouched: the failed PATCH must not have cleared the title.
    assert client.get(f"/api/tasks/{t['id']}", headers=headers).json()["title"] == "Real title"


# ------------------------------------------------------------------ sort stability (I6)
def test_sort_ties_have_stable_pagination(client):
    """Identical sort keys (duplicate titles) must not repeat or skip rows
    across offset pages — every sort ends with an id tiebreaker (I6)."""
    headers = register_user(client, "ties@example.com")
    for _ in range(3):
        _make(client, headers, title="Same title")

    seen = []
    for offset in range(3):
        page = client.get(f"/api/tasks?sort=title&limit=1&offset={offset}", headers=headers).json()
        assert len(page) == 1
        seen.append(page[0]["id"])
    assert len(set(seen)) == 3  # all distinct — no repeats, no skips


# ------------------------------------------------------------------ UTC offsets (L4)
def test_datetimes_serialize_with_utc_offset(client):
    """SQLite drops tzinfo on read-back; serializers must re-attach the UTC
    offset so browsers don't mis-parse timestamps as local time (L4)."""
    headers = register_user(client, "tz-tasks@example.com")
    t = _make(client, headers, title="TZ task", status="completed")
    assert t["created_at"].endswith("+00:00")
    assert t["completed_at"].endswith("+00:00")
    got = client.get(f"/api/tasks/{t['id']}", headers=headers).json()
    assert got["updated_at"].endswith("+00:00")
