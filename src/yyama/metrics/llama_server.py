"""One sample of one `llama-server`: `GET /metrics` and `GET /slots` (PRD 4.6).

Ported from `llamaServer.ts` of the reference. A server that does not answer is not an error:
the sample has `None` values and a short `reason`.
"""

from dataclasses import dataclass
from typing import TYPE_CHECKING

from pydantic import BaseModel, TypeAdapter, ValidationError

from yyama.core.clock import Clock
from yyama.metrics.prometheus import metric_value, parse_prometheus_text
from yyama.server.network import server_url

if TYPE_CHECKING:
    import httpx

REQUEST_TIMEOUT = 2.0
"""Seconds for one request. `/metrics` and `/slots` are answered by the main loop of the server
between two decode steps, so a busy server with a large model can need a moment. The client
that the caller gives has its own, longer default, so the limit is set on each request."""

_PREFIX = "llamacpp:"


@dataclass(frozen=True)
class ServerCounters:
    """The values of `GET /metrics` that yyama uses (checked against llama.cpp b12774).

    Every field is None when the server did not give it. The names in the Prometheus text
    have the prefix `llamacpp:`.

    Attributes:
        prompt_tokens_total: `prompt_tokens_total` (counter). Grows while the prompt of a
            request is processed.
        prompt_tokens_cached_total: `prompt_tokens_cached_total` (counter). Absent in older
            releases.
        prompt_seconds_total: `prompt_seconds_total` (counter).
        generated_tokens_total: `tokens_predicted_total` (counter). Grows only when a request
            ENDS, so it stays the same during a generation.
        generated_seconds_total: `tokens_predicted_seconds_total` (counter). Grows only when a
            request ends.
        prompt_tokens_per_second_gauge: `prompt_tokens_seconds` (gauge). The server sets it to
            0 after each read, so it is not used for rates.
        generated_tokens_per_second_gauge: `predicted_tokens_seconds` (gauge). Same.
        requests_processing: `requests_processing` (gauge).
        requests_deferred: `requests_deferred` (gauge).
    """

    prompt_tokens_total: float | None = None
    prompt_tokens_cached_total: float | None = None
    prompt_seconds_total: float | None = None
    generated_tokens_total: float | None = None
    generated_seconds_total: float | None = None
    prompt_tokens_per_second_gauge: float | None = None
    generated_tokens_per_second_gauge: float | None = None
    requests_processing: float | None = None
    requests_deferred: float | None = None


@dataclass(frozen=True)
class SlotStats:
    """One slot of `GET /slots`. A slot handles one request at a time.

    Attributes:
        id: Slot number.
        is_processing: True while the slot works on a request.
        context_size_tokens: `n_ctx` of the slot, or None.
        context_used_tokens: `n_prompt_tokens` of the slot, or None.
        generated_tokens: Tokens that the running request has generated so far. None for an
            idle slot, because the server sets the value back to 0 when the request ends and
            it has a meaning only while the slot is busy.
    """

    id: int
    is_processing: bool
    context_size_tokens: int | None = None
    context_used_tokens: int | None = None
    generated_tokens: int | None = None


@dataclass(frozen=True)
class ServerSample:
    """What one server answered at one moment.

    Attributes:
        timestamp: Time of the `/metrics` read, in seconds of `Clock.monotonic()`. Only the
            difference between two samples has a meaning.
        counters: The metrics. All fields are None when `reason` is set.
        slots: The slots, or None when `/slots` gave no data (the server was started with
            `--no-slots`, the answer was not the expected JSON, or the request failed).
        reason: None when `/metrics` answered. Otherwise a short text for the user: `no
            answer`, `loading`, `needs API key`, `metrics off`, or `HTTP <code>`.
    """

    timestamp: float
    counters: ServerCounters
    slots: tuple[SlotStats, ...] | None = None
    reason: str | None = None

    @property
    def available(self) -> bool:
        """True when `/metrics` answered."""
        return self.reason is None


def parse_server_metrics(text: str) -> ServerCounters:
    """Pick the values that yyama uses out of the text of `GET /metrics`.

    Args:
        text: The body of the answer.
    """
    metrics = parse_prometheus_text(text)

    def value(name: str) -> float | None:
        return metric_value(metrics, f"{_PREFIX}{name}")

    return ServerCounters(
        prompt_tokens_total=value("prompt_tokens_total"),
        prompt_tokens_cached_total=value("prompt_tokens_cached_total"),
        prompt_seconds_total=value("prompt_seconds_total"),
        generated_tokens_total=value("tokens_predicted_total"),
        generated_seconds_total=value("tokens_predicted_seconds_total"),
        prompt_tokens_per_second_gauge=value("prompt_tokens_seconds"),
        generated_tokens_per_second_gauge=value("predicted_tokens_seconds"),
        requests_processing=value("requests_processing"),
        requests_deferred=value("requests_deferred"),
    )


