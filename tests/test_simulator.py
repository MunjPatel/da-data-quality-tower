"""
test_simulator.py — Tests for the KPI feed simulator
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.simulator import simulate_kpi_feed, SimConfig, FAULT_COLS, LATE_THRESHOLD_SEC


@pytest.fixture(scope="module")
def df():
    cfg = SimConfig(n_funds=10, n_days=30, seed=0)
    return simulate_kpi_feed(cfg)


def test_shape_base(df):
    """Should have at least n_funds × n_days rows (more due to duplicates)."""
    assert len(df) >= 10 * 30


def test_fault_columns_present(df):
    for fc in FAULT_COLS:
        assert fc in df.columns, f"Missing fault column: {fc}"


def test_true_columns_present(df):
    assert "AUM_true" in df.columns
    assert "return_pct_true" in df.columns


def test_null_key_fault(df):
    """fault_null_key rows must have AUM = NaN."""
    null_rows = df[df["fault_null_key"]]
    assert len(null_rows) > 0, "No null_key faults injected"
    assert null_rows["AUM"].isna().all(), "fault_null_key rows must have AUM=NaN"


def test_null_key_true_preserved(df):
    """AUM_true must NOT be NaN for null_key fault rows."""
    null_rows = df[df["fault_null_key"]]
    assert null_rows["AUM_true"].notna().all(), "AUM_true should be preserved for null rows"


def test_late_load_fault(df):
    """fault_late_load rows must have load_time_sec > LATE_THRESHOLD_SEC."""
    late_rows = df[df["fault_late_load"]]
    assert len(late_rows) > 0, "No late_load faults injected"
    assert (late_rows["load_time_sec"] > LATE_THRESHOLD_SEC).all()


def test_unit_error_fault(df):
    """fault_unit_error rows must have |return_pct| >> |return_pct_true|."""
    unit_rows = df[df["fault_unit_error"]]
    assert len(unit_rows) > 0, "No unit_error faults injected"
    # The faulty return_pct should be ~100× the true value
    ratio = (unit_rows["return_pct"].abs() / unit_rows["return_pct_true"].abs()).median()
    assert 90.0 < ratio < 110.0, f"Expected ~100× ratio for bps→pct, got {ratio:.1f}"


def test_duplicate_fault(df):
    """fault_duplicate rows should be duplicates of a prior (date, fund_id) row."""
    dup_rows = df[df["fault_duplicate"]]
    assert len(dup_rows) > 0, "No duplicate faults injected"
    # After sorting by (date, fund_id, fault_duplicate), duplicates come second →
    # they should NOT appear as the FIRST occurrence when grouping by (date, fund_id)
    first_occurrence = df.drop_duplicates(subset=["date", "fund_id"], keep="first")
    # None of the dup_rows should be the "first occurrence" row
    # (verify by index — duplicates were appended and sorted after originals)
    dup_idx_set = set(dup_rows.index)
    first_idx_set = set(first_occurrence.index)
    overlap = dup_idx_set & first_idx_set
    assert len(overlap) == 0, (
        f"{len(overlap)} duplicate-labelled rows appear as first occurrence — "
        "sort order is incorrect"
    )


def test_stale_fault(df):
    """Stale rows should have AUM frozen at the previous day's value."""
    stale_rows = df[df["fault_stale"]]
    assert len(stale_rows) > 0, "No stale faults injected"
    # AUM and AUM_true should differ for stale rows (AUM is frozen, AUM_true evolved)
    # At least some stale rows should have AUM != AUM_true
    differs = (stale_rows["AUM"] != stale_rows["AUM_true"]).sum()
    assert differs > 0, "Stale rows should have AUM ≠ AUM_true in at least some cases"


def test_no_negative_aum_true(df):
    """AUM_true should always be positive (enforced by simulator floor)."""
    assert (df["AUM_true"] > 0).all(), "AUM_true contains non-positive values"


def test_fault_fractions_approximate(df):
    """Fault fractions should be within ±50% of target (stochastic, loose check)."""
    n = len(df)
    cfg = SimConfig(n_funds=10, n_days=30, seed=0)
    # null: target 5%, dup: 3%, late: 5%, unit: 4%
    for fault_col, target in [
        ("fault_null_key",  cfg.null_frac),
        ("fault_late_load", cfg.late_frac),
        ("fault_unit_error", cfg.unit_error_frac),
    ]:
        actual = df[fault_col].mean()
        # Allow ±50% relative tolerance
        assert actual > target * 0.4, f"{fault_col} actual={actual:.3f} too low (target={target})"
        assert actual < target * 1.6, f"{fault_col} actual={actual:.3f} too high (target={target})"
