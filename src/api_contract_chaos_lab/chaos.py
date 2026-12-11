"""Configurable Chaos Target API simulating upstream latency, 503s, 429s, and schema drift."""

from __future__ import annotations

import asyncio
import random
import re
from dataclasses import dataclass
from typing import Any, Literal

from fastapi import FastAPI, HTTPException, Response, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, field_validator

ChaosPreset = Literal["HEALTHY", "DEGRADED_LATENCY", "FLAKY_503", "RATE_LIMITED", "SCHEMA_DRIFT"]


@dataclass
class ChaosConfig:
    """Mutable runtime chaos injection parameters."""

    base_latency_ms: float = 0.0
    jitter_ms: float = 0.0
    error_503_rate: float = 0.0
    rate_limit_429_rate: float = 0.0
    schema_drift_rate: float = 0.0
    seed: int = 42


def preset_to_config(preset: ChaosPreset) -> ChaosConfig:
    """Return calibrated ChaosConfig for common resilience test scenarios."""
    if preset == "DEGRADED_LATENCY":
        return ChaosConfig(base_latency_ms=45.0, jitter_ms=80.0, error_503_rate=0.05)
    if preset == "FLAKY_503":
        return ChaosConfig(base_latency_ms=10.0, jitter_ms=15.0, error_503_rate=0.45)
    if preset == "RATE_LIMITED":
        return ChaosConfig(base_latency_ms=5.0, rate_limit_429_rate=0.35)
    if preset == "SCHEMA_DRIFT":
        return ChaosConfig(base_latency_ms=5.0, schema_drift_rate=0.30)
    return ChaosConfig()


class VerifyCitizenRequest(BaseModel):
    """Strict input contract for a sample government citizen-verification API."""

    national_id: str = Field(..., min_length=13, max_length=13)
    full_name: str = Field(..., min_length=2, max_length=120)
    amount_thb: float = Field(..., gt=0, le=10_000_000)

    @field_validator("national_id")
    @classmethod
    def check_digits(cls, value: str) -> str:
        if not re.fullmatch(r"[1-8]\d{12}", value):
            raise ValueError("national_id must be 13 digits starting with 1-8")
        return value


class VerifyCitizenResponse(BaseModel):
    """Strict output contract expected by downstream consumers."""

    national_id: str
    verified: bool
    risk_tier: Literal["LOW", "MEDIUM", "HIGH"]
    eligible_amount_thb: float


def create_chaos_target_app(config: ChaosConfig | None = None) -> FastAPI:
    """Create a FastAPI service with controllable chaos fault injection."""
    cfg = config or ChaosConfig()
    rng = random.Random(cfg.seed)

    app = FastAPI(title="Chaos Target Verification API", version="0.1.0")
    app.state.chaos_config = cfg

    @app.get("/health")
    def health() -> dict[str, Any]:
        return {"status": "ok", "chaos": cfg.__dict__}

    @app.post("/v1/chaos/config")
    def update_chaos(preset: ChaosPreset) -> dict[str, Any]:
        new_cfg = preset_to_config(preset)
        cfg.base_latency_ms = new_cfg.base_latency_ms
        cfg.jitter_ms = new_cfg.jitter_ms
        cfg.error_503_rate = new_cfg.error_503_rate
        cfg.rate_limit_429_rate = new_cfg.rate_limit_429_rate
        cfg.schema_drift_rate = new_cfg.schema_drift_rate
        return {"preset": preset, "config": cfg.__dict__}

    @app.post("/v1/verify", response_model=VerifyCitizenResponse)
    async def verify(payload: VerifyCitizenRequest, response: Response) -> Any:
        delay_ms = max(0.0, cfg.base_latency_ms + rng.uniform(0.0, cfg.jitter_ms))
        if delay_ms > 0:
            await asyncio.sleep(delay_ms / 1000.0)

        if rng.random() < cfg.rate_limit_429_rate:
            return JSONResponse(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                content={"detail": "Upstream rate limit exceeded"},
                headers={"Retry-After": "0"},
            )

        if rng.random() < cfg.error_503_rate:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Simulated upstream 503 failure",
            )

        if rng.random() < cfg.schema_drift_rate:
            # Intentional contract violation: wrong type for eligible_amount_thb + missing risk_tier
            return JSONResponse(
                status_code=status.HTTP_200_OK,
                content={
                    "national_id": payload.national_id,
                    "verified": "yes",
                    "eligible_amount_thb": "N/A",
                },
            )

        tier = "HIGH" if payload.amount_thb > 500_000 else ("MEDIUM" if payload.amount_thb > 50_000 else "LOW")
        response.headers["X-Chaos-Delay-Ms"] = f"{delay_ms:.2f}"
        return VerifyCitizenResponse(
            national_id=payload.national_id,
            verified=True,
            risk_tier=tier,
            eligible_amount_thb=round(payload.amount_thb, 2),
        )

    return app
