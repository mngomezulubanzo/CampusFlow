from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.models import Assessment, Module, OfficialGrade, PracticeMark


def _summarise(module: Module, assessments: list[Assessment], marks: dict[int, float]) -> dict:
    graded_weight = 0.0
    contribution = 0.0
    graded_count = 0
    for assessment in assessments:
        mark = marks.get(assessment.id)
        if mark is None:
            continue
        graded_weight += assessment.weight
        contribution += (mark / assessment.max_mark) * assessment.weight
        graded_count += 1
    average = round(contribution / graded_weight * 100, 2) if graded_weight > 0 else None
    return {
        "module_id": module.id,
        "code": module.code,
        "name": module.name,
        "total_assessments": len(assessments),
        "graded_assessments": graded_count,
        "weight_total": round(sum(a.weight for a in assessments), 2),
        "weight_graded": round(graded_weight, 2),
        "current_average": average,
        "points_earned": round(contribution, 2),
        "at_risk": average is not None and average < settings.at_risk_threshold,
    }


def module_summary(db: Session, module: Module, student_id: int, practice: bool = False) -> dict:
    assessments = list(db.scalars(select(Assessment).where(Assessment.module_id == module.id)))
    ids = [a.id for a in assessments]
    marks: dict[int, float] = {}
    if ids:
        model = PracticeMark if practice else OfficialGrade
        rows = db.execute(
            select(model.assessment_id, model.mark).where(model.assessment_id.in_(ids), model.student_id == student_id)
        )
        marks = {assessment_id: mark for assessment_id, mark in rows}
    return _summarise(module, assessments, marks)
