"""Shared OpenAI-compatible LLM client for SpendSense.

Used by:
- ``pages/1_Upload.py`` (AI auto-categorisation of blank-category claims)
- Member 5's Ask SpendSense module (structured JSON Q&A)

Provider switching between Google AI Studio (Gemini) and Groq only requires
updating ``LLM_API_KEY``, ``LLM_BASE_URL``, and ``LLM_MODEL`` in ``.env``.
"""

from __future__ import annotations

import json
import os
import re
from typing import Any, Callable

from dotenv import load_dotenv
from openai import (
    APIConnectionError,
    APITimeoutError,
    AuthenticationError,
    OpenAI,
    RateLimitError,
)

# Load .env once at import without overriding already-set environment variables.
load_dotenv(override=False)

ValidatorFn = Callable[[Any], tuple[bool, str]]

REQUEST_TIMEOUT_SECONDS = 15.0
_CODE_FENCE_RE = re.compile(r"^```(?:json)?\s*\n?(.*?)\n?\s*```$", re.DOTALL | re.IGNORECASE)


def _get_llm_config() -> tuple[str, str, str]:
    """Read LLM credentials and model configuration from the environment."""
    api_key = os.getenv("LLM_API_KEY", "").strip()
    base_url = os.getenv("LLM_BASE_URL", "").strip()
    model = os.getenv("LLM_MODEL", "").strip()
    return api_key, base_url, model


def _sanitize_error(message: str, api_key: str) -> str:
    """Ensure the API key never leaks into user-facing error messages."""
    text = str(message)
    if api_key and api_key in text:
        text = text.replace(api_key, "[REDACTED]")
    return text


def _strip_code_fences(raw_text: str) -> str:
    """Remove surrounding markdown code fences (e.g. ```json ... ```) if present."""
    cleaned = raw_text.strip()
    match = _CODE_FENCE_RE.match(cleaned)
    if match:
        return match.group(1).strip()
    return cleaned


def call_llm_json(
    system_prompt: str,
    user_prompt: str,
    validator: ValidatorFn | None = None,
    max_retries: int = 1,
) -> dict[str, Any]:
    """Call the configured OpenAI-compatible LLM and parse a validated JSON response.

    Returns a dictionary with keys:
    - ``ok`` (bool): True if the response parsed as JSON and passed ``validator``.
    - ``data`` (Any): Parsed JSON object on success, else ``None``.
    - ``error`` (str | None): Friendly error message on failure, else ``None``.

    Never raises an unhandled exception to the caller.
    """
    api_key, base_url, model = _get_llm_config()

    if not api_key:
        return {
            "ok": False,
            "data": None,
            "error": "LLM_API_KEY is not configured in .env.",
        }
    if not model:
        return {
            "ok": False,
            "data": None,
            "error": "LLM_MODEL is not configured in .env.",
        }

    try:
        client = OpenAI(
            api_key=api_key,
            base_url=base_url or None,
            timeout=REQUEST_TIMEOUT_SECONDS,
        )
    except Exception as exc:
        return {
            "ok": False,
            "data": None,
            "error": f"Could not initialize LLM client: {_sanitize_error(str(exc), api_key)}",
        }

    current_user_prompt = user_prompt
    last_error = "Model did not return valid JSON."

    for attempt in range(max_retries + 1):
        try:
            response = client.chat.completions.create(
                model=model,
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": current_user_prompt},
                ],
                temperature=0.0,
            )
            content = response.choices[0].message.content or ""
        except APITimeoutError:
            return {
                "ok": False,
                "data": None,
                "error": "The AI service timed out after 15 seconds. Please try again.",
            }
        except RateLimitError:
            return {
                "ok": False,
                "data": None,
                "error": "Rate limit reached (HTTP 429). Please wait a moment and try again.",
            }
        except AuthenticationError:
            return {
                "ok": False,
                "data": None,
                "error": "Authentication failed (HTTP 401). Please verify LLM_API_KEY and LLM_BASE_URL in .env.",
            }
        except APIConnectionError:
            return {
                "ok": False,
                "data": None,
                "error": "Could not connect to the AI provider. Check your network and LLM_BASE_URL.",
            }
        except Exception as exc:
            return {
                "ok": False,
                "data": None,
                "error": f"Unexpected AI error: {_sanitize_error(str(exc), api_key)}",
            }

        cleaned = _strip_code_fences(content)
        try:
            parsed = json.loads(cleaned)
        except (json.JSONDecodeError, TypeError) as exc:
            last_error = f"Invalid JSON response: {exc}"
        else:
            if validator is None:
                return {"ok": True, "data": parsed, "error": None}
            try:
                is_valid, err_msg = validator(parsed)
            except Exception as exc:
                is_valid, err_msg = False, f"Validator error: {exc}"
            if is_valid:
                return {"ok": True, "data": parsed, "error": None}
            last_error = err_msg or "JSON response failed validation."

        if attempt < max_retries:
            current_user_prompt = (
                f"{user_prompt}\n\n"
                f"Your previous response was rejected because: {last_error}\n"
                "Please reply ONLY with a valid JSON object matching the instructions."
            )

    return {
        "ok": False,
        "data": None,
        "error": last_error,
    }


def categorise_claim_with_llm(
    merchant: str,
    description: str,
    amount_inr: float,
    allowed_categories: list[str],
) -> dict[str, Any]:
    """Suggest an expense category strictly chosen from ``allowed_categories``.

    Returns:
    - ``{"ok": True, "category": "<exact category>", "error": None}`` on success.
    - ``{"ok": False, "category": None, "error": "<friendly message>"}`` on failure.
    """
    valid_options = [str(cat).strip() for cat in allowed_categories if str(cat).strip()]
    if not valid_options:
        return {
            "ok": False,
            "category": None,
            "error": "No allowed categories were provided for categorisation.",
        }

    allowed_set = set(valid_options)
    options_json = json.dumps(valid_options, ensure_ascii=False)

    system_prompt = (
        "You are an expense classification assistant for SpendSense. "
        "Classify the expense into EXACTLY one category from the allowed list. "
        "Never invent a new category or alter capitalization/spacing. "
        'Respond strictly with a JSON object in the format: {"category": "<exact match>"}.'
    )
    user_prompt = (
        f"Allowed categories: {options_json}\n"
        f"Merchant: {merchant}\n"
        f"Description: {description}\n"
        f"Amount (INR): {amount_inr}\n\n"
        'Return strictly: {"category": "<exact match from allowed categories>"}'
    )

    def _validate_category(parsed: Any) -> tuple[bool, str]:
        if not isinstance(parsed, dict):
            return False, 'Response must be a JSON object like {"category": "..."}.'
        category = parsed.get("category")
        if not isinstance(category, str) or not category.strip():
            return False, 'JSON must include a non-empty string field "category".'
        if category not in allowed_set:
            return (
                False,
                f"Category {category!r} is not an exact match in allowed_categories: {valid_options}.",
            )
        return True, ""

    result = call_llm_json(
        system_prompt=system_prompt,
        user_prompt=user_prompt,
        validator=_validate_category,
        max_retries=1,
    )

    if result["ok"]:
        return {
            "ok": True,
            "category": result["data"]["category"],
            "error": None,
        }

    return {
        "ok": False,
        "category": None,
        "error": result["error"],
    }
