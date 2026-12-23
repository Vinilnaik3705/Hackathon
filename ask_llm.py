import json
import pandas as pd
from ask_engine import extract_json, validate_plan
from Hackathon.llm_5 import call_llm


def build_planner_system_prompt(valid_values: dict) -> str:
    """Build the system prompt with exact allowed values from the dataset."""
    return f"""You are a query planner for an expense claims analyser called SpendSense.
Convert the user's question into a single JSON object. Do NOT do any math. Do NOT explain.

Output schema (return ONLY valid JSON):
{{
  "in_scope": true,
  "metric": "sum" | "count" | "avg",
  "group_by": null | "department" | "category" | "month" | "employee_name" | "payment_mode",
  "filters": {{
    "department": null | exact value from allowed departments,
    "category": null | exact value from allowed categories,
    "month": null | exact value from allowed months (YYYY-MM),
    "payment_mode": null | exact value from allowed payment modes
  }},
  "sort_order": "desc" | "asc",
  "top_n": null | integer (1-50)
}}

Allowed values:
- departments: {sorted(valid_values["department"])}
- categories: {sorted(valid_values["category"])}
- months: {sorted(valid_values["month"])}
- payment_modes: {sorted(valid_values["payment_mode"])}

Rules:
- If the question is NOT about expense claims data, set "in_scope": false.
- Map month names like "October" to the matching YYYY-MM value from the allowed months list.
- For "most" or "highest", use "sort_order": "desc", "top_n": 1.
- For "least" or "lowest", use "sort_order": "asc", "top_n": 1.
- For "top 5", use "sort_order": "desc", "top_n": 5.
"""


def generate_query_plan(question: str, valid_values: dict) -> tuple[dict | None, str | None]:
    """Call LLM to produce a validated JSON query plan, with 1 retry on bad JSON."""
    system_prompt = build_planner_system_prompt(valid_values)
    last_error = "Could not understand the question."

    for attempt in range(2):
        prompt = question if attempt == 0 else (
            f"Question: {question}\n"
            f"Your previous response had an error: {last_error}. "
            "Return ONLY a valid JSON object matching the schema."
        )
        try:
            raw = call_llm(prompt=prompt, system_prompt=system_prompt, json_mode=True)
            plan = extract_json(raw)
        except json.JSONDecodeError:
            last_error = "Invalid JSON returned by model."
            continue
        except Exception as exc:
            return None, f"LLM service error: {exc}"

        is_valid, reason = validate_plan(plan, valid_values)
        if is_valid:
            return plan, None

        # Do not retry if the question is simply out of scope
        if reason.startswith("Out of scope"):
            return None, reason

        last_error = reason

    return None, last_error


def explain_result(question: str, result: pd.DataFrame | float | int) -> str:
    """Write a short 1-sentence answer using ONLY the computed result."""
    if isinstance(result, pd.DataFrame):
        if result.empty:
            return "No claims match those filters."
        data_text = result.to_string(index=False)
    else:
        data_text = str(result)

    system_prompt = (
        "You explain computed expense claim results in ONE clear, concise sentence. "
        "Use Indian Rupees (₹). Use ONLY the exact numbers provided—never invent or recalculate."
    )
    prompt = f"User question: {question}\nComputed result:\n{data_text}"

    try:
        return call_llm(prompt=prompt, system_prompt=system_prompt, json_mode=False).strip()
    except Exception:
        # Safe fallback: still show the user we have the data even if the explanation call fails
        return "Here is the computed result from the expense claims data."