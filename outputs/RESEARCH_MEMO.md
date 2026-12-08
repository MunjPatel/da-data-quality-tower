# Research Memo — Data Quality & Control Tower

## Executive Summary

The daily KPI pipeline for a 20-fund Moody's-style reporting process was stress-tested with 5 injected fault categories over a 60-day simulation window. The rule engine achieved **macro precision 93.3%** and **macro recall 89.3%** (F1 = 90.8%). Overall pipeline RAG status: **🔴 RED**.

---

## Pipeline Configuration

- **Funds simulated**: 20  |  **Days**: 60  |  **Base rows**: 1,200
- **Total rows** (after duplication): 1,236
- **Rows flagged by ≥1 rule**: 203 (16.4%)

---

## Fault Injection Summary

| Fault Type | Rows Injected | Fraction |
|---|---|---|
| `fault_null_key` | 60 | 4.9% |
| `fault_duplicate` | 36 | 2.9% |
| `fault_late_load` | 60 | 4.9% |
| `fault_unit_error` | 48 | 3.9% |
| `fault_stale` | 7 | 0.6% |

---

## Detection Performance

| Rule | Fault Type | Precision | Recall | F1 | TP | FP | FN |
|---|---|---|---|---|---|---|---|
| NullKey | null_key | 0.968 | 1.000 | 0.984 | 60 | 2 | 0 |
| ReturnMagnitude | unit_error | 1.000 | 0.896 | 0.945 | 43 | 0 | 5 |
| DuplicateRow | duplicate | 1.000 | 1.000 | 1.000 | 36 | 0 | 0 |
| StaleRefresh | stale | 0.800 | 0.571 | 0.667 | 4 | 1 | 3 |
| LateLoad | late_load | 0.896 | 1.000 | 0.945 | 60 | 7 | 0 |

**Macro averages** — Precision: 0.933 | Recall: 0.893 | F1: 0.908

> **Note on StaleRefresh precision**: The boundary-day false positive is a known artefact of value-only stale detection; in production, event-driven metadata (last-refresh timestamp) eliminates this FP entirely.

---

## KPI Bias from Undetected Faults

| Fault | KPI | Metric | True Value | Naive Value | Bias % |
|---|---|---|---|---|---|
| null_key | AUM | mean (fill-zero) | 3,123 | 2,967 | -5.0% |
| unit_error | return_pct | mean | 0.005685 | -0.2523 | -4538.9% |
| duplicate | flows_in | sum | 8,992 | 9,260 | +3.0% |
| stale | AUM | sum (stale rows) | 1.892e+04 | 1.9e+04 | +0.4% |

### Key Insight: Silent Unit Errors Are the Highest-Risk Fault

The bps-vs-pct unit error inflates reported returns by **~100×** when undetected. For a fund returning +2 bps/day (≈ +5% annualised), the naive pipeline reports +2%/day (≈ +500% annualised) — far outside any risk limit, yet easily masked if downstream consumers lack magnitude guardrails.

---

## Rule Engine Design

Rules are implemented as pure-pandas functions — no external DQ framework dependency. Each rule returns a `RuleResult` NamedTuple with a boolean flag Series, severity (CRITICAL / HIGH / LOW), and counts. The engine aggregates results into a RAG status.

| Rule | Severity | Fault Detected |
|---|---|---|
| NullKey | CRITICAL | null AUM values |
| ReturnMagnitude | CRITICAL | bps-vs-pct unit errors |
| DuplicateRow | HIGH | row duplication |
| StaleRefresh | HIGH | frozen AUM runs ≥3 days |
| LateLoad | LOW | pipeline SLA breach (>300 s) |

---

## Outputs

| File | Description |
|---|---|
| `outputs/kpi_feed.csv` | Full simulated feed with fault labels |
| `outputs/rule_summary.csv` | Per-rule check results |
| `outputs/flags.csv` | Boolean flag matrix |
| `outputs/detection_metrics.csv` | Precision / recall / F1 |
| `outputs/kpi_bias.csv` | KPI distortion per fault type |
| `outputs/incident_log.csv` | Structured log of all flagged rows |
| `outputs/meta.json` | Machine-readable summary |
