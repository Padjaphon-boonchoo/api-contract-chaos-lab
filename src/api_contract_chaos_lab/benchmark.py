"""Concurrent async load runner and latency percentile calculator."""

from __future__ import annotations

import asyncio
import math
import time
from collections import Counter
from typing import Any

import httpx

from api_contract_chaos_lab.chaos import (
    ChaosConfig,
    ChaosPreset,
    VerifyCitizenResponse,
    create_chaos_target_app,
    preset_to_config,
)
from api_contract_chaos_lab.resilience import CallAttemptResult, ResilientAPIClient


def percentile(sorted_values: list[float], pct: float) -> float:
    """Compute nearest-rank percentile from a sorted list of floats."""
    if not sorted_values:
        return 0.0
    idx = max(0, min(len(sorted_values) - 1, math.ceil((pct / 100.0) * len(sorted_values)) - 1))
    return round(sorted_values[idx], 2)


async def run_load_benchmark(
    client: httpx.AsyncClient,
    *,
    total_requests: int = 60,
    concurrency: int = 10,
    max_retries: int = 2,
    failure_threshold: int = 8,
) -> dict[str, Any]:
    """Execute concurrent resilient API calls and report p50/p95/p99 and contract metrics."""
    resilient = ResilientAPIClient(
        client,
        max_retries=max_retries,
        base_backoff_s=0.005,
        failure_threshold=failure_threshold,
        recovery_timeout_s=0.25,
    )
    sem = asyncio.Semaphore(max(1, concurrency))
    payload = {"national_id": "1100702345676", "full_name": "สมชาย ใจดี", "amount_thb": 12500.0}

    async def _one() -> CallAttemptResult:
        async with sem:
            return await resilient.post_json("/v1/verify", payload, response_schema=VerifyCitizenResponse)

    t0 = time.perf_counter()
    outcomes = await asyncio.gather(*(_one() for _ in range(total_requests)))
    wall_s = max(0.001, time.perf_counter() - t0)

    latencies = sorted(r.latency_ms for r in outcomes)
    status_counts = Counter(str(r.status_code) for r in outcomes)
    ok_count = sum(1 for r in outcomes if r.ok)
    contract_violations = sum(1 for r in outcomes if (r.status_code == 200 and not r.contract_valid))
    total_retries = sum(r.retries for r in outcomes)

    return {
        "total_requests": total_requests,
        "concurrency": concurrency,
        "succeeded": ok_count,
        "failed": total_requests - ok_count,
        "success_rate": round(ok_count / total_requests, 4) if total_requests else 0.0,
        "rps": round(total_requests / wall_s, 2),
        "p50_ms": percentile(latencies, 50),
        "p95_ms": percentile(latencies, 95),
        "p99_ms": percentile(latencies, 99),
        "retries_triggered": total_retries,
        "circuit_trips": resilient.breaker.trips,
        "contract_violations": contract_violations,
        "status_counts": dict(sorted(status_counts.items())),
        "latencies_ms": [r.latency_ms for r in outcomes],
    }


async def run_inprocess_scenario(
    preset: ChaosPreset,
    *,
    total_requests: int = 40,
    concurrency: int = 8,
    max_retries: int = 2,
) -> dict[str, Any]:
    """Run a self-contained in-process ASGI benchmark against a Chaos preset."""
    cfg: ChaosConfig = preset_to_config(preset)
    target_app = create_chaos_target_app(cfg)
    transport = httpx.ASGITransport(app=target_app)
    async with httpx.AsyncClient(transport=transport, base_url="http://chaos-target") as client:
        bench = await run_load_benchmark(
            client,
            total_requests=total_requests,
            concurrency=concurrency,
            max_retries=max_retries,
        )
    bench["preset"] = preset
    return bench
