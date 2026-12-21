"""Which engine runs which model format (rule 14). Shared by the registry and deployments."""

from enum import StrEnum


class Engine(StrEnum):
    VLLM = "vllm"
    LLAMACPP = "llamacpp"


class Device(StrEnum):
    GPU = "gpu"
    CPU = "cpu"


_ENGINE_FOR_FORMAT = {"safetensors": Engine.VLLM, "gguf": Engine.LLAMACPP}
_DEVICE_FOR_ENGINE = {Engine.VLLM: Device.GPU, Engine.LLAMACPP: Device.CPU}


def engine_for_format(model_format: str) -> Engine:
    return _ENGINE_FOR_FORMAT[model_format]


def device_for_engine(engine: Engine) -> Device:
    return _DEVICE_FOR_ENGINE[engine]
