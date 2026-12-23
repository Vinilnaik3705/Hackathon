"""Member 1: Upload & Overview page for SpendSense.

Features:
- Styled native drag-and-drop CSV upload zone (multi-file support).
- Auto-detection and strict validation of claims vs. policy CSVs.
- Friendly error cards (no raw tracebacks) and file preview chips.
- Idempotent SQLite upsert via ``db.upsert_claims_df``.
- Empty-state card with "Load Sample Data" button.
- Responsive KPI overview row (with dynamic duplicate check / fallback).
- Claims preview table and placeholder for AI Auto-Categorise queue (Prompt 5).
"""

from __future__ import annotations

import hashlib
from html import escape
import io
from pathlib import Path
from typing import Any

import pandas as pd
import streamlit as st

from db import (
    CLAIM_COLUMNS,
    get_allowed_categories,
    init_db,
    load_claims,
    save_ai_category,
    save_final_category,
    upsert_claims_df,
)

MAX_FILE_SIZE_BYTES = 10 * 1024 * 1024  # 10 MB
SAMPLE_CLAIMS_PATH = Path("data/expense_claims.csv")
POLICY_REQUIRED_COLUMNS = ["category", "rule", "limit_inr"]
PREVIEW_COLUMNS = [
    "claim_id",
    "employee_name",
    "department",
    "claim_date",
    "final_category",
    "merchant",
    "amount_inr",
    "category_source",
]

st.set_page_config(
    page_title="Upload & Overview — SpendSense",
    page_icon="📤",
    layout="wide",
)

# Ensure SQLite schema exists on every page load.
init_db()


