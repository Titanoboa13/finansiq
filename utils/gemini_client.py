import logging
import os
import time

import httpx
from google import genai
from google.genai import errors, types
from tenacity import retry, retry_if_exception, stop_after_attempt, wait_fixed

DEFAULT_MODEL = "gemini-3.5-flash-lite"
REQUEST_TIMEOUT_MS = 30_000

logger = logging.getLogger(__name__)

_cache: dict[str, tuple[str, float]] = {}

def get_api_key():
    try:
        import streamlit as st
        return st.secrets.get("GEMINI_API_KEY", os.getenv("GEMINI_API_KEY", ""))
    except Exception:
        return os.getenv("GEMINI_API_KEY", "")

def is_rate_limit_error(exception) -> bool:
    return isinstance(exception, errors.APIError) and exception.code == 429

def is_temporary_error(exception) -> bool:
    """Yeniden denemenin işe yarayabileceği hatalar; geçersiz anahtar gibi hatalar hemen iletilir."""
    if isinstance(exception, errors.APIError):
        return exception.code in (429, 500, 502, 503, 504)
    return isinstance(exception, httpx.ConnectError)

def _retry_wait(retry_state) -> int:
    """Kota aşımında 10 sn, diğer geçici hatalarda önce 2 sonra 4 sn bekler."""
    if is_rate_limit_error(retry_state.outcome.exception()):
        return 10
    return 2 ** retry_state.attempt_number

@retry(
    stop=stop_after_attempt(3),
    wait=_retry_wait,
    retry=retry_if_exception(is_temporary_error),
    reraise=True
)
def generate_with_retry(prompt: str, model: str = DEFAULT_MODEL) -> str:
    client = genai.Client(
        api_key=get_api_key(), http_options=types.HttpOptions(timeout=REQUEST_TIMEOUT_MS)
    )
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
        logger.warning("Gemini yanıtı alınamadı: %s", type(e).__name__)
        if fallback:
            return fallback
        if is_temporary_error(e):
            return "⏳ Gemini şu an meşgul, lütfen birkaç saniye bekleyip tekrar deneyin."
        return f"Yanıt üretilemiyor: {str(e)[:100]}"

@retry(
    stop=stop_after_attempt(2),
    wait=wait_fixed(2),
    retry=retry_if_exception(is_temporary_error),
    reraise=True
)
def generate_structured(prompt: str, schema, model: str = DEFAULT_MODEL):
    """Yanıtı verilen Pydantic şemasıyla döndürür. Geçici hatada bir kez daha dener; hata çağırana iletilir."""
    client = genai.Client(api_key=get_api_key(), http_options=types.HttpOptions(timeout=10_000))
    response = client.models.generate_content(
        model=model,
        contents=prompt,
        config=types.GenerateContentConfig(
            temperature=0, response_mime_type="application/json", response_schema=schema
        )
    )
    return schema.model_validate_json(response.text)
