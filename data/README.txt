P1 SpendSense - data pack
=========================
expense_claims.csv  : 156 expense claims, Sep-Nov 2026, 20 employees, 5 departments.
                      Dates are YYYY-MM-DD. Amounts are whole numbers in INR. No cleaning of formats needed.
expense_policy.csv  : the policy limits your app must check.

Things to handle (deliberate, small):
- 8 claims have an empty 'category' -> your AI auto-categorise feature should fill these.
- 4 claims are duplicates of another claim (same employee, date, merchant, amount; different claim_id).
- Some claims break the policy limits; 2 claims are above Rs 25,000.
