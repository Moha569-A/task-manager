"""Auth flow tests: register, login, token validation, rate limiting."""
import jwt
import pytest

from backend.app.security import ISSUER, SECRET_KEY, hash_password, verify_password
from conftest import auth_headers, register_user


# ------------------------------------------------------------------ hashing
def test_hash_roundtrip():
    h = hash_password("s3cret!")
    assert h.startswith("pbkdf2_sha256$")
    assert verify_password("s3cret!", h)
    assert not verify_password("wrong", h)


def test_hash_is_salted():
    assert hash_password("same") != hash_password("same")


# ------------------------------------------------------------------ register
def test_register_returns_token_and_user(client):
    res = client.post(
        "/api/auth/register",
        json={"full_name": "Ada Lovelace", "email": "ada@example.com", "password": "password123"},
    )
    assert res.status_code == 201
    body = res.json()
    assert body["access_token"]
    assert body["user"]["email"] == "ada@example.com"
    assert "password" not in body["user"] and "password_hash" not in body["user"]


def test_register_duplicate_email_409(client):
    register_user(client, "dupe@example.com")
    res = client.post(
        "/api/auth/register",
        json={"full_name": "Second User", "email": "DUPE@example.com", "password": "password123"},
    )
    assert res.status_code == 409


def test_register_validation(client):
    assert client.post(
        "/api/auth/register",
        json={"full_name": "X", "email": "ok@example.com", "password": "password123"},
    ).status_code == 422  # name too short
    assert client.post(
        "/api/auth/register",
        json={"full_name": "Valid Name", "email": "not-an-email", "password": "password123"},
    ).status_code == 422  # bad email
    assert client.post(
        "/api/auth/register",
        json={"full_name": "Valid Name", "email": "ok2@example.com", "password": "short"},
    ).status_code == 422  # password too short


# ------------------------------------------------------------------ login
def test_login_success(client):
    register_user(client, "login@example.com", password="mypassword1")
    res = client.post("/api/auth/login", json={"email": "login@example.com", "password": "mypassword1"})
    assert res.status_code == 200
    assert res.json()["access_token"]


def test_login_wrong_password_401(client):
    register_user(client, "wp@example.com")
    res = client.post("/api/auth/login", json={"email": "wp@example.com", "password": "wrongpassword"})
    assert res.status_code == 401


def test_login_unknown_email_401(client):
    res = client.post("/api/auth/login", json={"email": "ghost@example.com", "password": "password123"})
    assert res.status_code == 401
    # Same generic message as wrong password — don't leak which emails exist.
    assert "Incorrect email or password" in res.json()["detail"]


# ------------------------------------------------------------------ tokens
def test_me_roundtrip(client):
    headers = register_user(client, "me@example.com", name="Me Myself")
    res = client.get("/api/auth/me", headers=headers)
    assert res.status_code == 200
    assert res.json()["full_name"] == "Me Myself"


def test_missing_token_401(client):
    assert client.get("/api/tasks").status_code == 401


def test_garbage_token_401(client):
    res = client.get("/api/auth/me", headers={"Authorization": "Bearer not.a.jwt"})
    assert res.status_code == 401


def test_malformed_sub_is_401_not_500(client):
    """Regression: int(payload['sub']) used to ValueError → 500."""
    token = jwt.encode({"sub": "not-an-int", "iss": ISSUER}, SECRET_KEY, algorithm="HS256")
    res = client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert res.status_code == 401


def test_token_for_deleted_user_401(client):
    headers = register_user(client, "ghost2@example.com")
    # Simulate deletion by forging a token for a user id that doesn't exist.
    token = jwt.encode({"sub": "999999", "iss": ISSUER}, SECRET_KEY, algorithm="HS256")
    res = client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert res.status_code == 401
    assert headers  # (headers valid; just ensuring fixture ran)


def test_wrong_issuer_rejected(client):
    token = jwt.encode({"sub": "1", "iss": "someone-else"}, SECRET_KEY, algorithm="HS256")
    res = client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert res.status_code == 401


# ------------------------------------------------------------------ rate limiting
def test_login_rate_limited_after_10_attempts(client):
    # Wrong-password attempts against a nonexistent account still burn the bucket.
    codes = [
        client.post("/api/auth/login", json={"email": "rl@example.com", "password": "password123"}).status_code
        for _ in range(11)
    ]
    assert codes[:10] == [401] * 10
    assert codes[10] == 429


