from __future__ import annotations

import asyncio
import json
from time import perf_counter
from typing import Awaitable, Callable
from urllib.parse import urlparse

import httpx

from gateprobe.core.config import resolve_models, select_gateways
from gateprobe.core.models import (
    AppConfig,
    AttemptMetrics,
    DoctorResult,
    ErrorBucket,
    GatewayConfig,
    GatewayResult,
    ModelProbeResult,
    ProviderName,
)
from gateprobe.providers.anthropic import AnthropicAdapter
from gateprobe.providers.base import GatewayAdapter
from gateprobe.providers.openai_compatible import OpenAICompatibleAdapter

ProgressCallback = Callable[[str], None]


def build_async_client(
    timeout: float,
    transport: httpx.AsyncBaseTransport | None = None,
) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        timeout=httpx.Timeout(timeout),
        transport=transport,
        follow_redirects=True,
    )


def get_adapter(gateway: GatewayConfig) -> GatewayAdapter:
    if gateway.provider == ProviderName.OPENAI_COMPATIBLE:
        return OpenAICompatibleAdapter(gateway)
    if gateway.provider == ProviderName.ANTHROPIC:
        return AnthropicAdapter(gateway)
    raise ValueError(f"Unsupported provider: {gateway.provider}")


def classify_status(status_code: int) -> ErrorBucket:
    if status_code in {401, 403}:
        return ErrorBucket.AUTH
    if status_code == 429:
        return ErrorBucket.RATE_LIMIT
    if 500 <= status_code <= 599:
        return ErrorBucket.SERVER
    return ErrorBucket.UNKNOWN


def classify_exception(exc: Exception) -> ErrorBucket:
    if isinstance(exc, httpx.TimeoutException):
        return ErrorBucket.TIMEOUT
    if isinstance(exc, httpx.NetworkError):
        return ErrorBucket.NETWORK
    if isinstance(exc, ValueError):
        return ErrorBucket.PROTOCOL
    return ErrorBucket.UNKNOWN


def compact_error(message: str, limit: int = 180) -> str:
    normalized = " ".join(message.split())
    if len(normalized) <= limit:
        return normalized
    return normalized[: limit - 3] + "..."


