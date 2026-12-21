"""App wiring: health check."""

from httpx import AsyncClient


async def test_healthz_needs_no_auth(client: AsyncClient) -> None:
    response = await client.get("/healthz", headers={"Authorization": ""})
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
