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
    """Call shared LLM_* config first, then fall back to Gemini and Groq."""
    providers = []

    shared_key = os.getenv("LLM_API_KEY", "").strip()
    if shared_key:
        providers.append((
            shared_key,
            os.getenv("LLM_BASE_URL", GROQ_BASE_URL).strip(),
            os.getenv("LLM_MODEL", "openai/gpt-oss-20b").strip(),
        ))

    gemini_key = os.getenv("GEMINI_API_KEY", "").strip()
    if gemini_key:
        providers.append((
            gemini_key,
            GEMINI_BASE_URL,
            os.getenv("GEMINI_MODEL", "gemini-2.0-flash").strip(),
        ))

    groq_key = os.getenv("GROQ_API_KEY", "").strip()
    if groq_key:
        providers.append((
            groq_key,
            GROQ_BASE_URL,
            os.getenv("GROQ_MODEL", "openai/gpt-oss-20b").strip(),
        ))

    if not providers:
        raise RuntimeError("No LLM API key configured in .env (set LLM_API_KEY).")

    last_error = None
    for api_key, base_url, model in providers:
        client = _make_client(api_key, base_url)
        for attempt in range(2):
            try:
                return _call_provider(client, model, prompt, system_prompt, json_mode)
            except Exception as exc:
                err_str = str(exc).replace(api_key, "[REDACTED]")
                last_error = err_str
                if attempt == 0 and ("503" in err_str or "429" in err_str):
                    time.sleep(2)
                    continue
                break

    raise RuntimeError(f"All configured LLM providers failed. Last error: {last_error}")