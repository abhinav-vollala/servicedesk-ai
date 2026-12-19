import logging

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.deps import require_roles
from app.enums import Role
from app.models import User
from app.schemas import AdminCreateUser, UserBrief, UserOut, UserUpdate
from app.security import hash_password

logger = logging.getLogger("servicedesk.users")
router = APIRouter(prefix="/api/users", tags=["users"])

admin_only = require_roles(Role.admin)


@router.get("/agents", response_model=list[UserBrief])
def list_agents(
    db: Session = Depends(get_db), _user: User = Depends(require_roles(Role.agent, Role.admin))
):
    """Active agents, for the 'assign to' dropdown."""
    stmt = select(User).where(User.role == Role.agent, User.is_active.is_(True)).order_by(User.full_name)
    return db.scalars(stmt).all()


@router.get("", response_model=list[UserOut])
def list_users(role: Role | None = None, db: Session = Depends(get_db), _admin: User = Depends(admin_only)):
    stmt = select(User).order_by(User.id)
    if role:
        stmt = stmt.where(User.role == role)
    return db.scalars(stmt).all()


@router.post("", response_model=UserOut, status_code=status.HTTP_201_CREATED)
def create_user(payload: AdminCreateUser, db: Session = Depends(get_db), admin: User = Depends(admin_only)):
    email = payload.email.lower()
    if db.scalar(select(User).where(User.email == email)):
        raise HTTPException(status.HTTP_409_CONFLICT, "An account with this email already exists")
    user = User(
        email=email,
        full_name=payload.full_name.strip(),
        department=payload.department.strip(),
        password_hash=hash_password(payload.password),
        role=payload.role.value,
    )
    db.add(user)
    db.commit()
    logger.info("Admin id=%s created user id=%s role=%s", admin.id, user.id, user.role)
    return user


@router.patch("/{user_id}", response_model=UserOut)
def update_user(
    user_id: int, payload: UserUpdate, db: Session = Depends(get_db), admin: User = Depends(admin_only)
):
    user = db.get(User, user_id)
    if not user:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "User not found")
    changes = payload.model_dump(exclude_unset=True)
    if user.id == admin.id and (
        changes.get("is_active") is False or ("role" in changes and changes["role"] != Role.admin)
    ):
        # Stops the last admin from locking everyone out.
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "You cannot deactivate or demote yourself")
    for field, value in changes.items():
        if value is not None:
            setattr(user, field, value.value if isinstance(value, Role) else value)
    db.commit()
    logger.info("Admin id=%s updated user id=%s fields=%s", admin.id, user.id, list(changes))
    return user
