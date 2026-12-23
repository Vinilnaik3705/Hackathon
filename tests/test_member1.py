"""End-to-end verification tests for Member 1 deliverables.

Uses a temporary SQLite database and mocked LLM/policy modules so it never
touches ``spendsense.db`` or makes live API calls.
"""

from __future__ import annotations

import importlib.util
import os
from pathlib import Path
import re
import sys
import tempfile
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

import pandas as pd
from openai import APITimeoutError, RateLimitError

import db
import llm

REPO_ROOT = Path(__file__).resolve().parent.parent
CLAIMS_CSV = REPO_ROOT / "data" / "expense_claims.csv"
ALLOWED_CATEGORIES = [
    "Meals",
    "Travel - Local",
    "Hotel",
    "Travel - Air",
    "Internet & Phone",
    "Software & Subscriptions",
    "Office Supplies",
    "Client Entertainment",
]


def _make_llm_response(content: str) -> SimpleNamespace:
    return SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content=content))]
    )


def _make_sdk_exception(exc_cls: type[Exception], message: str = "simulated error") -> Exception:
    obj = exc_cls.__new__(exc_cls)
    Exception.__init__(obj, message)
    return obj


def _load_upload_module_isolated() -> ModuleType:
    """Import ``pages/1_Upload.py`` with Streamlit and DB calls stubbed out."""
    fake_st = MagicMock()
    fake_st.session_state = {}
    fake_st.file_uploader.return_value = None
    fake_st.button.return_value = False
    fake_st.columns.side_effect = lambda spec: [
        MagicMock() for _ in range(spec if isinstance(spec, int) else len(spec))
    ]
    fake_st.spinner.return_value.__enter__ = MagicMock(return_value=None)
    fake_st.spinner.return_value.__exit__ = MagicMock(return_value=False)
    fake_st.container.return_value.__enter__ = MagicMock(return_value=None)
    fake_st.container.return_value.__exit__ = MagicMock(return_value=False)

    upload_path = REPO_ROOT / "pages" / "1_Upload.py"
    spec = importlib.util.spec_from_file_location("upload_page_under_test", upload_path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)

    with (
        patch.dict(sys.modules, {"streamlit": fake_st}),
        patch.object(db, "init_db"),
        patch.object(db, "load_claims", return_value=pd.DataFrame()),
    ):
        spec.loader.exec_module(module)

    return module


class TestDatabaseIdempotency(unittest.TestCase):
    def setUp(self) -> None:
        fd, self.db_path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        os.remove(self.db_path)
        db.init_db(self.db_path)
        self.raw_df = pd.read_csv(CLAIMS_CSV)

    def tearDown(self) -> None:
        if os.path.exists(self.db_path):
            os.remove(self.db_path)

    def test_upsert_idempotency_and_preservation(self) -> None:
        # First import: 156 claims, 8 with blank final_category
        first = db.upsert_claims_df(self.raw_df, db_path=self.db_path)
        self.assertEqual(first, {"inserted": 156, "skipped": 0, "total": 156})

        loaded = db.load_claims(db_path=self.db_path)
        self.assertEqual(len(loaded), 156)
        blank_rows = loaded[loaded["final_category"].isna()]
        self.assertEqual(len(blank_rows), 8)

        # Save AI suggestion, reviewer override, and review decision
        ai_claim_id = "CLM1032"
        reviewer_claim_id = "CLM1072"
        db.save_ai_category(ai_claim_id, "Meals", db_path=self.db_path)
        db.save_final_category(ai_claim_id, "Meals", "ai", db_path=self.db_path)
        db.save_ai_category(reviewer_claim_id, "Meals", db_path=self.db_path)
        db.save_final_category(reviewer_claim_id, "Meals", "reviewer", db_path=self.db_path)
        db.save_review(reviewer_claim_id, "Flagged", "Over meal limit", db_path=self.db_path)

        # Re-upload exact same CSV: nothing inserted, nothing overwritten
        second = db.upsert_claims_df(self.raw_df, db_path=self.db_path)
        self.assertEqual(second, {"inserted": 0, "skipped": 156, "total": 156})

        after = db.load_claims(db_path=self.db_path).set_index("claim_id")
        self.assertEqual(after.loc[ai_claim_id, "ai_category"], "Meals")
        self.assertEqual(after.loc[ai_claim_id, "final_category"], "Meals")
        self.assertEqual(after.loc[ai_claim_id, "category_source"], "ai")

        self.assertEqual(after.loc[reviewer_claim_id, "ai_category"], "Meals")
        self.assertEqual(after.loc[reviewer_claim_id, "final_category"], "Meals")
        self.assertEqual(after.loc[reviewer_claim_id, "category_source"], "reviewer")

        reviews = db.get_reviews(db_path=self.db_path)
        self.assertEqual(len(reviews), 1)
        self.assertEqual(reviews.iloc[0]["claim_id"], reviewer_claim_id)
        self.assertEqual(reviews.iloc[0]["status"], "Flagged")
        self.assertEqual(reviews.iloc[0]["comment"], "Over meal limit")


