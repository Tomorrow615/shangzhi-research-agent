from __future__ import annotations

import base64
import hashlib
import hmac
import json
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from sqlalchemy import update
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.models import ModelConfig
from app.services.gemini_api import (
    build_text_content,
    call_gemini_generate_content,
    call_gemini_generate_content_raw,
    extract_text_from_response,
)


PROVIDER_GEMINI = "gemini"
PROVIDER_OPENAI_COMPATIBLE = "openai-compatible"


def mask_secret(secret: str | None) -> str | None:
    if not secret:
        return None
    if len(secret) <= 8:
        return "*" * len(secret)
    return f"{secret[:4]}{'*' * max(len(secret) - 8, 8)}{secret[-4:]}"


def normalize_provider_code(value: str) -> str:
    normalized = value.strip().lower().replace("_", "-")
    if normalized in {"openai", "openai-compatible", "deepseek", "qwen", "zhipu", "packy"}:
        return PROVIDER_OPENAI_COMPATIBLE if normalized != PROVIDER_GEMINI else normalized
    if normalized == PROVIDER_GEMINI:
        return PROVIDER_GEMINI
    return normalized


def default_base_url_for_provider(provider_code: str, settings: Settings) -> str | None:
    provider_alias = provider_code.strip().lower().replace("_", "-")
    if provider_alias in {"qwen", "dashscope", "tongyi"}:
        return settings.qwen_base_url
    if provider_alias == "packy":
        return getattr(settings, "packy_base_url", "https://www.packyapi.com/v1")
    if provider_alias == "deepseek":
        return settings.deepseek_base_url
    provider = normalize_provider_code(provider_code)
    if provider == PROVIDER_GEMINI:
        return settings.gemini_base_url
    if provider == PROVIDER_OPENAI_COMPATIBLE:
        return settings.deepseek_base_url or "https://api.openai.com/v1"
    return None


def encrypt_api_key(secret: str | None, settings: Settings) -> str | None:
    """Lightweight reversible storage for demo use.

    This is not enterprise-grade KMS encryption, but prevents accidental cleartext
    exposure in database browsing and keeps API responses masked.
    """
    if not secret:
        return None
    key = hashlib.sha256(settings.jwt_secret.encode("utf-8")).digest()
    raw = secret.encode("utf-8")
    cipher = bytes(byte ^ key[index % len(key)] for index, byte in enumerate(raw))
    mac = hmac.new(key, raw, hashlib.sha256).digest()[:12]
    return base64.urlsafe_b64encode(mac + cipher).decode("utf-8")


def decrypt_api_key(value: str | None, settings: Settings) -> str | None:
    if not value:
        return None
    try:
        decoded = base64.urlsafe_b64decode(value.encode("utf-8"))
        mac = decoded[:12]
        cipher = decoded[12:]
        key = hashlib.sha256(settings.jwt_secret.encode("utf-8")).digest()
        raw = bytes(byte ^ key[index % len(key)] for index, byte in enumerate(cipher))
        expected_mac = hmac.new(key, raw, hashlib.sha256).digest()[:12]
        if not hmac.compare_digest(mac, expected_mac):
            return None
        return raw.decode("utf-8")
    except Exception:
        return None


def resolve_model_api_key(model: ModelConfig | None, settings: Settings) -> str | None:
    if getattr(settings, "local_db", None):
        if (settings.local_deepseek and model is not None
                and model.provider_code == PROVIDER_OPENAI_COMPATIBLE
                and model.model_name == settings.deepseek_model_name
                and model.api_base_url == settings.deepseek_base_url):
            return settings.deepseek_api_key
        return None
    if model is None:
        if normalize_provider_code(settings.default_model_provider) == PROVIDER_OPENAI_COMPATIBLE:
            default_model_name = (settings.default_model_name or "").lower()
            if "gemini" in default_model_name:
                return (
                    getattr(settings, "packy_api_key", None)
                    or settings.deepseek_api_key
                    or settings.qwen_api_key
                    or settings.gemini_api_key
                )
            if default_model_name.startswith("qwen"):
                return settings.qwen_api_key or settings.deepseek_api_key or settings.gemini_api_key
            return settings.deepseek_api_key or settings.qwen_api_key or settings.gemini_api_key
        return settings.gemini_api_key or settings.deepseek_api_key or settings.qwen_api_key
    decrypted = decrypt_api_key(getattr(model, "api_key_encrypted", None), settings)
    if decrypted:
        return decrypted
    if normalize_provider_code(getattr(model, "provider_code", "")) == PROVIDER_GEMINI:
        return settings.gemini_api_key
    if normalize_provider_code(getattr(model, "provider_code", "")) == PROVIDER_OPENAI_COMPATIBLE:
        model_name = str(getattr(model, "model_name", "") or "").lower()
        api_base_url = str(getattr(model, "api_base_url", "") or "").lower()
        if "packyapi.com" in api_base_url or model_name.startswith("gemini-3") or "gemini" in model_name:
            return getattr(settings, "packy_api_key", None) or settings.deepseek_api_key or settings.qwen_api_key
        if model_name.startswith("qwen") or "dashscope.aliyuncs.com" in api_base_url:
            return settings.qwen_api_key or settings.deepseek_api_key
        if model_name.startswith("deepseek") or "deepseek.com" in api_base_url:
            return settings.deepseek_api_key or settings.qwen_api_key
        return settings.deepseek_api_key or settings.qwen_api_key
    return None


