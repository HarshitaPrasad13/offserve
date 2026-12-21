import json

import httpx

from platform_cli.main import app
from support import runner

TEAM = {
    "name": "alpha",
    "burst": 20,
    "refill_per_second": 2.0,
    "active_keys": 3,
    "created_at": "2026-11-13T10:00:00.123456Z",
}


def test_create_with_defaults_sends_only_the_name(cp):
    cp.responses[("POST", "/admin/teams")] = httpx.Response(201, json=TEAM)

    result = runner.invoke(app, ["teams", "create", "alpha"])

    assert result.exit_code == 0, result.output
    assert result.stdout == "created team alpha (burst 20, refill 2/s)\n"
    assert json.loads(cp.seen[0].content) == {"name": "alpha"}


def test_create_with_limits(cp):
    cp.responses[("POST", "/admin/teams")] = httpx.Response(
        201, json={**TEAM, "burst": 2, "refill_per_second": 0.1}
    )

    result = runner.invoke(
        app, ["teams", "create", "alpha", "--burst", "2", "--refill-per-second", "0.1"]
    )

    assert result.exit_code == 0, result.output
    assert result.stdout == "created team alpha (burst 2, refill 0.1/s)\n"
    assert json.loads(cp.seen[0].content) == {
        "name": "alpha",
        "burst": 2,
        "refill_per_second": 0.1,
    }


def test_create_existing_team_shows_conflict(cp):
    cp.responses[("POST", "/admin/teams")] = httpx.Response(
        409, json={"detail": "team 'alpha' already exists"}
    )

    result = runner.invoke(app, ["teams", "create", "alpha"])

    assert result.exit_code == 1
    assert result.stderr == "error: request failed (409): team 'alpha' already exists\n"


def test_list_prints_table(cp):
    other = {**TEAM, "name": "beta", "burst": 5, "refill_per_second": 0.5, "active_keys": 0}
    cp.responses[("GET", "/admin/teams")] = httpx.Response(200, json={"data": [TEAM, other]})

    result = runner.invoke(app, ["teams", "list"])

    assert result.exit_code == 0, result.output
    lines = result.stdout.splitlines()
    assert lines[0].split() == ["NAME", "BURST", "REFILL/S", "ACTIVE", "KEYS", "CREATED"]
    assert lines[1].split() == ["alpha", "20", "2", "3", "2026-11-13", "10:00:00"]
    assert lines[2].split() == ["beta", "5", "0.5", "0", "2026-11-13", "10:00:00"]


def test_update_sends_only_given_limits(cp):
    cp.responses[("PATCH", "/admin/teams/alpha")] = httpx.Response(200, json={**TEAM, "burst": 50})

    result = runner.invoke(app, ["teams", "update", "alpha", "--burst", "50"])

    assert result.exit_code == 0, result.output
    assert result.stdout == "updated team alpha (burst 50, refill 2/s)\n"
    assert cp.seen[0].method == "PATCH"
    assert json.loads(cp.seen[0].content) == {"burst": 50}


def test_update_without_changes_fails_before_calling_the_server(cp):
    result = runner.invoke(app, ["teams", "update", "alpha"])

    assert result.exit_code == 1
    assert result.stderr == "error: nothing to change: give --burst, --refill-per-second, or both\n"
    assert cp.seen == []


def test_update_unknown_team(cp):
    result = runner.invoke(app, ["teams", "update", "ghost", "--burst", "5"])

    assert result.exit_code == 1
    assert result.stderr == "error: request failed (404): Not Found\n"
