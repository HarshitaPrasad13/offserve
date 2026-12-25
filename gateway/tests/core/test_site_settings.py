"""Settings a site may change in .env (Phase 7, ".env settings" rules 2, 5, 6, 8 and 10,
applied to the gateway as the user asked).

Each test name says which rule it checks. The gateway's settings had no ranges before this
change, and rule 6 keeps it that way: a value must only be of the right kind.
"""

import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from gateway.core.config import Settings
from gateway.main import create_app

REPO = Path(__file__).resolve().parents[3]
TEMPLATE = REPO / "deploy" / "settings.env.example"

# The gateway's settings a site may change, with their defaults (rule 2).
EXPECTED = {
    "GATEWAY_ROUTES_REFRESH_SECONDS": 2.0,
    "GATEWAY_NOT_READY_RETRY_AFTER_SECONDS": 5,
    "GATEWAY_DEFAULT_MAX_TOKENS": 256,
    "GATEWAY_MAX_TOKENS_CAP": 1024,
    "GATEWAY_MAX_BODY_BYTES": 1_048_576,
    "GATEWAY_KEY_REFRESH_SECONDS": 5.0,
    "GATEWAY_CONNECT_TIMEOUT": 5.0,
    "GATEWAY_READ_TIMEOUT": 120.0,
}
WHOLE = {
    "GATEWAY_NOT_READY_RETRY_AFTER_SECONDS",
    "GATEWAY_DEFAULT_MAX_TOKENS",
    "GATEWAY_MAX_TOKENS_CAP",
    "GATEWAY_MAX_BODY_BYTES",
}


def field(name: str) -> str:
    return name.removeprefix("GATEWAY_").lower()


@pytest.fixture
def base_env(monkeypatch: pytest.MonkeyPatch) -> pytest.MonkeyPatch:
    """The settings Compose always sets (internal wiring), and none of the site settings."""
    for name in list(os.environ):
        if name.startswith("GATEWAY_"):
            monkeypatch.delenv(name)
    monkeypatch.setenv("GATEWAY_ROUTES_TOKEN", "r" * 32)
    monkeypatch.setenv("GATEWAY_METRICS_TOKEN", "m" * 32)
    return monkeypatch


def start_errors(capsys: pytest.CaptureFixture[str]) -> tuple[int | str | None, list[str]]:
    with pytest.raises(SystemExit) as stopped:
        create_app()
    return stopped.value.code, capsys.readouterr().err.splitlines()


@pytest.mark.parametrize("name", EXPECTED)
def test_rule_2_a_setting_missing_from_env_keeps_its_default(base_env, name: str) -> None:
    assert getattr(Settings(), field(name)) == EXPECTED[name]


@pytest.mark.parametrize("name", EXPECTED)
def test_rule_2_a_setting_with_no_value_keeps_its_default(base_env, name: str) -> None:
    base_env.setenv(name, "")
    assert getattr(Settings(), field(name)) == EXPECTED[name]


@pytest.mark.parametrize("name", EXPECTED)
def test_rule_6_a_value_of_the_right_kind_is_used(base_env, name: str) -> None:
    base_env.setenv(name, "7")
    assert getattr(Settings(), field(name)) == 7


@pytest.mark.parametrize("name", sorted(WHOLE))
def test_rule_5_and_6_a_fraction_for_a_whole_number_stops_the_start(
    base_env, capsys: pytest.CaptureFixture[str], name: str
) -> None:
    base_env.setenv(name, "1.5")
    code, lines = start_errors(capsys)
    assert code == 1
    assert f"error: .env: {name} must be a whole number" in lines


@pytest.mark.parametrize("name", sorted(set(EXPECTED) - WHOLE))
def test_rule_5_and_6_text_for_a_number_stops_the_start(
    base_env, capsys: pytest.CaptureFixture[str], name: str
) -> None:
    base_env.setenv(name, "abc")
    code, lines = start_errors(capsys)
    assert code == 1
    assert f"error: .env: {name} must be a number" in lines


def test_rule_5_the_real_start_command_shows_the_line_and_exits(base_env) -> None:
    """As the container starts it: uvicorn with the app factory."""
    env = {**os.environ, "GATEWAY_MAX_BODY_BYTES": "lots"}
    result = subprocess.run(
        [sys.executable, "-m", "uvicorn", "gateway.main:create_app", "--factory", "--port", "0"],
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode != 0
    assert "error: .env: GATEWAY_MAX_BODY_BYTES must be a whole number" in result.stderr


def template_lines() -> dict[str, str]:
    found = {}
    for line in TEMPLATE.read_text().splitlines():
        match = re.fullmatch(r"# ((?:CONTROLPLANE|GATEWAY)_[A-Z0-9_]+)=(.*)", line)
        if match:
            found[match.group(1)] = match.group(2)
    return found


def test_rule_8_the_template_lists_every_gateway_setting_once() -> None:
    names = [n for n in template_lines() if n.startswith("GATEWAY_")]
    assert sorted(names) == sorted(EXPECTED)
    text = TEMPLATE.read_text()
    for name in EXPECTED:
        assert len(re.findall(rf"^# {name}=", text, re.M)) == 1


def test_rule_8_the_template_shows_each_default(base_env) -> None:
    for name, value in template_lines().items():
        if not name.startswith("GATEWAY_"):
            continue
        base_env.setenv(name, value)
        assert getattr(Settings(), field(name)) == EXPECTED[name], name
        base_env.delenv(name)


def test_rule_10_no_site_setting_is_a_secret() -> None:
    for name in EXPECTED:
        assert not re.search(r"_TOKEN$|PASSWORD|SECRET|PRIVATE|_KEY$", name), name
        annotation = Settings.model_fields[field(name)].annotation
        assert "Secret" not in str(annotation), name
