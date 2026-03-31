from __future__ import annotations

from collections import Counter
from typing import Any, Iterable, Sequence

from gateprobe.core.models import AttemptMetrics


def percentile(values: Sequence[float], pct: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    if len(ordered) == 1:
        return float(ordered[0])
    rank = (len(ordered) - 1) * (pct / 100)
    lower = int(rank)
    upper = min(lower + 1, len(ordered) - 1)
    weight = rank - lower
    return (ordered[lower] * (1 - weight)) + (ordered[upper] * weight)


def successful_values(attempts: Iterable[AttemptMetrics], attr: str) -> list[float]:
    values: list[float] = []
    for attempt in attempts:
        if not attempt.success:
            continue
        value = getattr(attempt, attr)
        if value is not None:
            values.append(float(value))
    return values


def summarize_attempts(attempts: Sequence[AttemptMetrics]) -> dict[str, Any]:
    total = len(attempts)
    success_count = sum(1 for attempt in attempts if attempt.success)
    error_counts = Counter(
        attempt.error_bucket.value
        for attempt in attempts
        if attempt.error_bucket is not None
    )
    latency_values = successful_values(attempts, "latency_ms")
    ttft_values = successful_values(attempts, "ttft_ms")
    return {
        "attempts": total,
        "successes": success_count,
        "success_rate": (success_count / total) if total else None,
        "latency_ms": {
            "p50": percentile(latency_values, 50),
            "p95": percentile(latency_values, 95),
        },
        "ttft_ms": {
            "p50": percentile(ttft_values, 50),
            "p95": percentile(ttft_values, 95),
        },
        "stream_stability": (success_count / total) if total else None,
        "error_rate": ((total - success_count) / total) if total else None,
        "error_counts": dict(error_counts),
        "chunk_count_avg": (
            sum(attempt.chunk_count for attempt in attempts if attempt.success) / success_count
            if success_count
            else None
        ),
    }
