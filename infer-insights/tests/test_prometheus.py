"""Tests for the minimal Prometheus text-format parser.

The parser is a GufoMon contract surface: colon-containing metric names,
labelled series, histogram aggregates and malformed input must all behave
as documented so partial scrapes never masquerade as complete telemetry.
"""
from __future__ import annotations

import math

from olmon.core.prometheus import (
    MetricFamily,
    get,
    parse_prometheus,
    scalar,
    total,
)


def test_parses_colon_named_metric():
    families = parse_prometheus('llamacpp:tokens_predicted_total 42\n')
    assert families['llamacpp:tokens_predicted_total'].scalar() == 42.0


def test_parses_help_and_type_metadata():
    text = ('# HELP llamacpp:requests_processing In-flight requests\n'
            '# TYPE llamacpp:requests_processing gauge\n'
            'llamacpp:requests_processing 3\n')
    family = parse_prometheus(text)['llamacpp:requests_processing']
    assert family.type == 'gauge'
    assert family.help == 'In-flight requests'
    assert family.scalar() == 3.0


def test_labelled_series_use_canonical_sorted_keys():
    families = parse_prometheus('metric{b="1",a="2"} 7\n')
    assert families['metric'].labelled(a='2', b='1') == 7.0
    assert families['metric'].labelled(b='1', a='2') == 7.0
    assert families['metric'].labelled(a='2') is None


def test_label_values_resolve_backslash_escapes():
    text = 'gufo_request_success_total{finished_reason="stop\\"end"} 5'
    families = parse_prometheus(text)
    assert list(families['gufo_request_success_total'].samples.values()) == [5.0]
    key = next(iter(families['gufo_request_success_total'].samples))
    assert 'stop"end' in key


def test_special_values_map_to_inf_nan():
    families = parse_prometheus('m +Inf\nn -Inf\no NaN\n')
    assert families['m'].scalar() == math.inf
    assert families['n'].scalar() == -math.inf
    assert math.isnan(families['o'].scalar())


def test_histogram_aggregates_attach_to_base_family():
    text = ('gufo_e2e_request_latency_seconds_sum 12.5\n'
            'gufo_e2e_request_latency_seconds_count 5\n')
    families = parse_prometheus(text)
    base = families['gufo_e2e_request_latency_seconds']
    assert base.sum == 12.5
    assert base.count == 5
    assert base.histogram_mean() == 2.5


def test_histogram_buckets_are_separate_from_samples():
    text = ('latency_bucket{le="0.1"} 1\n'
            'latency_bucket{le="0.5"} 3\n'
            'latency_bucket{le="+Inf"} 4\n')
    family = parse_prometheus(text)['latency_bucket']
    assert family.samples == {}
    assert family.buckets == {0.1: 1.0, 0.5: 3.0, math.inf: 4.0}


def test_upper_quantile_estimates_largest_holding_boundary():
    text = ('latency_bucket{le="0.1"} 1\n'
            'latency_bucket{le="0.5"} 3\n'
            'latency_bucket{le="1.0"} 3\n'
            'latency_bucket{le="+Inf"} 4\n')
    family = parse_prometheus(text)['latency_bucket']
    assert family.upper_quantile(0.5) == 0.5
    assert family.upper_quantile(1.0) == math.inf


def test_upper_quantile_without_buckets_is_none():
    assert MetricFamily(name='x').upper_quantile(0.9) is None


def test_histogram_mean_guards_zero_count_and_missing_data():
    assert MetricFamily(name='x', sum=5.0, count=0).histogram_mean() is None
    assert MetricFamily(name='x', sum=None, count=5).histogram_mean() is None
    assert MetricFamily(name='x', sum=math.inf, count=5).histogram_mean() is None


def test_malformed_lines_are_skipped_and_valid_kept():
    text = ('# HELP llamacpp:tokens_predicted_total Tokens\n'
            'this is not a metric line\n'
            'llamacpp:tokens_predicted_total notanumber\n'
            'llamacpp:tokens_predicted_total 10\n')
    families = parse_prometheus(text)
    assert families['llamacpp:tokens_predicted_total'].scalar() == 10.0


def test_empty_and_comment_only_input_yields_no_families():
    assert parse_prometheus('') == {}
    assert parse_prometheus('# nothing here\n\n') == {}


def test_get_scalar_total_helpers():
    families = parse_prometheus(
        'plain 1\n'
        'gufo_request_success_total{finished_reason="stop"} 8\n'
        'gufo_request_success_total{finished_reason="length"} 2\n')
    assert get(families, 'plain') is not None
    assert get(families, 'absent') is None
    assert scalar(families, 'plain') == 1.0
    assert scalar(families, 'absent') is None
    assert total(families, 'gufo_request_success_total', finished_reason='stop') == 8.0
    assert total(families, 'gufo_request_success_total') is None
    assert total(families, 'absent', finished_reason='stop') is None