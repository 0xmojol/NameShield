"""Consensus layer: where the model is allowed to speak, and what validators do.

The narrow band is the point of the contract. In the machine band no model runs at all,
so a validator cannot disagree; in the ambiguous band the model answers one question and
the validator either reaches the same derived verdict or the leader is refused.
"""

import json

import pytest


NAME_ID = "acme"
PROTECTED = "Acme"
CATEGORY = "package registry"

AMBIGUOUS_CANDIDATE = "Acnet"  # distance 2 from "acme": code cannot settle it


def deploy(direct_deploy):
    contract = direct_deploy("contracts/name_shield.py")
    contract.register_name(NAME_ID, PROTECTED, CATEGORY)
    return contract


def assert_verdict(direct_vm, direct_deploy, candidate, model_answer, expected_verdict):
    contract = deploy(direct_deploy)
    direct_vm.mock_llm(r"NAME_JUDGMENT", json.dumps({"c": model_answer}))
    record = json.loads(contract.screen_name(NAME_ID, "req-1", candidate))
    assert record["verdict"] == expected_verdict, record
    return record


def test_ambiguous_candidate_confusable_is_blocked(direct_vm, direct_deploy):
    record = assert_verdict(direct_vm, direct_deploy, AMBIGUOUS_CANDIDATE, "CONFUSABLE", "BLOCK")
    assert record["risk_class"] == "AMBIGUOUS"
    assert record["judgment_source"] == "MODEL"
    assert record["judgment"] == "CONFUSABLE"


def test_ambiguous_candidate_distinct_is_allowed(direct_vm, direct_deploy):
    record = assert_verdict(direct_vm, direct_deploy, AMBIGUOUS_CANDIDATE, "DISTINCT", "ALLOW")
    assert record["judgment"] == "DISTINCT"


def test_ambiguous_candidate_unclear_goes_to_review(direct_vm, direct_deploy):
    record = assert_verdict(direct_vm, direct_deploy, AMBIGUOUS_CANDIDATE, "UNCLEAR", "REVIEW")
    assert record["judgment"] == "UNCLEAR"


def test_malformed_model_answer_fails_closed_to_review(direct_vm, direct_deploy):
    contract = deploy(direct_deploy)
    direct_vm.mock_llm(r"NAME_JUDGMENT", "I think it is probably fine?")
    record = json.loads(contract.screen_name(NAME_ID, "req-1", AMBIGUOUS_CANDIDATE))
    assert record["verdict"] == "REVIEW"
    assert record["judgment"] == "UNCLEAR"


def test_unknown_label_from_the_model_is_not_trusted(direct_vm, direct_deploy):
    contract = deploy(direct_deploy)
    direct_vm.mock_llm(r"NAME_JUDGMENT", json.dumps({"c": "SAFE"}))
    record = json.loads(contract.screen_name(NAME_ID, "req-1", AMBIGUOUS_CANDIDATE))
    assert record["verdict"] == "REVIEW"


def test_model_cannot_clear_a_machine_band_collision(direct_vm, direct_deploy):
    """A near miss stays blocked even if the model would have said DISTINCT."""
    contract = deploy(direct_deploy)
    direct_vm.mock_llm(r"NAME_JUDGMENT", json.dumps({"c": "DISTINCT"}))
    record = json.loads(contract.screen_name(NAME_ID, "req-1", "Acmee"))
    assert record["risk_class"] == "NEAR_MISS"
    assert record["verdict"] == "BLOCK"
    assert record["judgment_source"] == "CODE"
    assert record["judgment"] == "UNCLEAR"


def test_model_cannot_block_a_distinct_name(direct_vm, direct_deploy):
    contract = deploy(direct_deploy)
    direct_vm.mock_llm(r"NAME_JUDGMENT", json.dumps({"c": "CONFUSABLE"}))
    record = json.loads(contract.screen_name(NAME_ID, "req-1", "Zenith Systems"))
    assert record["risk_class"] == "DISTINCT"
    assert record["verdict"] == "ALLOW"


