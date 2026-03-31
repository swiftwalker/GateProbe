from __future__ import annotations

import json

import httpx

from gateprobe.core.models import ParsedStreamEvent, RequestSpec
from gateprobe.providers.base import GatewayAdapter, join_url


class AnthropicAdapter(GatewayAdapter):
    def _headers(self) -> dict[str, str]:
        api_key = self.gateway.resolved_api_key()
        headers = {
            "accept": "application/json",
            "content-type": "application/json",
            "anthropic-version": self.gateway.headers.get("anthropic-version", "2023-06-01"),
        }
        if api_key:
            headers["x-api-key"] = api_key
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
        path = self.gateway.chat_path or "/v1/messages"
        return RequestSpec(
            method="POST",
            url=join_url(self.gateway.base_url, path),
            headers=self._headers(),
            json_body={
                "model": model,
                "max_tokens": max_tokens,
                "messages": [{"role": "user", "content": prompt}],
                "stream": False,
            },
        )

    def build_stream_request(self, model: str, prompt: str, max_tokens: int) -> RequestSpec:
        path = self.gateway.chat_path or "/v1/messages"
        headers = self._headers()
        headers["accept"] = "text/event-stream"
        return RequestSpec(
            method="POST",
            url=join_url(self.gateway.base_url, path),
            headers=headers,
            json_body={
                "model": model,
                "max_tokens": max_tokens,
                "messages": [{"role": "user", "content": prompt}],
                "stream": True,
            },
        )

    def parse_response(self, payload: dict) -> str:
        content = payload.get("content")
        if not isinstance(content, list):
            raise ValueError("Missing content blocks in Anthropic response.")
        text_parts = []
        for block in content:
            if isinstance(block, dict) and block.get("type") == "text":
                if isinstance(block.get("text"), str):
                    text_parts.append(block["text"])
        text = "".join(text_parts).strip()
        if not text:
            raise ValueError("Could not extract text from Anthropic response.")
        return text

    def parse_stream_event(self, line: str) -> ParsedStreamEvent:
        if not line or not line.startswith("data:"):
            return ParsedStreamEvent()
        raw = line.split("data:", 1)[1].strip()
        if not raw:
            return ParsedStreamEvent()
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise ValueError("Malformed Anthropic stream payload.") from exc
        event_type = payload.get("type")
        if event_type == "error":
            error = payload.get("error", {})
            message = error.get("message") if isinstance(error, dict) else "Unknown stream error"
            return ParsedStreamEvent(error_message=str(message))
        if event_type == "message_stop":
            return ParsedStreamEvent(done=True)
        if event_type != "content_block_delta":
            return ParsedStreamEvent()
        delta = payload.get("delta", {})
        if (
            isinstance(delta, dict)
            and delta.get("type") == "text_delta"
            and isinstance(delta.get("text"), str)
        ):
            return ParsedStreamEvent(text=delta["text"])
        return ParsedStreamEvent()
