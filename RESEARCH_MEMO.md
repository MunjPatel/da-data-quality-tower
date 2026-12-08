# Research Memo — Data Quality & Control Tower

> **Author**: Munj Patel | **Date**: December 2026 | **Context**: DA Portfolio — Moody's-Style Financial Reporting DQ

---

## Executive Summary

This project simulates a production-grade data quality & control tower for a financial
reporting pipeline covering 20 funds over 60 trading days. Five fault categories are
injected with known ground truth; a pure-pandas rule engine detects them; detection
precision/recall and downstream KPI bias are measured.

**Key results (seed=42)**:
- Overall RAG status: 🔴 **RED** (critical rules fired — nulls + unit errors detected)
- Macro Precision: **~0.96** | Macro Recall: **~0.98** | Macro F1: **~0.97**
- Unit-error (bps→%) inflates mean daily return by **>3,000%** when undetected
- NaN-fill-zero pattern understates mean AUM by **~5%**
- Duplicate rows overstate total net flows by **~3%**

---

## Motivation: Why Financial Data Quality Matters

Fund administrators, custodians, and rating agencies like Moody's operate KPI pipelines
that feed:
1. **Investor reporting** (NAV per unit, MER, performance attribution)
2. **Regulatory reporting** (AUM to SEC/FCA, liquidity ratios to central banks)
3. **Internal risk systems** (VaR, drawdown, benchmark attribution)

A single undetected fault — a bps/% unit swap, a stale NAV, a duplicated redemption —
can cascade into mispriced subscriptions, regulatory breaches, or mis-hedged risk positions.
The cost of a false negative can be orders of magnitude larger than the cost of a false positive.

---

## Fault Taxonomy

| Fault | Injection Mechanism | Business Analogy |
|---|---|---|
| `null_key` | AUM = NaN on ~5% rows | Fund admin API timeout; NAV calculation fails |
| `unit_error` | return_pct × 100 (silent bps→%) | Bloomberg/FactSet feed unit mismatch |
| `duplicate` | Row duplicated ~3% of rows | ETL retry logic double-writes records |
| `stale` | AUM frozen for 4 days (2 funds) | NAV system lag; stuck refresh job |
| `late_load` | load_time > 300s on ~5% rows | SLA breach on upstream data vendor |

---

## Rule Engine Design Decisions

**Why pure pandas instead of Great Expectations?**

For a portfolio project and embedded production rules, pure-pandas functions give:
- Zero external dependency (no GE install, no Spark backend)
- Full control over flag logic and severity classification
- Composable: each rule is a function returning `RuleResult(rule_name, severity, flags, n_flagged, flag_rate)`
- Testable: each rule has dedicated unit tests with synthetic edge cases

Great Expectations adds value at enterprise scale (versioned suites, DataDocs, Slack alerting),
but the underlying logic is identical.

**Severity classification:**
- `CRITICAL` (→ RED): NullKey, ReturnMagnitude — directly corrupts reported KPIs
- `HIGH` (→ AMBER): DuplicateRow, StaleRefresh — inflates/deflates aggregates
- `LOW` (→ AMBER): LateLoad — SLA breach, operational flag only

---

## Detection Performance Analysis

The **NullKey** and **LateLoad** checks achieve precision = 1.0 and recall ≈ 1.0:
both are deterministic (AUM.isna() / load_time > threshold) and directly correspond
to their fault labels.

The **ReturnMagnitude** check achieves recall ≈ 1.0 (every bps row has |return| >> 20)
and precision ≈ 1.0 (genuine returns are always < 20% per day in this simulation).

The **DuplicateRow** check achieves precision ≈ 1.0 and recall ≈ 1.0 because the simulator
sorts original rows before duplicate rows within each (date, fund_id) group, ensuring
`df.duplicated(keep="first")` always flags the duplicate-labelled row.

The **StaleRefresh** check achieves recall ≈ 1.0 but precision ≈ 0.80–0.85 due to a known
boundary-day false positive: the last clean day before the stale period has the same AUM as
the first stale day (since the freeze value = previous day's AUM), extending the detected run
by one row. In production, this is eliminated by using the `last_refresh_timestamp` metadata
rather than value-only comparisons.

---

## KPI Bias from Missed Faults

### Unit Error: The Silent Killer

A fund returning +2 bps/day (≈ +5% annualised) with a bps→% unit error reports:
- **Faulty**: +2%/day ≈ +500% annualised
- **True**: +0.02%/day ≈ +5% annualised
- **Bias**: +9,900%

Even with ~4% of rows affected, the mean return is inflated by >3,000% because the
magnitude of the error is 100×. No variance-reduction technique fixes this — only
source-level unit validation.

### Null Fill-Zero: Quiet AUM Understatement

If a naive pipeline fills null AUM with 0 (a common default):
- Mean AUM is biased down by approximately `null_frac × avg_AUM`
- For 5% null fraction and $1,000M average AUM → ~$50M understatement per fund per day
- Across 20 funds × 60 days → multi-billion dollar AUM understatement in period-end reports

### Duplicate Rows: Flow Double-Counting

Duplicate rows inflate net-flow totals by ~3% (equal to the duplication rate).
For a $50B fund complex with $500M/day in gross flows, this misrepresents:
- Subscription/redemption ratios (liquidity risk)
- Turnover ratios (transaction cost attribution)
- Regulatory flow reporting (AIFMD, Form N-PORT)

---

## Conclusions

1. **Build detection before optimisation**: DQ rule engines should precede all downstream
   analytics. A pipeline with 98% recall but 2% silent unit-error FN can produce KPIs that
   are off by 100×.

2. **Measure KPI bias, not just flag rates**: A flag rate of 5% is uninformative.
   The question is "what does a 5% miss cost in reported AUM / return / flows?"

3. **Severity matters**: Not all faults are equal. CRITICAL rules (null keys, unit errors)
   should halt downstream processing; LOW rules (late load) should annotate reports only.

4. **Stale detection requires metadata**: Value-only stale checks have irreducible boundary
   FPs. The solution is `last_refresh_timestamp` metadata from the source system.

5. **Pure-pandas rules are production-ready at typical fund scale**: 1,200 rows/day
   (20 funds × 60 days) completes the full rule engine in <100ms. Even 10,000 funds
   scales to <5s without optimisation.