# ---------------------------------------------------------------------------
# validator behaviour: the part that makes this consensus and not a wrapper
# ---------------------------------------------------------------------------


def test_validator_rejects_a_leader_that_flips_the_judgment(direct_vm, direct_deploy):
    contract = deploy(direct_deploy)
    direct_vm.mock_llm(r"NAME_JUDGMENT", json.dumps({"c": "CONFUSABLE"}))
    contract.screen_name(NAME_ID, "req-1", AMBIGUOUS_CANDIDATE)

    direct_vm.clear_mocks()
    direct_vm.mock_llm(r"NAME_JUDGMENT", json.dumps({"c": "DISTINCT"}))
    assert direct_vm.run_validator() is False


def test_validator_agrees_with_an_honest_leader(direct_vm, direct_deploy):
    contract = deploy(direct_deploy)
    direct_vm.mock_llm(r"NAME_JUDGMENT", json.dumps({"c": "CONFUSABLE"}))
    contract.screen_name(NAME_ID, "req-1", AMBIGUOUS_CANDIDATE)

    direct_vm.clear_mocks()
    direct_vm.mock_llm(r"NAME_JUDGMENT", json.dumps({"c": "CONFUSABLE"}))
    assert direct_vm.run_validator() is True


def test_validator_agrees_in_the_machine_band_without_any_model(direct_vm, direct_deploy):
    """No mock is installed: if the validator called a model, this would raise."""
    contract = deploy(direct_deploy)
    contract.screen_name(NAME_ID, "req-1", "Acme.")

    direct_vm.clear_mocks()
    assert direct_vm.run_validator() is True


def test_validator_rejects_a_leader_when_the_model_answer_is_unusable(direct_vm, direct_deploy):
    contract = deploy(direct_deploy)
    direct_vm.mock_llm(r"NAME_JUDGMENT", json.dumps({"c": "CONFUSABLE"}))
    contract.screen_name(NAME_ID, "req-1", AMBIGUOUS_CANDIDATE)

    direct_vm.clear_mocks()
    direct_vm.mock_llm(r"NAME_JUDGMENT", "not json at all")
    # The validator's own judgment degrades to UNCLEAR, which derives REVIEW, so it
    # refuses a leader that claimed BLOCK.
    assert direct_vm.run_validator() is False


# ---------------------------------------------------------------------------
# storage and binding
# ---------------------------------------------------------------------------


def test_two_screenings_are_stored_independently(direct_vm, direct_deploy):
    contract = deploy(direct_deploy)
    direct_vm.mock_llm(r"NAME_JUDGMENT", json.dumps({"c": "CONFUSABLE"}))
    contract.screen_name(NAME_ID, "req-1", AMBIGUOUS_CANDIDATE)
    contract.screen_name(NAME_ID, "req-2", "Zenith")

    first = json.loads(contract.get_screening("req-1"))
    second = json.loads(contract.get_screening("req-2"))
    assert first["screen_id"] == "1"
    assert second["screen_id"] == "2"
    assert first["verdict"] == "BLOCK"
    assert second["verdict"] == "ALLOW"
    assert json.loads(contract.get_counts()) == {"names": 1, "screenings": 2}


def test_screening_of_an_unregistered_name_is_rejected(direct_vm, direct_deploy):
    contract = direct_deploy("contracts/name_shield.py")
    with direct_vm.expect_revert("not registered"):
        contract.screen_name("ghost", "req-1", "Acme")


def test_screening_binds_to_the_registered_name_digest(direct_vm, direct_deploy):
    contract = deploy(direct_deploy)
    contract.screen_name(NAME_ID, "req-1", "Zenith")
    record = json.loads(contract.get_screening("req-1"))
    registered = json.loads(contract.get_name(NAME_ID))
    assert record["name_digest"] == registered["skeleton_digest"]
    assert record["protected_skeleton"] == registered["skeleton"]
