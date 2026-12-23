"""Shared SQLite database helpers for SpendSense (Member 1 foundation).

This module manages two tables in ``spendsense.db``:
- ``claims``: imported expense claims plus AI/reviewer category overrides.
- ``reviews``: reviewer decisions (status, comment, timestamp) per claim.

Policy flags are intentionally NOT stored here; they are computed dynamically
by Member 4's ``policy.py``.
"""

from contextlib import contextmanager
from datetime import datetime, timezone
import sqlite3
from typing import Any, Iterator

import pandas as pd

DB_PATH = "spendsense.db"
STATUSES = ("Pending", "Approved", "Rejected")
COMMENT_LIMIT = 1000
VALID_CATEGORY_SOURCES = {"original", "ai", "reviewer"}

CLAIM_COLUMNS = [
    "claim_id",
    "employee_id",
    "employee_name",
    "department",
    "claim_date",
    "category",
    "merchant",
    "description",
    "amount_inr",
    "payment_mode",
]


@contextmanager
def _get_connection(db_path: str = DB_PATH) -> Iterator[sqlite3.Connection]:
    """Open a SQLite connection to ``db_path`` and always close it on exit."""
    conn = sqlite3.connect(db_path)
    try:
        yield conn
    except Exception:
        conn.rollback()
        raise
    else:
        conn.commit()
    finally:
        conn.close()


def _clean_text(value: Any) -> str:
    """Convert a CSV/DataFrame cell to a stripped string, treating NaN/None as ''."""
    if pd.isna(value):
        return ""
    return str(value).strip()


