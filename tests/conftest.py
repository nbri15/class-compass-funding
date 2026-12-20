import pytest

from app import create_app
from app.config import TestConfig
from app.extensions import db as _db
from app.models import School, User
from app.seed import seed_all


@pytest.fixture()
def app():
    app = create_app(TestConfig)
    with app.app_context():
        _db.create_all()
        seed_all()
        admin = User(email="admin@test.local", role="admin")
        admin.set_password("correct-horse-1")
        barrow = School.query.filter_by(urn="119397").first()
        su = User(email="head@barrow.test", role="school", school_id=barrow.id)
        su.set_password("correct-horse-2")
        other = School(name="Other Primary", urn="999999", phase="primary", provenance={})
        _db.session.add_all([admin, su, other])
        _db.session.commit()
        yield app
        _db.session.remove()
        _db.drop_all()


@pytest.fixture()
def client(app):
    return app.test_client()


def login(client, email, pw):
    return client.post("/login", data={"email": email, "password": pw}, follow_redirects=False)


@pytest.fixture()
def admin_client(client):
    login(client, "admin@test.local", "correct-horse-1")
    return client


@pytest.fixture()
def school_client(client):
    login(client, "head@barrow.test", "correct-horse-2")
    return client
