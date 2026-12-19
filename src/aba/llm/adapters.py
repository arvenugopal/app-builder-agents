"""Model adapters wrapping Amazon Bedrock (default), Anthropic, OpenAI, and deterministic Mock LLM."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from typing import Protocol


@dataclass
class LLMResponse:
    text: str
    model_id: str
    input_tokens: int
    output_tokens: int
    cost_usd: float


class ModelAdapter(Protocol):
    model_id: str

    def generate(self, prompt: str, *, system: str = "") -> LLMResponse: ...


class MockLLMAdapter:
    """Deterministic zero-key adapter for offline CI and unit tests."""

    def __init__(self, model_id: str = "mock-deterministic-v1") -> None:
        self.model_id = model_id

    def generate(self, prompt: str, *, system: str = "") -> LLMResponse:
        in_tok = max(10, len(prompt.split()) + len(system.split()))
        out_tok = 40
        cost = round((in_tok * 0.000003) + (out_tok * 0.000015), 6)
        text = json.dumps({"summary": prompt[:140].strip(), "provider": "mock"})
        return LLMResponse(text=text, model_id=self.model_id, input_tokens=in_tok, output_tokens=out_tok, cost_usd=cost)


class BedrockAdapter:
    """Amazon Bedrock Converse API adapter (default AWS ap-southeast-1 provider)."""

    def __init__(self, model_id: str = "anthropic.claude-3-5-sonnet-20241022-v2:0", region: str = "ap-southeast-1") -> None:
        self.model_id = model_id
        self.region = region

    def generate(self, prompt: str, *, system: str = "") -> LLMResponse:
        import boto3

        client = boto3.client("bedrock-runtime", region_name=self.region)
        kwargs: dict = {
            "modelId": self.model_id,
            "messages": [{"role": "user", "content": [{"text": prompt}]}],
            "inferenceConfig": {"temperature": 0.0, "maxTokens": 1024},
        }
        if system:
            kwargs["system"] = [{"text": system}]
        resp = client.converse(**kwargs)
        text = str(resp["output"]["message"]["content"][0]["text"])
        usage = resp.get("usage", {})
        in_tok = int(usage.get("inputTokens", 0))
        out_tok = int(usage.get("outputTokens", 0))
        cost = round((in_tok * 0.000003) + (out_tok * 0.000015), 6)
        return LLMResponse(text=text, model_id=self.model_id, input_tokens=in_tok, output_tokens=out_tok, cost_usd=cost)


class AnthropicAdapter:
    """Optional Anthropic API adapter reading ANTHROPIC_API_KEY from env."""

    def __init__(self, model_id: str = "claude-3-5-sonnet-20241022") -> None:
        self.model_id = model_id

    def generate(self, prompt: str, *, system: str = "") -> LLMResponse:
        import httpx

        api_key = os.getenv("ANTHROPIC_API_KEY", "")
        if not api_key:
            raise RuntimeError("ANTHROPIC_API_KEY environment variable is required for AnthropicAdapter.")
        resp = httpx.post(
            "https://api.anthropic.com/v1/messages",
            headers={"x-api-key": api_key, "anthropic-version": "2023-06-01"},
            json={
                "model": self.model_id,
                "max_tokens": 1024,
                "system": system,
                "messages": [{"role": "user", "content": prompt}],
            },
            timeout=60.0,
        )
        resp.raise_for_status()
        data = resp.json()
        in_tok = int(data["usage"]["input_tokens"])
        out_tok = int(data["usage"]["output_tokens"])
        return LLMResponse(
            text=str(data["content"][0]["text"]),
            model_id=self.model_id,
            input_tokens=in_tok,
            output_tokens=out_tok,
            cost_usd=round((in_tok * 0.000003) + (out_tok * 0.000015), 6),
        )


class OpenAIAdapter:
    """Optional OpenAI API adapter reading OPENAI_API_KEY from env."""

    def __init__(self, model_id: str = "gpt-4o-mini") -> None:
        self.model_id = model_id

    def generate(self, prompt: str, *, system: str = "") -> LLMResponse:
        import httpx

        api_key = os.getenv("OPENAI_API_KEY", "")
        if not api_key:
            raise RuntimeError("OPENAI_API_KEY environment variable is required for OpenAIAdapter.")
        messages = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})
        resp = httpx.post(
            "https://api.openai.com/v1/chat/completions",
            headers={"Authorization": f"Bearer {api_key}"},
            json={"model": self.model_id, "messages": messages, "temperature": 0.0},
            timeout=60.0,
        )
        resp.raise_for_status()
        data = resp.json()
        in_tok = int(data["usage"]["prompt_tokens"])
        out_tok = int(data["usage"]["completion_tokens"])
        return LLMResponse(
            text=str(data["choices"][0]["message"]["content"]),
            model_id=self.model_id,
            input_tokens=in_tok,
            output_tokens=out_tok,
            cost_usd=round((in_tok * 0.00000015) + (out_tok * 0.0000006), 6),
        )


def build_model_adapter(provider: str = "mock", *, bedrock_region: str = "ap-southeast-1", bedrock_model_id: str = "anthropic.claude-3-5-sonnet-20241022-v2:0") -> ModelAdapter:
    if provider == "bedrock":
        return BedrockAdapter(model_id=bedrock_model_id, region=bedrock_region)
    if provider == "anthropic":
        return AnthropicAdapter()
    if provider == "openai":
        return OpenAIAdapter()
    return MockLLMAdapter()
