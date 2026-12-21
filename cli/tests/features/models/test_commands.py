"""`platform model ...`: what the user types and sees (rules 4 to 21)."""

import json

import httpx

from platform_cli.core import client
from platform_cli.core.client import NO_READ_TIMEOUT
from platform_cli.main import app
from support import runner

VERSION_PATH = "/admin/models/qwen3-0.6b/versions/1"
DETAIL = {
    "name": "qwen3-0.6b",
    "version": "1",
    "format": "safetensors",
    "engine": "vllm",
    "size_bytes": 1_503_238_553,
    "license": "apache-2.0",
    "created_at": "2026-11-14T10:00:00.123456Z",
    "description": None,
    "path": "qwen3-0.6b",
    "sha256": "ab" * 32,
    "quantization": "bfloat16",
    "parameter_count": 596_049_920,
    "weights_bytes": 1_503_000_000,
    "num_layers": 28,
    "num_kv_heads": 8,
    "head_dim": 128,
    "max_context": 40960,
    "added_by": "admin",
    "files": [{"path": "config.json", "size_bytes": 726, "sha256": "cd" * 32}],
    "deployment": None,
}


def test_rule_04_add_sends_path_name_version_license_and_description(cp):
    cp.responses[("POST", "/admin/models")] = httpx.Response(201, json=DETAIL)

    result = runner.invoke(
        app,
        [
            "model",
            "add",
            "qwen3-0.6b",
            "--name",
            "qwen3-0.6b",
            "--version",
            "1",
            "--license",
            "apache-2.0",
            "--description",
            "small chat",
        ],
    )

    assert result.exit_code == 0, result.output
    assert json.loads(cp.seen[0].content) == {
        "path": "qwen3-0.6b",
        "name": "qwen3-0.6b",
        "version": "1",
        "license": "apache-2.0",
        "description": "small chat",
    }


def test_rule_05_bad_name_shows_the_allowed_characters(cp):
    message = "a model name may use small letters, numbers, '.', '-' and '_', starting with ..."
    detail = [{"loc": ["body", "name"], "msg": f"Value error, {message}"}]
    cp.responses[("POST", "/admin/models")] = httpx.Response(422, json={"detail": detail})

    result = runner.invoke(app, ["model", "add", "x", "--name", "Bad", "--version", "1"])

    assert result.exit_code == 1
    assert result.stderr.endswith(f"error: request failed (422): {message}\n")


def test_rule_10_add_says_it_is_hashing_and_waits_as_long_as_needed(cp, monkeypatch):
    seen_timeouts = []
    real_call = client.api_request

    def recording(method, path, **kwargs):
        seen_timeouts.append(kwargs.get("timeout"))
        return real_call(method, path, **kwargs)

    monkeypatch.setattr(client, "api_request", recording)
    cp.responses[("POST", "/admin/models")] = httpx.Response(201, json=DETAIL)

    result = runner.invoke(app, ["model", "add", "q", "--name", "q", "--version", "1"])

    assert result.exit_code == 0, result.output
    assert "Reading and hashing files" in result.stderr
    assert seen_timeouts == [NO_READ_TIMEOUT]
    assert NO_READ_TIMEOUT.read is None


def test_rule_11_add_prints_one_summary(cp):
    cp.responses[("POST", "/admin/models")] = httpx.Response(201, json=DETAIL)

    result = runner.invoke(app, ["model", "add", "q", "--name", "qwen3-0.6b", "--version", "1"])

    assert result.exit_code == 0
    assert result.stdout.splitlines() == [
        "registered qwen3-0.6b:1",
        "  format:       safetensors (runs on vllm, GPU)",
        "  size:         1.4 GB",
        "  parameters:   596M",
        "  max context:  40960 tokens",
        f"  sha256:       {'ab' * 32}",
    ]


def test_rule_12_duplicate_shows_the_servers_message(cp):
    detail = "qwen3-0.6b:1 is already registered"
    cp.responses[("POST", "/admin/models")] = httpx.Response(409, json={"detail": detail})

    result = runner.invoke(app, ["model", "add", "q", "--name", "qwen3-0.6b", "--version", "1"])

    assert result.exit_code == 1
    assert result.stdout == ""
    assert result.stderr.endswith(f"error: request failed (409): {detail}\n")


