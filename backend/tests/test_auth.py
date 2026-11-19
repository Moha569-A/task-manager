"""Auth flow tests: register, login, token validation, rate limiting."""
import jwt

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


def test_health_endpoint(client):
    res = client.get("/api/health")
    assert res.status_code == 200 and res.json()["status"] == "ok"


def test_demo_login_seeded(client):
    headers = auth_headers(client, "demo@taskflow.app", "demo1234")
    assert client.get("/api/tasks", headers=headers).status_code == 200
