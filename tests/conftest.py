import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.config import settings
from app.database import Base, get_db, make_engine
from app.main import app
from app.ratelimit import reset_rate_limits

PASSWORD = "CorrectHorse42"


@pytest.fixture()
def db_session_factory():
    engine = make_engine("sqlite://", poolclass=StaticPool)
    Base.metadata.create_all(bind=engine)
    yield sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    engine.dispose()


@pytest.fixture()
def client(db_session_factory, tmp_path):
    def override_get_db():
        db = db_session_factory()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    reset_rate_limits()
    original = (settings.auth_rate_limit, settings.max_failed_logins, settings.at_risk_threshold)
    settings.auth_rate_limit = 1000
    original_upload_dir = settings.upload_dir
    settings.upload_dir = str(tmp_path / "uploads")
    yield TestClient(app)
    settings.auth_rate_limit, settings.max_failed_logins, settings.at_risk_threshold = original
    settings.upload_dir = original_upload_dir
    app.dependency_overrides.clear()


@pytest.fixture()
def db(db_session_factory):
    session = db_session_factory()
    yield session
    session.close()


class Account:
    def __init__(self, client, data, tokens):
        self.id = data["id"]
        self.email = data["email"]
        self.role = data["role"]
        self.access = tokens["access_token"]
        self.refresh = tokens["refresh_token"]
        self.headers = {"Authorization": f"Bearer {self.access}"}


@pytest.fixture()
def make_account(client):
    def factory(role, email):
        registered = client.post(
            "/auth/register",
            json={"email": email, "password": PASSWORD, "full_name": email.split("@")[0], "role": role},
        )
        assert registered.status_code == 201, registered.text
        tokens = client.post("/auth/login", json={"email": email, "password": PASSWORD})
        assert tokens.status_code == 200, tokens.text
        return Account(client, registered.json(), tokens.json())

    return factory


@pytest.fixture()
def lecturer(make_account):
    return make_account("lecturer", "lecturer.a@campus.example.com")


@pytest.fixture()
def other_lecturer(make_account):
    return make_account("lecturer", "lecturer.b@campus.example.com")


@pytest.fixture()
def student(make_account):
    return make_account("student", "student.a@campus.example.com")


@pytest.fixture()
def other_student(make_account):
    return make_account("student", "student.b@campus.example.com")


@pytest.fixture()
def module(client, lecturer):
    response = client.post("/modules", json={"code": "PROG6112", "name": "Programming 1B"}, headers=lecturer.headers)
    assert response.status_code == 201
    return response.json()


@pytest.fixture()
def enrolled(client, module, student):
    response = client.post(f"/modules/{module['id']}/enrol", headers=student.headers)
    assert response.status_code == 201
    return module


def create_assessment(client, lecturer, module_id, title="Test 1", weight=40, max_mark=100, due="2030-01-01T10:00:00Z"):
    response = client.post(
        f"/modules/{module_id}/assessments",
        json={"title": title, "due_date": due, "weight": weight, "max_mark": max_mark},
        headers=lecturer.headers,
    )
    return response
