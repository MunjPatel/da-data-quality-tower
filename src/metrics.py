"""
metrics.py — Detection Performance & KPI Bias Quantification
=============================================================
Two public functions:

  compute_detection_metrics(df, engine_result)
      → precision / recall / F1 per rule, using ground-truth fault labels.

  compute_kpi_bias(df)
      → For each fault type: what KPI distortion occurs when faults go
        undetected?  Covers AUM, return_pct, and net_flows.
"""

from __future__ import annotations

import pandas as pd
import numpy as np
from typing import TYPE_CHECKING

from .rules import RULE_TO_FAULT

if TYPE_CHECKING:
    from .engine import DQEngineResult


# ── Detection precision / recall ──────────────────────────────────────────────

def compute_detection_metrics(
    df: pd.DataFrame,
    engine_result: "DQEngineResult",
) -> pd.DataFrame:
    """
    Per-rule confusion matrix, precision, recall, F1.

    Precision = TP / (TP + FP)   "of everything flagged, how much is real?"
    Recall    = TP / (TP + FN)   "of everything real, how much did we catch?"
    F1        = harmonic mean
    """
    rows = []
    for r in engine_result.rule_results:
        fault_col = RULE_TO_FAULT.get(r.rule_name)
        if fault_col not in df.columns:
            continue

        y_true = df[fault_col].astype(bool)
        y_pred = r.flags.astype(bool)

        tp = int((y_true & y_pred).sum())
        fp = int((~y_true & y_pred).sum())
        fn = int((y_true & ~y_pred).sum())
        tn = int((~y_true & ~y_pred).sum())

        precision = tp / (tp + fp) if (tp + fp) > 0 else 0.0
        recall    = tp / (tp + fn) if (tp + fn) > 0 else 0.0
        f1        = (
            2 * precision * recall / (precision + recall)
            if (precision + recall) > 0
            else 0.0
        )

        rows.append(
            {
                "rule":        r.rule_name,
                "severity":    r.severity,
                "fault_type":  fault_col.replace("fault_", ""),
                "TP":          tp,
                "FP":          fp,
                "FN":          fn,
                "TN":          tn,
                "precision":   round(precision, 3),
                "recall":      round(recall, 3),
                "f1":          round(f1, 3),
            }
        )

    return pd.DataFrame(rows)


def compute_overall_metrics(det_df: pd.DataFrame) -> dict:
    """Macro-average precision / recall / F1 across all fault types."""
    if det_df.empty:
        return {"macro_precision": 0.0, "macro_recall": 0.0, "macro_f1": 0.0}
    return {
        "macro_precision": round(float(det_df["precision"].mean()), 3),
        "macro_recall":    round(float(det_df["recall"].mean()), 3),
        "macro_f1":        round(float(det_df["f1"].mean()), 3),
    }


# ── KPI Bias ──────────────────────────────────────────────────────────────────

def compute_kpi_bias(df: pd.DataFrame) -> pd.DataFrame:
    """
    Quantify how much each undetected fault type distorts reported KPIs.

    Requires columns: AUM_true, return_pct_true (saved by simulator before faults).

    Returns one row per (fault_type, kpi) with:
      true_value  — KPI computed on clean rows
      naive_value — KPI as a naive pipeline would compute it (faults undetected)
      bias_pct    — (naive - true) / |true| × 100
    """
    results = []

    # ── 1. AUM bias from null_key faults (fill-zero naive pattern) ────────────
    # A naive pipeline that fills missing AUM with 0 understates total AUM.
    clean_aum_mean = df.loc[~df["fault_null_key"], "AUM_true"].mean()
    naive_aum_mean = df["AUM"].fillna(0.0).mean()
    bias_null_aum  = _pct_diff(naive_aum_mean, clean_aum_mean)

    results.append(
        {
            "fault_type":   "null_key",
            "kpi":          "AUM",
            "metric":       "mean (fill-zero)",
            "true_value":   round(clean_aum_mean, 2),
            "naive_value":  round(naive_aum_mean, 2),
            "bias_pct":     round(bias_null_aum, 2),
            "description":  "Mean AUM understated when null rows filled with 0",
        }
    )

    # ── 2. Return bias from unit_error faults (bps reported as %) ────────────
    # Rows with unit error have return_pct × 100 (bps).  A naive pipeline
    # computes mean return including these inflated rows.
    clean_ret_mean = df.loc[~df["fault_unit_error"], "return_pct_true"].mean()
    naive_ret_mean = df["return_pct"].mean()
    bias_unit_ret  = _pct_diff(naive_ret_mean, clean_ret_mean)

    results.append(
        {
            "fault_type":   "unit_error",
            "kpi":          "return_pct",
            "metric":       "mean",
            "true_value":   round(clean_ret_mean, 6),
            "naive_value":  round(naive_ret_mean, 6),
            "bias_pct":     round(bias_unit_ret, 1),
            "description":  "Mean return inflated ~100× when bps rows not filtered",
        }
    )

    # ── 3. Inflow bias from duplicate rows ───────────────────────────────────
    # Use flows_in (always >= 0) so duplicates always inflate the KPI;
    # net_flows can cancel and flip the sign of bias_pct.
    true_flows  = df.loc[~df["fault_duplicate"], "flows_in"].sum()
    naive_flows = df["flows_in"].sum()
    bias_dup_flows = _pct_diff(naive_flows, true_flows)

    results.append(
        {
            "fault_type":   "duplicate",
            "kpi":          "flows_in",
            "metric":       "sum",
            "true_value":   round(true_flows, 2),
            "naive_value":  round(naive_flows, 2),
            "bias_pct":     round(bias_dup_flows, 2),
            "description":  "Total inflows overstated when duplicate rows not removed",
        }
    )

    # ── 4. AUM bias from stale data ───────────────────────────────────────────
    # Compare sum(AUM_stale_rows) vs sum(AUM_true_stale_rows)
    stale_mask = df["fault_stale"]
    if stale_mask.sum() > 0:
        aum_frozen = df.loc[stale_mask, "AUM"].sum()
        aum_true_s = df.loc[stale_mask, "AUM_true"].sum()
        bias_stale = _pct_diff(aum_frozen, aum_true_s)
    else:
        aum_frozen = aum_true_s = 0.0
        bias_stale = 0.0

    results.append(
        {
            "fault_type":   "stale",
            "kpi":          "AUM",
            "metric":       "sum (stale rows)",
            "true_value":   round(float(aum_true_s), 2),
            "naive_value":  round(float(aum_frozen), 2),
            "bias_pct":     round(bias_stale, 2),
            "description":  "AUM sum for stale rows: frozen value vs. true evolved AUM",
        }
    )

    return pd.DataFrame(results)


def _pct_diff(naive: float, true: float) -> float:
    if true == 0:
        return 0.0
    return (naive - true) / abs(true) * 100.0
