"""
incident_log.py — Structured Incident Log Builder
==================================================
Builds a tidy DataFrame of every flagged row with contextual detail,
suitable for display in the RAG dashboard or export to a ticketing system.
"""

from __future__ import annotations

import pandas as pd
from typing import TYPE_CHECKING

from .rules import LATE_THRESHOLD_SEC

if TYPE_CHECKING:
    from .engine import DQEngineResult


def build_incident_log(
    df: pd.DataFrame,
    engine_result: "DQEngineResult",
) -> pd.DataFrame:
    """
    Returns a DataFrame with one row per flagged (rule, row) pair.

    Columns: date, fund_id, rule, severity, detail
    """
    incident_dfs: list[pd.DataFrame] = []

    for r in engine_result.rule_results:
        if r.n_flagged == 0:
            continue

        flagged = df.loc[r.flags, ["date", "fund_id"]].copy()
        flagged["rule"]     = r.rule_name
        flagged["severity"] = r.severity

        # Build detail string (vectorised)
        if r.rule_name == "NullKey":
            flagged["detail"] = "AUM is null — row excluded from reporting"

        elif r.rule_name == "DuplicateRow":
            flagged["detail"] = (
                "Duplicate row for fund_id="
                + df.loc[r.flags, "fund_id"].astype(str)
                + " on "
                + df.loc[r.flags, "date"].dt.strftime("%Y-%m-%d")
            ).values

        elif r.rule_name == "LateLoad":
            flagged["detail"] = (
                "load_time="
                + df.loc[r.flags, "load_time_sec"].round(0).astype(int).astype(str)
                + f"s > SLA {int(LATE_THRESHOLD_SEC)}s"
            ).values

        elif r.rule_name == "ReturnMagnitude":
            flagged["detail"] = (
                "return_pct="
                + df.loc[r.flags, "return_pct"].round(2).astype(str)
                + "% — outside [-20%, +20%] plausible range"
            ).values

        elif r.rule_name == "StaleRefresh":
            flagged["detail"] = (
                "AUM="
                + df.loc[r.flags, "AUM"].round(2).astype(str)
                + " frozen ≥3 consecutive business days"
            ).values

        else:
            flagged["detail"] = f"Rule {r.rule_name} fired"

        incident_dfs.append(flagged)

    if not incident_dfs:
        return pd.DataFrame(
            columns=["date", "fund_id", "rule", "severity", "detail"]
        )

    log = pd.concat(incident_dfs, ignore_index=True)
    log = log.sort_values(["date", "fund_id", "rule"]).reset_index(drop=True)
    return log
