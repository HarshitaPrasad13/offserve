"""RuntimeDriver for Docker, using the Docker Engine API through the `docker` package.

Every container gets labels naming its deployment and its install. The control plane finds its
containers by these labels, never by IDs kept in memory, so it can restart without losing track
of them. It sees only its own install's containers (Phase 6 step 4 rule 1): another install on
the same Docker has its own control plane, which must never be removed, restarted or moved by
this one. Containers from before the install label count as install "offserve".
The `docker` package is synchronous, so each call runs in a worker thread.
"""

import asyncio

import docker
from docker.errors import APIError, ImageNotFound, NotFound
from docker.types import DeviceRequest, EndpointConfig
from docker.types import Mount as DockerMount

from controlplane.runtime.driver import ContainerSpec, ContainerStatus, NetworkMove, StartFailed

MANAGED_LABEL = "offserve.managed"
DEPLOYMENT_LABEL = "offserve.deployment-id"
INSTALL_LABEL = "offserve.install"
# The install that containers without INSTALL_LABEL belong to: the only one before the label.
FIRST_INSTALL = "offserve"
STOP_TIMEOUT_SECONDS = 10


class DockerDriver:
    """`network` is the internal model network (Phase 5 step 4): model containers are put on
    it, and only on it, so they cannot reach the internet, this machine or the database."""

    def __init__(
        self,
        network: str,
        install: str = FIRST_INSTALL,
        client: docker.DockerClient | None = None,
    ) -> None:
        self._network = network
        self._install = install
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

    async def isolate(self, deployment_id: str) -> NetworkMove | None:
        return await asyncio.to_thread(self._isolate, deployment_id)

    def _start(self, deployment_id: str, spec: ContainerSpec) -> None:
        # create + start, never `run`: `run` downloads a missing image from the internet,
        # and this platform must work offline. A missing image is reported instead.
        try:
            container = self._client.containers.create(
                spec.image,
                list(spec.command),
                name=spec.name,
                labels={
                    MANAGED_LABEL: "true",
                    DEPLOYMENT_LABEL: deployment_id,
                    INSTALL_LABEL: self._install,
                },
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
                # Locked down when the adapter asks for it (Phase 5 step 5, rule 20).
                user=spec.user,
                read_only=spec.read_only,
                tmpfs=dict.fromkeys(spec.tmpfs, "") or None,
                security_opt=["no-new-privileges:true"] if spec.no_new_privileges else None,
                cap_drop=list(spec.cap_drop) or None,
            )
        except ImageNotFound:
            raise StartFailed(
                f"image {spec.image} is not on this machine; load it first with: "
                f"docker pull {spec.image}"
            ) from None
        except APIError as exc:
            raise StartFailed(self._start_error(exc)) from None
        try:
            container.start()
        except APIError as exc:
            # For example: no GPU available, or no model network. Do not leave a half-made
            # container behind.
            container.remove(force=True)
            raise StartFailed(self._start_error(exc)) from None

    def _start_error(self, exc: APIError) -> str:
        text = _api_error_text(exc)
        # Never fall back to another network: say what is missing (Phase 5 step 4 rule 7).
        if f"network {self._network} not found" in text:
            return f"network {self._network} not found; run ./dev.sh up"
        return text

    def _isolate(self, deployment_id: str) -> NetworkMove | None:
        """Connect first, then disconnect, so the model's name always answers on the model
        network and chats in progress are not cut off."""
        for container in self._containers(deployment_id):
            networks = container.attrs.get("NetworkSettings", {}).get("Networks") or {}
            others = tuple(sorted(n for n in networks if n != self._network))
            if not others:
                return None
            if self._network not in networks:
                # The name the gateway uses (an alias), kept from the network it was on.
                aliases = sorted(
                    {
                        alias
                        for endpoint in networks.values()
                        for alias in endpoint.get("Aliases") or ()
                        if alias != container.name and not container.id.startswith(alias)
                    }
                )
                self._client.networks.get(self._network).connect(container, aliases=aliases or None)
            for name in others:
                self._client.networks.get(name).disconnect(container)
            return NetworkMove(container.name, others, self._network)
        return None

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

    def _mine(self, container) -> bool:
        return container.labels.get(INSTALL_LABEL, FIRST_INSTALL) == self._install

    def _managed_deployment_ids(self) -> set[str]:
        containers = self._client.containers.list(
            all=True, filters={"label": f"{MANAGED_LABEL}=true"}
        )
        return {
            c.labels[DEPLOYMENT_LABEL]
            for c in containers
            if DEPLOYMENT_LABEL in c.labels and self._mine(c)
        }

    def _containers(self, deployment_id: str) -> list:
        containers = self._client.containers.list(
            all=True, filters={"label": f"{DEPLOYMENT_LABEL}={deployment_id}"}
        )
        return [c for c in containers if self._mine(c)]


def _api_error_text(exc: APIError) -> str:
    explanation = exc.explanation
    if isinstance(explanation, bytes):
        explanation = explanation.decode("utf-8", errors="replace")
    return str(explanation or exc)
