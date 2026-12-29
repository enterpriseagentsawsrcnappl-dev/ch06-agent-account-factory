# Agent Team Account Factory (ch06)

A factory that gives each agent team a governed landing-zone account: a team lead requests it, a platform
engineer approves it, the factory provisions it, applies the standard guardrails and Bedrock invocation logging,
registers it in a tag inventory, and verifies every guardrail before reporting it ready. A drift scan finds
guardrails that were removed later. A read-only assistant answers landing-zone questions with citations.

The factory is a workflow, not a model-driven agent, and no model is called on that path.
Account metadata only; no customer data.

## Architecture and flow diagrams

Full diagrams, each with a short description, are in `docs/`: [architecture](docs/architecture.md), [request flow](docs/request-flow.md), [agentic flow](docs/agentic-flow.md), [MCP and agent invocations](docs/mcp-agent-invocations.md).

```mermaid
flowchart LR
  API["REST API app/main.py"] --> Factory["AccountFactory app/agent.py"]
  API --> Assistant["LandingZoneAssistant app/agent.py"]
  Factory --> Tools["app/tools.py"]
  Tools --> Store["app/store.py Store"]
```

```mermaid
sequenceDiagram
  participant L as Team lead
  participant API as app/main.py
  participant F as AccountFactory
  L->>API: POST /v1/account-requests/{id}/provision
  API->>F: provision(request_id)
  F-->>API: ready, awaiting_approval or failed
  API-->>L: ProvisionOut
```

```mermaid
stateDiagram-v2
  [*] --> Gate
  Gate --> Provision: approved
  Gate --> Hold: not approved
  Provision --> Verify
  Verify --> Ready: no missing guardrails
  Verify --> Quarantine: guardrails missing
  Ready --> [*]
  Quarantine --> [*]
  Hold --> [*]
```

```mermaid
sequenceDiagram
  participant H as MCP host
  participant MCP as app/mcp_server.py
  participant A as LandingZoneAssistant
  H->>MCP: landing_zone.ask(question)
  MCP->>A: ask(question), docs:read only
  A-->>MCP: answer with citation
  MCP-->>H: result
```

## Architecture

```
POST /v1/account-requests (team lead, X-Requester-Id)  -> validate_request: lead only; cost centre required and owned by team
POST /v1/account-requests/{id}/approve (platform engineer, X-Approver-Id)
POST /v1/account-requests/{id}/provision                -> agent.py AccountFactory, a LangGraph StateGraph:

  START -> gate --(approved)--> provision -> guardrails -> logging -> inventory -> verify --(none missing)--> ready -> END
             |                                                                        |
             +--(not approved)--> hold -> END (awaiting_approval, no account created)  +--(missing)--> quarantine -> END (failed)

Landing-zone adapter (tools.py): SimulatedLandingZone (offline default, state in the store)
                                     AwsLandingZone (Service Catalog provision only; other steps raise)
drift: POST /v1/drift-scans compares each inventory account with the required guardrails
assistant: LandingZoneAssistant (plain loop, docs:read only) searches the handbook and cites the document id
```

Every step calls its tool through a scope check (`TOOL_PERMISSIONS`). A failed verification never reports ready:
the account is quarantined and the request is marked failed.

## Endpoints

Swagger UI: `http://localhost:19006/docs`. Requesters and approvers are identified by `X-Requester-Id` and `X-Approver-Id`.

| Method | Path | Purpose |
|---|---|---|
| GET | `/health/live`, `/health/ready` | Health probes |
| POST | `/v1/account-requests` | Team lead requests an account (201; 403 for non-leads; 422 for a bad cost centre) |
| POST | `/v1/account-requests/{id}/approve` | Platform engineer approves |
| POST | `/v1/account-requests/{id}/provision` | Run the factory (200 ready; 409 before approval; 500 guardrails missing) |
| GET | `/v1/account-requests/{id}` | One request, visible to its requester only |
| GET | `/v1/accounts`, `/v1/accounts/{id}` | Inventory with tags and observed guardrails |
| POST | `/v1/drift-scans` | Scan all inventory accounts for missing guardrails (201) |
| POST | `/v1/assistant/questions` | Read-only landing-zone assistant with citations |

