"""
engine.py — DQ Engine Orchestrator
====================================
Runs all registered rules against a DataFrame in one pass and aggregates:
  - Per-rule RuleResult (flags, severity, counts)
  - Combined flag matrix (one bool column per rule)
  - Overall RAG status: GREEN / AMBER / RED
  - Summary DataFrame for reporting
"""

from __future__ import annotations

import pandas as pd
from dataclasses import dataclass, field
from typing import List

from .rules import ALL_RULES, RuleResult, SEVERITY_CRITICAL, SEVERITY_HIGH, SEVERITY_LOW


@dataclass
class DQEngineResult:
    rule_results: List[RuleResult]
    combined_flags: pd.DataFrame    # bool DataFrame, one col per rule
    rag_status: str                 # 'GREEN' | 'AMBER' | 'RED'
    n_rows: int
    n_flagged_total: int            # rows flagged by ≥1 rule
    summary: pd.DataFrame           # rule, severity, n_flagged, flag_rate_pct


def run_engine(df: pd.DataFrame) -> DQEngineResult:
    """
    Execute every rule in ALL_RULES against *df* and return aggregated results.

    RAG logic:
      RED   — any CRITICAL rule fires
      AMBER — any HIGH or LOW rule fires (but no CRITICAL)
      GREEN — no rules fire
    """
    rule_results: List[RuleResult] = [rule(df) for rule in ALL_RULES]

    # ── Combined flag matrix ──────────────────────────────────────────────────
    flags_dict = {r.rule_name: r.flags for r in rule_results}
    combined_flags = pd.DataFrame(flags_dict, index=df.index)

    # ── RAG status ────────────────────────────────────────────────────────────
    fired_severities = {r.severity for r in rule_results if r.n_flagged > 0}
    if SEVERITY_CRITICAL in fired_severities:
        rag_status = "RED"
    elif SEVERITY_HIGH in fired_severities or SEVERITY_LOW in fired_severities:
        rag_status = "AMBER"
    else:
        rag_status = "GREEN"

    # ── Summary table ─────────────────────────────────────────────────────────
    summary_rows = [
        {
            "rule":          r.rule_name,
            "severity":      r.severity,
            "n_flagged":     r.n_flagged,
            "flag_rate_pct": round(r.flag_rate * 100.0, 2),
            "status":        "FAIL" if r.n_flagged > 0 else "PASS",
        }
        for r in rule_results
    ]
    summary = pd.DataFrame(summary_rows)

    n_flagged_total = int(combined_flags.any(axis=1).sum())

    return DQEngineResult(
        rule_results=rule_results,
        combined_flags=combined_flags,
        rag_status=rag_status,
        n_rows=len(df),
        n_flagged_total=n_flagged_total,
        summary=summary,
    )
