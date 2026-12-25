"""Which engine runs which model format (rule 14). Shared by the registry and deployments."""

from enum import StrEnum


class Engine(StrEnum):
    VLLM = "vllm"
    LLAMACPP = "llamacpp"
    # A test server for rollouts (Phase 4 step 5), only with CONTROLPLANE_ALLOW_FAKE_ENGINE.
    FAKE = "fake"


class Device(StrEnum):
    GPU = "gpu"
    CPU = "cpu"


_ENGINE_FOR_FORMAT = {"safetensors": Engine.VLLM, "gguf": Engine.LLAMACPP, "fake": Engine.FAKE}
_DEVICE_FOR_ENGINE = {Engine.VLLM: Device.GPU, Engine.LLAMACPP: Device.CPU, Engine.FAKE: Device.CPU}
# What a fake model server counts as in the CPU fit check (step 5 rule 28).
FAKE_ENGINE_MEMORY_GB = 0.1


class FakeEngineOff(Exception):
    """A fake version while CONTROLPLANE_ALLOW_FAKE_ENGINE is false (step 5 rule 24)."""

    def __init__(self) -> None:
        super().__init__("fake engines are turned off (CONTROLPLANE_ALLOW_FAKE_ENGINE)")


def is_fake_path(path: str) -> bool:
    return path.endswith(".fake.json")


def engine_for_format(model_format: str) -> Engine:
    return _ENGINE_FOR_FORMAT[model_format]


def device_for_engine(engine: Engine) -> Device:
    return _DEVICE_FOR_ENGINE[engine]
