# CHANGES — Review fixes implemented

All items are **implemented, tested (34/34 passing), lint-clean (ruff), and verified live**
against a running server. CI matrix: Ubuntu + Windows + macOS × Python 3.12/3.13.

## 🔴 Critical

| # | Fix | Where | Verified |
|---|-----|------|----------|
| 3.1 | **Fail-fast on missing `TASKFLOW_SECRET` in production.** Boot refuses to start when `TASKFLOW_ENV=production` without a secret; dev mode keeps a placeholder but logs a loud warning. | `backend/app/security.py` | ✅ `RuntimeError` raised without secret; boots fine with one |
| 3.2 | **Malformed JWT payload → 401, never 500.** `int(payload["sub"])` is wrapped; bad/missing `sub` returns 401 with `WWW-Authenticate`. | `backend/app/deps.py` | ✅ live probe: `401` (was `500`); regression test added |
| 3.3 | **Rate limiting on `/api/auth/register` + `/api/auth/login`.** Dependency-free sliding-window limiter, 10 req/min per IP → `429` + `Retry-After`. | `backend/app/ratelimit.py` (new), `routers/auth.py` | ✅ live: exactly 10 allowed, 11th → 429; 2 tests |

## 🟠 High

| # | Fix | Where | Verified |
|---|-----|------|----------|
| 4.1 | **Test suite + CI.** 34 pytest tests (hashing, register/login, token edge cases, CRUD, tenancy 404s, `completed_at` invariant, filters, pagination, dashboard math, `client_date`, rate limits). GitHub Actions runs ruff + pytest on **Ubuntu/Windows/macOS × py3.12/3.13**. | `backend/tests/`, `conftest.py`, `.github/workflows/ci.yml`, `pyproject.toml` | ✅ `34 passed`, `ruff: All checks passed` |
| 4.2 | **Event-listener accumulation bug.** The row-action click handler is now delegated **once** in `renderTasks()` instead of being re-attached on every `renderList()` (which stacked duplicate handlers → duplicate PATCH/DELETE per click). | `frontend/js/views/tasks.js` | ✅ `node --check` clean; code trace |
| 4.3 | **PBKDF2 iterations 120k → 600k** (current OWASP guidance for HMAC-SHA256). Iteration count is embedded in the stored hash, so existing passwords still verify. | `backend/app/security.py` | ✅ live demo login works |
| 4.4 | **Pagination on `GET /api/tasks`**: `limit` (1–500, default 100) + `offset` (≥0), both validated with 422 on bad input. Frontend board/list explicitly request `limit=500`. | `backend/app/routers/tasks.py`, `frontend/js/views/{tasks,board}.js` | ✅ live: limit=5 → 5 rows; offset=13 → 1 row; limit=0 → 422; 2 tests |

## 🟡 Medium

| # | Fix | Where | Verified |
|---|-----|------|----------|
| 5.1 | **Deleted stray root `index.html`** (the SpendWise project from the merged history; it referenced a nonexistent `/static/chart.umd.js`). | repo root | ✅ `git rm` |
| 5.2 | **Pinned all dependencies** (`==` versions); added `pydantic` explicitly; separate `requirements-dev.txt` (pytest, httpx, ruff). | `backend/requirements*.txt` | ✅ fresh install + tests pass |
| 5.4 | **CORS is now env-driven.** Default is *no cross-origin access* (SPA is same-origin); set `TASKFLOW_CORS_ORIGINS` to allow a separately hosted frontend. | `backend/app/main.py` | ✅ boots with no CORS middleware by default |
| 5.5 | **Client timezone fix.** Dashboard accepts `?client_date=YYYY-MM-DD`; the SPA sends its local date, so overdue/due-today/weekly stats follow the *user's* day. | `backend/app/routers/dashboard.py`, `frontend/js/views/dashboard.js` | ✅ live: `client_date=2030-01-01` shifts overdue; 2 tests |
| 5.6 | **LIKE wildcards escaped** in search (`%`, `_`, `\` escaped + `escape="\\"`), so `q=100%` matches literally. | `backend/app/routers/tasks.py` | ✅ live: `100%` matches only the literal title; 1 test |

## 🔵 Low / polish

- **`Dockerfile` + `docker-compose.yml`** (SQLite volume by default; commented Postgres service) — the deployability gap is closed.
- **CSP meta tag** on the SPA shell (`default-src 'self'`, no inline scripts, `frame-ancestors 'none'`).
- **`LICENSE`** (MIT) added; **`.gitignore`** extended (caches, build dirs, `.env`).
- **`print()` → `logging`** in `main.py`/`seed.py`; seed no longer prints the demo password.
- **Ruff config** in `pyproject.toml` (`B008` ignored: `Depends()` in defaults is the FastAPI idiom); whole codebase passes `ruff check`.
- **README** updated: Docker, tests/CI section, new env vars, new security notes, pagination in the API table.

## Test & verification summary

```
pytest        →  34 passed in ~1s
ruff check    →  All checks passed!
live probes   →  health ✅ SPA ✅ CSP ✅ login ✅ malformed-sub-401 ✅
                 pagination ✅ LIKE-escape ✅ client_date ✅ rate-limit-429 ✅ tenancy-404 ✅
prod guard    →  refuses to boot without TASKFLOW_SECRET ✅ / boots with it ✅
```

## Intentionally deferred (roadmap, with rationale)

- **Alembic migrations** (5.3) — worth doing before the first real schema change on a live DB; `create_all()` is fine while the schema is stable and SQLite is the default.
- **Refresh-token rotation / revocation list** (5.7) — bigger auth redesign; 7-day HS256 tokens are acceptable for the current single-process scope. Documented in README §9.
- **Redis-backed rate limiter** — only needed when scaling past one worker; the 429 contract stays identical.
