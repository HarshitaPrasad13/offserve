"""Phase 5 step 6: the CLI talks to the control plane over HTTPS only, and always checks its
certificate (rules 11 and 12). Each test name says which approved step 6 rule it checks.

The control plane here is a real local HTTPS server with a throwaway CA (tests/tls_helpers.py).
"""

import json

import pytest

from platform_cli.main import app
from support import TOKEN, runner, save_login
from tls_helpers import TlsServer, make_ca, make_cert

PASSWORD = "correct horse battery"
SESSION = {
    "token": "s" * 40,
    "username": "asha",
    "role": "admin",
    "expires_at": "2026-12-24T10:00:00Z",
}
UNTRUSTED = "the control plane's certificate is not trusted; set PLATFORM_CA_FILE to certs/ca.crt"


@pytest.fixture
def pki(tmp_path):
    """Our CA with a certificate for 127.0.0.1, another CA, and a certificate for a wrong name."""
    ca = make_ca(tmp_path, "ca")
    other_ca = make_ca(tmp_path, "other-ca")
    return {
        "ca": ca,
        "other_ca": other_ca,
        "good": make_cert(tmp_path, ca, "DNS:localhost,IP:127.0.0.1", "good"),
        "wrong_name": make_cert(tmp_path, ca, "DNS:somewhere-else", "wrong-name"),
    }


def _login(monkeypatch, url: str, ca_file=None):
    monkeypatch.setenv("PLATFORM_URL", url)
    if ca_file is None:
        monkeypatch.delenv("PLATFORM_CA_FILE", raising=False)
    else:
        monkeypatch.setenv("PLATFORM_CA_FILE", str(ca_file))
    return runner.invoke(app, ["login", "asha", "--password-stdin"], input=PASSWORD)


def _server(cert):
    return TlsServer(cert, {"/admin/login": (200, "application/json", json.dumps(SESSION))})


def test_step6_rule11_login_works_over_https_with_the_ca_file(monkeypatch, pki) -> None:
    with _server(pki["good"]) as server:
        result = _login(monkeypatch, server.url, pki["ca"][1])

    assert result.exit_code == 0, result.output
    assert "logged in as asha (admin)" in result.output
    assert [path for _, path, _ in server.seen] == ["/admin/login"]


@pytest.mark.parametrize("problem", ["another CA", "a wrong name", "no CA file"])
def test_step6_rule11_an_untrusted_certificate_is_refused_and_nothing_is_sent(
    monkeypatch, pki, problem
) -> None:
    cert = pki["wrong_name"] if problem == "a wrong name" else pki["good"]
    ca_file = {"another CA": pki["other_ca"][1], "a wrong name": pki["ca"][1]}.get(problem)
    with _server(cert) as server:
        result = _login(monkeypatch, server.url, ca_file)

    assert result.exit_code == 1
    assert UNTRUSTED in result.stderr
    assert server.seen == []  # the password never left


def test_step6_rule11_an_http_address_is_refused(monkeypatch, pki) -> None:
    result = _login(monkeypatch, "http://127.0.0.1:8080", pki["ca"][1])

    assert result.exit_code == 1
    assert "PLATFORM_URL must start with https://" in result.stderr


def test_step6_rule11_a_missing_ca_file_is_an_error_naming_it(monkeypatch, tmp_path) -> None:
    missing = tmp_path / "nope.crt"
    result = _login(monkeypatch, "https://127.0.0.1:8080", missing)

    assert result.exit_code == 1
    assert f"cannot read PLATFORM_CA_FILE {missing}" in result.stderr


def test_step6_rule11_the_default_address_is_https(monkeypatch, config_home) -> None:
    monkeypatch.delenv("PLATFORM_URL", raising=False)
    save_login(config_home, "https://127.0.0.1:8080")
    monkeypatch.setenv("PLATFORM_CA_FILE", "/nonexistent/ca.crt")

    result = runner.invoke(app, ["status"])

    # It got as far as reading the CA file for https://127.0.0.1:8080.
    assert "cannot read PLATFORM_CA_FILE /nonexistent/ca.crt" in result.stderr


def test_step6_rule12_a_login_saved_for_http_is_not_sent_to_https(
    monkeypatch, config_home, pki
) -> None:
    save_login(config_home, "http://127.0.0.1:8080")
    with TlsServer(pki["good"], {}) as server:
        monkeypatch.setenv("PLATFORM_URL", server.url)
        monkeypatch.setenv("PLATFORM_CA_FILE", str(pki["ca"][1]))
        result = runner.invoke(app, ["status"])

    assert result.exit_code == 1
    assert f"not logged in to {server.url}; run platform login" in result.stderr
    assert server.seen == []


def test_step6_rule12_with_no_address_set_an_http_login_asks_for_a_new_login(
    monkeypatch, config_home
) -> None:
    monkeypatch.delenv("PLATFORM_URL", raising=False)
    save_login(config_home, "http://127.0.0.1:8080")

    result = runner.invoke(app, ["status"])

    assert result.exit_code == 1
    assert "not logged in to https://127.0.0.1:8080; run platform login" in result.stderr
    assert TOKEN not in result.output
