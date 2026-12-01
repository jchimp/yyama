import httpx
import pytest

from tests.metrics import real_outputs
from tests.support import FakeClock
from yyama.core.http import create_client
from yyama.metrics.llama_server import (
    ServerCounters,
    generated_tokens_in_flight,
    parse_server_metrics,
    parse_slots,
    read_server,
)


def _client(transport: httpx.MockTransport) -> httpx.Client:
    return create_client(transport=transport)


def test_parse_server_metrics_reads_the_real_busy_text() -> None:
    counters = parse_server_metrics(real_outputs.METRICS_BUSY)

    assert counters.prompt_tokens_total == 197
    assert counters.generated_tokens_total == 5000
    assert counters.generated_seconds_total == 7.74454
    assert counters.requests_processing == 4
    assert counters.requests_deferred == 2


def test_parse_server_metrics_gives_none_for_missing_names() -> None:
    assert parse_server_metrics("other_metric 1\n") == ServerCounters()


def test_parse_slots_of_real_answers() -> None:
    busy = parse_slots(real_outputs.SLOTS_BUSY)
    after = parse_slots(real_outputs.SLOTS_AFTER_ONE_REQUEST)
    never = parse_slots(real_outputs.SLOTS_NEVER_USED)

    assert busy is not None
    assert [slot.generated_tokens for slot in busy] == [675, 675, 674, 674]
    assert generated_tokens_in_flight(busy) == 675 + 675 + 674 + 674
    assert after is not None
    assert after[0].context_used_tokens == 5044
    assert generated_tokens_in_flight(after) == 0
    assert never is not None
    assert never[0].context_size_tokens == 8192


def test_parse_slots_accepts_next_token_as_object_and_rejects_other_json() -> None:
    body = '[{"id":0,"is_processing":true,"next_token":{"n_decoded":7}}]'

    slots = parse_slots(body)

    assert slots is not None
    assert slots[0].generated_tokens == 7
    assert parse_slots(real_outputs.METRICS_DISABLED_BODY) is None
    assert parse_slots("not json") is None
    assert generated_tokens_in_flight(None) is None


def test_read_server_reads_metrics_and_slots(fake_clock: FakeClock) -> None:
    seen: list[tuple[str, float | None]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.url.path, request.extensions["timeout"]["read"]))
        if request.url.path == "/metrics":
            return httpx.Response(200, text=real_outputs.METRICS_BUSY)
        return httpx.Response(200, text=real_outputs.SLOTS_BUSY)

    sample = read_server(_client(httpx.MockTransport(handler)), "0.0.0.0", 8080, fake_clock)

    assert sample.available
    assert sample.counters.requests_processing == 4
    assert sample.slots is not None
    assert sample.timestamp == fake_clock.monotonic()
    # /metrics first, then /slots, each with a short time limit.
    assert seen == [("/metrics", 2.0), ("/slots", 2.0)]


def test_read_server_keeps_counters_when_slots_fail(fake_clock: FakeClock) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/metrics":
            return httpx.Response(200, text=real_outputs.METRICS_BUSY)
        return httpx.Response(501, text="no slots")

    sample = read_server(_client(httpx.MockTransport(handler)), "127.0.0.1", 8080, fake_clock)

    assert sample.available
    assert sample.slots is None


@pytest.mark.parametrize(
    ("status", "reason"),
    [
        (401, "needs API key"),
        (403, "needs API key"),
        (501, "metrics off"),
        (503, "loading"),
        (500, "HTTP 500"),
    ],
)
def test_read_server_gives_a_reason_for_a_status(
    fake_clock: FakeClock, status: int, reason: str
) -> None:
    transport = httpx.MockTransport(lambda request: httpx.Response(status, text="x"))

    sample = read_server(_client(transport), "127.0.0.1", 8080, fake_clock)

    assert not sample.available
    assert sample.reason == reason
    assert sample.counters == ServerCounters()
    assert sample.slots is None


def test_read_server_does_not_raise_when_the_server_is_gone(fake_clock: FakeClock) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    sample = read_server(_client(httpx.MockTransport(handler)), "127.0.0.1", 8080, fake_clock)

    assert sample.reason == "no answer"
    assert sample.counters == ServerCounters()


def test_read_server_flags_an_answer_without_llama_values(fake_clock: FakeClock) -> None:
    transport = httpx.MockTransport(lambda request: httpx.Response(200, text="up 1\n"))

    sample = read_server(_client(transport), "127.0.0.1", 8080, fake_clock)

    assert sample.reason == "no llama.cpp metrics"
