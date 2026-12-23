"""Deterministic rules shared by Policy Review and Claims Explorer."""

from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path
import re

import pandas as pd


DATA_DIR = Path(__file__).resolve().parent / "data"
POLICY_CSV = DATA_DIR / "expense_policy.csv"
FLAGS = ["claim_id", "flag", "reason"]
DUPLICATE_FIELDS = ["employee_id", "claim_date", "merchant", "amount_inr"]
REQUIRED_FIELDS = ["claim_id", *DUPLICATE_FIELDS, "category"]
PER_CLAIM = "Max per claim"
PER_NIGHT = "Max per night"
FINANCE = "Claims above this amount need Finance review"
DUPLICATE = "Duplicate = same employee_id + claim_date + merchant + amount_inr"
VIOLATION_LABELS = {
    "category_limit": "Over Limit",
    "nightly_limit": "Over Limit",
    "duplicate": "Duplicate",
    "finance_review": "High Value",
}
POLICY_OUTPUTS = (
    "Compliant", "Over Limit", "Duplicate", "High Value", "Multiple Violations",
    "Uncategorised", "Missing Hotel Nights",
)


def read_csv(path):
    return pd.read_csv(path, dtype=str, keep_default_na=False, encoding="utf-8-sig")


def parse_amount(value):
    try:
        amount = Decimal(str(value))
        if amount.is_finite() and 0 <= amount <= Decimal("999999999999.99"):
            rounded = amount.quantize(Decimal("0.01"))
            if rounded == amount:
                return rounded
    except InvalidOperation:
        pass
    raise ValueError("Amount must be a nonnegative INR value with up to two decimal places.")


def prepare_claims(claims):
    missing = set(REQUIRED_FIELDS) - set(claims.columns)
    if missing:
        raise ValueError(f"Missing claim columns: {', '.join(sorted(missing))}.")

    result = claims.copy()
    for field in ("claim_id", "employee_id", "merchant", "claim_date"):
        values = result[field].fillna("").astype(str)
        if values.str.strip().eq("").any():
            raise ValueError(f"Claims must have a value for {field}.")
        result[field] = values
    if result["claim_id"].duplicated().any():
        raise ValueError("Claim IDs must be unique within the source data.")

    for row in result[["claim_id", "claim_date"]].itertuples(index=False):
        try:
            valid_date = date.fromisoformat(row.claim_date).isoformat() == row.claim_date
        except ValueError:
            valid_date = False
        if not valid_date:
            raise ValueError(f"Claim {row.claim_id} must have a valid YYYY-MM-DD date.")

    amounts = []
    for row in result[["claim_id", "amount_inr"]].itertuples(index=False):
        try:
            amounts.append(parse_amount(row.amount_inr))
        except ValueError as exc:
            raise ValueError(f"Claim {row.claim_id}: {exc}") from exc
    result["amount_inr"] = amounts
    return result


def claim_categories(claims):
    original = claims["category"].fillna("").astype(str).str.strip()
    if "final_category" not in claims:
        return original
    final = claims["final_category"].fillna("").astype(str).str.strip()
    return final.where(final.ne(""), original)


def load_policy(path=POLICY_CSV):
    policy = read_csv(path)
    columns = ["category", "rule", "limit_inr"]
    if not set(columns).issubset(policy.columns):
        raise ValueError("Policy CSV must contain category, rule and limit_inr.")
    policy = policy[columns].apply(lambda column: column.str.strip())
    if policy.duplicated(["category", "rule"]).any():
        raise ValueError("Policy CSV contains a repeated category and rule.")

    limits = {}
    for category, rule, limit in policy.itertuples(index=False, name=None):
        if rule in (PER_CLAIM, PER_NIGHT) and category and category != "Any":
            limits[category, rule] = parse_amount(limit)
        elif (category, rule) == ("Any", FINANCE):
            limits[category, rule] = parse_amount(limit)
        elif (category, rule) == ("Any", DUPLICATE) and not limit:
            limits[category, rule] = None
        else:
            raise ValueError(f"Invalid policy row for {category!r}: {rule!r}.")
    if not {("Any", FINANCE), ("Any", DUPLICATE)}.issubset(limits):
        raise ValueError("Policy CSV must contain the Finance and duplicate rules.")
    return limits


