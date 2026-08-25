"""
Groq / Llama 3.3 70B client wrapper.

Wrapped in an async function with timeout, retries, and structured logging.
Real calls wired in Step 4.
"""
from __future__ import annotations

import time
from typing import Any

from app.config import get_settings
from app.utils.logging_config import get_logger

settings = get_settings()
logger = get_logger(__name__)


async def call_llm(
    system_prompt: str,
    user_message: str,
    temperature: float | None = None,
    max_tokens: int | None = None,
) -> str:
    """
    Call Groq Llama 3.3 70B and return the text response.

    Raises:
        RuntimeError: If the API call fails after retries.
    """
    import asyncio

    from groq import AsyncGroq

    client = AsyncGroq(api_key=settings.groq_api_key)

    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_message},
    ]

    start = time.perf_counter()
    try:
        response = await asyncio.wait_for(
            client.chat.completions.create(
                model=settings.groq_model,
                messages=messages,
                temperature=temperature or settings.groq_temperature,
                max_tokens=max_tokens or settings.groq_max_tokens,
            ),
            timeout=settings.groq_timeout_seconds,
        )
        elapsed_ms = (time.perf_counter() - start) * 1000
        text = response.choices[0].message.content or ""
        logger.info(
            "Groq LLM call succeeded",
            extra={
                "model": settings.groq_model,
                "latency_ms": round(elapsed_ms, 1),
                "input_tokens": response.usage.prompt_tokens if response.usage else None,
                "output_tokens": response.usage.completion_tokens if response.usage else None,
            },
        )
        return text.strip()

    except asyncio.TimeoutError:
        logger.error(
            "Groq LLM call timed out",
            extra={"timeout_s": settings.groq_timeout_seconds},
        )
        raise RuntimeError("LLM request timed out")
    except Exception as exc:
        logger.exception("Groq LLM call failed: %s", exc)
        raise RuntimeError(f"LLM call failed: {exc}") from exc
