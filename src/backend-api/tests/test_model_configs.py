from __future__ import annotations

import unittest
from types import SimpleNamespace

from app.services.model_configs import (
    default_base_url_for_provider,
    normalize_provider_code,
    resolve_model_api_key,
    resolve_model_base_url,
)


class ModelConfigProviderTests(unittest.TestCase):
    def test_deepseek_alias_maps_to_openai_compatible(self) -> None:
        self.assertEqual("openai-compatible", normalize_provider_code("deepseek"))
        self.assertEqual("openai-compatible", normalize_provider_code("openai"))

    def test_deepseek_defaults_are_used_for_openai_compatible_provider(self) -> None:
        settings = SimpleNamespace(
            default_model_provider="openai-compatible",
            default_model_name="deepseek-v4-flash",
            deepseek_base_url="https://api.deepseek.com/v1",
            deepseek_api_key="sk-test-deepseek",
            qwen_base_url="https://dashscope.aliyuncs.com/compatible-mode/v1",
            qwen_api_key="sk-test-qwen",
            gemini_base_url="https://generativelanguage.googleapis.com/v1beta",
            gemini_api_key=None,
        )
        model = SimpleNamespace(provider_code="deepseek", api_key_encrypted=None)

        self.assertEqual(
            "https://api.deepseek.com/v1",
            default_base_url_for_provider("deepseek", settings),
        )
        self.assertEqual("sk-test-deepseek", resolve_model_api_key(model, settings))
        self.assertEqual("https://api.deepseek.com/v1", resolve_model_base_url(model, settings))

    def test_qwen_fallback_key_and_base_url_are_detected(self) -> None:
        settings = SimpleNamespace(
            default_model_provider="openai-compatible",
            default_model_name="deepseek-v4-flash",
            deepseek_base_url="https://api.deepseek.com/v1",
            deepseek_api_key="sk-test-deepseek",
            qwen_base_url="https://dashscope.aliyuncs.com/compatible-mode/v1",
            qwen_api_key="sk-test-qwen",
            gemini_base_url="https://generativelanguage.googleapis.com/v1beta",
            gemini_api_key=None,
        )
        model = SimpleNamespace(
            provider_code="openai-compatible",
            model_name="qwen-plus",
            api_base_url="https://dashscope.aliyuncs.com/compatible-mode/v1",
            api_key_encrypted=None,
        )

        self.assertEqual(
            "https://dashscope.aliyuncs.com/compatible-mode/v1",
            default_base_url_for_provider("qwen", settings),
        )
        self.assertEqual("sk-test-qwen", resolve_model_api_key(model, settings))


if __name__ == "__main__":
    unittest.main()
