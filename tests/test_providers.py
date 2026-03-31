import pytest

from gateprobe.core.models import GatewayConfig, ProviderName
from gateprobe.providers.anthropic import AnthropicAdapter
from gateprobe.providers.openai_compatible import OpenAICompatibleAdapter


def test_openai_adapter_builds_request_and_parses_response() -> None:
    adapter = OpenAICompatibleAdapter(
        GatewayConfig(
            name="demo",
            provider=ProviderName.OPENAI_COMPATIBLE,
            base_url="https://demo.test",
            api_key_env="DEMO_KEY",
            api_key="secret",
        )
    )

    request = adapter.build_smoke_request("gpt-demo", "hello", 16)
    text = adapter.parse_response({"choices": [{"message": {"content": "pong"}}]})

    assert request.url == "https://demo.test/v1/chat/completions"
    assert request.headers["authorization"] == "Bearer secret"
    assert text == "pong"


def test_openai_stream_parser_handles_done_and_malformed_payload() -> None:
    adapter = OpenAICompatibleAdapter(
        GatewayConfig(
            name="demo",
            provider=ProviderName.OPENAI_COMPATIBLE,
            base_url="https://demo.test",
            api_key_env="DEMO_KEY",
            api_key="secret",
        )
    )

    event = adapter.parse_stream_event('data: {"choices":[{"delta":{"content":"hello"}}]}')
    done = adapter.parse_stream_event("data: [DONE]")

    assert event.text == "hello"
    assert done.done is True
    with pytest.raises(ValueError):
        adapter.parse_stream_event("data: {")


def test_anthropic_stream_parser_extracts_text_delta() -> None:
    adapter = AnthropicAdapter(
        GatewayConfig(
            name="anthropic",
            provider=ProviderName.ANTHROPIC,
            base_url="https://demo.test",
            api_key_env="DEMO_KEY",
            api_key="secret",
        )
    )

    event = adapter.parse_stream_event(
        'data: {"type":"content_block_delta","delta":{"type":"text_delta","text":"hi"}}'
    )

    assert event.text == "hi"
