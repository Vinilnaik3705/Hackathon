"""SQLite storage for the shared claims table and Policy Review decisions."""

from contextlib import closing
from datetime import datetime, timezone
import sqlite3

import pandas as pd

from policy import DATA_DIR, claim_categories, prepare_claims, read_csv


DB_PATH = DATA_DIR / "spendsense.sqlite3"
CLAIMS_CSV = DATA_DIR / "expense_claims.csv"
STATUSES = ("Pending", "Approved", "Rejected")
COMMENT_LIMIT = 1000
CLAIM_COLUMNS = (
    "claim_id", "employee_id", "employee_name", "department", "claim_date",
    "category", "merchant", "description", "amount_inr", "payment_mode",
    "ai_category", "final_category", "category_source", "nights",
)


def connect(db_path):
    connection = sqlite3.connect(db_path)
    connection.execute("PRAGMA foreign_keys = ON")
    return closing(connection)


def initialize(db_path=DB_PATH):
    with connect(db_path) as connection:
        connection.executescript("""
            CREATE TABLE IF NOT EXISTS claims (
                claim_id TEXT PRIMARY KEY NOT NULL,
                employee_id TEXT NOT NULL,
                employee_name TEXT,
                department TEXT,
                claim_date TEXT NOT NULL,
                category TEXT,
                merchant TEXT NOT NULL,
                description TEXT,
                amount_inr NUMERIC NOT NULL CHECK (amount_inr >= 0),
                payment_mode TEXT,
                ai_category TEXT,
                final_category TEXT,
                category_source TEXT,
                nights INTEGER
            );
            CREATE TABLE IF NOT EXISTS reviews (
                claim_id TEXT PRIMARY KEY NOT NULL REFERENCES claims(claim_id),
                status TEXT NOT NULL CHECK (status IN ('Approved', 'Rejected')),
                comment TEXT NOT NULL CHECK (length(trim(comment)) BETWEEN 1 AND 1000),
                reviewed_at TEXT NOT NULL
            );
        """)


def load_claims(path=CLAIMS_CSV, db_path=DB_PATH):
    """Validate the CSV and insert new claims in one transaction."""
    claims = prepare_claims(read_csv(path))
    if claims.empty:
        raise ValueError("The claims CSV is empty.")
    categories = claim_categories(claims)
    claims["final_category"] = categories.astype(object).where(categories.ne(""), None)
    if "category_source" not in claims:
        original = claims["category"].str.strip()
        from_original = categories.ne("") & categories.eq(original)
        claims["category_source"] = pd.Series("original", index=claims.index, dtype=object).where(
            from_original, None
        )
    claims["amount_inr"] = claims["amount_inr"].map(str)
    columns = [column for column in CLAIM_COLUMNS if column in claims]
    names = ", ".join(columns)
    placeholders = ", ".join("?" for _ in columns)
    statement = (
        f"INSERT INTO claims ({names}) VALUES ({placeholders}) "
        "ON CONFLICT(claim_id) DO NOTHING"
    )
    with connect(db_path) as connection, connection:
        connection.executemany(statement, claims[columns].itertuples(index=False, name=None))
        return connection.total_changes


def get_claims(db_path=DB_PATH):
    with connect(db_path) as connection:
        return pd.read_sql_query("SELECT * FROM claims", connection)


def get_reviews(db_path=DB_PATH):
    with connect(db_path) as connection:
        return pd.read_sql_query("""
            SELECT claim_id, NULLIF(status, 'Needs Clarification') AS status, comment, reviewed_at
            FROM reviews
        """, connection)


def save_review(claim_id, status, comment, db_path=DB_PATH):
    if status not in STATUSES[1:]:
        raise ValueError("Choose Approved or Rejected.")
    if not isinstance(comment, str) or not comment.strip():
        raise ValueError("Enter a reviewer comment before saving your decision.")
    comment = comment.strip()
    if len(comment) > COMMENT_LIMIT or "\x00" in comment:
        raise ValueError(f"Enter a valid comment of at most {COMMENT_LIMIT} characters.")

    timestamp = datetime.now(timezone.utc).isoformat()
    with connect(db_path) as connection, connection:
        result = connection.execute("""
            INSERT INTO reviews (claim_id, status, comment, reviewed_at)
            SELECT claim_id, ?, ?, ? FROM claims WHERE claim_id = ?
            ON CONFLICT(claim_id) DO UPDATE SET
                status = excluded.status,
                comment = excluded.comment,
                reviewed_at = excluded.reviewed_at
        """, (status, comment, timestamp, claim_id))
        if result.rowcount != 1:
            raise ValueError("This claim no longer exists.")
