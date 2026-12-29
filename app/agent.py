"""Account factory workflow (LangGraph) and the landing-zone assistant (plain loop).

The factory is a workflow with an approval gate, so it is a StateGraph. The PRD says the factory itself
is not model-driven, and no model is called here:

  START -> gate --(approved)--> provision -> guardrails -> logging -> inventory -> verify --(all present)--> END (ready)
             |                                                                       |
             +--(not approved)--> END (awaiting_approval)                            +--(missing)--> quarantine -> END (failed)

Each step calls a tool through `_call`, which checks the scope the factory holds. The landing-zone
assistant is a separate loop that holds docs:read only: it cannot provision, change guardrails or
write inventory, and it answers only from the landing-zone handbook, with the document id as citation.
"""

from __future__ import annotations

import operator
import time
from dataclasses import dataclass, field
from typing import Annotated, Any, TypedDict

from langgraph.graph import END, START, StateGraph

from app.config import Settings
from app.llm import AnswerModel
from app.store import Store
from app.tools import (ALL_SCOPES, TOOL_PERMISSIONS, LandingZone, register_inventory, search_docs,
                       validate_request, verify_guardrails)


class FactoryState(TypedDict, total=False):
    request_id: str
    request: dict[str, Any]
    account_id: str
    missing: list[str]
    trace: Annotated[list[str], operator.add]
    result: dict[str, Any]


class ToolDenied(Exception):
    pass


