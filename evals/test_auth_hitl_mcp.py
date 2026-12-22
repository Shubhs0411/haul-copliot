"""Tests for API auth, the human-approval graph, and the MCP server.

No API keys or network needed: LLM-backed nodes are replaced with fakes.
Run: pytest evals/test_auth_hitl_mcp.py -v
"""
from __future__ import annotations

import asyncio
import time

import jwt
import pytest
from fastapi.testclient import TestClient

from src.models.domain import QueryIntent

SERVICE_KEY = "svc-test-key"
REVIEWER_KEY = "reviewer-test-key"
JWT_SECRET = "test-secret-at-least-32-bytes-long!!"


@pytest.fixture
def auth_on(monkeypatch):
    monkeypatch.delenv("AUTH_DISABLED", raising=False)
    monkeypatch.delenv("AUTH_PUBLIC_READ", raising=False)
    monkeypatch.setenv("HAUL_API_KEYS", SERVICE_KEY)
    monkeypatch.setenv("HAUL_REVIEWER_API_KEYS", REVIEWER_KEY)
    monkeypatch.setenv("JWT_SECRET", JWT_SECRET)


@pytest.fixture
def client():
    from src.api.main import app

    return TestClient(app)


def _token(scope: str, exp_offset: int = 300) -> str:
    return jwt.encode(
        {"sub": "alice@example.com", "scope": scope, "exp": int(time.time()) + exp_offset},
        JWT_SECRET,
        algorithm="HS256",
    )


DQF = {"packet": {"employment_application": True}}


# ── Scope mapping ──────────────────────────────────────────────────────────────

def test_required_scope_mapping():
    from src.api.auth import required_scope

    assert required_scope("GET", "/health") is None
    assert required_scope("POST", "/v1/compliance/query") == "query"
    assert required_scope("POST", "/v1/ingest/pdf") == "ingest"
    assert required_scope("POST", "/v1/eval/run") == "eval"
    assert required_scope("POST", "/v1/compliance/query/hitl/abc/resume") == "hitl:approve"
    assert required_scope("POST", "/v1/compliance/query/hitl") == "query"


# ── API keys ───────────────────────────────────────────────────────────────────

def test_health_is_public(auth_on, client):
    assert client.get("/health").status_code == 200


def test_missing_credentials_rejected(auth_on, client):
    r = client.post("/v1/dqf/audit", json=DQF)
    assert r.status_code == 401


def test_wrong_api_key_rejected(auth_on, client):
    r = client.post("/v1/dqf/audit", json=DQF, headers={"X-API-Key": "nope"})
    assert r.status_code == 401


def test_service_key_can_query(auth_on, client):
    r = client.post("/v1/dqf/audit", json=DQF, headers={"X-API-Key": SERVICE_KEY})
    assert r.status_code == 200


def test_service_key_cannot_approve(auth_on, client):
    r = client.post(
        "/v1/compliance/query/hitl/t1/resume",
        json={"approved": True},
        headers={"X-API-Key": SERVICE_KEY},
    )
    assert r.status_code == 403


def test_reviewer_key_cannot_ingest(auth_on, client):
    r = client.post("/v1/ingest/text?text=hello", headers={"X-API-Key": REVIEWER_KEY})
    assert r.status_code == 403


def test_fails_closed_when_nothing_configured(monkeypatch, client):
    for var in ("AUTH_DISABLED", "AUTH_PUBLIC_READ", "HAUL_API_KEYS", "HAUL_REVIEWER_API_KEYS", "JWT_SECRET"):
        monkeypatch.delenv(var, raising=False)
    assert client.post("/v1/dqf/audit", json=DQF).status_code == 401


# ── JWT ────────────────────────────────────────────────────────────────────────

def test_jwt_with_scope_allowed(auth_on, client):
    r = client.post("/v1/dqf/audit", json=DQF, headers={"Authorization": f"Bearer {_token('query')}"})
    assert r.status_code == 200


def test_jwt_missing_scope_forbidden(auth_on, client):
    r = client.post("/v1/ingest/text?text=x", headers={"Authorization": f"Bearer {_token('query')}"})
    assert r.status_code == 403


def test_expired_jwt_rejected(auth_on, client):
    r = client.post("/v1/dqf/audit", json=DQF,
                    headers={"Authorization": f"Bearer {_token('query', exp_offset=-10)}"})
    assert r.status_code == 401
    assert "expired" in r.json()["detail"].lower()


