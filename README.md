# SpendSense Policy Review

Policy Review is the Streamlit page for evaluating expense claims and recording review decisions. It uses a deterministic Python and pandas policy engine with SQLite persistence.

## Run locally

Use Python 3.12 from the project root.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m streamlit run app.py
```

Policy Review opens directly. Click **Load expense claims** if the database is empty. The supplied claims belong at `data/expense_claims.csv`. Keep that file and the generated `data/spendsense.sqlite3` local. The app binds to localhost and assumes one trusted local reviewer.

Search by claim ID, employee name or merchant. Filter by review status, department, category or policy output. The page opens on flagged claims. Use the **Policy output** filter to see compliant or uncategorised claims.

Select a flagged claim to see every reason, enter a comment and choose **Approve** or **Reject**. Flagged claims start as **Pending**. A later decision replaces the previous status, comment and UTC timestamp.

## Policy and integration

- Edit the spending limits in `data/expense_policy.csv`. The page re-evaluates claims on rerun. Amounts exactly at a limit pass.
- Category rules use the reviewer-confirmed `final_category` when present and the original category otherwise. Uncategorised claims still receive duplicate and high-value checks.
- Hotel limits use a supplied `nights` value or the single night count in the description, such as `Hotel stay Delhi - 1 night`. A missing, zero or ambiguous count produces a manual-review flag.
- Duplicates require the same employee ID, date, merchant and amount. Each later claim ID points back to the earliest matching ID, independent of CSV order. Merchant spelling and case are significant.
- Policy outputs include **Compliant**, **Over Limit**, **Duplicate**, **High Value**, **Multiple Violations** and **Uncategorised**. **Missing Hotel Nights** marks an incomplete nightly check. **Multiple Violations** requires two or more confirmed violations.
- `policy.evaluate_policy(df, policy_path=...)` returns `claim_id`, `flag` and `reason`, one row per violation or missing-night check. `policy.summarize_policy(df, flags)` returns the display outputs and confirmed violation counts for all claims. The Claims Explorer can reuse both.
- `db.py` provides `initialize`, `load_claims`, `get_claims`, `get_reviews` and `save_review`. The CSV loader inserts by claim ID and preserves existing claims and decisions on re-import.

## Run tests

```powershell
.\.venv\Scripts\python.exe -m pytest --basetemp .pytest_cache/test-run
```
