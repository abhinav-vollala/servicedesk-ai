"""Reusable FastAPI dependencies: who is calling, and are they allowed?"""
from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy.orm import Session

from app.ai.stack import AiStack, AiUnavailable, get_ai_stack
from app.database import get_db
from app.enums import Role
from app.models import User
from app.security import decode_access_token

# tokenUrl makes the "Authorize" button in Swagger (/docs) work.
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/auth/login")


def get_current_user(
    token: str = Depends(oauth2_scheme), db: Session = Depends(get_db)
) -> User:
    credentials_error = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Invalid or expired token",
        headers={"WWW-Authenticate": "Bearer"},
    )
    user_id = decode_access_token(token)
    if user_id is None:
        raise credentials_error
    user = db.get(User, user_id)
    if user is None or not user.is_active:
        raise credentials_error
    return user


def require_roles(*roles: Role):
    """Build a dependency that only lets the listed roles through (else 403)."""

    def checker(user: User = Depends(get_current_user)) -> User:
        if user.role not in roles:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "You do not have permission to do this")
        return user

    return checker


def get_stack() -> AiStack:
    """The active AI providers. Tests replace this with `app.dependency_overrides`."""
    try:
        return get_ai_stack()
    except AiUnavailable as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc)) from exc