def test_jwt_signed_with_other_secret_rejected(auth_on, client):
    bad = jwt.encode({"sub": "x", "scope": "query", "exp": int(time.time()) + 60},
                     "another-secret-that-is-32-bytes-long", algorithm="HS256")
    r = client.post("/v1/dqf/audit", json=DQF, headers={"Authorization": f"Bearer {bad}"})
    assert r.status_code == 401


# ── Public demo mode ───────────────────────────────────────────────────────────

def test_public_read_opens_queries_only(auth_on, monkeypatch, client):
    monkeypatch.setenv("AUTH_PUBLIC_READ", "true")
    assert client.post("/v1/dqf/audit", json=DQF).status_code == 200
    assert client.post("/v1/ingest/text?text=x").status_code == 401
    assert client.post("/v1/compliance/query/hitl/t/resume", json={"approved": True}).status_code == 401


# ── Ingest path restriction ────────────────────────────────────────────────────

def test_ingest_path_outside_allowed_dir_blocked(auth_on, client):
    r = client.post("/v1/ingest/pdf?path=/etc/passwd", headers={"X-API-Key": SERVICE_KEY})
    assert r.status_code == 400
    r = client.post("/v1/ingest/pdf?path=data/../../etc/passwd", headers={"X-API-Key": SERVICE_KEY})
    assert r.status_code == 400


# ── Human-approval graph (fake LLM nodes) ──────────────────────────────────────

def _fake_orchestrator(monkeypatch, db_path, intent=QueryIntent.CARRIER_VETTING):
    """Build the real HITL graph, with LLM-backed nodes replaced by fakes."""
    from src.graph import orchestrator as orch_mod

    monkeypatch.setenv("HITL_CHECKPOINT_DB", str(db_path))
    calls = {"agent": 0, "synth": 0}

    o = object.__new__(orch_mod.HaulCopilotOrchestrator)

    def router(state):
        return {**state, "intent": intent}

    def agent(state):
        calls["agent"] += 1
        return {**state, "agent_response": "DRAFT: carrier is HIGH risk, do not approve for hazmat",
                "metadata": {"agent": "carrier_vetting", "trace": "trace-1"}}

    def synth(state):
        calls["synth"] += 1
        return {**state, "agent_response": "FINAL: " + state["agent_response"]}

    o._router_node = router
    o._carrier_node = o._driver_node = o._csa_node = o._oracle_node = agent
    o._synthesizer_node = synth
    o._hitl_checkpointer = orch_mod.make_hitl_checkpointer()
    o._hitl_graph = o._build_hitl_graph()
    return o, calls


def test_gate_shows_draft_and_waits(monkeypatch, tmp_path):
    o, calls = _fake_orchestrator(monkeypatch, tmp_path / "cp.db")
    r = o.invoke_hitl("Approve DOT 2345678 for hazmat?", thread_id="t1")
    assert r["status"] == "waiting_for_human"
    payload = r["interrupts"][0]["value"]
    assert "DRAFT" in payload["draft_recommendation"]  # reviewer sees the real recommendation
    assert calls == {"agent": 1, "synth": 0}  # nothing released yet


def test_approve_releases_without_rerunning_agent(monkeypatch, tmp_path):
    o, calls = _fake_orchestrator(monkeypatch, tmp_path / "cp.db")
    o.invoke_hitl("Approve DOT 2345678 for hazmat?", thread_id="t2")
    r = o.resume_hitl("t2", approved=True, reviewer_note="ok", reviewer="reviewer-key-0")
    assert r["response"].startswith("FINAL: DRAFT")
    assert calls == {"agent": 1, "synth": 1}  # specialist LLM work not repeated on resume
    review = o.hitl_state("t2")["metadata"]["human_review"]
    assert review["approved"] is True
    assert review["decision_payload"]["reviewer"] == "reviewer-key-0"  # audit trail


def test_reject_withholds_recommendation(monkeypatch, tmp_path):
    o, calls = _fake_orchestrator(monkeypatch, tmp_path / "cp.db")
    o.invoke_hitl("Approve DOT 2345678 for hazmat?", thread_id="t3")
    r = o.resume_hitl("t3", approved=False, reviewer_note="needs insurance check")
    assert "withheld" in r["response"].lower()
    assert "DRAFT" not in r["response"]
    assert calls["synth"] == 0


