"""Parser for the Prometheus text format (ported from `prometheus.ts` of the reference).

`llama-server` returns this text from `GET /metrics` (version 0.0.4 of the format).
"""

import math
import re
from dataclasses import dataclass
from typing import Literal

type PrometheusType = Literal["counter", "gauge", "histogram", "summary", "untyped"]

_TYPES: frozenset[str] = frozenset({"counter", "gauge", "histogram", "summary", "untyped"})
# `llama-server` has a colon in its names (`llamacpp:prompt_tokens_total`), which the format
# allows.
_NAME = re.compile(r"[A-Za-z_:][A-Za-z0-9_:]*")
_LABEL_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_TYPE_LINE = re.compile(r"#\s*TYPE\s+(\S+)\s+(\S+)")
# float() also accepts "1_0", "infinity" and spaces, so the form is checked first.
_NUMBER = re.compile(r"[+-]?(\d+\.?\d*|\.\d+)([eE][+-]?\d+)?")


@dataclass(frozen=True)
class PrometheusSample:
    """One line of values.

    Attributes:
        name: Metric name.
        labels: Label names and values.
        value: The value. It can be NaN or infinite, because the format allows `NaN`, `+Inf`
            and `-Inf`.
    """

    name: str
    labels: dict[str, str]
    value: float


@dataclass(frozen=True)
class PrometheusMetrics:
    """The parsed text.

    Attributes:
        samples: All value lines, in the order of the text.
        types: Type by metric name, for the metrics that have a `# TYPE` line.
    """

    samples: list[PrometheusSample]
    types: dict[str, PrometheusType]


def _parse_value(text: str) -> float | None:
    if text in ("+Inf", "Inf"):
        return math.inf
    if text == "-Inf":
        return -math.inf
    if text == "NaN":
        return math.nan
    return float(text) if _NUMBER.fullmatch(text) else None


def _parse_labels(text: str) -> tuple[dict[str, str], str] | None:
    """Read `{a="1",b="x y"}` at the start of `text`.

    Returns:
        The labels and the text after the closing brace, or None when the form is wrong.
    """
    labels: dict[str, str] = {}
    position = 1
    while True:
        while position < len(text) and text[position] in " ,":
            position += 1
        if position >= len(text):
            return None
        if text[position] == "}":
            return labels, text[position + 1 :]
        name = _LABEL_NAME.match(text, position)
        if name is None:
            return None
        position = name.end()
        if text[position : position + 2] != '="':
            return None
        position += 2
        value: list[str] = []
        while True:
            if position >= len(text):
                return None
            char = text[position]
            position += 1
            if char == '"':
                break
            if char == "\\":
                if position >= len(text):
                    return None
                escaped = text[position]
                position += 1
                # The format has three escapes in a label value: \\, \" and \n.
                value.append("\n" if escaped == "n" else escaped)
            else:
                value.append(char)
        labels[name.group()] = "".join(value)


def parse_prometheus_text(text: str) -> PrometheusMetrics:
    """Parse the text exposition format.

    A line that does not follow the format is skipped and never makes the parse fail: one bad
    line from a new server version must not remove every other value.

    Args:
        text: The body of `GET /metrics`.

    Returns:
        The samples and the declared types.
    """
    metrics = PrometheusMetrics([], {})
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        if line.startswith("#"):
            match = _TYPE_LINE.match(line)
            if match and match.group(2) in _TYPES:
                metrics.types[match.group(1)] = _as_type(match.group(2))
            continue
        name = _NAME.match(line)
        if name is None:
            continue
        rest = line[name.end() :]
        labels: dict[str, str] = {}
        if rest.startswith("{"):
            parsed = _parse_labels(rest)
            if parsed is None:
                continue
            labels, rest = parsed
        # After the value there can be a timestamp, which is not used.
        parts = rest.split()
        value = _parse_value(parts[0]) if parts else None
        if value is None:
            continue
        metrics.samples.append(PrometheusSample(name.group(), labels, value))
    return metrics


def _as_type(kind: str) -> PrometheusType:
    """Narrow a checked word to the literal type (a `cast` would hide a wrong list above)."""
    for known in ("counter", "gauge", "histogram", "summary"):
        if kind == known:
            return known
    return "untyped"


def metric_value(metrics: PrometheusMetrics, name: str) -> float | None:
    """Return the value of a metric that has no labels.

    Args:
        metrics: The parsed text.
        name: Metric name.

    Returns:
        The value, or None when the metric is missing or its value is not a finite number, so
        a caller never calculates with NaN.
    """
    for sample in metrics.samples:
        if sample.name == name and not sample.labels:
            return sample.value if math.isfinite(sample.value) else None
    return None
