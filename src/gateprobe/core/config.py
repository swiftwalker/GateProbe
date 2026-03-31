from __future__ import annotations

from pathlib import Path
import os
from typing import Any

from dotenv import dotenv_values
import yaml

from gateprobe.core.models import AppConfig, DefaultsConfig, GatewayConfig, PromptsConfig, ProviderName


class ConfigError(ValueError):
    pass


DEFAULT_CONFIG_PATH = Path("gateprobe.yaml")
DEFAULT_ENV_PATH = Path(".env")


def _parse_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if value is None:
        return False
    return str(value).strip().lower() in {"1", "true", "yes", "on"}


def _gateway_env_name(gateway_name: str, field_name: str) -> str:
    normalized = []
    for char in gateway_name.upper():
        normalized.append(char if char.isalnum() else "_")
    return f"GATEPROBE_{''.join(normalized)}_{field_name}"


def _coerce_provider(value: str) -> ProviderName:
    try:
        return ProviderName(value)
    except ValueError as exc:
        raise ConfigError(f"Unsupported provider: {value}") from exc


def _load_yaml(path: Path) -> dict[str, Any]:
    if not path.exists():
        raise ConfigError(f"Config file not found: {path}")
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(data, dict):
        raise ConfigError("Config file must contain a top-level mapping.")
    return data


def _apply_global_env_overrides(defaults_data: dict[str, Any]) -> dict[str, Any]:
    overrides = dict(defaults_data)
    if os.getenv("GATEPROBE_TIMEOUT"):
        overrides["timeout"] = float(os.environ["GATEPROBE_TIMEOUT"])
    if os.getenv("GATEPROBE_RETRIES"):
        overrides["retries"] = int(os.environ["GATEPROBE_RETRIES"])
    if os.getenv("GATEPROBE_CONCURRENCY"):
        overrides["concurrency"] = int(os.environ["GATEPROBE_CONCURRENCY"])
    return overrides


def _apply_gateway_env_overrides(gateway_data: dict[str, Any]) -> dict[str, Any]:
    if "name" not in gateway_data:
        raise ConfigError("Each gateway requires a name.")
    updated = dict(gateway_data)
    for field_name in ("provider", "base_url", "api_key", "api_key_env"):
        env_name = _gateway_env_name(updated["name"], field_name.upper())
        if os.getenv(env_name):
            updated[field_name] = os.environ[env_name]
    disabled_name = _gateway_env_name(updated["name"], "DISABLED")
    if os.getenv(disabled_name):
        updated["disabled"] = _parse_bool(os.environ[disabled_name])
    return updated


def load_config(config_path: Path = DEFAULT_CONFIG_PATH, env_path: Path | None = None) -> AppConfig:
    if env_path is None:
        env_path = config_path.parent / DEFAULT_ENV_PATH
    env_values = dotenv_values(env_path) if env_path.exists() else {}

    raw = _load_yaml(config_path)
    defaults_data = _apply_global_env_overrides(raw.get("defaults", {}))
    prompts_data = raw.get("prompts", {})
    gateways_data = raw.get("gateways", [])
    default_values = DefaultsConfig()
    default_prompts = PromptsConfig()

    if not isinstance(gateways_data, list) or not gateways_data:
        raise ConfigError("Config must include at least one gateway.")

    defaults = DefaultsConfig(
        timeout=float(defaults_data.get("timeout", default_values.timeout)),
        retries=int(defaults_data.get("retries", default_values.retries)),
        concurrency=int(defaults_data.get("concurrency", default_values.concurrency)),
        smoke_max_tokens=int(
            defaults_data.get("smoke_max_tokens", default_values.smoke_max_tokens)
        ),
        stream_max_tokens=int(
            defaults_data.get("stream_max_tokens", default_values.stream_max_tokens)
        ),
        stream_iterations=int(
            defaults_data.get("stream_iterations", default_values.stream_iterations)
        ),
    )
    prompts = PromptsConfig(
        smoke=str(prompts_data.get("smoke", default_prompts.smoke)),
        stream=str(prompts_data.get("stream", default_prompts.stream)),
    )

    gateways: list[GatewayConfig] = []
    for gateway_raw in gateways_data:
        if not isinstance(gateway_raw, dict):
            raise ConfigError("Gateway entries must be mappings.")
        gateway_data = _apply_gateway_env_overrides(gateway_raw)
        missing = [
            field_name
            for field_name in ("name", "provider", "base_url", "api_key_env")
            if not gateway_data.get(field_name)
        ]
        if missing:
            raise ConfigError(
                f"Gateway is missing required fields: {', '.join(missing)}"
            )
        headers = gateway_data.get("headers", {}) or {}
        if not isinstance(headers, dict):
            raise ConfigError(f"Gateway {gateway_data['name']} headers must be a mapping.")
        candidate_models = gateway_data.get("candidate_models", []) or []
        if not isinstance(candidate_models, list):
            raise ConfigError(
                f"Gateway {gateway_data['name']} candidate_models must be a list."
            )
        gateways.append(
            GatewayConfig(
                name=str(gateway_data["name"]),
                provider=_coerce_provider(str(gateway_data["provider"])),
                base_url=str(gateway_data["base_url"]).rstrip("/"),
                api_key_env=str(gateway_data["api_key_env"]),
                api_key=(
                    os.getenv(str(gateway_data["api_key_env"]))
                    or env_values.get(str(gateway_data["api_key_env"]))
                    or str(gateway_data.get("api_key") or "")
                    or None
                ),
                headers={str(key): str(value) for key, value in headers.items()},
                model_list_path=(
                    str(gateway_data["model_list_path"])
                    if gateway_data.get("model_list_path")
                    else None
                ),
                chat_path=(
                    str(gateway_data["chat_path"])
                    if gateway_data.get("chat_path")
                    else None
                ),
                candidate_models=[str(model) for model in candidate_models],
                default_test_model=(
                    str(gateway_data["default_test_model"])
                    if gateway_data.get("default_test_model")
                    else None
                ),
                disabled=_parse_bool(gateway_data.get("disabled")),
            )
        )

    return AppConfig(gateways=gateways, defaults=defaults, prompts=prompts)


def select_gateways(
    config: AppConfig,
    gateway_names: list[str] | None = None,
    provider: str | None = None,
) -> list[GatewayConfig]:
    selected = [gateway for gateway in config.gateways if not gateway.disabled]
    if gateway_names:
        wanted = set(gateway_names)
        selected = [gateway for gateway in selected if gateway.name in wanted]
    if provider:
        selected = [gateway for gateway in selected if gateway.provider.value == provider]
    return selected


def resolve_models(
    gateway: GatewayConfig,
    discovered_models: list[str],
    explicit_models: list[str] | None = None,
) -> list[str]:
    if explicit_models:
        return list(dict.fromkeys(explicit_models))
    if discovered_models:
        return list(dict.fromkeys(discovered_models))
    candidates = gateway.candidate_models.copy()
    if gateway.default_test_model:
        candidates.append(gateway.default_test_model)
    return list(dict.fromkeys(candidates))
