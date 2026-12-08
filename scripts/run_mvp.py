"""
run_mvp.py — Data Quality & Control Tower  (Moody's-style Financial Reporting)
================================================================================
Run from project root:
    python scripts/run_mvp.py

Pipeline Steps
--------------
1. Simulate daily KPI feed (20 funds × 60 days) with 5 injected fault types
2. Run rule engine — pure-pandas checks (no Great Expectations dependency)
3. Compute detection precision / recall / F1 per fault type
4. Quantify KPI bias for each undetected fault category
5. Build incident log
6. Save all outputs: CSVs, meta.json, RESEARCH_MEMO.md
"""

from __future__ import annotations

import os
import sys
import json

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROJECT_ROOT)

import pandas as pd

from src.simulator import simulate_kpi_feed, SimConfig
from src.rules import ALL_RULES, RULE_TO_FAULT
from src.engine import run_engine
from src.metrics import compute_detection_metrics, compute_overall_metrics, compute_kpi_bias
from src.incident_log import build_incident_log

DATA_DIR   = os.path.join(PROJECT_ROOT, "data")
OUTPUT_DIR = os.path.join(PROJECT_ROOT, "outputs")
os.makedirs(DATA_DIR,   exist_ok=True)
os.makedirs(OUTPUT_DIR, exist_ok=True)


# ── Helpers ───────────────────────────────────────────────────────────────────

def _fmt_pct(v: float) -> str:
    return f"{v:+.1f}%"


def _rag_emoji(status: str) -> str:
    return {"RED": "🔴", "AMBER": "🟡", "GREEN": "🟢"}.get(status, "?")


# ── Main ──────────────────────────────────────────────────────────────────────

