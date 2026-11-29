"""Provider adapters that expose a shared Anthropic-style message interface."""
import os
from types import SimpleNamespace
from typing import Any, Dict, List, Optional

class _OpenAIMessages:
    def __init__(self, client: Any):
        self._client = client

    async def create(self, **kwargs: Any) -> Any:
        system = kwargs.pop("system", None)
        messages: List[Dict[str, Any]] = list(kwargs.pop("messages", []))
        if system:
            messages.insert(0, {"role": "system", "content": system})

        response = await self._client.chat.completions.create(
            messages=messages,
            **kwargs,
        )
        content = response.choices[0].message.content or ""
        return SimpleNamespace(
            content=[SimpleNamespace(type="text", text=content)]
        )


class LLMClient:
    """Keep existing callers compatible while supporting OpenAI chat completions."""

    def __init__(
        self,
        api_key: str,
        base_url: Optional[str] = None,
        api_format: str = "anthropic",
    ):
        api_format = api_format.strip().lower()
        if api_format == "anthropic":
            from anthropic import AsyncAnthropic

            kwargs: Dict[str, Any] = {"api_key": api_key}
            if base_url:
                kwargs["base_url"] = base_url
            client = AsyncAnthropic(**kwargs)
            self.messages = client.messages
        elif api_format == "openai":
            from openai import AsyncOpenAI

            kwargs = {"api_key": api_key}
            if base_url:
                kwargs["base_url"] = base_url
            client = AsyncOpenAI(**kwargs)
            self.messages = _OpenAIMessages(client)
        else:
            raise ValueError(
                f"不支持的 LLM_API_FORMAT: {api_format}，可选值为 anthropic 或 openai"
            )


def create_llm_client(
    api_key: str,
    base_url: Optional[str] = None,
    api_format: Optional[str] = None,
) -> LLMClient:
    """Create a configured LLM client, defaulting to Anthropic for compatibility."""
    return LLMClient(
        api_key=api_key,
        base_url=base_url,
        api_format=api_format or os.getenv("LLM_API_FORMAT", "anthropic"),
    )
