from contextlib import closing
import sqlite3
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
    db.init_db(db_path)
    return path, db_path


def test_decision_persists_and_can_be_replaced(workspace):
    path, db_path = workspace
    assert db.upsert_claims_df(pd.read_csv(path), db_path)["inserted"] == 2
    assert db.get_claims(db_path=db_path)["final_category"].tolist() == ["Meals", "Hotel"]
    db.save_review("CLM-1", "Approved", "  Verified against receipt.  ", db_path)
    assert db.upsert_claims_df(pd.read_csv(path), db_path)["inserted"] == 0
    db.init_db(db_path)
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


def test_preserves_historical_review_comments(workspace):
    path, db_path = workspace
    db.upsert_claims_df(pd.read_csv(path), db_path)
    with closing(sqlite3.connect(db_path)) as connection, connection:
        connection.executescript("""
            DROP TABLE reviews;
            CREATE TABLE reviews (
                claim_id TEXT PRIMARY KEY NOT NULL REFERENCES claims(claim_id),
                status TEXT NOT NULL CHECK (status IN ('Approved', 'Rejected', 'Needs Clarification')),
                comment TEXT NOT NULL CHECK (length(trim(comment)) BETWEEN 1 AND 1000),
                reviewed_at TEXT NOT NULL
            );
        """)
        connection.execute(
            "INSERT INTO reviews VALUES (?, ?, ?, ?)",
            ("CLM-1", "Approved", "Receipt verified.", "2026-10-04T12:00:00+00:00"),
        )
        connection.execute(
            "INSERT INTO reviews VALUES (?, ?, ?, ?)",
            ("CLM-2", "Needs Clarification", "Please attach an itemized receipt.", "2026-10-04T12:00:00+00:00"),
        )
    original = db.get_reviews(db_path).iloc[0].to_dict()
    db.init_db(db_path)

    reviews = db.get_reviews(db_path).set_index("claim_id")
    assert reviews.loc["CLM-1"].to_dict() == {k: v for k, v in original.items() if k != "claim_id"}
    assert pd.isna(reviews.loc["CLM-2", "status"])
    assert reviews.loc["CLM-2", "comment"] == "Please attach an itemized receipt."
    assert reviews.loc["CLM-2", "reviewed_at"] == "2026-10-04T12:00:00+00:00"
    db.save_review("CLM-2", "Approved", "Itemized receipt verified.", db_path)
    assert db.get_reviews(db_path).set_index("claim_id").loc["CLM-2", "status"] == "Approved"


@pytest.mark.parametrize(
    ("claim_id", "status", "comment"),
    [
        ("CLM-1", "Approved", " "),
        ("CLM-1", "Rejected", ""),
        ("CLM-1", "Needs Clarification", "Review note."),
        ("CLM-1", "Pending", "Review note."),
        ("CLM-1", "Approved", "a" * (db.COMMENT_LIMIT + 1)),
        ("unknown", "Approved", "Review note."),
    ],
)
def test_invalid_decisions_are_not_saved(workspace, claim_id, status, comment):
    path, db_path = workspace
    db.upsert_claims_df(pd.read_csv(path), db_path)
    with pytest.raises(ValueError):
        db.save_review(claim_id, status, comment, db_path)
    assert db.get_reviews(db_path).empty


def test_page_searches_shows_all_reasons_and_saves_decisions(workspace, monkeypatch):
    path, db_path = workspace
    rows = pd.read_csv(path)
    extra = [
        {**rows.iloc[0].to_dict(), "claim_id": "CLM-3", "amount_inr": 600},
        {**rows.iloc[0].to_dict(), "claim_id": "CLM-4", "category": "", "amount_inr": 500},
    ]
    pd.concat([rows, pd.DataFrame(extra)], ignore_index=True).to_csv(path, index=False)
    for name in ("get_claims", "get_reviews", "save_review"):
        monkeypatch.setattr(db, name, partial(getattr(db, name), db_path=db_path))

    app_path = Path(__file__).resolve().parents[1] / "pages" / "4_Policy_Review.py"
    page = AppTest.from_file(str(app_path)).run()
    assert not page.exception
    assert page.title[0].value == "Policy Review"
    assert "Upload & Overview" in page.info[0].value
    db.upsert_claims_df(pd.read_csv(path), db_path)
    page.run()
    assert not page.exception
    assert not page.metric
    assert "flag_count" not in page.dataframe[0].value.columns
    assert page.selectbox[0].options == ["All statuses", "Pending", "Approved", "Rejected"]
    assert [button.label for button in page.button] == ["Approve", "Reject"]
    assert any("per night" in item.value for item in page.text)
    assert any("Finance review" in item.value for item in page.text)

    page.selectbox[1].select("Sales").run()
    assert page.selectbox[4].options == ["CLM-1"]
    page.selectbox[2].select("Hotel").run()
    assert "No claims match" in page.info[0].value
    page.selectbox[1].select("All departments").run()
    page.selectbox[2].select("All categories").run()
    for output, claim_id in (("Compliant", "CLM-3"), ("Uncategorised", "CLM-4")):
        page.selectbox[3].select(output).run()
        assert page.selectbox[4].options == [claim_id]
        assert not page.button
    page.selectbox[3].select("Flagged claims").run()
    page.text_input[0].set_value("+ GRILL").run()
    assert page.selectbox[4].options == ["CLM-1"]
    page.button[0].click().run()
    assert "comment" in page.error[0].value

    page.text_area[0].set_value("Receipt verified.")
    page.button[0].click().run()
    assert not page.exception
    assert db.get_reviews().iloc[0]["status"] == "Approved"

    refreshed = AppTest.from_file(str(app_path)).run()
    refreshed.selectbox[0].select("Approved").run()
    refreshed.text_area[0].set_value("Decision updated.")
    refreshed.button[1].click().run()
    assert not refreshed.exception
    assert db.get_reviews().iloc[0]["status"] == "Rejected"
    assert "No claims match" in refreshed.info[0].value
