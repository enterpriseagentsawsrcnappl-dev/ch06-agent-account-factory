import asyncio

from app import mcp_server


def _call(name, args):
    return asyncio.run(mcp_server.mcp.call_tool(name, args))


def test_mcp_exposes_only_read_only_landing_zone_tools():
    names = {t.name for t in asyncio.run(mcp_server.mcp.list_tools())}
    assert names == {"landing_zone.ask", "landing_zone.docs"}


def test_mcp_ask_returns_a_cited_answer(store):
    from app.llm import OfflineModel
    mcp_server.bind(store, OfflineModel())
    assert "LZ-02" in str(_call("landing_zone.ask", {"question": "Which guardrails apply to every agent account?"}))
