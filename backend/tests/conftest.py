import os

# Must be set before the app imports settings. Tests never touch MySQL.
os.environ["DATABASE_URL"] = "sqlite+pysqlite:///:memory:"
os.environ["JWT_SECRET"] = "test-secret-test-secret-test-secret-123456"
os.environ["TWO_FACTOR_ENFORCE"] = "false"  # the 2FA tests switch it on themselves
os.environ["AI_PROVIDER"] = "none"  # tests never call a language model, whatever key the machine has

import pytest
from fastapi.testclient import TestClient

from app.core.permissions import ALL_ROLES
from app.core.security import hash_password
from app.db import session as db_session
from app.db.base import Base
from app.main import app
from app.models import Employee, User

PASSWORD = "Passw0rd!x"


@pytest.fixture(autouse=True)
def fresh_signin_counters():
    from app.api.v1.endpoints import auth

    auth._failures.clear()
    yield


@pytest.fixture()
def db():
    engine = db_session.get_engine()
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    session = db_session._factory()  # type: ignore[misc]
    try:
        yield session
    finally:
        session.close()


@pytest.fixture()
def client(db):
    return TestClient(app)


@pytest.fixture()
def people(db):
    """One employee record plus one user per role, linked so ownership rules can be tested."""
    staff = Employee(code="E-1", name="Test Employee")
    other = Employee(code="E-2", name="Other Employee")
    db.add_all([staff, other])
    db.flush()
    users = {}
    for role in ALL_ROLES:
        user = User(
            email=f"{role}@example.com",
            full_name=role.replace("_", " ").title(),
            password_hash=hash_password(PASSWORD),
            role=role,
            employee_id=staff.id if role == "employee" else None,
        )
        db.add(user)
        users[role] = user
    db.commit()
    return {"staff": staff, "other": other, "users": users}


@pytest.fixture()
def auth(client, people):
    def headers(role: str) -> dict[str, str]:
        response = client.post("/api/v1/auth/login", json={"email": f"{role}@example.com", "password": PASSWORD})
        assert response.status_code == 200, response.text
        return {"Authorization": f"Bearer {response.json()['access_token']}"}

    return headers
     