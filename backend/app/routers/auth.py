import logging

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.deps import get_current_user
from app.enums import Role
from app.models import User
from app.schemas import RegisterRequest, Token, UserOut
from app.security import DUMMY_HASH, create_access_token, hash_password, verify_password

logger = logging.getLogger("servicedesk.auth")
router = APIRouter(prefix="/api/auth", tags=["auth"])


@router.post("/register", response_model=UserOut, status_code=status.HTTP_201_CREATED)
def register(payload: RegisterRequest, db: Session = Depends(get_db)):
    """Public self-registration. Always creates an *employee*; only admins can create other roles."""
    email = payload.email.lower()
    if db.scalar(select(User).where(User.email == email)):
        raise HTTPException(status.HTTP_409_CONFLICT, "An account with this email already exists")
    user = User(
        email=email,
        full_name=payload.full_name.strip(),
        department=payload.department.strip(),
        password_hash=hash_password(payload.password),
        role=Role.employee.value,
    )
    db.add(user)
    db.commit()
    logger.info("Registered new employee id=%s", user.id)
    return user


@router.post("/login", response_model=Token)
def login(form: OAuth2PasswordRequestForm = Depends(), db: Session = Depends(get_db)):
    """Swagger's login form calls the email field "username", so we accept it under that name."""
    user = db.scalar(select(User).where(User.email == form.username.lower()))
    password_ok = verify_password(form.password, user.password_hash if user else DUMMY_HASH)
    if not user or not password_ok or not user.is_active:
        logger.warning("Failed login attempt")
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            "Incorrect email or password",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return Token(access_token=create_access_token(user.id))


@router.get("/me", response_model=UserOut)
def me(user: User = Depends(get_current_user)):
    return user
