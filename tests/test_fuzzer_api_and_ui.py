"""Integration tests for OpenAPI/Pydantic fuzzer, FastAPI control plane, and Streamlit UI."""

from __future__ import annotations

import asyncio
from pathlib import Path

import httpx
from fastapi.testclient import TestClient
from streamlit.testing.v1 import AppTest

from api_contract_chaos_lab.api import create_app
from api_contract_chaos_lab.chaos import create_chaos_target_app
from api_contract_chaos_lab.fuzzer import run_contract_fuzz


def test_adversarial_contract_fuzzer_zero_500s() -> None:
    target = create_chaos_target_app()

    async def _fuzz():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=target), base_url="http://chaos") as client:
            return await run_contract_fuzz(client)

    report = asyncio.run(_fuzz())
    assert report["contract_pass_rate"] == 1.0
    assert report["server_5xx_count"] == 0


def test_control_plane_fastapi_endpoints() -> None:
    app = create_app()
    with TestClient(app) as client:
        assert client.get("/health").status_code == 200

        fuzz = client.post("/v1/fuzz")
        assert fuzz.status_code == 200
        assert fuzz.json()["contract_pass_rate"] == 1.0

        bench = client.post(
            "/v1/load-bench",
            json={"preset": "RATE_LIMITED", "total_requests": 20, "concurrency": 4, "max_retries": 2},
        )
        assert bench.status_code == 200
        assert bench.json()["total_requests"] == 20
        assert bench.json()["p95_ms"] >= bench.json()["p50_ms"]


def test_streamlit_chaos_console() -> None:
    app_path = Path(__file__).resolve().parent.parent / "app.py"
    at = AppTest.from_file(app_path, default_timeout=20)
    at.run()
    assert not at.exception
    assert len(at.dataframe) >= 1
