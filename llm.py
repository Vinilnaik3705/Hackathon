import os
import time
from dotenv import load_dotenv
from openai import OpenAI

load_dotenv()

GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai/"
GROQ_BASE_URL = "https://api.groq.com/openai/v1"


def _make_client(api_key: str, base_url: str) -> OpenAI:
    """Create an OpenAI-compatible client with a safe timeout."""
    return OpenAI(api_key=api_key, base_url=base_url, timeout=20.0)


def _call_provider(
    client: OpenAI,
    model: str,
    prompt: str,
    system_prompt: str,
    json_mode: bool,
) -> str:
    """Send a single chat completion request at temperature=0."""
    messages = []
    if system_prompt:
        messages.append({"role": "system", "content": system_prompt})
    messages.append({"role": "user", "content": prompt})

    kwargs = {
        "model": model,
        "messages": messages,
        "temperature": 0,
    }
    if json_mode:
        kwargs["response_format"] = {"type": "json_object"}

    response = client.chat.completions.create(**kwargs)
    return response.choices[0].message.content or ""


def call_llm(prompt: str, system_prompt: str = "", json_mode: bool = True) -> str:
    """Call Gemini first (with 1 retry on 429/503), then fall back to Groq."""
    gemini_key = os.getenv("GEMINI_API_KEY")
    gemini_model = os.getenv("GEMINI_MODEL", "gemini-3.8-flash")
    groq_key = os.getenv("GROQ_API_KEY")
    groq_model = os.getenv("GROQ_MODEL", "openai/gpt-oss-120b")

    last_error = None

    # 1. Try Primary: Gemini
    if gemini_key:
        client = _make_client(gemini_key, GEMINI_BASE_URL)
        for attempt in range(2):
            try:
                return _call_provider(client, gemini_model, prompt, system_prompt, json_mode)
            except Exception as exc:
                last_error = exc
                err_str = str(exc)
                # Retry once with a 2-second wait on temporary overload (503) or rate limit (429)
                if attempt == 0 and ("503" in err_str or "429" in err_str):
                    time.sleep(2)
                    continue
                break

    # 2. Try Backup: Groq
    if groq_key:
        client = _make_client(groq_key, GROQ_BASE_URL)
        try:
            return _call_provider(client, groq_model, prompt, system_prompt, json_mode)
        except Exception as exc:
            last_error = exc

    raise RuntimeError(f"All configured LLM providers failed. Last error: {last_error}")