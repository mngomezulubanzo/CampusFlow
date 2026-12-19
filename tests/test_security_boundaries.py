from sqlalchemy import select

from app.models import AuditLog, OfficialGrade
from tests.conftest import create_assessment


def graded_setup(client, lecturer, enrolled, student, mark=70):
    assessment = create_assessment(client, lecturer, enrolled["id"], weight=50).json()
    client.put(f"/assessments/{assessment['id']}/grades/{student.id}", json={"mark": mark}, headers=lecturer.headers)
    return assessment


def test_anonymous_users_are_rejected_everywhere(client, module):
    endpoints = [
        ("get", "/modules"),
        ("post", "/modules"),
        ("get", f"/modules/{module['id']}"),
        ("get", f"/modules/{module['id']}/assessments"),
        ("get", "/notifications"),
        ("get", "/dashboard/student"),
        ("get", "/dashboard/lecturer"),
    ]
    for method, url in endpoints:
        assert getattr(client, method)(url).status_code == 401, (method, url)


def test_student_cannot_use_lecturer_endpoints(client, module, enrolled, student, lecturer):
    assessment = create_assessment(client, lecturer, enrolled["id"]).json()
    assert client.post("/modules", json={"code": "HACK1", "name": "x"}, headers=student.headers).status_code == 403
    assert create_assessment(client, student, module["id"]).status_code == 403
    assert client.get(f"/modules/{module['id']}/students", headers=student.headers).status_code == 403
    assert (
        client.post(
            f"/modules/{module['id']}/announcements", json={"title": "x", "body": "y"}, headers=student.headers
        ).status_code
        == 403
    )
    assert client.get("/dashboard/lecturer", headers=student.headers).status_code == 403
    url = f"/assessments/{assessment['id']}/grades/{student.id}"
    assert client.put(url, json={"mark": 100}, headers=student.headers).status_code == 403


def test_lecturer_cannot_use_student_endpoints(client, module, lecturer):
    assert client.post(f"/modules/{module['id']}/enrol", headers=lecturer.headers).status_code == 403
    assert client.get("/modules/catalogue", headers=lecturer.headers).status_code == 403
    assert client.get("/dashboard/student", headers=lecturer.headers).status_code == 403


def test_student_cannot_alter_official_grades(client, db, lecturer, enrolled, student):
    assessment = graded_setup(client, lecturer, enrolled, student, mark=60)
    url = f"/assessments/{assessment['id']}/grades/{student.id}"
    assert client.put(url, json={"mark": 100}, headers=student.headers).status_code == 403
    assert (
        client.put(f"/assessments/{assessment['id']}/practice", json={"mark": 100}, headers=student.headers).status_code
        == 200
    )
    grade = db.scalar(select(OfficialGrade).where(OfficialGrade.student_id == student.id))
    assert grade.mark == 60


def test_other_lecturer_cannot_touch_module(client, module, lecturer, other_lecturer, enrolled, student):
    assessment = create_assessment(client, lecturer, module["id"]).json()
    headers = other_lecturer.headers
    assert client.get(f"/modules/{module['id']}", headers=headers).status_code == 404
    assert client.get(f"/modules/{module['id']}/students", headers=headers).status_code == 404
    assert client.get(f"/modules/{module['id']}/assessments", headers=headers).status_code == 404
    assert create_assessment(client, other_lecturer, module["id"]).status_code == 404
    assert (
        client.post(
            f"/modules/{module['id']}/announcements", json={"title": "x", "body": "y"}, headers=headers
        ).status_code
        == 404
    )
    url = f"/assessments/{assessment['id']}/grades/{student.id}"
    assert client.put(url, json={"mark": 100}, headers=headers).status_code == 404
    assert client.get(f"/assessments/{assessment['id']}/grades", headers=headers).status_code == 404


def test_unenrolled_student_cannot_see_module_data(client, module, lecturer, other_student):
    assessment = create_assessment(client, lecturer, module["id"]).json()
    headers = other_student.headers
    assert client.get(f"/modules/{module['id']}", headers=headers).status_code == 404
    assert client.get(f"/modules/{module['id']}/assessments", headers=headers).status_code == 404
    assert client.get(f"/modules/{module['id']}/announcements", headers=headers).status_code == 404
    assert client.get(f"/assessments/{assessment['id']}/grades", headers=headers).status_code == 404
    assert client.put(f"/assessments/{assessment['id']}/practice", json={"mark": 5}, headers=headers).status_code == 404


