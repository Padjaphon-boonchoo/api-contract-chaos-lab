"""FastAPI Control Plane exposing Chaos Target, Contract Fuzzer, and Load Bench endpoints."""

from __future__ import annotations

from typing import Any

import httpx
from fastapi import FastAPI
from pydantic import BaseModel, Field

from api_contract_chaos_lab import __version__
from api_contract_chaos_lab.benchmark import run_inprocess_scenario
from api_contract_chaos_lab.chaos import ChaosPreset, create_chaos_target_app
from api_contract_chaos_lab.fuzzer import run_contract_fuzz


class LoadRunRequest(BaseModel):
    """Trigger an in-process chaos load benchmark."""

    preset: ChaosPreset = "FLAKY_503"
    total_requests: int = Field(default=40, ge=5, le=300)
    concurrency: int = Field(default=8, ge=1, le=50)
    max_retries: int = Field(default=2, ge=0, le=5)


def create_app() -> FastAPI:
    """Create the Chaos Lab Control Plane FastAPI app."""
    app = FastAPI(
        title="API Contract & Chaos Lab",
        description="OpenAPI/Pydantic Contract Fuzzer, Chaos Fault-Injection, Circuit Breaker & p95 Load Bench.",
        version=__version__,
    )
    chaos_target = create_chaos_target_app()

    @app.get("/health", tags=["system"])
    def health() -> dict[str, str]:
        return {"status": "ok", "version": __version__}

    @app.post("/v1/fuzz", tags=["fuzzer"])
    async def run_fuzz() -> dict[str, Any]:
        transport = httpx.ASGITransport(app=chaos_target)
        async with httpx.AsyncClient(transport=transport, base_url="http://chaos-target") as client:
            return await run_contract_fuzz(client)

    @app.post("/v1/load-bench", tags=["benchmark"])
    async def run_load(payload: LoadRunRequest) -> dict[str, Any]:
        return await run_inprocess_scenario(
            payload.preset,
            total_requests=payload.total_requests,
            concurrency=payload.concurrency,
            max_retries=payload.max_retries,
        )

    return app


app = create_app()