def test_rule_15_list_prints_a_table(cp):
    gguf = {**DETAIL, "name": "qwen3-0.6b-gguf", "format": "gguf", "engine": "llamacpp"}
    cp.responses[("GET", "/admin/models")] = httpx.Response(200, json={"data": [DETAIL, gguf]})

    result = runner.invoke(app, ["model", "list"])

    assert result.exit_code == 0, result.output
    lines = result.stdout.splitlines()
    assert lines[0].split() == ["NAME", "VERSION", "FORMAT", "ENGINE", "SIZE", "LICENSE", "ADDED"]
    assert lines[1].split() == [
        "qwen3-0.6b",
        "1",
        "safetensors",
        "vllm",
        "1.4",
        "GB",
        "apache-2.0",
        "2026-11-14",
        "10:00:00",
    ]
    assert lines[2].split()[:4] == ["qwen3-0.6b-gguf", "1", "gguf", "llamacpp"]


def test_rule_15_empty_list_prints_only_the_header(cp):
    cp.responses[("GET", "/admin/models")] = httpx.Response(200, json={"data": []})

    result = runner.invoke(app, ["model", "list"])

    assert result.exit_code == 0
    assert result.stdout.split() == [
        "NAME",
        "VERSION",
        "FORMAT",
        "ENGINE",
        "SIZE",
        "LICENSE",
        "ADDED",
    ]


def test_rule_16_show_prints_details_files_and_deployment_state(cp):
    deployed = {**DETAIL, "deployment": {"state": "ready"}}
    cp.responses[("GET", VERSION_PATH)] = httpx.Response(200, json=deployed)

    result = runner.invoke(app, ["model", "show", "qwen3-0.6b:1"])

    assert result.exit_code == 0, result.output
    assert "  deployed:     ready" in result.stdout
    assert "  license:      apache-2.0" in result.stdout
    assert f"    {'cd' * 32}  config.json (726 B)" in result.stdout


def test_rule_17_verify_ok_exits_0(cp):
    cp.responses[("POST", VERSION_PATH + "/verify")] = httpx.Response(
        200, json={"ok": True, "problems": []}
    )

    result = runner.invoke(app, ["model", "verify", "qwen3-0.6b:1"])

    assert result.exit_code == 0
    assert result.stdout == "ok: all files match\n"


def test_rule_17_verify_lists_every_bad_file_and_exits_1(cp):
    problems = [
        {"file": "config.json", "problem": "changed"},
        {"file": "tokenizer.json", "problem": "missing"},
    ]
    cp.responses[("POST", VERSION_PATH + "/verify")] = httpx.Response(
        200, json={"ok": False, "problems": problems}
    )

    result = runner.invoke(app, ["model", "verify", "qwen3-0.6b:1"])

    assert result.exit_code == 1
    assert result.stdout == "changed: config.json\nmissing: tokenizer.json\n"


def test_rule_18_unknown_version_prints_the_error_and_exits_1(cp):
    detail = "qwen3-0.6b:9 is not registered"
    cp.responses[("GET", "/admin/models/qwen3-0.6b/versions/9")] = httpx.Response(
        404, json={"detail": detail}
    )

    result = runner.invoke(app, ["model", "show", "qwen3-0.6b:9"])

    assert result.exit_code == 1
    assert result.stderr == f"error: request failed (404): {detail}\n"


def test_rule_19_delete_says_the_files_were_not_touched(cp):
    cp.responses[("DELETE", VERSION_PATH)] = httpx.Response(200, json=DETAIL)

    result = runner.invoke(app, ["model", "delete", "qwen3-0.6b:1"])

    assert result.exit_code == 0
    assert result.stdout == (
        "deleted qwen3-0.6b:1 from the registry (files in the models folder were not touched)\n"
    )


def test_rule_20_delete_while_deployed_shows_what_to_run(cp):
    detail = "qwen3-0.6b:1 is deployed (state: ready); run platform undeploy qwen3-0.6b:1 first"
    cp.responses[("DELETE", VERSION_PATH)] = httpx.Response(409, json={"detail": detail})

    result = runner.invoke(app, ["model", "delete", "qwen3-0.6b:1"])

    assert result.exit_code == 1
    assert result.stderr == f"error: request failed (409): {detail}\n"


def test_rule_23_a_model_without_a_version_is_refused_before_any_request(cp):
    for command in (["model", "show", "qwen3-0.6b"], ["model", "delete", ":1"]):
        result = runner.invoke(app, command)

        assert result.exit_code == 1
        assert result.stderr == (
            "error: give the model as <name>:<version>, for example qwen3-0.6b:1\n"
        )
    assert cp.seen == []