def test_student_only_sees_own_official_grades(client, lecturer, enrolled, student, other_student):
    client.post(f"/modules/{enrolled['id']}/enrol", headers=other_student.headers)
    assessment = create_assessment(client, lecturer, enrolled["id"], weight=50).json()
    client.put(f"/assessments/{assessment['id']}/grades/{student.id}", json={"mark": 90}, headers=lecturer.headers)
    client.put(
        f"/assessments/{assessment['id']}/grades/{other_student.id}", json={"mark": 30}, headers=lecturer.headers
    )
    mine = client.get(f"/assessments/{assessment['id']}/grades", headers=student.headers).json()
    theirs = client.get(f"/assessments/{assessment['id']}/grades", headers=other_student.headers).json()
    assert [g["mark"] for g in mine] == [90] and mine[0]["student_id"] == student.id
    assert [g["mark"] for g in theirs] == [30] and theirs[0]["student_id"] == other_student.id
    everyone = client.get(f"/assessments/{assessment['id']}/grades", headers=lecturer.headers).json()
    assert len(everyone) == 2


def test_students_dashboards_are_isolated(client, lecturer, enrolled, student, other_student):
    client.post(f"/modules/{enrolled['id']}/enrol", headers=other_student.headers)
    assessment = create_assessment(client, lecturer, enrolled["id"], weight=100).json()
    client.put(f"/assessments/{assessment['id']}/grades/{student.id}", json={"mark": 95}, headers=lecturer.headers)
    other = client.get("/dashboard/student", headers=other_student.headers).json()
    assert other["modules"][0]["current_average"] is None
    assert other["overall_average"] is None


def test_lecturer_cannot_grade_student_who_is_not_enrolled(client, lecturer, module, other_student):
    assessment = create_assessment(client, lecturer, module["id"]).json()
    url = f"/assessments/{assessment['id']}/grades/{other_student.id}"
    assert client.put(url, json={"mark": 50}, headers=lecturer.headers).status_code == 404


def test_lecturer_cannot_grade_another_lecturers_assessment_by_id_guessing(
    client, lecturer, other_lecturer, enrolled, student
):
    assessment = create_assessment(client, lecturer, enrolled["id"]).json()
    url = f"/assessments/{assessment['id']}/grades/{student.id}"
    assert client.put(url, json={"mark": 99}, headers=other_lecturer.headers).status_code == 404


def test_unknown_ids_return_404_not_500(client, lecturer, student):
    assert client.get("/modules/99999", headers=lecturer.headers).status_code == 404
    assert client.get("/modules/99999/assessments", headers=student.headers).status_code == 404
    assert client.put("/assessments/99999/grades/1", json={"mark": 1}, headers=lecturer.headers).status_code == 404
    assert client.post("/notifications/99999/read", headers=student.headers).status_code == 404


def test_cannot_read_another_users_notification(client, lecturer, enrolled, student, other_student):
    client.post(
        f"/modules/{enrolled['id']}/announcements", json={"title": "Hi", "body": "Hello"}, headers=lecturer.headers
    )
    note = client.get("/notifications", headers=student.headers).json()[0]
    assert client.post(f"/notifications/{note['id']}/read", headers=other_student.headers).status_code == 404
    assert client.get("/notifications", headers=other_student.headers).json() == []


def test_revoked_session_cannot_reach_data(client, enrolled, student):
    assert client.get("/dashboard/student", headers=student.headers).status_code == 200
    client.post("/auth/logout", headers=student.headers)
    assert client.get("/dashboard/student", headers=student.headers).status_code == 401


def test_sensitive_actions_are_audited(client, db, lecturer, enrolled, student):
    graded_setup(client, lecturer, enrolled, student)
    actions = {row.action for row in db.scalars(select(AuditLog))}
    assert {"module_create", "enrol", "assessment_create", "grade_set"} <= actions


def test_practice_marks_are_private_to_their_student(client, lecturer, enrolled, student, other_student):
    client.post(f"/modules/{enrolled['id']}/enrol", headers=other_student.headers)
    assessment = create_assessment(client, lecturer, enrolled["id"], weight=50).json()
    url = f"/assessments/{assessment['id']}/practice"
    client.put(url, json={"mark": 88}, headers=student.headers)
    assert [m["mark"] for m in client.get(url, headers=student.headers).json()] == [88]
    assert client.get(url, headers=other_student.headers).json() == []
    assert client.get(url, headers=lecturer.headers).status_code == 403
