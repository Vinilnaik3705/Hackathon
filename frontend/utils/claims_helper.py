from __future__ import annotations

import pandas as pd


def resolve_category_series(df: pd.DataFrame) -> pd.Series:
    if df.empty:
        return pd.Series(dtype="str")

    base = df.get("category", pd.Series("", index=df.index))
    if "final_category" in df.columns:
        final = df["final_category"].fillna("").astype(str).str.strip()
        base_clean = base.fillna("").astype(str).str.strip()
        resolved = final.where(final != "", base_clean)
    else:
        resolved = base.fillna("").astype(str).str.strip()

    return resolved.replace("", "Uncategorised")


def prepare_claims_df(df: pd.DataFrame) -> pd.DataFrame:
    if df is None or df.empty:
        return pd.DataFrame()

    out = df.copy()
    out["amount_inr"] = pd.to_numeric(out.get("amount_inr", 0), errors="coerce").fillna(0.0)
    parsed_dates = pd.to_datetime(out.get("claim_date"), errors="coerce")
    out["month"] = parsed_dates.dt.strftime("%Y-%m").fillna("Unknown")
    out["department"] = (
        out.get("department", "Unknown")
        .fillna("Unknown")
        .astype(str)
        .str.strip()
        .replace("", "Unknown")
    )
    out["effective_category"] = resolve_category_series(out)
    return out


def apply_dashboard_filters(
    df: pd.DataFrame,
    departments: list[str] | None,
    month: str = "All",
) -> pd.DataFrame:
    prepared = prepare_claims_df(df)
    if prepared.empty:
        return prepared

    if departments is not None:
        if len(departments) == 0:
            return prepared.iloc[0:0].copy()
        prepared = prepared[prepared["department"].isin(departments)]

    if month and month != "All":
        prepared = prepared[prepared["month"] == month]

    return prepared.copy()


def compute_dashboard_metrics(filtered_df: pd.DataFrame) -> dict[str, float | int | str]:
    if filtered_df.empty:
        return {
            "total_spend": 0.0,
            "claim_count": 0,
            "avg_spend": 0.0,
            "top_category": "—",
        }

    total_spend = float(filtered_df["amount_inr"].sum())
    claim_count = int(len(filtered_df))
    avg_spend = float(total_spend / claim_count) if claim_count else 0.0
    top_cat = (
        filtered_df.groupby("effective_category")["amount_inr"]
        .sum()
        .sort_values(ascending=False)
        .index[0]
    )
    return {
        "total_spend": total_spend,
        "claim_count": claim_count,
        "avg_spend": avg_spend,
        "top_category": str(top_cat),
    }


def build_top_employees(filtered_df: pd.DataFrame, top_n: int = 5) -> pd.DataFrame:
    if filtered_df.empty:
        return pd.DataFrame(
            columns=["employee_id", "employee_name", "department", "claims", "total_inr"]
        )

    group_cols = [c for c in ["employee_id", "employee_name", "department"] if c in filtered_df.columns]
    return (
        filtered_df.groupby(group_cols, as_index=False)
        .agg(claims=("amount_inr", "count"), total_inr=("amount_inr", "sum"))
        .sort_values("total_inr", ascending=False)
        .head(top_n)
    )
