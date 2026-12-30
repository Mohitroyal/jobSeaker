"""Unified LLM JSON client with Groq primary and Gemini fallback."""

from __future__ import annotations

import json
import os
import re
from typing import Any

import httpx


class LLMError(RuntimeError):
    """Raised when all configured LLM providers fail."""


def _extract_json(text: str) -> dict[str, Any]:
    cleaned = text.strip()
    fence_match = re.search(r"```(?:json)?\s*([\s\S]*?)```", cleaned, re.IGNORECASE)
    if fence_match:
        cleaned = fence_match.group(1).strip()

    try:
        parsed = json.loads(cleaned)
        if isinstance(parsed, dict):
            return parsed
        return {"result": parsed}
    except json.JSONDecodeError:
        brace_start = cleaned.find("{")
        brace_end = cleaned.rfind("}")
        if brace_start != -1 and brace_end > brace_start:
            parsed = json.loads(cleaned[brace_start : brace_end + 1])
            if isinstance(parsed, dict):
                return parsed
        raise


class LLMClient:
    """Calls Groq (OpenAI-compatible) or Gemini and returns strict JSON dicts."""

    def __init__(
        self,
        *,
        groq_api_key: str | None = None,
        groq_model: str | None = None,
        gemini_api_key: str | None = None,
        gemini_model: str | None = None,
        timeout: float = 45.0,
    ) -> None:
        self.groq_api_key = groq_api_key if groq_api_key is not None else os.getenv("GROQ_API_KEY", "").strip()
        self.groq_model = groq_model or os.getenv("GROQ_MODEL", "qwen/qwen3.8-27b").strip()
        self.gemini_api_key = (
            gemini_api_key if gemini_api_key is not None else os.getenv("GEMINI_API_KEY", "").strip()
        )
        self.gemini_model = gemini_model or os.getenv("GEMINI_MODEL", "gemini-2.5-flash").strip()
        self.timeout = timeout

    def is_configured(self) -> bool:
        return bool(self.groq_api_key or self.gemini_api_key)

    def complete_json(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.1,
    ) -> dict[str, Any]:
        errors: list[str] = []

        if self.groq_api_key:
            models = [self.groq_model]
            if self.groq_model != "llama-3.3-70b-versatile":
                models.append("llama-3.3-70b-versatile")
            for model in models:
                try:
                    return self._call_groq(
                        model=model,
                        system_prompt=system_prompt,
                        user_prompt=user_prompt,
                        temperature=temperature,
                    )
                except Exception as exc:
                    errors.append(f"Groq({model}): {exc}")

        if self.gemini_api_key:
            try:
                return self._call_gemini(
                    system_prompt=system_prompt,
                    user_prompt=user_prompt,
                    temperature=temperature,
                )
            except Exception as exc:
                errors.append(f"Gemini({self.gemini_model}): {exc}")

        if not errors:
            raise LLMError("No LLM API key configured (set GROQ_API_KEY or GEMINI_API_KEY in .env).")
        raise LLMError(" | ".join(errors))

    def _call_groq(
        self,
        *,
        model: str,
        system_prompt: str,
        user_prompt: str,
        temperature: float,
    ) -> dict[str, Any]:
        url = "https://api.groq.com/openai/v1/chat/completions"
        headers = {
            "Authorization": f"Bearer {self.groq_api_key}",
            "Content-Type": "application/json",
        }
        payload = {
            "model": model,
            "temperature": temperature,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        with httpx.Client(timeout=self.timeout) as client:
            resp = client.post(url, headers=headers, json=payload)
            resp.raise_for_status()
            data = resp.json()
        content = data["choices"][0]["message"]["content"]
        return _extract_json(content)

    def _call_gemini(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        temperature: float,
    ) -> dict[str, Any]:
        url = (
            f"https://generativelanguage.googleapis.com/v1beta/models/"
            f"{self.gemini_model}:generateContent?key={self.gemini_api_key}"
        )
        payload = {
            "systemInstruction": {"parts": [{"text": system_prompt}]},
            "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
            "generationConfig": {
                "temperature": temperature,
                "responseMimeType": "application/json",
            },
        }
        with httpx.Client(timeout=self.timeout) as client:
            resp = client.post(url, json=payload)
            resp.raise_for_status()
            data = resp.json()
        content = data["candidates"][0]["content"]["parts"][0]["text"]
        return _extract_json(content)
