from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd
import plotly.express as px
import streamlit as st

ROOT_DIR = Path(__file__).resolve().parents[2]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import db  # noqa: E402
from frontend.utils.claims_helper import (  # noqa: E402
    apply_dashboard_filters,
    build_top_employees,
    compute_dashboard_metrics,
    prepare_claims_df,
)

CARD_CSS = """
<style>
div[data-testid="stMetric"] {
    background-color: #111827;
    border: 1px solid #1F2937;
    border-radius: 12px;
    padding: 16px 18px;
}
div[data-testid="stMetricLabel"] {
    color: #94A3B8;
    font-size: 0.85rem;
}
div[data-testid="stMetricValue"] {
    color: #F8FAFC;
    font-size: 1.65rem;
    font-weight: 700;
}
</style>
"""


def _load_claims_safe() -> tuple[pd.DataFrame, str]:
    try:
        db.init_db()
        df = db.load_claims()
        if df is not None and not df.empty:
            return df, "SQLite (db.load_claims)"
    except Exception:
        pass

    csv_path = ROOT_DIR / "data" / "expense_claims.csv"
    if csv_path.exists():
        return pd.read_csv(csv_path), "Local CSV (data/expense_claims.csv)"
    return pd.DataFrame(), "No data loaded"


def _style_chart(fig):
    fig.update_layout(
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        font=dict(color="#E2E8F0"),
        margin=dict(l=10, r=10, t=35, b=10),
        xaxis=dict(showgrid=False, title=None),
        yaxis=dict(gridcolor="#1E293B", title=None),
    )
    return fig


def main() -> None:
    st.markdown(CARD_CSS, unsafe_allow_html=True)
    st.title("Spend Dashboard")

    raw_df, source_label = _load_claims_safe()
    st.caption(f"Live Analytics • Data source: {source_label}")

    prepared = prepare_claims_df(raw_df)
    if prepared.empty:
        st.info("No expense claims loaded yet. Upload data on **1_Upload_Overview** first.")
        return

    all_depts = sorted(prepared["department"].unique().tolist())
    months = ["All"] + sorted([m for m in prepared["month"].unique().tolist() if m != "Unknown"])

    st.sidebar.header("Dashboard Filters")
    selected_depts = st.sidebar.multiselect("Departments", options=all_depts, default=all_depts)
    selected_month = st.sidebar.selectbox("Month", options=months, index=0)

    filtered = apply_dashboard_filters(prepared, selected_depts, selected_month)
    if filtered.empty:
        st.warning("No claims match the selected filters. Adjust the department or month filter.")
        return

    metrics = compute_dashboard_metrics(filtered)
    k1, k2, k3, k4 = st.columns(4)
    k1.metric("Total Spend", f"₹{metrics['total_spend']:,.0f}")
    k2.metric("Total Claims", f"{metrics['claim_count']:,}")
    k3.metric("Average Claim", f"₹{metrics['avg_spend']:,.0f}")
    k4.metric("Top Category", metrics["top_category"])

    st.divider()

    by_cat = (
        filtered.groupby("effective_category", as_index=False)["amount_inr"]
        .sum()
        .sort_values("amount_inr", ascending=True)
    )
    by_dept = (
        filtered.groupby("department", as_index=False)["amount_inr"]
        .sum()
        .sort_values("amount_inr", ascending=False)
    )
    by_month = (
        filtered.groupby("month", as_index=False)["amount_inr"]
        .sum()
        .sort_values("month")
    )

    col_left, col_right = st.columns(2)
    with col_left:
        st.subheader("Spend by Category")
        fig_cat = px.bar(
            by_cat,
            x="amount_inr",
            y="effective_category",
            orientation="h",
            text_auto=",.0f",
            color_discrete_sequence=["#38BDF8"],
        )
        fig_cat.update_traces(hovertemplate="%{y}<br>₹%{x:,.0f}<extra></extra>")
        st.plotly_chart(_style_chart(fig_cat), use_container_width=True)

    with col_right:
        st.subheader("Spend by Department")
        fig_dept = px.bar(
            by_dept,
            x="department",
            y="amount_inr",
            text_auto=",.0f",
            color_discrete_sequence=["#818CF8"],
        )
        fig_dept.update_traces(hovertemplate="%{x}<br>₹%{y:,.0f}<extra></extra>")
        st.plotly_chart(_style_chart(fig_dept), use_container_width=True)

    col_trend, col_top = st.columns([1.2, 1])
    with col_trend:
        st.subheader("Monthly Spend Trend")
        fig_month = px.area(
            by_month,
            x="month",
            y="amount_inr",
            markers=True,
            color_discrete_sequence=["#34D399"],
        )
        fig_month.update_traces(hovertemplate="%{x}<br>₹%{y:,.0f}<extra></extra>")
        fig_month.update_xaxes(type="category")
        st.plotly_chart(_style_chart(fig_month), use_container_width=True)

    with col_top:
        st.subheader("Top 5 Employees by Spend")
        top_df = build_top_employees(filtered, top_n=5).copy()
        top_df.insert(0, "Rank", range(1, len(top_df) + 1))
        top_df = top_df.rename(
            columns={
                "employee_id": "ID",
                "employee_name": "Employee",
                "department": "Department",
                "claims": "Claims",
                "total_inr": "Total Spend (₹)",
            }
        )
        top_df["Total Spend (₹)"] = top_df["Total Spend (₹)"].map(lambda v: f"₹{v:,.0f}")
        st.dataframe(top_df, use_container_width=True, hide_index=True)


if __name__ == "__main__":
    main()