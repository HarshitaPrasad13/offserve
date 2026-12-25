"""Settings a site may change in .env (Phase 7, ".env settings" rules 2, 5, 6, 8 and 10).

Each test name says which rule it checks. The expected names, defaults and ranges are copied
from the agreed rules and docs/phase-2.md, not from the code.
"""

import os
import re
import subprocess
import sys
from pathlib import Path

import pytest
from pydantic import ValidationError

from controlplane.core.config import Settings
from controlplane.main import create_app

REPO = Path(__file__).resolve().parents[3]
TEMPLATE = REPO / "deploy" / "settings.env.example"

# Rule 1's list for the control plane, with each default (rule 2) as docs/phase-2.md gives it.
EXPECTED = {
    "CONTROLPLANE_GPU_MEMORY_GB": 4.0,
    "CONTROLPLANE_CPU_MEMORY_GB": 4.0,
    "CONTROLPLANE_GPU_SHARE_LIMIT": 0.9,
    "CONTROLPLANE_DEFAULT_GPU_SHARE": 0.6,
    "CONTROLPLANE_DEFAULT_MAX_MODEL_LEN": 2048,
    "CONTROLPLANE_GPU_OVERHEAD_GB": 0.5,
    "CONTROLPLANE_CPU_OVERHEAD_GB": 0.5,
    "CONTROLPLANE_LLAMACPP_CACHE_RAM_MB": 512,
    "CONTROLPLANE_EVAL_GATE_MARGIN": 10.0,
    "CONTROLPLANE_DRAIN_TIMEOUT_SECONDS": 60.0,
    "CONTROLPLANE_ALLOW_FAKE_ENGINE": False,
    "CONTROLPLANE_DEFAULT_BURST": 20,
    "CONTROLPLANE_DEFAULT_REFILL_PER_SECOND": 2.0,
}

# Rule 6: (setting, accepted values, refused values with the message rule 5 shows for them).
RANGES = [
    (
        "CONTROLPLANE_GPU_MEMORY_GB",
        ["0.5", "24"],
        [
            ("0", "must be greater than 0"),
            ("-1", "must be greater than 0"),
            ("abc", "must be a number"),
        ],
    ),
    ("CONTROLPLANE_CPU_MEMORY_GB", ["1", "16"], [("0", "must be greater than 0")]),
    (
        "CONTROLPLANE_GPU_SHARE_LIMIT",
        ["0.1", "1"],
        [("0", "must be greater than 0"), ("1.5", "must be at most 1")],
    ),
    (
        "CONTROLPLANE_DEFAULT_GPU_SHARE",
        ["0.4", "1"],
        [("0", "must be greater than 0"), ("2", "must be at most 1")],
    ),
    (
        "CONTROLPLANE_DEFAULT_MAX_MODEL_LEN",
        ["1", "4096"],
        [("0", "must be at least 1"), ("1.5", "must be a whole number")],
    ),
    ("CONTROLPLANE_GPU_OVERHEAD_GB", ["0", "1"], [("-0.1", "must be at least 0")]),
    ("CONTROLPLANE_CPU_OVERHEAD_GB", ["0", "1"], [("-1", "must be at least 0")]),
    (
        "CONTROLPLANE_LLAMACPP_CACHE_RAM_MB",
        ["0", "1024"],
        [("-1", "must be at least 0"), ("0.5", "must be a whole number")],
    ),
    (
        "CONTROLPLANE_EVAL_GATE_MARGIN",
        ["0", "100"],
        [("-1", "must be at least 0"), ("101", "must be at most 100")],
    ),
    (
        "CONTROLPLANE_DRAIN_TIMEOUT_SECONDS",
        ["0", "300"],
        [("-1", "must be at least 0"), ("inf", "must be a finite number")],
    ),
    ("CONTROLPLANE_ALLOW_FAKE_ENGINE", ["true", "false"], [("maybe", "must be true or false")]),
    (
        "CONTROLPLANE_DEFAULT_BURST",
        ["1", "100"],
        [("0", "must be at least 1"), ("2.5", "must be a whole number")],
    ),
    (
        "CONTROLPLANE_DEFAULT_REFILL_PER_SECOND",
        ["0.5", "10"],
        [("0", "must be greater than 0"), ("inf", "must be a finite number")],
    ),
]


def field(name: str) -> str:
    return name.removeprefix("CONTROLPLANE_").lower()


@pytest.fixture
def base_env(monkeypatch: pytest.MonkeyPatch) -> pytest.MonkeyPatch:
    """The settings Compose always sets (internal wiring), and none of the site settings."""
    for name in list(os.environ):
        if name.startswith("CONTROLPLANE_"):
            monkeypatch.delenv(name)
    monkeypatch.setenv("CONTROLPLANE_DATABASE_URL", "postgresql+asyncpg://u@h/db")
    monkeypatch.setenv("CONTROLPLANE_ADMIN_TOKEN", "a" * 32)
    monkeypatch.setenv("CONTROLPLANE_ROUTES_TOKEN", "r" * 32)
    monkeypatch.setenv("CONTROLPLANE_METRICS_TOKEN", "m" * 32)
    return monkeypatch


