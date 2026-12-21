"""RuntimeDriver for Docker, using the Docker Engine API through the `docker` package.

Every container gets labels naming its deployment. The control plane finds its containers by
these labels, never by IDs kept in memory, so it can restart without losing track of them.
The `docker` package is synchronous, so each call runs in a worker thread.
"""

import asyncio

import docker
from docker.errors import APIError, ImageNotFound, NotFound
from docker.types import DeviceRequest, EndpointConfig
from docker.types import Mount as DockerMount

from controlplane.runtime.driver import ContainerSpec, ContainerStatus, StartFailed

MANAGED_LABEL = "offserve.managed"
DEPLOYMENT_LABEL = "offserve.deployment-id"
STOP_TIMEOUT_SECONDS = 10


class DockerDriver:
    def __init__(self, network: str, client: docker.DockerClient | None = None) -> None:
        self._network = network
        self._client = client or docker.from_env()

    async def start(self, deployment_id: str, spec: ContainerSpec) -> None:
        await asyncio.to_thread(self._start, deployment_id, spec)

    async def remove(self, deployment_id: str) -> None:
        await asyncio.to_thread(self._remove, deployment_id)

    async def inspect(self, deployment_id: str) -> ContainerStatus | None:
        return await asyncio.to_thread(self._inspect, deployment_id)

    async def logs(self, deployment_id: str, tail: int) -> str | None:
        return await asyncio.to_thread(self._logs, deployment_id, tail)

    async def managed_deployment_ids(self) -> set[str]:
        return await asyncio.to_thread(self._managed_deployment_ids)

    def _start(self, deployment_id: str, spec: ContainerSpec) -> None:
        # create + start, never `run`: `run` downloads a missing image from the internet,
        # and this platform must work offline. A missing image is reported instead.
        try:
            container = self._client.containers.create(
                spec.image,
                list(spec.command),
                name=spec.name,
                labels={MANAGED_LABEL: "true", DEPLOYMENT_LABEL: deployment_id},
                environment=spec.environment,
                mounts=[
                    DockerMount(m.target, m.source, type="bind", read_only=m.read_only)
                    for m in spec.mounts
                ],
                network=self._network,
                networking_config=self._networking_config(spec),
                device_requests=[DeviceRequest(count=1, capabilities=[["gpu"]])]
                if spec.gpu
                else None,
                # vLLM's worker processes share memory through /dev/shm.
                ipc_mode="host" if spec.gpu else None,
            )
        except ImageNotFound:
            raise StartFailed(
                f"image {spec.image} is not on this machine; load it first with: "
                f"docker pull {spec.image}"
            ) from None
        except APIError as exc:
            raise StartFailed(_api_error_text(exc)) from None
        try:
            container.start()
        except APIError as exc:
            # For example: no GPU available. Do not leave a half-made container behind.
            container.remove(force=True)
            raise StartFailed(_api_error_text(exc)) from None

    def _networking_config(self, spec: ContainerSpec) -> dict[str, EndpointConfig] | None:
        if not spec.network_alias:
            return None
        return {
            self._network: EndpointConfig(
                self._client.api.api_version, aliases=[spec.network_alias]
            )
        }

    def _remove(self, deployment_id: str) -> None:
        for container in self._containers(deployment_id):
            try:
                container.remove(force=True)
            except NotFound:
                pass

    def _inspect(self, deployment_id: str) -> ContainerStatus | None:
        containers = self._containers(deployment_id)
        if not containers:
            return None
        state = containers[0].attrs.get("State", {})
        return ContainerStatus(
            running=state.get("Status") == "running",
            exit_code=state.get("ExitCode"),
        )

    def _logs(self, deployment_id: str, tail: int) -> str | None:
        containers = self._containers(deployment_id)
        if not containers:
            return None
        try:
            output = containers[0].logs(tail=tail, stdout=True, stderr=True)
        except NotFound:
            return None
        return output.decode("utf-8", errors="replace")

    def _managed_deployment_ids(self) -> set[str]:
        containers = self._client.containers.list(
            all=True, filters={"label": f"{MANAGED_LABEL}=true"}
        )
        return {c.labels[DEPLOYMENT_LABEL] for c in containers if DEPLOYMENT_LABEL in c.labels}

    def _containers(self, deployment_id: str) -> list:
        return self._client.containers.list(
            all=True, filters={"label": f"{DEPLOYMENT_LABEL}={deployment_id}"}
        )


def _api_error_text(exc: APIError) -> str:
    explanation = exc.explanation
    if isinstance(explanation, bytes):
        explanation = explanation.decode("utf-8", errors="replace")
    return str(explanation or exc)
