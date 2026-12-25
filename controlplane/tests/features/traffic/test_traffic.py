"""Phase 4 step 3: traffic split, control plane side. Each test name starts with the number of
the approved split rule it checks. The gateway side (which copy gets each chat) is tested in
the gateway's own tests."""

from collections.abc import Callable
from pathlib import Path

from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from fakes.runtime import FakeClock
from support import METRICS_HEADERS, SESSION_TOKEN, deploy, register_cpu_model, routes, undeploy

NAME = "qwen3-0.6b-gguf"
TRAFFIC = f"/admin/traffic/{NAME}"


async def _ready(client: AsyncClient, models_dir: Path, reconcile, *versions: str) -> None:
    for version in versions:
        await register_cpu_model(client, models_dir, version=version)
        assert (await deploy(client, NAME, version)).status_code == 201
    await reconcile()
    await reconcile()


async def _set(client: AsyncClient, version: str, percent, rest: str, name: str = NAME):
    return await client.put(
        f"/admin/traffic/{name}", json={"version": version, "percent": percent, "rest": rest}
    )


def _route(found: list[dict], name: str = NAME) -> dict:
    return next(r for r in found if r["model"] == name)


# ---- rule 1: set a split; the answer says who gets what ----


async def test_split_rule1_set_stores_the_split_and_answers_both_shares(
    client: AsyncClient, models_dir: Path, reconcile
) -> None:
    await _ready(client, models_dir, reconcile, "1", "2")

    response = await _set(client, "2", 10, "1")

    assert response.status_code == 200, response.text
    assert response.json() == {
        "model": NAME,
        "split": [
            {"version": "2", "percent": 10, "state": "ready"},
            {"version": "1", "percent": 90, "state": "ready"},
        ],
    }


# ---- rule 2: whole percents from 0 to 100 ----


async def test_split_rule2_percent_outside_0_to_100_or_not_whole_is_422(
    client: AsyncClient, models_dir: Path, reconcile
) -> None:
    await _ready(client, models_dir, reconcile, "1", "2")

    answers = [(await _set(client, "2", p, "1")).status_code for p in (-1, 101, 10.5, "ten")]
    edges = [(await _set(client, "2", p, "1")).status_code for p in (0, 100)]

    assert answers == [422, 422, 422, 422]
    assert edges == [200, 200]


# ---- rule 3: two different versions ----


async def test_split_rule3_the_same_version_twice_is_422(
    client: AsyncClient, models_dir: Path, reconcile
) -> None:
    await _ready(client, models_dir, reconcile, "1")

    response = await _set(client, "1", 10, "1")

    assert response.status_code == 422
    assert response.json() == {"detail": "the two versions must be different"}


# ---- rule 4: unknown versions ----


async def test_split_rule4_an_unregistered_version_is_404(
    client: AsyncClient, models_dir: Path, reconcile
) -> None:
    await _ready(client, models_dir, reconcile, "1")

    new_unknown = await _set(client, "9", 10, "1")
    rest_unknown = await _set(client, "1", 10, "9")

    assert new_unknown.status_code == 404
    assert new_unknown.json() == {"detail": f"{NAME}:9 is not registered"}
    assert rest_unknown.status_code == 404
    assert rest_unknown.json() == {"detail": f"{NAME}:9 is not registered"}


# ---- rule 5: both versions must be ready ----


async def test_split_rule5_a_version_that_is_not_ready_is_409(
    client: AsyncClient, models_dir: Path, reconcile
) -> None:
    await _ready(client, models_dir, reconcile, "1")
    await register_cpu_model(client, models_dir, version="2")
    never_deployed = await _set(client, "2", 10, "1")
    await deploy(client, NAME, "2")
    await reconcile()  # version 2 is now loading
    loading = await _set(client, "1", 90, "2")

    assert never_deployed.status_code == 409
    assert never_deployed.json() == {
        "detail": f"{NAME}:2 is not deployed; deploy it and wait until it is ready"
    }
    assert loading.status_code == 409
    assert loading.json() == {
        "detail": f"{NAME}:2 is not ready (state: loading); deploy it and wait until it is ready"
    }
    assert (await client.get(TRAFFIC)).json()["split"] is None


# ---- rule 6: one split per model name; setting again replaces it ----


async def test_split_rule6_setting_again_replaces_the_split(
    client: AsyncClient, models_dir: Path, reconcile
) -> None:
    await _ready(client, models_dir, reconcile, "1", "2", "3")
    await _set(client, "2", 10, "1")

    await _set(client, "3", 25, "2")

    assert (await client.get(TRAFFIC)).json()["split"] == [
        {"version": "3", "percent": 25, "state": "ready"},
        {"version": "2", "percent": 75, "state": "ready"},
    ]
    assert _route(await routes(client))["split"] == {"3": 25, "2": 75}


# ---- rule 7: the gateway is told the split (it reads the routes every 2 s) ----


async def test_split_rule7_routes_carry_the_split_for_the_gateway(
    client: AsyncClient, models_dir: Path, reconcile
) -> None:
    await _ready(client, models_dir, reconcile, "1", "2")

    await _set(client, "2", 10, "1")

    route = _route(await routes(client))
    assert route["split"] == {"2": 10, "1": 90}
    assert sorted(c["version"] for c in route["ready"]) == ["1", "2"]


# ---- rule 9: a version in the split that goes down stays in the split ----


