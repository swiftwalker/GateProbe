from __future__ import annotations

import json

import httpx

from gateprobe.core.models import GatewayConfig, ParsedStreamEvent, RequestSpec
from gateprobe.providers.base import GatewayAdapter, join_url


class OpenAICompatibleAdapter(GatewayAdapter):
    def _headers(self) -> dict[str, str]:
        api_key = self.gateway.resolved_api_key()
        headers = {
            "accept": "application/json",
            "content-type": "application/json",
        }
        if api_key:
            headers["authorization"] = f"Bearer {api_key}"
        headers.update(self.gateway.headers)
        return headers

    async def list_models(self, client: httpx.AsyncClient) -> list[str]:
        path = self.gateway.model_list_path or "/v1/models"
        response = await client.get(join_url(self.gateway.base_url, path), headers=self._headers())
        response.raise_for_status()
        payload = response.json()
        return sorted(
            {
                item["id"]
                for item in payload.get("data", [])
                if isinstance(item, dict) and item.get("id")
            }
        )

    def build_smoke_request(self, model: str, prompt: str, max_tokens: int) -> RequestSpec:
        path = self.gateway.chat_path or "/v1/chat/completions"
        return RequestSpec(
            method="POST",
            url=join_url(self.gateway.base_url, path),
            headers=self._headers(),
            json_body={
                "model": model,
                "messages": [{"role": "user", "content": prompt}],
                "max_tokens": max_tokens,
                "stream": False,
            },
        )

    def build_stream_request(self, model: str, prompt: str, max_tokens: int) -> RequestSpec:
        path = self.gateway.chat_path or "/v1/chat/completions"
        headers = self._headers()
        headers["accept"] = "text/event-stream"
        return RequestSpec(
            method="POST",
            url=join_url(self.gateway.base_url, path),
            headers=headers,
            json_body={
                "model": model,
                "messages": [{"role": "user", "content": prompt}],
                "max_tokens": max_tokens,
                "stream": True,
            },
        )

    def parse_response(self, payload: dict) -> str:
        choices = payload.get("choices")
        if not isinstance(choices, list) or not choices:
            raise ValueError("Missing choices in response.")
        choice = choices[0] or {}
        message = choice.get("message")
        if isinstance(message, dict):
            content = message.get("content")
            if isinstance(content, str):
                return content.strip()
            if isinstance(content, list):
                parts = []
                for item in content:
                    if isinstance(item, dict) and isinstance(item.get("text"), str):
                        parts.append(item["text"])
                return "".join(parts).strip()
        text = choice.get("text")
        if isinstance(text, str):
            return text.strip()
        raise ValueError("Could not extract text from OpenAI-compatible response.")

    def parse_stream_event(self, line: str) -> ParsedStreamEvent:
        if not line or not line.startswith("data:"):
            return ParsedStreamEvent()
        raw = line.split("data:", 1)[1].strip()
        if not raw:
            return ParsedStreamEvent()
        if raw == "[DONE]":
            return ParsedStreamEvent(done=True)
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise ValueError("Malformed OpenAI-compatible stream payload.") from exc
        if payload.get("error"):
            message = payload["error"].get("message", "Unknown stream error")
            return ParsedStreamEvent(error_message=str(message))
        choices = payload.get("choices")
        if not isinstance(choices, list) or not choices:
            return ParsedStreamEvent()
        delta = choices[0].get("delta", {})
        if isinstance(delta, dict):
            content = delta.get("content")
            if isinstance(content, str):
                return ParsedStreamEvent(text=content)
            if isinstance(content, list):
                text_parts = []
                for item in content:
                    if isinstance(item, dict) and isinstance(item.get("text"), str):
                        text_parts.append(item["text"])
                return ParsedStreamEvent(text="".join(text_parts))
        return ParsedStreamEvent()
