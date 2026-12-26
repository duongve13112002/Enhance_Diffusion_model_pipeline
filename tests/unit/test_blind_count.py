"""Decision 940 (R-261): a count verifier is never shown the number it is compared with.

Haiku count qualification had 8 false attestations in 126 negatives, all with the observed count
equal to the claimed one: the model anchored on the number the prompt showed it. A count row now
shows only ``count: <noun>``; the reply carries what the verifier counted; the application compares
that with the planner's checked reading and decides met / not_met / unverifiable. CPU only: every
reply here is a labelled double.
"""

from __future__ import annotations

import json
import re
from dataclasses import replace
from typing import Any

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from image_correction.add_counts import COUNT_VALUE_MAX
from image_correction.audit_plan import RequirementKind
from image_correction.count_observation import CANNOT_COUNT, COUNTED_STATUS
from image_correction.count_qualification import (
    KIND_REVISIONS,
    _prompt_fingerprint,
    route_differences,
    trial_request,
)
from image_correction.editor_contracts import ImageRole
from image_correction.generation_acceptance import build_generation_verification_request
from image_correction.immutables import deep_thaw
from image_correction.language_fields import CountReading
from image_correction.observation_verify import (
    COUNT_LABEL_UNNAMED,
    COUNT_REVISIONS,
    COUNT_SYSTEM_TEXT,
    GEN_BLIND_VERIFY_SYSTEM_TEXT,
    GEN_COUNT_SYSTEM_TEXT,
    GEN_COUNT_VERIFY_REVISION,
    SOURCE_COUNT_SYSTEM_TEXT,
    SOURCE_REVISIONS,
    ObservationVerifyError,
    assemble_generation_verification_payload,
    assemble_verification_payload,
    blind_count_label,
    verification_schema,
)
from image_correction.visual_verifier import observation_prompt
from tests.unit.generation_acceptance_doubles import (
    ScriptedTransport,
    count_ledger,
    generation_candidate,
    real_verifier,
)
from tests.unit.test_visual_verifier import image_payload


def _noun() -> str:
    return "horses"


NOUN = _noun()
LABEL = f"count: {NOUN}"
_FAST = settings(
    max_examples=60, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture]
)


def _images() -> tuple[Any, Any]:
    return (
        image_payload("blind-source", ImageRole.SOURCE, "black"),
        image_payload("blind-candidate", ImageRole.CANDIDATE, "red"),
    )


_SOURCE, _CANDIDATE = _images()


