"""Environment-based configuration for external LLM providers."""
import os
from typing import Any, Dict


def get_llm_config() -> Dict[str, Any]:
    api_key = os.getenv("LLM_API_KEY", "").strip() or os.getenv("ANTHROPIC_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("未设置 LLM_API_KEY（兼容旧配置 ANTHROPIC_API_KEY）")

    api_format = os.getenv("LLM_API_FORMAT", "anthropic").strip().lower()
    if api_format not in {"anthropic", "openai"}:
        raise ValueError("LLM_API_FORMAT 仅支持 anthropic 或 openai")

    config: Dict[str, Any] = {
        "api_key": api_key,
        "model": os.getenv("LLM_MODEL", "").strip()
        or os.getenv("ANTHROPIC_MODEL", "claude-3-5-sonnet-20241022").strip(),
        "api_format": api_format,
    }
    base_url = os.getenv("LLM_BASE_URL", "").strip() or os.getenv("ANTHROPIC_BASE_URL", "").strip()
    if base_url:
        config["base_url"] = base_url
    return config