def main() -> None:
    sep = "=" * 68
    print(sep)
    print("  Data Quality & Control Tower — Moody's-Style Financial KPI Pipeline")
    print(sep)

    # ── 1. Simulate daily KPI feed ────────────────────────────────────────────
    print("\n[1/6] Simulating daily KPI feed with injected faults...")
    cfg = SimConfig(n_funds=20, n_days=60, seed=42)
    df = simulate_kpi_feed(cfg)
    n_base = cfg.n_funds * cfg.n_days
    n_total = len(df)
    print(f"  → Base rows  : {n_base:,}  ({cfg.n_funds} funds × {cfg.n_days} days)")
    print(f"  → Total rows : {n_total:,}  (after duplicate injection)")

    fault_counts = {fc: int(df[fc].sum()) for fc in
                    ["fault_null_key", "fault_duplicate", "fault_late_load",
                     "fault_unit_error", "fault_stale"]}
    for fc, cnt in fault_counts.items():
        print(f"  → {fc:<22}: {cnt:>4} rows injected ({cnt/n_total*100:.1f}%)")

    df.to_csv(os.path.join(DATA_DIR, "kpi_feed.csv"), index=False)
    print(f"  → Saved: data/kpi_feed.csv")

    # ── 2. Run rule engine ────────────────────────────────────────────────────
    print("\n[2/6] Running rule engine (5 pure-pandas checks)...")
    result = run_engine(df)

    print(f"\n  {'Rule':<20} {'Severity':<10} {'Flagged':>8} {'Rate':>7}  Status")
    print("  " + "-" * 55)
    for _, row in result.summary.iterrows():
        print(
            f"  {row['rule']:<20} {row['severity']:<10} "
            f"{row['n_flagged']:>8,} {row['flag_rate_pct']:>6.1f}%  {row['status']}"
        )
    print(f"\n  Overall RAG Status: {_rag_emoji(result.rag_status)} {result.rag_status}")
    print(f"  Rows with ≥1 flag : {result.n_flagged_total:,} / {result.n_rows:,} "
          f"({result.n_flagged_total/result.n_rows*100:.1f}%)")

    result.summary.to_csv(os.path.join(OUTPUT_DIR, "rule_summary.csv"), index=False)
    result.combined_flags.to_csv(os.path.join(OUTPUT_DIR, "flags.csv"), index=False)

    # ── 3. Detection metrics ──────────────────────────────────────────────────
    print("\n[3/6] Computing detection precision / recall / F1...")
    det_df = compute_detection_metrics(df, result)
    overall = compute_overall_metrics(det_df)

    print(f"\n  {'Rule':<20} {'Fault Type':<16} {'Prec':>6} {'Rec':>6} {'F1':>6}  TP / FP / FN")
    print("  " + "-" * 72)
    for _, row in det_df.iterrows():
        print(
            f"  {row['rule']:<20} {row['fault_type']:<16} "
            f"{row['precision']:>6.3f} {row['recall']:>6.3f} {row['f1']:>6.3f}  "
            f"{row['TP']:>4} / {row['FP']:>4} / {row['FN']:>4}"
        )
    print(f"\n  Macro-avg  Precision={overall['macro_precision']:.3f}  "
          f"Recall={overall['macro_recall']:.3f}  F1={overall['macro_f1']:.3f}")

    det_df.to_csv(os.path.join(OUTPUT_DIR, "detection_metrics.csv"), index=False)

    # ── 4. KPI bias ───────────────────────────────────────────────────────────
    print("\n[4/6] Quantifying KPI bias from undetected faults...")
    bias_df = compute_kpi_bias(df)

    print(f"\n  {'Fault':<14} {'KPI':<14} {'Metric':<22} {'True':>12} {'Naive':>12} {'Bias%':>8}")
    print("  " + "-" * 86)
    for _, row in bias_df.iterrows():
        print(
            f"  {row['fault_type']:<14} {row['kpi']:<14} {row['metric']:<22} "
            f"{row['true_value']:>12,.4g} {row['naive_value']:>12,.4g} "
            f"{_fmt_pct(row['bias_pct']):>8}"
        )

    bias_df.to_csv(os.path.join(OUTPUT_DIR, "kpi_bias.csv"), index=False)

    # ── 5. Incident log ───────────────────────────────────────────────────────
    print("\n[5/6] Building incident log...")
    inc_df = build_incident_log(df, result)
    inc_df.to_csv(os.path.join(OUTPUT_DIR, "incident_log.csv"), index=False)
    print(f"  → {len(inc_df):,} incidents logged across {inc_df['rule'].nunique()} rules")
    # Show the first 5 incidents as a sample
    if len(inc_df) > 0:
        print(inc_df.head(5).to_string(index=False))

    # ── 6. Save meta.json + RESEARCH_MEMO.md ─────────────────────────────────
    print("\n[6/6] Saving meta.json and RESEARCH_MEMO.md...")

    meta = {
        "rag_status":        result.rag_status,
        "n_rows":            result.n_rows,
        "n_base_rows":       n_base,
        "n_flagged_total":   result.n_flagged_total,
        "flagged_rate_pct":  round(result.n_flagged_total / result.n_rows * 100, 2),
        "fault_injection":   fault_counts,
        "detection": {
            row["rule"]: {
                "fault_type": row["fault_type"],
                "precision":  row["precision"],
                "recall":     row["recall"],
                "f1":         row["f1"],
                "TP": row["TP"], "FP": row["FP"], "FN": row["FN"],
            }
            for _, row in det_df.iterrows()
        },
        "macro_precision": overall["macro_precision"],
        "macro_recall":    overall["macro_recall"],
        "macro_f1":        overall["macro_f1"],
        "kpi_bias": {
            row["fault_type"] + "_" + row["kpi"].lower() + "_bias_pct": row["bias_pct"]
            for _, row in bias_df.iterrows()
        },
        "n_incidents": len(inc_df),
    }

    with open(os.path.join(OUTPUT_DIR, "meta.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, indent=2)

    _write_research_memo(meta, det_df, bias_df, overall)

    # ── Final summary ─────────────────────────────────────────────────────────
    print("\n" + sep)
    print(f"  OVERALL RAG STATUS : {_rag_emoji(result.rag_status)} {result.rag_status}")
    print(f"  Macro Precision    : {overall['macro_precision']:.3f}")
    print(f"  Macro Recall       : {overall['macro_recall']:.3f}")
    print(f"  Macro F1           : {overall['macro_f1']:.3f}")
    print(sep)
    print(f"  Outputs → {OUTPUT_DIR}")
    print(sep)


def _write_research_memo(meta: dict, det_df: pd.DataFrame,
                         bias_df: pd.DataFrame, overall: dict) -> None:
    rag = meta["rag_status"]
    emoji = _rag_emoji(rag)

    lines = [
        "# Research Memo — Data Quality & Control Tower",
        "",
        "## Executive Summary",
        "",
        f"The daily KPI pipeline for a 20-fund Moody's-style reporting process was "
        f"stress-tested with 5 injected fault categories over a 60-day simulation window. "
        f"The rule engine achieved **macro precision {overall['macro_precision']:.1%}** and "
        f"**macro recall {overall['macro_recall']:.1%}** (F1 = {overall['macro_f1']:.1%}). "
        f"Overall pipeline RAG status: **{emoji} {rag}**.",
        "",
        "---",
        "",
        "## Pipeline Configuration",
        "",
        f"- **Funds simulated**: 20  |  **Days**: 60  |  **Base rows**: {meta['n_base_rows']:,}",
        f"- **Total rows** (after duplication): {meta['n_rows']:,}",
        f"- **Rows flagged by ≥1 rule**: {meta['n_flagged_total']:,} "
        f"({meta['flagged_rate_pct']:.1f}%)",
        "",
        "---",
        "",
        "## Fault Injection Summary",
        "",
        "| Fault Type | Rows Injected | Fraction |",
        "|---|---|---|",
    ]
    for fc, cnt in meta["fault_injection"].items():
        lines.append(f"| `{fc}` | {cnt} | {cnt/meta['n_rows']*100:.1f}% |")

    lines += [
        "",
        "---",
        "",
        "## Detection Performance",
        "",
        "| Rule | Fault Type | Precision | Recall | F1 | TP | FP | FN |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for _, row in det_df.iterrows():
        lines.append(
            f"| {row['rule']} | {row['fault_type']} | "
            f"{row['precision']:.3f} | {row['recall']:.3f} | {row['f1']:.3f} | "
            f"{row['TP']} | {row['FP']} | {row['FN']} |"
        )
    lines += [
        "",
        f"**Macro averages** — Precision: {overall['macro_precision']:.3f} | "
        f"Recall: {overall['macro_recall']:.3f} | F1: {overall['macro_f1']:.3f}",
        "",
        "> **Note on StaleRefresh precision**: The boundary-day false positive is a known "
        "artefact of value-only stale detection; in production, event-driven metadata "
        "(last-refresh timestamp) eliminates this FP entirely.",
        "",
        "---",
        "",
        "## KPI Bias from Undetected Faults",
        "",
        "| Fault | KPI | Metric | True Value | Naive Value | Bias % |",
        "|---|---|---|---|---|---|",
    ]
    for _, row in bias_df.iterrows():
        lines.append(
            f"| {row['fault_type']} | {row['kpi']} | {row['metric']} | "
            f"{row['true_value']:,.4g} | {row['naive_value']:,.4g} | "
            f"{row['bias_pct']:+.1f}% |"
        )

    lines += [
        "",
        "### Key Insight: Silent Unit Errors Are the Highest-Risk Fault",
        "",
        "The bps-vs-pct unit error inflates reported returns by **~100×** when undetected. "
        "For a fund returning +2 bps/day (≈ +5% annualised), the naive pipeline reports "
        "+2%/day (≈ +500% annualised) — far outside any risk limit, yet easily masked if "
        "downstream consumers lack magnitude guardrails.",
        "",
        "---",
        "",
        "## Rule Engine Design",
        "",
        "Rules are implemented as pure-pandas functions — no external DQ framework dependency. "
        "Each rule returns a `RuleResult` NamedTuple with a boolean flag Series, severity "
        "(CRITICAL / HIGH / LOW), and counts. The engine aggregates results into a RAG status.",
        "",
        "| Rule | Severity | Fault Detected |",
        "|---|---|---|",
        "| NullKey | CRITICAL | null AUM values |",
        "| ReturnMagnitude | CRITICAL | bps-vs-pct unit errors |",
        "| DuplicateRow | HIGH | row duplication |",
        "| StaleRefresh | HIGH | frozen AUM runs ≥3 days |",
        "| LateLoad | LOW | pipeline SLA breach (>300 s) |",
        "",
        "---",
        "",
        "## Outputs",
        "",
        "| File | Description |",
        "|---|---|",
        "| `outputs/kpi_feed.csv` | Full simulated feed with fault labels |",
        "| `outputs/rule_summary.csv` | Per-rule check results |",
        "| `outputs/flags.csv` | Boolean flag matrix |",
        "| `outputs/detection_metrics.csv` | Precision / recall / F1 |",
        "| `outputs/kpi_bias.csv` | KPI distortion per fault type |",
        "| `outputs/incident_log.csv` | Structured log of all flagged rows |",
        "| `outputs/meta.json` | Machine-readable summary |",
        "",
    ]

    memo_text = "\n".join(lines)
    with open(
        os.path.join(OUTPUT_DIR, "RESEARCH_MEMO.md"), "w", encoding="utf-8"
    ) as f:
        f.write(memo_text)
    print(f"  → Saved: outputs/RESEARCH_MEMO.md")


if __name__ == "__main__":
    main()
