# Architecture: agent team account factory

This diagram shows the factory workflow, the landing-zone adapter it calls, the inventory and the read-only assistant. The REST routes in `app/main.py` drive the LangGraph `AccountFactory` in `app/agent.py`, which calls the tools in `app/tools.py` through the `TOOL_PERMISSIONS` scope check. The `SimulatedLandingZone` is the offline default and keeps its state in the store, while `AwsLandingZone` covers only the Service Catalog provision step in this project.

```mermaid
flowchart LR
  Lead["Team lead, X-Requester-Id"] --> API["app/main.py REST routes"]
  Engineer["Platform engineer, X-Approver-Id"] --> API
  MCP["app/mcp_server.py FastMCP tools, read-only"] --> Assistant
  API --> Factory["app/agent.py AccountFactory, LangGraph StateGraph"]
  API --> Assistant["app/agent.py LandingZoneAssistant, docs:read only"]
  API --> Drift["app/tools.py scan_drift"]
  Factory --> Tools["app/tools.py tools and TOOL_PERMISSIONS"]
  Assistant --> Search["app/tools.py search_docs"]
  Tools --> LZ["LandingZone adapter"]
  LZ --> Sim["SimulatedLandingZone, offline default, state in store"]
  LZ --> Aws["AwsLandingZone, Service Catalog provision only"]
  Tools --> Store["app/store.py Store"]
  Search --> Store
  Drift --> Store
  Assistant --> Model["app/llm.py AnswerModel"]
  Model --> Offline["OfflineModel, local answer"]
  Model --> Bedrock["BedrockModel, not called in tests"]
  Store --> Postgres["PostgresStore, local stand-in for DynamoDB"]
  Store --> Memory["MemoryStore, tests and demo"]
```