def hotel_nights(value, description):
    if pd.notna(value) and str(value).strip():
        match = re.fullmatch(r"(\d{1,6})(?:\.0+)?", str(value).strip())
        return int(match.group(1)) if match else 0
    if pd.isna(description):
        return 0
    matches = re.findall(
        r"(?<![\w./+-])(\d{1,6})(?:\s*(?:[-–]|to)\s*(\d{1,6}))?\s+nights?\b",
        str(description),
        re.I,
    )
    return int(matches[0][0]) if len(matches) == 1 and not matches[0][1] else 0


def claim_id_order(claim_id):
    parts = tuple(
        (0, int(part)) if part.isascii() and part.isdigit() else (1, part)
        for part in re.split(r"([0-9]{1,18})", claim_id)
    )
    return parts, claim_id


def duplicate_flags(claims):
    ordered = claims.sort_values("claim_id", key=lambda ids: ids.map(claim_id_order))
    originals = ordered.groupby(DUPLICATE_FIELDS, sort=False)["claim_id"].transform("first")
    return [
        (claim_id, "duplicate", f"Duplicate of claim {original}")
        for claim_id, original in zip(ordered["claim_id"], originals)
        if claim_id != original
    ]


def category_limit_flags(claims, category, cap):
    reason = f"{category} exceeds ₹{cap:,.2f} per claim."
    over_limit = claims.loc[claims["amount_inr"].gt(cap), "claim_id"]
    return [(claim_id, "category_limit", reason) for claim_id in over_limit]


def nightly_limit_flags(claims, category, cap):
    flags = []
    for claim in claims.itertuples(index=False):
        nights = hotel_nights(getattr(claim, "nights", None), getattr(claim, "description", None))
        if not nights:
            reason = f"{category} needs a valid night count."
            flags.append((claim.claim_id, "missing_nights", reason))
        elif claim.amount_inr > cap * nights:
            reason = f"{category} exceeds ₹{cap:,.2f} per night over {nights} night(s)."
            flags.append((claim.claim_id, "nightly_limit", reason))
    return flags


def finance_flags(claims, cap):
    reason = f"Amount exceeds ₹{cap:,.2f} and needs Finance review."
    over_limit = claims.loc[claims["amount_inr"].gt(cap), "claim_id"]
    return [(claim_id, "finance_review", reason) for claim_id in over_limit]


def evaluate_policy(claims, policy_path=POLICY_CSV):
    """Return one row per violation or missing-night check."""
    claims = prepare_claims(claims)
    categories = claim_categories(claims)
    limits = load_policy(policy_path)
    flags = []

    for (category, rule), cap in limits.items():
        if rule == PER_CLAIM:
            flags.extend(category_limit_flags(claims.loc[categories.eq(category)], category, cap))
        elif rule == PER_NIGHT:
            flags.extend(nightly_limit_flags(claims.loc[categories.eq(category)], category, cap))
    flags.extend(finance_flags(claims, limits["Any", FINANCE]))
    flags.extend(duplicate_flags(claims))
    return pd.DataFrame(flags, columns=FLAGS)


def summarize_policy(claims, flags):
    """Return the policy outputs for each claim without duplicating rule checks."""
    by_claim = flags.groupby("claim_id", sort=False)["flag"].agg(list)
    rows = []
    for claim_id, category in zip(claims["claim_id"].astype(str), claim_categories(claims)):
        checks = by_claim.get(claim_id, [])
        violations = [VIOLATION_LABELS[flag] for flag in checks if flag in VIOLATION_LABELS]
        labels = list(dict.fromkeys(violations))
        if len(violations) > 1:
            labels.append("Multiple Violations")
        if not category:
            labels.append("Uncategorised")
        if "missing_nights" in checks:
            labels.append("Missing Hotel Nights")
        rows.append((claim_id, labels or ["Compliant"], len(violations), bool(checks)))
    return pd.DataFrame(rows, columns=["claim_id", "policy_outputs", "flag_count", "requires_review"])
