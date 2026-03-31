import pytest

from gateprobe.gui import headers_to_text, parse_csv, parse_headers


def test_parse_csv_ignores_empty_segments() -> None:
    assert parse_csv("a, b ,, c") == ["a", "b", "c"]


def test_parse_headers_roundtrip() -> None:
    headers = parse_headers("x-api-key: 123\nanthropic-version: 2023-06-01")
    assert headers == {
        "x-api-key": "123",
        "anthropic-version": "2023-06-01",
    }
    assert "x-api-key: 123" in headers_to_text(headers)


def test_parse_headers_rejects_invalid_lines() -> None:
    with pytest.raises(ValueError):
        parse_headers("authorization bearer token")
