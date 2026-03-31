from __future__ import annotations

from rich.console import Console
from rich.table import Table

from gateprobe.core.metrics import summarize_attempts
from gateprobe.core.models import DoctorResult, GatewayResult


def _format_ratio(value: float | None) -> str:
    if value is None:
        return "-"
    return f"{value * 100:.1f}%"


def _format_ms(value: float | None) -> str:
    if value is None:
        return "-"
    return f"{value:.1f}"


def render_doctor(console: Console, results: list[DoctorResult]) -> None:
    table = Table(title="GateProbe Doctor")
    table.add_column("Gateway")
    table.add_column("Provider")
    table.add_column("Config")
    table.add_column("Key")
    table.add_column("Network")
    table.add_column("Protocol")
    table.add_column("Models")
    table.add_column("Error", overflow="fold")
    for result in results:
        table.add_row(
            result.gateway,
            result.provider.value,
            "ok" if result.config_ok else "fail",
            "ok" if result.api_key_present else "missing",
            "ok" if result.network_ok else "fail",
            "ok" if result.protocol_ok else "fail",
            str(result.discovered_models),
            result.error or "-",
        )
    console.print(table)


def render_discovery(console: Console, results: list[GatewayResult]) -> None:
    table = Table(title="GateProbe Discovery")
    table.add_column("Gateway")
    table.add_column("Provider")
    table.add_column("List")
    table.add_column("Source")
    table.add_column("Models", overflow="fold")
    table.add_column("Error", overflow="fold")
    for result in results:
        table.add_row(
            result.gateway,
            result.provider.value,
            "ok" if result.list_success else "fail",
            result.list_source,
            ", ".join(result.discovered_models) or "-",
            result.discovery_error or "-",
        )
    console.print(table)


def render_run(console: Console, results: list[GatewayResult]) -> None:
    table = Table(title="GateProbe Run Summary")
    table.add_column("Gateway")
    table.add_column("Model")
    table.add_column("Listed")
    table.add_column("Call Rate")
    table.add_column("Latency p50/p95")
    table.add_column("TTFT p50/p95")
    table.add_column("Stream")
    table.add_column("Errors", overflow="fold")

    for gateway_result in results:
        sorted_models = sorted(gateway_result.models, key=lambda item: item.model)
        for model_result in sorted_models:
            smoke = summarize_attempts(model_result.smoke_attempts)
            stream = summarize_attempts(model_result.stream_attempts)
            combined = dict(smoke["error_counts"])
            for bucket, count in stream["error_counts"].items():
                combined[bucket] = combined.get(bucket, 0) + count
            error_parts = [f"{bucket}:{count}" for bucket, count in sorted(combined.items())]
            table.add_row(
                gateway_result.gateway,
                model_result.model,
                "yes" if model_result.listed else "no",
                _format_ratio(smoke["success_rate"]),
                f"{_format_ms(smoke['latency_ms']['p50'])}/{_format_ms(smoke['latency_ms']['p95'])}",
                f"{_format_ms(stream['ttft_ms']['p50'])}/{_format_ms(stream['ttft_ms']['p95'])}",
                _format_ratio(stream["stream_stability"]),
                ", ".join(error_parts) or "-",
            )
    console.print(table)
