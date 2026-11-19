"""
Test bootstrap — runs before any test module is imported.

- Points the app at a throwaway SQLite file in a temp dir
- Sets a test JWT secret
- Drops PBKDF2 iterations to 1k so the suite stays fast
  (the iteration count is embedded in the hash format, so
  hashes created here still verify correctly)
"""
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

_TMP = Path(tempfile.mkdtemp(prefix="taskflow-test-"))
os.environ["TASKFLOW_DATABASE_URL"] = f"sqlite:///{_TMP / 'test.db'}"
os.environ["TASKFLOW_SECRET"] = "test-secret-key-0123456789abcdef0123456789abcdef"
os.environ.setdefault("TASKFLOW_ENV", "development")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from backend.app import security  # noqa: E402

security._PBKDF2_ITERATIONS = 1_000

from backend.app.main import app  # noqa: E402
from backend.app.ratelimit import auth_rate_limiter  # noqa: E402


@pytest.fixture(scope="session")
def client():
    # TestClient context manager runs the lifespan (create_all + seed).
    with TestClient(app) as c:
        yield c


@pytest.fixture(autouse=True)
def _reset_rate_limiter():
    """Each test gets a clean rate-limit window."""
    auth_rate_limiter.reset()
    yield
    auth_rate_limiter.reset()


def auth_headers(client: TestClient, email: str, password: str) -> dict:
    res = client.post("/api/auth/login", json={"email": email, "password": password})
    assert res.status_code == 200, res.text
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


def register_user(client: TestClient, email: str, password: str = "password123", name: str = "Test User") -> dict:
    res = client.post(
        "/api/auth/register",
        json={"full_name": name, "email": email, "password": password},
    )
    assert res.status_code == 201, res.text
    return {"Authorization": f"Bearer {res.json()['access_token']}"}
