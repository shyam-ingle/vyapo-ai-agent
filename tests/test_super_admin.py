"""The super admin lives in the environment, and creates the admin login of each business."""
import pytest
from fastapi.testclient import TestClient

from core import auth
from core.app import create_app
from tests.test_admin_api import PW, login


@pytest.fixture
def app(settings, conn, monkeypatch):
    monkeypatch.setenv("SESSION_SECRET", "test-secret")
    monkeypatch.setenv("SUPER_ADMIN_USERNAME", "boss")
    monkeypatch.setenv("SUPER_ADMIN_PASSWORD_HASH", auth.hash_password(PW))
    return create_app(settings)


def test_super_admin_logs_in_from_the_environment_with_no_database_row(app, conn):
    assert conn.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0
    c, r = login(app, "boss")
    assert r.status_code == 200
    me = c.get("/admin/me").json()
    assert me["role"] == "super_admin" and me["username"] == "boss"
    assert [b["id"] for b in c.get("/admin/businesses").json()] == ["alpha", "beta"]


def test_wrong_password_and_unknown_name_are_refused(app):
    assert login(app, "boss", "wrong-password")[1].status_code == 401
    assert login(app, "nobody")[1].status_code == 401


def test_not_configured_means_no_super_admin(settings, conn, monkeypatch):
    monkeypatch.setenv("SESSION_SECRET", "test-secret")
    monkeypatch.delenv("SUPER_ADMIN_USERNAME", raising=False)
    monkeypatch.delenv("SUPER_ADMIN_PASSWORD_HASH", raising=False)
    assert login(create_app(settings), "boss")[1].status_code == 401


def test_changing_the_hash_logs_the_super_admin_out(app, monkeypatch):
    c, _ = login(app, "boss")
    assert c.get("/admin/me").status_code == 200
    monkeypatch.setenv("SUPER_ADMIN_PASSWORD_HASH", auth.hash_password("another-password"))
    assert c.get("/admin/me").status_code == 401


def test_an_old_super_admin_row_in_the_database_is_not_a_way_in(app, conn):
    conn.execute("INSERT INTO users (biz_id, username, password_hash, role, created_at) VALUES (NULL,'old',?, 'super_admin','t')",
                 (auth.hash_password(PW),))
    conn.commit()
    assert login(app, "old")[1].status_code == 401


def test_the_super_admin_name_cannot_be_taken_by_a_database_user(conn, monkeypatch):
    monkeypatch.setenv("SUPER_ADMIN_USERNAME", "boss")
    monkeypatch.setenv("SUPER_ADMIN_PASSWORD_HASH", auth.hash_password(PW))
    with pytest.raises(ValueError):
        auth.create_user(conn, "BOSS", PW, "admin", "alpha")
    with pytest.raises(ValueError):
        auth.create_user(conn, "x", PW, "super_admin", None)


# ── creating a business admin ───────────────────────────────────────
def test_super_admin_creates_the_login_for_a_business(app):
    boss, _ = login(app, "boss")
    r = boss.post("/admin/businesses/alpha/admins", json={"username": "alpha_team", "password": PW})
    assert r.status_code == 201 and r.json()["biz_id"] == "alpha"
    assert [u["username"] for u in boss.get("/admin/businesses/alpha/admins").json()] == ["alpha_team"]
    team, r = login(app, "alpha_team")
    assert r.status_code == 200 and team.get("/admin/me").json()["biz_id"] == "alpha"
    assert "password" not in boss.get("/admin/businesses/alpha/admins").text


def test_creation_rules(app):
    boss, _ = login(app, "boss")
    ok = {"username": "alpha_team", "password": PW}
    assert boss.post("/admin/businesses/alpha/admins", json=ok).status_code == 201
    assert boss.post("/admin/businesses/beta/admins", json=ok).status_code == 409            # name taken
    assert boss.post("/admin/businesses/beta/admins", json={"username": "BOSS", "password": PW}).status_code == 409
    assert boss.post("/admin/businesses/beta/admins", json={"username": "b", "password": "short"}).status_code == 400
    assert boss.post("/admin/businesses/nope/admins", json=ok).status_code == 404


def test_only_the_super_admin_can_create_or_list_admins(app, conn):
    auth.create_user(conn, "alpha_team", PW, "admin", "alpha")
    team, _ = login(app, "alpha_team")
    body = {"username": "sneaky", "password": PW}
    assert team.post("/admin/businesses/alpha/admins", json=body).status_code == 403
    assert team.post("/admin/businesses/beta/admins", json=body).status_code == 403
    assert team.get("/admin/businesses/alpha/admins").status_code == 403
    assert TestClient(app).post("/admin/businesses/alpha/admins", json=body).status_code == 401
