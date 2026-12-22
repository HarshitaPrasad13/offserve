"""Fake engine files (`*.fake.json`): a table of answers and an error percent, for testing
rollouts (Phase 4 step 5, rules 24 and 25). Not a model: nothing in them is ever run."""

import json
from pathlib import Path

from controlplane.core.engines import FAKE_ENGINE_MEMORY_GB, is_fake_path
from controlplane.features.deployments.fit_check import gb_to_bytes
from controlplane.features.registry.inspection.errors import InspectionError
from controlplane.features.registry.inspection.facts import ModelFacts, ModelFileInfo, ModelFormat

FAKE_MAX_CONTEXT = 4096


class BadFakeFile(InspectionError):
    def __init__(self, path: str, problem: str) -> None:
        super().__init__(f"{path} is not a valid fake engine file: {problem}")


def looks_like_fake_file(location: Path) -> bool:
    return location.is_file() and is_fake_path(location.name)


def read_fake_file(location: Path, shown_path: str) -> ModelFacts:
    try:
        content = json.loads(location.read_text())
    except (OSError, ValueError):
        raise BadFakeFile(shown_path, "it is not JSON") from None
    if not isinstance(content, dict) or content.get("engine") != "fake":
        raise BadFakeFile(shown_path, 'it needs "engine": "fake"')
    percent = content.get("error_percent")
    if not isinstance(percent, int) or isinstance(percent, bool) or not 0 <= percent <= 100:
        raise BadFakeFile(shown_path, '"error_percent" must be a whole number from 0 to 100')
    answers = content.get("answers")
    if not isinstance(answers, dict) or not all(
        isinstance(k, str) and isinstance(v, str) for k, v in answers.items()
    ):
        raise BadFakeFile(shown_path, '"answers" must map question text to answer text')
    return ModelFacts(
        format=ModelFormat.FAKE,
        files=(ModelFileInfo(path=location.name, size_bytes=location.stat().st_size),),
        weights_bytes=gb_to_bytes(FAKE_ENGINE_MEMORY_GB),
        quantization="none",
        parameter_count=0,
        num_layers=0,
        num_kv_heads=0,
        head_dim=0,
        kv_bytes_per_value=0,
        max_context=FAKE_MAX_CONTEXT,
    )
