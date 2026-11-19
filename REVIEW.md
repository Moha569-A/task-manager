# TaskFlow — Senior Full-Stack Code Review

**Reviewer:** Senior full-stack review (static analysis + live runtime + adversarial probes)
**Verdict:** 🟢 **Solid portfolio-grade project** — genuinely above average. Clean architecture, real security
awareness, correct business logic, and an excellent README. It is **not production-ready** as-is, mainly due
to auth hardening gaps, zero tests, and some repo-hygiene leftovers.

Overall grade: **B+ (would be an A- with tests, CI, and the security fixes below)**

---

## 1. How I reviewed it

1. Read every backend (`backend/app/**`) and frontend (`frontend/js/**`) source file, the README, and git history.
2. Ran the app (`uvicorn backend.app.main:app`) and smoke-tested the live API: register, login, task CRUD,
   status transitions, dashboard aggregation, cross-tenant access, invalid input, static SPA serving, Swagger docs.
3. Ran adversarial probes: forged JWTs with the default secret, malformed token payloads, timing checks on login.

Everything below is evidence-based — every finding was confirmed in code or against the running server.

---

## 2. What's genuinely good (keep doing this)

- **Ownership scoping done right.** Every task query is filtered by `user_id`, and foreign tasks return
  `404` instead of `403` — so task existence isn't leaked across tenants. Verified live: user B reading
  demo's task → `404`. Many junior devs get this wrong; this is correct.
- **The `completed_at` invariant is a real business rule, correctly implemented.** Moving into `completed`
  stamps it, moving out clears it, created-as-completed stamps it. Verified live. This single timestamp
  elegantly powers the weekly chart.
- **Login timing attack mitigation** (`verify_password` against a dummy hash for unknown emails) — a detail
  most portfolios miss entirely.
- **Aggregation in SQL, not Python.** Dashboard uses `GROUP BY` queries; it scales with task count.
- **Sensible indexing.** The composite `ix_tasks_user_status (user_id, status)` matches the hottest query
  ("my tasks in column X"). The author clearly *thought* about access patterns.
- **Defense in depth on validation:** Pydantic enums + `CheckConstraint`s at the DB level. Invalid status →
  `422`, and even a bug above the API layer can't write garbage.
- **Constant-time hash comparison** (`hmac.compare_digest`), per-password random salts, tz-aware datetimes,
  `onupdate` timestamps, `passive_deletes` + `ON DELETE CASCADE` — the SQLAlchemy usage is idiomatic v2 style.
- **Frontend XSS hygiene is consistent.** I traced the render paths: `escapeHtml` is applied to user-controlled
  strings (titles, descriptions, names, emails) everywhere they hit `innerHTML`. The 401 interceptor that
  clears the session and redirects is a nice touch.
- **The README is excellent** — architecture diagram, ERD, API table, honest production notes. This alone puts
  it in the top tier of portfolio repos.

---

## 3. 🔴 Critical issues

### 3.1 The default JWT secret ships in the public repo — and the app happily runs with it

`security.py`:

```python
SECRET_KEY = os.environ.get("TASKFLOW_SECRET", "taskflow-dev-secret-change-me-in-prod")
```

I forged a token for user id 1 using only the string from the repo and read all 14 demo tasks:

```
forged admin token -> 200 (14 tasks readable)
```

