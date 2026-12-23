import sqlite3

import pandas as pd
import streamlit as st

from db import CLAIMS_CSV, COMMENT_LIMIT, STATUSES, get_claims, get_reviews, initialize
from db import load_claims, save_review
from policy import claim_categories, evaluate_policy


def filter_claims(claims, search, status, department, category):
    if search:
        searchable = claims[["claim_id", "employee_name", "merchant"]].fillna("")
        matches = searchable.apply(
            lambda column: column.str.contains(search, case=False, regex=False)
        )
        claims = claims.loc[matches.any(axis=1)]
    if status != "All statuses":
        claims = claims[claims["status"].eq(status)]
    if department != "All departments":
        claims = claims[claims["department"].eq(department)]
    if category != "All categories":
        claims = claims[claims["review_category"].eq(category)]
    return claims.sort_values(["claim_date", "claim_id"], ascending=[False, True])


def show_claim(claim, reasons):
    st.subheader(f"Claim {claim.claim_id}")
    details = {
        "Employee": claim.employee_name or claim.employee_id,
        "Department": claim.department or "Unspecified",
        "Date": claim.claim_date,
        "Merchant": claim.merchant,
        "Category": claim.review_category,
        "Amount": f"₹{claim.amount_inr:,.2f}",
        "Payment mode": claim.payment_mode or "Unspecified",
        "Description": claim.description or "Unspecified",
        "Status": claim.status,
    }
    st.dataframe(pd.DataFrame(details.items(), columns=["Field", "Value"]), hide_index=True)
    st.markdown("**Policy violations**")
    for reason in reasons:
        st.text(f"• {reason}")
    if pd.notna(claim.reviewed_at):
        st.caption(f"Last reviewed {claim.reviewed_at}")

    with st.form(f"review_{claim.claim_id}"):
        comment = st.text_area(
            "Reviewer comment (required)", value=claim.comment, max_chars=COMMENT_LIMIT
        )
        approve, reject = st.columns(2)
        approved = approve.form_submit_button("Approve", type="primary")
        rejected = reject.form_submit_button("Reject")
        if approved or rejected:
            decision = "Approved" if approved else "Rejected"
            try:
                save_review(claim.claim_id, decision, comment)
            except ValueError as exc:
                st.error(str(exc))
            except sqlite3.Error:
                st.error("The decision could not be saved. Try again.")
            else:
                st.session_state["policy_review_notice"] = f"Claim {claim.claim_id} marked {decision.lower()}."
                st.rerun()


def main():
    st.set_page_config(page_title="Policy Review | SpendSense", layout="wide")
    st.title("Policy Review")

    try:
        initialize()
        claims = get_claims()
        if claims.empty:
            if not CLAIMS_CSV.is_file():
                st.info("Place expense_claims.csv in the data folder to load claims.")
                return
            if not st.button("Load expense claims", type="primary"):
                st.info("Load the supplied CSV to start reviewing claims.")
                return
            load_claims()
            claims = get_claims()
        flags = evaluate_policy(claims)
        reviews = get_reviews()
    except (OSError, ValueError) as exc:
        st.error(f"Could not load policy review data. {exc}")
        return
    except sqlite3.Error:
        st.error("The review database could not be opened. Check that the data folder is writable.")
        return

    notice = st.session_state.pop("policy_review_notice", None)
    if notice:
        st.success(notice)

    grouped = flags.groupby("claim_id", sort=False)["reason"].agg(list)
    flagged = claims[claims["claim_id"].isin(grouped.index)].merge(reviews, on="claim_id", how="left")
    flagged["status"] = flagged["status"].fillna("Pending")
    flagged["comment"] = flagged["comment"].fillna("")
    flagged["review_category"] = claim_categories(flagged).replace("", "Uncategorised")
    flagged["flag_count"] = flagged["claim_id"].map(grouped.map(len))

    for column, status in zip(st.columns(3), STATUSES):
        column.metric(status, int(flagged["status"].eq(status).sum()))
    if flagged.empty:
        st.info("No expense claims have policy violations.")
        return

    search = st.text_input("Search claim ID, employee name or merchant").strip()
    first, second, third = st.columns(3)
    status = first.selectbox("Status", ("All statuses", *STATUSES))
    departments = sorted(flagged["department"].dropna().unique())
    department = second.selectbox("Department", ["All departments", *departments])
    categories = sorted(flagged["review_category"].unique())
    category = third.selectbox("Category", ["All categories", *categories])
    visible = filter_claims(flagged, search, status, department, category)
    if visible.empty:
        st.info("No flagged claims match your search and filters.")
        return

    st.dataframe(
        visible[["claim_id", "employee_name", "merchant", "review_category", "amount_inr", "status", "flag_count"]],
        column_config={
            "claim_id": "Claim ID",
            "employee_name": "Employee",
            "merchant": "Merchant",
            "review_category": "Category",
            "amount_inr": st.column_config.NumberColumn("Amount (INR)", format="₹ %.2f"),
            "status": "Status",
            "flag_count": "Violations",
        },
        hide_index=True,
    )
    selected = st.selectbox("Claim to review", visible["claim_id"])
    claim = next(visible.loc[visible["claim_id"].eq(selected)].itertuples(index=False))
    show_claim(claim, grouped.loc[selected])


main()
