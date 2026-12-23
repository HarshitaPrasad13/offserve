"""platform audit list and verify (Phase 5 step 2, rules 14 and 16)."""

from datetime import UTC, datetime, timedelta

import httpx
import pytest

from platform_cli.main import app
from support import runner

ENTRY = {
    "id": 57,
    "at": "2026-12-23T10:00:00.123456Z",
    "username": "asha",
    "role": "admin",
    "action": "deploy",
    "target": "qwen3-0.6b-gguf:1",
    "result": "ok",
    "status": 201,
    "details": {"name": "qwen3-0.6b-gguf", "version": "1"},
}
SYSTEM = {**ENTRY, "id": 58, "username": "system", "role": "system", "status": None}


def test_audit_rule16_list_prints_newest_first_as_the_server_sends(cp):
    cp.responses[("GET", "/admin/audit")] = httpx.Response(200, json={"data": [SYSTEM, ENTRY]})

    result = runner.invoke(app, ["audit", "list"])

    assert result.exit_code == 0, result.output
    lines = result.stdout.splitlines()
    assert lines[0].split() == ["TIME", "USER", "ACTION", "TARGET", "RESULT"]
    assert lines[1].split() == ["2026-12-23", "10:00:00", "system", "deploy", ENTRY["target"], "ok"]
    assert lines[2].split()[2] == "asha"
    assert dict(cp.seen[0].url.params) == {"limit": "50"}


def test_audit_rule16_filters_are_sent(cp):
    cp.responses[("GET", "/admin/audit")] = httpx.Response(200, json={"data": []})

    result = runner.invoke(
        app,
        ["audit", "list", "--user", "asha", "--action", "deploy", "--since", "1h", "--limit", "5"],
    )

    assert result.exit_code == 0, result.output
    params = dict(cp.seen[0].url.params)
    since = datetime.fromisoformat(params.pop("since"))
    assert params == {"user": "asha", "action": "deploy", "limit": "5"}
    assert abs(since - (datetime.now(UTC) - timedelta(hours=1))) < timedelta(seconds=30)


@pytest.mark.parametrize("bad", [["--since", "yesterday"], ["--limit", "0"]])
def test_audit_rule16_bad_options_are_refused(cp, bad):
    result = runner.invoke(app, ["audit", "list", *bad])

    assert result.exit_code != 0
    assert cp.seen == []


def test_audit_rule14_verify_ok(cp):
    cp.responses[("GET", "/admin/audit/verify")] = httpx.Response(
        200, json={"intact": True, "entries": 3, "last_hash": "ab" * 32}
    )

    result = runner.invoke(app, ["audit", "verify"])

    assert result.exit_code == 0, result.output
    assert result.stdout == f"ok: 3 entries, chain intact, last hash {'ab' * 32}\n"


def test_audit_rule14_verify_broken(cp):
    cp.responses[("GET", "/admin/audit/verify")] = httpx.Response(
        200,
        json={
            "intact": False,
            "entries": 80,
            "broken_at": 57,
            "broken_at_time": "2026-12-23T10:00:00.123456Z",
        },
    )

    result = runner.invoke(app, ["audit", "verify"])

    assert result.exit_code == 1
    assert result.stdout == "broken at entry #57 (2026-12-23 10:00:00): changed or removed\n"