def init_db(db_path: str = DB_PATH) -> None:
    """Create the ``claims`` and ``reviews`` tables if they do not exist."""
    with _get_connection(db_path) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS claims (
                claim_id TEXT PRIMARY KEY,
                employee_id TEXT,
                employee_name TEXT,
                department TEXT,
                claim_date TEXT,
                category TEXT,
                merchant TEXT,
                description TEXT,
                amount_inr REAL,
                payment_mode TEXT,
                ai_category TEXT,
                final_category TEXT,
                category_source TEXT
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS reviews (
                claim_id TEXT PRIMARY KEY,
                status TEXT,
                comment TEXT,
                reviewed_at TEXT
            )
            """
        )
        conn.commit()


def get_allowed_categories(policy_path: str = "data/expense_policy.csv") -> list[str]:
    """Return the exact list of unique category names from ``expense_policy.csv``."""
    policy_df = pd.read_csv(policy_path)
    cleaned = [
        _clean_text(value)
        for value in policy_df["category"].tolist()
        if _clean_text(value)
    ]
    return list(dict.fromkeys(cleaned))


def upsert_claims_df(df: pd.DataFrame, db_path: str = DB_PATH) -> dict[str, int]:
    """Insert new claims using ``INSERT OR IGNORE`` on ``claim_id``.

    Existing rows are never duplicated or overwritten, so ``ai_category``,
    ``final_category``, ``category_source``, and the ``reviews`` table remain
    untouched on re-upload.

    For newly inserted rows:
    - Non-empty ``category`` sets ``final_category = category`` and
      ``category_source = 'original'``.
    - Empty/blank ``category`` sets ``category = ''``, ``final_category = None``,
      and ``category_source = None``.

    Returns ``{"inserted": int, "skipped": int, "total": int}`` where ``total``
    is the total number of rows in the ``claims`` table after the insert.
    """
    init_db(db_path)

    inserted = 0
    skipped = 0

    insert_sql = """
        INSERT OR IGNORE INTO claims (
            claim_id,
            employee_id,
            employee_name,
            department,
            claim_date,
            category,
            merchant,
            description,
            amount_inr,
            payment_mode,
            ai_category,
            final_category,
            category_source
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """

    with _get_connection(db_path) as conn:
        cursor = conn.cursor()

        for _, row in df.iterrows():
            claim_id = _clean_text(row.get("claim_id"))
            if not claim_id:
                skipped += 1
                continue

            category = _clean_text(row.get("category"))
            if category:
                final_category = category
                category_source = "original"
            else:
                category = ""
                final_category = None
                category_source = None

            raw_amount = row.get("amount_inr")
            amount_inr = None if pd.isna(raw_amount) else float(raw_amount)

            cursor.execute(
                insert_sql,
                (
                    claim_id,
                    _clean_text(row.get("employee_id")),
                    _clean_text(row.get("employee_name")),
                    _clean_text(row.get("department")),
                    _clean_text(row.get("claim_date")),
                    category,
                    _clean_text(row.get("merchant")),
                    _clean_text(row.get("description")),
                    amount_inr,
                    _clean_text(row.get("payment_mode")),
                    None,
                    final_category,
                    category_source,
                ),
            )

            if cursor.rowcount == 1:
                inserted += 1
            else:
                skipped += 1

        conn.commit()
        total = cursor.execute("SELECT COUNT(*) FROM claims").fetchone()[0]

    return {"inserted": inserted, "skipped": skipped, "total": total}


def load_claims(db_path: str = DB_PATH) -> pd.DataFrame:
    """Return all rows from the ``claims`` table as a DataFrame."""
    init_db(db_path)
    with _get_connection(db_path) as conn:
        return pd.read_sql_query(
            "SELECT * FROM claims ORDER BY claim_date, claim_id",
            conn,
        )


def get_claims(
    filters: dict[str, Any] | None = None,
    db_path: str = DB_PATH,
) -> pd.DataFrame:
    """Load claims and apply optional filters.

    Supported keys in ``filters``:
    - ``department``: exact department match.
    - ``month``: ``YYYY-MM`` prefix match against ``claim_date``.
    - ``category``: match against ``final_category`` (falling back to ``category``).
    - ``search``: case-insensitive substring match across common text fields.
    """
    df = load_claims(db_path)
    if not filters or df.empty:
        return df

    department = filters.get("department")
    if department and department != "All":
        df = df[df["department"] == department]

    month = filters.get("month")
    if month and month != "All":
        df = df[df["claim_date"].astype(str).str.startswith(str(month))]

    category = filters.get("category")
    if category and category != "All":
        effective_category = df["final_category"].fillna("").replace("", pd.NA).fillna(df["category"])
        df = df[effective_category == category]

    search = filters.get("search")
    if search and str(search).strip():
        needle = str(search).strip().lower()
        search_columns = [
            "claim_id",
            "employee_id",
            "employee_name",
            "merchant",
            "description",
            "category",
            "final_category",
        ]
        mask = pd.Series(False, index=df.index)
        for col in search_columns:
            mask |= df[col].fillna("").astype(str).str.lower().str.contains(needle, regex=False)
        df = df[mask]

    return df.reset_index(drop=True)


def save_ai_category(claim_id: str, ai_category: str, db_path: str = DB_PATH) -> None:
    """Store the AI-suggested category for a claim."""
    init_db(db_path)
    with _get_connection(db_path) as conn:
        conn.execute(
            "UPDATE claims SET ai_category = ? WHERE claim_id = ?",
            (_clean_text(ai_category), _clean_text(claim_id)),
        )
        conn.commit()


def save_final_category(
    claim_id: str,
    final_category: str,
    category_source: str,
    db_path: str = DB_PATH,
) -> None:
    """Store the effective category and its source ('original', 'ai', or 'reviewer')."""
    if category_source not in VALID_CATEGORY_SOURCES:
        raise ValueError(
            f"Invalid category_source {category_source!r}. "
            f"Expected one of {sorted(VALID_CATEGORY_SOURCES)}."
        )

    init_db(db_path)
    with _get_connection(db_path) as conn:
        conn.execute(
            "UPDATE claims SET final_category = ?, category_source = ? WHERE claim_id = ?",
            (_clean_text(final_category), category_source, _clean_text(claim_id)),
        )
        conn.commit()


def save_review(
    claim_id: str,
    status: str,
    comment: str,
    db_path: str = DB_PATH,
) -> None:
    """Insert or update a reviewer decision for a claim."""
    # Upload also uses the legacy Flagged status for unresolved reviews.
    if status not in (*STATUSES[1:], "Flagged"):
        raise ValueError("Choose Approved or Rejected.")
    if not isinstance(comment, str) or not comment.strip():
        raise ValueError("Enter a reviewer comment before saving your decision.")
    comment = comment.strip()
    if len(comment) > COMMENT_LIMIT or "\x00" in comment:
        raise ValueError(f"Enter a valid comment of at most {COMMENT_LIMIT} characters.")
    init_db(db_path)
    reviewed_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    with _get_connection(db_path) as conn:
        result = conn.execute(
            """
            INSERT INTO reviews (claim_id, status, comment, reviewed_at)
            SELECT claim_id, ?, ?, ? FROM claims WHERE claim_id = ?
            ON CONFLICT(claim_id) DO UPDATE SET
                status = excluded.status,
                comment = excluded.comment,
                reviewed_at = excluded.reviewed_at
            """,
            (status, comment, reviewed_at, _clean_text(claim_id)),
        )
        if result.rowcount != 1:
            raise ValueError("This claim no longer exists.")
        conn.commit()


def get_reviews(db_path: str = DB_PATH) -> pd.DataFrame:
    """Return all rows from the ``reviews`` table as a DataFrame."""
    init_db(db_path)
    with _get_connection(db_path) as conn:
        return pd.read_sql_query(
            "SELECT claim_id, NULLIF(status, 'Needs Clarification') AS status, comment, reviewed_at FROM reviews ORDER BY reviewed_at DESC, claim_id",
            conn,
        )
