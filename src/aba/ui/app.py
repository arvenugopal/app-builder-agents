"""Streamlit Web UI for App Builder Agents (submit requirement, live graph tracker, checkpoint approvals)."""

from __future__ import annotations

import os

import httpx
import streamlit as st

API_URL = os.getenv("ABA_API_URL", "http://localhost:8000").rstrip("/")

st.set_page_config(page_title="App Builder Agents", layout="wide")
st.title("App Builder Agents — Governed Multi-Agent Workbench")
st.caption("Reference build using LangGraph, CrewAI, LangChain, and OAuth 2.0 / OIDC. Not a production system.")

with st.sidebar:
    bearer_token = st.text_input("OIDC Bearer Token (from PKCE / Device Code login)", type="password")
    headers = {"Authorization": f"Bearer {bearer_token}"} if bearer_token else {}
    st.markdown("**Checkpoints & Roles:**")
    st.caption("- `requirements`: `requester` / `admin`")
    st.caption("- `architecture`: `architect` / `admin`")
    st.caption("- `release`: `release-manager` / `admin`")

tab_submit, tab_runs, tab_audit = st.tabs(["Submit Requirement", "Live Runs & Approvals", "Audit Chain"])

with tab_submit:
    req_text = st.text_area(
        "Plain-language requirement",
        value="Build a multi-user todo app with roles (viewer, member, admin), FastAPI services, Next.js UI, Postgres, SQS queue, and OIDC auth.",
        height=120,
    )
    if st.button("Start LangGraph Run"):
        resp = httpx.post(f"{API_URL}/runs", json={"requirement": req_text}, headers=headers, timeout=60.0)
        if resp.status_code == 200:
            st.success(resp.json())
        else:
            st.error(f"{resp.status_code}: {resp.text}")

with tab_runs:
    r_resp = httpx.get(f"{API_URL}/runs", timeout=15.0)
    runs = r_resp.json().get("runs", []) if r_resp.status_code == 200 else []
    st.dataframe(runs, use_container_width=True)
    run_id = st.text_input("Run ID to Approve / Inspect")
    cp = st.selectbox("Checkpoint", ["requirements", "architecture", "release"])
    comment = st.text_input("Approval Note")
    c1, c2 = st.columns(2)
    if run_id and c1.button("Approve & Resume"):
        ar = httpx.post(
            f"{API_URL}/runs/{run_id}/approve",
            json={"checkpoint": cp, "decision": "approve", "comment": comment},
            headers=headers,
            timeout=120.0,
        )
        st.json(ar.json())
    if run_id and c2.button("Reject"):
        ar = httpx.post(
            f"{API_URL}/runs/{run_id}/approve",
            json={"checkpoint": cp, "decision": "reject", "comment": comment},
            headers=headers,
            timeout=30.0,
        )
        st.warning(ar.json())

with tab_audit:
    if st.button("Verify SHA-256 Chain"):
        st.json(httpx.get(f"{API_URL}/audit/verify", timeout=15.0).json())
    a_resp = httpx.get(f"{API_URL}/audit", timeout=15.0)
    st.dataframe(a_resp.json().get("entries", []) if a_resp.status_code == 200 else [], use_container_width=True)
