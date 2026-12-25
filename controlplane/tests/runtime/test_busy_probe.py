"""Phase 4 drain rule 5 (and 7): reading how busy a model server is from its metrics page."""

import httpx

from controlplane.runtime.health import http_busy_probe

LLAMACPP = ("llamacpp:requests_processing", "llamacpp:requests_deferred")
VLLM = ("vllm:num_requests_running", "vllm:num_requests_waiting")
URL = "http://offserve-model-x:8080/metrics"

LLAMACPP_PAGE = """# HELP llamacpp:requests_processing Number of requests processing
# TYPE llamacpp:requests_processing gauge
llamacpp:requests_processing 2
# HELP llamacpp:requests_deferred Number of requests deferred
# TYPE llamacpp:requests_deferred gauge
llamacpp:requests_deferred 1
llamacpp:tokens_predicted_total 5000
"""

VLLM_PAGE = """# TYPE vllm:num_requests_running gauge
vllm:num_requests_running{engine="0",model_name="qwen3-0.6b"} 3.0
# TYPE vllm:num_requests_waiting gauge
vllm:num_requests_waiting{engine="0",model_name="qwen3-0.6b"} 0.0
vllm:num_requests_waiting_by_reason{engine="0",reason="capacity"} 7.0
"""


def _client(handler) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


async def test_drain_rule5_llamacpp_running_plus_queued() -> None:
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        return httpx.Response(200, text=LLAMACPP_PAGE)

    async with _client(handler) as client:
        assert await http_busy_probe(client)(URL, LLAMACPP) == 3
    assert seen == [URL]


async def test_drain_rule5_vllm_lines_with_labels_are_added_up() -> None:
    async with _client(lambda r: httpx.Response(200, text=VLLM_PAGE)) as client:
        assert await http_busy_probe(client)(URL, VLLM) == 3


async def test_drain_rule5_idle_server_is_0() -> None:
    page = "llamacpp:requests_processing 0\nllamacpp:requests_deferred 0\n"
    async with _client(lambda r: httpx.Response(200, text=page)) as client:
        assert await http_busy_probe(client)(URL, LLAMACPP) == 0


async def test_drain_rule7_no_metrics_page_is_no_answer() -> None:
    async with _client(lambda r: httpx.Response(404, text="Not Found")) as client:
        assert await http_busy_probe(client)(URL, LLAMACPP) is None


async def test_drain_rule7_page_without_the_counts_is_no_answer() -> None:
    page = "llamacpp:tokens_predicted_total 5\n"
    async with _client(lambda r: httpx.Response(200, text=page)) as client:
        assert await http_busy_probe(client)(URL, LLAMACPP) is None


async def test_drain_rule7_unreachable_server_is_no_answer() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused")

    async with _client(handler) as client:
        assert await http_busy_probe(client)(URL, LLAMACPP) is None