def resolve_model_base_url(model: ModelConfig | None, settings: Settings) -> str:
    if model is None:
        if normalize_provider_code(settings.default_model_provider) == PROVIDER_OPENAI_COMPATIBLE:
            if "gemini" in (settings.default_model_name or "").lower():
                return (
                    getattr(settings, "packy_base_url", None)
                    or settings.deepseek_base_url
                    or settings.gemini_base_url
                )
            if (settings.default_model_name or "").lower().startswith("qwen"):
                return settings.qwen_base_url or settings.deepseek_base_url or settings.gemini_base_url
            return settings.deepseek_base_url or settings.gemini_base_url
        return settings.gemini_base_url
    return (
        getattr(model, "api_base_url", None)
        or default_base_url_for_provider(getattr(model, "provider_code", ""), settings)
        or settings.gemini_base_url
    )


def merge_generation_config(model: ModelConfig | None, *, temperature: float, max_tokens: int) -> tuple[float, int]:
    config = model.config_json if model is not None and isinstance(model.config_json, dict) else {}
    resolved_temperature = config.get("temperature", temperature)
    resolved_max_tokens = config.get("max_output_tokens", config.get("max_tokens", max_tokens))
    try:
        temperature_value = float(resolved_temperature)
    except (TypeError, ValueError):
        temperature_value = temperature
    try:
        max_tokens_value = int(resolved_max_tokens)
    except (TypeError, ValueError):
        max_tokens_value = max_tokens
    return temperature_value, max_tokens_value


def make_runtime_settings_for_model(settings: Settings, model: ModelConfig | None) -> Any:
    class RuntimeSettings:
        pass

    runtime = RuntimeSettings()
    runtime.gemini_api_key = resolve_model_api_key(model, settings)
    runtime.gemini_base_url = resolve_model_base_url(model, settings)
    runtime.gemini_timeout_seconds = settings.gemini_timeout_seconds
    runtime.gemini_google_search_enabled = settings.gemini_google_search_enabled
    runtime.gemini_model_name = model.model_name if model is not None else settings.gemini_model_name
    return runtime


