# INTERVIEW.md — Data Quality & Control Tower

Likely questions from Moody's / fund-administrator / asset-manager DA interviews,
grounded in this project.

---

## Data Quality Framework

**Q: Walk me through how you'd design a data quality pipeline for a financial reporting process.**

Five-layer approach:
1. **Ingestion checks**: null keys, schema validation, row counts vs. expected
2. **Domain checks**: return magnitudes, AUM plausibility, flow sign consistency
3. **Temporal checks**: stale refresh detection, late-load SLA, sequence gaps
4. **Cross-source reconciliation**: NAV from fund admin vs. custodian, flow totals vs. bank statements
5. **Downstream impact**: quantify KPI bias if faults slip through (what does a 1% false-negative rate cost in reporting accuracy?)

In this project, all five are implemented as pure-pandas rule functions — no Great Expectations dependency — to show the underlying logic clearly.

---

**Q: What are the most dangerous silent faults in financial KPI pipelines?**

Ranked by business impact:
1. **Unit errors (bps vs %)**: A fund returning +2 bps/day becomes +200%/year in reporting. Easy to miss visually. Magnitude guardrails (|return| > 20%) catch this.
2. **Stale refresh**: AUM frozen while markets move. NAV per unit wrong; MER calculations wrong; investor reporting misleading. Time-of-refresh metadata check is the gold standard.
3. **Null keys**: Missing AUM rows quietly reduce reported AUM totals (if filled with 0) or inflate averages (if dropped). The issue is that the *denominator* of AUM-weighted metrics silently changes.
4. **Duplicate rows**: Doubles net-flow contributions, inflates volume-weighted averages, corrupts attribution analytics.

---

**Q: How do you measure a DQ rule engine's effectiveness?**

Use **precision / recall** against injected ground-truth faults (the approach in this project):

- **Recall** (sensitivity): what fraction of real faults did we catch? Low recall = silent KPI bias.
- **Precision** (specificity): what fraction of flags were real faults? Low precision = alert fatigue.
- **F1**: harmonic mean, balances both.

Target: Recall > 0.95 for CRITICAL faults (null, unit error). Precision > 0.90 to avoid alert fatigue.

Additional metrics:
- **Mean time to detect** (MTTD): how quickly would the rule catch a drift?
- **False-negative KPI impact**: expected $ bias per FN event (see KPI bias table in this project).

---

**Q: How would you extend this rule engine to production?**

1. **Great Expectations integration**: expose each rule as an Expectation Suite for versioning and HTML reports.
2. **Alerting**: connect RAG status to PagerDuty / Slack via webhook on RED or threshold AMBER.
3. **Historical trending**: track flag rates per rule over time → detect gradual degradation.
4. **Lineage**: tag each flagged row with the rule, timestamp, and downstream reports it would affect.
5. **Automated remediation**: for late_load, trigger re-pull; for null_key, trigger fallback to previous day's value with incident ticket.

---

## KPI-Specific Questions

**Q: How do you detect a bps-vs-percent unit error in a live pipeline?**

Three complementary checks:
1. **Magnitude guard**: |daily_return_pct| > 20% → flag. No real fund moves 20% per day.
2. **Distribution shift**: rolling z-score of mean return; bps returns inflate the mean by ~100×.
3. **Cross-source check**: compare return_pct × AUM vs. next_AUM − prev_AUM − net_flows; large discrepancy signals unit mismatch.

This project uses check 1 (magnitude guard). Check 3 is the most robust but requires cross-table joins.

---

**Q: How do you handle stale data detection when legitimate funds can have flat AUM?**

Pure-value stale detection (same AUM for N days) has boundary false positives:
- A money-market fund in a no-flow day may genuinely have the same AUM.
- Fix: use the **last-refresh timestamp** (metadata column), not just the value.
- If timestamp metadata is unavailable: add a cross-check with daily returns × AUM vs. next-day AUM delta — if the implied delta is non-zero but AUM didn't change, that's stale.

This project notes the boundary-day false positive and reports precision ~80% for StaleRefresh — intentionally realistic to show the limitation.

---

**Q: What's the difference between DQ checks in an ELT pipeline vs. Great Expectations?**

| Aspect | Pure-pandas rules (this project) | Great Expectations |
|---|---|---|
| **Dependency** | None (pandas only) | Full GE install |
| **Output** | boolean Series → custom dashboard | HTML report, JSON |
| **Versioning** | Manual | Expectation Suite JSON |
| **Alerting** | Custom | Built-in DataDocs + email |
| **Performance** | Scales with pandas (< 1M rows easily) | Same under the hood |

For quick DA prototypes or embedded rules in ETL, pure-pandas is preferable. For enterprise-wide DQ governance, GE adds versioning and documentation.

---

**Q: How would you report on KPI data quality to a non-technical stakeholder?**

RAG dashboard (this project's approach):
- 🔴 RED = critical faults detected; KPI reports should not be distributed
- 🟡 AMBER = non-critical issues; flag in distribution email
- 🟢 GREEN = clean; proceed

Also show:
- Number of rows flagged / total (intuitive fraction)
- KPI bias table: "if we hadn't caught the bps error, mean return would have been reported as +50%/year instead of +5%/year"
- Incident log: which funds, which dates → traceability for audit

---

**Q: What is a false negative more dangerous than a false positive in financial reporting?**

A **false positive** (flag a clean row): wastes analyst time, creates alert fatigue. Annoying but recoverable — the analyst investigates and clears the flag.

A **false negative** (miss a real fault): a corrupted KPI enters the report. If the report goes to investors, regulators, or risk managers:
- **Investor harm**: misstated NAV per unit → incorrect subscription/redemption pricing
- **Regulatory risk**: incorrect AUM reporting to SEC/FCA → potential enforcement
- **Model risk**: faulty returns used as inputs to attribution or VaR → downstream model errors

Therefore: optimise recall first (catch everything), then tune precision (reduce noise).

---

## Scenario Questions

**Q: AUM for one fund hasn't changed in 5 days. What do you do?**

1. Check the last-refresh timestamp in the source system — did a feed fail silently?
2. Cross-check with the fund's custodian statement for those 5 days.
3. Verify net flows: if flows_in = flows_out = 0 and market was flat, stable AUM is plausible. But 5 days of exactly zero market movement is statistically implausible.
4. Raise incident ticket with severity HIGH; mark those rows in the incident log.
5. Flag in report distribution: "FUND_X AUM data under review for 2026-01-07 through 2026-01-13."

**Q: A fund shows +80% return for one day. What's your process?**

1. **Automated**: ReturnMagnitude rule fires → RED status → pipeline holds.
2. **Investigate**: Is this bps-as-pct? (most likely) Or a corporate action (spin-off, distribution)? Or a genuine crisis event?
3. **Cross-check**: Pull raw trade data for that fund/date. Compare AUM delta to flows + returns.
4. **Remediation**: If unit error, correct the source feed and reprocess. If legitimate event, add an exception flag and document.
5. **Retrospective**: Add a unit test for this exact fund/date pattern to prevent regression.
