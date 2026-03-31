from pathlib import Path

from gateprobe.core.config import load_config


def test_config_env_overrides_take_precedence(tmp_path: Path, monkeypatch) -> None:
    config_path = tmp_path / "gateprobe.yaml"
    env_path = tmp_path / ".env"
    config_path.write_text(
        """
defaults:
  timeout: 30
  retries: 1
  concurrency: 2

gateways:
  - name: demo
    provider: openai_compatible
    base_url: https://yaml.example.com
    api_key_env: DEMO_KEY
    candidate_models: [a, b]
""",
        encoding="utf-8",
    )
    env_path.write_text("DEMO_KEY=from-dotenv\n", encoding="utf-8")
    monkeypatch.setenv("GATEPROBE_TIMEOUT", "12")
    monkeypatch.setenv("GATEPROBE_DEMO_BASE_URL", "https://env.example.com")

    config = load_config(config_path, env_path=env_path)

    assert config.defaults.timeout == 12
    assert config.gateways[0].base_url == "https://env.example.com"
    assert config.gateways[0].resolved_api_key() == "from-dotenv"
