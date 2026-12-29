# Agentic flow: the account factory graph

This state diagram shows the states of the LangGraph `AccountFactory` in `app/agent.py`, taken from its conditional and plain edges. The factory moves an approved request through provisioning, guardrails, logging, inventory and verification, and only a request with no missing guardrails reaches ready. The factory calls no model; the read-only landing-zone assistant is a separate loop in the same module.

```mermaid
stateDiagram-v2
  [*] --> Gate
  Gate --> Hold: no approver recorded
  Gate --> Provision: approved
  Hold --> AwaitingApproval
  Provision --> Guardrails: provision_account granted
  Guardrails --> Logging: apply_guardrails granted
  Logging --> Inventory: enable_invocation_logging granted
  Inventory --> Verify: register_inventory granted
  Verify --> Ready: no missing guardrails
  Verify --> Quarantine: guardrails missing
  Provision --> Denied: scope missing
  Guardrails --> Denied: scope missing
  Logging --> Denied: scope missing
  Inventory --> Denied: scope missing
  Verify --> Denied: scope missing
  AwaitingApproval --> [*]
  Ready --> [*]
  Quarantine --> [*]
  Denied --> [*]
```
