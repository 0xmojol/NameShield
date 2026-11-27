"""Deterministic layer: skeleton, distance, risk class, registration rules.

These tests never touch an LLM. They exist to prove the claim in the README: every
measurable fact about a name pair is computed in code, and the model is not consulted
unless the code reports AMBIGUOUS.
"""

import json

import pytest


PROTECTED = "Acme"
CATEGORY = "package registry"


def explain(contract, candidate, name_id="acme"):
    return json.loads(contract.explain_name(name_id, candidate))


@pytest.fixture()
def shield(direct_deploy):
    contract = direct_deploy("contracts/name_shield.py")
    contract.register_name("acme", PROTECTED, CATEGORY)
    return contract


@pytest.mark.parametrize(
    "candidate,expected_risk,expected_distance",
    [
        ("Acme", "EXACT_COLLISION", 0),
        ("acme", "EXACT_COLLISION", 0),
        ("Acme.", "SKELETON_COLLISION", 0),          # trailing separator
        ("a-c-m-e", "SKELETON_COLLISION", 0),        # separators are not identity
        ("\u0430\u0441\u043c\u0435", "SKELETON_COLLISION", 0),   # cyrillic lookalikes
        ("\u0410\u0421\u041c\u0415", "SKELETON_COLLISION", 0),   # cyrillic capitals
        ("\uff41\uff43\uff4d\uff45", "SKELETON_COLLISION", 0),   # fullwidth
        ("ac\u200bme", "SKELETON_COLLISION", 0),     # zero width space
        ("acme\u00ad", "SKELETON_COLLISION", 0),     # soft hyphen
        ("Acme-official", "SUFFIX_VARIANT", 8),
        ("official-acme", "SUFFIX_VARIANT", 8),
        ("acmesupport", "SUFFIX_VARIANT", 7),        # no separator, filler token glued
        ("Acmeio", "SUFFIX_VARIANT", 2),
        ("Acmee", "NEAR_MISS", 1),
        ("acmx", "NEAR_MISS", 1),
        ("Acnee-x", "AMBIGUOUS", 3),
        ("Acnet", "AMBIGUOUS", 2),
        ("Zenith", "DISTINCT", 6),
        ("zzzz", "DISTINCT", 4),
    ],
)
def test_risk_classes(shield, candidate, expected_risk, expected_distance):
    result = explain(shield, candidate)
    assert result["risk_class"] == expected_risk, result
    assert result["distance"] == expected_distance, result
    assert result["protected_skeleton"] == "acme"


def test_multiword_names_compare_as_token_sets(direct_deploy):
    contract = direct_deploy("contracts/name_shield.py")
    contract.register_name("acme-wallet", "Acme Wallet", CATEGORY)

    assert explain(contract, "acmewallet", "acme-wallet")["risk_class"] == "SKELETON_COLLISION"
    assert explain(contract, "Wallet Acme", "acme-wallet")["risk_class"] == "SKELETON_COLLISION"
    assert explain(contract, "acme wallet official", "acme-wallet")["risk_class"] == "SUFFIX_VARIANT"
    assert explain(contract, "acme walet", "acme-wallet")["risk_class"] == "NEAR_MISS"


def test_explain_name_reports_needs_judgment_only_in_the_ambiguous_band(shield):
    assert explain(shield, "Acnet")["verdict"] == "NEEDS_JUDGMENT"
    assert explain(shield, "Acme.")["verdict"] == "BLOCK"
    assert explain(shield, "Zenith")["verdict"] == "ALLOW"


def test_machine_band_screening_calls_no_model(shield):
    """No LLM is mocked in this test: reaching BLOCK proves the model was not asked."""
    record = json.loads(shield.screen_name("acme", "req-1", "Acme."))
    assert record["verdict"] == "BLOCK"
    assert record["risk_class"] == "SKELETON_COLLISION"
    assert record["judgment_source"] == "CODE"
    assert record["judgment"] == "UNCLEAR"


def test_distinct_names_are_allowed_without_a_model(shield):
    record = json.loads(shield.screen_name("acme", "req-2", "Zenith Systems"))
    assert record["verdict"] == "ALLOW"
    assert record["risk_class"] == "DISTINCT"
    assert record["judgment_source"] == "CODE"


def test_exact_collision_is_blocked_without_a_model(shield):
    record = json.loads(shield.screen_name("acme", "req-3", "ACME"))
    assert record["risk_class"] == "EXACT_COLLISION"
    assert record["verdict"] == "BLOCK"


def test_screening_record_is_readable_and_bound_to_the_name(shield):
    shield.screen_name("acme", "req-4", "Acme-official")
    record = json.loads(shield.get_screening("req-4"))
    registered = json.loads(shield.get_name("acme"))

    assert record["name_id"] == "acme"
    assert record["name_digest"] == registered["skeleton_digest"]
    assert record["protected_name"] == PROTECTED
    assert record["screener"].startswith("0x")
    assert record["limitation"]


