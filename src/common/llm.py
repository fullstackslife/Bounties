"""OpenAI-compatible LLM client with rules-only fallback."""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

from dotenv import load_dotenv

load_dotenv()


@dataclass
class LLMConfig:
    base_url: Optional[str]
    api_key: Optional[str]
    model: Optional[str]
    timeout_seconds: float = 120.0

    @property
    def enabled(self) -> bool:
        return bool(self.base_url and self.model)


def load_llm_config() -> LLMConfig:
    base = (os.getenv("LLM_BASE_URL") or "").strip() or None
    key = (os.getenv("LLM_API_KEY") or "").strip() or None
    model = (os.getenv("LLM_MODEL") or "").strip() or None
    timeout = float(os.getenv("LLM_TIMEOUT_SECONDS") or "120")
    return LLMConfig(base_url=base, api_key=key, model=model, timeout_seconds=timeout)


def read_prompt(path: Path | str) -> str:
    return Path(path).read_text(encoding="utf-8")


def extract_json(text: str) -> Any:
    """Parse JSON from model output, tolerating optional markdown fences."""
    text = text.strip()
    if not text:
        raise ValueError("empty LLM response")
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.DOTALL)
    if fence:
        return json.loads(fence.group(1))
    start = text.find("{")
    end = text.rfind("}")
    if start >= 0 and end > start:
        return json.loads(text[start : end + 1])
    raise ValueError("could not extract JSON from LLM response")


class LLMClient:
    def __init__(self, config: Optional[LLMConfig] = None):
        self.config = config or load_llm_config()

    @property
    def enabled(self) -> bool:
        return self.config.enabled

    def complete(self, system_prompt: str, user_prompt: str) -> str:
        if not self.enabled:
            raise RuntimeError("LLM is not configured; running rules-only mode")
        import httpx

        url = self.config.base_url.rstrip("/") + "/chat/completions"
        headers = {"Content-Type": "application/json"}
        if self.config.api_key:
            headers["Authorization"] = f"Bearer {self.config.api_key}"
        payload = {
            "model": self.config.model,
            "temperature": 0.2,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        with httpx.Client(timeout=self.config.timeout_seconds) as client:
            resp = client.post(url, headers=headers, json=payload)
            resp.raise_for_status()
            data = resp.json()
        return data["choices"][0]["message"]["content"]

    def complete_json(
        self,
        system_prompt: str,
        user_prompt: str,
        required_keys: list[str],
    ) -> tuple[Optional[dict[str, Any]], str, str]:
        """
        Call LLM and validate JSON. Retry once on failure.
        Returns (parsed_or_none, raw_text, status) where status is ok|failed.
        """
        raw = ""
        for _attempt in range(2):
            try:
                raw = self.complete(system_prompt, user_prompt)
                parsed = extract_json(raw)
                if not isinstance(parsed, dict):
                    raise ValueError("JSON root must be an object")
                missing = [k for k in required_keys if k not in parsed]
                if missing:
                    raise ValueError(f"missing keys: {missing}")
                return parsed, raw, "ok"
            except Exception:
                continue
        return None, raw, "failed"