class _NextToken(BaseModel):
    n_decoded: int | None = None


class _Slot(BaseModel):
    # Only `id` and `is_processing` are in every answer: a slot that was never used has no
    # task and no token fields. `next_token` is a list in release b12774 and an object in the
    # README example of the server, so both forms are accepted.

    id: int
    is_processing: bool
    n_ctx: int | None = None
    n_prompt_tokens: int | None = None
    next_token: _NextToken | list[_NextToken] | None = None


_SLOTS = TypeAdapter(list[_Slot])


def parse_slots(body: str) -> tuple[SlotStats, ...] | None:
    """Parse the body of `GET /slots`.

    Args:
        body: The body of the answer.

    Returns:
        The slots, or None when the body is not the expected JSON.
    """
    try:
        slots = _SLOTS.validate_json(body)
    except ValidationError:
        return None
    result: list[SlotStats] = []
    for slot in slots:
        next_token = slot.next_token
        token = (
            (next_token[0] if next_token else None) if isinstance(next_token, list) else next_token
        )
        result.append(
            SlotStats(
                id=slot.id,
                is_processing=slot.is_processing,
                context_size_tokens=slot.n_ctx,
                context_used_tokens=slot.n_prompt_tokens,
                generated_tokens=token.n_decoded if token and slot.is_processing else None,
            )
        )
    return tuple(result)


def generated_tokens_in_flight(slots: tuple[SlotStats, ...] | None) -> int | None:
    """Return the sum of the tokens that the running requests have generated.

    Args:
        slots: The slots, or None without slot data.

    Returns:
        The sum, or None without slot data.
    """
    if slots is None:
        return None
    return sum(slot.generated_tokens or 0 for slot in slots)


def _failure_reason(status: int) -> str:
    if status in (401, 403):
        # The server was started with `--api-key`.
        return "needs API key"
    if status == 501:
        return "metrics off"
    if status == 503:
        # The model still loads.
        return "loading"
    return f"HTTP {status}"


def read_server(client: "httpx.Client", host: str, port: int, clock: Clock) -> ServerSample:
    """Read `/metrics` and `/slots` of one server. Never raises for a network problem.

    `/metrics` is read before `/slots`, one after the other, because the live token total is
    the counter plus the tokens of the running requests. When a request ends between the two
    reads, this order gives a total that is too LOW for one sample (the request is in neither
    value), which `compute_rates` handles. The other order would count the request twice.

    Args:
        client: The HTTP client. Make it with `yyama.core.http.create_client`.
        host: The listen address of the server (`0.0.0.0` is read as `127.0.0.1`).
        port: Its port.
        clock: Gives the time of the sample.

    Returns:
        The sample. When the server does not answer, answers 401 (it has `--api-key`), answers
        501 (no `--metrics`) or answers 503 (it loads), the counters are all None and `reason`
        says why.
    """
    # Imported here, not at the top: the TUI imports this module at start, and `httpx` takes
    # about 0.1 s to load. The client that the caller gives has loaded it already.
    import httpx

    url = server_url(host, port)
    try:
        response = client.get(f"{url}/metrics", timeout=REQUEST_TIMEOUT)
    except httpx.HTTPError:
        # The server stopped, or it did not answer in time. The next sample tries again.
        return ServerSample(clock.monotonic(), ServerCounters(), reason="no answer")
    timestamp = clock.monotonic()
    if response.status_code != 200:
        return ServerSample(
            timestamp, ServerCounters(), reason=_failure_reason(response.status_code)
        )
    counters = parse_server_metrics(response.text)
    if counters == ServerCounters():
        # A 200 that holds no llama.cpp value: not a llama-server, or a very new format.
        return ServerSample(timestamp, counters, reason="no llama.cpp metrics")
    slots: tuple[SlotStats, ...] | None = None
    try:
        slots_response = client.get(f"{url}/slots", timeout=REQUEST_TIMEOUT)
        if slots_response.status_code == 200:
            slots = parse_slots(slots_response.text)
    except httpx.HTTPError:
        slots = None
    return ServerSample(timestamp, counters, slots)
