"""
simulator.py — Daily KPI Feed Simulator with Injected Faults
=============================================================
Simulates a Moody's-style financial reporting pipeline for N funds over T days.

Fault types injected (with ground-truth row-level labels):
  null_key    : AUM set to NaN on ~5% of rows               → fault_null_key
  duplicate   : ~3% of rows duplicated (appended)            → fault_duplicate
  late_load   : load_time_sec > 300 on ~5% of rows           → fault_late_load
  unit_error  : return_pct expressed in bps (silent ×100)    → fault_unit_error
  stale       : AUM frozen for 4 consecutive days per fund   → fault_stale

Additional columns saved for bias analysis:
  AUM_true        : original simulated AUM before fault injection
  return_pct_true : original simulated return (%) before unit-error injection
"""

from __future__ import annotations

import numpy as np
import pandas as pd
from dataclasses import dataclass

# ── Constants ────────────────────────────────────────────────────────────────
LATE_THRESHOLD_SEC: float = 300.0   # 5 minutes; exposed for use by rules.py

FAULT_COLS = [
    "fault_null_key",
    "fault_duplicate",
    "fault_late_load",
    "fault_unit_error",
    "fault_stale",
]


@dataclass
class SimConfig:
    n_funds: int = 20
    n_days: int = 60
    seed: int = 42
    null_frac: float = 0.05        # fraction of rows with null AUM
    dup_frac: float = 0.03         # fraction of rows that get duplicated
    late_frac: float = 0.05        # fraction of rows with late load
    unit_error_frac: float = 0.04  # fraction with return in bps instead of %
    n_stale_funds: int = 2         # number of funds to inject stale data into
    stale_run_len: int = 4         # consecutive business days of frozen AUM


# ── Main simulator ────────────────────────────────────────────────────────────

def simulate_kpi_feed(cfg: SimConfig | None = None) -> pd.DataFrame:
    """
    Returns a DataFrame with one row per (fund, date) plus injected faults.

    Shape: (n_funds × n_days + duplicates) rows.
    Columns: date, fund_id, AUM, AUM_true, flows_in, flows_out, net_flows,
             return_pct, return_pct_true, load_time_sec, [fault_cols...]
    """
    if cfg is None:
        cfg = SimConfig()

    rng = np.random.default_rng(cfg.seed)

    start_date = pd.Timestamp("2026-01-02")
    dates = pd.bdate_range(start_date, periods=cfg.n_days)
    fund_ids = [f"FUND_{i:03d}" for i in range(1, cfg.n_funds + 1)]

    # Base AUM per fund (in $M)
    base_aum = rng.uniform(500.0, 5_000.0, cfg.n_funds)

    rows: list[dict] = []
    for f_idx, fid in enumerate(fund_ids):
        aum = base_aum[f_idx]
        for dt in dates:
            # Daily return: mean +2 bps, vol 80 bps → store as percent
            ret = rng.normal(0.0002, 0.008)
            flows_in = abs(rng.normal(0.0, aum * 0.003))
            flows_out = abs(rng.normal(0.0, aum * 0.002))
            net_flows = flows_in - flows_out
            aum = max(aum * (1.0 + ret) + net_flows, 10.0)
            load_time = rng.exponential(60.0)

            rows.append(
                {
                    "date": dt,
                    "fund_id": fid,
                    "AUM": round(aum, 2),
                    "flows_in": round(flows_in, 2),
                    "flows_out": round(flows_out, 2),
                    "net_flows": round(net_flows, 2),
                    "return_pct": round(ret * 100.0, 6),   # percent
                    "load_time_sec": round(load_time, 1),
                    **{c: False for c in FAULT_COLS},
                }
            )

    df = pd.DataFrame(rows).reset_index(drop=True)
    n = len(df)

    # ── Save ground-truth clean values before faults ─────────────────────────
    df["AUM_true"] = df["AUM"].copy()
    df["return_pct_true"] = df["return_pct"].copy()

    # ── Fault 1: Null Key ─────────────────────────────────────────────────────
    null_idx = rng.choice(n, size=int(n * cfg.null_frac), replace=False)
    df.loc[null_idx, "AUM"] = np.nan
    df.loc[null_idx, "fault_null_key"] = True

    # ── Fault 2: Late Load ────────────────────────────────────────────────────
    late_idx = rng.choice(n, size=int(n * cfg.late_frac), replace=False)
    df.loc[late_idx, "load_time_sec"] = rng.uniform(
        LATE_THRESHOLD_SEC + 60, LATE_THRESHOLD_SEC + 1_800, len(late_idx)
    )
    df.loc[late_idx, "fault_late_load"] = True

    # ── Fault 3: Unit Error (bps vs %) ───────────────────────────────────────
    unit_idx = rng.choice(n, size=int(n * cfg.unit_error_frac), replace=False)
    df.loc[unit_idx, "return_pct"] = df.loc[unit_idx, "return_pct"] * 100.0
    df.loc[unit_idx, "fault_unit_error"] = True

    # ── Fault 4: Stale Refresh (frozen AUM for N consecutive business days) ──
    stale_fund_ids = rng.choice(fund_ids, size=cfg.n_stale_funds, replace=False)
    for sfid in stale_fund_ids:
        fund_mask = df["fund_id"] == sfid
        fund_rows = df[fund_mask]
        max_start = len(fund_rows) - cfg.stale_run_len
        if max_start < 1:
            continue
        start = int(rng.integers(1, max_start))
        stale_indices = fund_rows.index[start: start + cfg.stale_run_len]
        # Freeze at the PREVIOUS day's TRUE AUM (last-known-good pattern).
        # Use AUM_true to avoid inheriting a null-fault NaN.
        # Skip rows already null-keyed so NullKey ground truth stays consistent.
        stale_indices = [
            i for i in stale_indices if not bool(df.loc[i, "fault_null_key"])
        ]
        if not stale_indices:
            continue
        frozen_aum = df.loc[fund_rows.index[start - 1], "AUM_true"]
        df.loc[stale_indices, "AUM"] = frozen_aum
        df.loc[stale_indices, "fault_stale"] = True

    # ── Fault 5: Duplicate Rows ───────────────────────────────────────────────
    dup_idx = rng.choice(n, size=int(n * cfg.dup_frac), replace=False)
    dup_rows = df.loc[dup_idx].copy()
    # Reset fault columns then set duplicate flag
    for fc in FAULT_COLS:
        dup_rows[fc] = False
    dup_rows["fault_duplicate"] = True
    df = pd.concat([df, dup_rows], ignore_index=True)

    # Sort so original rows always precede their duplicates within (date, fund_id)
    # → ensures DuplicateCheck flags the duplicate rows, not the originals
    df["_dup_order"] = df["fault_duplicate"].astype(int)
    df = (
        df.sort_values(["date", "fund_id", "_dup_order"])
        .drop(columns="_dup_order")
        .reset_index(drop=True)
    )

    return df
