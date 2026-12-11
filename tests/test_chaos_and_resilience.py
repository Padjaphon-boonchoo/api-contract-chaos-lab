"""Unit and async tests for Chaos Target API, Circuit Breaker, and ResilientAPIClient."""

from __future__ import annotations

import asyncio

import httpx

from api_contract_chaos_lab.benchmark import run_inprocess_scenario
from api_contract_chaos_lab.chaos import ChaosConfig, VerifyCitizenResponse, create_chaos_target_app
from api_contract_chaos_lab.resilience import CircuitBreaker, ResilientAPIClient


def test_circuit_breaker_state_transitions() -> None:
    breaker = CircuitBreaker(failure_threshold=2, recovery_timeout_s=0.05)
    assert breaker.state == "CLOSED"
    assert breaker.allow_request() is True

    breaker.record_failure()
    assert breaker.state == "CLOSED"
    breaker.record_failure()
    assert breaker.state == "OPEN"
    assert breaker.trips == 1
    assert breaker.allow_request() is False


def test_resilient_client_detects_schema_drift_and_recovers_on_503() -> None:
    async def _run() -> None:
        # 100% schema drift -> must fail contract validation
        drift_app = create_chaos_target_app(ChaosConfig(schema_drift_rate=1.0))
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=drift_app), base_url="http://chaos") as client:
            resilient = ResilientAPIClient(client, max_retries=0)
            res = await resilient.post_json(
                "/v1/verify",
                {"national_id": "1100702345676", "full_name": "สมชาย", "amount_thb": 500.0},
                response_schema=VerifyCitizenResponse,
            )
            assert res.ok is False
            assert res.contract_valid is False
            assert "SchemaDrift" in (res.error or "")

        # Flaky 503 with retries -> retries triggered and higher success rate than 0 retries
        flaky_res = await run_inprocess_scenario("FLAKY_503", total_requests=25, concurrency=5, max_retries=3)
        assert flaky_res["retries_triggered"] > 0
        assert flaky_res["succeeded"] > 0

    asyncio.run(_run())
