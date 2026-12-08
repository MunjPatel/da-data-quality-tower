"""
test_metrics.py — Tests for detection metrics and KPI bias quantification
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.simulator import simulate_kpi_feed, SimConfig, FAULT_COLS
from src.engine import run_engine
from src.metrics import (
    compute_detection_metrics,
    compute_overall_metrics,
    compute_kpi_bias,
    _pct_diff,
)


# ── Fixtures ──────────────────────────────────────────────────────────────────

@pytest.fixture(scope="module")
def sim_data():
    cfg = SimConfig(n_funds=10, n_days=30, seed=7)
    df = simulate_kpi_feed(cfg)
    result = run_engine(df)
    return df, result


# ── compute_detection_metrics ─────────────────────────────────────────────────

def test_detection_df_shape(sim_data):
    df, result = sim_data
    det = compute_detection_metrics(df, result)
    # One row per rule with a known fault mapping
    assert len(det) == 5
    assert set(det.columns) >= {"rule", "precision", "recall", "f1", "TP", "FP", "FN", "TN"}


def test_detection_scores_in_range(sim_data):
    df, result = sim_data
    det = compute_detection_metrics(df, result)
    for col in ["precision", "recall", "f1"]:
        assert (det[col] >= 0.0).all(), f"{col} has values < 0"
        assert (det[col] <= 1.0).all(), f"{col} has values > 1"


def test_detection_confusion_matrix_consistent(sim_data):
    """TP + FP + FN + TN should equal total rows for each rule."""
    df, result = sim_data
    det = compute_detection_metrics(df, result)
    n = len(df)
    for _, row in det.iterrows():
        total = row["TP"] + row["FP"] + row["FN"] + row["TN"]
        assert total == n, f"Rule {row['rule']}: confusion sum {total} ≠ {n}"


def test_detection_recall_null_key(sim_data):
    """NullKey check should achieve near-perfect recall (AUM=NaN → always flagged)."""
    df, result = sim_data
    det = compute_detection_metrics(df, result)
    null_row = det[det["rule"] == "NullKey"].iloc[0]
    assert null_row["recall"] >= 0.95, f"NullKey recall too low: {null_row['recall']}"


def test_detection_recall_late_load(sim_data):
    """LateLoad check should achieve near-perfect recall."""
    df, result = sim_data
    det = compute_detection_metrics(df, result)
    row = det[det["rule"] == "LateLoad"].iloc[0]
    assert row["recall"] >= 0.95, f"LateLoad recall too low: {row['recall']}"


def test_detection_precision_null_key(sim_data):
    """NullKey check should have precision = 1.0 (no false positives possible)."""
    df, result = sim_data
    det = compute_detection_metrics(df, result)
    null_row = det[det["rule"] == "NullKey"].iloc[0]
    assert null_row["precision"] == 1.0, f"NullKey precision={null_row['precision']} ≠ 1.0"


def test_overall_metrics_keys(sim_data):
    df, result = sim_data
    det = compute_detection_metrics(df, result)
    overall = compute_overall_metrics(det)
    assert "macro_precision" in overall
    assert "macro_recall" in overall
    assert "macro_f1" in overall
    for v in overall.values():
        assert 0.0 <= v <= 1.0


# ── compute_kpi_bias ──────────────────────────────────────────────────────────

def test_kpi_bias_shape(sim_data):
    df, _ = sim_data
    bias = compute_kpi_bias(df)
    assert len(bias) == 4   # null_key, unit_error, duplicate, stale
    assert set(bias.columns) >= {
        "fault_type", "kpi", "metric", "true_value", "naive_value", "bias_pct"
    }


def test_kpi_bias_unit_error_direction(sim_data):
    """Unit-error rows inflate return → naive_value > true_value → bias_pct > 0."""
    df, _ = sim_data
    bias = compute_kpi_bias(df)
    unit_row = bias[bias["fault_type"] == "unit_error"].iloc[0]
    assert unit_row["bias_pct"] > 0, "Unit error should inflate mean return"


def test_kpi_bias_null_fill_zero_direction(sim_data):
    """Fill-zero nulls reduce mean AUM → bias_pct < 0."""
    df, _ = sim_data
    bias = compute_kpi_bias(df)
    null_row = bias[bias["fault_type"] == "null_key"].iloc[0]
    assert null_row["bias_pct"] < 0, "Fill-zero null should reduce mean AUM"


def test_kpi_bias_duplicate_direction(sim_data):
    """Duplicate rows inflate total flows_in → bias_pct > 0."""
    df, _ = sim_data
    bias = compute_kpi_bias(df)
    dup_row = bias[bias["fault_type"] == "duplicate"].iloc[0]
    assert dup_row["bias_pct"] > 0, "Duplicate rows should overstate inflows"


def test_kpi_bias_unit_error_magnitude(sim_data):
    """
    Unit-error bias should be large (>>100%) since bps returns are ~100× real.
    """
    df, _ = sim_data
    bias = compute_kpi_bias(df)
    unit_row = bias[bias["fault_type"] == "unit_error"].iloc[0]
    # With ~4% of rows having return_pct × 100, mean should be meaningfully inflated
    assert unit_row["bias_pct"] > 50.0, (
        f"Expected unit_error bias > 50%, got {unit_row['bias_pct']:.1f}%"
    )


# ── _pct_diff helper ──────────────────────────────────────────────────────────

def test_pct_diff_zero_true():
    assert _pct_diff(10.0, 0.0) == 0.0


def test_pct_diff_positive():
    assert abs(_pct_diff(110.0, 100.0) - 10.0) < 1e-9


def test_pct_diff_negative():
    assert abs(_pct_diff(90.0, 100.0) - (-10.0)) < 1e-9
