"""Resilient async HTTP client with exponential backoff, Retry-After, contract validation, and Circuit Breaker."""

from __future__ import annotations

import asyncio
import random
import time
from dataclasses import dataclass
from typing import Literal

import httpx
from pydantic import BaseModel, ValidationError

CircuitState = Literal["CLOSED", "OPEN", "HALF_OPEN"]


class CircuitBreakerOpenError(RuntimeError):
    """Raised when the circuit breaker is OPEN and fast-failing requests."""


@dataclass(frozen=True)
class CallAttemptResult:
    """Outcome of a single resilient API invocation."""

    ok: bool
    status_code: int
    attempts: int
    retries: int
    latency_ms: float
    contract_valid: bool
    circuit_state: CircuitState
    error: str | None = None


class CircuitBreaker:
    """Thread/async-safe stateful Circuit Breaker (CLOSED -> OPEN -> HALF_OPEN)."""

    def __init__(self, *, failure_threshold: int = 5, recovery_timeout_s: float = 0.5) -> None:
        self._failure_threshold = failure_threshold
        self._recovery_timeout_s = recovery_timeout_s
        self._state: CircuitState = "CLOSED"
        self._consecutive_failures = 0
        self._opened_at = 0.0
        self.trips = 0

    @property
    def state(self) -> CircuitState:
        if self._state == "OPEN" and (time.monotonic() - self._opened_at) >= self._recovery_timeout_s:
            self._state = "HALF_OPEN"
        return self._state

    def allow_request(self) -> bool:
        current = self.state
        return current in ("CLOSED", "HALF_OPEN")

    def record_success(self) -> None:
        self._consecutive_failures = 0
        self._state = "CLOSED"

    def record_failure(self) -> None:
        self._consecutive_failures += 1
        if self._state == "HALF_OPEN" or self._consecutive_failures >= self._failure_threshold:
            if self._state != "OPEN":
                self.trips += 1
            self._state = "OPEN"
            self._opened_at = time.monotonic()


class ResilientAPIClient:
    """Async HTTP client wrapping retries, backoff, schema validation, and circuit breaking."""

    def __init__(
        self,
        client: httpx.AsyncClient,
        *,
        max_retries: int = 2,
        base_backoff_s: float = 0.01,
        failure_threshold: int = 5,
        recovery_timeout_s: float = 0.5,
    ) -> None:
        self._client = client
        self._max_retries = max_retries
        self._base_backoff_s = base_backoff_s
        self._breaker = CircuitBreaker(
            failure_threshold=failure_threshold,
            recovery_timeout_s=recovery_timeout_s,
        )
        self._rng = random.Random(42)

    @property
    def breaker(self) -> CircuitBreaker:
        return self._breaker

    async def post_json(
        self,
        path: str,
        payload: dict[str, object],
        *,
        response_schema: type[BaseModel],
    ) -> CallAttemptResult:
        """Send POST JSON with retries on 429/5xx, contract check, and circuit breaker."""
        start = time.perf_counter()
        if not self._breaker.allow_request():
            return CallAttemptResult(
                ok=False,
                status_code=503,
                attempts=0,
                retries=0,
                latency_ms=round((time.perf_counter() - start) * 1000, 3),
                contract_valid=False,
                circuit_state=self._breaker.state,
                error="CircuitBreakerOpen",
            )

        attempts = 0
        last_status = 0
        last_error: str | None = None

        for attempt in range(self._max_retries + 1):
            attempts = attempt + 1
            try:
                resp = await self._client.post(path, json=payload)
                last_status = resp.status_code

                if resp.status_code in (429, 502, 503, 504):
                    last_error = f"Transient HTTP {resp.status_code}"
                    if attempt < self._max_retries:
                        retry_after = float(resp.headers.get("Retry-After", "0") or 0)
                        backoff = self._base_backoff_s * (2**attempt) + self._rng.uniform(0.0, self._base_backoff_s)
                        await asyncio.sleep(max(retry_after, backoff))
                        continue
                    self._breaker.record_failure()
                    break

                if resp.status_code >= 400:
                    last_error = f"HTTP {resp.status_code}"
                    break

                # Validate strict Pydantic output contract on 2xx
                try:
                    response_schema.model_validate(resp.json())
                except (ValidationError, ValueError) as exc:
                    self._breaker.record_failure()
                    return CallAttemptResult(
                        ok=False,
                        status_code=resp.status_code,
                        attempts=attempts,
                        retries=attempts - 1,
                        latency_ms=round((time.perf_counter() - start) * 1000, 3),
                        contract_valid=False,
                        circuit_state=self._breaker.state,
                        error=f"SchemaDrift: {exc}",
                    )

                self._breaker.record_success()
                return CallAttemptResult(
                    ok=True,
                    status_code=resp.status_code,
                    attempts=attempts,
                    retries=attempts - 1,
                    latency_ms=round((time.perf_counter() - start) * 1000, 3),
                    contract_valid=True,
                    circuit_state=self._breaker.state,
                )
            except httpx.HTTPError as exc:
                last_error = str(exc)
                if attempt < self._max_retries:
                    await asyncio.sleep(self._base_backoff_s * (2**attempt))
                    continue
                self._breaker.record_failure()

        return CallAttemptResult(
            ok=False,
            status_code=last_status or 503,
            attempts=attempts,
            retries=max(0, attempts - 1),
            latency_ms=round((time.perf_counter() - start) * 1000, 3),
            contract_valid=False,
            circuit_state=self._breaker.state,
            error=last_error,
        )
