import math

from tests.metrics import real_outputs
from yyama.metrics.prometheus import metric_value, parse_prometheus_text


def test_parses_the_real_metrics_text() -> None:
    metrics = parse_prometheus_text(real_outputs.METRICS_AFTER_ONE_REQUEST)

    assert metric_value(metrics, "llamacpp:prompt_tokens_total") == 45
    assert metric_value(metrics, "llamacpp:tokens_predicted_seconds_total") == 7.74454
    assert metrics.types["llamacpp:prompt_tokens_total"] == "counter"
    assert metrics.types["llamacpp:requests_processing"] == "gauge"


def test_parses_labels_and_escapes() -> None:
    text = 'm{a="1",b="x \\"y\\" \\\\ \\n z"} 2.5 1700000000\n'

    [sample] = parse_prometheus_text(text).samples

    assert sample.name == "m"
    assert sample.labels == {"a": "1", "b": 'x "y" \\ \n z'}
    assert sample.value == 2.5


def test_parses_special_values_and_exponents() -> None:
    values = {
        sample.name: sample.value
        for sample in parse_prometheus_text(
            "a +Inf\nb -Inf\nc NaN\nd 1e3\ne -.5\nf 0x10\ng 1_0\nh\n"
        ).samples
    }

    assert values["a"] == math.inf
    assert values["b"] == -math.inf
    assert math.isnan(values["c"])
    assert values["d"] == 1000
    assert values["e"] == -0.5
    # The wrong forms are skipped.
    assert "f" not in values
    assert "g" not in values
    assert "h" not in values


def test_a_bad_line_does_not_remove_the_others() -> None:
    text = 'ok_1 1\n9bad 2\nbroken{a="x 3\nbroken2{a=x} 4\nok_2 5\n'

    names = [sample.name for sample in parse_prometheus_text(text).samples]

    assert names == ["ok_1", "ok_2"]


def test_metric_value_ignores_labels_and_non_finite_values() -> None:
    metrics = parse_prometheus_text('a{x="1"} 5\nb NaN\nc +Inf\nd 7\n')

    assert metric_value(metrics, "a") is None
    assert metric_value(metrics, "b") is None
    assert metric_value(metrics, "c") is None
    assert metric_value(metrics, "d") == 7
    assert metric_value(metrics, "missing") is None


def test_unknown_type_words_and_empty_text() -> None:
    metrics = parse_prometheus_text("# TYPE a wibble\n# TYPE b untyped\n")

    assert metrics.types == {"b": "untyped"}
    assert parse_prometheus_text("").samples == []