Anyone who deploys this as-is (the README doesn't *force* the env var) ships an app where anyone on the
internet can impersonate any user. **Fail fast instead:**

```python
SECRET_KEY = os.environ.get("TASKFLOW_SECRET")
if not SECRET_KEY:
    if os.environ.get("TASKFLOW_ENV") == "production":
        raise RuntimeError("TASKFLOW_SECRET must be set in production")
    SECRET_KEY = "taskflow-dev-secret"  # dev-only fallback, print a loud warning
```

Also add key rotation guidance (README mentions it — good) and consider adding `jti` + a revocation list later.

### 3.2 Malformed JWT payload crashes with HTTP 500

`deps.py`: `int(payload["sub"])` — a token with a non-integer `sub` (only forgeable *because* of 3.1, but
also reachable via future bugs) raises `ValueError` → **500 Internal Server Error** (verified live).
A malformed credential must never be a server error:

```python
try:
    user_id = int(payload["sub"])
except (KeyError, TypeError, ValueError):
    raise HTTPException(401, "Invalid token payload", headers={"WWW-Authenticate": "Bearer"})
user = db.get(User, user_id)
```

### 3.3 No rate limiting on `/api/auth/*`

PBKDF2 (120k iterations ≈ tens of ms) slows brute force but doesn't stop it. There is no throttle, no
lockout, no CAPTCHA. Add `slowapi` (or a reverse-proxy rule) — e.g. 5 login attempts/min/IP, plus a
per-account counter. This is the #1 thing the README's own "production notes" should treat as mandatory,
not optional.

---

## 4. 🟠 High priority

### 4.1 Zero tests, zero CI

There is not a single test file or GitHub Actions workflow. The business logic here (`completed_at`
transitions, ownership 404s, dashboard math) is *perfectly* testable and was clearly designed for it.
Minimum viable suite:

```
backend/tests/
  conftest.py        # TestClient + tmp SQLite + dependency_overrides[get_db]
  test_auth.py       # register/login/duplicate email/wrong password/timing path
  test_tasks.py      # CRUD, ownership 404, status transition invariant, filters/sorts
  test_dashboard.py  # aggregation correctness against a seeded fixture
```

With `httpx`/`TestClient` this is a day of work and transforms the repo's credibility. Add a GH Actions
workflow: `ruff` (or flake8) + `pytest` on PRs.

### 4.2 Frontend: event-listener accumulation bug in the tasks view

`frontend/js/views/tasks.js` — `renderList()` ends with:

```js
listEl.addEventListener("click", async (e) => { ... });
```

`renderList` runs on **every** `loadList()` (each search keystroke, filter change, toggle, delete), but
`#tasks-list` is the *same DOM element* across re-renders — only its `innerHTML` is swapped. So listeners
accumulate: after N reloads, one click on the status toggle fires N PATCH requests (pending → in_progress →
completed → pending… in one click), and delete pops N confirm dialogs. Fix — attach once, or clone-replace:

```js
// Option A: bind once in renderTasks()
container.querySelector("#tasks-list").addEventListener("click", onListClick);
// Option B: in renderList, listEl.replaceWith(listEl.cloneNode()) before binding…
// …but Option A with a named handler and the module-level `tasks` array is cleanest.
```

### 4.3 PBKDF2 iteration count is below current guidance

120,000 iterations of PBKDF2-HMAC-SHA256 is well under OWASP's current recommendation (~600,000 for
SHA-256). The "pure stdlib, no native deps" rationale is fair for portability, but at minimum bump the
constant, and ideally switch to **Argon2id** (`argon2-cffi`) or bcrypt for new deployments — the hash format
string already encodes the algorithm, so migration is painless: verify with the old scheme, rehash on login.

### 4.4 No pagination on `GET /api/tasks`

The board and list both load *all* of a user's tasks in one query. Fine at 14 rows, painful at 10,000.
Add `limit`/`offset` (or cursor) params with a sane default (e.g. 100), and have the board explicitly pass
`limit=500` if it truly needs everything.

---

## 5. 🟡 Medium priority

