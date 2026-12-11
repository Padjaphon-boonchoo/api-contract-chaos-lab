# API Contract & Chaos Lab

**OpenAPI/Pydantic Contract Fuzzer**, **Fault-Injection Chaos Target API** (latency jitter, `503`, `429 + Retry-After`, and `schema_drift`), **Stateful Circuit Breaker + Exponential Backoff Client**, and **p50/p95/p99 Concurrent Load Bench**.

[![CI](https://github.com/Padjaphon-boonchoo/api-contract-chaos-lab/actions/workflows/ci.yml/badge.svg)](https://github.com/Padjaphon-boonchoo/api-contract-chaos-lab/actions/workflows/ci.yml)

## Architecture

```mermaid
flowchart LR
    FUZZ["Adversarial Contract Fuzzer (SQLi, Types, Bounds)"] --> API["Chaos Target API (/v1/verify)"]
    LOAD["Async Concurrent Load Runner"] --> RES["ResilientAPIClient (Backoff + Circuit Breaker)"]
    RES --> API
    API -- "429 / 503 / Latency / Schema Drift" --> RES
    RES --> MET["p50/p95/p99 Latency, Circuit Trips, Schema Violations"]
```

## Benchmark Demo (`uv run chaos-lab demo`)

Measured across 9 adversarial fuzz cases and 36 concurrent requests per chaos preset (`concurrency=6`, `max_retries=2`):

| Scenario | Success Rate | p50 / p95 Latency | Retries | Contract Violations |
|---|---:|---:|---:|---:|
| `HEALTHY` | **100.00%** (`36/36`) | `0.19 / 0.29 ms` | 0 | 0 |
| `FLAKY_503` (45% fault) | **88.89%** (`32/36`) | `21.3 / 83.3 ms` | 23 | 0 |
| `RATE_LIMITED` (35% 429) | **91.67%** (`33/36`) | `6.0 / 36.83 ms` | 16 | 0 |
| `SCHEMA_DRIFT` (30% bad JSON) | **63.89%** (`23/36`) | `5.68 / 6.54 ms` | 0 | **13 caught** |

Adversarial Contract Fuzzing: **9 / 9 passed (100%)**, **0 server 5xx crashes**.

## Quickstart

```zsh
# 1. Install dependencies
uv sync

# 2. Run full contract fuzz + multi-preset chaos resilience demo
uv run chaos-lab demo

# 3. Stress-test specific chaos preset
uv run chaos-lab load --preset FLAKY_503 --requests 60 --concurrency 10 --retries 2

# 4. Launch Streamlit Chaos Console or FastAPI Control Plane
uv run streamlit run app.py
uv run uvicorn api_contract_chaos_lab.api:app --reload
```

## Quality Checks

```zsh
uv run ruff check .
uv run ruff format --check .
uv run pytest -q
```