## MCP tools

`python -m app.mcp_server`: `landing_zone.ask`, `landing_zone.docs`. Both are read-only.
Provisioning and approval are not exposed over MCP.

## Run with Docker Compose

```
docker compose up --build
R=$(curl -s -X POST -H "X-Requester-Id: LEAD-01" -H "Content-Type: application/json" -d '{"team_id":"TEAM-CLAIMS","cost_centre":"CC-4100"}' http://localhost:19006/v1/account-requests)
ID=$(echo "$R" | python3 -c "import json,sys; print(json.load(sys.stdin)['id'])")
curl -s -X POST -H "X-Approver-Id: PE-01" http://localhost:19006/v1/account-requests/$ID/approve
curl -s -X POST -H "X-Requester-Id: LEAD-01" http://localhost:19006/v1/account-requests/$ID/provision
docker compose down
```

Ports: API `19006`, PostgreSQL (pgvector) `25006`.

## Tests

```
python -m pytest -q tests/unit --cov=app --cov-report=term
```

Measured: **38 passed**. Coverage of `app/`: **89%** in total; **90%** with `app/store.py` left out.

Acceptance criteria turned into tests:

- A new account is ready in under 30 minutes with guardrails checked by a test:
  `test_account_is_ready_within_30_minutes_with_guardrails_checked`. **Caveat:** the clock is a fake that
  advances one second per reading, and the landing zone is simulated. The number says the code path is fast, not
  that a real Service Catalog account would be ready in 30 minutes.
- No account without a cost-centre tag: `test_no_account_is_created_without_a_cost_centre_tag`,
  `test_provision_refuses_a_request_without_cost_centre`.
- Guardrail drift detected within 24 hours: `test_guardrail_drift_is_detected_within_24_hours`,
  `test_drift_scan_finds_a_removed_scp_and_is_within_24_hours`; the scan interval is 6 hours by default.
- The assistant answers 20 of 25 landing-zone questions correctly: `test_assistant_answers_at_least_20_of_25_landing_zone_questions_correctly`.
  Measured 22 of 25. The questions were written for this project's handbook, so treat this as a regression check.

Safety rules as tests: only the team lead can request; the cost centre must belong to the team; only a platform
engineer can approve; provisioning waits for approval (no account is created before); an agent without `landing:write`
is denied; a missing guardrail quarantines the account and never reports ready; the assistant has no write permission
and refuses without `docs:read`; an unknown tool is denied.

## Verified with Docker Compose

Run on this machine: `/health/live` and `/health/ready` returned 200. A request by `LEAD-01` for `TEAM-CLAIMS` returned `requested`; after approval by `PE-01`, provisioning returned `ready` for `ACC-LZ-0001` with the trace `provision_account, apply_guardrails, enable_invocation_logging, register_inventory, verify_guardrails` and no missing guardrails. The assistant answered "Who approves an account request?" with citation `LZ-08`.

## Not exercised

- AWS Control Tower, AWS Organizations (SCPs) and IAM Identity Center: the guardrails and SCP names are labels in the
  simulated landing zone. No account is created in an organisation and no SCP is attached.
- AWS Service Catalog: `AwsLandingZone.provision_account` is code only (`FACTORY_LANDING_ZONE=aws`). The guardrail,
  logging and observation methods raise `NotImplementedError` on purpose, so an AWS run fails instead of reporting success.
- AWS Step Functions: LangGraph plays the workflow role.
- Amazon Bedrock invocation logging and the optional Bedrock assistant (`BedrockModel`): code only; not called.
- The 30-minute and 24-hour criteria measured against a real account; the drift scan against real Config or Organizations data.
- Custom network design is out of scope.
- Production readiness is not claimed.