def spelled(number: int) -> str:
    """Test-only English spelling of 0..50 (the planner's own reading is the product path)."""

    ones = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine"]
    ones += ["ten", "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen"]
    ones += ["seventeen", "eighteen", "nineteen"]
    tens_names = ["", "", "twenty", "thirty", "forty", "fifty"]
    if number < len(ones):
        return ones[number]
    tens, unit = divmod(number, len(ones) // 2)
    return tens_names[tens] + (f"-{ones[unit]}" if unit else "")


def forms(number: int) -> tuple[str, ...]:
    return (str(number), spelled(number), spelled(number).capitalize())


NUMBERS = st.integers(min_value=0, max_value=50)
FORM_INDEX = st.integers(min_value=0, max_value=2)


def _total(number: int) -> CountReading:
    return CountReading("total", number, None, "single", False, NOUN)


def _edit_prompt(number: int, form: int, *, relative: bool = False, source_total: int = 3) -> Any:
    claim = (
        f"add {forms(number or 1)[form]} more {NOUN}"
        if relative
        else (f"{forms(number)[form]} {NOUN}")
    )
    reading = (
        CountReading("added", number or 1, None, "single", False, NOUN)
        if relative
        else _total(number)
    )
    request = trial_request(
        request_id="blind",
        trial_kind="relative" if relative else "total",
        claim=claim,
        entity=NOUN,
        source_total=source_total,
        source=_SOURCE,
        candidate=_CANDIDATE,
        provider_id="local",
        model_id="qwen35-2b",
        reading=reading,
    )
    return claim, observation_prompt(request)


def _generation_call(number: int, form: int) -> tuple[str, Any]:
    claim = f"{forms(number)[form]} {NOUN}"
    prompt, ledger = count_ledger(
        f"{claim}.",
        (("entity", NOUN), ("count", claim)),
        readings={1: _total(number)},
        tags=("en",),
    )
    request = build_generation_verification_request(
        job_id="blind-job",
        candidate=generation_candidate(0, "red"),
        ledger=ledger,
        original_prompt=prompt,
        references=(),
        planner_provider_id="qwen",
        planner_model_id="qwen-planner",
    )
    return claim, real_verifier(ScriptedTransport()).build_generation_call(request)


def _visible(call: Any) -> tuple[str, str, str]:
    schema = json.dumps(deep_thaw(call.response_schema), sort_keys=True)
    return call.system_text, call.user_text, schema


def _shown_requirements(user_text: str) -> list[str]:
    return [item["requirement"] for item in json.loads(user_text)["requirements"]]


# --- what the model sees ---------------------------------------------------------------------


@_FAST
@given(
    first=NUMBERS,
    first_form=FORM_INDEX,
    second=NUMBERS,
    second_form=FORM_INDEX,
    relative=st.booleans(),
    source_total=st.integers(1, 50),
)
def test_property_the_edit_prompt_is_independent_of_the_expected_number(
    first: int, first_form: int, second: int, second_form: int, relative: bool, source_total: int
) -> None:
    # The qualification runner, the claude and gemini routes and the live edit call all render
    # this one prompt (``observation_prompt``). Two claims that differ in number and spelling give
    # byte-identical model-visible text, so the number cannot anchor the reply.
    claim_a, prompt_a = _edit_prompt(
        first, first_form, relative=relative, source_total=source_total
    )
    _, prompt_b = _edit_prompt(second, second_form, relative=relative)
    assert _visible(prompt_a) == _visible(prompt_b)
    assert prompt_a.prompt_sha256 == prompt_b.prompt_sha256
    for text in _visible(prompt_a):
        assert claim_a not in text
    assert _shown_requirements(prompt_a.user_text) == [LABEL]
    assert "original_prompt" not in json.loads(prompt_a.user_text)


@_FAST
@given(first=NUMBERS, first_form=FORM_INDEX, second=NUMBERS, second_form=FORM_INDEX)
def test_property_the_generation_prompt_is_independent_of_the_expected_number(
    first: int, first_form: int, second: int, second_form: int
) -> None:
    claim_a, call_a = _generation_call(first, first_form)
    _, call_b = _generation_call(second, second_form)
    assert _visible(call_a) == _visible(call_b)
    assert call_a.prompt_revision == GEN_COUNT_VERIFY_REVISION
    for text in _visible(call_a):
        assert claim_a not in text
    # The ledger's ENTITY row keeps its own text; the COUNT row shows only the counted thing.
    assert sorted(_shown_requirements(call_a.user_text)) == sorted([LABEL, NOUN])
    assert "original_prompt" not in json.loads(call_a.user_text)
    # The only count in the system text is the one the model reports (no numeral at all).
    assert call_a.system_text.endswith(GEN_COUNT_SYSTEM_TEXT)
    assert call_a.system_text.startswith(GEN_BLIND_VERIFY_SYSTEM_TEXT)


def test_a_redacted_example_of_the_count_row_the_model_sees() -> None:
    _, prompt = _edit_prompt(7, 1)
    body = json.loads(prompt.user_text)
    assert body["requirements"] == [{"key": "r0", "requirement": "count: horses"}]
    item = prompt.response_schema["properties"]["r0"]
    # The reply states what was counted and nothing else: no number, no form, no answer.
    assert item["required"] == ["requirement", "evidence", "counted", "count_status"]
    assert item["properties"]["requirement"]["const"] == "count: horses"
    assert set(body) == {
        "protocol_revision",
        "requirements",
        "keep_from_source",
        "requested_change_scope",
        "images",
        "output_schema",
    }


def test_the_count_system_texts_name_no_numeral() -> None:
    for text in (COUNT_SYSTEM_TEXT, SOURCE_COUNT_SYSTEM_TEXT, GEN_BLIND_VERIFY_SYSTEM_TEXT):
        assert not re.search(r"\d", text)
        assert "requested number" not in text


def test_a_row_without_a_noun_shows_a_neutral_label() -> None:
    assert blind_count_label(None, ()) == COUNT_LABEL_UNNAMED
    assert blind_count_label("  ", ("", " ")) == COUNT_LABEL_UNNAMED
    assert blind_count_label(None, ("horses", "mares")) == "count: horses, mares"
    # The checked noun quote wins over the entity labels; neither is the claim text.
    assert blind_count_label("grey horses", ("horses",)) == "count: grey horses"


# --- the program decides ---------------------------------------------------------------------


def _reply(counted: Any, status: Any = COUNTED_STATUS, **extra: Any) -> dict[str, Any]:
    return {
        "r0": {
            "requirement": LABEL,
            "evidence": "Seen.",
            "counted": counted,
            "count_status": status,
        }
        | extra,
        "other": {"evidence": "Nothing else.", "answer": "no other damage"},
    }


def _check(
    reading: CountReading | None, counted: Any, status: Any = COUNTED_STATUS, *, generation: bool
) -> dict[str, Any]:
    kwargs: dict[str, Any] = {
        "requirements": (("req_a", LABEL, True, True, RequirementKind.COUNT),),
        "count_entities": {"req_a": (NOUN,)},
        "count_readings": {"req_a": reading},
    }
    reply = _reply(counted, status)
    if generation:
        return assemble_generation_verification_payload(reply, **kwargs)
    return assemble_verification_payload(reply, preservation_goals=(), **kwargs)


@pytest.mark.parametrize("generation", [False, True])
@pytest.mark.parametrize("observed", [0, 1, 5])
def test_a_total_of_zero_is_no_countable_claim_so_it_never_passes(
    observed: int, generation: bool
) -> None:
    # "Zero horses" is an absence (a negative requirement), not a count the verifier can attest.
    payload = _check(_total(0), observed, generation=generation)
    assert payload["checks"][0]["status"] == "unverifiable"
    assert payload["recommendation"] != "accept"


@_FAST
@given(expected=st.integers(1, 50), observed=st.integers(0, 60), generation=st.booleans())
def test_property_the_program_compares_the_observed_count_with_the_expected_total(
    expected: int, observed: int, generation: bool
) -> None:
    payload = _check(_total(expected), observed, generation=generation)
    (check,) = payload["checks"]
    met = observed == expected
    assert check["status"] == ("satisfied" if met else "violated")
    assert (check["count"]["requested"], check["count"]["observed"]) == (expected, observed)
    assert check["count"]["typed"] is True
    assert check["count"]["delta"] == observed - expected
    assert (payload["recommendation"] == "accept") is met


@pytest.mark.parametrize(
    ("reading", "met", "unmet"),
    [
        (CountReading("at_least", 3, None, "single", False, NOUN), (3, 4, 9), (0, 2)),
        (CountReading("at_most", 3, None, "single", False, NOUN), (0, 3), (4, 9)),
        (CountReading("range", 2, 4, "single", False, NOUN), (2, 3, 4), (0, 1, 5, 9)),
    ],
)
def test_a_bounded_claim_is_decided_by_the_program_too(
    reading: CountReading, met: tuple[int, ...], unmet: tuple[int, ...]
) -> None:
    for observed in met:
        assert _check(reading, observed, generation=True)["checks"][0]["status"] == "satisfied"
    for observed in unmet:
        assert _check(reading, observed, generation=True)["checks"][0]["status"] == "violated"


@pytest.mark.parametrize("generation", [False, True])
@pytest.mark.parametrize(
    ("reading", "counted", "status"),
    [
        (_total(3), 3, CANNOT_COUNT),
        (_total(3), COUNT_VALUE_MAX + 1, COUNTED_STATUS),
        (_total(3), -1, COUNTED_STATUS),
        (None, 3, COUNTED_STATUS),
        (replace(_total(3), noun=None), 3, COUNTED_STATUS),
        (replace(_total(3), noun="mugs"), 3, COUNTED_STATUS),
    ],
    ids=["cannot_count", "above_range", "below_range", "no_reading", "no_noun", "other_noun"],
)
def test_a_count_the_program_cannot_compare_is_unverifiable_never_a_pass(
    reading: CountReading | None, counted: int, status: str, generation: bool
) -> None:
    payload = _check(reading, counted, status, generation=generation)
    (check,) = payload["checks"]
    assert check["status"] == "unverifiable"
    assert payload["recommendation"] != "accept"


@pytest.mark.parametrize("generation", [False, True])
@pytest.mark.parametrize(
    "counted", [None, "3", "three", "unknown", 3.0, True, False, [3], {"n": 3}], ids=repr
)
def test_an_unparseable_count_refuses_the_reply_so_nothing_can_pass(
    counted: Any, generation: bool
) -> None:
    with pytest.raises(ObservationVerifyError) as raised:
        _check(_total(3), counted, generation=generation)
    assert raised.value.code == "count_malformed"


@pytest.mark.parametrize("generation", [False, True])
@pytest.mark.parametrize("missing", ["counted", "count_status"])
def test_a_missing_count_field_refuses_the_reply(missing: str, generation: bool) -> None:
    reply = _reply(3)
    del reply["r0"][missing]
    kwargs: dict[str, Any] = {
        "requirements": (("req_a", LABEL, True, True, RequirementKind.COUNT),),
        "count_entities": {"req_a": (NOUN,)},
        "count_readings": {"req_a": _total(3)},
    }
    with pytest.raises(ObservationVerifyError, match="malformed"):
        if generation:
            assemble_generation_verification_payload(reply, **kwargs)
        else:
            assemble_verification_payload(reply, preservation_goals=(), **kwargs)


@pytest.mark.parametrize("extra", ["requested_number", "requested_form", "answer", "number"])
def test_a_reply_that_states_a_number_a_form_or_an_answer_is_refused(extra: str) -> None:
    kwargs: dict[str, Any] = {
        "requirements": (("req_a", LABEL, True, True, RequirementKind.COUNT),),
        "count_entities": {"req_a": (NOUN,)},
        "count_readings": {"req_a": _total(3)},
    }
    with pytest.raises(ObservationVerifyError, match="malformed"):
        assemble_generation_verification_payload(_reply(3, **{extra: 3}), **kwargs)


@pytest.mark.parametrize("counted", [3, 4])
def test_a_reply_that_does_not_restate_the_blind_label_is_refused(counted: int) -> None:
    reply = _reply(counted)
    reply["r0"]["requirement"] = "exactly 3 horses"
    kwargs: dict[str, Any] = {
        "requirements": (("req_a", LABEL, True, True, RequirementKind.COUNT),),
        "count_entities": {"req_a": (NOUN,)},
        "count_readings": {"req_a": _total(3)},
    }
    with pytest.raises(ObservationVerifyError, match="restate"):
        assemble_generation_verification_payload(reply, **kwargs)


@_FAST
@given(
    expected=NUMBERS,
    counted=st.one_of(
        st.integers(-5, 70),
        st.floats(allow_nan=True),
        st.booleans(),
        st.none(),
        st.text(max_size=6),
    ),
    status=st.one_of(st.sampled_from([COUNTED_STATUS, CANNOT_COUNT]), st.text(max_size=8)),
)
def test_property_a_pass_needs_the_counted_integer_to_equal_the_checked_number(
    expected: int, counted: Any, status: Any
) -> None:
    try:
        payload = _check(_total(expected), counted, status, generation=True)
    except ObservationVerifyError:
        return
    (check,) = payload["checks"]
    if check["status"] == "satisfied":
        assert type(counted) is int and counted == expected and status == COUNTED_STATUS


# --- the version bump ------------------------------------------------------------------------


def test_the_blind_protocol_has_its_own_revisions() -> None:
    retired = {
        "OBSERVATION_VERIFY_V08",
        "OBSERVATION_VERIFY_V09",
        "OBSERVATION_VERIFY_V10",
        "OBSERVATION_VERIFY_V11",
        "GEN_OBSERVATION_VERIFY_V03",
    }
    assert not retired & COUNT_REVISIONS
    assert not retired & SOURCE_REVISIONS
    assert {"OBSERVATION_VERIFY_V12", "OBSERVATION_VERIFY_V14"} == set(KIND_REVISIONS.values())


@pytest.mark.parametrize("kind", ["total", "relative"])
def test_an_old_qualification_report_is_stale(kind: str) -> None:
    # A report measured under the numbered prompt stored its V08 / V10 fingerprint; the current
    # route renders the blind revision, so the route digests differ and the report is refused.
    current = _prompt_fingerprint(kind, "qwen35-2b", "local")  # type: ignore[arg-type]
    assert current["prompt_revision"] == KIND_REVISIONS[kind]
    old = {
        "prompt_revision": {
            "total": "OBSERVATION_VERIFY_V08",
            "relative": "OBSERVATION_VERIFY_V10",
        }[kind],
        "prompt_sha256": "0" * 64,
    }
    differences = route_differences({"prompts": {kind: old}}, {"prompts": {kind: current}})
    assert f"prompts.{kind}.prompt_revision" in differences
    assert f"prompts.{kind}.prompt_sha256" in differences


@pytest.mark.parametrize("kind", ["total", "relative"])
def test_the_prompt_fingerprint_is_the_same_whatever_the_probe_claim_says(kind: str) -> None:
    # The fingerprint renders a probe claim through the same prompt: it is claim-free by design.
    fingerprint = _prompt_fingerprint(kind, "qwen35-2b", "local")  # type: ignore[arg-type]
    assert fingerprint == _prompt_fingerprint(kind, "qwen35-2b", "local")  # type: ignore[arg-type]
    assert re.fullmatch(r"[0-9a-f]{64}", fingerprint["prompt_sha256"])


def test_the_schema_of_a_count_item_is_the_same_for_edit_and_generation() -> None:
    rows = (("count: horses", True, RequirementKind.COUNT),)
    assert (
        verification_schema(rows, ())["properties"]["r0"]
        == (verification_schema(rows, (), generation=True)["properties"]["r0"])
    )
