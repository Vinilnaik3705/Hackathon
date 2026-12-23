"""SpendSense — Streamlit multipage application shell."""

import streamlit as st

from db import init_db

st.set_page_config(
    page_title="SpendSense — Expense Intelligence",
    page_icon="💳",
    layout="wide",
)

# Ensure the SQLite database and tables exist on startup.
init_db()

st.title("SpendSense")
st.caption("Smart expense claim tracking, policy checks, and finance review.")

st.markdown(
    """
    Welcome to **SpendSense**. Use the sidebar navigation to move between modules.

    Start on **Upload & Overview** to import `expense_claims.csv` (and optionally
    `expense_policy.csv`) or load the built-in sample dataset.
    """
)

st.page_link(
    "pages/1_Upload.py",
    label="Open Upload & Overview",
    icon="📤",
)

st.page_link("pages/4_Policy_Review.py", label="Open Policy Review")
