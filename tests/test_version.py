from core import businesses
from tests.conftest import config_for


def test_version_shows_commit_and_config_versions(client, conn, monkeypatch):
    monkeypatch.delenv("GIT_SHA", raising=False)
    monkeypatch.setenv("RENDER_GIT_COMMIT", "abcdef1234567890")
    businesses.set_config(conn, "beta", config_for("WA_SECRET_BETA"))
    assert client.get("/version").json() == {
        "version": "0.1.0", "commit": "abcdef12", "config_versions": {"alpha": 1, "beta": 2}}


def test_health_does_not_read_the_database(client, monkeypatch):
    def fail(settings):
        raise AssertionError("/health reached the database")
    monkeypatch.setattr("core.version.connect_for", fail)
    assert client.get("/health").json() == {"ok": True}
