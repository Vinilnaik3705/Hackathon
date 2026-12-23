import pandas as pd

claims = pd.read_csv("data/expense_claims.csv")
policy = pd.read_csv("data/expense_policy.csv")

# 1. Summary totals and date range
print(f"Total claims: {len(claims)}")
print(f"Total amount_inr: ₹{claims['amount_inr'].sum():,.0f}")
print(f"Date range: {claims['claim_date'].min()} to {claims['claim_date'].max()}")

# 2. Empty/blank category rows
blank_cat = claims[claims["category"].fillna("").astype(str).str.strip() == ""]
print(f"\nBlank category count: {len(blank_cat)}")
print(f"Blank category claim_ids: {blank_cat['claim_id'].tolist()}")

# 3. Exact duplicates (same employee_id + claim_date + merchant + amount_inr, different claim_id)
dup_keys = ["employee_id", "claim_date", "merchant", "amount_inr"]
ordered = claims.sort_values("claim_id")
first_ids = ordered.groupby(dup_keys)["claim_id"].transform("first")
dups = ordered[ordered["claim_id"] != first_ids].copy()
dups["duplicate_of"] = first_ids[dups.index]
print(f"\nDuplicate count: {len(dups)}")
for _, row in dups.iterrows():
    print(f"  {row['claim_id']} is duplicate of {row['duplicate_of']} ({row['employee_id']}, {row['claim_date']}, {row['merchant']}, ₹{row['amount_inr']:,.0f})")

# 4. Policy rule checks (strict >) from expense_policy.csv
limits = policy.dropna(subset=["limit_inr"]).set_index("category")["limit_inr"].to_dict()
meals_limit = limits["Meals"]
local_limit = limits["Travel - Local"]
hotel_limit = limits["Hotel"]
finance_limit = limits["Any"]

meals_over = claims[(claims["category"] == "Meals") & (claims["amount_inr"] > meals_limit)]
local_over = claims[(claims["category"] == "Travel - Local") & (claims["amount_inr"] > local_limit)]

hotel = claims[claims["category"] == "Hotel"].copy()
nights = hotel["description"].str.extract(r"(\d+)\s*night", expand=False).astype(float).fillna(1.0)
hotel_over = hotel[(hotel["amount_inr"] / nights) > hotel_limit]

finance_over = claims[claims["amount_inr"] > finance_limit]

print("\nPolicy violations (strict >):")
print(f"  Meals > ₹{meals_limit:,.0f}: {len(meals_over)} -> {meals_over['claim_id'].tolist()}")
print(f"  Travel - Local > ₹{local_limit:,.0f}: {len(local_over)} -> {local_over['claim_id'].tolist()}")
print(f"  Hotel > ₹{hotel_limit:,.0f}/night: {len(hotel_over)} -> {hotel_over['claim_id'].tolist()}")
print(f"  Any > ₹{finance_limit:,.0f} (Finance review): {len(finance_over)} -> {finance_over['claim_id'].tolist()}")
