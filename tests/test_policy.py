from pathlib import Path

import pandas as pd
import pytest

from policy import POLICY_CSV, evaluate_policy, summarize_policy


def make_claim(**overrides):
    return {
        "claim_id": "CLM-1",
        "employee_id": "E1",
        "claim_date": "2026-10-01",
        "merchant": "Example Merchant",
        "category": "Meals",
        "description": "",
        "amount_inr": "100",
        **overrides,
    }


@pytest.mark.parametrize(
    ("category", "description", "limit", "over", "flag"),
    [
        ("Meals", "", "1500", "1500.01", "category_limit"),
        ("Travel - Local", "", "3000", "3000.01", "category_limit"),
        ("Hotel", "Mumbai stay - 1 night", "6000", "6000.01", "nightly_limit"),
        ("Hotel", "Delhi stay - 2 nights", "12000", "12000.01", "nightly_limit"),
        ("", "", "25000", "25000.01", "finance_review"),
    ],
)
def test_limits_use_strict_greater_than(category, description, limit, over, flag):
    claim = make_claim(category=category, description=description, amount_inr=limit)
    assert evaluate_policy(pd.DataFrame([claim])).empty
    claim["amount_inr"] = over
    assert evaluate_policy(pd.DataFrame([claim]))["flag"].tolist() == [flag]


def test_duplicates_use_all_four_fields_and_later_id():
    original = make_claim(claim_id="CLM-2", amount_inr="1600.00")
    duplicate = {**original, "claim_id": "CLM-10", "amount_inr": "1600"}
    near_matches = [
        {**original, "claim_id": "CLM-11", "employee_id": "E2"},
        {**original, "claim_id": "CLM-12", "claim_date": "2026-10-02"},
        {**original, "claim_id": "CLM-13", "merchant": "example merchant"},
        {**original, "claim_id": "CLM-14", "amount_inr": "1600.01"},
    ]
    flags = evaluate_policy(pd.DataFrame([duplicate, *near_matches, original]))
    assert flags.loc[flags["flag"].eq("duplicate"), ["claim_id", "reason"]].values.tolist() == [
        ["CLM-10", "Duplicate of claim CLM-2"],
    ]
    assert set(flags.loc[flags["claim_id"].eq("CLM-10"), "flag"]) == {
        "category_limit", "duplicate"
    }


def test_final_category_takes_priority_and_suggestions_do_not_apply():
    unresolved = make_claim(category="", ai_category="Meals", amount_inr="1600")
    resolved = {**unresolved, "final_category": "Meals"}
    recategorised = make_claim(category="Meals", final_category="Travel - Local", amount_inr="1600")
    assert evaluate_policy(pd.DataFrame([unresolved])).empty
    assert evaluate_policy(pd.DataFrame([resolved]))["flag"].tolist() == ["category_limit"]
    assert evaluate_policy(pd.DataFrame([recategorised])).empty


def test_policy_outputs_keep_incomplete_checks_separate_from_violations():
    claims = pd.DataFrame([
        make_claim(claim_id="CLM-1"),
        make_claim(claim_id="CLM-2", category="", amount_inr="26000"),
        make_claim(claim_id="CLM-3", category="Meals", amount_inr="26000"),
        make_claim(claim_id="CLM-4", category="Hotel", merchant="Hotel", amount_inr="26000"),
        make_claim(claim_id="CLM-5", category="", amount_inr="200"),
    ])
    summary = summarize_policy(claims, evaluate_policy(claims)).set_index("claim_id")
    assert summary.at["CLM-1", "policy_outputs"] == ["Compliant"]
    assert summary.at["CLM-2", "policy_outputs"] == ["High Value", "Uncategorised"]
    assert summary.at["CLM-3", "policy_outputs"] == [
        "Over Limit", "High Value", "Duplicate", "Multiple Violations"
    ]
    assert summary.at["CLM-4", "policy_outputs"] == ["High Value", "Missing Hotel Nights"]
    assert summary.at["CLM-5", "policy_outputs"] == ["Uncategorised"]
    assert summary["flag_count"].tolist() == [0, 1, 3, 1, 0]
    assert summary["requires_review"].tolist() == [False, True, True, True, False]


@pytest.mark.parametrize("description", ["Hotel stay", "0 nights", "1 night or 2 nights", "1 to 2 nights"])
def test_unverified_hotel_nights_get_manual_review(description):
    claim = make_claim(category="Hotel", description=description, amount_inr="6300")
    assert evaluate_policy(pd.DataFrame([claim]))["flag"].tolist() == ["missing_nights"]
    claim["nights"] = 2
    assert evaluate_policy(pd.DataFrame([claim])).empty


def test_policy_limit_changes_take_effect(tmp_path: Path):
    policy = tmp_path / "policy.csv"
    policy.write_text(POLICY_CSV.read_text(encoding="utf-8").replace("1500", "1700"), encoding="utf-8")
    claims = pd.DataFrame([make_claim(amount_inr="1600")])
    assert len(evaluate_policy(claims)) == 1
    assert evaluate_policy(claims, policy).empty


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("claim_date", "2026-02-30"),
        ("merchant", " "),
        ("amount_inr", "-1"),
        ("amount_inr", "NaN"),
        ("amount_inr", "10.123"),
    ],
)
def test_invalid_expense_details_are_rejected(field, value):
    with pytest.raises(ValueError):
        evaluate_policy(pd.DataFrame([make_claim(**{field: value})]))
