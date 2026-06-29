"""Unit tests for the metrics scanner — statistics calculations."""

from __future__ import annotations

import pytest
from scanners.metrics import _compute_stats, _p95


class TestComputeStats:
    def test_empty_list(self):
        result = _compute_stats([])
        assert result["avg_value"] is None
        assert result["max_value"] is None
        assert result["data_points"] == 0

    def test_single_value(self):
        result = _compute_stats([42.0])
        assert result["avg_value"] == 42.0
        assert result["min_value"] == 42.0
        assert result["max_value"] == 42.0
        assert result["p95_value"] == 42.0
        assert result["data_points"] == 1

    def test_multiple_values(self):
        vals = [10.0, 20.0, 30.0, 40.0, 50.0]
        result = _compute_stats(vals)
        assert result["avg_value"] == 30.0
        assert result["min_value"] == 10.0
        assert result["max_value"] == 50.0
        assert result["data_points"] == 5
        assert result["total_value"] == 150.0

    def test_filters_none_values(self):
        result = _compute_stats([10.0, None, 20.0, None, 30.0])  # type: ignore
        assert result["data_points"] == 3
        assert result["avg_value"] == 20.0

    def test_all_zeros(self):
        result = _compute_stats([0.0, 0.0, 0.0])
        assert result["avg_value"] == 0.0
        assert result["max_value"] == 0.0


class TestP95:
    def test_empty(self):
        assert _p95([]) is None

    def test_single(self):
        assert _p95([5.0]) == 5.0

    def test_ten_values(self):
        vals = list(range(1, 101))  # 1..100
        result = _p95([float(v) for v in vals])
        # 95th percentile of 1..100 should be ~95
        assert result >= 94.0

    def test_identical_values(self):
        assert _p95([7.0, 7.0, 7.0, 7.0]) == 7.0