def request_chat_message(settings, model, messages, *, temperature, max_tokens, tool=None,
                         tools=None, tool_choice="auto", json_output=False, usage=None):
    """Shared OpenAI-compatible transport for text and bounded tool calls."""
    api_key = resolve_model_api_key(model, settings)
    if not api_key:
        raise RuntimeError("OpenAI-compatible model API key is not configured.")
    base_url = resolve_model_base_url(model, settings).rstrip("/")
    endpoint = f"{base_url}/chat/completions"
    payload = {
        "model": model.model_name,
        "messages": messages,
        "temperature": temperature,
        "max_tokens": max_tokens,
    }
    if getattr(settings, "local_deepseek", False) and "deepseek.com" in base_url:
        payload["thinking"] = {"type": "disabled"}
    if tool is not None:
        payload["tools"] = [tool]
        payload["tool_choice"] = {"type": "function", "function": {"name": tool["function"]["name"]}}
    elif tools:
        payload.update(tools=tools, tool_choice=tool_choice)
    if json_output:
        payload["response_format"] = {"type": "json_object"}
    request = Request(
        endpoint,
        method="POST",
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": "Mozilla/5.0 (compatible; ShangZhi-Research-Agent/2.0)",
        },
        data=json.dumps(payload).encode("utf-8"),
    )
    try:
        with urlopen(request, timeout=settings.gemini_timeout_seconds) as response:
            response_payload = json.loads(response.read().decode("utf-8"))
    except HTTPError as error:  # pragma: no cover - network path
        raise RuntimeError(
            f"OpenAI-compatible request failed with status {error.code}"
        ) from error
    except URLError as error:  # pragma: no cover - network path
        raise RuntimeError(f"OpenAI-compatible request failed: {error.reason}") from error

    if not isinstance(response_payload, dict):
        raise ValueError("Expected a JSON object from chat completion.")
    if usage is not None:
        counts = response_payload.get("usage") or {}
        if not isinstance(counts, dict):
            raise ValueError("Malformed token usage.")
        for key in ("prompt_tokens", "completion_tokens"):
            usage[key] = int(counts.get(key) or 0)
    choices = response_payload.get("choices") or []
    if not choices:
        raise RuntimeError("OpenAI-compatible response did not include choices.")
    if not isinstance(choices, list) or not isinstance(choices[0], dict):
        raise ValueError("Malformed chat completion choices.")
    message = choices[0].get("message")
    if not isinstance(message, dict):
        raise ValueError("Malformed chat completion message.")
    return message


def call_model_text(
    *,
    settings: Settings,
    model: ModelConfig,
    prompt: str,
    system_instruction: str | None,
    temperature: float = 0.2,
    max_tokens: int = 4096,
) -> str:
    provider = normalize_provider_code(model.provider_code)
    resolved_temperature, resolved_max_tokens = merge_generation_config(
        model,
        temperature=temperature,
        max_tokens=max_tokens,
    )

    if provider == PROVIDER_GEMINI:
        runtime_settings = make_runtime_settings_for_model(settings, model)
        return call_gemini_generate_content(
            settings=runtime_settings,
            model_name=model.model_name,
            contents=[build_text_content("user", prompt)],
            system_instruction=system_instruction,
            temperature=resolved_temperature,
            max_output_tokens=resolved_max_tokens,
        )

    if provider == PROVIDER_OPENAI_COMPATIBLE:
        messages: list[dict[str, str]] = []
        if system_instruction:
            messages.append({"role": "system", "content": system_instruction})
        messages.append({"role": "user", "content": prompt})
        message = request_chat_message(
            settings, model, messages, temperature=resolved_temperature, max_tokens=resolved_max_tokens
        )
        content = str(message.get("content") or "").strip()
        if not content:
            raise RuntimeError("OpenAI-compatible response content was empty.")
        return content

    raise RuntimeError(f"Unsupported model provider: {model.provider_code}")


def call_model_raw_for_grounding(
    *,
    settings: Settings,
    model: ModelConfig,
    prompt: str,
    system_instruction: str,
    temperature: float,
    max_tokens: int,
    tools: list[dict[str, Any]] | None,
) -> dict[str, Any]:
    provider = normalize_provider_code(model.provider_code)
    if provider != PROVIDER_GEMINI:
        text = call_model_text(
            settings=settings,
            model=model,
            prompt=prompt,
            system_instruction=system_instruction,
            temperature=temperature,
            max_tokens=max_tokens,
        )
        return {"candidates": [{"content": {"parts": [{"text": text}]}}]}

    runtime_settings = make_runtime_settings_for_model(settings, model)
    resolved_temperature, resolved_max_tokens = merge_generation_config(
        model,
        temperature=temperature,
        max_tokens=max_tokens,
    )
    return call_gemini_generate_content_raw(
        settings=runtime_settings,
        model_name=model.model_name,
        contents=[build_text_content("user", prompt)],
        system_instruction=system_instruction,
        temperature=resolved_temperature,
        max_output_tokens=resolved_max_tokens,
        tools=tools,
    )


def set_model_api_key(model: ModelConfig, api_key: str | None, settings: Settings) -> None:
    if api_key is None:
        return
    normalized = api_key.strip()
    if not normalized:
        return
    model.api_key_encrypted = encrypt_api_key(normalized, settings)
    model.api_key_masked = mask_secret(normalized)


def ensure_single_default(db: Session, model: ModelConfig) -> None:
    if not model.is_default:
        return
    db.execute(
        update(ModelConfig)
        .where(ModelConfig.id != model.id)
        .values(is_default=False)
    )
