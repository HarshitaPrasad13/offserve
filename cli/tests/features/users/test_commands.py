"""Login and user commands (Phase 5 step 1). Each test name says which rule it checks."""

import json
import stat

import httpx
import pytest

from platform_cli.main import app
from support import TOKEN, runner, save_login

ADMIN_TOKEN = "a" * 40
PASSWORD = "correct horse battery"
URL = "https://cp.test:8080"
USER = {
    "username": "ravi",
    "role": "deployer",
    "team": "alpha",
    "disabled": False,
    "created_at": "2026-12-23T10:00:00Z",
}
SESSION = {
    "token": "new-token",
    "expires_at": "2026-12-23T22:00:00Z",
    "username": "asha",
    "role": "admin",
}


def _credentials(config_home):
    return config_home / "offserve" / "credentials.json"


def _sent(cp, index: int = -1) -> dict:
    return json.loads(cp.seen[index].content)


# ---- rule 2: admin init ----


def test_users_rule2_admin_init_sends_the_admin_token(cp, monkeypatch):
    monkeypatch.setenv("PLATFORM_ADMIN_TOKEN", ADMIN_TOKEN)
    cp.responses[("POST", "/admin/init")] = httpx.Response(201, json={**USER, "username": "asha"})

    result = runner.invoke(app, ["admin", "init"], input=f"asha\n{PASSWORD}\n{PASSWORD}\n")

    assert result.exit_code == 0, result.output
    assert cp.seen[0].headers["authorization"] == f"Bearer {ADMIN_TOKEN}"
    assert _sent(cp) == {"username": "asha", "password": PASSWORD}
    assert "platform login" in result.stdout
    assert PASSWORD not in result.output and ADMIN_TOKEN not in result.output


def test_users_rule2_admin_init_without_the_admin_token(cp):
    result = runner.invoke(app, ["admin", "init", "asha", "--password-stdin"], input=PASSWORD)

    assert result.exit_code == 1
    assert "PLATFORM_ADMIN_TOKEN is not set" in result.stderr
    assert cp.seen == []


# ---- rules 5, 8 and 11: login ----


def test_users_rule5_and_11_login_saves_the_token_in_a_private_file(cp, config_home):
    cp.responses[("POST", "/admin/login")] = httpx.Response(200, json=SESSION)

    result = runner.invoke(app, ["login"], input=f"asha\n{PASSWORD}\n")

    path = _credentials(config_home)
    assert result.exit_code == 0, result.output
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert stat.S_IMODE(path.parent.stat().st_mode) & 0o022 == 0
    saved = json.loads(path.read_text())
    assert (saved["url"], saved["token"]) == (URL, "new-token")
    assert "authorization" not in cp.seen[0].headers
    assert "new-token" not in result.output and PASSWORD not in result.output


def test_users_rule11_login_replaces_a_file_others_could_read(cp, config_home):
    _credentials(config_home).chmod(0o644)
    cp.responses[("POST", "/admin/login")] = httpx.Response(200, json=SESSION)

    result = runner.invoke(app, ["login", "asha", "--password-stdin"], input=PASSWORD + "\n")

    assert result.exit_code == 0, result.output
    assert stat.S_IMODE(_credentials(config_home).stat().st_mode) == 0o600


def test_users_rule11_a_file_others_can_read_is_refused(cp, config_home):
    _credentials(config_home).chmod(0o640)

    result = runner.invoke(app, ["keys", "list"])

    assert result.exit_code == 1
    assert "chmod 600" in result.stderr and TOKEN not in result.output
    assert cp.seen == []


def test_users_rule11_the_token_goes_only_to_its_own_url(cp, monkeypatch):
    monkeypatch.setenv("PLATFORM_URL", "https://evil.test:8080")

    result = runner.invoke(app, ["keys", "list"])

    assert result.exit_code == 1
    assert "not logged in to https://evil.test:8080" in result.stderr
    assert cp.seen == []


def test_users_rule11_the_saved_url_is_used_without_platform_url(cp, monkeypatch):
    monkeypatch.delenv("PLATFORM_URL")
    cp.responses[("GET", "/admin/keys")] = httpx.Response(200, json={"data": []})

    assert runner.invoke(app, ["keys", "list"]).exit_code == 0
    assert str(cp.seen[0].url).startswith(URL)


def test_users_rule12_without_a_login_the_cli_says_so(monkeypatch):
    # The old variable no longer logs anyone in.
    monkeypatch.setenv("PLATFORM_ADMIN_TOKEN", ADMIN_TOKEN)

    result = runner.invoke(app, ["keys", "list"])

    assert result.exit_code == 1
    assert result.stderr == "error: not logged in; run platform login\n"


# ---- rule 13: logout ----