def start_errors(capsys: pytest.CaptureFixture[str]) -> tuple[int | str | None, list[str]]:
    """Start the app as the container does; return its exit code and its stderr lines."""
    with pytest.raises(SystemExit) as stopped:
        create_app()
    return stopped.value.code, capsys.readouterr().err.splitlines()


@pytest.mark.parametrize("name", EXPECTED)
def test_rule_2_a_setting_missing_from_env_keeps_its_default(base_env, name: str) -> None:
    assert getattr(Settings(), field(name)) == EXPECTED[name]


@pytest.mark.parametrize("name", EXPECTED)
def test_rule_2_a_setting_with_no_value_keeps_its_default(base_env, name: str) -> None:
    # Compose passes "" for a setting that .env leaves out (rule 1's pass-through).
    base_env.setenv(name, "")
    assert getattr(Settings(), field(name)) == EXPECTED[name]


@pytest.mark.parametrize(
    ("name", "value"), [(name, value) for name, ok, _ in RANGES for value in ok]
)
def test_rule_6_values_inside_the_range_are_used(base_env, name: str, value: str) -> None:
    base_env.setenv(name, value)
    got = getattr(Settings(), field(name))
    expected = {"true": True, "false": False}.get(value, None)
    assert got == (expected if expected is not None else float(value))


@pytest.mark.parametrize(
    ("name", "value", "message"),
    [(name, value, message) for name, _, bad in RANGES for value, message in bad],
)
def test_rule_5_and_6_a_wrong_value_stops_the_start_with_one_clear_line(
    base_env, capsys: pytest.CaptureFixture[str], name: str, value: str, message: str
) -> None:
    base_env.setenv(name, value)
    code, lines = start_errors(capsys)
    assert code == 1
    assert f"error: .env: {name} {message}" in lines


def test_rule_5_every_wrong_setting_gets_its_own_line(
    base_env, capsys: pytest.CaptureFixture[str]
) -> None:
    base_env.setenv("CONTROLPLANE_GPU_MEMORY_GB", "0")
    base_env.setenv("CONTROLPLANE_EVAL_GATE_MARGIN", "101")
    code, lines = start_errors(capsys)
    assert code == 1
    assert "error: .env: CONTROLPLANE_GPU_MEMORY_GB must be greater than 0" in lines
    assert "error: .env: CONTROLPLANE_EVAL_GATE_MARGIN must be at most 100" in lines


def test_rule_5_the_real_start_command_shows_the_line_and_exits(base_env) -> None:
    """As the container starts it: uvicorn with the app factory."""
    env = {**os.environ, "CONTROLPLANE_GPU_MEMORY_GB": "0"}
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "controlplane.main:create_app",
            "--factory",
            "--port",
            "0",
        ],
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode != 0
    assert "error: .env: CONTROLPLANE_GPU_MEMORY_GB must be greater than 0" in result.stderr


def test_rule_5_a_wrong_internal_setting_is_not_blamed_on_env(
    base_env, capsys: pytest.CaptureFixture[str]
) -> None:
    base_env.setenv("CONTROLPLANE_ADMIN_TOKEN", "short")
    with pytest.raises((SystemExit, ValidationError)):
        create_app()
    assert "error: .env:" not in capsys.readouterr().err


def template_lines() -> dict[str, str]:
    found = {}
    for line in TEMPLATE.read_text().splitlines():
        match = re.fullmatch(r"# ((?:CONTROLPLANE|GATEWAY)_[A-Z0-9_]+)=(.*)", line)
        if match:
            found[match.group(1)] = match.group(2)
    return found


def test_rule_8_the_template_lists_every_control_plane_setting_once() -> None:
    names = [n for n in template_lines() if n.startswith("CONTROLPLANE_")]
    assert sorted(names) == sorted(EXPECTED)
    text = TEMPLATE.read_text()
    for name in EXPECTED:
        assert len(re.findall(rf"^# {name}=", text, re.M)) == 1


def test_rule_8_every_line_of_the_template_is_a_comment() -> None:
    for line in TEMPLATE.read_text().splitlines():
        assert line == "" or line.startswith("#"), line


def test_rule_8_the_template_shows_each_default(base_env) -> None:
    for name, value in template_lines().items():
        if not name.startswith("CONTROLPLANE_"):
            continue
        base_env.setenv(name, value)
        assert getattr(Settings(), field(name)) == EXPECTED[name], name
        base_env.delenv(name)


def test_rule_10_no_site_setting_is_a_secret() -> None:
    for name in EXPECTED:
        assert not re.search(r"_TOKEN$|PASSWORD|SECRET|PRIVATE|_KEY$", name), name
        annotation = Settings.model_fields[field(name)].annotation
        assert "Secret" not in str(annotation), name
