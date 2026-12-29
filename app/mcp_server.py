"""MCP server for the account factory (Model Context Protocol, FastMCP).

Run over stdio for an MCP client:  python -m app.mcp_server
Approval and provisioning are not exposed: a platform engineer approves over the REST API, and only then
is a factory run started. The assistant tool is read-only.
"""

from __future__ import annotations

from typing import Any

from mcp.server.fastmcp import FastMCP

from app.agent import LandingZoneAssistant
from app.config import Settings, get_settings
from app.llm import AnswerModel, build_model
from app.store import Store, build_store
from app.tools import search_docs

mcp = FastMCP("agent-account-factory")
_ctx: dict[str, Any] = {}


def bind(store: Store, model: AnswerModel) -> None:
    _ctx.update(store=store, model=model)


def _ensure() -> None:
    if "store" not in _ctx:
        settings: Settings = get_settings()
        bind(build_store(settings.database_url), build_model(settings))


@mcp.tool(name="landing_zone.ask")
def landing_zone_ask(question: str) -> dict[str, Any]:
    """Answer a landing-zone question from the handbook, citing the document id."""
    _ensure()
    answer = LandingZoneAssistant(_ctx["store"], _ctx["model"]).ask(question)
    return {"kind": answer.kind, "text": answer.text, "citation": answer.citation}


@mcp.tool(name="landing_zone.docs")
def landing_zone_docs(question: str) -> dict[str, Any] | None:
    """The best-matching landing-zone document for a question, or None."""
    _ensure()
    doc, _ = search_docs(_ctx["store"], question)
    return doc


if __name__ == "__main__":
    mcp.run()
