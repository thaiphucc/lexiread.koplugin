"""Descriptive latency statistics using nearest-rank tail percentiles."""
import math
import statistics


def summarize(samples, signed=False):
    values = sorted(float(value) for value in samples)
    if not values:
        raise ValueError("Latency sample must be non-empty")
    if any(not math.isfinite(value) or (not signed and value < 0) for value in values):
        raise ValueError("Latencies must be finite and non-negative unless explicitly signed")

    def rank(proportion):
        return values[math.ceil(proportion * len(values)) - 1]

    return {
        "count": len(values),
        "min_ms": values[0],
        "median_ms": statistics.median(values),
        "p95_ms": rank(0.95),
        "p99_ms": rank(0.99),
        "max_ms": values[-1],
        "method": "median; nearest-rank p95/p99",
    }