@pytest.mark.parametrize("code", [200, 401])
def test_users_rule13_logout_deletes_the_file(cp, config_home, code):
    cp.responses[("POST", "/admin/logout")] = httpx.Response(code, json={"detail": "x"})

    result = runner.invoke(app, ["logout"])

    assert result.exit_code == 0, result.output
    assert cp.seen[0].headers["authorization"] == f"Bearer {TOKEN}"
    assert not _credentials(config_home).exists()


# ---- rules 8, 14, 16, 17, 19: users ----

PASSWORD_COMMANDS = [
    (["admin", "init", "asha"], ("POST", "/admin/init")),
    (["login", "asha"], ("POST", "/admin/login")),
    (
        ["users", "create", "ravi", "--role", "deployer", "--team", "alpha"],
        ("POST", "/admin/users"),
    ),
    (["users", "reset-password", "ravi"], ("POST", "/admin/users/ravi/reset-password")),
    (["passwd"], ("POST", "/admin/passwd")),
]


@pytest.mark.parametrize(("args", "route"), PASSWORD_COMMANDS)
@pytest.mark.parametrize("stdin", [True, False])
def test_users_rule8_passwords_come_from_stdin_or_a_hidden_prompt(
    cp, monkeypatch, args, route, stdin
):
    monkeypatch.setenv("PLATFORM_ADMIN_TOKEN", ADMIN_TOKEN)
    cp.responses[route] = httpx.Response(200, json={**USER, **SESSION})
    once = PASSWORD + "\n"

    if stdin:
        result = runner.invoke(app, [*args, "--password-stdin"], input=once)
    else:  # a new password is asked for twice
        result = runner.invoke(app, args, input=once if args[0] == "login" else once * 2)

    assert result.exit_code == 0, result.output
    assert _sent(cp)["password"] == PASSWORD
    assert PASSWORD not in result.output


@pytest.mark.parametrize(("args", "route"), PASSWORD_COMMANDS)
def test_users_rule8_no_command_takes_a_password_argument(cp, args, route):
    result = runner.invoke(app, [*args, "--password", PASSWORD])

    assert result.exit_code == 2
    assert cp.seen == []


def test_users_rule8_empty_stdin_is_refused(cp):
    result = runner.invoke(app, ["login", "asha", "--password-stdin"], input="")

    assert result.exit_code == 1
    assert "no password" in result.stderr
    assert cp.seen == []


def test_users_rule14_create_sends_role_and_team(cp):
    cp.responses[("POST", "/admin/users")] = httpx.Response(201, json=USER)

    result = runner.invoke(
        app,
        ["users", "create", "ravi", "--role", "deployer", "--team", "alpha", "--password-stdin"],
        input=PASSWORD + "\n",
    )

    assert _sent(cp) == {
        "username": "ravi",
        "role": "deployer",
        "team": "alpha",
        "password": PASSWORD,
    }
    assert result.stdout == "created user ravi (deployer, team alpha)\n"


def test_users_rule16_list_prints_a_table(cp):
    gone = {**USER, "username": "gone", "role": "user", "team": None, "disabled": True}
    cp.responses[("GET", "/admin/users")] = httpx.Response(200, json={"data": [USER, gone]})

    lines = runner.invoke(app, ["users", "list"]).stdout.splitlines()

    assert lines[0].split() == ["NAME", "ROLE", "TEAM", "STATE", "CREATED"]
    assert lines[1].split()[:4] == ["ravi", "deployer", "alpha", "active"]
    assert lines[2].split()[:4] == ["gone", "user", "-", "disabled"]


@pytest.mark.parametrize("action", ["disable", "enable"])
def test_users_rule17_disable_and_enable(cp, action):
    cp.responses[("POST", f"/admin/users/ravi/{action}")] = httpx.Response(200, json=USER)

    result = runner.invoke(app, ["users", action, "ravi"])

    assert result.exit_code == 0, result.output
    assert result.stdout.startswith(f"{action}d user ravi")


def test_users_rule11_login_never_follows_a_redirect(cp):
    cp.responses[("POST", "/admin/login")] = httpx.Response(
        307, headers={"location": "http://evil.test/"}
    )

    result = runner.invoke(app, ["login", "asha", "--password-stdin"], input=PASSWORD + "\n")

    assert result.exit_code == 1
    assert len(cp.seen) == 1


def test_users_rule11_saved_login_is_kept_when_a_new_login_fails(cp, config_home):
    path = save_login(config_home, URL)
    cp.responses[("POST", "/admin/login")] = httpx.Response(401, json={"detail": "wrong"})

    assert runner.invoke(app, ["login", "asha", "--password-stdin"], input="x\n").exit_code == 1
    assert json.loads(path.read_text())["token"] == TOKEN
