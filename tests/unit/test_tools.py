import datetime as dt

import pytest

from app import tools
from app.seed import LANDING_ZONE_DOCS, REQUIRED_GUARDRAILS
from app.tools import (SimulatedLandingZone, register_inventory, scan_drift, search_docs, validate_request,
                       verify_guardrails)


def test_only_the_team_lead_can_request(store):
    with pytest.raises(PermissionError):
        validate_request(store, "SOMEONE-ELSE", "TEAM-CLAIMS", "CC-4100")


def test_cost_centre_is_required_and_must_belong_to_the_team(store):
    with pytest.raises(ValueError):
        validate_request(store, "LEAD-01", "TEAM-CLAIMS", "")
    with pytest.raises(ValueError):
        validate_request(store, "LEAD-01", "TEAM-CLAIMS", "CC-9999")


def test_inactive_or_unknown_team_is_denied(store):
    with pytest.raises(PermissionError):
        validate_request(store, "LEAD-01", "TEAM-NOWHERE", "CC-4100")


def test_simulated_landing_zone_applies_guardrails_and_logging(store, landing):
    account = landing.provision_account("TEAM-CLAIMS", "CC-4100")
    assert verify_guardrails(landing.observed_guardrails(account))  # missing before the steps run
    landing.apply_guardrails(account)
    landing.enable_invocation_logging(account)
    assert verify_guardrails(landing.observed_guardrails(account)) == []


def test_verify_guardrails_lists_what_is_missing():
    assert verify_guardrails(set()) == sorted(REQUIRED_GUARDRAILS)


def test_drift_scan_finds_a_removed_scp_and_is_within_24_hours(store, landing):
    account = landing.provision_account("TEAM-CLAIMS", "CC-4100")
    landing.apply_guardrails(account)
    landing.enable_invocation_logging(account)
    landing.remove_guardrail(account, "scp:deny-public-s3")
    now = dt.datetime(2026, 9, 1, 12, tzinfo=dt.UTC)
    report = scan_drift(landing, store, [account], now, None, interval_hours=6)
    assert report["drift"] == {account: ["scp:deny-public-s3"]} and report["within_24h"] is True


def test_drift_scan_interval_longer_than_a_day_is_not_within_24_hours(store, landing):
    now = dt.datetime(2026, 9, 1, 12, tzinfo=dt.UTC)
    assert scan_drift(landing, store, [], now, None, interval_hours=30)["within_24h"] is False


def test_inventory_tags_carry_the_cost_centre(store):
    item = register_inventory(store, "ACC-LZ-0001", "TEAM-CLAIMS", "CC-4100")
    assert item["tags"]["cost_centre"] == "CC-4100"


def test_doc_search_finds_the_matching_section(store):
    doc, score = search_docs(store, "Which guardrails apply to every agent account?")
    assert doc["id"] == "LZ-02" and score >= 2


def test_doc_search_has_no_match_for_unrelated_text(store):
    assert search_docs(store, "what is the capital of france")[1] == 0


def test_every_doc_has_an_id_title_and_text():
    assert all(d["id"] and d["title"] and d["text"] for d in LANDING_ZONE_DOCS)
