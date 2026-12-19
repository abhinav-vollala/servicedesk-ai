"""Password hashing and JWT helpers."""
from datetime import datetime, timedelta, timezone

import bcrypt
from jose import JWTError, jwt

from app.config import get_settings

ALGORITHM = "HS256"


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("utf-8"))
    except ValueError:  # malformed hash or password longer than bcrypt's 72-byte limit
        return False


# Verified against when the email is unknown, so "no such user" and "wrong password"
# take about the same time (prevents guessing which emails exist).
DUMMY_HASH = hash_password("not-a-real-password")


def create_access_token(user_id: int) -> str:
    settings = get_settings()
    expires = datetime.now(timezone.utc) + timedelta(minutes=settings.access_token_minutes)
    # Only the user id goes in the token. The role is looked up from the database on every
    # request, so deactivating a user or changing their role takes effect immediately.
    claims = {"sub": str(user_id), "exp": expires}
    return jwt.encode(claims, settings.secret_key, algorithm=ALGORITHM)


def decode_access_token(token: str) -> int | None:
    """Return the user id, or None if the token is invalid or expired."""
    try:
        # require_exp: a token we did not give an expiry must never become a permanent credential.
        payload = jwt.decode(
            token, get_settings().secret_key, algorithms=[ALGORITHM], options={"require_exp": True}
        )
        return int(payload["sub"])
    except (JWTError, KeyError, ValueError):
        return None
