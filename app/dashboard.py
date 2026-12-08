"""
dashboard.py — Data Quality & Control Tower  Streamlit Dashboard
=================================================================
Displays RAG status, detection metrics, KPI bias charts, and incident log.

Run from project root:
    streamlit run app/dashboard.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

# ── Path bootstrap (shared.plot_theme via portfolio root) ─────────────────────
ROOT = Path(__file__).resolve().parents[1]      # 02_da_data_quality_tower/
sys.path.insert(0, str(ROOT))  # local shared/

from shared.plot_theme import COLORS, apply_plotly_theme  # noqa: E402

# ── Page config ───────────────────────────────────────────────────────────────
st.set_page_config(
    page_title="Data Quality Control Tower",
    page_icon="🏗️",
    layout="wide",
)
st.markdown(
    f"<style>.stApp {{ background-color: {COLORS['bg']}; color: {COLORS['text']}; }}</style>",
    unsafe_allow_html=True,
)

# ── Load outputs ──────────────────────────────────────────────────────────────
OUT = ROOT / "outputs"

if not (OUT / "meta.json").exists():
    st.warning(
        "⚠️  Run `python scripts/run_mvp.py` first to generate outputs."
    )
    st.stop()

meta     = json.loads((OUT / "meta.json").read_text(encoding="utf-8"))
det_df   = pd.read_csv(OUT / "detection_metrics.csv")
bias_df  = pd.read_csv(OUT / "kpi_bias.csv")
rule_df  = pd.read_csv(OUT / "rule_summary.csv")
inc_df   = pd.read_csv(OUT / "incident_log.csv", parse_dates=["date"])

# ── RAG helper ────────────────────────────────────────────────────────────────
RAG_COLOR = {"RED": COLORS["danger"], "AMBER": COLORS["warn"], "GREEN": COLORS["good"]}
RAG_EMOJI = {"RED": "🔴", "AMBER": "🟡", "GREEN": "🟢"}

rag = meta.get("rag_status", "?")

# ── Header ────────────────────────────────────────────────────────────────────
st.title(f"{RAG_EMOJI.get(rag, '?')} Data Quality & Control Tower")
st.caption("Moody's-style financial reporting pipeline · 20 funds · 60 trading days")

# ── KPI strip ─────────────────────────────────────────────────────────────────
c1, c2, c3, c4, c5 = st.columns(5)
c1.metric("Pipeline Status",   f"{RAG_EMOJI.get(rag, '?')} {rag}")
c2.metric("Total Rows",        f"{meta['n_rows']:,}")
c3.metric("Flagged Rows",      f"{meta['n_flagged_total']:,}  ({meta['flagged_rate_pct']:.1f}%)")
c4.metric("Macro Precision",   f"{meta['macro_precision']:.1%}")
c5.metric("Macro Recall",      f"{meta['macro_recall']:.1%}")

st.divider()

# ── Tabs ──────────────────────────────────────────────────────────────────────
tab_rag, tab_det, tab_bias, tab_inc, tab_memo = st.tabs(
    ["🔴 RAG Summary", "📊 Detection Metrics", "📉 KPI Bias", "📋 Incident Log", "📄 Memo"]
)

# ── Tab 1: RAG Summary ────────────────────────────────────────────────────────
with tab_rag:
    st.subheader("Rule Engine — Check Results")

    _sev_color = {
        "CRITICAL": COLORS["danger"],
        "HIGH":     COLORS["warn"],
        "LOW":      COLORS["muted"],
    }

    for _, row in rule_df.iterrows():
        status_icon = "✅" if row["status"] == "PASS" else "❌"
        sev_col = _sev_color.get(row["severity"], COLORS["text"])
        st.markdown(
            f"**{status_icon} {row['rule']}** "
            f"<span style='color:{sev_col}'>[{row['severity']}]</span>  "
            f"— {row['n_flagged']:,} rows flagged ({row['flag_rate_pct']:.1f}%)",
            unsafe_allow_html=True,
        )

    st.divider()
    # Stacked bar: flagged vs clean per rule
    fig_rag = go.Figure()
    fig_rag.add_bar(
        name="Flagged",
        x=rule_df["rule"],
        y=rule_df["n_flagged"],
        marker_color=COLORS["danger"],
    )
    fig_rag.add_bar(
        name="Clean",
        x=rule_df["rule"],
        y=meta["n_rows"] - rule_df["n_flagged"],
        marker_color=COLORS["good"],
    )
    fig_rag.update_layout(barmode="stack", title="Flagged vs Clean Rows per Rule")
    apply_plotly_theme(fig_rag)
    st.plotly_chart(fig_rag, use_container_width=True)

# ── Tab 2: Detection Metrics ──────────────────────────────────────────────────
with tab_det:
    st.subheader("Precision / Recall / F1 per Fault Type")
    st.dataframe(
        det_df[["rule", "fault_type", "precision", "recall", "f1", "TP", "FP", "FN"]],
        use_container_width=True,
    )

    fig_det = px.bar(
        det_df.melt(id_vars=["rule"], value_vars=["precision", "recall", "f1"],
                    var_name="metric", value_name="score"),
        x="rule", y="score", color="metric", barmode="group",
        title="Detection Performance by Rule",
        color_discrete_map={
            "precision": COLORS["accent"],
            "recall":    COLORS["accent2"],
            "f1":        COLORS["good"],
        },
    )
    apply_plotly_theme(fig_det)
    st.plotly_chart(fig_det, use_container_width=True)

    # Confusion matrix heat-map (flattened)
    st.subheader("Confusion Matrix Summary")
    cm_data = det_df[["rule", "TP", "FP", "FN", "TN"]].set_index("rule")
    fig_cm = px.imshow(
        cm_data,
        text_auto=True,
        color_continuous_scale="Blues",
        title="TP / FP / FN / TN per Rule",
        aspect="auto",
    )
    apply_plotly_theme(fig_cm)
    st.plotly_chart(fig_cm, use_container_width=True)

# ── Tab 3: KPI Bias ───────────────────────────────────────────────────────────
with tab_bias:
    st.subheader("KPI Distortion when Faults Go Undetected")
    st.dataframe(
        bias_df[["fault_type", "kpi", "metric", "true_value", "naive_value",
                 "bias_pct", "description"]],
        use_container_width=True,
    )

    fig_bias = px.bar(
        bias_df,
        x="fault_type",
        y="bias_pct",
        color="bias_pct",
        color_continuous_scale=["green", "yellow", "red"],
        text=bias_df["bias_pct"].apply(lambda x: f"{x:+.1f}%"),
        title="KPI Bias % per Fault Type (naive pipeline vs. true)",
        labels={"bias_pct": "Bias (%)", "fault_type": "Fault Type"},
    )
    apply_plotly_theme(fig_bias)
    st.plotly_chart(fig_bias, use_container_width=True)

    st.info(
        "🔑 **Key insight**: The *unit_error* (bps-vs-%) fault inflates mean return by "
        "≈100× — the most dangerous silent fault in financial reporting pipelines."
    )

# ── Tab 4: Incident Log ───────────────────────────────────────────────────────
with tab_inc:
    st.subheader(f"Incident Log  ({len(inc_df):,} incidents)")

    # Filter controls
    col_f1, col_f2 = st.columns(2)
    sev_filter  = col_f1.multiselect(
        "Filter by Severity",
        options=inc_df["severity"].unique().tolist(),
        default=inc_df["severity"].unique().tolist(),
    )
    rule_filter = col_f2.multiselect(
        "Filter by Rule",
        options=inc_df["rule"].unique().tolist(),
        default=inc_df["rule"].unique().tolist(),
    )
    filtered = inc_df[
        inc_df["severity"].isin(sev_filter) & inc_df["rule"].isin(rule_filter)
    ]
    st.dataframe(filtered, use_container_width=True)

    # Timeline of incidents by date
    if "date" in inc_df.columns:
        daily_counts = (
            inc_df.groupby(["date", "rule"]).size().reset_index(name="count")
        )
        fig_inc = px.bar(
            daily_counts,
            x="date", y="count", color="rule",
            title="Incidents per Day by Rule",
            color_discrete_sequence=[
                COLORS["danger"], COLORS["warn"],
                COLORS["accent"], COLORS["accent2"], COLORS["muted"],
            ],
        )
        apply_plotly_theme(fig_inc)
        st.plotly_chart(fig_inc, use_container_width=True)

# ── Tab 5: Research Memo ──────────────────────────────────────────────────────
with tab_memo:
    memo_path = OUT / "RESEARCH_MEMO.md"
    if memo_path.exists():
        st.markdown(memo_path.read_text(encoding="utf-8"))
    else:
        st.info("Memo not found — run `python scripts/run_mvp.py` first.")
