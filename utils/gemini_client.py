import os
import time
from google import genai
from google.genai import types
from tenacity import retry, stop_after_attempt, wait_exponential, retry_if_exception_type

DEFAULT_MODEL = "gemini-3.5-flash-lite"

_cache: dict[str, tuple[str, float]] = {}

def get_api_key():
    try:
        import streamlit as st
        return st.secrets.get("GEMINI_API_KEY", os.getenv("GEMINI_API_KEY", ""))
    except Exception:
        return os.getenv("GEMINI_API_KEY", "")

def is_rate_limit_error(exception):
    return "429" in str(exception) or "RESOURCE_EXHAUSTED" in str(exception)

@retry(
    stop=stop_after_attempt(2),
    wait=wait_exponential(multiplier=1, min=30, max=120),
    retry=retry_if_exception_type(Exception),
    reraise=True
)
def generate_with_retry(prompt: str, model: str = DEFAULT_MODEL) -> str:
    api_key = get_api_key()
    client = genai.Client(api_key=api_key)
    response = client.models.generate_content(
        model=model,
        contents=prompt
    )
    return response.text

def safe_generate(prompt: str, fallback: str = "", model: str = DEFAULT_MODEL) -> str:
    now = time.time()
    cached = _cache.get(prompt)
    if cached:
        result, timestamp = cached
        if now - timestamp < 60:
            return result

    try:
        result = generate_with_retry(prompt, model)
        _cache[prompt] = (result, time.time())
        return result
    except Exception as e:
        error_str = str(e)
        if "429" in error_str or "RESOURCE_EXHAUSTED" in error_str:
            time.sleep(30)
            try:
                result = generate_with_retry(prompt, model)
                _cache[prompt] = (result, time.time())
                return result
            except:
                return fallback if fallback else "⏳ Gemini şu an meşgul, lütfen birkaç saniye bekleyip tekrar deneyin."
        return fallback if fallback else f"Yanıt üretilemiyor: {error_str[:100]}"

def generate_structured(prompt: str, schema, model: str = DEFAULT_MODEL):
    """Yanıtı verilen Pydantic şemasıyla döndürür. Beklemeden tek deneme yapar; hata çağırana iletilir."""
    client = genai.Client(api_key=get_api_key(), http_options=types.HttpOptions(timeout=10_000))
    response = client.models.generate_content(
        model=model,
        contents=prompt,
        config=types.GenerateContentConfig(
            temperature=0, response_mime_type="application/json", response_schema=schema
        )
    )
    return schema.model_validate_json(response.text)
