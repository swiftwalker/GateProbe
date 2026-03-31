CONFIG_TEMPLATE = """defaults:
  timeout: 30
  retries: 1
  concurrency: 4
  smoke_max_tokens: 32
  stream_max_tokens: 64
  stream_iterations: 2

prompts:
  smoke: "Reply with exactly one word: pong"
  stream: "Count from 1 to 10 and separate each number with a space."

gateways:
  - name: openai-proxy
    provider: openai_compatible
    base_url: https://your-openai-proxy.example.com
    api_key_env: OPENAI_PROXY_API_KEY
    headers: {}
    candidate_models:
      - gpt-4o-mini
      - gpt-4.1-mini
    default_test_model: gpt-4o-mini

  - name: anthropic-proxy
    provider: anthropic
    base_url: https://your-anthropic-proxy.example.com
    api_key_env: ANTHROPIC_PROXY_API_KEY
    headers: {}
    candidate_models:
      - claude-3-5-haiku-latest
      - claude-3-7-sonnet-latest
    default_test_model: claude-3-5-haiku-latest
"""


ENV_TEMPLATE = """# Example only. Keep this file local.
OPENAI_PROXY_API_KEY=your-openai-key
ANTHROPIC_PROXY_API_KEY=your-anthropic-key
"""
