import json
from functools import partial

import httpx

from platform_cli.core import client
from platform_cli.main import app
from support import TOKEN, runner

KEY_ID = "0b6f7c1e-6d1a-4b8e-9a51-2f3c4d5e6f70"
ITEM = {
    "id": KEY_ID,
    "prefix": "sk-os-abcdef",
    "team": "alpha",
    "allowed_models": ["qwen3-0.6b"],
    "created_at": "2026-11-07T10:00:00.123456Z",
    "revoked_at": None,
}


def test_create_prints_only_key_on_stdout(cp):
    cp.responses[("POST", "/admin/keys")] = httpx.Response(
        201, json={**ITEM, "key": "sk-os-secret"}
    )

    result = runner.invoke(app, ["keys", "create", "--team", "alpha", "--models", "qwen3-0.6b, x"])

    assert result.exit_code == 0, result.output
    assert result.stdout == "sk-os-secret\n"
    assert "will not be shown again" in result.stderr
    assert KEY_ID in result.stderr
    sent = cp.seen[0]
    assert sent.url == "http://cp.test:8080/admin/keys"
    assert sent.headers["authorization"] == f"Bearer {TOKEN}"
    assert json.loads(sent.content) == {"team": "alpha", "allowed_models": ["qwen3-0.6b", "x"]}


def test_create_without_models_uses_server_default(cp):
    cp.responses[("POST", "/admin/keys")] = httpx.Response(
        201, json={**ITEM, "allowed_models": ["*"], "key": "sk-os-secret"}
    )

    result = runner.invoke(app, ["keys", "create", "--team", "alpha"])

    assert result.exit_code == 0, result.output
    assert json.loads(cp.seen[0].content) == {"team": "alpha"}


def test_create_no_longer_takes_rate_limits(cp):
    result = runner.invoke(app, ["keys", "create", "--team", "alpha", "--burst", "2"])

    assert result.exit_code != 0
    assert "No such option" in result.output
    assert cp.seen == []


def test_create_for_missing_team_shows_server_message(cp):
    detail = "team 'ghost' does not exist; create the team first"
    cp.responses[("POST", "/admin/keys")] = httpx.Response(404, json={"detail": detail})

    result = runner.invoke(app, ["keys", "create", "--team", "ghost"])

    assert result.exit_code == 1
    assert result.stdout == ""
    assert result.stderr == f"error: request failed (404): {detail}\n"


def test_list_prints_table(cp):
    revoked = {**ITEM, "id": "other", "revoked_at": "2026-11-07T11:00:00Z"}
    cp.responses[("GET", "/admin/keys")] = httpx.Response(200, json={"data": [ITEM, revoked]})

    result = runner.invoke(app, ["keys", "list"])

    assert result.exit_code == 0, result.output
    lines = result.stdout.splitlines()
    assert lines[0].split() == ["ID", "PREFIX", "TEAM", "MODELS", "CREATED", "REVOKED"]
    assert KEY_ID in lines[1] and "2026-11-07 10:00:00" in lines[1] and lines[1].endswith("-")
    assert "2026-11-07 11:00:00" in lines[2]


def test_revoke(cp):
    cp.responses[("POST", f"/admin/keys/{KEY_ID}/revoke")] = httpx.Response(
        200, json={**ITEM, "revoked_at": "2026-11-07T11:00:00Z"}
    )

    result = runner.invoke(app, ["keys", "revoke", KEY_ID])

    assert result.exit_code == 0, result.output
    assert f"revoked {KEY_ID}" in result.stdout


def test_http_error_is_one_line_on_stderr(cp):
    result = runner.invoke(app, ["keys", "revoke", "nope"])

    assert result.exit_code == 1
    assert result.stdout == ""
    assert result.stderr == "error: request failed (404): Not Found\n"


def test_validation_error_detail_list(cp):
    detail = [{"loc": ["body", "team"], "msg": "String should match pattern"}]
    cp.responses[("POST", "/admin/keys")] = httpx.Response(422, json={"detail": detail})

    result = runner.invoke(app, ["keys", "create", "--team", "BAD"])

    assert result.exit_code == 1
    assert result.stderr == "error: request failed (422): String should match pattern\n"


def test_connection_error(monkeypatch):
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused")

    monkeypatch.setenv("PLATFORM_ADMIN_TOKEN", TOKEN)
    monkeypatch.delenv("PLATFORM_URL", raising=False)
    monkeypatch.setattr(
        client, "api_request", partial(client.api_request, transport=httpx.MockTransport(refuse))
    )

    result = runner.invoke(app, ["keys", "list"])

    assert result.exit_code == 1
    assert result.stderr.startswith(
        "error: cannot reach the control plane at http://127.0.0.1:8080"
    )
    assert len(result.stderr.splitlines()) == 1


def test_missing_admin_token(monkeypatch):
    monkeypatch.delenv("PLATFORM_ADMIN_TOKEN", raising=False)

    result = runner.invoke(app, ["keys", "list"])

    assert result.exit_code == 1
    assert "PLATFORM_ADMIN_TOKEN is not set" in result.stderr
    assert TOKEN not in result.output