def inject_styles() -> None:
    """Inject scoped CSS for the SaaS upload dropzone, chips, KPIs, and mobile layout."""
    st.markdown(
        """
        <style>
        /* Page title tightening */
        .ss-header {
            margin-bottom: 1rem;
        }
        .ss-header h1 {
            margin: 0;
            font-size: 1.9rem;
            font-weight: 700;
            color: #1E1B4B;
            letter-spacing: -0.02em;
        }
        .ss-header p {
            margin: 0.25rem 0 0;
            color: #64748B;
            font-size: 0.96rem;
        }

        /* Validation cues strip before upload */
        .ss-cues {
            display: flex;
            flex-wrap: wrap;
            gap: 0.5rem;
            margin: 0.75rem 0 1rem;
            align-items: center;
        }
        .ss-cue-pill {
            display: inline-flex;
            align-items: center;
            gap: 0.35rem;
            padding: 0.28rem 0.65rem;
            border-radius: 999px;
            background: #F5F3FF;
            border: 1px solid #DDD6FE;
            color: #5B21B6;
            font-size: 0.78rem;
            font-weight: 600;
        }
        .ss-cue-note {
            font-size: 0.78rem;
            color: #64748B;
        }

        /* Styled native Streamlit drag-and-drop zone */
        [data-testid="stFileUploader"] {
            width: 100%;
        }
        [data-testid="stFileUploaderDropzone"] {
            position: relative;
            width: 100%;
            min-height: 220px;
            padding: 2.25rem 1.5rem 2rem;
            border-radius: 14px;
            border: 2px dashed #A78BFA;
            background:
                radial-gradient(circle at 50% 20%, rgba(237, 233, 254, 0.95) 0%, rgba(250, 247, 255, 0.98) 55%, #FAF7FF 100%);
            display: flex;
            flex-direction: column;
            align-items: center;
            justify-content: center;
            text-align: center;
            gap: 0.75rem;
            transition: border-color 0.18s ease, background 0.18s ease, box-shadow 0.18s ease, transform 0.18s ease;
        }
        [data-testid="stFileUploaderDropzone"]:hover,
        [data-testid="stFileUploaderDropzone"]:focus-within,
        [data-testid="stFileUploaderDropzone"].dragover {
            border-color: #7C3AED;
            background:
                radial-gradient(circle at 50% 20%, rgba(221, 214, 254, 0.9) 0%, rgba(245, 243, 255, 0.98) 60%, #F5F3FF 100%);
            box-shadow: 0 0 0 4px rgba(124, 58, 237, 0.12), 0 10px 24px rgba(124, 58, 237, 0.08);
        }
        [data-testid="stFileUploaderDropzone"]:focus-within {
            outline: 3px solid #6D28D9;
            outline-offset: 2px;
        }

        /* Circular purple icon + CSV badge */
        [data-testid="stFileUploaderDropzone"]::before {
            content: "CSV";
            width: 58px;
            height: 58px;
            border-radius: 999px;
            background: linear-gradient(135deg, #7C3AED 0%, #6D28D9 100%);
            color: #FFFFFF;
            font-size: 0.78rem;
            font-weight: 800;
            letter-spacing: 0.06em;
            display: inline-flex;
            align-items: center;
            justify-content: center;
            box-shadow: 0 8px 18px rgba(124, 58, 237, 0.28);
            margin-bottom: 0.2rem;
            background-image:
                url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='22' height='22' viewBox='0 0 24 24' fill='none' stroke='white' stroke-width='2.2' stroke-linecap='round' stroke-linejoin='round'%3E%3Cpath d='M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4'/%3E%3Cpolyline points='17 8 12 3 7 8'/%3E%3Cline x1='12' y1='3' x2='12' y2='15'/%3E%3C/svg%3E"),
                linear-gradient(135deg, #7C3AED 0%, #6D28D9 100%);
            background-repeat: no-repeat;
            background-position: center 11px, center;
            padding-top: 26px;
        }

        /* Replace default Streamlit inner icon/text layout cleanly */
        [data-testid="stFileUploaderDropzoneInstructions"] {
            display: flex;
            flex-direction: column;
            align-items: center;
            gap: 0.3rem;
        }
        [data-testid="stFileUploaderDropzoneInstructions"] > span:first-child {
            display: none;
        }
        [data-testid="stFileUploaderDropzoneInstructions"] div {
            display: flex;
            flex-direction: column;
            align-items: center;
        }
        [data-testid="stFileUploaderDropzoneInstructions"] div span {
            font-size: 0 !important;
        }
        [data-testid="stFileUploaderDropzoneInstructions"] div span::after {
            content: "Drag and drop your files here or upload manually";
            font-size: 1.05rem;
            font-weight: 700;
            color: #1E1B4B;
            line-height: 1.35;
        }
        [data-testid="stFileUploaderDropzoneInstructions"] small {
            font-size: 0 !important;
        }
        [data-testid="stFileUploaderDropzoneInstructions"] small::after {
            content: "Supported file types: CSV (.csv) — expense_claims.csv, expense_policy.csv · Max 10 MB";
            font-size: 0.82rem;
            color: #64748B;
            line-height: 1.4;
        }

        /* Crisp white outlined "Select file" button with upload icon */
        [data-testid="stFileUploaderDropzone"] button {
            position: relative;
            background: #FFFFFF !important;
            color: #5B21B6 !important;
            border: 1.5px solid #C4B5FD !important;
            border-radius: 10px !important;
            padding: 0.5rem 1.2rem 0.5rem 2.3rem !important;
            font-weight: 600 !important;
            font-size: 0 !important;
            box-shadow: 0 1px 2px rgba(15, 23, 42, 0.06) !important;
            cursor: pointer;
            transition: all 0.16s ease;
        }
        [data-testid="stFileUploaderDropzone"] button::before {
            content: "";
            position: absolute;
            left: 0.85rem;
            top: 50%;
            transform: translateY(-50%);
            width: 16px;
            height: 16px;
            background-image: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='16' height='16' viewBox='0 0 24 24' fill='none' stroke='%235B21B6' stroke-width='2.2' stroke-linecap='round' stroke-linejoin='round'%3E%3Cpath d='M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4'/%3E%3Cpolyline points='17 8 12 3 7 8'/%3E%3Cline x1='12' y1='3' x2='12' y2='15'/%3E%3C/svg%3E");
            background-repeat: no-repeat;
            background-size: contain;
        }
        [data-testid="stFileUploaderDropzone"] button::after {
            content: "Select file";
            font-size: 0.9rem;
            font-weight: 600;
            color: #5B21B6;
        }
        [data-testid="stFileUploaderDropzone"] button:hover {
            background: #F5F3FF !important;
            border-color: #7C3AED !important;
        }
        [data-testid="stFileUploaderDropzone"] button:focus-visible {
            outline: 3px solid #6D28D9 !important;
            outline-offset: 2px !important;
        }

        /* File preview chips */
        .ss-chip-grid {
            display: grid;
            grid-template-columns: repeat(auto-fit, minmax(260px, 1fr));
            gap: 0.75rem;
            margin: 0.75rem 0 1rem;
        }
        .ss-chip {
            display: flex;
            align-items: center;
            justify-content: space-between;
            gap: 0.75rem;
            padding: 0.75rem 0.95rem;
            border-radius: 12px;
            background: #FFFFFF;
            border: 1px solid #E2E8F0;
            box-shadow: 0 1px 3px rgba(15, 23, 42, 0.04);
        }
        .ss-chip-meta {
            min-width: 0;
        }
        .ss-chip-name {
            font-weight: 600;
            font-size: 0.9rem;
            color: #0F172A;
            white-space: nowrap;
            overflow: hidden;
            text-overflow: ellipsis;
        }
        .ss-chip-sub {
            font-size: 0.78rem;
            color: #64748B;
            margin-top: 0.15rem;
        }
        .ss-badge {
            flex-shrink: 0;
            padding: 0.22rem 0.6rem;
            border-radius: 999px;
            font-size: 0.74rem;
            font-weight: 700;
            white-space: nowrap;
        }
        .ss-badge-ok {
            background: #ECFDF5;
            color: #047857;
            border: 1px solid #A7F3D0;
        }
        .ss-badge-info {
            background: #EEF2FF;
            color: #4338CA;
            border: 1px solid #C7D2FE;
        }
        .ss-badge-err {
            background: #FEF2F2;
            color: #B91C1C;
            border: 1px solid #FECACA;
        }

        /* Friendly error & status banners */
        .ss-error-card {
            margin: 0.65rem 0;
            padding: 0.9rem 1rem;
            border-radius: 12px;
            border: 1px solid #FECACA;
            background: #FEF2F2;
            color: #7F1D1D;
        }
        .ss-error-title {
            font-weight: 700;
            font-size: 0.92rem;
            margin-bottom: 0.2rem;
        }
        .ss-error-detail {
            font-size: 0.85rem;
            line-height: 1.45;
        }
        .ss-success-banner {
            margin: 0.75rem 0;
            padding: 0.8rem 1rem;
            border-radius: 12px;
            border: 1px solid #A7F3D0;
            background: #ECFDF5;
            color: #065F46;
            font-weight: 600;
            font-size: 0.92rem;
        }
        .ss-info-banner {
            margin: 0.75rem 0;
            padding: 0.8rem 1rem;
            border-radius: 12px;
            border: 1px solid #DDD6FE;
            background: #F5F3FF;
            color: #4C1D95;
            font-weight: 600;
            font-size: 0.9rem;
        }

        /* Empty state card */
        .ss-empty-card {
            padding: 1.75rem 1.5rem;
            border-radius: 14px;
            border: 1px solid #E2E8F0;
            background: #FFFFFF;
            text-align: center;
            margin: 1rem 0;
        }
        .ss-empty-card h3 {
            margin: 0 0 0.35rem;
            color: #1E1B4B;
            font-size: 1.15rem;
        }
        .ss-empty-card p {
            margin: 0;
            color: #64748B;
            font-size: 0.92rem;
        }

        /* Responsive KPI grid */
        .ss-kpi-grid {
            display: grid;
            grid-template-columns: repeat(auto-fit, minmax(180px, 1fr));
            gap: 0.85rem;
            margin: 0.75rem 0 1.25rem;
        }
        .ss-kpi-card {
            padding: 1rem 1.1rem;
            border-radius: 12px;
            background: #FFFFFF;
            border: 1px solid #E2E8F0;
            box-shadow: 0 1px 3px rgba(15, 23, 42, 0.04);
        }
        .ss-kpi-label {
            font-size: 0.78rem;
            font-weight: 600;
            color: #64748B;
            text-transform: uppercase;
            letter-spacing: 0.04em;
        }
        .ss-kpi-value {
            margin-top: 0.35rem;
            font-size: 1.45rem;
            font-weight: 700;
            color: #1E1B4B;
            line-height: 1.2;
        }
        .ss-kpi-value.ss-kpi-date {
            font-size: 1.05rem;
            padding-top: 0.2rem;
        }
        .ss-kpi-sub {
            margin-top: 0.25rem;
            font-size: 0.75rem;
            color: #94A3B8;
        }

        /* Placeholder & warning banners */
        .ss-warn-banner {
            margin: 0.75rem 0;
            padding: 0.8rem 1rem;
            border-radius: 12px;
            border: 1px solid #FDE68A;
            background: #FFFBEB;
            color: #92400E;
            font-size: 0.88rem;
            line-height: 1.45;
        }
        .ss-badge-unassigned {
            background: #FEF2F2;
            color: #B91C1C;
            border: 1px solid #FECACA;
        }
        .ss-badge-ai {
            background: #EEF2FF;
            color: #4338CA;
            border: 1px solid #C7D2FE;
        }
        .ss-badge-reviewer {
            background: #ECFDF5;
            color: #047857;
            border: 1px solid #A7F3D0;
        }
        .ss-queue-meta {
            font-size: 0.82rem;
            color: var(--text-color);
            opacity: 0.72;
            margin-top: 0.2rem;
        }
        .ss-queue-title {
            font-weight: 700;
            font-size: 0.94rem;
            color: var(--text-color);
        }
        .ss-queue-desc {
            font-size: 0.84rem;
            color: var(--text-color);
            opacity: 0.72;
            margin-top: 0.15rem;
        }
        .ss-placeholder {
            padding: 1.15rem 1.25rem;
            border-radius: 12px;
            border: 1.5px dashed #CBD5E1;
            background: #F8FAFC;
            color: #475569;
            margin-top: 1rem;
        }
        .ss-placeholder strong {
            color: #1E293B;
        }

        /* Focus visibility on Streamlit buttons */
        button:focus-visible {
            outline: 3px solid #6D28D9 !important;
            outline-offset: 2px !important;
        }

        /* Small-screen tweaks */
        @media (max-width: 640px) {
            [data-testid="stFileUploaderDropzone"] {
                min-height: 190px;
                padding: 1.5rem 1rem;
            }
            .ss-kpi-grid {
                grid-template-columns: 1fr 1fr;
            }
            .ss-kpi-value {
                font-size: 1.2rem;
            }
        }
        @media (max-width: 420px) {
            .ss-kpi-grid {
                grid-template-columns: 1fr;
            }
        }
        </style>
        """,
        unsafe_allow_html=True,
    )


