"""Tests for credential loading."""

from __future__ import annotations

import json

import pytest

import mendeley_mcp.auth as auth


@pytest.fixture
def keyring_credentials_file(tmp_path, monkeypatch):
    """Point the auth module at a temp credentials file using keyring storage."""
    credentials_file = tmp_path / "credentials.json"
    credentials_file.write_text(json.dumps({"client_id": "id-123", "use_keyring": True}))
    monkeypatch.setattr(auth, "CREDENTIALS_FILE", credentials_file)
    monkeypatch.setattr(auth, "KEYRING_AVAILABLE", True)
    return credentials_file


def _fake_keyring(entries: dict[str, str | None]):
    class FakeKeyring:
        @staticmethod
        def get_password(service: str, key: str) -> str | None:
            assert service == "mendeley-mcp"
            return entries.get(key)

    return FakeKeyring


def test_load_credentials_returns_none_without_tokens(
    keyring_credentials_file, monkeypatch
):
    """Missing tokens mean there is nothing usable to load."""
    monkeypatch.setattr(
        auth, "keyring", _fake_keyring({"client_secret": "sec"})
    )

    assert auth.load_credentials() is None


def test_load_credentials_tolerates_missing_client_secret(
    keyring_credentials_file, monkeypatch
):
    """Logins made before v0.2.0 stored no client secret; tokens still load."""
    monkeypatch.setattr(
        auth,
        "keyring",
        _fake_keyring({"access_token": "at", "refresh_token": "rt"}),
    )

    config = auth.load_credentials()

    assert config is not None
    assert config["access_token"] == "at"
    assert config["refresh_token"] == "rt"
    assert "client_secret" not in config


def test_load_credentials_includes_client_secret_when_present(
    keyring_credentials_file, monkeypatch
):
    """A complete keyring entry loads all three secrets."""
    monkeypatch.setattr(
        auth,
        "keyring",
        _fake_keyring(
            {"client_secret": "sec", "access_token": "at", "refresh_token": "rt"}
        ),
    )

    config = auth.load_credentials()

    assert config is not None
    assert config["client_secret"] == "sec"
    assert config["access_token"] == "at"
    assert config["refresh_token"] == "rt"


def _callback(query: str, expected_state: str) -> tuple[int, str]:
    """Send one real HTTP request to the OAuth callback handler."""
    import socketserver
    import threading

    import httpx

    auth._oauth_response = {}
    auth.OAuthCallbackHandler.expected_state = expected_state
    with socketserver.TCPServer(("127.0.0.1", 0), auth.OAuthCallbackHandler) as httpd:
        thread = threading.Thread(target=httpd.handle_request)
        thread.start()
        response = httpx.get(f"http://127.0.0.1:{httpd.server_address[1]}/callback?{query}")
        thread.join(timeout=5)
    return response.status_code, response.text


def test_callback_accepts_code_with_matching_state():
    status, _ = _callback("code=abc&state=s1", expected_state="s1")

    assert status == 200
    assert auth._oauth_response == {"code": "abc", "success": True}


@pytest.mark.parametrize("query", ["code=evil&state=wrong", "code=evil"])
def test_callback_rejects_code_with_wrong_or_missing_state(query):
    """A forged callback must not plant an attacker's authorization code."""
    status, _ = _callback(query, expected_state="s1")

    assert status == 400
    assert auth._oauth_response["success"] is False
    assert "code" not in auth._oauth_response


def test_callback_escapes_error_text():
    status, body = _callback(
        "error=x&error_description=%3Cscript%3Ealert(1)%3C%2Fscript%3E", expected_state="s1"
    )

    assert status == 400
    assert "<script>" not in body
    assert "&lt;script&gt;" in body


def test_login_listens_on_loopback_only(monkeypatch):
    from click.testing import CliRunner

    addresses = []

    class FakeServer:
        def __init__(self, address, handler):
            addresses.append(address)

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def handle_request(self):
            pass  # no callback arrives, so login reports failure

    monkeypatch.setattr(auth.socketserver, "TCPServer", FakeServer)
    monkeypatch.setattr(auth.webbrowser, "open", lambda url: None)

    result = CliRunner().invoke(
        auth.cli, ["login", "--client-id", "id", "--client-secret", "sec", "--port", "8585"]
    )

    assert result.exit_code == 1
    assert addresses == [("127.0.0.1", 8585)]


def test_logout_removes_tokens_when_client_secret_is_missing(tmp_path, monkeypatch):
    """Pre-v0.2.0 logins have no client_secret; the tokens must still be deleted."""
    import keyring.errors
    from click.testing import CliRunner

    store = {"access_token": "at", "refresh_token": "rt"}

    class FakeKeyring:
        errors = keyring.errors

        @staticmethod
        def delete_password(service, key):
            if key not in store:
                raise keyring.errors.PasswordDeleteError(key)
            del store[key]

    monkeypatch.setattr(auth, "CREDENTIALS_FILE", tmp_path / "credentials.json")
    monkeypatch.setattr(auth, "KEYRING_AVAILABLE", True)
    monkeypatch.setattr(auth, "keyring", FakeKeyring)

    result = CliRunner().invoke(auth.cli, ["logout"])

    assert result.exit_code == 0
    assert store == {}
