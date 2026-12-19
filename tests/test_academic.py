from datetime import UTC, datetime, timedelta

import pytest

from tests.conftest import create_assessment


def test_lecturer_creates_module_and_code_is_uppercased(client, lecturer):
    response = client.post("/modules", json={"code": "wede5020", "name": "Web Development"}, headers=lecturer.headers)
    assert response.status_code == 201
    assert response.json()["code"] == "WEDE5020"
    again = client.post("/modules", json={"code": "WEDE5020", "name": "Duplicate"}, headers=lecturer.headers)
    assert again.status_code == 409


def test_student_enrols_once(client, module, student):
    assert client.post(f"/modules/{module['id']}/enrol", headers=student.headers).status_code == 201
    assert client.post(f"/modules/{module['id']}/enrol", headers=student.headers).status_code == 409
    mine = client.get("/modules", headers=student.headers).json()
    assert [m["code"] for m in mine] == ["PROG6112"]


def test_catalogue_lists_modules_for_students(client, module, student):
    response = client.get("/modules/catalogue", headers=student.headers)
    assert response.status_code == 200
    assert response.json()[0]["code"] == "PROG6112"


def test_assessment_weighting_cannot_exceed_100(client, lecturer, module):
    assert create_assessment(client, lecturer, module["id"], "A", weight=60).status_code == 201
    assert create_assessment(client, lecturer, module["id"], "B", weight=40).status_code == 201
    over = create_assessment(client, lecturer, module["id"], "C", weight=0.5)
    assert over.status_code == 422
    assert "100%" in over.json()["detail"]


@pytest.mark.parametrize("weight,max_mark", [(0, 100), (-5, 100), (101, 100), (10, 0), (10, -1)])
def test_assessment_validation(client, lecturer, module, weight, max_mark):
    response = create_assessment(client, lecturer, module["id"], weight=weight, max_mark=max_mark)
    assert response.status_code == 422


def test_official_mark_cannot_exceed_maximum_or_be_negative(client, lecturer, enrolled, student):
    assessment = create_assessment(client, lecturer, enrolled["id"], max_mark=50).json()
    url = f"/assessments/{assessment['id']}/grades/{student.id}"
    assert client.put(url, json={"mark": 51}, headers=lecturer.headers).status_code == 422
    assert client.put(url, json={"mark": -1}, headers=lecturer.headers).status_code == 422
    assert client.put(url, json={"mark": 50}, headers=lecturer.headers).status_code == 200


def test_weighted_average_uses_graded_weight_only(client, lecturer, enrolled, student):
    test = create_assessment(client, lecturer, enrolled["id"], "Test", weight=40, max_mark=50).json()
    exam = create_assessment(client, lecturer, enrolled["id"], "Exam", weight=60, max_mark=100).json()
    client.put(f"/assessments/{test['id']}/grades/{student.id}", json={"mark": 40}, headers=lecturer.headers)
    dashboard = client.get("/dashboard/student", headers=student.headers).json()
    summary = dashboard["modules"][0]
    assert summary["current_average"] == 80.0
    assert summary["weight_graded"] == 40.0
    assert summary["weight_total"] == 100.0
    assert summary["points_earned"] == 32.0
    client.put(f"/assessments/{exam['id']}/grades/{student.id}", json={"mark": 50}, headers=lecturer.headers)
    summary = client.get("/dashboard/student", headers=student.headers).json()["modules"][0]
    assert summary["current_average"] == 62.0
    assert summary["graded_assessments"] == 2


def test_practice_marks_never_change_official_average(client, lecturer, enrolled, student):
    test = create_assessment(client, lecturer, enrolled["id"], weight=100, max_mark=100).json()
    client.put(f"/assessments/{test['id']}/grades/{student.id}", json={"mark": 70}, headers=lecturer.headers)
    client.put(f"/assessments/{test['id']}/practice", json={"mark": 100}, headers=student.headers)
    summary = client.get("/dashboard/student", headers=student.headers).json()["modules"][0]
    assert summary["current_average"] == 70.0
    assert summary["practice_average"] == 100.0


def test_at_risk_flag_uses_threshold(client, lecturer, enrolled, student):
    test = create_assessment(client, lecturer, enrolled["id"], weight=100, max_mark=100).json()
    client.put(f"/assessments/{test['id']}/grades/{student.id}", json={"mark": 45}, headers=lecturer.headers)
    dashboard = client.get("/dashboard/student", headers=student.headers).json()
    assert dashboard["at_risk_modules"] == ["PROG6112"]
    assert dashboard["overall_average"] == 45.0


def test_upcoming_deadlines_exclude_graded_and_far_dates(client, lecturer, enrolled, student):
    soon = (datetime.now(UTC) + timedelta(days=3)).isoformat()
    later = (datetime.now(UTC) + timedelta(days=60)).isoformat()
    near = create_assessment(client, lecturer, enrolled["id"], "Soon", weight=20, due=soon).json()
    create_assessment(client, lecturer, enrolled["id"], "Later", weight=20, due=later)
    titles = [
        d["title"] for d in client.get("/dashboard/student", headers=student.headers).json()["upcoming_deadlines"]
    ]
    assert titles == ["Soon"]
    client.put(f"/assessments/{near['id']}/grades/{student.id}", json={"mark": 50}, headers=lecturer.headers)
    assert client.get("/dashboard/student", headers=student.headers).json()["upcoming_deadlines"] == []


def test_lecturer_dashboard_counts(client, lecturer, enrolled, student):
    test = create_assessment(client, lecturer, enrolled["id"], weight=30).json()
    client.put(f"/assessments/{test['id']}/grades/{student.id}", json={"mark": 60}, headers=lecturer.headers)
    row = client.get("/dashboard/lecturer", headers=lecturer.headers).json()["modules"][0]
    assert row["enrolled_students"] == 1
    assert row["assessments"] == 1
    assert row["weight_allocated"] == 30.0
    assert row["grades_entered"] == 1
    assert row["expected_grades"] == 1


def test_announcement_notifies_enrolled_students_only(client, lecturer, enrolled, student, other_student):
    response = client.post(
        f"/modules/{enrolled['id']}/announcements",
        json={"title": "Test date", "body": "The first test is on Friday."},
        headers=lecturer.headers,
    )
    assert response.status_code == 201
    mine = client.get("/notifications", headers=student.headers).json()
    assert any(n["kind"] == "announcement" and "Test date" in n["message"] for n in mine)
    assert client.get("/notifications", headers=other_student.headers).json() == []


def test_grade_and_assessment_notifications(client, lecturer, enrolled, student):
    assessment = create_assessment(client, lecturer, enrolled["id"], "Test 1").json()
    client.put(f"/assessments/{assessment['id']}/grades/{student.id}", json={"mark": 55}, headers=lecturer.headers)
    kinds = {n["kind"] for n in client.get("/notifications", headers=student.headers).json()}
    assert {"assessment", "result"} <= kinds


def test_mark_notification_read(client, lecturer, enrolled, student):
    client.post(
        f"/modules/{enrolled['id']}/announcements", json={"title": "Hi", "body": "Hello"}, headers=lecturer.headers
    )
    note = client.get("/notifications", headers=student.headers).json()[0]
    assert note["is_read"] is False
    read = client.post(f"/notifications/{note['id']}/read", headers=student.headers)
    assert read.status_code == 200 and read.json()["is_read"] is True
