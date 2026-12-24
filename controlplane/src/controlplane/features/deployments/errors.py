"""Deployment requests that cannot be done. Each message is shown to the user as it is."""

from controlplane.features.deployments.fit_check import MemoryNeed, format_gb, format_share


class DeploymentError(Exception):
    pass


class NotDeployed(DeploymentError):
    def __init__(self, ref: str) -> None:
        super().__init__(f"{ref} is not deployed")


class ContextTooLong(DeploymentError):
    def __init__(self, ref: str, max_context: int) -> None:
        super().__init__(f"{ref} supports at most {max_context} tokens")


class FilesMissing(DeploymentError):
    def __init__(self, ref: str, files: list[str]) -> None:
        super().__init__(f"{ref} cannot start: files are missing: {', '.join(files)}")


class GpuShareNotForCpu(DeploymentError):
    def __init__(self, ref: str) -> None:
        super().__init__(
            f"{ref} runs on the CPU with llama.cpp; --gpu-share is only for GPU models"
        )


class SettingConflict(DeploymentError):
    def __init__(self, ref: str, option: str, current: str) -> None:
        super().__init__(f"{ref} is already deployed with {option} {current}; undeploy it first")


class GpuShareTooBig(DeploymentError):
    def __init__(self, share: float, limit: float) -> None:
        super().__init__(
            f"--gpu-share {format_share(share)} is more than the {format_share(limit)} of the "
            "GPU that models may use in total"
        )


class StillDraining(DeploymentError):
    def __init__(self, ref: str) -> None:
        super().__init__(f"{ref} is still draining; try again when it has stopped")


class StillStopping(DeploymentError):
    def __init__(self, ref: str) -> None:
        super().__init__(f"{ref} is still stopping; try again in a few seconds")


def _parts(need: MemoryNeed) -> str:
    cache = (
        f" + prompt cache {format_gb(need.prompt_cache_bytes)}" if need.prompt_cache_bytes else ""
    )
    return (
        f"needs {format_gb(need.total_bytes)} (weights {format_gb(need.weights_bytes)} + "
        f"KV cache {format_gb(need.kv_cache_bytes)} + overhead {format_gb(need.overhead_bytes)}"
        f"{cache})"
    )


class DoesNotFit(DeploymentError):
    pass


class DoesNotFitGpuShare(DoesNotFit):
    def __init__(self, ref: str, need: MemoryNeed, gpu_bytes: int, share: float) -> None:
        super().__init__(
            f"{ref} does not fit: {_parts(need)}, but its share of the GPU is "
            f"{format_gb(gpu_bytes * share)} ({format_gb(gpu_bytes)} × {format_share(share)}). "
            "Try a smaller --max-model-len or a bigger --gpu-share."
        )


class GpuFull(DoesNotFit):
    def __init__(self, others: list[tuple[str, float]], limit: float) -> None:
        users = ", ".join(f"{ref} already uses {format_share(share)}" for ref, share in others)
        super().__init__(
            f"not enough GPU memory left: {users} of the GPU "
            f"(at most {format_share(limit)} can be used in total)"
        )


class DoesNotFitCpu(DoesNotFit):
    def __init__(
        self, ref: str, need: MemoryNeed, cpu_bytes: int, others: list[tuple[str, int]]
    ) -> None:
        if others:
            free = cpu_bytes - sum(used for _, used in others)
            users = ", ".join(f"{other} uses {format_gb(used)}" for other, used in others)
            where = (
                f"only {format_gb(max(free, 0))} of the {format_gb(cpu_bytes)} CPU memory for "
                f"models is free ({users})"
            )
        else:
            where = f"the CPU memory for models is {format_gb(cpu_bytes)}"
        super().__init__(
            f"{ref} does not fit: {_parts(need)}, but {where}. Try a smaller --max-model-len."
        )
