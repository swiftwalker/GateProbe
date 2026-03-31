from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
import os
from typing import Any


class ProviderName(str, Enum):
    OPENAI_COMPATIBLE = "openai_compatible"
    ANTHROPIC = "anthropic"


class ErrorBucket(str, Enum):
    TIMEOUT = "timeout"
    AUTH = "auth"
    RATE_LIMIT = "rate_limit"
    SERVER = "server"
    PROTOCOL = "protocol"
    NETWORK = "network"
    UNKNOWN = "unknown"


@dataclass(slots=True)
class DefaultsConfig:
    timeout: float = 30.0
    retries: int = 1
    concurrency: int = 4
    smoke_max_tokens: int = 32
    stream_max_tokens: int = 64
    stream_iterations: int = 2


@dataclass(slots=True)
class PromptsConfig:
    smoke: str = "Reply with exactly one word: pong"
    stream: str = "Count from 1 to 10 and separate each number with a space."


@dataclass(slots=True)
class GatewayConfig:
    name: str
    provider: ProviderName
    base_url: str
    api_key_env: str
    api_key: str | None = None
    headers: dict[str, str] = field(default_factory=dict)
    model_list_path: str | None = None
    chat_path: str | None = None
    candidate_models: list[str] = field(default_factory=list)
    default_test_model: str | None = None
    disabled: bool = False

    @property
    def env_prefix(self) -> str:
        normalized = []
        for char in self.name.upper():
            normalized.append(char if char.isalnum() else "_")
        return "GATEPROBE_" + "".join(normalized)

    def resolved_api_key(self) -> str | None:
        return os.getenv(self.api_key_env) or self.api_key


@dataclass(slots=True)
class AppConfig:
    gateways: list[GatewayConfig]
    defaults: DefaultsConfig = field(default_factory=DefaultsConfig)
    prompts: PromptsConfig = field(default_factory=PromptsConfig)


@dataclass(slots=True)
class RequestSpec:
    method: str
    url: str
    headers: dict[str, str]
    json_body: dict[str, Any] | None = None


@dataclass(slots=True)
class ParsedStreamEvent:
    text: str = ""
    done: bool = False
    error_message: str | None = None


@dataclass(slots=True)
class AttemptMetrics:
    kind: str
    success: bool
    latency_ms: float | None = None
    ttft_ms: float | None = None
    chunk_count: int = 0
    error_bucket: ErrorBucket | None = None
    error_message: str | None = None
    status_code: int | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "success": self.success,
            "latency_ms": self.latency_ms,
            "ttft_ms": self.ttft_ms,
            "chunk_count": self.chunk_count,
            "error_bucket": self.error_bucket.value if self.error_bucket else None,
            "error_message": self.error_message,
            "status_code": self.status_code,
        }


@dataclass(slots=True)
class ModelProbeResult:
    gateway: str
    provider: ProviderName
    model: str
    listed: bool
    list_success: bool
    list_source: str
    discovery_error: str | None = None
    smoke_attempts: list[AttemptMetrics] = field(default_factory=list)
    stream_attempts: list[AttemptMetrics] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        from gateprobe.core.metrics import summarize_attempts

        return {
            "gateway": self.gateway,
            "provider": self.provider.value,
            "model": self.model,
            "listed": self.listed,
            "list_success": self.list_success,
            "list_source": self.list_source,
            "discovery_error": self.discovery_error,
            "smoke": summarize_attempts(self.smoke_attempts),
            "stream": summarize_attempts(self.stream_attempts),
            "smoke_attempts": [attempt.to_dict() for attempt in self.smoke_attempts],
            "stream_attempts": [attempt.to_dict() for attempt in self.stream_attempts],
        }


@dataclass(slots=True)
class GatewayResult:
    gateway: str
    provider: ProviderName
    base_url: str
    list_success: bool
    list_source: str
    discovered_models: list[str] = field(default_factory=list)
    discovery_error: str | None = None
    models: list[ModelProbeResult] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "gateway": self.gateway,
            "provider": self.provider.value,
            "base_url": self.base_url,
            "list_success": self.list_success,
            "list_source": self.list_source,
            "discovered_models": self.discovered_models,
            "discovery_error": self.discovery_error,
            "models": [model.to_dict() for model in self.models],
        }


@dataclass(slots=True)
class DoctorResult:
    gateway: str
    provider: ProviderName
    config_ok: bool
    api_key_present: bool
    network_ok: bool
    protocol_ok: bool
    discovered_models: int = 0
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "gateway": self.gateway,
            "provider": self.provider.value,
            "config_ok": self.config_ok,
            "api_key_present": self.api_key_present,
            "network_ok": self.network_ok,
            "protocol_ok": self.protocol_ok,
            "discovered_models": self.discovered_models,
            "error": self.error,
        }
