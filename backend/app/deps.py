"""
Shared FastAPI dependencies.

`get_current_user` is the authentication gate: it reads the
`Authorization: Bearer <jwt>` header, verifies the signature and expiry,
then loads the corresponding user from the database.

A malformed credential is ALWAYS a 401 — never a 500.
"""
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jwt import PyJWTError
from sqlalchemy.orm import Session

from .database import get_db
from .models import User
from .security import decode_access_token

bearer_scheme = HTTPBearer(auto_error=False)


def _unauthorized(detail: str) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail=detail,
        headers={"WWW-Authenticate": "Bearer"},
    )


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> User:
    if credentials is None:
        raise _unauthorized("Not authenticated")
    try:
        payload = decode_access_token(credentials.credentials)
    except PyJWTError:
        raise _unauthorized("Invalid or expired token") from None

    # The payload is attacker-controlled if a key ever leaks (and buggy
    # clients exist regardless) — validate its shape before trusting it.
    try:
        user_id = int(payload["sub"])
    except (KeyError, TypeError, ValueError):
        raise _unauthorized("Invalid token payload") from None

    user = db.get(User, user_id)
    if user is None:
        raise _unauthorized("User no longer exists")
    return user
