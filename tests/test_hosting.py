"""Platform differences come from the environment (otpl/hosting.py): Vercel keeps its behaviour, other platforms
(Azure, a Linux box) are configured without code changes."""
from otpl import hosting

VARS = ["VERCEL", "OTPL_HOSTED", "OTPL_REQUEST_LIMIT_MB", "OTPL_DURABLE_DISK", "OTPL_SERVE_UI", "OTPL_BUILD_COMMIT", "VERCEL_GIT_COMMIT_SHA"]


def _clear(mp):
    for v in VARS:
        mp.delenv(v, raising=False)


def test_local_defaults(monkeypatch):
    _clear(monkeypatch)
    assert not hosting.hosted() and hosting.request_limit() is None
    assert hosting.durable_disk() and hosting.serve_ui()


def test_vercel_defaults(monkeypatch):
    _clear(monkeypatch)
    monkeypatch.setenv("VERCEL", "1")
    assert hosting.hosted() and hosting.request_limit() == 4 * hosting.MB
    assert not hosting.durable_disk() and not hosting.serve_ui()


def test_azure_style_configuration(monkeypatch):
    _clear(monkeypatch)
    monkeypatch.setenv("OTPL_HOSTED", "1")
    monkeypatch.setenv("OTPL_DURABLE_DISK", "0")
    monkeypatch.setenv("OTPL_BUILD_COMMIT", "abcdef1234")
    assert hosting.hosted() and hosting.request_limit() is None
    assert not hosting.durable_disk() and hosting.serve_ui()
    assert hosting.build()["commit"] == "abcdef1"
    monkeypatch.setenv("OTPL_REQUEST_LIMIT_MB", "25")
    assert hosting.request_limit() == 25 * hosting.MB
