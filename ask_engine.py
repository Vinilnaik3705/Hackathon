import json
import re
import pandas as pd

ALLOWED_METRICS = {"sum", "count", "avg"}
ALLOWED_GROUP_BY = {
    "department",
    "category",
    "month",
    "employee_name",
    "payment_mode",
}
ALLOWED_SORT = {"asc", "desc"}


def extract_json(raw_text: str) -> dict:
    """Strip markdown code fences if present and parse JSON."""
    cleaned = raw_text.strip()
    cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s*```$", "", cleaned)
    return json.loads(cleaned)


def validate_plan(plan: dict, valid_values: dict) -> tuple[bool, str]:
    """Validate LLM query plan against strict allow-lists."""
    if not isinstance(plan, dict):
        return False, "Query plan must be a JSON object."

    if plan.get("in_scope") is False:
        return False, "Out of scope: I can only answer questions about the expense claims data."

    metric = plan.get("metric")
    if metric not in ALLOWED_METRICS:
        return False, f"Unsupported metric: {metric}"

    group_by = plan.get("group_by")
    if group_by is not None and group_by not in ALLOWED_GROUP_BY:
        return False, f"Unsupported group_by field: {group_by}"

    sort_order = plan.get("sort_order", "desc")
    if sort_order not in ALLOWED_SORT:
        return False, f"Unsupported sort_order: {sort_order}"

    top_n = plan.get("top_n")
    if top_n is not None and (not isinstance(top_n, int) or top_n < 1 or top_n > 50):
        return False, "top_n must be an integer between 1 and 50."

    filters = plan.get("filters") or {}
    if not isinstance(filters, dict):
        return False, "filters must be an object."

    # Validate filter values dynamically against actual CSV values
    for key in ["department", "category", "month", "payment_mode"]:
        val = filters.get(key)
        if val is not None and val not in valid_values.get(key, set()):
            return False, f"Unknown {key} filter: '{val}'"

    return True, "ok"


def prepare_df(df: pd.DataFrame) -> pd.DataFrame:
    """Ensure month and category columns match dashboard conventions."""
    work = df.copy()
    if "final_category" in work.columns:
        work["category"] = work["final_category"].fillna("Uncategorised")
    else:
        work["category"] = work["category"].fillna("Uncategorised")
    work["month"] = pd.to_datetime(work["claim_date"]).dt.strftime("%Y-%m")
    return work


def get_valid_values(df: pd.DataFrame) -> dict:
    """Extract allowed filter values directly from the loaded DataFrame."""
    work = prepare_df(df)
    return {
        "department": set(work["department"].dropna().unique()),
        "category": set(work["category"].dropna().unique()),
        "month": set(work["month"].dropna().unique()),
        "payment_mode": set(work["payment_mode"].dropna().unique()),
    }


def execute_plan(df: pd.DataFrame, plan: dict) -> pd.DataFrame | float | int:
    """Execute a validated query plan using pandas (no LLM math)."""
    work = prepare_df(df)
    filters = plan.get("filters") or {}

    # Apply filters
    if filters.get("department"):
        work = work[work["department"] == filters["department"]]
    if filters.get("category"):
        work = work[work["category"] == filters["category"]]
    if filters.get("month"):
        work = work[work["month"] == filters["month"]]
    if filters.get("payment_mode"):
        work = work[work["payment_mode"] == filters["payment_mode"]]

    if work.empty:
        return pd.DataFrame()

    metric = plan["metric"]
    group_by = plan.get("group_by")
    sort_order = plan.get("sort_order", "desc")
    top_n = plan.get("top_n")

    if group_by is None:
        if metric == "sum":
            return round(float(work["amount_inr"].sum()), 2)
        if metric == "count":
            return int(len(work))
        return round(float(work["amount_inr"].mean()), 2)

    if metric == "sum":
        result = work.groupby(group_by, as_index=False)["amount_inr"].sum()
        result.rename(columns={"amount_inr": "total_inr"}, inplace=True)
        col = "total_inr"
    elif metric == "count":
        result = work.groupby(group_by, as_index=False)["claim_id"].count()
        result.rename(columns={"claim_id": "claim_count"}, inplace=True)
        col = "claim_count"
    else:
        result = work.groupby(group_by, as_index=False)["amount_inr"].mean()
        result.rename(columns={"amount_inr": "avg_inr"}, inplace=True)
        result[col] = result[col].round(2) if False else result["amount_inr"].round(2) if "amount_inr" in result.columns else result["avg_inr"].round(2)
        col = "avg_inr"

    result = result.sort_values(by=col, ascending=(sort_order == "asc"))
    if top_n is not None:
        result = result.head(top_n)

    return result.reset_index(drop=True)