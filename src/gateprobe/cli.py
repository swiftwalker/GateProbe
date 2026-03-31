from __future__ import annotations

import asyncio
from enum import Enum
from pathlib import Path

import typer
from rich.console import Console

from gateprobe.core.config import ConfigError, DEFAULT_CONFIG_PATH, load_config
from gateprobe.core.render import render_discovery, render_doctor, render_run
from gateprobe.core.runner import GateProbeService, results_to_json
from gateprobe.core.templates import CONFIG_TEMPLATE, ENV_TEMPLATE
from gateprobe.gui import launch_gui

app = typer.Typer(help="Probe local AI API gateways from your terminal.")
console = Console()


class OutputFormat(str, Enum):
    TABLE = "table"
    JSON = "json"


def build_service() -> GateProbeService:
    return GateProbeService()


def _load_config_or_exit(config_path: Path):
    try:
        return load_config(config_path)
    except ConfigError as exc:
        typer.echo(f"Config error: {exc}", err=True)
        raise typer.Exit(code=2) from exc


def _progress_logger(enabled: bool):
    if not enabled:
        return None
    return lambda message: console.log(message)


@app.command()
def init(
    config_path: Path = typer.Option(
        Path("gateprobe.yaml.example"),
        "--config-path",
        help="Where to write the example YAML config.",
    ),
    env_path: Path = typer.Option(
        Path(".env.example"),
        "--env-path",
        help="Where to write the example env file.",
    ),
    force: bool = typer.Option(False, "--force", help="Overwrite existing files."),
) -> None:
    for path, content in ((config_path, CONFIG_TEMPLATE), (env_path, ENV_TEMPLATE)):
        if path.exists() and not force:
            typer.echo(f"Refusing to overwrite existing file: {path}", err=True)
            raise typer.Exit(code=2)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    console.print(f"Wrote [bold]{config_path}[/bold] and [bold]{env_path}[/bold].")


@app.command()
def gui(
    config_path: Path = typer.Option(DEFAULT_CONFIG_PATH, "--config", help="Config YAML path."),
) -> None:
    launch_gui(config_path=config_path)


@app.command()
def doctor(
    config_path: Path = typer.Option(DEFAULT_CONFIG_PATH, "--config", help="Config YAML path."),
    gateway: list[str] = typer.Option(None, "--gateway", help="Limit to one or more gateways."),
    provider: str | None = typer.Option(None, "--provider", help="Limit to a provider."),
    timeout: float | None = typer.Option(None, "--timeout", help="Override request timeout."),
    format: OutputFormat = typer.Option(OutputFormat.TABLE, "--format"),
) -> None:
    config = _load_config_or_exit(config_path)
    service = build_service()
    results = asyncio.run(
        service.doctor(
            config=config,
            gateway_names=gateway or None,
            provider=provider,
            timeout=timeout,
        )
    )
    if not results:
        typer.echo("No gateways matched the current filters.", err=True)
        raise typer.Exit(code=2)
    if format == OutputFormat.JSON:
        typer.echo(results_to_json(results))
    else:
        render_doctor(console, results)
    raise typer.Exit(code=0 if all(result.protocol_ok for result in results) else 1)


@app.command()
def discover(
    config_path: Path = typer.Option(DEFAULT_CONFIG_PATH, "--config", help="Config YAML path."),
    gateway: list[str] = typer.Option(None, "--gateway", help="Limit to one or more gateways."),
    provider: str | None = typer.Option(None, "--provider", help="Limit to a provider."),
    timeout: float | None = typer.Option(None, "--timeout", help="Override request timeout."),
    format: OutputFormat = typer.Option(OutputFormat.TABLE, "--format"),
) -> None:
    config = _load_config_or_exit(config_path)
    service = build_service()
    results = asyncio.run(
        service.discover(
            config=config,
            gateway_names=gateway or None,
            provider=provider,
            timeout=timeout,
            progress=_progress_logger(format == OutputFormat.TABLE),
        )
    )
    if not results:
        typer.echo("No gateways matched the current filters.", err=True)
        raise typer.Exit(code=2)
    if format == OutputFormat.JSON:
        typer.echo(results_to_json(results))
    else:
        render_discovery(console, results)
    raise typer.Exit(code=0 if all(result.list_success for result in results) else 1)


@app.command()
def run(
    config_path: Path = typer.Option(DEFAULT_CONFIG_PATH, "--config", help="Config YAML path."),
    gateway: list[str] = typer.Option(None, "--gateway", help="Limit to one or more gateways."),
    model: list[str] = typer.Option(None, "--model", help="Limit to one or more models."),
    provider: str | None = typer.Option(None, "--provider", help="Limit to a provider."),
    concurrency: int | None = typer.Option(None, "--concurrency", help="Override concurrency."),
    retries: int | None = typer.Option(None, "--retries", help="Override retry count."),
    timeout: float | None = typer.Option(None, "--timeout", help="Override request timeout."),
    no_stream: bool = typer.Option(False, "--no-stream", help="Disable stream tests."),
    format: OutputFormat = typer.Option(OutputFormat.TABLE, "--format"),
) -> None:
    config = _load_config_or_exit(config_path)
    service = build_service()
    results = asyncio.run(
        service.run(
            config=config,
            gateway_names=gateway or None,
            explicit_models=model or None,
            provider=provider,
            timeout=timeout,
            concurrency=concurrency,
            retries=retries,
            enable_stream=not no_stream,
            progress=_progress_logger(format == OutputFormat.TABLE),
        )
    )
    if not results:
        typer.echo("No gateways matched the current filters.", err=True)
        raise typer.Exit(code=2)
    if format == OutputFormat.JSON:
        typer.echo(results_to_json(results))
    else:
        render_run(console, results)
    success = all(
        any(attempt.success for attempt in model_result.smoke_attempts)
        for gateway_result in results
        for model_result in gateway_result.models
    )
    if not no_stream:
        success = success and all(
            any(attempt.success for attempt in model_result.stream_attempts)
            for gateway_result in results
            for model_result in gateway_result.models
            if model_result.stream_attempts
        )
    raise typer.Exit(code=0 if success else 1)


def main() -> None:
    app()
