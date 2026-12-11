"""Adversarial & boundary OpenAPI/Pydantic contract fuzzer."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

import httpx
from pydantic import ValidationError

from api_contract_chaos_lab.chaos import VerifyCitizenResponse


@dataclass(frozen=True)
class FuzzCase:
    """Single boundary or adversarial API fuzz test vector."""

    name: str
    payload: dict[str, Any]
    expect_valid: bool


@dataclass(frozen=True)
class FuzzCaseResult:
    """Observed contract compliance outcome for one fuzz case."""

    name: str
    expect_valid: bool
    status_code: int
    passed: bool
    detail: str


DEFAULT_FUZZ_CASES: tuple[FuzzCase, ...] = (
    FuzzCase(
        "valid_citizen_low",
        {"national_id": "1100702345676", "full_name": "สมชาย ใจดี", "amount_thb": 1500.0},
        True,
    ),
    FuzzCase(
        "valid_citizen_high",
        {"national_id": "3181960013380", "full_name": "กัญญา สุขสำราญ", "amount_thb": 750000.0},
        True,
    ),
    FuzzCase(
        "invalid_national_id_prefix_9",
        {"national_id": "9100702345676", "full_name": "สมชาย", "amount_thb": 500.0},
        False,
    ),
    FuzzCase(
        "invalid_national_id_short",
        {"national_id": "12345", "full_name": "สมชาย", "amount_thb": 500.0},
        False,
    ),
    FuzzCase(
        "negative_amount",
        {"national_id": "1100702345676", "full_name": "สมชาย", "amount_thb": -100.0},
        False,
    ),
    FuzzCase(
        "excessive_amount",
        {"national_id": "1100702345676", "full_name": "สมชาย", "amount_thb": 999_999_999.0},
        False,
    ),
    FuzzCase(
        "sqli_in_national_id",
        {"national_id": "1' OR '1'='1", "full_name": "admin", "amount_thb": 100.0},
        False,
    ),
    FuzzCase(
        "missing_required_field",
        {"national_id": "1100702345676", "amount_thb": 100.0},
        False,
    ),
    FuzzCase(
        "wrong_type_amount_string",
        {"national_id": "1100702345676", "full_name": "สมชาย", "amount_thb": "not-a-number"},
        False,
    ),
)


async def run_contract_fuzz(
    client: httpx.AsyncClient,
    *,
    endpoint: str = "/v1/verify",
    cases: tuple[FuzzCase, ...] = DEFAULT_FUZZ_CASES,
) -> dict[str, Any]:
    """Run fuzz cases against ``endpoint`` and verify zero 500s and strict 200 contracts."""
    results: list[FuzzCaseResult] = []

    for case in cases:
        resp = await client.post(endpoint, json=case.payload)
        code = resp.status_code

        if code >= 500:
            results.append(FuzzCaseResult(case.name, case.expect_valid, code, False, "Server 5xx crash"))
            continue

        if case.expect_valid:
            if code != 200:
                results.append(FuzzCaseResult(case.name, True, code, False, f"Expected 200, got {code}"))
                continue
            try:
                VerifyCitizenResponse.model_validate(resp.json())
                results.append(FuzzCaseResult(case.name, True, code, True, "Valid 200 contract"))
            except (ValidationError, ValueError) as exc:
                results.append(FuzzCaseResult(case.name, True, code, False, f"Contract violation: {exc}"))
        else:
            if code in (400, 422):
                results.append(FuzzCaseResult(case.name, False, code, True, f"Rejected cleanly with {code}"))
            else:
                results.append(FuzzCaseResult(case.name, False, code, False, f"Expected 400/422, got {code}"))

    passed = sum(1 for r in results if r.passed)
    return {
        "total_cases": len(results),
        "passed": passed,
        "contract_pass_rate": round(passed / len(results), 4) if results else 1.0,
        "server_5xx_count": sum(1 for r in results if r.status_code >= 500),
        "details": [asdict(r) for r in results],
    }
