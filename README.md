# GateProbe

GateProbe is a local-first CLI for testing AI API gateways that expose OpenAI-compatible or Anthropic-style interfaces.

## Quick start

```bash
pip install -e .[dev]
gateprobe init
gateprobe doctor
gateprobe discover
gateprobe run
gateprobe gui
```

## GUI

Run `gateprobe gui` to open the local desktop UI. The GUI can:

- add, edit, and delete gateway entries
- save `gateprobe.yaml` and local secrets in `.env`
- run doctor, discover, and full probe tests
- show live logs, summary rows, and detailed JSON results
