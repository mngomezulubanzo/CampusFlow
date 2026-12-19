from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.access import (
    assessment_for_member,
    assessment_for_owner,
    enrolled_student_ids,
    is_enrolled,
    module_for_member,
    module_for_owner,
)
from app.audit import audit
from app.database import get_db
from app.deps import get_current_user, require_lecturer, require_student
from app.models import (
    Announcement,
    Assessment,
    Enrolment,
    Module,
    OfficialGrade,
    PracticeMark,
    User,
)
from app.notify import notify, notify_many
from app.schemas import (
    AnnouncementIn,
    AnnouncementOut,
    AssessmentIn,
    AssessmentOut,
    CatalogueOut,
    GradeOut,
    MarkIn,
    ModuleIn,
    ModuleOut,
    UserOut,
)
from app.timeutil import utcnow

router = APIRouter(tags=["academic"])


@router.post("/modules", response_model=ModuleOut, status_code=status.HTTP_201_CREATED)
def create_module(payload: ModuleIn, user: User = Depends(require_lecturer), db: Session = Depends(get_db)):
    if db.scalar(select(Module).where(Module.code == payload.code)) is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, "A module with this code already exists")
    module = Module(code=payload.code, name=payload.name.strip(), lecturer_id=user.id)
    db.add(module)
    db.flush()
    audit(db, user.id, "module_create", f"module={module.id}")
    db.commit()
    return module


@router.get("/modules", response_model=list[ModuleOut])
def my_modules(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if user.role == "lecturer":
        stmt = select(Module).where(Module.lecturer_id == user.id)
    else:
        stmt = select(Module).join(Enrolment, Enrolment.module_id == Module.id).where(Enrolment.student_id == user.id)
    return list(db.scalars(stmt.order_by(Module.code)))


@router.get("/modules/catalogue", response_model=list[CatalogueOut])
def catalogue(_: User = Depends(require_student), db: Session = Depends(get_db)):
    return list(db.scalars(select(Module).order_by(Module.code)))


@router.get("/modules/{module_id}", response_model=ModuleOut)
def get_module(module_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return module_for_member(db, module_id, user)


@router.post("/modules/{module_id}/enrol", status_code=status.HTTP_201_CREATED)
def enrol(module_id: int, user: User = Depends(require_student), db: Session = Depends(get_db)):
    module = db.get(Module, module_id)
    if module is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Module not found")
    if is_enrolled(db, module_id, user.id):
        raise HTTPException(status.HTTP_409_CONFLICT, "Already enrolled")
    db.add(Enrolment(module_id=module_id, student_id=user.id))
    audit(db, user.id, "enrol", f"module={module_id}")
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, "Already enrolled") from None
    return {"module_id": module_id, "enrolled": True}


@router.get("/modules/{module_id}/students", response_model=list[UserOut])
def module_students(module_id: int, user: User = Depends(require_lecturer), db: Session = Depends(get_db)):
    module_for_owner(db, module_id, user)
    stmt = select(User).join(Enrolment, Enrolment.student_id == User.id).where(Enrolment.module_id == module_id)
    return list(db.scalars(stmt.order_by(User.full_name)))


@router.post("/modules/{module_id}/assessments", response_model=AssessmentOut, status_code=status.HTTP_201_CREATED)
def create_assessment(
    module_id: int,
    payload: AssessmentIn,
    user: User = Depends(require_lecturer),
    db: Session = Depends(get_db),
):
    module = module_for_owner(db, module_id, user)
    used = db.scalar(select(func.coalesce(func.sum(Assessment.weight), 0.0)).where(Assessment.module_id == module_id))
    if used + payload.weight > 100.0 + 1e-9:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            f"Total assessment weighting cannot exceed 100% ({used:g}% already allocated)",
        )
    assessment = Assessment(
        module_id=module_id,
        title=payload.title.strip(),
        due_date=payload.due_date,
        weight=payload.weight,
        max_mark=payload.max_mark,
    )
    db.add(assessment)
    db.flush()
    notify_many(
        db,
        enrolled_student_ids(db, module_id),
        "assessment",
        f"New assessment in {module.code}: {assessment.title}, due {assessment.due_date:%Y-%m-%d}",
    )
    audit(db, user.id, "assessment_create", f"assessment={assessment.id}")
    db.commit()
    return assessment