class TestLLMFaultTolerance(unittest.TestCase):
    def test_missing_api_key(self) -> None:
        with patch.dict(os.environ, {"LLM_API_KEY": "", "LLM_MODEL": "test-model"}, clear=False):
            result = llm.categorise_claim_with_llm("Zomato", "Lunch", 340, ALLOWED_CATEGORIES)
        self.assertFalse(result["ok"])
        self.assertIsNone(result["category"])
        self.assertIn("LLM_API_KEY", result["error"])

    def test_malformed_json_retries_and_fails_cleanly(self) -> None:
        mock_client = MagicMock()
        mock_client.chat.completions.create.side_effect = [
            _make_llm_response("not valid json"),
            _make_llm_response("{broken"),
        ]
        with (
            patch.dict(os.environ, {"LLM_API_KEY": "dummy-key", "LLM_MODEL": "test-model"}, clear=False),
            patch.object(llm, "OpenAI", return_value=mock_client),
        ):
            result = llm.categorise_claim_with_llm("Zomato", "Lunch", 340, ALLOWED_CATEGORIES)

        self.assertFalse(result["ok"])
        self.assertIsNone(result["category"])
        self.assertIn("Invalid JSON", result["error"])
        self.assertEqual(mock_client.chat.completions.create.call_count, 2)

    def test_unlisted_category_rejected_and_retried(self) -> None:
        for bad_label in ("Entertainment", "Any"):
            mock_client = MagicMock()
            mock_client.chat.completions.create.side_effect = [
                _make_llm_response(f'{{"category": "{bad_label}"}}'),
                _make_llm_response(f'{{"category": "{bad_label}"}}'),
            ]
            with (
                patch.dict(os.environ, {"LLM_API_KEY": "dummy-key", "LLM_MODEL": "test-model"}, clear=False),
                patch.object(llm, "OpenAI", return_value=mock_client),
            ):
                result = llm.categorise_claim_with_llm("Swiggy", "Dinner", 1200, ALLOWED_CATEGORIES)

            self.assertFalse(result["ok"])
            self.assertIn("not an exact match", result["error"])
            self.assertEqual(mock_client.chat.completions.create.call_count, 2)

    def test_rate_limit_and_timeout_return_ok_false(self) -> None:
        for exc, expected_fragment in (
            (_make_sdk_exception(RateLimitError), "429"),
            (_make_sdk_exception(APITimeoutError), "timed out"),
        ):
            mock_client = MagicMock()
            mock_client.chat.completions.create.side_effect = exc
            with (
                patch.dict(os.environ, {"LLM_API_KEY": "dummy-key", "LLM_MODEL": "test-model"}, clear=False),
                patch.object(llm, "OpenAI", return_value=mock_client),
            ):
                result = llm.categorise_claim_with_llm("Uber", "Airport cab", 900, ALLOWED_CATEGORIES)

            self.assertFalse(result["ok"])
            self.assertIsNone(result["category"])
            self.assertIn(expected_fragment, result["error"])

    def test_valid_json_succeeds_first_try(self) -> None:
        mock_client = MagicMock()
        mock_client.chat.completions.create.return_value = _make_llm_response(
            '{"category": "Meals"}'
        )
        with (
            patch.dict(os.environ, {"LLM_API_KEY": "dummy-key", "LLM_MODEL": "test-model"}, clear=False),
            patch.object(llm, "OpenAI", return_value=mock_client),
        ):
            result = llm.categorise_claim_with_llm("Zomato", "Working lunch", 340, ALLOWED_CATEGORIES)

        self.assertEqual(result, {"ok": True, "category": "Meals", "error": None})
        self.assertEqual(mock_client.chat.completions.create.call_count, 1)


