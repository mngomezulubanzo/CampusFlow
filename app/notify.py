from sqlalchemy.orm import Session

from app.models import Notification


def notify(db: Session, user_id: int, kind: str, message: str) -> None:
    db.add(Notification(user_id=user_id, kind=kind, message=message[:300]))


def notify_many(db: Session, user_ids: list[int], kind: str, message: str) -> None:
    for user_id in user_ids:
        notify(db, user_id, kind, message)