@router.get("/modules/{module_id}/assessments", response_model=list[AssessmentOut])
def list_assessments(module_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    module_for_member(db, module_id, user)
    stmt = select(Assessment).where(Assessment.module_id == module_id).order_by(Assessment.due_date)
    return list(db.scalars(stmt))


@router.put("/assessments/{assessment_id}/grades/{student_id}", response_model=GradeOut)
def set_official_grade(
    assessment_id: int,
    student_id: int,
    payload: MarkIn,
    user: User = Depends(require_lecturer),
    db: Session = Depends(get_db),
):
    assessment, module = assessment_for_owner(db, assessment_id, user)
    if payload.mark > assessment.max_mark:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"Mark cannot exceed {assessment.max_mark:g}")
    if not is_enrolled(db, module.id, student_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Student not enrolled in this module")
    grade = db.scalar(
        select(OfficialGrade).where(
            OfficialGrade.assessment_id == assessment_id, OfficialGrade.student_id == student_id
        )
    )
    if grade is None:
        grade = OfficialGrade(assessment_id=assessment_id, student_id=student_id, mark=payload.mark, entered_by=user.id)
        db.add(grade)
    else:
        grade.mark = payload.mark
        grade.entered_by = user.id
        grade.updated_at = utcnow()
    notify(db, student_id, "result", f"Result posted for {module.code}: {assessment.title}")
    audit(db, user.id, "grade_set", f"assessment={assessment_id} student={student_id}")
    db.commit()
    return GradeOut(assessment_id=assessment_id, student_id=student_id, mark=payload.mark)


@router.get("/assessments/{assessment_id}/grades", response_model=list[GradeOut])
def list_official_grades(assessment_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    assessment, _ = assessment_for_member(db, assessment_id, user)
    stmt = select(OfficialGrade).where(OfficialGrade.assessment_id == assessment.id)
    if user.role == "student":
        stmt = stmt.where(OfficialGrade.student_id == user.id)
    rows = db.scalars(stmt)
    return [GradeOut(assessment_id=g.assessment_id, student_id=g.student_id, mark=g.mark) for g in rows]


@router.put("/assessments/{assessment_id}/practice", response_model=GradeOut)
def set_practice_mark(
    assessment_id: int,
    payload: MarkIn,
    user: User = Depends(require_student),
    db: Session = Depends(get_db),
):
    assessment, _ = assessment_for_member(db, assessment_id, user)
    if payload.mark > assessment.max_mark:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"Mark cannot exceed {assessment.max_mark:g}")
    row = db.scalar(
        select(PracticeMark).where(PracticeMark.assessment_id == assessment_id, PracticeMark.student_id == user.id)
    )
    if row is None:
        db.add(PracticeMark(assessment_id=assessment_id, student_id=user.id, mark=payload.mark))
    else:
        row.mark = payload.mark
        row.updated_at = utcnow()
    db.commit()
    return GradeOut(assessment_id=assessment_id, student_id=user.id, mark=payload.mark)


@router.get("/assessments/{assessment_id}/practice", response_model=list[GradeOut])
def get_practice_mark(assessment_id: int, user: User = Depends(require_student), db: Session = Depends(get_db)):
    assessment, _ = assessment_for_member(db, assessment_id, user)
    rows = db.scalars(
        select(PracticeMark).where(PracticeMark.assessment_id == assessment.id, PracticeMark.student_id == user.id)
    )
    return [GradeOut(assessment_id=r.assessment_id, student_id=r.student_id, mark=r.mark) for r in rows]


@router.post("/modules/{module_id}/announcements", response_model=AnnouncementOut, status_code=status.HTTP_201_CREATED)
def create_announcement(
    module_id: int,
    payload: AnnouncementIn,
    user: User = Depends(require_lecturer),
    db: Session = Depends(get_db),
):
    module = module_for_owner(db, module_id, user)
    announcement = Announcement(
        module_id=module_id, author_id=user.id, title=payload.title.strip(), body=payload.body.strip()
    )
    db.add(announcement)
    db.flush()
    notify_many(db, enrolled_student_ids(db, module_id), "announcement", f"{module.code}: {announcement.title}")
    audit(db, user.id, "announcement_create", f"announcement={announcement.id}")
    db.commit()
    return announcement


@router.get("/modules/{module_id}/announcements", response_model=list[AnnouncementOut])
def list_announcements(module_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    module_for_member(db, module_id, user)
    stmt = select(Announcement).where(Announcement.module_id == module_id).order_by(Announcement.created_at.desc())
    return list(db.scalars(stmt))