def _validate_gateway(gateway: GatewayConfig) -> list[str]:
    issues: list[str] = []
    parsed = urlparse(gateway.base_url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        issues.append("base_url must be an absolute http/https URL")
    if not gateway.api_key_env:
        issues.append("api_key_env is required")
    return issues


class GateProbeService:
    def __init__(self, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self.transport = transport

    async def doctor(
        self,
        config: AppConfig,
        gateway_names: list[str] | None = None,
        provider: str | None = None,
        timeout: float | None = None,
    ) -> list[DoctorResult]:
        selected = select_gateways(config, gateway_names=gateway_names, provider=provider)
        timeout_value = timeout or config.defaults.timeout
        results: list[DoctorResult] = []
        async with build_async_client(timeout_value, self.transport) as client:
            for gateway in selected:
                issues = _validate_gateway(gateway)
                api_key_present = bool(gateway.resolved_api_key())
                if not api_key_present:
                    issues.append(
                        f"Missing API key. Set {gateway.api_key_env} or provide api_key in YAML."
                    )
                if issues:
                    results.append(
                        DoctorResult(
                            gateway=gateway.name,
                            provider=gateway.provider,
                            config_ok=False,
                            api_key_present=api_key_present,
                            network_ok=False,
                            protocol_ok=False,
                            error="; ".join(issues),
                        )
                    )
                    continue
                discovery = await self._discover_gateway(
                    client=client,
                    gateway=gateway,
                    retries=config.defaults.retries,
                )
                results.append(
                    DoctorResult(
                        gateway=gateway.name,
                        provider=gateway.provider,
                        config_ok=True,
                        api_key_present=True,
                        network_ok=discovery.list_success,
                        protocol_ok=discovery.list_success,
                        discovered_models=len(discovery.discovered_models),
                        error=discovery.discovery_error,
                    )
                )
        return results

    async def discover(
        self,
        config: AppConfig,
        gateway_names: list[str] | None = None,
        provider: str | None = None,
        timeout: float | None = None,
        progress: ProgressCallback | None = None,
    ) -> list[GatewayResult]:
        selected = select_gateways(config, gateway_names=gateway_names, provider=provider)
        timeout_value = timeout or config.defaults.timeout
        async with build_async_client(timeout_value, self.transport) as client:
            tasks = [
                self._discover_gateway(
                    client=client,
                    gateway=gateway,
                    retries=config.defaults.retries,
                    progress=progress,
                )
                for gateway in selected
            ]
            return await asyncio.gather(*tasks)

    async def run(
        self,
        config: AppConfig,
        gateway_names: list[str] | None = None,
        provider: str | None = None,
        explicit_models: list[str] | None = None,
        timeout: float | None = None,
        concurrency: int | None = None,
        retries: int | None = None,
        enable_stream: bool = True,
        progress: ProgressCallback | None = None,
    ) -> list[GatewayResult]:
        selected = select_gateways(config, gateway_names=gateway_names, provider=provider)
        timeout_value = timeout or config.defaults.timeout
        retries_value = retries if retries is not None else config.defaults.retries
        concurrency_value = concurrency or config.defaults.concurrency

        async with build_async_client(timeout_value, self.transport) as client:
            discoveries = await asyncio.gather(
                *[
                    self._discover_gateway(
                        client=client,
                        gateway=gateway,
                        retries=retries_value,
                        progress=progress,
                    )
                    for gateway in selected
                ]
            )

            results_by_gateway = {
                result.gateway: GatewayResult(
                    gateway=result.gateway,
                    provider=result.provider,
                    base_url=result.base_url,
                    list_success=result.list_success,
                    list_source=result.list_source,
                    discovered_models=result.discovered_models,
                    discovery_error=result.discovery_error,
                    models=[],
                )
                for result in discoveries
            }

            semaphore = asyncio.Semaphore(concurrency_value)
            tasks: list[Awaitable[None]] = []
            for gateway, discovery in zip(selected, discoveries, strict=True):
                models = resolve_models(gateway, discovery.discovered_models, explicit_models)
                for model in models:
                    tasks.append(
                        self._probe_model_task(
                            semaphore=semaphore,
                            client=client,
                            config=config,
                            gateway=gateway,
                            discovery=discovery,
                            model=model,
                            retries=retries_value,
                            enable_stream=enable_stream,
                            progress=progress,
                            collector=results_by_gateway[gateway.name].models,
                        )
                    )
            if tasks:
                await asyncio.gather(*tasks)
            for gateway_result in results_by_gateway.values():
                gateway_result.models.sort(key=lambda item: item.model)
            return list(results_by_gateway.values())

    async def _probe_model_task(
        self,
        semaphore: asyncio.Semaphore,
        client: httpx.AsyncClient,
        config: AppConfig,
        gateway: GatewayConfig,
        discovery: GatewayResult,
        model: str,
        retries: int,
        enable_stream: bool,
        progress: ProgressCallback | None,
        collector: list[ModelProbeResult],
    ) -> None:
        async with semaphore:
            result = await self._probe_model(
                client=client,
                config=config,
                gateway=gateway,
                discovery=discovery,
                model=model,
                retries=retries,
                enable_stream=enable_stream,
                progress=progress,
            )
            collector.append(result)

    async def _discover_gateway(
        self,
        client: httpx.AsyncClient,
        gateway: GatewayConfig,
        retries: int,
        progress: ProgressCallback | None = None,
    ) -> GatewayResult:
        adapter = get_adapter(gateway)
        last_error: str | None = None
        for attempt in range(retries + 1):
            if progress:
                progress(
                    f"[discover] {gateway.name} listing models (attempt {attempt + 1}/{retries + 1})"
                )
            try:
                models = await adapter.list_models(client)
                return GatewayResult(
                    gateway=gateway.name,
                    provider=gateway.provider,
                    base_url=gateway.base_url,
                    list_success=True,
                    list_source="api",
                    discovered_models=models,
                    discovery_error=None,
                )
            except Exception as exc:
                last_error = compact_error(str(exc))
        fallback_models = list(dict.fromkeys(gateway.candidate_models))
        return GatewayResult(
            gateway=gateway.name,
            provider=gateway.provider,
            base_url=gateway.base_url,
            list_success=False,
            list_source="candidate_models" if fallback_models else "unavailable",
            discovered_models=fallback_models,
            discovery_error=last_error,
        )

    async def _probe_model(
        self,
        client: httpx.AsyncClient,
        config: AppConfig,
        gateway: GatewayConfig,
        discovery: GatewayResult,
        model: str,
        retries: int,
        enable_stream: bool,
        progress: ProgressCallback | None,
    ) -> ModelProbeResult:
        adapter = get_adapter(gateway)
        listed = discovery.list_success and model in discovery.discovered_models
        result = ModelProbeResult(
            gateway=gateway.name,
            provider=gateway.provider,
            model=model,
            listed=listed,
            list_success=discovery.list_success,
            list_source=discovery.list_source,
            discovery_error=discovery.discovery_error,
        )
        smoke_attempt_total = retries + 1
        for index in range(smoke_attempt_total):
            if progress:
                progress(
                    f"[smoke] {gateway.name}/{model} attempt {index + 1}/{smoke_attempt_total}"
                )
            result.smoke_attempts.append(
                await self._execute_smoke_attempt(
                    client=client,
                    adapter=adapter,
                    model=model,
                    prompt=config.prompts.smoke,
                    max_tokens=config.defaults.smoke_max_tokens,
                )
            )
        if enable_stream and any(attempt.success for attempt in result.smoke_attempts):
            stream_attempt_total = max(config.defaults.stream_iterations, smoke_attempt_total)
            for index in range(stream_attempt_total):
                if progress:
                    progress(
                        f"[stream] {gateway.name}/{model} attempt {index + 1}/{stream_attempt_total}"
                    )
                result.stream_attempts.append(
                    await self._execute_stream_attempt(
                        client=client,
                        adapter=adapter,
                        model=model,
                        prompt=config.prompts.stream,
                        max_tokens=config.defaults.stream_max_tokens,
                    )
                )
        return result

    async def _execute_smoke_attempt(
        self,
        client: httpx.AsyncClient,
        adapter: GatewayAdapter,
        model: str,
        prompt: str,
        max_tokens: int,
    ) -> AttemptMetrics:
        spec = adapter.build_smoke_request(model=model, prompt=prompt, max_tokens=max_tokens)
        started = perf_counter()
        try:
            response = await client.request(
                spec.method,
                spec.url,
                headers=spec.headers,
                json=spec.json_body,
            )
            if response.status_code >= 400:
                return AttemptMetrics(
                    kind="smoke",
                    success=False,
                    latency_ms=(perf_counter() - started) * 1000,
                    error_bucket=classify_status(response.status_code),
                    error_message=compact_error(response.text),
                    status_code=response.status_code,
                )
            payload = response.json()
            text = adapter.parse_response(payload)
            if not text:
                raise ValueError("Response body did not contain text.")
            return AttemptMetrics(
                kind="smoke",
                success=True,
                latency_ms=(perf_counter() - started) * 1000,
                status_code=response.status_code,
            )
        except Exception as exc:
            return AttemptMetrics(
                kind="smoke",
                success=False,
                latency_ms=(perf_counter() - started) * 1000,
                error_bucket=classify_exception(exc),
                error_message=compact_error(str(exc)),
            )

    async def _execute_stream_attempt(
        self,
        client: httpx.AsyncClient,
        adapter: GatewayAdapter,
        model: str,
        prompt: str,
        max_tokens: int,
    ) -> AttemptMetrics:
        spec = adapter.build_stream_request(model=model, prompt=prompt, max_tokens=max_tokens)
        started = perf_counter()
        first_chunk_ms: float | None = None
        chunk_count = 0
        try:
            async with client.stream(
                spec.method,
                spec.url,
                headers=spec.headers,
                json=spec.json_body,
            ) as response:
                if response.status_code >= 400:
                    body = await response.aread()
                    return AttemptMetrics(
                        kind="stream",
                        success=False,
                        latency_ms=(perf_counter() - started) * 1000,
                        error_bucket=classify_status(response.status_code),
                        error_message=compact_error(body.decode("utf-8", errors="ignore")),
                        status_code=response.status_code,
                    )
                async for line in response.aiter_lines():
                    event = adapter.parse_stream_event(line)
                    if event.error_message:
                        return AttemptMetrics(
                            kind="stream",
                            success=False,
                            latency_ms=(perf_counter() - started) * 1000,
                            ttft_ms=first_chunk_ms,
                            chunk_count=chunk_count,
                            error_bucket=ErrorBucket.PROTOCOL,
                            error_message=compact_error(event.error_message),
                            status_code=response.status_code,
                        )
                    if event.text:
                        chunk_count += 1
                        if first_chunk_ms is None:
                            first_chunk_ms = (perf_counter() - started) * 1000
                    if event.done:
                        break
                if chunk_count == 0:
                    raise ValueError("Stream finished without any text chunks.")
                return AttemptMetrics(
                    kind="stream",
                    success=True,
                    latency_ms=(perf_counter() - started) * 1000,
                    ttft_ms=first_chunk_ms,
                    chunk_count=chunk_count,
                    status_code=response.status_code,
                )
        except Exception as exc:
            return AttemptMetrics(
                kind="stream",
                success=False,
                latency_ms=(perf_counter() - started) * 1000,
                ttft_ms=first_chunk_ms,
                chunk_count=chunk_count,
                error_bucket=classify_exception(exc),
                error_message=compact_error(str(exc)),
            )


def results_to_json(results: list[GatewayResult] | list[DoctorResult]) -> str:
    serializable = [item.to_dict() for item in results]
    return json.dumps(serializable, indent=2, ensure_ascii=False)
