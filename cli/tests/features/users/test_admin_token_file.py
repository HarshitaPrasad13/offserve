"""Phase 5 step 5 rule 25: `platform admin init --admin-token-file secrets/admin_token`.

Each test name says which approved step 5 rule it checks.
"""

import json

import httpx

from platform_cli.main import app
from support import runner

ADMIN_TOKEN = "f" * 48
PASSWORD = "correct horse battery"
USER = {
    "username": "asha",
    "role": "admin",
    "team": None,
    "disabled": False,
    "created_at": "2026-12-23T10:00:00Z",
}


def _init(*args, password: str = PASSWORD):
    return runner.invoke(app, ["admin", "init", "asha", "--password-stdin", *args], input=password)


def test_step5_rule25_admin_init_reads_the_token_from_a_file(cp, tmp_path):
    token_file = tmp_path / "admin_token"
    token_file.write_text(ADMIN_TOKEN)  # as ./dev.sh init writes it: no newline
    cp.responses[("POST", "/admin/init")] = httpx.Response(201, json=USER)

    result = _init("--admin-token-file", str(token_file))

    assert result.exit_code == 0, result.output
    assert cp.seen[0].headers["authorization"] == f"Bearer {ADMIN_TOKEN}"
    assert json.loads(cp.seen[0].content) == {"username": "asha", "password": PASSWORD}
    assert ADMIN_TOKEN not in result.output


def test_step5_rule25_a_newline_at_the_end_of_the_file_is_ignored(cp, tmp_path):
    token_file = tmp_path / "admin_token"
    token_file.write_text(ADMIN_TOKEN + "\n")  # saved by an editor
    cp.responses[("POST", "/admin/init")] = httpx.Response(201, json=USER)

    result = _init("--admin-token-file", str(token_file))

    assert result.exit_code == 0, result.output
    assert cp.seen[0].headers["authorization"] == f"Bearer {ADMIN_TOKEN}"


def test_step5_rule25_the_file_wins_over_the_environment_variable(cp, tmp_path, monkeypatch):
    monkeypatch.setenv("PLATFORM_ADMIN_TOKEN", "e" * 48)
    token_file = tmp_path / "admin_token"
    token_file.write_text(ADMIN_TOKEN)
    cp.responses[("POST", "/admin/init")] = httpx.Response(201, json=USER)

    result = _init("--admin-token-file", str(token_file))

    assert result.exit_code == 0, result.output
    assert cp.seen[0].headers["authorization"] == f"Bearer {ADMIN_TOKEN}"


def test_step5_rule25_a_missing_or_empty_file_is_an_error_naming_the_file(cp, tmp_path):
    empty = tmp_path / "empty"
    empty.write_text("")
    for path in (tmp_path / "missing", empty):
        result = _init("--admin-token-file", str(path))

        assert result.exit_code == 1, result.output
        assert f"cannot read the admin token from {path}" in result.stderr
    assert cp.seen == []


def test_step5_rule25_the_environment_variable_still_works(cp, monkeypatch):
    monkeypatch.setenv("PLATFORM_ADMIN_TOKEN", ADMIN_TOKEN)
    cp.responses[("POST", "/admin/init")] = httpx.Response(201, json=USER)

    result = _init()

    assert result.exit_code == 0, result.output
    assert cp.seen[0].headers["authorization"] == f"Bearer {ADMIN_TOKEN}"


def test_step5_rule25_without_either_the_error_names_the_file_option(cp):
    result = _init()

    assert result.exit_code == 1
    assert "PLATFORM_ADMIN_TOKEN is not set" in result.stderr
    assert "--admin-token-file secrets/admin_token" in result.stderr
