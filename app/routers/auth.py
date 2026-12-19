from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.audit import audit
from app.config import settings
from app.database import get_db
from app.deps import get_auth_context, get_current_user
from app.models import AuthSession, User
from app.ratelimit import auth_rate_limit
from app.schemas import LoginIn, RefreshIn, RegisterIn, TokenOut, UserOut
from app.security import (
    DUMMY_HASH,
    create_access_token,
    hash_password,
    hash_refresh_token,
    needs_rehash,
    new_refresh_token,
    new_session_id,
    verify_password,
)
from app.timeutil import utcnow

router = APIRouter(prefix="/auth", tags=["auth"])


def _issue_tokens(db: Session, user: User) -> TokenOut:
    refresh = new_refresh_token()
    session = AuthSession(
        id=new_session_id(),
        user_id=user.id,
        refresh_hash=hash_refresh_token(refresh),
        expires_at=utcnow() + timedelta(days=settings.refresh_ttl_days),
    )
    db.add(session)
    db.flush()
    return TokenOut(access_token=create_access_token(user.id, session.id), refresh_token=refresh)


@router.post(
    "/register", response_model=UserOut, status_code=status.HTTP_201_CREATED, dependencies=[Depends(auth_rate_limit)]
)
def register(payload: RegisterIn, db: Session = Depends(get_db)):
    existing = db.scalar(select(User).where(User.email == payload.email))
    if existing is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, "An account with this email already exists")
    user = User(
        email=payload.email,
        password_hash=hash_password(payload.password),
        full_name=payload.full_name.strip(),
        role=payload.role,
    )
    db.add(user)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, "An account with this email already exists") from None
    audit(db, user.id, "register", f"role={user.role}")
    db.commit()
    return user


@router.post("/login", response_model=TokenOut, dependencies=[Depends(auth_rate_limit)])
def login(payload: LoginIn, db: Session = Depends(get_db)):
    user = db.scalar(select(User).where(User.email == payload.email))
    if user is None:
        verify_password(payload.password, DUMMY_HASH)
        audit(db, None, "login_failed", "unknown account")
        db.commit()
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid email or password")
    now = utcnow()
    if user.locked_until is not None and user.locked_until > now:
        audit(db, user.id, "login_blocked", "account locked")
        db.commit()
        raise HTTPException(status.HTTP_423_LOCKED, "Account temporarily locked, try again later")
    if not user.is_active or not verify_password(payload.password, user.password_hash):
        user.failed_attempts += 1
        if user.failed_attempts >= settings.max_failed_logins:
            user.locked_until = now + timedelta(minutes=settings.lockout_minutes)
            user.failed_attempts = 0
            audit(db, user.id, "account_locked", f"minutes={settings.lockout_minutes}")
        audit(db, user.id, "login_failed", "bad credentials")
        db.commit()
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid email or password")
    user.failed_attempts = 0
    user.locked_until = None
    if needs_rehash(user.password_hash):
        user.password_hash = hash_password(payload.password)
    tokens = _issue_tokens(db, user)
    audit(db, user.id, "login", "")
    db.commit()
    return tokens


@router.post("/refresh", response_model=TokenOut, dependencies=[Depends(auth_rate_limit)])
def refresh(payload: RefreshIn, db: Session = Depends(get_db)):
    token_hash = hash_refresh_token(payload.refresh_token)
    session = db.scalar(select(AuthSession).where(AuthSession.refresh_hash == token_hash))
    if session is None:
        reused = db.scalar(select(AuthSession).where(AuthSession.previous_hash == token_hash))
        if reused is not None:
            reused.revoked = True
            audit(db, reused.user_id, "refresh_reuse_detected", f"session={reused.id}")
            db.commit()
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid refresh token")
    user = db.get(User, session.user_id)
    if session.revoked or session.expires_at <= utcnow() or user is None or not user.is_active:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid refresh token")
    new_token = new_refresh_token()
    session.previous_hash = session.refresh_hash
    session.refresh_hash = hash_refresh_token(new_token)
    audit(db, user.id, "token_refresh", "")
    db.commit()
    return TokenOut(access_token=create_access_token(user.id, session.id), refresh_token=new_token)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(context=Depends(get_auth_context), db: Session = Depends(get_db)):
    user, session = context
    session.revoked = True
    audit(db, user.id, "logout", "")
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/me", response_model=UserOut)
def me(user: User = Depends(get_current_user)):
    return user
