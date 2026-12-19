from datetime import timedelta

from sqlalchemy import select

from app.config import settings
from app.models import AuditLog, User
from app.ratelimit import reset_rate_limits
from app.timeutil import utcnow
from tests.conftest import PASSWORD


def register(client, email="new@campus.example.com", password=PASSWORD, role="student"):
    return client.post(
        "/auth/register", json={"email": email, "password": password, "full_name": "New User", "role": role}
    )


def test_register_and_login(client):
    response = register(client)
    assert response.status_code == 201
    body = response.json()
    assert body["email"] == "new@campus.example.com"
    assert "password" not in body and "password_hash" not in body
    login = client.post("/auth/login", json={"email": "new@campus.example.com", "password": PASSWORD})
    assert login.status_code == 200
    assert set(login.json()) == {"access_token", "refresh_token", "token_type"}


def test_password_is_stored_as_argon2id(client, db):
    register(client)
    user = db.scalar(select(User).where(User.email == "new@campus.example.com"))
    assert user.password_hash.startswith("$argon2id$")
    assert PASSWORD not in user.password_hash


def test_email_is_case_insensitive(client):
    register(client, email="Mixed.Case@Campus.Example.com")
    login = client.post("/auth/login", json={"email": "mixed.case@campus.example.com", "password": PASSWORD})
    assert login.status_code == 200


def test_duplicate_email_rejected(client):
    assert register(client).status_code == 201
    assert register(client).status_code == 409


def test_weak_passwords_rejected(client):
    assert register(client, password="short1").status_code == 422
    assert register(client, password="onlyletterslong").status_code == 422
    assert register(client, password="1234567890123").status_code == 422


def test_invalid_role_rejected(client):
    assert register(client, role="admin").status_code == 422


def test_wrong_password_and_unknown_email_look_identical(client):
    register(client)
    wrong = client.post("/auth/login", json={"email": "new@campus.example.com", "password": "WrongPass123"})
    unknown = client.post("/auth/login", json={"email": "ghost@campus.example.com", "password": "WrongPass123"})
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json()


def test_lockout_after_repeated_failures(client):
    register(client)
    for _ in range(settings.max_failed_logins):
        bad = client.post("/auth/login", json={"email": "new@campus.example.com", "password": "WrongPass123"})
        assert bad.status_code == 401
    locked = client.post("/auth/login", json={"email": "new@campus.example.com", "password": PASSWORD})
    assert locked.status_code == 423


def test_lockout_expires(client, db):
    register(client)
    for _ in range(settings.max_failed_logins):
        client.post("/auth/login", json={"email": "new@campus.example.com", "password": "WrongPass123"})
    user = db.scalar(select(User).where(User.email == "new@campus.example.com"))
    user.locked_until = utcnow() - timedelta(seconds=1)
    db.commit()
    assert client.post("/auth/login", json={"email": "new@campus.example.com", "password": PASSWORD}).status_code == 200


def test_protected_route_requires_token(client):
    assert client.get("/auth/me").status_code == 401
    assert client.get("/auth/me", headers={"Authorization": "Bearer not.a.token"}).status_code == 401


def test_me_returns_current_user(client, student):
    response = client.get("/auth/me", headers=student.headers)
    assert response.status_code == 200
    assert response.json()["email"] == student.email


def test_tampered_token_rejected(client, student):
    parts = student.access.split(".")
    forged = ".".join([parts[0], parts[1], parts[2][:-3] + "abc"])
    assert client.get("/auth/me", headers={"Authorization": f"Bearer {forged}"}).status_code == 401


def test_refresh_rotates_tokens(client, student):
    first = client.post("/auth/refresh", json={"refresh_token": student.refresh})
    assert first.status_code == 200
    new_refresh = first.json()["refresh_token"]
    assert new_refresh != student.refresh
    second = client.post("/auth/refresh", json={"refresh_token": new_refresh})
    assert second.status_code == 200


def test_refresh_token_reuse_revokes_session(client, student, db):
    rotated = client.post("/auth/refresh", json={"refresh_token": student.refresh}).json()
    replay = client.post("/auth/refresh", json={"refresh_token": student.refresh})
    assert replay.status_code == 401
    assert client.post("/auth/refresh", json={"refresh_token": rotated["refresh_token"]}).status_code == 401
    assert client.get("/auth/me", headers=student.headers).status_code == 401
    actions = [row.action for row in db.scalars(select(AuditLog))]
    assert "refresh_reuse_detected" in actions


def test_logout_revokes_access_token(client, student):
    assert client.get("/auth/me", headers=student.headers).status_code == 200
    assert client.post("/auth/logout", headers=student.headers).status_code == 204
    assert client.get("/auth/me", headers=student.headers).status_code == 401
    assert client.post("/auth/refresh", json={"refresh_token": student.refresh}).status_code == 401


def test_login_rate_limit(client):
    register(client)
    reset_rate_limits()
    settings.auth_rate_limit = 3
    statuses = [
        client.post("/auth/login", json={"email": "new@campus.example.com", "password": PASSWORD}).status_code
        for _ in range(5)
    ]
    assert statuses[:3] == [200, 200, 200]
    assert statuses[3:] == [429, 429]


def test_security_headers_present(client):
    response = client.get("/health")
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "DENY"
    assert response.headers["cache-control"] == "no-store"


def test_audit_log_records_auth_events(client, db):
    register(client)
    client.post("/auth/login", json={"email": "new@campus.example.com", "password": "WrongPass123"})
    client.post("/auth/login", json={"email": "new@campus.example.com", "password": PASSWORD})
    actions = [row.action for row in db.scalars(select(AuditLog))]
    assert {"register", "login_failed", "login"} <= set(actions)
