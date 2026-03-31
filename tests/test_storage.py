from pathlib import Path

from gateprobe.core.config import load_config
from gateprobe.core.models import AppConfig, DefaultsConfig, GatewayConfig, PromptsConfig, ProviderName
from gateprobe.core.storage import save_config, save_env_file


def test_save_config_roundtrip_with_empty_gateways(tmp_path: Path) -> None:
    config = AppConfig(gateways=[], defaults=DefaultsConfig(), prompts=PromptsConfig())
    config_path = tmp_path / "gateprobe.yaml"

    save_config(config, config_path)
    loaded = load_config(config_path, env_path=tmp_path / ".env")

    assert loaded.gateways == []
    assert loaded.defaults.timeout == config.defaults.timeout


def test_save_env_file_updates_managed_gateway_keys(tmp_path: Path) -> None:
    env_path = tmp_path / ".env"
    env_path.write_text("KEEP_ME=value\nOLD_KEY=stale\n", encoding="utf-8")
    gateways = [
        GatewayConfig(
            name="demo",
            provider=ProviderName.OPENAI_COMPATIBLE,
            base_url="https://demo.test",
            api_key_env="OPENAI_KEY",
            api_key="secret-1",
        ),
        GatewayConfig(
            name="demo2",
            provider=ProviderName.ANTHROPIC,
            base_url="https://anthropic.test",
            api_key_env="OLD_KEY",
            api_key="secret-2",
        ),
    ]

    save_env_file(gateways, env_path)

    content = env_path.read_text(encoding="utf-8")
    assert "KEEP_ME=value" in content
    assert "OPENAI_KEY=secret-1" in content
    assert "OLD_KEY=secret-2" in content
