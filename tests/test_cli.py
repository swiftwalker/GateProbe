from __future__ import annotations

from pathlib import Path
import json

import httpx
from typer.testing import CliRunner

from gateprobe.cli import app
from gateprobe.core.runner import GateProbeService


runner = CliRunner()


def write_openai_config(tmp_path: Path, with_key: bool = True) -> Path:
    config_path = tmp_path / "gateprobe.yaml"
    config_path.write_text(
        """
defaults:
  timeout: 5
  retries: 0
  concurrency: 2
  stream_iterations: 1

gateways:
  - name: local-openai
    provider: openai_compatible
    base_url: https://openai.test
    api_key_env: OPENAI_TEST_KEY
    candidate_models: [gpt-local]
""",
        encoding="utf-8",
    )
    if with_key:
        (tmp_path / ".env").write_text("OPENAI_TEST_KEY=test-key\n", encoding="utf-8")
    return config_path


def openai_handler(request: httpx.Request) -> httpx.Response:
    if request.url.path == "/v1/models":
        return httpx.Response(200, json={"data": [{"id": "gpt-local"}]})
    if request.url.path == "/v1/chat/completions":
        payload = json.loads(request.content.decode("utf-8"))
        if payload["stream"]:
            text = "\n".join(
                [
                    'data: {"choices":[{"delta":{"content":"1"}}]}',
                    'data: {"choices":[{"delta":{"content":" 2"}}]}',
                    "data: [DONE]",
                    "",
                ]
            )
            return httpx.Response(
                200,
                headers={"content-type": "text/event-stream"},
                text=text,
            )
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": "pong"}}]},
        )
    return httpx.Response(404, json={"error": "not found"})


def test_discover_command_outputs_json(monkeypatch, tmp_path: Path) -> None:
    config_path = write_openai_config(tmp_path)
    service = GateProbeService(transport=httpx.MockTransport(openai_handler))
    monkeypatch.setattr("gateprobe.cli.build_service", lambda: service)

    result = runner.invoke(app, ["discover", "--config", str(config_path), "--format", "json"])

    assert result.exit_code == 0
    payload = json.loads(result.stdout)
    assert payload[0]["discovered_models"] == ["gpt-local"]


def test_run_command_executes_smoke_and_stream(monkeypatch, tmp_path: Path) -> None:
    config_path = write_openai_config(tmp_path)
    service = GateProbeService(transport=httpx.MockTransport(openai_handler))
    monkeypatch.setattr("gateprobe.cli.build_service", lambda: service)

    result = runner.invoke(app, ["run", "--config", str(config_path), "--format", "json"])

    assert result.exit_code == 0
    payload = json.loads(result.stdout)
    model = payload[0]["models"][0]
    assert model["smoke"]["success_rate"] == 1.0
    assert model["stream"]["stream_stability"] == 1.0


def test_doctor_skips_network_when_key_missing(monkeypatch, tmp_path: Path) -> None:
    config_path = write_openai_config(tmp_path, with_key=False)
    requests_seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests_seen.append(str(request.url))
        return httpx.Response(200, json={"data": [{"id": "gpt-local"}]})

    service = GateProbeService(transport=httpx.MockTransport(handler))
    monkeypatch.setattr("gateprobe.cli.build_service", lambda: service)

    result = runner.invoke(app, ["doctor", "--config", str(config_path), "--format", "json"])

    assert result.exit_code == 1
    payload = json.loads(result.stdout)
    assert payload[0]["api_key_present"] is False
    assert requests_seen == []