def test_rate_limit_headers(client):
    for _ in range(10):
        client.post("/api/auth/login", json={"email": "rl2@example.com", "password": "x"})
    res = client.post("/api/auth/login", json={"email": "rl2@example.com", "password": "x"})
    assert res.status_code == 429
    assert "Retry-After" in res.headers


# ------------------------------------------- register race (check-then-insert)
def test_register_race_maps_integrity_error_to_409():
    """A concurrent register for the same email loses the UNIQUE race with a
    409 — never a 500. Simulates commit() raising IntegrityError after the
    pre-check already passed (the race window auth.py:39 used to expose)."""
    from fastapi import HTTPException
    from sqlalchemy.exc import IntegrityError

    from backend.app.routers import auth as auth_router
    from backend.app.schemas import UserCreate

    rolled_back = []

    class RacingSession:
        """Pre-check says the email is free; the INSERT then hits the constraint."""

        def scalar(self, _query):
            return 0

        def add(self, _obj):
            pass

        def commit(self):
            raise IntegrityError(
                "INSERT INTO users ...",
                {},
                Exception("UNIQUE constraint failed: users.email"),
            )

        def rollback(self):
            rolled_back.append(True)

        def refresh(self, _obj):
            pass

    payload = UserCreate(full_name="Race User", email="race@example.com", password="password123")
    with pytest.raises(HTTPException) as exc:
        auth_router.register(payload, db=RacingSession())
    assert exc.value.status_code == 409
    assert exc.value.detail == "An account with this email already exists"
    assert rolled_back == [True]  # session was rolled back before raising


# ------------------------------------------- proxy-aware rate-limit key (H1)
def test_rate_limit_keys_on_forwarded_ip_when_trusted(client, monkeypatch):
    monkeypatch.setenv("TASKFLOW_TRUST_PROXY", "1")
    body = {"email": "fwd@example.com", "password": "wrongpass"}

    # Exhaust the default bucket (direct peer identity)…
    codes = [client.post("/api/auth/login", json=body).status_code for _ in range(11)]
    assert codes[:10] == [401] * 10
    assert codes[10] == 429

    # …a different forwarded client is a different bucket → served again.
    res = client.post("/api/auth/login", json=body, headers={"X-Forwarded-For": "203.0.113.7"})
    assert res.status_code == 401


def test_rate_limit_ignores_forwarded_header_by_default(client):
    """Without TASKFLOW_TRUST_PROXY the header is attacker-controlled and must
    NOT be able to reset anyone's bucket."""
    body = {"email": "fwd2@example.com", "password": "wrongpass"}
    for _ in range(10):
        assert client.post("/api/auth/login", json=body).status_code == 401
    res = client.post("/api/auth/login", json=body, headers={"X-Forwarded-For": "203.0.113.9"})
    assert res.status_code == 429  # same bucket as the direct peer


def test_timing_equalizer_reuses_one_precomputed_hash():
    """The unknown-email timing burn must verify against ONE precomputed
    dummy hash — hashing per request cost 2x the real login path (I1)."""
    from backend.app import security

    original = security._DUMMY_HASH
    try:
        security._DUMMY_HASH = None
        security.equalize_login_timing("attempt-1")
        first = security._DUMMY_HASH
        assert first is not None
        security.equalize_login_timing("attempt-2")
        assert security._DUMMY_HASH is first  # memoized, not recomputed per call
    finally:
        security._DUMMY_HASH = original


def test_full_name_stripped_before_length_check(client):
    # Whitespace-padded names store trimmed…
    res = client.post(
        "/api/auth/register",
        json={"full_name": "  Ada Lovelace  ", "email": "stripname@example.com", "password": "password123"},
    )
    assert res.status_code == 201
    assert res.json()["user"]["full_name"] == "Ada Lovelace"

    # …and a name that is blank once stripped fails validation (I3).
    res = client.post(
        "/api/auth/register",
        json={"full_name": " a ", "email": "stripname2@example.com", "password": "password123"},
    )
    assert res.status_code == 422


def test_me_serializes_created_at_with_utc_offset(client):
    headers = register_user(client, "tzme@example.com")
    me = client.get("/api/auth/me", headers=headers).json()
    assert me["created_at"].endswith("+00:00")


def test_health_endpoint(client):
    res = client.get("/api/health")
    assert res.status_code == 200 and res.json()["status"] == "ok"


def test_demo_login_seeded(client):
    headers = auth_headers(client, "demo@taskflow.app", "demo1234")
    assert client.get("/api/tasks", headers=headers).status_code == 200