def test_counts_are_monotonic(shield):
    shield.screen_name("acme", "req-5", "Acme.")
    shield.screen_name("acme", "req-6", "Zenith")
    counts = json.loads(shield.get_counts())
    assert counts == {"names": 1, "screenings": 2}


# ---------------------------------------------------------------------------
# registration rules
# ---------------------------------------------------------------------------


def test_duplicate_name_id_is_rejected(direct_vm, direct_deploy):
    contract = direct_deploy("contracts/name_shield.py")
    contract.register_name("acme", "Acme", CATEGORY)
    with direct_vm.expect_revert("already registered"):
        contract.register_name("acme", "Other", CATEGORY)


def test_homoglyph_of_a_registered_name_is_rejected(direct_vm, direct_deploy):
    contract = direct_deploy("contracts/name_shield.py")
    contract.register_name("acme", "Acme", CATEGORY)
    with direct_vm.expect_revert("equivalent name"):
        contract.register_name("acme-2", "acme.", CATEGORY)


@pytest.mark.parametrize(
    "name_id,display_name,category",
    [
        ("", "Acme", CATEGORY),                 # empty id
        ("x" * 41, "Acme", CATEGORY),           # id too long
        ("acme", "A", CATEGORY),                # name too short
        ("acme", "A" * 65, CATEGORY),           # name too long
        ("acme", "Acme", "ab"),                 # category too short
        ("acme", "Acme", "c" * 41),             # category too long
        ("acme", " . ", CATEGORY),              # no identity characters
    ],
)
def test_bad_registrations_are_rejected(direct_vm, direct_deploy, name_id, display_name, category):
    contract = direct_deploy("contracts/name_shield.py")
    with direct_vm.expect_revert("EXPECTED"):
        contract.register_name(name_id, display_name, category)


@pytest.mark.parametrize(
    "request_id,candidate",
    [
        ("", "Acme"),                           # empty request id
        ("r" * 41, "Acme"),                     # request id too long
        ("req", ""),                            # empty candidate
        ("req", "c" * 129),                     # candidate too long
    ],
)
def test_bad_screenings_are_rejected(direct_vm, direct_deploy, request_id, candidate):
    contract = direct_deploy("contracts/name_shield.py")
    contract.register_name("acme", "Acme", CATEGORY)
    with direct_vm.expect_revert("EXPECTED"):
        contract.screen_name("acme", request_id, candidate)


def test_unknown_name_id_is_rejected(direct_vm, direct_deploy):
    contract = direct_deploy("contracts/name_shield.py")
    with direct_vm.expect_revert("not registered"):
        contract.screen_name("ghost", "req-1", "Acme")


def test_reused_request_id_is_rejected(direct_vm, direct_deploy):
    contract = direct_deploy("contracts/name_shield.py")
    contract.register_name("acme", "Acme", CATEGORY)
    contract.screen_name("acme", "req-1", "Zenith")
    with direct_vm.expect_revert("already used"):
        contract.screen_name("acme", "req-1", "Zenith")
    assert json.loads(contract.get_counts())["screenings"] == 1


# ---------------------------------------------------------------------------
# robustness of the deterministic layer: odd input must never crash or crash-open
# ---------------------------------------------------------------------------


ODD_CANDIDATES = [
    "",
    " ",
    "a",
    "9",
    "acme\t\n",
    "ACME",
    "\u202eacme",                 # right-to-left override
    "\u200f\u200facme\u200f",     # directional marks
    "acme\u0301",                 # combining acute
    "acme" * 30,                  # long but legal
    "\U0001F600acme",             # emoji prefix
    "acme@example.org",
    "acme/com",
    "acme..acme",
    "\u00e4cme",                  # accented first letter
    "abcdefgh",
]

VALID_RISK = {
    "EXACT_COLLISION",
    "SKELETON_COLLISION",
    "SUFFIX_VARIANT",
    "NEAR_MISS",
    "AMBIGUOUS",
    "DISTINCT",
}


@pytest.mark.parametrize("candidate", ODD_CANDIDATES)
def test_odd_candidates_produce_a_defined_risk_class(shield, candidate):
    result = explain(shield, candidate)
    assert result["risk_class"] in VALID_RISK, result
    assert isinstance(result["distance"], int) and result["distance"] >= 0
    assert result["verdict"] in {"BLOCK", "ALLOW", "NEEDS_JUDGMENT"}


def test_two_unrelated_names_can_both_be_registered(direct_deploy):
    contract = direct_deploy("contracts/name_shield.py")
    contract.register_name("acme", "Acme", CATEGORY)
    contract.register_name("zenith", "Zenith Systems", CATEGORY)
    assert json.loads(contract.get_counts())["names"] == 2
    assert explain(contract, "Acme.", "zenith")["risk_class"] == "DISTINCT"


def test_whitespace_and_case_are_not_identity(shield):
    assert explain(shield, "  ACME  ")["risk_class"] == "EXACT_COLLISION"
    assert explain(shield, "a c m e")["risk_class"] == "SKELETON_COLLISION"