def format_inr(amount: float | int) -> str:
    """Format a number in Indian Rupee grouping (e.g. 406060 -> '₹4,06,060')."""
    value = int(round(float(amount)))
    sign = "-" if value < 0 else ""
    digits = str(abs(value))
    if len(digits) <= 3:
        return f"{sign}₹{digits}"

    last_three = digits[-3:]
    rest = digits[:-3]
    groups: list[str] = []
    while len(rest) > 2:
        groups.insert(0, rest[-2:])
        rest = rest[:-2]
    if rest:
        groups.insert(0, rest)
    return f"{sign}₹{','.join(groups)},{last_three}"


def count_duplicates(df: pd.DataFrame) -> int:
    """Return duplicate count using Member 4's ``policy.evaluate_policy`` if available.

    Falls back to the strict 4-field rule:
    same ``employee_id + claim_date + merchant + amount_inr``, flagging the later ``claim_id``.
    """
    if df.empty:
        return 0

    try:
        import policy  # type: ignore[import-not-found]

        if hasattr(policy, "evaluate_policy"):
            evaluated = policy.evaluate_policy(df.copy())
            if isinstance(evaluated, pd.DataFrame):
                if "is_duplicate" in evaluated.columns:
                    return int(evaluated["is_duplicate"].astype(bool).sum())
                if "flags" in evaluated.columns:
                    return int(
                        evaluated["flags"]
                        .astype(str)
                        .str.contains("duplicate", case=False, na=False)
                        .sum()
                    )
    except ImportError:
        pass

    # Fallback: strict 4-field duplicate rule flagging later claim_id
    dup_keys = ["employee_id", "claim_date", "merchant", "amount_inr"]
    ordered = df.sort_values("claim_id")
    first_ids = ordered.groupby(dup_keys, dropna=False)["claim_id"].transform("first")
    return int((ordered["claim_id"] != first_ids).sum())


