# TaskFlow ⚡ — Plan less. Ship more.

A full-stack, SaaS-style **task management system** built as a small but complete product:
JWT authentication, task CRUD with priorities & due dates, a kanban board, and a live
analytics dashboard — served by a FastAPI backend and a dependency-free SPA frontend.

**Live demo account:** `demo@taskflow.app` / `demo1234` (seeded with 14 realistic tasks)

---

## 1. Tech stack

| Layer     | Technology                                                        |
| --------- | ----------------------------------------------------------------- |
| Backend   | Python 3.13 · FastAPI · SQLAlchemy 2 (ORM) · PyJWT                 |
| Database  | SQLite (zero-config) — optional SQLAlchemy database URLs          |
| Auth      | PBKDF2-HMAC-SHA256 password hashing · HS256 JWT (7-day expiry)     |
| Frontend  | Vanilla ES-module SPA (no build step) · hand-rolled CSS design system |
| Serving   | Uvicorn serves the JSON API **and** the static frontend on one port |

## 2. Architecture

```
                    ┌──────────────────────────────────────────────┐
   Browser (SPA)    │                 FastAPI app                  │
  ┌──────────────┐  │  ┌────────────┐   ┌───────────┐  ┌────────┐  │
  │ #/login      │  │  │ auth.py    │   │ tasks.py  │  │ dash-  │  │
  │ #/ dashboard │──┼─▶│ /api/auth  │   │ /api/tasks│  │ board  │  │
  │ #/tasks      │  │  │ register   │   │ CRUD +    │  │ /api/  │  │
  │ #/board      │  │  │ login / me │   │ filters   │  │dashboard│ │
  └──────┬───────┘  │  └─────┬──────┘   └─────┬─────┘  └───┬────┘  │
         │ JWT in   │        └───────┬────────┴────────────┘       │
         │ header   │          ┌─────▼──────┐    ┌───────────────┐ │
         └──────────┼─────────▶│  deps.py   │───▶│  SQLAlchemy   │ │
                    │          │ JWT guard  │    │  models.py    │ │
                    │          └────────────┘    └──────┬────────┘ │
                    └───────────────────────────────────┼──────────┘
                                                        ▼
                                                 ┌─────────────┐
                                                 │ data/       │
                                                 │ taskflow.db │
                                                 └─────────────┘
```

## 3. Database design

![ERD](docs/erd.svg)

**`users`**

| Column        | Type         | Constraints                     |
| ------------- | ------------ | ------------------------------- |
| `id`          | INTEGER      | PK, autoincrement               |
| `email`       | VARCHAR(255) | UNIQUE, indexed, lower-cased    |
| `full_name`   | VARCHAR(120) | NOT NULL                        |
| `password_hash` | VARCHAR(255) | NOT NULL (`pbkdf2_sha256$iter$salt$hash`) |
| `created_at`  | DATETIME(tz) | default now (UTC)               |

**`tasks`**

| Column        | Type         | Constraints                                    |
| ------------- | ------------ | ---------------------------------------------- |
| `id`          | INTEGER      | PK, autoincrement                              |
| `user_id`     | INTEGER      | FK → `users.id` ON DELETE CASCADE, indexed     |
| `title`       | VARCHAR(200) | NOT NULL                                       |
| `description` | TEXT         | nullable                                       |
| `status`      | VARCHAR(20)  | CHECK ∈ {pending, in_progress, completed}      |
| `priority`    | VARCHAR(10)  | CHECK ∈ {low, medium, high, urgent}            |
| `due_date`    | DATE         | nullable                                       |
| `completed_at`| DATETIME(tz) | nullable — business-rule managed (see §5)      |
| `created_at`  | DATETIME(tz) | default now                                    |
| `updated_at`  | DATETIME(tz) | default now, onupdate now                      |

Indexes: `users.email` (login), `ix_tasks_user_status (user_id, status)` (the hottest
query: "my tasks in column X"), `tasks.user_id` (FK lookups).

## 4. Authentication

```
POST /api/auth/register ──▶ hash password (PBKDF2) ──▶ insert user ──▶ issue JWT
POST /api/auth/login    ──▶ verify hash ─────────────▶ issue JWT
Every /api/tasks|dashboard request ──▶ Authorization: Bearer <jwt>
                                        │
                              deps.get_current_user
                              verify signature + exp + iss ──▶ load User ──▶ inject
```

- Tokens are **HS256 JWTs** carrying `sub` (user id), `email`, `iat`, `exp` (7 days), `iss`.
- Passwords are never stored or logged — only a salted PBKDF2 hash (600k iterations).
- Login on an unknown email runs a dummy hash comparison so **response timing doesn't
  leak** whether an address is registered.
- The frontend keeps the JWT in `localStorage`; a global 401 interceptor in
  `frontend/js/api.js` clears the session and redirects to `#/login`.

## 5. Business logic highlights