def test_paused_review_survives_restart(monkeypatch, tmp_path):
    db = tmp_path / "cp.db"
    o1, _ = _fake_orchestrator(monkeypatch, db)
    o1.invoke_hitl("Approve DOT 2345678 for hazmat?", thread_id="t4")
    del o1  # simulate the server going down

    o2, calls2 = _fake_orchestrator(monkeypatch, db)  # new process, same SQLite file
    assert o2.hitl_state("t4")["has_interrupts"] is True
    r = o2.resume_hitl("t4", approved=True)
    assert r["response"].startswith("FINAL:")
    assert calls2["agent"] == 0


def test_cannot_resume_twice(monkeypatch, tmp_path):
    o, _ = _fake_orchestrator(monkeypatch, tmp_path / "cp.db")
    o.invoke_hitl("Approve DOT 2345678 for hazmat?", thread_id="t5")
    o.resume_hitl("t5", approved=True)
    with pytest.raises(ValueError):
        o.resume_hitl("t5", approved=True)


def test_low_risk_intent_skips_gate(monkeypatch, tmp_path):
    o, calls = _fake_orchestrator(monkeypatch, tmp_path / "cp.db", intent=QueryIntent.REGULATION_LOOKUP)
    r = o.invoke_hitl("What is the 11-hour driving limit?", thread_id="t6")
    assert r.get("status") != "waiting_for_human"
    assert calls == {"agent": 1, "synth": 1}


# ── MCP server ─────────────────────────────────────────────────────────────────

def test_mcp_tools_listed_and_no_approve_tool():
    from src.mcp_server import server

    tools = asyncio.run(server.list_tools())
    names = {t.name for t in tools}
    assert {"compliance_query", "review_status", "search_regulations",
            "audit_driver_qualification_file", "carrier_violation_history"} <= names
    assert not any("approve" in n or "resume" in n for n in names)  # agents can't self-approve


def test_mcp_dqf_tool_call():
    from src.mcp_server import server

    result = asyncio.run(server.call_tool(
        "audit_driver_qualification_file",
        {"packet": {"employment_application": True, "mvr_initial": False}},
    ))
    assert not result.is_error
    assert result.structured_content or result.content


def test_mcp_regulation_resource_blocks_traversal():
    from src.mcp_server import regulation_doc

    assert "Hours of Service" in regulation_doc("fmcsa_hos") or len(regulation_doc("fmcsa_hos")) > 100
    with pytest.raises(ValueError):
        regulation_doc("../../pyproject")


# ── Risk badge extraction ──────────────────────────────────────────────────────

@pytest.mark.parametrize("text,expected", [
    ("### 🚨 SAFETY STATUS: CRITICAL — CONDITIONAL\n\n**Carrier:** Red Line", "critical"),
    ("**Status:** COMPLIANT\nNo issues found.", "compliant"),
    ("Risk Level: High\nBrake violations above threshold.", "high"),
    ("**Overall Risk:** Medium", "medium"),
    ("STATUS: NON-COMPLIANT. Driver disqualified.", "non_compliant"),
    ("Compliance Status: Conditional", "conditional"),
    ("The 11-hour driving limit is set by 49 CFR 395.3(a)(3).", "unknown"),
    ("Status: highlighted below\nRisk level: low", "low"),
    ("", "unknown"),
])
def test_extract_risk_level(text, expected):
    from src.compliance import extract_risk_level

    assert extract_risk_level(text) == expected


def test_hitl_payload_reports_draft_risk():
    from src.api.main import _hitl_payload

    held = {"status": "waiting_for_human", "thread_id": "t", "intent": QueryIntent.CARRIER_VETTING,
            "interrupts": [{"id": "i", "value": {"draft_recommendation": "SAFETY STATUS: CRITICAL"}}]}
    out = _hitl_payload(held)
    assert out["risk_level"] == "critical" and out["intent"] == "carrier_vetting"


def test_resume_unknown_thread_returns_409(monkeypatch, client):
    from src.api import main

    class Fake:
        def resume_hitl(self, **kw):
            raise ValueError("No pending approval for thread nope")

    monkeypatch.setattr(main, "get_orchestrator", lambda: Fake())
    r = client.post("/v1/compliance/query/hitl/nope/resume", json={"approved": True})
    assert r.status_code == 409