def validate_and_parse_csv(file_name: str, raw_bytes: bytes) -> dict[str, Any]:
    """Validate an uploaded CSV file and classify it as 'claims', 'policy', or 'error'."""
    size_bytes = len(raw_bytes)
    size_kb = size_bytes / 1024.0

    base: dict[str, Any] = {
        "name": file_name,
        "size_kb": size_kb,
        "rows": 0,
        "kind": "error",
        "badge": "Error",
        "badge_class": "ss-badge-err",
        "error_title": "",
        "error_detail": "",
        "df": None,
    }

    if not file_name.lower().endswith(".csv"):
        base["error_title"] = f"Unsupported file type: {file_name}"
        base["error_detail"] = "Only .csv files are accepted. Please upload expense_claims.csv or expense_policy.csv."
        return base

    if size_bytes == 0:
        base["error_title"] = f"Empty file: {file_name}"
        base["error_detail"] = "This file is 0 bytes and contains no data."
        return base

    if size_bytes > MAX_FILE_SIZE_BYTES:
        base["error_title"] = f"File too large: {file_name}"
        base["error_detail"] = f"File size is {size_kb / 1024:.2f} MB. Maximum allowed size is 10 MB."
        return base

    try:
        decoded = raw_bytes.decode("utf-8-sig")
    except UnicodeDecodeError:
        base["error_title"] = f"Unreadable encoding: {file_name}"
        base["error_detail"] = "Could not decode this file as UTF-8 text. Please re-save it as UTF-8 CSV."
        return base

    if not decoded.strip():
        base["error_title"] = f"Empty CSV: {file_name}"
        base["error_detail"] = "This CSV file has no headers or rows."
        return base

    try:
        df = pd.read_csv(io.StringIO(decoded))
    except pd.errors.EmptyDataError:
        base["error_title"] = f"Empty CSV: {file_name}"
        base["error_detail"] = "No columns or rows could be parsed from this file."
        return base
    except (pd.errors.ParserError, ValueError) as exc:
        base["error_title"] = f"Invalid CSV format: {file_name}"
        base["error_detail"] = f"Could not parse CSV structure ({exc})."
        return base

    # Clean whitespace from header names
    df.columns = [str(col).strip() for col in df.columns]
    col_set = set(df.columns)

    # Auto-detect policy CSV by its exact headers
    if set(POLICY_REQUIRED_COLUMNS).issubset(col_set) and "claim_id" not in col_set:
        if df.empty:
            base["error_title"] = f"Empty policy CSV: {file_name}"
            base["error_detail"] = "The policy file has headers but no policy rules."
            return base
        return {
            **base,
            "kind": "policy",
            "rows": len(df),
            "badge": "Policy CSV",
            "badge_class": "ss-badge-info",
            "df": df,
        }

    # Otherwise validate against the 10 required claims columns
    missing = [col for col in CLAIM_COLUMNS if col not in col_set]
    if missing:
        base["error_title"] = f"Missing required columns in {file_name}"
        base["error_detail"] = (
            "Claims CSV is missing the following required column(s): "
            f"{', '.join(missing)}."
        )
        return base

    if df.empty:
        base["error_title"] = f"No claims found in {file_name}"
        base["error_detail"] = "All required columns are present, but the file contains 0 claim rows."
        return base

    return {
        **base,
        "kind": "claims",
        "rows": len(df),
        "badge": "Valid Claims",
        "badge_class": "ss-badge-ok",
        "df": df,
    }


