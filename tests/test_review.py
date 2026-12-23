from datetime import datetime, timezone
from functools import partial
from pathlib import Path

import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

import db


@pytest.fixture
def workspace(tmp_path):
    path = tmp_path / "claims.csv"
    rows = [
        {
            "claim_id": "CLM-1", "employee_id": "E1", "employee_name": "Example Reviewer",
            "department": "Sales", "claim_date": "2026-10-01", "category": "Meals",
            "merchant": "Cafe + Grill", "description": "Client meeting",
            "amount_inr": "1600", "payment_mode": "Card",
        },
        {
            "claim_id": "CLM-2", "employee_id": "E2", "employee_name": "Example Employee",
            "department": "Finance", "claim_date": "2026-10-02", "category": "Hotel",
            "merchant": "City Hotel", "description": "Hotel stay - 1 night",
            "amount_inr": "26000", "payment_mode": "Card",
        },
    ]
    pd.DataFrame(rows).to_csv(path, index=False)
    db_path = tmp_path / "test.sqlite3"
    db.initialize(db_path)
    return path, db_path


def test_decision_persists_and_can_be_replaced(workspace):
    path, db_path = workspace
    assert db.load_claims(path, db_path) == 2
    assert db.get_claims(db_path)["final_category"].tolist() == ["Meals", "Hotel"]
    db.save_review("CLM-1", "Approved", "  Verified against receipt.  ", db_path)
    assert db.load_claims(path, db_path) == 0
    db.initialize(db_path)
    row = db.get_reviews(db_path).iloc[0]
    assert row["status"] == "Approved"
    assert row["comment"] == "Verified against receipt."
    assert datetime.fromisoformat(row["reviewed_at"]).tzinfo == timezone.utc

    db.save_review("CLM-1", "Rejected", "Receipt was reversed.", db_path)
    reviews = db.get_reviews(db_path)
    assert len(reviews) == 1
    assert reviews.iloc[0]["status"] == "Rejected"
    assert reviews.iloc[0]["comment"] == "Receipt was reversed."
    assert reviews.iloc[0]["reviewed_at"] >= row["reviewed_at"]


@pytest.mark.parametrize(
    ("claim_id", "status", "comment"),
    [
        ("CLM-1", "Approved", " "),
        ("CLM-1", "Rejected", ""),
        ("CLM-1", "Pending", "Review note."),
        ("CLM-1", "Approved", "a" * (db.COMMENT_LIMIT + 1)),
        ("unknown", "Approved", "Review note."),
    ],
)
def test_invalid_decisions_are_not_saved(workspace, claim_id, status, comment):
    path, db_path = workspace
    db.load_claims(path, db_path)
    with pytest.raises(ValueError):
        db.save_review(claim_id, status, comment, db_path)
    assert db.get_reviews(db_path).empty


def test_page_searches_shows_all_reasons_and_saves_decisions(workspace, monkeypatch):
    path, db_path = workspace
    monkeypatch.setattr(db, "CLAIMS_CSV", path)
    monkeypatch.setattr(db, "load_claims", partial(db.load_claims, path=path, db_path=db_path))
    for name in ("initialize", "get_claims", "get_reviews", "save_review"):
        monkeypatch.setattr(db, name, partial(getattr(db, name), db_path=db_path))

    app_path = Path(__file__).resolve().parents[1] / "app.py"
    page_path = "pages/4_Policy_Review.py"
    page = AppTest.from_file(str(app_path)).run()
    assert not page.exception
    assert page.title[0].value == "SpendSense"
    page.switch_page(page_path).run()
    page.button[0].click().run()
    assert not page.exception
    assert [metric.value for metric in page.metric] == ["2", "0", "0"]
    assert any("per night" in item.value for item in page.text)
    assert any("Finance review" in item.value for item in page.text)

    page.selectbox[1].select("Sales").run()
    assert page.selectbox[3].options == ["CLM-1"]
    page.selectbox[2].select("Hotel").run()
    assert "No flagged claims" in page.info[0].value
    page.selectbox[1].select("All departments").run()
    page.selectbox[2].select("All categories").run()
    page.text_input[0].set_value("+ GRILL").run()
    assert page.selectbox[3].options == ["CLM-1"]
    page.button[0].click().run()
    assert "comment" in page.error[0].value

    page.text_area[0].set_value("Receipt verified.")
    page.button[0].click().run()
    assert not page.exception
    assert [metric.value for metric in page.metric] == ["1", "1", "0"]

    refreshed = AppTest.from_file(str(app_path)).run()
    refreshed.switch_page(page_path).run()
    refreshed.selectbox[0].select("Approved").run()
    assert refreshed.selectbox[3].options == ["CLM-1"]
    assert refreshed.text_area[0].value == "Receipt verified."
    refreshed.text_area[0].set_value("Decision updated.")
    refreshed.button[1].click().run()
    assert not refreshed.exception
    assert [metric.value for metric in refreshed.metric] == ["1", "0", "1"]
    assert "No flagged claims" in refreshed.info[0].value