- **Ownership is the tenancy rule** — every task query is scoped by `user_id`; foreign
  tasks return `404` (not `403`, so existence isn't leaked).
- **Status transitions maintain `completed_at`**: moving a task *into* `completed`
  stamps the timestamp; moving it back out clears it. A task created directly as
  completed is stamped at creation. This single invariant powers the "completed this
  week" chart.
- **Overdue / due-today** are computed server-side: `due_date < today AND status != completed`.
- **Dashboard aggregation happens in SQL** (`GROUP BY status`, `GROUP BY priority`,
  `GROUP BY date(completed_at)`), not in Python loops, so it scales with task count.
- **Filtering & sorting**: status, priority, case-insensitive search over
  title+description, and 5 sort orders (incl. priority via a `CASE` expression and
  due-date with NULLs last).
- Validation everywhere: Pydantic enums for status/priority, length limits, email
  pattern, and DB-level `CHECK` constraints as a second line of defence.

## 6. API reference

Interactive docs at **`/docs`** (Swagger UI) while the server runs.

| Method | Route                       | Auth | Description                                     |
| ------ | --------------------------- | ---- | ----------------------------------------------- |
| POST   | `/api/auth/register`        | –    | Create account → `{access_token, user}` (201)   |
| POST   | `/api/auth/login`           | –    | Login → `{access_token, user}`                  |
| GET    | `/api/auth/me`              | ✔    | Current user profile                            |
| GET    | `/api/tasks`                | ✔    | List my tasks (`status`, `priority`, `q`, `sort`, `limit`/`offset` pagination) |
| POST   | `/api/tasks`                | ✔    | Create task (201)                               |
| GET    | `/api/tasks/{id}`           | ✔    | Fetch one task                                  |
| PATCH  | `/api/tasks/{id}`           | ✔    | Partial update (incl. quick status moves)       |
| DELETE | `/api/tasks/{id}`           | ✔    | Delete task (204)                               |
| GET    | `/api/dashboard/summary`    | ✔    | Totals, completion rate, overdue, by-priority, weekly activity, recent tasks |
| GET    | `/api/health`               | –    | Liveness probe                                  |

## 7. Frontend

A hand-rolled, build-free SPA (`frontend/`) with a hash router and guard:

- **`#/login`, `#/register`** — split-screen marketing-style auth with one-click demo login
- **`#/`** — dashboard: stat cards, completion donut, weekly activity chart, priority
  breakdown, overdue banner, recent activity
- **`#/tasks`** — search, status chips, priority & sort filters; click the circle to
  cycle a task's status; edit/delete with confirm dialog
- **`#/board`** — drag-&-drop kanban (arrows provided for touch), same PATCH endpoint
- Fully **responsive**: sidebar becomes an off-canvas drawer, grids collapse, board
  stacks vertically under 900 px

```
frontend/
├── index.html
├── css/styles.css          # design tokens + full design system
└── js/
    ├── app.js              # shell + router + auth guard
    ├── api.js              # fetch wrapper, JWT attach, 401 interceptor
    ├── ui.js               # icons, toasts, modals, helpers
    ├── task-modal.js       # create/edit form (shared by all views)
    └── views/              # auth, dashboard, tasks, board
```

## 8. Run it

```bash
cd task-manager
pip install -r backend/requirements.txt
python -m uvicorn backend.app.main:app --host 0.0.0.0 --port 8000
```

…or simply `./run.sh`. Then open **http://localhost:8000** and sign in with
`demo@taskflow.app` / `demo1234` (or register your own account).

### Docker

```bash
docker build -t taskflow .
docker run -e TASKFLOW_ENV=production -e TASKFLOW_SECRET=$(openssl rand -hex 32) -p 8000:8000 taskflow
# or: TASKFLOW_SECRET=$(openssl rand -hex 32) docker compose up
```

### Tests & lint

```bash
pip install -r backend/requirements-dev.txt
pytest          # 53 tests: auth, tenancy, transitions, pagination, dashboard
ruff check .    # configured in pyproject.toml
```

CI (`.github/workflows/ci.yml`) runs both on **Ubuntu, Windows and macOS** ×
Python 3.12/3.13 on every push and PR.

Environment variables:

| Variable                  | Default                          | Purpose                    |
| ------------------------- | -------------------------------- | -------------------------- |
| `TASKFLOW_SECRET`         | dev placeholder (warns)          | JWT signing key — **required when `TASKFLOW_ENV=production`** (app refuses to boot without it) |
| `TASKFLOW_ENV`            | `development`                    | `production` enables fail-fast secret checks, hides `/docs`, and skips the demo seed |
| `TASKFLOW_DATABASE_URL`   | `sqlite:///data/taskflow.db`     | e.g. a PostgreSQL URL      |
| `TASKFLOW_CORS_ORIGINS`   | *(empty = same-origin only)*     | Comma-separated origins, or `*`, for a separately hosted frontend |
| `TASKFLOW_TRUST_PROXY`    | `0`                              | Set to `1` **only** when behind a reverse proxy: rate limiting then keys on `X-Forwarded-For` instead of the proxy's IP, so users don't share one 10/min bucket |
| `TASKFLOW_SEED_DEMO`      | `0`                              | Set to `1` to seed the demo account (`demo@taskflow.app`) even when `TASKFLOW_ENV=production`; in production it is skipped by default |

## 9. Production notes

- Set a strong `TASKFLOW_SECRET`; rotate it to invalidate all sessions.
- Add the appropriate SQLAlchemy driver and set `TASKFLOW_DATABASE_URL` for your database. PostgreSQL/MySQL-style URLs are accepted by SQLAlchemy, but PostgreSQL/MySQL support is not bundled or CI-tested; SQLite is the only zero-config, fully shipped database.
- Put the app behind TLS (Caddy/nginx).
- Built-in protections: per-IP rate limiting on `/api/auth/*` (10 req/min → 429),
  fail-fast on missing production secret, timing-safe login, LIKE-wildcard escaping,
  CSP header on the SPA shell.
- **Accepted risk — session storage:** the JWT lives in `localStorage` (stateless
  SPA design), so any same-origin script could read it *if* an XSS primitive
  existed. Mitigations: CSP (`script-src 'self'`, no inline scripts,
  `frame-ancestors 'none'`) plus consistent `escapeHtml` at every HTML sink.
  Revisit (HttpOnly cookie + CSRF defense) if user-generated rich content is
  ever rendered without encoding.
- For further scale: swap the in-memory rate limiter for Redis, add refresh tokens,
  and consider an Alembic migration history in place of `create_all()`.