def render_file_chips(results: list[dict[str, Any]]) -> None:
    """Render compact file preview chips above the data preview table."""
    if not results:
        return

    cards = []
    for item in results:
        name = escape(str(item["name"]))
        size_label = f"{item['size_kb']:.1f} KB"
        row_label = f"{item['rows']} row(s)" if item["rows"] else "Not imported"
        badge = escape(str(item["badge"]))
        badge_class = escape(str(item["badge_class"]))
        cards.append(
            f"""
            <div class="ss-chip" role="status" aria-label="{name}, {size_label}, {row_label}, {badge}">
                <div class="ss-chip-meta">
                    <div class="ss-chip-name">{name}</div>
                    <div class="ss-chip-sub">{size_label} · {row_label}</div>
                </div>
                <span class="ss-badge {badge_class}">{badge}</span>
            </div>
            """
        )

    st.markdown(f'<div class="ss-chip-grid">{"".join(cards)}</div>', unsafe_allow_html=True)


def render_error_card(title: str, detail: str) -> None:
    """Display a friendly, accessible validation error card."""
    st.markdown(
        f"""
        <div class="ss-error-card" role="alert">
            <div class="ss-error-title">{escape(title)}</div>
            <div class="ss-error-detail">{escape(detail)}</div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def render_kpi_row(df: pd.DataFrame) -> None:
    """Render responsive KPI cards for the loaded claims."""
    total_claims = len(df)
    total_spend = format_inr(df["amount_inr"].fillna(0).sum())
    min_date = str(df["claim_date"].min())
    max_date = str(df["claim_date"].max())
    empty_cats = int(
        (df["final_category"].isna() | (df["final_category"].astype(str).str.strip() == "")).sum()
    )
    dup_count = count_duplicates(df)

    st.markdown(
        f"""
        <div class="ss-kpi-grid" aria-label="Claims overview metrics">
            <div class="ss-kpi-card">
                <div class="ss-kpi-label">Total Claims</div>
                <div class="ss-kpi-value">{total_claims:,}</div>
                <div class="ss-kpi-sub">Unique claim IDs in SQLite</div>
            </div>
            <div class="ss-kpi-card">
                <div class="ss-kpi-label">Total Spend</div>
                <div class="ss-kpi-value">{escape(total_spend)}</div>
                <div class="ss-kpi-sub">Sum of amount_inr</div>
            </div>
            <div class="ss-kpi-card">
                <div class="ss-kpi-label">Date Range</div>
                <div class="ss-kpi-value ss-kpi-date">{escape(min_date)} → {escape(max_date)}</div>
                <div class="ss-kpi-sub">Earliest to latest claim</div>
            </div>
            <div class="ss-kpi-card">
                <div class="ss-kpi-label">Empty Categories</div>
                <div class="ss-kpi-value">{empty_cats:,}</div>
                <div class="ss-kpi-sub">final_category is NULL</div>
            </div>
            <div class="ss-kpi-card">
                <div class="ss-kpi-label">Duplicate Claims</div>
                <div class="ss-kpi-value">{dup_count:,}</div>
                <div class="ss-kpi-sub">Same emp + date + merchant + amt</div>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def process_files(file_payloads: list[tuple[str, bytes]]) -> tuple[list[dict[str, Any]], int, int, int]:
    """Validate and ingest a list of ``(filename, raw_bytes)`` pairs."""
    results: list[dict[str, Any]] = []
    total_inserted = 0
    total_skipped = 0
    policy_files = 0

    for file_name, raw_bytes in file_payloads:
        result = validate_and_parse_csv(file_name, raw_bytes)
        if result["kind"] == "claims":
            stats = upsert_claims_df(result["df"])
            total_inserted += stats["inserted"]
            total_skipped += stats["skipped"]
            result["badge"] = (
                f"{stats['inserted']} new · {stats['skipped']} skipped"
                if stats["skipped"]
                else f"{stats['inserted']} imported"
            )
        elif result["kind"] == "policy":
            policy_files += 1
        results.append(result)

    return results, total_inserted, total_skipped, policy_files


# ---------------------------------------------------------------------------
# Page Layout
# ---------------------------------------------------------------------------
inject_styles()

st.markdown(
    """
    <div class="ss-header">
        <h1>Upload &amp; Overview</h1>
        <p>Import expense claims and policy rules into SpendSense, then review your dataset summary.</p>
    </div>
    """,
    unsafe_allow_html=True,
)

# Compact pre-upload validation cues
st.markdown(
    """
    <div class="ss-cues" aria-label="Upload validation requirements">
        <span class="ss-cue-pill">Format: .csv</span>
        <span class="ss-cue-pill">Max size: 10 MB</span>
        <span class="ss-cue-pill">Multi-file: Claims + Policy</span>
        <span class="ss-cue-note">
            Required claims columns: claim_id, employee_id, employee_name, department,
            claim_date, category, merchant, description, amount_inr, payment_mode
        </span>
    </div>
    """,
    unsafe_allow_html=True,
)

uploaded_files = st.file_uploader(
    label="Upload expense CSV files",
    accept_multiple_files=True,
    label_visibility="collapsed",
    help="Upload expense_claims.csv and/or expense_policy.csv (CSV only, max 10 MB each).",
)

# Process newly uploaded files once per unique batch signature
if uploaded_files:
    payloads = [(f.name, f.getvalue()) for f in uploaded_files]
    batch_digest = hashlib.sha256(
        b"".join(name.encode("utf-8") + b":" + data for name, data in payloads)
    ).hexdigest()

    if st.session_state.get("last_upload_digest") != batch_digest:
        with st.spinner("Validating and importing CSV file(s)..."):
            results, inserted, skipped, policy_count = process_files(payloads)
        st.session_state["last_upload_digest"] = batch_digest
        st.session_state["last_upload_results"] = results
        st.session_state["last_upload_summary"] = {
            "inserted": inserted,
            "skipped": skipped,
            "policy_count": policy_count,
        }

# Render latest upload preview chips, errors, and inline banners
upload_results = st.session_state.get("last_upload_results", [])
upload_summary = st.session_state.get("last_upload_summary")

if upload_results:
    render_file_chips(upload_results)
    for item in upload_results:
        if item["kind"] == "error":
            render_error_card(item["error_title"], item["error_detail"])

if upload_summary:
    ins = upload_summary["inserted"]
    skp = upload_summary["skipped"]
    pol = upload_summary["policy_count"]

    if any(item["kind"] == "claims" for item in upload_results):
        banner_class = "ss-success-banner" if ins > 0 else "ss-info-banner"
        st.markdown(
            f'<div class="{banner_class}" role="status">'
            f"Loaded {ins} new claims ({skp} already existed, skipped)"
            f"</div>",
            unsafe_allow_html=True,
        )
    if pol > 0:
        st.markdown(
            f'<div class="ss-info-banner" role="status">'
            f"Detected {pol} policy CSV file(s) — validated and ready (policy rules are read from data/expense_policy.csv)."
            f"</div>",
            unsafe_allow_html=True,
        )

# Load current claims from SQLite
claims_df = load_claims()

if claims_df.empty:
    st.markdown(
        """
        <div class="ss-empty-card" role="region" aria-label="Empty database state">
            <h3>No expense claims loaded yet</h3>
            <p>Drag and drop <strong>expense_claims.csv</strong> above, or load the built-in sample dataset to get started.</p>
        </div>
        """,
        unsafe_allow_html=True,
    )
    col_l, col_mid, col_r = st.columns([1.2, 1, 1.2])
    with col_mid:
        if st.button("Load Sample Data", type="primary", use_container_width=True):
            if not SAMPLE_CLAIMS_PATH.exists():
                render_error_card(
                    "Sample data not found",
                    f"Could not find {SAMPLE_CLAIMS_PATH}. Please upload expense_claims.csv manually.",
                )
            else:
                with st.spinner("Loading sample dataset..."):
                    sample_bytes = SAMPLE_CLAIMS_PATH.read_bytes()
                    results, inserted, skipped, policy_count = process_files(
                        [(SAMPLE_CLAIMS_PATH.name, sample_bytes)]
                    )
                st.session_state["last_upload_digest"] = f"sample-{SAMPLE_CLAIMS_PATH.name}"
                st.session_state["last_upload_results"] = results
                st.session_state["last_upload_summary"] = {
                    "inserted": inserted,
                    "skipped": skipped,
                    "policy_count": policy_count,
                }
                st.rerun()
else:
    st.subheader("Overview")
    render_kpi_row(claims_df)

    st.subheader("Claims Preview")
    preview_df = claims_df[PREVIEW_COLUMNS].copy()
    preview_df["amount_inr"] = preview_df["amount_inr"].apply(format_inr)
    st.dataframe(
        preview_df,
        use_container_width=True,
        hide_index=True,
    )

def get_category_options(claims_df: pd.DataFrame) -> list[str]:
    """Build the ordered list of allowed categories for LLM and reviewer dropdowns.

    Starts with categories from ``expense_policy.csv`` (excluding the ``Any``
    policy wildcard), then includes any non-empty categories already present
    in the loaded claims (e.g. ``Travel - Air``, ``Internet & Phone``).
    """
    policy_cats = [cat for cat in get_allowed_categories() if cat and cat != "Any"]
    existing_cats: list[str] = []
    if not claims_df.empty and "category" in claims_df.columns:
        existing_cats = sorted(
            {
                str(val).strip()
                for val in claims_df["category"].dropna().tolist()
                if str(val).strip() and str(val).strip() != "Any"
            }
        )
    return list(dict.fromkeys(policy_cats + existing_cats))


def _row_text(value: Any) -> str:
    """Return a clean stripped string for a DataFrame cell, treating NaN/None as ''."""
    if value is None or pd.isna(value):
        return ""
    return str(value).strip()


def call_llm_categoriser(
    merchant: str,
    description: str,
    amount_inr: float,
    allowed_categories: list[str],
) -> dict[str, Any]:
    """Safely call ``llm.categorise_claim_with_llm`` and normalize its response."""
    try:
        import llm  # type: ignore[import-not-found]
    except ImportError:
        return {
            "ok": False,
            "category": "",
            "error": "llm.py module is not available yet. You can still assign categories manually below.",
        }

    fn = getattr(llm, "categorise_claim_with_llm", None)
    if fn is None:
        return {
            "ok": False,
            "category": "",
            "error": "llm.categorise_claim_with_llm() is not defined in llm.py.",
        }

    try:
        raw = fn(merchant, description, float(amount_inr), allowed_categories)
    except Exception as exc:
        return {"ok": False, "category": "", "error": str(exc)}

    if isinstance(raw, dict):
        ok = bool(raw.get("ok", False))
        category = _row_text(raw.get("category"))
        error = _row_text(raw.get("error")) or "LLM returned an unsuccessful response."
    else:
        ok = bool(getattr(raw, "ok", False))
        category = _row_text(getattr(raw, "category", ""))
        error = _row_text(getattr(raw, "error", "")) or "LLM returned an unsuccessful response."

    if ok and not category:
        return {"ok": False, "category": "", "error": "LLM returned an empty category."}

    return {"ok": ok, "category": category, "error": error}


def render_ai_categorise_queue(claims_df: pd.DataFrame) -> None:
    """Render the AI Auto-Categorise & Reviewer Confirmation queue."""
    st.subheader("AI Auto-Categorise & Reviewer Confirmation")

    if claims_df.empty:
        st.caption("Load claims above to review any entries with missing categories.")
        return

    queue_df = claims_df[
        claims_df["category"].fillna("").astype(str).str.strip() == ""
    ].copy()

    if queue_df.empty:
        st.info("All loaded claims already have an original category. Nothing to auto-categorise.")
        return

    allowed_categories = get_category_options(claims_df)

    # Counts for summary and button states
    needs_llm_df = queue_df[
        queue_df["ai_category"].fillna("").astype(str).str.strip() == ""
    ]
    ai_suggested_df = queue_df[
        queue_df["category_source"].fillna("").astype(str).str.strip() == "ai"
    ]
    confirmed_count = int(
        (queue_df["category_source"].fillna("").astype(str).str.strip() == "reviewer").sum()
    )

    st.caption(
        f"Showing all **{len(queue_df)}** claim(s) whose original category was blank — "
        f"**{len(needs_llm_df)}** need AI suggestion, "
        f"**{len(ai_suggested_df)}** awaiting confirmation, "
        f"**{confirmed_count}** reviewer confirmed."
    )

    # Surface any failures persisted across the post-run rerun
    last_failures = st.session_state.get("llm_failures", [])
    if last_failures:
        items_html = "".join(
            f"<li><strong>{escape(fail['claim_id'])}</strong>: {escape(fail['error'])}</li>"
            for fail in last_failures
        )
        st.markdown(
            f"""
            <div class="ss-warn-banner" role="alert">
                <strong>Some claims could not be auto-categorised:</strong>
                <ul style="margin:0.35rem 0 0 1.2rem;padding:0;">{items_html}</ul>
                <div style="margin-top:0.3rem;">You can still select a category manually and click <strong>Confirm / Save</strong>.</div>
            </div>
            """,
            unsafe_allow_html=True,
        )

    btn_col1, btn_col2, _ = st.columns([1.4, 1.3, 2.3])

    with btn_col1:
        auto_clicked = st.button(
            f"Auto-Categorise Missing Claims ({len(needs_llm_df)})",
            type="primary",
            disabled=needs_llm_df.empty,
            use_container_width=True,
            help="Calls the LLM only for blank-category claims that do not already have ai_category cached in SQLite.",
        )

    with btn_col2:
        confirm_all_clicked = st.button(
            f"Confirm All AI Suggestions ({len(ai_suggested_df)})",
            disabled=ai_suggested_df.empty,
            use_container_width=True,
            help="Marks every row currently labeled 'AI Suggested' as 'Reviewer Confirmed'.",
        )

    if auto_clicked and not needs_llm_df.empty:
        total = len(needs_llm_df)
        progress_bar = st.progress(0, text=f"Starting AI categorisation for {total} claim(s)...")
        failures: list[dict[str, str]] = []
        succeeded = 0

        for idx, (_, row) in enumerate(needs_llm_df.iterrows(), start=1):
            claim_id = _row_text(row["claim_id"])
            merchant = _row_text(row["merchant"])
            description = _row_text(row["description"])
            amount_inr = 0.0 if pd.isna(row["amount_inr"]) else float(row["amount_inr"])

            progress_bar.progress(
                idx / total,
                text=f"Categorising {idx}/{total}: {claim_id} — {merchant}",
            )

            result = call_llm_categoriser(
                merchant=merchant,
                description=description,
                amount_inr=amount_inr,
                allowed_categories=allowed_categories,
            )

            if result["ok"]:
                suggested = result["category"]
                save_ai_category(claim_id, suggested)
                save_final_category(claim_id, suggested, "ai")
                # Clear stale widget state so the selectbox re-syncs from SQLite on rerun.
                st.session_state.pop(f"cat_select_{claim_id}", None)
                succeeded += 1
            else:
                failures.append({"claim_id": claim_id, "error": result["error"]})

        progress_bar.empty()
        st.session_state["llm_failures"] = failures
        st.session_state["llm_last_message"] = (
            f"Auto-categorised {succeeded} of {total} claim(s)."
            + (f" {len(failures)} failed." if failures else "")
        )
        st.rerun()

    if confirm_all_clicked and not ai_suggested_df.empty:
        for _, row in ai_suggested_df.iterrows():
            claim_id = _row_text(row["claim_id"])
            final_cat = _row_text(row["final_category"]) or _row_text(row["ai_category"])
            if final_cat:
                save_final_category(claim_id, final_cat, "reviewer")
                # Clear stale widget state so the selectbox re-syncs from SQLite on rerun.
                st.session_state.pop(f"cat_select_{claim_id}", None)
        st.session_state.pop("llm_failures", None)
        st.session_state["llm_last_message"] = (
            f"Confirmed {len(ai_suggested_df)} AI suggestion(s) as reviewer-verified."
        )
        st.rerun()

    last_message = st.session_state.pop("llm_last_message", None)
    if last_message:
        st.success(last_message)

    # Render each blank-category claim row with dropdown + Confirm / Save button
    for _, row in queue_df.iterrows():
        claim_id = _row_text(row["claim_id"])
        employee_name = _row_text(row["employee_name"])
        claim_date = _row_text(row["claim_date"])
        merchant = _row_text(row["merchant"])
        description = _row_text(row["description"])
        amount_str = format_inr(0 if pd.isna(row["amount_inr"]) else row["amount_inr"])
        ai_cat = _row_text(row["ai_category"])
        final_cat = _row_text(row["final_category"])
        source = _row_text(row["category_source"])

        if source == "reviewer" and final_cat:
            badge_label, badge_class = "Reviewer Confirmed", "ss-badge-reviewer"
        elif source == "ai" or (ai_cat and final_cat):
            badge_label, badge_class = "AI Suggested", "ss-badge-ai"
        else:
            badge_label, badge_class = "Unassigned", "ss-badge-unassigned"

        # Ensure pre-selected category is always present in dropdown options
        row_options = list(allowed_categories)
        default_cat = final_cat or ai_cat
        if default_cat and default_cat not in row_options:
            row_options.insert(0, default_cat)
        default_index = row_options.index(default_cat) if default_cat in row_options else None

        with st.container(border=True):
            info_col, badge_col, select_col, action_col = st.columns([3.2, 1.35, 1.75, 1.05])

            with info_col:
                st.markdown(
                    f"""
                    <div class="ss-queue-title">{escape(claim_id)} · {escape(merchant)} · {escape(amount_str)}</div>
                    <div class="ss-queue-meta">{escape(employee_name)} · {escape(claim_date)}</div>
                    <div class="ss-queue-desc">{escape(description)}</div>
                    """,
                    unsafe_allow_html=True,
                )

            with badge_col:
                st.markdown(
                    f'<div style="padding-top:0.5rem;"><span class="ss-badge {badge_class}">{badge_label}</span></div>',
                    unsafe_allow_html=True,
                )

            with select_col:
                selected_cat = st.selectbox(
                    label=f"Category for {claim_id}",
                    options=row_options,
                    index=default_index,
                    placeholder="Select category...",
                    key=f"cat_select_{claim_id}",
                    label_visibility="collapsed",
                )

            with action_col:
                if st.button(
                    "Confirm / Save",
                    key=f"confirm_btn_{claim_id}",
                    disabled=not selected_cat,
                    use_container_width=True,
                ):
                    if not selected_cat:
                        st.warning(f"Please select a category for {claim_id} before saving.")
                    else:
                        save_final_category(claim_id, selected_cat, "reviewer")
                        st.session_state.pop(f"cat_select_{claim_id}", None)
                        st.session_state["llm_last_message"] = (
                            f"Saved {claim_id} as '{selected_cat}' (Reviewer Confirmed)."
                        )
                        st.rerun()


# AI Auto-Categorise & Reviewer Confirmation queue
render_ai_categorise_queue(claims_df)
