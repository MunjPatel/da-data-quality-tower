"""
rules.py — Pure-Pandas Rule Engine  (Great Expectations-style, no heavy deps)
==============================================================================
Each check function takes a DataFrame and returns a RuleResult NamedTuple with:
  - rule_name  : str
  - severity   : CRITICAL | HIGH | LOW
  - flags      : pd.Series[bool]  (True → row suspected faulty)
  - n_flagged  : int
  - flag_rate  : float (0-1)

Usage:
    from src.rules import ALL_RULES
    results = [rule(df) for rule in ALL_RULES]
"""

from __future__ import annotations

import numpy as np
import pandas as pd
from typing import NamedTuple

from .simulator import LATE_THRESHOLD_SEC   # single source of truth

# ── Severity levels ───────────────────────────────────────────────────────────
SEVERITY_CRITICAL = "CRITICAL"   # → RED dashboard
SEVERITY_HIGH     = "HIGH"       # → AMBER dashboard
SEVERITY_LOW      = "LOW"        # → AMBER dashboard (informational)

# ── Thresholds ────────────────────────────────────────────────────────────────
RETURN_PCT_MAX: float = 10.0    # daily return above 10 % → almost certainly bps error
RETURN_PCT_MIN: float = -10.0   # (legitimate intraday moves rarely exceed ±10% for a fund)
STALE_RUN_THRESHOLD: int = 3    # same AUM for 3+ consecutive business days → stale


# ── RuleResult container ──────────────────────────────────────────────────────

class RuleResult(NamedTuple):
    rule_name: str
    severity: str
    flags: pd.Series        # True = row flagged
    n_flagged: int
    flag_rate: float        # fraction of rows flagged


# ── Individual rule functions ─────────────────────────────────────────────────

def check_null_key(df: pd.DataFrame, col: str = "AUM") -> RuleResult:
    """Flag rows where the primary key column (AUM) is null."""
    flags = df[col].isna()
    return RuleResult(
        rule_name="NullKey",
        severity=SEVERITY_CRITICAL,
        flags=flags,
        n_flagged=int(flags.sum()),
        flag_rate=float(flags.mean()),
    )


def check_duplicate_rows(
    df: pd.DataFrame,
    keys: list[str] | None = None,
) -> RuleResult:
    """Flag rows that are exact duplicates on (date, fund_id)."""
    if keys is None:
        keys = ["date", "fund_id"]
    flags = df.duplicated(subset=keys, keep="first")
    return RuleResult(
        rule_name="DuplicateRow",
        severity=SEVERITY_HIGH,
        flags=flags,
        n_flagged=int(flags.sum()),
        flag_rate=float(flags.mean()),
    )


def check_late_load(
    df: pd.DataFrame,
    col: str = "load_time_sec",
    threshold: float = LATE_THRESHOLD_SEC,
) -> RuleResult:
    """Flag rows whose pipeline load latency exceeds the SLA threshold."""
    flags = df[col] > threshold
    return RuleResult(
        rule_name="LateLoad",
        severity=SEVERITY_LOW,
        flags=flags,
        n_flagged=int(flags.sum()),
        flag_rate=float(flags.mean()),
    )


def check_return_magnitude(
    df: pd.DataFrame,
    col: str = "return_pct",
    low: float = RETURN_PCT_MIN,
    high: float = RETURN_PCT_MAX,
) -> RuleResult:
    """
    Flag rows whose daily return is outside [-20%, +20%].
    A fund returning > 20 % in a single day is almost certainly a unit error
    (bps reported as percent, i.e. a silent ×100 inflation).
    """
    flags = (df[col] < low) | (df[col] > high)
    return RuleResult(
        rule_name="ReturnMagnitude",
        severity=SEVERITY_CRITICAL,
        flags=flags,
        n_flagged=int(flags.sum()),
        flag_rate=float(flags.mean()),
    )


def check_stale_refresh(
    df: pd.DataFrame,
    col: str = "AUM",
    group_col: str = "fund_id",
    date_col: str = "date",
    n_threshold: int = STALE_RUN_THRESHOLD,
) -> RuleResult:
    """
    Flag rows where a fund's AUM has been identical for >= n_threshold
    consecutive business days — the classic 'stale refresh' pattern.

    Algorithm: sort by (fund_id, date), compute run-length encoding per fund,
    flag any run of length >= n_threshold.
    """
    # Work on de-duplicated view: take first occurrence per (fund_id, date)
    # so duplicate rows don't corrupt the run-length calculation.
    # NaN values are intentionally KEPT: NaN != NaN in numpy, so they naturally
    # act as run-breakers (a null AUM day interrupts a stale run, not extends it).
    df_work = df[[group_col, date_col, col]].copy()
    df_work["_orig_idx"] = df.index
    df_work = df_work.drop_duplicates(subset=[group_col, date_col], keep="first")
    df_work = df_work.sort_values([group_col, date_col])

    stale_orig_indices: set[int] = set()

    for _, grp in df_work.groupby(group_col, sort=False):
        vals: np.ndarray = grp[col].to_numpy()
        orig_idx: np.ndarray = grp["_orig_idx"].to_numpy()

        # Run-length encoding via numpy
        is_same = np.concatenate([[False], vals[1:] == vals[:-1]])
        run_starts = np.where(~is_same)[0]
        run_ends = np.concatenate([run_starts[1:], [len(vals)]])
        run_lengths = run_ends - run_starts

        for rs, rl in zip(run_starts, run_lengths):
            if rl >= n_threshold:
                for j in range(rs, rs + rl):
                    stale_orig_indices.add(int(orig_idx[j]))

    flags = pd.Series(False, index=df.index, name="StaleRefresh")
    if stale_orig_indices:
        flags.loc[list(stale_orig_indices)] = True

    return RuleResult(
        rule_name="StaleRefresh",
        severity=SEVERITY_HIGH,
        flags=flags,
        n_flagged=int(flags.sum()),
        flag_rate=float(flags.mean()),
    )


# ── Registry — ordered so critical checks run first ──────────────────────────
ALL_RULES = [
    check_null_key,
    check_return_magnitude,
    check_duplicate_rows,
    check_stale_refresh,
    check_late_load,
]

# Map: rule_name → ground-truth fault column in simulator output
RULE_TO_FAULT: dict[str, str] = {
    "NullKey":         "fault_null_key",
    "ReturnMagnitude": "fault_unit_error",
    "DuplicateRow":    "fault_duplicate",
    "StaleRefresh":    "fault_stale",
    "LateLoad":        "fault_late_load",
}
