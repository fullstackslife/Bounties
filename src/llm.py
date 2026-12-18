"""Compatibility re-export. Canonical LLM client lives in src.common.llm."""

from src.common.llm import LLMClient, LLMConfig, extract_json, load_llm_config, read_prompt

__all__ = [
    "LLMClient",
    "LLMConfig",
    "extract_json",
    "load_llm_config",
    "read_prompt",
]
