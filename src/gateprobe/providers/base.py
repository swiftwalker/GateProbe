from __future__ import annotations

from abc import ABC, abstractmethod

import httpx

from gateprobe.core.models import GatewayConfig, ParsedStreamEvent, RequestSpec


def join_url(base_url: str, path: str) -> str:
    trimmed_base = base_url.rstrip("/")
    trimmed_path = path if path.startswith("/") else f"/{path}"
    return f"{trimmed_base}{trimmed_path}"


class GatewayAdapter(ABC):
    def __init__(self, gateway: GatewayConfig) -> None:
        self.gateway = gateway

    @abstractmethod
    async def list_models(self, client: httpx.AsyncClient) -> list[str]:
        raise NotImplementedError

    @abstractmethod
    def build_smoke_request(self, model: str, prompt: str, max_tokens: int) -> RequestSpec:
        raise NotImplementedError

    @abstractmethod
    def build_stream_request(self, model: str, prompt: str, max_tokens: int) -> RequestSpec:
        raise NotImplementedError

    @abstractmethod
    def parse_response(self, payload: dict) -> str:
        raise NotImplementedError

    @abstractmethod
    def parse_stream_event(self, line: str) -> ParsedStreamEvent:
        raise NotImplementedError
