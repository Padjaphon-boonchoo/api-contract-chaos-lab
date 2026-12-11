"""CLI entrypoint for running API contract fuzzing and chaos load benchmarks."""

from __future__ import annotations

import argparse
import asyncio
import json

import httpx

from api_contract_chaos_lab.benchmark import run_inprocess_scenario
from api_contract_chaos_lab.chaos import ChaosPreset, create_chaos_target_app
from api_contract_chaos_lab.fuzzer import run_contract_fuzz


async def _run_demo() -> dict[str, object]:
    healthy_app = create_chaos_target_app()
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=healthy_app), base_url="http://chaos-target") as c:
        fuzz_report = await run_contract_fuzz(c)

    presets: tuple[ChaosPreset, ...] = ("HEALTHY", "FLAKY_503", "RATE_LIMITED", "SCHEMA_DRIFT")
    scenarios: dict[str, object] = {}
    for preset in presets:
        res = await run_inprocess_scenario(preset, total_requests=36, concurrency=6, max_retries=2)
        res.pop("latencies_ms", None)
        scenarios[preset] = res

    return {
        "contract_fuzz": {k: v for k, v in fuzz_report.items() if k != "details"},
        "chaos_scenarios": scenarios,
    }


def main() -> None:
    """Execute chaos-lab subcommands (demo, fuzz, load)."""
    parser = argparse.ArgumentParser(description="API Contract Fuzzer, Chaos Proxy & p95 Load Bench")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("demo", help="Run full contract fuzz + multi-preset chaos resilience benchmark.")

    load_p = sub.add_parser("load", help="Run load benchmark under a specific chaos preset.")
    load_p.add_argument(
        "--preset",
        default="FLAKY_503",
        choices=["HEALTHY", "DEGRADED_LATENCY", "FLAKY_503", "RATE_LIMITED", "SCHEMA_DRIFT"],
    )
    load_p.add_argument("--requests", type=int, default=40)
    load_p.add_argument("--concurrency", type=int, default=8)
    load_p.add_argument("--retries", type=int, default=2)

    args = parser.parse_args()
    if args.command == "demo":
        print(json.dumps(asyncio.run(_run_demo()), indent=2))
        return

    if args.command == "load":
        res = asyncio.run(
            run_inprocess_scenario(
                args.preset,
                total_requests=args.requests,
                concurrency=args.concurrency,
                max_retries=args.retries,
            )
        )
        res.pop("latencies_ms", None)
        print(json.dumps(res, indent=2))


if __name__ == "__main__":
    main()
