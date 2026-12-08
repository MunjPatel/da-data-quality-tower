"""
test_rules.py — Unit tests for the pure-pandas rule engine
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.rules import (
    check_null_key,
    check_duplicate_rows,
    check_late_load,
    check_return_magnitude,
    check_stale_refresh,
    LATE_THRESHOLD_SEC,
    STALE_RUN_THRESHOLD,
    SEVERITY_CRITICAL,
    SEVERITY_HIGH,
    SEVERITY_LOW,
    RuleResult,
)


# ── Helper ────────────────────────────────────────────────────────────────────

def _base_df(n: int = 10) -> pd.DataFrame:
    """Return a minimal clean DataFrame with no faults."""
    return pd.DataFrame(
        {
            "date":          pd.bdate_range("2026-01-02", periods=n),
            "fund_id":       [f"F{i:02d}" for i in range(n)],
            "AUM":           [1000.0 + i * 10 for i in range(n)],
            "return_pct":    [0.05] * n,
            "load_time_sec": [60.0] * n,
            "net_flows":     [5.0] * n,
        }
    )


# ── NullKey ───────────────────────────────────────────────────────────────────

def test_null_key_no_nulls():
    df = _base_df()
    r = check_null_key(df)
    assert isinstance(r, RuleResult)
    assert r.rule_name == "NullKey"
    assert r.severity == SEVERITY_CRITICAL
    assert r.n_flagged == 0
    assert r.flags.sum() == 0


def test_null_key_with_nulls():
    df = _base_df(10)
    df.loc[[2, 5, 7], "AUM"] = np.nan
    r = check_null_key(df)
    assert r.n_flagged == 3
    assert r.flags[[2, 5, 7]].all()
    assert not r.flags[[0, 1]].any()


def test_null_key_all_null():
    df = _base_df(5)
    df["AUM"] = np.nan
    r = check_null_key(df)
    assert r.n_flagged == 5
    assert abs(r.flag_rate - 1.0) < 1e-9


# ── DuplicateRow ──────────────────────────────────────────────────────────────

def test_duplicate_no_dups():
    df = _base_df(8)
    r = check_duplicate_rows(df)
    assert r.n_flagged == 0


def test_duplicate_flags_second_occurrence():
    df = _base_df(5)
    # Append an exact duplicate of row 0
    dup = df.iloc[[0]].copy()
    df2 = pd.concat([df, dup], ignore_index=True)
    r = check_duplicate_rows(df2)
    assert r.n_flagged == 1
    # The duplicate should be at index 5 (the appended one)
    assert r.flags.iloc[5]
    assert not r.flags.iloc[0]


def test_duplicate_severity():
    df = _base_df(4)
    r = check_duplicate_rows(df)
    assert r.severity == SEVERITY_HIGH


# ── LateLoad ─────────────────────────────────────────────────────────────────

def test_late_load_all_on_time():
    df = _base_df(5)
    df["load_time_sec"] = 50.0
    r = check_late_load(df)
    assert r.n_flagged == 0
    assert r.severity == SEVERITY_LOW


def test_late_load_some_late():
    df = _base_df(10)
    df.loc[[1, 4, 9], "load_time_sec"] = LATE_THRESHOLD_SEC + 100
    r = check_late_load(df)
    assert r.n_flagged == 3
    assert r.flags[[1, 4, 9]].all()
    assert not r.flags[[0, 2]].any()


def test_late_load_exactly_at_threshold_not_flagged():
    df = _base_df(3)
    df["load_time_sec"] = LATE_THRESHOLD_SEC   # equal → NOT flagged (strict >)
    r = check_late_load(df)
    assert r.n_flagged == 0


# ── ReturnMagnitude ───────────────────────────────────────────────────────────

def test_return_magnitude_normal():
    df = _base_df(5)
    df["return_pct"] = 0.05  # 0.05%
    r = check_return_magnitude(df)
    assert r.n_flagged == 0
    assert r.severity == SEVERITY_CRITICAL


def test_return_magnitude_flags_bps_rows():
    """Rows where return_pct > 20 (bps-as-pct) should be flagged."""
    df = _base_df(10)
    df.loc[[2, 7], "return_pct"] = 50.0   # 50% per day → definitely bps
    r = check_return_magnitude(df)
    assert r.n_flagged == 2
    assert r.flags[[2, 7]].all()


def test_return_magnitude_flags_negative_extreme():
    df = _base_df(5)
    df.loc[[0], "return_pct"] = -99.0
    r = check_return_magnitude(df)
    assert r.n_flagged == 1


# ── StaleRefresh ──────────────────────────────────────────────────────────────

def _stale_df() -> pd.DataFrame:
    """Single fund, 10 days, with stale AUM on days 4-7 (4 consecutive same values)."""
    dates = pd.bdate_range("2026-01-02", periods=10)
    aum = [1000.0, 1010.0, 1020.0, 1030.0,
           1030.0, 1030.0, 1030.0,            # stale run of 4
           1050.0, 1060.0, 1070.0]
    return pd.DataFrame({"date": dates, "fund_id": "FUND_01", "AUM": aum})


def test_stale_no_stale():
    """No consecutive same values → no flags."""
    dates = pd.bdate_range("2026-01-02", periods=5)
    df = pd.DataFrame(
        {"date": dates, "fund_id": "F01", "AUM": [100.0, 101.0, 102.0, 103.0, 104.0]}
    )
    r = check_stale_refresh(df)
    assert r.n_flagged == 0


def test_stale_run_below_threshold():
    """Run of 2 (< threshold 3) → no flags."""
    dates = pd.bdate_range("2026-01-02", periods=5)
    df = pd.DataFrame(
        {"date": dates, "fund_id": "F01", "AUM": [100.0, 101.0, 101.0, 103.0, 104.0]}
    )
    r = check_stale_refresh(df)
    assert r.n_flagged == 0


def test_stale_run_exactly_at_threshold():
    """Run of exactly STALE_RUN_THRESHOLD (3) → flagged."""
    dates = pd.bdate_range("2026-01-02", periods=6)
    df = pd.DataFrame(
        {"date": dates, "fund_id": "F01",
         "AUM": [100.0, 200.0, 200.0, 200.0, 300.0, 400.0]}
    )
    r = check_stale_refresh(df, n_threshold=3)
    # Rows at index 1,2,3 are the stale run (values 200, 200, 200)
    assert r.n_flagged == 3
    assert r.flags[[1, 2, 3]].all()
    assert not r.flags[[0, 4, 5]].any()


def test_stale_run_longer_than_threshold():
    """Run of 4 ≥ threshold 3 → all 4 rows flagged."""
    r = check_stale_refresh(_stale_df(), n_threshold=3)
    stale_df = _stale_df()
    # days 4-7 (index 3-6 in this 10-row frame) have frozen AUM
    # The run is at indices 3, 4, 5, 6 (values: 1030 × 4)
    assert r.n_flagged == 4
    assert r.flags[[3, 4, 5, 6]].all()


def test_stale_severity():
    r = check_stale_refresh(_base_df(5))
    assert r.severity == SEVERITY_HIGH


def test_stale_nan_breaks_run():
    """NaN AUM acts as a run-breaker (NaN != NaN in numpy), not a merger."""
    dates = pd.bdate_range("2026-01-02", periods=7)
    df = pd.DataFrame(
        {"date": dates, "fund_id": "F01",
         "AUM": [100.0, 200.0, np.nan, 200.0, 200.0, 200.0, 300.0]}
    )
    # NaN at index 2 breaks the run:
    #   index 1: single 200 (run of 1 → not stale)
    #   indices 3,4,5: 200×3 (run of 3 → flagged with threshold=3)
    r = check_stale_refresh(df, n_threshold=3)
    assert r.n_flagged == 3
    assert r.flags[[3, 4, 5]].all()
    assert not r.flags[[0, 1, 2, 6]].any()
