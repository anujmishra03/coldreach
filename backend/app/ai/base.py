"""Configurable LLM provider interface and strict JSON parsing helpers."""

from __future__ import annotations

import json
import re
from typing import Protocol

import httpx

from backend.app.config import get_settings


class AIError(RuntimeError):
    """Provider unavailable, misconfigured, or returned invalid output."""


def extract_json_object(text: str) -> dict:
    """Parse a JSON object from an LLM response, stripping markdown fences/prose."""
    if not text:
        raise AIError("AI provider returned an empty response.")
    cleaned = text.strip()
    fence = re.search(r"```(?:json)?\s*(.*?)```", cleaned, re.DOTALL | re.IGNORECASE)
    if fence:
        cleaned = fence.group(1).strip()
    try:
        data = json.loads(cleaned)
        if isinstance(data, dict):
            return data
    except json.JSONDecodeError:
        pass
    start = cleaned.find("{")
    while start != -1:
        depth = 0
        in_string = False
        escape = False
        for i in range(start, len(cleaned)):
            ch = cleaned[i]
            if in_string:
                if escape:
                    escape = False
                elif ch == "\\":
                    escape = True
                elif ch == '"':
                    in_string = False
                continue
            if ch == '"':
                in_string = True
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    try:
                        data = json.loads(cleaned[start : i + 1])
                        if isinstance(data, dict):
                            return data
                    except json.JSONDecodeError:
                        break
        start = cleaned.find("{", start + 1)
    raise AIError("AI provider did not return valid structured JSON.")


class AIProvider(Protocol):
    name: str
    model: str

    def complete_json(self, system: str, user: str, max_tokens: int = 3000) -> dict:
        ...


class OpenAIProvider:
    name = "openai"

    def __init__(self, api_key: str | None = None, model: str | None = None, base_url: str | None = None):
        settings = get_settings()
        self.api_key = api_key or settings.openai_api_key
        self.model = model or settings.ai_model or "gpt-4o-mini"
        self.base_url = (base_url or settings.openai_base_url).rstrip("/")
        if not self.api_key:
            raise AIError("OPENAI_API_KEY is not configured.")

    def complete_json(self, system: str, user: str, max_tokens: int = 3000) -> dict:
        settings = get_settings()
        try:
            with httpx.Client(timeout=settings.ai_timeout_seconds) as client:
                resp = client.post(
                    f"{self.base_url}/chat/completions",
                    headers={"Authorization": f"Bearer {self.api_key}"},
                    json={
                        "model": self.model,
                        "temperature": settings.ai_temperature,
                        "max_tokens": max_tokens,
                        "response_format": {"type": "json_object"},
                        "messages": [
                            {"role": "system", "content": system},
                            {"role": "user", "content": user},
                        ],
                    },
                )
                resp.raise_for_status()
                body = resp.json()
                text = body["choices"][0]["message"]["content"]
                return extract_json_object(text)
        except (httpx.HTTPError, KeyError, IndexError, TypeError, ValueError) as exc:
            raise AIError(f"OpenAI request failed: {exc.__class__.__name__}") from exc


class AnthropicProvider:
    name = "anthropic"

    def __init__(self, api_key: str | None = None, model: str | None = None, base_url: str | None = None):
        settings = get_settings()
        self.api_key = api_key or settings.anthropic_api_key
        self.model = model or settings.ai_model or "claude-3-5-haiku-latest"
        self.base_url = (base_url or settings.anthropic_base_url).rstrip("/")
        if not self.api_key:
            raise AIError("ANTHROPIC_API_KEY is not configured.")

    def complete_json(self, system: str, user: str, max_tokens: int = 3000) -> dict:
        settings = get_settings()
        try:
            with httpx.Client(timeout=settings.ai_timeout_seconds) as client:
                resp = client.post(
                    f"{self.base_url}/messages",
                    headers={
                        "x-api-key": self.api_key,
                        "anthropic-version": "2023-06-01",
                        "content-type": "application/json",
                    },
                    json={
                        "model": self.model,
                        "max_tokens": max_tokens,
                        "system": system,
                        "messages": [{"role": "user", "content": user}],
                    },
                )
                resp.raise_for_status()
                body = resp.json()
                parts = body.get("content", [])
                text = "".join(p.get("text", "") for p in parts if isinstance(p, dict))
                return extract_json_object(text)
        except (httpx.HTTPError, KeyError, IndexError, TypeError, ValueError) as exc:
            raise AIError(f"Anthropic request failed: {exc.__class__.__name__}") from exc


def provider_from_credentials(name: str, api_key: str, model: str = "") -> AIProvider:
    name = (name or "").lower()
    if name == "openai":
        return OpenAIProvider(api_key=api_key, model=model or None)
    if name == "anthropic":
        return AnthropicProvider(api_key=api_key, model=model or None)
    raise AIError(f"Unsupported AI provider: {name}")


def get_provider(name: str | None = None) -> AIProvider | None:
    """Return configured provider (explicit campaign choice or server config), else None."""
    settings = get_settings()
    provider_name = (name or settings.ai_provider or "none").lower()
    if provider_name in {"none", "template"}:
        return None
    if provider_name == "openai":
        return OpenAIProvider() if settings.openai_api_key else None
    if provider_name == "anthropic":
        return AnthropicProvider() if settings.anthropic_api_key else None
    return None
