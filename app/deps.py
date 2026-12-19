from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import AuthSession, User
from app.security import decode_access_token
from app.timeutil import utcnow

bearer = HTTPBearer(auto_error=False)


def _unauthorised() -> HTTPException:
    return HTTPException(status.HTTP_401_UNAUTHORIZED, "Not authenticated", headers={"WWW-Authenticate": "Bearer"})


def get_auth_context(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
    db: Session = Depends(get_db),
) -> tuple[User, AuthSession]:
    if credentials is None:
        raise _unauthorised()
    payload = decode_access_token(credentials.credentials)
    if payload is None:
        raise _unauthorised()
    session = db.get(AuthSession, payload["sid"])
    if session is None or session.revoked or session.expires_at <= utcnow():
        raise _unauthorised()
    user = db.get(User, int(payload["sub"]))
    if user is None or not user.is_active or user.id != session.user_id:
        raise _unauthorised()
    return user, session


def get_current_user(context: tuple[User, AuthSession] = Depends(get_auth_context)) -> User:
    return context[0]


def require_role(role: str):
    def checker(user: User = Depends(get_current_user)) -> User:
        if user.role != role:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Insufficient permissions")
        return user

    return checker


require_student = require_role("student")
require_lecturer = require_role("lecturer")
