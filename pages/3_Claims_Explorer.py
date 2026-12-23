"""Claims Explorer: read-only search, filter and detail view of claims."""
import pandas as pd
import streamlit as st

from db import get_claims, get_reviews

# Policy rules live only in policy.py. Until it is merged, show claims without flags.
try:
    from policy import evaluate_policy
except ModuleNotFoundError as e:
    if e.name != "policy":
        raise
    evaluate_policy = None

# Column names from expense_claims.csv.
ID = "claim_id"
EMPLOYEE = "employee_name"
DEPARTMENT = "department"
MERCHANT = "merchant"
AMOUNT = "amount_inr"
CATEGORY = "category"
REQUIRED = [ID, EMPLOYEE, DEPARTMENT, MERCHANT, AMOUNT, CATEGORY]


def is_blank(series):
    return series.isna() | series.astype(str).str.strip().eq("")


def build_table(claims, reviews, flags):
    """Return one row per claim with its review status and flag count."""
    df = claims.copy()
    df[ID] = df[ID].astype(str)
    df[AMOUNT] = pd.to_numeric(df[AMOUNT], errors="coerce")

    # Prefer the final category, then the original one.
    shown = df[CATEGORY]
    if "final_category" in df.columns:
        shown = df["final_category"].mask(is_blank(df["final_category"]), shown)
    df["shown_category"] = shown.mask(is_blank(shown), "Uncategorised")
    df[DEPARTMENT] = df[DEPARTMENT].mask(is_blank(df[DEPARTMENT]), "Unknown")

    status = {}
    if not reviews.empty:
        status = dict(zip(reviews["claim_id"].astype(str), reviews["status"]))
    counts = {}
    if not flags.empty:
        counts = flags["claim_id"].astype(str).value_counts().to_dict()
    df["flag_count"] = df[ID].map(counts).fillna(0).astype(int)

    # Only flagged claims wait for review, so Pending matches the Policy Review page.
    default = df["flag_count"].gt(0).map({True: "Pending", False: "No review needed"})
    df["status"] = df[ID].map(status).fillna(default)
    return df


def apply_filters(df, search, departments, categories, statuses, flagged_only):
    text = search.strip()
    if text:
        # regex=False so characters such as ( or * are treated as plain text.
        in_name = df[EMPLOYEE].astype(str).str.contains(text, case=False, regex=False)
        in_merchant = df[MERCHANT].astype(str).str.contains(text, case=False, regex=False)
        df = df[in_name | in_merchant]
    if departments:
        df = df[df[DEPARTMENT].isin(departments)]
    if categories:
        df = df[df["shown_category"].isin(categories)]
    if statuses:
        df = df[df["status"].isin(statuses)]
    if flagged_only:
        df = df[df["flag_count"] > 0]
    return df.reset_index(drop=True)


def show_detail(claim_id, claims, table, reviews, flags):
    st.subheader(f"Claim {claim_id}")
    summary = table[table[ID] == claim_id].iloc[0]
    record = claims[claims[ID].astype(str) == claim_id].iloc[0]

    left, right = st.columns(2)
    with left:
        st.markdown("**All fields**")
        values = ["Not set" if pd.isna(v) or str(v).strip() == "" else str(v) for v in record]
        st.table(pd.DataFrame({"Value": values}, index=record.index))

    with right:
        st.markdown("**Policy flags**")
        mine = flags
        if not flags.empty:
            mine = flags[flags["claim_id"].astype(str) == claim_id]
        if mine.empty:
            st.success("No flags")
        for _, row in mine.iterrows():
            # Escape $ so Streamlit does not render it as a formula.
            label = str(row["flag"]).replace("_", " ").capitalize()
            st.warning(f"{label}: {row['reason']}".replace("$", "\\$"))

        st.markdown("**Review**")
        st.text(f"Status: {summary['status']}")
        comment = None
        if not reviews.empty:
            match = reviews[reviews["claim_id"].astype(str) == claim_id]
            if not match.empty:
                comment = match.iloc[0].get("comment")
        has_comment = pd.notna(comment) and str(comment).strip()
        st.text(f"Comment: {comment if has_comment else 'No comment'}")


st.set_page_config(page_title="Claims Explorer | SpendSense", layout="wide")
st.title("Claims Explorer")

claims = get_claims()
if claims is None or claims.empty:
    st.info("No claims yet. Upload a claims file first.")
    st.stop()

missing = [c for c in REQUIRED if c not in claims.columns]
if missing:
    st.error(f"Missing columns: {missing}. Found: {list(claims.columns)}")
    st.stop()

reviews = get_reviews()
flags = pd.DataFrame(columns=["claim_id", "flag", "reason"])
if evaluate_policy is None:
    st.warning("policy.py is not available yet, so policy flags are not shown.")
else:
    try:
        flags = evaluate_policy(claims)
    except (OSError, ValueError) as e:
        st.error(f"Could not check policy rules: {e}")
table = build_table(claims, reviews, flags)

search = st.text_input("Search employee or merchant")
c1, c2, c3, c4 = st.columns(4)
departments = c1.multiselect("Department", sorted(table[DEPARTMENT].unique()))
categories = c2.multiselect("Category", sorted(table["shown_category"].unique()))
statuses = c3.multiselect("Status", sorted(table["status"].unique()))
flagged_only = c4.checkbox("Flagged only")

view = apply_filters(table, search, departments, categories, statuses, flagged_only)
st.caption(f"Showing {len(view)} of {len(table)} claims. Click a column header to sort.")

if view.empty:
    st.info("No claims match your search or filters.")
    st.stop()

columns = [ID, EMPLOYEE, DEPARTMENT, MERCHANT, "shown_category", AMOUNT, "status", "flag_count"]
# The key changes with the filters, so an old selection cannot point to a different claim.
table_key = f"claims_{search}_{departments}_{categories}_{statuses}_{flagged_only}"
event = st.dataframe(
    view[columns],
    hide_index=True,
    on_select="rerun",
    selection_mode="single-row",
    key=table_key,
    column_config={
        "shown_category": "category",
        "flag_count": "flags",
        AMOUNT: st.column_config.NumberColumn("amount (₹)", format="%.2f"),
    },
)

selected = event.selection.rows
if selected:
    show_detail(view.iloc[selected[0]][ID], claims, table, reviews, flags)
else:
    st.info("Tick the box at the left of a row to see its details.")
