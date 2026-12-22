"""MCP server: exposes Haul Copilot's compliance tools to any MCP client
(Claude Code, Claude Desktop, or your own agent).

Run (stdio):
    python -m src.mcp_server

Claude Code:
    claude mcp add haul-copilot -- python -m src.mcp_server

Design choices:
* Sensitive questions (carrier vetting, driver qualification, multi-domain) go
  through the human-approval graph. The tool returns the draft and a thread_id,
  and the recommendation is only released after a reviewer approves it.
* There is deliberately NO approve tool. An agent must not be able to approve
  its own recommendation; approval happens through the API's reviewer endpoint,
  which needs the hitl:approve scope.
* Set HITL_CHECKPOINT_DB to the same SQLite file as the API so a review started
  here can be approved there.
* stdio only for now. A remote (HTTP) transport would need OAuth on the MCP
  endpoint before exposing it.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

load_dotenv()

from mcp.server.mcpserver import MCPServer  # noqa: E402
from mcp.types import ToolAnnotations  # noqa: E402

from src.compliance import audit_dqf_packet  # noqa: E402

REGULATIONS_DIR = Path(__file__).resolve().parent.parent / "data" / "regulations"
READ_ONLY = ToolAnnotations(read_only_hint=True, destructive_hint=False, open_world_hint=False)

server = MCPServer(
    name="haul-copilot",
    instructions=(
        "Transportation compliance tools for FMCSA, DOT, CSA and 49 CFR. "
        "Carrier vetting and driver qualification answers are held for human approval: "
        "report the draft and thread_id to the user and say a reviewer must approve it. "
        "Never present a held draft as a final decision."
    ),
)


@lru_cache(maxsize=1)
def _orchestrator() -> Any:
    from src.graph.orchestrator import HaulCopilotOrchestrator

    return HaulCopilotOrchestrator()


@lru_cache(maxsize=1)
def _kb() -> Any:
    from src.knowledge.vectorstore import FreightKnowledgeBase

    kb = FreightKnowledgeBase()
    kb.ingest()
    return kb


def _jsonable(result: dict[str, Any]) -> dict[str, Any]:
    intent = result.get("intent")
    return {**result, "intent": intent.value if hasattr(intent, "value") else intent}


@server.tool(annotations=READ_ONLY)
def compliance_query(query: str) -> dict[str, Any]:
    """Answer an FMCSA/DOT/CSA compliance question with cited regulations.

    Carrier vetting and driver qualification questions return
    status="waiting_for_human" with a draft recommendation and a thread_id;
    the final answer is released only after a human reviewer approves it.
    """
    return _jsonable(_orchestrator().invoke_hitl(query=query))


@server.tool(annotations=READ_ONLY)
def review_status(thread_id: str) -> dict[str, Any]:
    """Check whether a held recommendation has been approved, rejected, or is still pending."""
    state = _orchestrator().hitl_state(thread_id=thread_id)
    review = state.get("metadata", {}).get("human_review")
    if state.get("has_interrupts"):
        status = "waiting_for_human"
    elif review and not review.get("approved"):
        status = "rejected"
    elif state.get("response"):
        status = "released"
    else:
        status = "unknown_thread"
    return {"thread_id": thread_id, "status": status,
            "response": state.get("response") if status == "released" else None}


@server.tool(annotations=READ_ONLY)
def search_regulations(query: str, n_results: int = 5, category: str | None = None) -> list[dict[str, Any]]:
    """Semantic search over indexed FMCSA/CFR regulation text. Returns chunks with sources."""
    n_results = max(1, min(int(n_results), 20))
    return _kb().search(query=query, n_results=n_results, category_filter=category)


@server.tool(annotations=READ_ONLY)
def audit_driver_qualification_file(packet: dict[str, Any]) -> dict[str, Any]:
    """Audit a driver qualification (DQF) packet for missing or stale items under 49 CFR 391.

    Example packet keys: employment_application, mvr_initial, mvr_annual_review_date,
    medical_certificate_expiration, road_test_or_cdl_copy, clearinghouse_preemployment_query.
    """
    return audit_dqf_packet(packet)


@server.tool(annotations=READ_ONLY)
def carrier_violation_history(dot_number: str) -> dict[str, Any]:
    """Knowledge-graph facts for a carrier: violation history and most-cited regulations."""
    from src.knowledge.graph import get_graph

    graph = get_graph()
    return {
        "violation_history": graph.get_carrier_violation_history(dot_number),
        "top_cited_regulations": graph.get_top_cited_regulations(dot_number),
    }


@server.resource("regulation://{name}", mime_type="text/markdown",
                 description="Bundled regulation summaries, e.g. regulation://fmcsa_hos")
def regulation_doc(name: str) -> str:
    path = (REGULATIONS_DIR / f"{name}.md").resolve()
    if REGULATIONS_DIR.resolve() not in path.parents or not path.is_file():
        available = sorted(p.stem for p in REGULATIONS_DIR.glob("*.md"))
        raise ValueError(f"Unknown regulation doc '{name}'. Available: {available}")
    return path.read_text(encoding="utf-8")


def main() -> None:
    server.run("stdio")


if __name__ == "__main__":
    main()