class TestPolicyIntegration(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.upload_mod = _load_upload_module_isolated()
        cls.claims_df = pd.read_csv(CLAIMS_CSV)

    def test_fallback_detects_exact_four_duplicates(self) -> None:
        with patch.dict(sys.modules, {"policy": None}):
            dup_count = self.upload_mod.count_duplicates(self.claims_df)
        self.assertEqual(dup_count, 4)

        # Confirm the exact 4 duplicate claim_ids flagged by the 4-field rule
        dup_keys = ["employee_id", "claim_date", "merchant", "amount_inr"]
        ordered = self.claims_df.sort_values("claim_id")
        first_ids = ordered.groupby(dup_keys, dropna=False)["claim_id"].transform("first")
        flagged_ids = sorted(ordered.loc[ordered["claim_id"] != first_ids, "claim_id"].tolist())
        self.assertEqual(flagged_ids, ["CLM1153", "CLM1154", "CLM1155", "CLM1156"])

    def test_hooks_into_policy_evaluate_policy_when_present(self) -> None:
        fake_policy = ModuleType("policy")

        def fake_eval_is_dup(df: pd.DataFrame) -> pd.DataFrame:
            out = df.copy()
            out["is_duplicate"] = [True, True, False] + [False] * (len(df) - 3)
            return out

        fake_policy.evaluate_policy = fake_eval_is_dup  # type: ignore[attr-defined]
        with patch.dict(sys.modules, {"policy": fake_policy}):
            self.assertEqual(self.upload_mod.count_duplicates(self.claims_df), 2)

        def fake_eval_flags(df: pd.DataFrame) -> pd.DataFrame:
            out = df.copy()
            out["flags"] = ["Duplicate of CLM1001"] * 3 + [""] * (len(df) - 3)
            return out

        fake_policy.evaluate_policy = fake_eval_flags  # type: ignore[attr-defined]
        with patch.dict(sys.modules, {"policy": fake_policy}):
            self.assertEqual(self.upload_mod.count_duplicates(self.claims_df), 3)


class TestSecretAndRepoHygiene(unittest.TestCase):
    def test_no_hardcoded_api_keys(self) -> None:
        # Build token prefixes dynamically so this test file does not match itself.
        prefixes = ("AI" + "za", "gsk" + "_", "sk" + "-")
        secret_pattern = re.compile(
            r"(?:" + "|".join(re.escape(p) for p in prefixes) + r")[A-Za-z0-9_\-]{6,}"
        )

        files_to_scan = list(REPO_ROOT.glob("*.py"))
        files_to_scan.extend((REPO_ROOT / "pages").glob("*.py"))
        files_to_scan.extend((REPO_ROOT / "scripts").glob("*.py"))
        files_to_scan.extend((REPO_ROOT / "tests").glob("*.py"))
        env_example = REPO_ROOT / ".env.example"
        if env_example.exists():
            files_to_scan.append(env_example)

        offenders: list[str] = []
        for path in files_to_scan:
            text = path.read_text(encoding="utf-8")
            match = secret_pattern.search(text)
            if match:
                offenders.append(f"{path.relative_to(REPO_ROOT)}: {match.group(0)[:8]}...")

        self.assertEqual(offenders, [], f"Potential hardcoded API keys found: {offenders}")

    def test_gitignore_excludes_env_and_db(self) -> None:
        gitignore_path = REPO_ROOT / ".gitignore"
        self.assertTrue(gitignore_path.exists(), ".gitignore is missing")
        lines = {
            line.strip()
            for line in gitignore_path.read_text(encoding="utf-8").splitlines()
            if line.strip() and not line.strip().startswith("#")
        }
        self.assertIn(".env", lines)
        self.assertIn("*.db", lines)


if __name__ == "__main__":
    unittest.main()
