from app import create_app
from app.config import Config
from app.models import School, User
from tests.conftest import login


def test_admin_pages_require_admin(school_client):
    for path in ("/admin/", "/admin/opportunities/", "/admin/research/imports", "/admin/schools/"):
        assert school_client.get(path).status_code == 403


def test_anonymous_redirected_to_login(client):
    r = client.get("/admin/")
    assert r.status_code == 302 and "/login" in r.headers["Location"]


def test_school_cannot_view_another_school(school_client, app):
    other = School.query.filter_by(urn="999999").first()
    assert school_client.get(f"/portal/school/{other.id}").status_code == 403


def test_login_lockout(client, app):
    for _ in range(5):
        login(client, "head@barrow.test", "wrong-password")
    assert login(client, "head@barrow.test", "correct-horse-2").status_code == 429


def test_open_redirect_blocked(client):
    r = client.post("/login?next=https://evil.example", data={"email": "admin@test.local", "password": "correct-horse-1"})
    assert "evil.example" not in r.headers["Location"]


def test_passwords_hashed(app):
    u = User.query.filter_by(email="admin@test.local").first()
    assert "correct-horse" not in u.password_hash and u.check_password("correct-horse-1")


def test_csrf_enforced_by_default():
    class C(Config):
        SQLALCHEMY_DATABASE_URI = "sqlite://"
        SQLALCHEMY_ENGINE_OPTIONS = {}
    app = create_app(C)
    assert app.config.get("WTF_CSRF_ENABLED", True) is True
    with app.app_context():
        from app.extensions import db
        db.create_all()
    assert app.test_client().post("/login", data={"email": "x", "password": "y"}).status_code == 400


def test_security_headers(client):
    r = client.get("/login")
    assert r.headers["X-Frame-Options"] == "DENY"
    assert "frame-ancestors 'none'" in r.headers["Content-Security-Policy"]
