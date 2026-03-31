from gateprobe.core.metrics import percentile, summarize_attempts
from gateprobe.core.models import AttemptMetrics, ErrorBucket


def test_percentile_handles_interpolation() -> None:
    assert percentile([10, 20, 30, 40], 50) == 25
    assert percentile([10, 20, 30, 40], 95) == 38.5


def test_summarize_attempts_counts_failures() -> None:
    attempts = [
        AttemptMetrics(kind="smoke", success=True, latency_ms=100),
        AttemptMetrics(
            kind="smoke",
            success=False,
            latency_ms=120,
            error_bucket=ErrorBucket.TIMEOUT,
        ),
        AttemptMetrics(kind="smoke", success=True, latency_ms=140),
    ]

    summary = summarize_attempts(attempts)

    assert summary["success_rate"] == 2 / 3
    assert summary["latency_ms"]["p50"] == 120
    assert summary["error_counts"] == {"timeout": 1}
