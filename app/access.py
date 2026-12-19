from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Assessment, Enrolment, Module, User


def _not_found(what: str) -> HTTPException:
    return HTTPException(status.HTTP_404_NOT_FOUND, f"{what} not found")


def module_for_member(db: Session, module_id: int, user: User) -> Module:
    module = db.get(Module, module_id)
    if module is None:
        raise _not_found("Module")
    if user.role == "lecturer" and module.lecturer_id == user.id:
        return module
    if user.role == "student" and is_enrolled(db, module_id, user.id):
        return module
    raise _not_found("Module")


def module_for_owner(db: Session, module_id: int, user: User) -> Module:
    module = db.get(Module, module_id)
    if module is None or user.role != "lecturer" or module.lecturer_id != user.id:
        raise _not_found("Module")
    return module


def is_enrolled(db: Session, module_id: int, student_id: int) -> bool:
    stmt = select(Enrolment.id).where(Enrolment.module_id == module_id, Enrolment.student_id == student_id)
    return db.execute(stmt).first() is not None


def assessment_for_member(db: Session, assessment_id: int, user: User) -> tuple[Assessment, Module]:
    assessment = db.get(Assessment, assessment_id)
    if assessment is None:
        raise _not_found("Assessment")
    try:
        module = module_for_member(db, assessment.module_id, user)
    except HTTPException:
        raise _not_found("Assessment") from None
    return assessment, module


def assessment_for_owner(db: Session, assessment_id: int, user: User) -> tuple[Assessment, Module]:
    assessment = db.get(Assessment, assessment_id)
    if assessment is None:
        raise _not_found("Assessment")
    try:
        module = module_for_owner(db, assessment.module_id, user)
    except HTTPException:
        raise _not_found("Assessment") from None
    return assessment, module


def enrolled_student_ids(db: Session, module_id: int) -> list[int]:
    stmt = select(Enrolment.student_id).where(Enrolment.module_id == module_id)
    return [row[0] for row in db.execute(stmt).all()]