| # | Issue | Detail & fix |
|---|-------|--------------|
| 5.1 | **Junk file in repo root** | `index.html` (44 KB) at the repo root is a *different project* — "SpendWisewise — Spending Analyzer" — pulled in by the "Merge existing remote history" commit. It references `/static/chart.umd.js` which doesn't exist. It's dead weight and confuses reviewers/recruiters. `git rm index.html`. |
| 5.2 | **Unpinned dependencies** | `requirements.txt` uses `>=` minimums only (`fastapi>=0.141`, …). Builds aren't reproducible. Pin exact versions (`==`) or adopt `uv`/`pip-tools` with a lockfile. Also add `pydantic` explicitly — you import it directly but rely on FastAPI pulling it in transitively. |
| 5.3 | **`create_all()` instead of migrations** | Acknowledged in the README — good — but make it real: `alembic init`, one initial revision, `alembic upgrade head` at startup (or CI). Without it the first schema change on a live DB is manual surgery. |
| 5.4 | **CORS wildcard** | `allow_origins=["*"]` is tolerable *only* because auth uses an `Authorization` header rather than cookies. Make it env-driven (`TASKFLOW_CORS_ORIGINS`, default `[]` since the SPA is same-origin) so a future cookie-based auth refactor doesn't silently become exploitable. |
| 5.5 | **"Today" is the server's timezone** | Dashboard overdue/due-today and the 7-day chart use `date.today()` on the server. A user in Lagos (UTC+1) and a server in UTC disagree around midnight. Pass the client's tz offset/date as a query param, or store a per-user timezone. |
| 5.6 | **LIKE search doesn't escape wildcards** | `q` is parameterized (no injection — good) but `%`/`_` in the search string act as wildcards. Escape them (`q.replace("%", r"\%")` + `escape="\\"`). Also consider SQLite FTS5 if search ever matters. |
| 5.7 | **JWT revocation gap** | 7-day tokens, no refresh, no denylist — changing a password doesn't kill sessions. Acceptable for a demo; the roadmap should include short-lived access tokens + refresh rotation, and `password_changed_at` checked against `iat`. |

---

## 6. 🔵 Low / polish

- **`print()` logging** → use `logging` with levels; silence per-request noise in prod.
- **`run.sh` reinstalls deps on every launch** — check for a venv/marker first; better yet, ship a
  **Dockerfile + docker-compose** (app + Postgres) — the repo currently has neither, which is the main
  deployability gap.
- **Dashboard endpoint fires ~6 sequential queries** — fine on SQLite, but combine the two `GROUP BY`s or
  run them concurrently when you move to Postgres.
- **`GET /api/tasks/{id}`** exists but is never used by the frontend (edit modal works from list data) —
  keep it (API completeness) or drop it; just know it's dead code from the SPA's perspective.
- **No `LICENSE` file** — add MIT/Apache-2.0 if this is a portfolio piece others might reference.
- **Minor:** seed prints the demo password to stdout (fine locally, scrub for prod); `docs/erd.svg` is a
  nice touch — link-check it after any rename; frontend has no CSP meta tag (easy defense-in-depth:
  `default-src 'self'`).
- **Board always fetches unfiltered** (`api("/tasks")`) then filters client-side — fine today, will need the
  pagination from 4.4 to stay fine.

---

## 7. Prioritized roadmap (what I'd do, in order)

1. **Today (1–2 h):** fail-fast on missing `TASKFLOW_SECRET` (3.1), fix the 401/500 in `deps.py` (3.2),
   `git rm` the stray root `index.html` (5.1), fix the listener accumulation (4.2).
2. **This week:** pytest suite + GitHub Actions (4.1), rate-limit login (3.3), pin dependencies (5.2).
3. **Next:** Argon2id/bump iterations (4.3), pagination (4.4), Alembic (5.3), Dockerfile + compose (6).
4. **When it becomes "real":** refresh-token rotation (5.7), per-user timezone (5.5), env-driven CORS (5.4).

---

## 8. Bottom line

This is the work of someone who understands *why* things are done, not just how: tenancy isolation,
timing-attack awareness, SQL-level aggregation, DB-level constraints, and a README that documents real
trade-offs. The gap between this and "hire-ready production engineer" is exactly four things:
**tests, CI, auth hardening (secret handling + rate limiting), and dependency/deploy reproducibility.**
Close those and this repo is a genuinely strong hiring signal.