class AccountFactory:
    def __init__(self, store: Store, landing: LandingZone, settings: Settings,
                 scopes: frozenset[str] = ALL_SCOPES, clock=time.monotonic) -> None:
        self._store = store
        self._landing = landing
        self._settings = settings
        self._scopes = frozenset(scopes)
        self._clock = clock
        self._graph = self._build()

    def _call(self, tool: str) -> str:
        permission = TOOL_PERMISSIONS.get(tool)
        if permission is None or permission not in self._scopes:
            raise ToolDenied(tool)
        return f"tool:{tool}"

    def _record(self, request_id: str, **changes: Any) -> dict[str, Any]:
        record = self._store.get("account_request", request_id)
        record.update(changes)
        return self._store.put("account_request", record)

    # ---- nodes ----------------------------------------------------------------
    @staticmethod
    def _gate(state: FactoryState) -> str:
        return "provision" if state["request"]["approved_by"] else "hold"

    def _hold(self, state: FactoryState) -> dict[str, Any]:
        self._record(state["request_id"], status="awaiting_approval")
        return {"trace": ["gate:awaiting_approval"], "result": {"status": "awaiting_approval"}}

    def _provision(self, state: FactoryState) -> dict[str, Any]:
        trace = [self._call("provision_account")]
        request = state["request"]
        if not request.get("cost_centre"):
            raise ValueError("cost centre tag is required before an account is created")
        account_id = self._landing.provision_account(request["team_id"], request["cost_centre"])
        self._record(state["request_id"], status="provisioning", account_id=account_id)
        return {"account_id": account_id, "trace": trace}

    def _guardrails(self, state: FactoryState) -> dict[str, Any]:
        trace = [self._call("apply_guardrails")]
        self._landing.apply_guardrails(state["account_id"])
        return {"trace": trace}

    def _logging(self, state: FactoryState) -> dict[str, Any]:
        trace = [self._call("enable_invocation_logging")]
        self._landing.enable_invocation_logging(state["account_id"])
        return {"trace": trace}

    def _inventory(self, state: FactoryState) -> dict[str, Any]:
        trace = [self._call("register_inventory")]
        request = state["request"]
        register_inventory(self._store, state["account_id"], request["team_id"], request["cost_centre"])
        return {"trace": trace}

    def _verify(self, state: FactoryState) -> dict[str, Any]:
        trace = [self._call("verify_guardrails")]
        missing = verify_guardrails(self._landing.observed_guardrails(state["account_id"]))
        return {"missing": missing, "trace": trace}

    def _ready(self, state: FactoryState) -> dict[str, Any]:
        self._record(state["request_id"], status="ready")
        return {"result": {"status": "ready", "account_id": state["account_id"]}}

    def _quarantine(self, state: FactoryState) -> dict[str, Any]:
        """Compensation: a failed account is marked quarantined and the request is failed, never ready."""
        self._store.put("quarantine", {"id": state["account_id"], "missing": state["missing"]})
        self._record(state["request_id"], status="failed", missing=state["missing"])
        return {"result": {"status": "failed", "account_id": state["account_id"], "missing": state["missing"]}}

    @staticmethod
    def _after_verify(state: FactoryState) -> str:
        return "quarantine" if state.get("missing") else "ready"

    def _build(self):
        g = StateGraph(FactoryState)
        for name, fn in (("hold", self._hold), ("provision", self._provision), ("guardrails", self._guardrails),
                         ("logging", self._logging), ("inventory", self._inventory), ("verify", self._verify),
                         ("ready", self._ready), ("quarantine", self._quarantine)):
            g.add_node(name, fn)
        g.add_conditional_edges(START, self._gate, {"provision": "provision", "hold": "hold"})
        g.add_edge("provision", "guardrails")
        g.add_edge("guardrails", "logging")
        g.add_edge("logging", "inventory")
        g.add_edge("inventory", "verify")
        g.add_conditional_edges("verify", self._after_verify, {"ready": "ready", "quarantine": "quarantine"})
        g.add_edge("hold", END)
        g.add_edge("ready", END)
        g.add_edge("quarantine", END)
        return g.compile()

    # ---- public operations ----------------------------------------------------
    def request(self, requester_id: str, team_id: str, cost_centre: str) -> dict[str, Any]:
        try:
            validate_request(self._store, requester_id, team_id, cost_centre)
        except PermissionError as exc:
            return {"status": "denied", "error": str(exc)}
        except ValueError as exc:
            return {"status": "rejected", "error": str(exc)}
        rid = f"REQ-{len(self._store.list('account_request')) + 1:04d}"
        return self._store.put("account_request", {"id": rid, "team_id": team_id, "cost_centre": cost_centre,
                                                   "requester_id": requester_id, "status": "requested",
                                                   "approved_by": None, "account_id": None, "missing": []})

    def approve(self, request_id: str, approver_id: str) -> dict[str, Any]:
        if self._store.get("platform_engineer", approver_id) is None:
            return {"status": "denied", "error": "approver is not a platform engineer"}
        record = self._record(request_id, approved_by=approver_id, status="approved")
        return record

    def provision(self, request_id: str) -> dict[str, Any]:
        record = self._store.get("account_request", request_id)
        if record is None:
            return {"status": "not_found", "trace": []}
        started = self._clock()
        try:
            out = self._graph.invoke({"request_id": request_id, "request": record, "trace": []})
        except ToolDenied as exc:
            return {"status": "denied", "trace": [f"denied:{exc}"], "error": f"tool not granted: {exc}"}
        except ValueError as exc:
            return {"status": "rejected", "trace": [], "error": str(exc)}
        elapsed_min = round((self._clock() - started) / 60, 4)
        self._record(request_id, elapsed_min=elapsed_min, within_budget=elapsed_min < self._settings.provision_budget_minutes)
        return {**out["result"], "trace": out["trace"], "elapsed_min": elapsed_min}


@dataclass
class Answer:
    kind: str                        # "answered" or "refused"
    text: str
    citation: str | None = None
    trace: list[str] = field(default_factory=list)


class LandingZoneAssistant:
    """Plain loop: search the landing-zone handbook, answer with the document id, otherwise refuse."""

    def __init__(self, store: Store, model: AnswerModel, scopes: frozenset[str] = frozenset({"docs:read"})) -> None:
        self._store = store
        self._model = model
        self._scopes = scopes

    def ask(self, question: str) -> Answer:
        if "docs:read" not in self._scopes:
            return Answer("refused", "not permitted", trace=["denied:search_docs"])
        doc, score = search_docs(self._store, question)
        if doc is None or score < 1:
            return Answer("refused", "That is not in the landing-zone handbook; ask the platform team.", trace=["no_doc_match"])
        return Answer("answered", self._model.answer(question, doc["text"]), citation=doc["id"], trace=["tool:search_docs"])
