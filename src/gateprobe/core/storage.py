from __future__ import annotations

from pathlib import Path

from dotenv import dotenv_values
import yaml

from gateprobe.core.config import DEFAULT_ENV_PATH
from gateprobe.core.models import AppConfig, GatewayConfig


def _clean_mapping(mapping: dict[str, object | None]) -> dict[str, object]:
    return {
        key: value
        for key, value in mapping.items()
        if value not in (None, "", [], {})
    }


def gateway_to_payload(gateway: GatewayConfig) -> dict[str, object]:
    return _clean_mapping(
        {
            "name": gateway.name,
            "provider": gateway.provider.value,
            "base_url": gateway.base_url,
            "api_key_env": gateway.api_key_env,
            "headers": gateway.headers,
            "model_list_path": gateway.model_list_path,
            "chat_path": gateway.chat_path,
            "candidate_models": gateway.candidate_models,
            "default_test_model": gateway.default_test_model,
            "disabled": gateway.disabled if gateway.disabled else None,
        }
    )


def config_to_payload(config: AppConfig) -> dict[str, object]:
    return {
        "defaults": {
            "timeout": config.defaults.timeout,
            "retries": config.defaults.retries,
            "concurrency": config.defaults.concurrency,
            "smoke_max_tokens": config.defaults.smoke_max_tokens,
            "stream_max_tokens": config.defaults.stream_max_tokens,
            "stream_iterations": config.defaults.stream_iterations,
        },
        "prompts": {
            "smoke": config.prompts.smoke,
            "stream": config.prompts.stream,
        },
        "gateways": [gateway_to_payload(gateway) for gateway in config.gateways],
    }


def save_config(config: AppConfig, config_path: Path) -> None:
    config_path.parent.mkdir(parents=True, exist_ok=True)
    config_path.write_text(
        yaml.safe_dump(config_to_payload(config), sort_keys=False, allow_unicode=True),
        encoding="utf-8",
    )


def save_env_file(
    gateways: list[GatewayConfig],
    env_path: Path,
    preserve_existing: bool = True,
) -> None:
    env_path.parent.mkdir(parents=True, exist_ok=True)
    existing = {
        str(key): "" if value is None else str(value)
        for key, value in (dotenv_values(env_path).items() if preserve_existing and env_path.exists() else [])
    }
    managed_keys = {gateway.api_key_env for gateway in gateways if gateway.api_key_env}
    for key in managed_keys:
        existing.pop(key, None)
    for gateway in gateways:
        if gateway.api_key_env and gateway.api_key:
            existing[gateway.api_key_env] = gateway.api_key

    lines = [f"{key}={value}" for key, value in sorted(existing.items())]
    content = "\n".join(lines)
    if content:
        content += "\n"
    env_path.write_text(content, encoding="utf-8")


def default_env_path_for(config_path: Path) -> Path:
    return config_path.parent / DEFAULT_ENV_PATH
