# Request flow: provisioning an approved account request

This sequence follows the approval and provisioning of one account request, from `POST /v1/account-requests/{id}/provision` through the factory's landing-zone steps and verification to the ready response. The factory stops at the approval gate when no approver is recorded, and it quarantines the account when a guardrail is missing. The response reports the account, the trace of steps and the elapsed time.

```mermaid
sequenceDiagram
  participant L as Team lead
  participant API as app/main.py
  participant F as app/agent.py AccountFactory
  participant T as app/tools.py
  participant LZ as LandingZone adapter
  participant S as app/store.py Store
  L->>API: POST /v1/account-requests/REQ-0001/provision with X-Requester-Id
  API->>F: provision(request_id)
  F->>S: read account request
  alt no approver recorded
    F->>S: status awaiting_approval
    F-->>API: awaiting_approval, no account created
  else approved
    F->>LZ: provision_account(team, cost centre)
    F->>LZ: apply_guardrails and enable_invocation_logging
    F->>T: register_inventory
    T->>S: write inventory record with tags
    F->>T: verify_guardrails(observed guardrails)
    alt guardrail missing
      F->>S: quarantine account, request failed
      F-->>API: failed with missing guardrails
    else all guardrails present
      F->>S: request status ready
      F-->>API: ready with account id, trace and elapsed minutes
    end
  end
  API-->>L: ProvisionOut
```