async def test_split_rule9_the_split_is_kept_when_one_version_is_not_ready(
    client: AsyncClient, models_dir: Path, reconcile
) -> None:
    await _ready(client, models_dir, reconcile, "1", "2")
    await _set(client, "2", 10, "1")

    await undeploy(client, NAME, "2")  # draining: no new chats

    route = _route(await routes(client))
    assert route["split"] == {"2": 10, "1": 90}
    assert [c["version"] for c in route["ready"]] == ["1"]
    assert (await client.get(TRAFFIC)).json()["split"][0] == {
        "version": "2",
        "percent": 10,
        "state": "draining",
    }


# ---- rule 11: without a split, nothing changes ----


async def test_split_rule11_without_a_split_routes_have_no_split(
    client: AsyncClient, models_dir: Path, reconcile
) -> None:
    await _ready(client, models_dir, reconcile, "1", "2")

    route = _route(await routes(client))

    assert route["split"] is None
    assert sorted(c["version"] for c in route["ready"]) == ["1", "2"]


# ---- rule 12: show ----


async def test_split_rule12_show_without_a_split_says_none(
    client: AsyncClient, models_dir: Path, reconcile
) -> None:
    await _ready(client, models_dir, reconcile, "1")

    response = await client.get(TRAFFIC)

    assert response.status_code == 200
    assert response.json() == {"model": NAME, "split": None}


# ---- rule 13: clear ----


async def test_split_rule13_clear_removes_the_split_and_clearing_again_is_fine(
    client: AsyncClient, models_dir: Path, reconcile
) -> None:
    await _ready(client, models_dir, reconcile, "1", "2")
    await _set(client, "2", 10, "1")

    first = await client.delete(TRAFFIC)
    second = await client.delete(TRAFFIC)

    assert (first.status_code, first.json()) == (200, {"model": NAME, "removed": True})
    assert (second.status_code, second.json()) == (200, {"model": NAME, "removed": False})
    assert (await client.get(TRAFFIC)).json()["split"] is None
    assert _route(await routes(client))["split"] is None


# ---- rule 14: the deployment list carries each version's share ----


async def test_split_rule14_deployment_list_shows_each_versions_share(
    client: AsyncClient, models_dir: Path, reconcile
) -> None:
    await _ready(client, models_dir, reconcile, "1", "2", "3")
    await _set(client, "2", 10, "1")

    items = (await client.get("/admin/deployments")).json()["data"]

    shares = {item["version"]: item["traffic_percent"] for item in items}
    assert shares == {"1": 90, "2": 10, "3": None}


# ---- rule 15: stored in the database, so a restart keeps it ----


async def test_split_rule15_the_split_survives_a_control_plane_restart(
    client: AsyncClient, models_dir: Path, reconcile, make_app: Callable[..., FastAPI]
) -> None:
    await _ready(client, models_dir, reconcile, "1", "2")
    await _set(client, "2", 25, "1")

    restarted = make_app()
    headers = {"Authorization": f"Bearer {SESSION_TOKEN}"}
    async with AsyncClient(
        transport=ASGITransport(app=restarted), base_url="http://test", headers=headers
    ) as after:
        shown = (await after.get(TRAFFIC)).json()["split"]
        route = _route(await routes(after))
    await restarted.state.engine.dispose()

    assert [(s["version"], s["percent"]) for s in shown] == [("2", 25), ("1", 75)]
    assert route["split"] == {"2": 25, "1": 75}


# ---- rule 16: deleting a version deletes its split ----


async def test_split_rule16_deleting_a_version_in_the_split_removes_the_split(
    client: AsyncClient, models_dir: Path, reconcile, clock: FakeClock
) -> None:
    await _ready(client, models_dir, reconcile, "1", "2")
    await _set(client, "2", 10, "1")
    await undeploy(client, NAME, "2")
    clock.advance(seconds=6)
    await reconcile()
    await reconcile()

    deleted = await client.delete(f"/admin/models/{NAME}/versions/2")

    assert deleted.status_code in (200, 204), deleted.text
    assert (await client.get(TRAFFIC)).json()["split"] is None
    assert _route(await routes(client))["split"] is None


# ---- rule 17: admin token ----


async def test_split_rule17_traffic_endpoints_need_the_admin_token(
    client: AsyncClient, models_dir: Path, reconcile
) -> None:
    await _ready(client, models_dir, reconcile, "1", "2")
    no_token = {"Authorization": ""}

    answers = [
        (
            await client.put(
                TRAFFIC, json={"version": "2", "percent": 10, "rest": "1"}, headers=no_token
            )
        ).status_code,
        (await client.get(TRAFFIC, headers=no_token)).status_code,
        (await client.delete(TRAFFIC, headers=no_token)).status_code,
    ]

    assert answers == [401, 401, 401]
    assert (await client.get(TRAFFIC)).json()["split"] is None


# ---- rule 18: no new metrics ----


async def test_split_rule18_metrics_have_no_traffic_or_version_numbers(
    client: AsyncClient, models_dir: Path, reconcile
) -> None:
    await _ready(client, models_dir, reconcile, "1", "2")
    before = (await client.get("/metrics", headers=METRICS_HEADERS)).text
    await _set(client, "2", 10, "1")

    after = (await client.get("/metrics", headers=METRICS_HEADERS)).text

    names = {line.split("{")[0].split(" ")[0] for line in after.splitlines() if line[:1] != "#"}
    names_before = {
        line.split("{")[0].split(" ")[0] for line in before.splitlines() if line[:1] != "#"
    }
    assert names == names_before
    assert "version=" not in after
