# MCP and agent tool invocations

This sequence shows how the factory checks each step against `TOOL_PERMISSIONS` in `app/tools.py` and how the MCP server in `app/mcp_server.py` exposes only the two read-only landing-zone tools. The assistant loop holds `docs:read` alone, so it calls `search_docs` and nothing else. Provisioning and approval are not reachable from MCP.

```mermaid
sequenceDiagram
  participant F as app/agent.py AccountFactory
  participant A as app/agent.py LandingZoneAssistant
  participant T as app/tools.py
  participant H as MCP host
  participant MCP as app/mcp_server.py
  participant S as app/store.py Store
  loop each factory step
    F->>F: _call(tool), denied if scope missing
    F->>T: run tool, for example apply_guardrails
  end
  A->>A: check docs:read in scopes
  A->>T: search_docs(question)
  T->>S: read handbook
  A-->>A: answer with document id as citation, or refuse
  H->>MCP: landing_zone.ask(question)
  MCP->>A: ask(question)
  A-->>MCP: kind, text, citation
  MCP-->>H: answer
  H->>MCP: landing_zone.docs(question)
  MCP->>T: search_docs(question)
  T-->>MCP: best matching document
  MCP-->>H: document or null
```
