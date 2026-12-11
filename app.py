"""Streamlit Chaos Engineering, Contract Fuzzing & Latency Percentile Console."""

from __future__ import annotations

import asyncio

import httpx
import pandas as pd
import plotly.express as px
import streamlit as st

from api_contract_chaos_lab.benchmark import run_inprocess_scenario
from api_contract_chaos_lab.chaos import ChaosPreset, create_chaos_target_app
from api_contract_chaos_lab.fuzzer import run_contract_fuzz

st.set_page_config(page_title="API Contract & Chaos Lab", layout="wide")
st.title("API Contract & Chaos Engineering Lab")
st.caption("OpenAPI/Pydantic Contract Fuzzer, Fault-Injection Chaos Proxy, Circuit Breaker & p50/p95/p99 Load Bench")

with st.sidebar:
    st.header("Chaos Load Parameters")
    preset: ChaosPreset = st.selectbox(
        "Fault Injection Preset",
        options=["FLAKY_503", "RATE_LIMITED", "SCHEMA_DRIFT", "DEGRADED_LATENCY", "HEALTHY"],
        index=0,
    )
    total_requests = st.slider("Total Requests", 10, 120, 40)
    concurrency = st.slider("Concurrency", 1, 20, 8)
    max_retries = st.slider("Client Max Retries", 0, 4, 2)

tab_load, tab_fuzz = st.tabs(["1. Chaos Load & Circuit Breaker", "2. Adversarial Contract Fuzzer"])

with tab_load:
    if st.button("Run Chaos Load Benchmark", type="primary") or "last_bench" not in st.session_state:
        st.session_state["last_bench"] = asyncio.run(
            run_inprocess_scenario(
                preset,
                total_requests=total_requests,
                concurrency=concurrency,
                max_retries=max_retries,
            )
        )

    bench = st.session_state["last_bench"]
    k1, k2, k3, k4, k5 = st.columns(5)
    k1.metric("Success Rate", f"{bench['success_rate'] * 100:.1f}%")
    k2.metric("p50 / p95 Latency", f"{bench['p50_ms']} / {bench['p95_ms']} ms")
    k3.metric("Throughput", f"{bench['rps']} req/s")
    k4.metric("Retries Triggered", bench["retries_triggered"])
    k5.metric("Contract Violations", bench["contract_violations"])

    lat_df = pd.DataFrame(
        {
            "request_idx": list(range(1, len(bench["latencies_ms"]) + 1)),
            "latency_ms": bench["latencies_ms"],
        }
    )
    c1, c2 = st.columns(2)
    c1.plotly_chart(
        px.histogram(lat_df, x="latency_ms", nbins=20, title=f"Latency Distribution ({bench['preset']})"),
        width="stretch",
    )
    status_df = pd.DataFrame([{"status_code": k, "count": v} for k, v in bench["status_counts"].items()])
    c2.plotly_chart(
        px.bar(status_df, x="status_code", y="count", title="HTTP Status Code Breakdown"),
        width="stretch",
    )

with tab_fuzz:
    if st.button("Run Adversarial Contract Fuzzer", type="primary") or "last_fuzz" not in st.session_state:
        target = create_chaos_target_app()

        async def _fuzz():
            transport = httpx.ASGITransport(app=target)
            async with httpx.AsyncClient(transport=transport, base_url="http://chaos-target") as c:
                return await run_contract_fuzz(c)

        st.session_state["last_fuzz"] = asyncio.run(_fuzz())

    fuzz = st.session_state["last_fuzz"]
    f1, f2, f3 = st.columns(3)
    f1.metric("Fuzz Cases Passed", f"{fuzz['passed']} / {fuzz['total_cases']}")
    f2.metric("Contract Pass Rate", f"{fuzz['contract_pass_rate'] * 100:.1f}%")
    f3.metric("Server 5xx Crashes", fuzz["server_5xx_count"])
    st.dataframe(pd.DataFrame(fuzz["details"]), width="stretch")
