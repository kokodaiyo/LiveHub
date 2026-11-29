import os
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from core.llm_config import get_llm_config
from core.llm_client import LLMClient, _OpenAIMessages
from core.llm_utils import extract_text_content


class LLMConfigTests(unittest.TestCase):
    def test_reads_openai_compatible_provider_config(self):
        env = {
            "LLM_API_FORMAT": "openai",
            "LLM_API_KEY": "test-key",
            "LLM_BASE_URL": "https://aihubmix.com/v1",
            "LLM_MODEL": "deepseek-v4.1-flash-1017",
        }
        with patch.dict(os.environ, env, clear=True):
            cfg = get_llm_config()

        self.assertEqual(cfg["api_format"], "openai")
        self.assertEqual(cfg["api_key"], "test-key")
        self.assertEqual(cfg["base_url"], "https://aihubmix.com/v1")
        self.assertEqual(cfg["model"], "deepseek-v4.1-flash-1017")

    def test_keeps_legacy_anthropic_configuration(self):
        env = {
            "ANTHROPIC_API_KEY": "legacy-key",
            "ANTHROPIC_BASE_URL": "https://provider.example/anthropic",
            "ANTHROPIC_MODEL": "legacy-model",
        }
        with patch.dict(os.environ, env, clear=True):
            cfg = get_llm_config()

        self.assertEqual(cfg["api_format"], "anthropic")
        self.assertEqual(cfg["api_key"], "legacy-key")
        self.assertEqual(cfg["base_url"], "https://provider.example/anthropic")
        self.assertEqual(cfg["model"], "legacy-model")


class OpenAIMessageAdapterTests(unittest.IsolatedAsyncioTestCase):
    def test_selects_openai_client_with_provider_credentials(self):
        created = {}

        class FakeAsyncOpenAI:
            def __init__(self, **kwargs):
                created.update(kwargs)
                self.chat = SimpleNamespace(
                    completions=SimpleNamespace(create=None)
                )

        fake_openai = SimpleNamespace(AsyncOpenAI=FakeAsyncOpenAI)
        with patch.dict(sys.modules, {"openai": fake_openai}):
            client = LLMClient(
                api_key="era-key",
                base_url="https://aihubmix.com/v1",
                api_format="openai",
            )

        self.assertEqual(created, {
            "api_key": "era-key",
            "base_url": "https://aihubmix.com/v1",
        })
        self.assertIsInstance(client.messages, _OpenAIMessages)

    async def test_translates_system_prompt_and_normalizes_response(self):
        class FakeCompletions:
            async def create(self, **kwargs):
                self.kwargs = kwargs
                return SimpleNamespace(
                    choices=[
                        SimpleNamespace(
                            message=SimpleNamespace(content="adapter response")
                        )
                    ]
                )

        completions = FakeCompletions()
        client = SimpleNamespace(chat=SimpleNamespace(completions=completions))
        adapter = _OpenAIMessages(client)

        response = await adapter.create(
            model="deepseek-v4.1-flash-1017",
            max_tokens=128,
            system="system prompt",
            messages=[{"role": "user", "content": "hello"}],
        )

        self.assertEqual(
            completions.kwargs["messages"],
            [
                {"role": "system", "content": "system prompt"},
                {"role": "user", "content": "hello"},
            ],
        )
        self.assertEqual(extract_text_content(response.content), "adapter response")


if __name__ == "__main__":
    unittest.main()
