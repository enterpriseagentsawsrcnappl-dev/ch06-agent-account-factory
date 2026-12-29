import pytest

from app.agent import AccountFactory, LandingZoneAssistant, ToolDenied
from app.llm import OfflineModel
from app.seed import LANDING_ZONE_QUESTIONS
from app.tools import SimulatedLandingZone, TOOL_PERMISSIONS


def _approved_request(factory, store, team="TEAM-CLAIMS", lead="LEAD-01", cc="CC-4100"):
    req = factory.request(lead, team, cc)
    factory.approve(req["id"], "PE-01")
    return req["id"]


def test_account_is_ready_within_30_minutes_with_guardrails_checked(factory, store):
    req_id = _approved_request(factory, store)
    result = factory.provision(req_id)
    assert result["status"] == "ready" and result["account_id"]
    assert result["elapsed_min"] < 30
    assert store.get("account_request", req_id)["within_budget"] is True
    assert store.get("inventory", result["account_id"])["tags"]["cost_centre"] == "CC-4100"


def test_provisioning_waits_for_platform_engineer_approval(factory, store):
    req_id = factory.request("LEAD-01", "TEAM-CLAIMS", "CC-4100")["id"]
    result = factory.provision(req_id)
    assert result["status"] == "awaiting_approval"
    assert store.list("lz_state") == []  # no account was created


def test_only_a_platform_engineer_can_approve(factory, store):
    req_id = factory.request("LEAD-01", "TEAM-CLAIMS", "CC-4100")["id"]
    assert factory.approve(req_id, "LEAD-01")["status"] == "denied"
    assert store.get("account_request", req_id)["approved_by"] is None


def test_no_account_is_created_without_a_cost_centre_tag(factory, store):
    assert factory.request("LEAD-01", "TEAM-CLAIMS", "")["status"] == "rejected"
    assert factory.request("LEAD-01", "TEAM-CLAIMS", "CC-9999")["status"] == "rejected"
    assert store.list("account_request") == [] and store.list("lz_state") == []


def test_provision_refuses_a_request_without_cost_centre(factory, store):
    req_id = _approved_request(factory, store)
    record = store.get("account_request", req_id)
    record["cost_centre"] = None
    store.put("account_request", record)
    result = factory.provision(req_id)
    assert result["status"] == "rejected" and store.list("lz_state") == []


def test_non_lead_cannot_request_an_account(factory):
    assert factory.request("LEAD-02", "TEAM-CLAIMS", "CC-4100")["status"] == "denied"


def test_missing_guardrail_quarantines_the_account_and_never_reports_ready(factory, store, landing, monkeypatch):
    monkeypatch.setattr(landing, "apply_guardrails", lambda account_id: None)  # simulated failure
    req_id = _approved_request(factory, store)
    result = factory.provision(req_id)
    assert result["status"] == "failed" and result["missing"]
    assert store.get("account_request", req_id)["status"] == "failed"
    assert len(store.list("quarantine")) == 1


def test_factory_without_landing_write_scope_is_denied(store, landing, settings):
    read_only = AccountFactory(store, landing, settings, scopes=frozenset({"factory:read", "guardrail:read"}))
    req_id = _approved_request(read_only, store)
    result = read_only.provision(req_id)
    assert result["status"] == "denied" and store.list("lz_state") == []


def test_guardrail_drift_is_detected_within_24_hours(factory, store, landing):
    import datetime as dt
    from app.tools import scan_drift
    result = factory.provision(_approved_request(factory, store))
    landing.remove_guardrail(result["account_id"], "scp:deny-leave-organisation")
    report = scan_drift(landing, store, [result["account_id"]], dt.datetime(2026, 9, 1, tzinfo=dt.UTC), None, 6)
    assert report["drift"] and report["within_24h"]


def test_assistant_answers_at_least_20_of_25_landing_zone_questions_correctly(store):
    assistant = LandingZoneAssistant(store, OfflineModel())
    assert len(LANDING_ZONE_QUESTIONS) == 25
    correct = sum(assistant.ask(q).citation == expected for q, expected in LANDING_ZONE_QUESTIONS)
    assert correct >= 20, f"{correct} of 25 correct"


def test_assistant_cites_the_document_it_answered_from(store):
    answer = LandingZoneAssistant(store, OfflineModel()).ask("Who approves an account request?")
    assert answer.kind == "answered" and answer.citation == "LZ-08"


def test_assistant_refuses_questions_outside_the_handbook(store):
    answer = LandingZoneAssistant(store, OfflineModel()).ask("Write me a poem about the sea")
    assert answer.kind == "refused" and answer.citation is None


def test_assistant_without_docs_scope_cannot_search(store):
    answer = LandingZoneAssistant(store, OfflineModel(), scopes=frozenset()).ask("Who approves an account request?")
    assert answer.kind == "refused" and "denied:search_docs" in answer.trace


def test_assistant_has_no_write_permission_in_the_permission_table():
    writes = {tool for tool, perm in TOOL_PERMISSIONS.items() if perm.endswith(":write")}
    assert writes == {"provision_account", "apply_guardrails", "enable_invocation_logging", "register_inventory"}
    assert TOOL_PERMISSIONS["search_docs"] == "docs:read"


def test_unknown_tool_is_denied(factory):
    with pytest.raises(ToolDenied):
        factory._call("delete_account")
