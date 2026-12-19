from datetime import timedelta

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.deps import require_lecturer, require_student
from app.grades import module_summary
from app.models import Assessment, Enrolment, Module, OfficialGrade, User
from app.timeutil import utcnow

router = APIRouter(prefix="/dashboard", tags=["dashboard"])


@router.get("/student")
def student_dashboard(user: User = Depends(require_student), db: Session = Depends(get_db)):
    modules = list(
        db.scalars(
            select(Module).join(Enrolment, Enrolment.module_id == Module.id).where(Enrolment.student_id == user.id)
        )
    )
    summaries = []
    for module in modules:
        official = module_summary(db, module, user.id)
        practice = module_summary(db, module, user.id, practice=True)
        official["practice_average"] = practice["current_average"]
        summaries.append(official)
    averages = [s["current_average"] for s in summaries if s["current_average"] is not None]
    horizon = utcnow() + timedelta(days=14)
    graded_ids = select(OfficialGrade.assessment_id).where(OfficialGrade.student_id == user.id)
    module_ids = [m.id for m in modules]
    upcoming = []
    if module_ids:
        stmt = (
            select(Assessment, Module.code)
            .join(Module, Module.id == Assessment.module_id)
            .where(
                Assessment.module_id.in_(module_ids),
                Assessment.due_date >= utcnow(),
                Assessment.due_date <= horizon,
                Assessment.id.not_in(graded_ids),
            )
            .order_by(Assessment.due_date)
        )
        upcoming = [
            {"assessment_id": a.id, "module_code": code, "title": a.title, "due_date": a.due_date, "weight": a.weight}
            for a, code in db.execute(stmt)
        ]
    return {
        "modules": summaries,
        "overall_average": round(sum(averages) / len(averages), 2) if averages else None,
        "at_risk_modules": [s["code"] for s in summaries if s["at_risk"]],
        "at_risk_threshold": settings.at_risk_threshold,
        "upcoming_deadlines": upcoming,
    }


@router.get("/lecturer")
def lecturer_dashboard(user: User = Depends(require_lecturer), db: Session = Depends(get_db)):
    modules = list(db.scalars(select(Module).where(Module.lecturer_id == user.id).order_by(Module.code)))
    result = []
    for module in modules:
        students = db.scalar(select(func.count()).select_from(Enrolment).where(Enrolment.module_id == module.id))
        assessments = list(db.scalars(select(Assessment).where(Assessment.module_id == module.id)))
        ids = [a.id for a in assessments]
        graded = 0
        if ids:
            graded = db.scalar(
                select(func.count()).select_from(OfficialGrade).where(OfficialGrade.assessment_id.in_(ids))
            )
        result.append(
            {
                "module_id": module.id,
                "code": module.code,
                "name": module.name,
                "enrolled_students": students,
                "assessments": len(assessments),
                "weight_allocated": round(sum(a.weight for a in assessments), 2),
                "grades_entered": graded,
                "expected_grades": students * len(assessments),
            }
        )
    return {"modules": result}
