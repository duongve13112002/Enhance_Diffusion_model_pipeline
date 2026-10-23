"""R3-REFVERIFY-B: the preflight reads a reference refill (decision 477).

Two defects of the earlier gate, both shown by a verifier drop: a ``dropped_by_keyword_limit``
extra whose keyword top the verification dropped (so nothing of that keyword is sent) was
``drop_reason_unproven``, and a route-A ``bound_assets`` entry that the verifier replaced by a
refill was ``bound_asset_not_sent``. The route-A rows are written at the freeze, before the
verification, so a bound asset can legitimately be absent from the sent list, but only when an
explicit refill row names the replacement and that replacement was sent.

Fail-closed allowlist invariant: an absence is excused only by a chain of ``verified`` refill rows
of the SAME keyword as the route-A row that bound the asset (``replaces_asset_id ->
candidate_asset_id``) that ends in a sent asset whose own verdict is ``keep``; every earlier hop is
a candidate the verifier dropped again. A malformed row, a row of another status, keyword or
verdict, an ambiguous step (one asset replaced twice, one candidate standing for two assets), a
cycle or a chain that does not end in the sent list excuses nothing.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction.generation_references import reference_trim_record
from scripts.r3_e2e import preflight_check as pf
from tests.unit.test_r3_e2e_preflight import (
    ASSET_A,
    ASSET_B,
    REAL_TRIM,
    codes,
    good_job,
    good_terminal,
    make_tree,
    run,
    usable,
    verification,
    with_record,
)
from tests.unit.test_r3_e2e_preflight_route_a import PROFILE_ON, config, good_block

ASSET_C = "asset-c0ffee00c0ffee00"


def trim_with(
    sent: list[str], dropped: list[tuple[str, str, str]]
) -> tuple[dict[str, Any], dict[str, Any]]:
    """A good job whose trim dropped ``(keyword, asset, outcome)`` triples."""

    job = good_job()
    allocations: list[Any] = [
        SimpleNamespace(keyword_id=keyword, reference_asset_id=asset, outcome=outcome)
        for keyword, asset, outcome in dropped
    ]
    trim = reference_trim_record(
        bundle_sha256=REAL_TRIM["bundle_sha256"], limit=4, sent=sent, allocations=allocations
    )
    job["record"]["retrieval"]["reference_trim"] = trim
    job["record"]["retrieval"]["references"] = len(sent)
    return job, good_terminal(job)


# ----------------------------------------------------------------------------- drop_reason_unproven


def test_a_keyword_extra_is_proven_by_a_verifier_drop_of_its_own_keyword(tmp_path: Path) -> None:
    job, terminal = trim_with(
        [],
        [
            ("G1", ASSET_A, "dropped_reference_conflict"),
            ("G1", ASSET_B, "dropped_by_keyword_limit"),
        ],
    )
    with_record(job, reference_verification=verification("drop_conflict"))
    verdict = run(make_tree(tmp_path, job, terminal))
    assert verdict["checks"]["references"]["status"] == "pass", verdict["failures"]


def test_a_keyword_extra_of_another_keyword_stays_unproven(tmp_path: Path) -> None:
    job, terminal = trim_with(
        [],
        [
            ("G1", ASSET_A, "dropped_reference_conflict"),
            ("G2", ASSET_B, "dropped_by_keyword_limit"),
        ],
    )
    with_record(job, reference_verification=verification("drop_conflict"))
    assert ("references", "drop_reason_unproven") in codes(run(make_tree(tmp_path, job, terminal)))


def test_a_keyword_extra_with_nothing_sent_and_no_verifier_drop_stays_unproven(
    tmp_path: Path,
) -> None:
    job, terminal = trim_with([], [("G1", ASSET_B, "dropped_by_keyword_limit")])
    assert ("references", "drop_reason_unproven") in codes(run(make_tree(tmp_path, job, terminal)))


def test_a_keyword_extra_is_proven_when_the_keyword_top_was_sent(tmp_path: Path) -> None:
    job, terminal = trim_with([ASSET_A], [("G1", ASSET_B, "dropped_by_keyword_limit")])
    verdict = run(make_tree(tmp_path, job, terminal), lookup=usable())
    assert verdict["checks"]["references"]["status"] == "pass", verdict["failures"]


@pytest.mark.parametrize(
    "dropped",
    [
        [{"keyword_id": "G1", "outcome": "dropped_reference_conflict"}],
        [{"outcome": "dropped_by_keyword_limit", "reference_asset_id": ASSET_B}],
        ["not-a-mapping"],
    ],
)
def test_a_malformed_trim_row_never_proves_a_keyword_extra(dropped: list[Any]) -> None:
    trim = {"sent": [], "dropped": dropped}
    assert pf._proof_keyword_limit({}, trim, frozenset({ASSET_B})) is False


# ----------------------------------------------------------------------------- bound_asset_not_sent


KEYWORD = good_block()["keywords"][0]["keyword_id"]  # the keyword that binds ASSET_A


def refill_row(
    old: str,
    new: str,
    status: str = "verified",
    *,
    keyword_id: str = KEYWORD,
    verdict: str | None = "keep",
) -> dict[str, Any]:
    return {
        "keyword_id": keyword_id,
        "status": status,
        "replaces_asset_id": old,
        "candidate_asset_id": new,
        "verdict": verdict,
    }


def bound_check(rows: Any, *, sent: tuple[str, ...]) -> str:
    verification_record: dict[str, Any] = {"status": "verified"}
    if rows is not None:
        verification_record["refills"] = rows
    record: dict[str, Any] = {
        "retrieval": {"reference_trim": {"sent": list(sent)}},
        "concept_selection": good_block(),
        "reference_verification": verification_record,
    }
    try:
        pf.check_route_a({"record": record}, pf.KIND_GENERATION, PROFILE_ON, config())
    except pf._CheckError as failure:
        return failure.code
    except pf._NotApplicableError:
        return "not_applicable"
    return "pass"


def test_the_bound_asset_without_a_refill_row_stays_a_failure() -> None:
    assert bound_check(None, sent=(ASSET_B,)) == "bound_asset_not_sent"
    assert bound_check([], sent=(ASSET_B,)) == "bound_asset_not_sent"


def test_an_explicit_replacement_that_was_sent_excuses_the_absence() -> None:
    assert bound_check([refill_row(ASSET_A, ASSET_B)], sent=(ASSET_B,)) == "pass"


def test_a_chain_of_replacements_that_ends_in_the_sent_list_excuses_the_absence() -> None:
    # The first candidate was dropped again by its own verdict; the second one was kept.
    rows = [refill_row(ASSET_A, ASSET_C, verdict="drop_conflict"), refill_row(ASSET_C, ASSET_B)]
    assert bound_check(rows, sent=(ASSET_B,)) == "pass"


@pytest.mark.parametrize(
    "rows",
    [
        [refill_row(ASSET_A, ASSET_C)],  # the replacement was never sent
        [refill_row(ASSET_A, ASSET_B, status="unavailable")],
        [refill_row(ASSET_A, ASSET_B, status="none_available")],
        [refill_row(ASSET_C, ASSET_B)],  # it replaced another asset
        [refill_row(ASSET_A, ASSET_A)],
        [refill_row(ASSET_A, ASSET_C, verdict="drop_conflict"), refill_row(ASSET_C, ASSET_A)],
        [refill_row(ASSET_A, ASSET_B, keyword_id="OTHER-CONCEPT")],  # another concept
        [refill_row(ASSET_A, ASSET_B, keyword_id="")],
        [refill_row(ASSET_A, ASSET_B, keyword_id=None)],  # type: ignore[arg-type]
        [{k: v for k, v in refill_row(ASSET_A, ASSET_B).items() if k != "keyword_id"}],
        [refill_row(ASSET_A, ASSET_B, verdict="drop_conflict")],  # dropped, not kept
        [refill_row(ASSET_A, ASSET_B, verdict="drop_off_concept")],
        [refill_row(ASSET_A, ASSET_B, verdict="unknown")],
        [refill_row(ASSET_A, ASSET_B, verdict="unavailable")],
        [refill_row(ASSET_A, ASSET_B, verdict="KEEP")],
        [refill_row(ASSET_A, ASSET_B, verdict=None)],
        [{k: v for k, v in refill_row(ASSET_A, ASSET_B).items() if k != "verdict"}],
        # A kept hop that was not sent leaves the chain unproven, even if a later hop was sent.
        [refill_row(ASSET_A, ASSET_C), refill_row(ASSET_C, ASSET_B)],
        # A chain whose hop of another concept breaks it.
        [
            refill_row(ASSET_A, ASSET_C, verdict="drop_conflict"),
            refill_row(ASSET_C, ASSET_B, keyword_id="OTHER-CONCEPT"),
        ],
        # The same asset replaced twice is ambiguous, even when both steps name a sent asset.
        [refill_row(ASSET_A, ASSET_B), refill_row(ASSET_A, ASSET_B)],
        [refill_row(ASSET_A, ASSET_B), refill_row(ASSET_A, ASSET_C)],
        # Two assets replaced by one candidate: the candidate can stand for only one of them.
        [refill_row(ASSET_A, ASSET_B), refill_row(ASSET_C, ASSET_B)],
        [{"status": "verified", "candidate_asset_id": ASSET_B}],
        [{"status": "verified", "replaces_asset_id": ASSET_A}],
        [{"status": "verified", "replaces_asset_id": 1, "candidate_asset_id": [ASSET_B]}],
        ["verified"],
        None,
        "verified",
        {"status": "verified"},
    ],
)
def test_a_malformed_or_unrelated_refill_row_excuses_nothing(rows: Any) -> None:
    assert bound_check(rows, sent=(ASSET_B,)) == "bound_asset_not_sent"


def test_two_bound_assets_cannot_share_one_replacement() -> None:
    rows = [refill_row(ASSET_A, ASSET_B), refill_row(ASSET_C, ASSET_B)]
    bound = {KEYWORD: (ASSET_A, ASSET_C)}
    record = {"reference_verification": {"refills": rows}}
    assert pf._refill_replacements(record, {ASSET_B}, bound) == {}


def test_a_replacement_is_per_keyword() -> None:
    rows = [refill_row(ASSET_A, ASSET_B), refill_row(ASSET_A, ASSET_C, keyword_id="K2")]
    record = {"reference_verification": {"refills": rows}}
    bound = {KEYWORD: (ASSET_A,), "K2": (ASSET_A,)}
    found = pf._refill_replacements(record, {ASSET_B, ASSET_C}, bound)
    assert found == {(KEYWORD, ASSET_A): ASSET_B, ("K2", ASSET_A): ASSET_C}


def test_the_passing_gate_reports_the_keyword_and_the_replacement() -> None:
    record: dict[str, Any] = {
        "retrieval": {"reference_trim": {"sent": [ASSET_B]}},
        "concept_selection": good_block(),
        "reference_verification": {"refills": [refill_row(ASSET_A, ASSET_B)]},
    }
    detail = pf.check_route_a({"record": record}, pf.KIND_GENERATION, PROFILE_ON, config())
    assert detail["bound_asset_replacements"] == [
        {"keyword_id": KEYWORD, "replaced": ASSET_A, "by": ASSET_B}
    ]


ALPHABET = ("A", "B", "C", "D")
KEYWORDS = (KEYWORD, "K2")
DROPS = ("drop_conflict", "drop_off_concept", "unknown")
refill_rows = st.lists(
    st.fixed_dictionaries(
        {
            "keyword_id": st.sampled_from(KEYWORDS),
            "status": st.sampled_from(("verified", "unavailable", "none_available")),
            "replaces_asset_id": st.sampled_from(ALPHABET),
            "candidate_asset_id": st.sampled_from(ALPHABET),
            "verdict": st.sampled_from(("keep", *DROPS, "unavailable", None)),
        }
    ),
    max_size=6,
)


@given(
    rows=refill_rows,
    sent=st.sets(st.sampled_from(ALPHABET)),
    bound=st.dictionaries(
        st.sampled_from(KEYWORDS), st.sets(st.sampled_from(ALPHABET), min_size=1), max_size=2
    ),
)
def test_property_a_bound_asset_is_excused_only_by_a_kept_sent_sibling_of_its_keyword(
    rows: list[dict[str, Any]], sent: set[str], bound: dict[str, set[str]]
) -> None:
    """Soundness: every excused (keyword, asset) has a chain of unambiguous steps of that keyword
    whose dropped hops end in a hop that is sent and kept."""

    steps = [
        row
        for row in rows
        if row["status"] == "verified"
        and row["verdict"] in ("keep", *DROPS)
        and row["replaces_asset_id"] != row["candidate_asset_id"]
    ]
    record = {"reference_verification": {"refills": rows}}
    found = pf._refill_replacements(
        record, set(sent), {key: tuple(sorted(value)) for key, value in bound.items()}
    )
    for (keyword, asset), end in found.items():
        assert asset in bound[keyword] and asset not in sent and end in sent
        current, seen = asset, {asset}
        while True:
            (row,) = [
                r for r in steps if r["keyword_id"] == keyword and r["replaces_asset_id"] == current
            ]
            new = row["candidate_asset_id"]
            assert new not in seen
            assert sum(1 for r in steps if r["candidate_asset_id"] == new) == 1
            if new in sent:
                assert new == end and row["verdict"] == "keep"
                break
            assert row["verdict"] in DROPS
            seen.add(new)
            current = new


def test_a_refill_row_never_excuses_an_asset_outside_the_pick() -> None:
    record: dict[str, Any] = {
        "retrieval": {"reference_trim": {"sent": [ASSET_B]}},
        "concept_selection": good_block(),
        "reference_verification": {"refills": [refill_row(ASSET_A, ASSET_B)]},
    }
    record["concept_selection"]["keywords"][0]["bound_assets"] = [ASSET_C]
    with pytest.raises(pf._CheckError) as raised:
        pf.check_route_a({"record": record}, pf.KIND_GENERATION, PROFILE_ON, config())
    assert raised.value.code == "asset_outside_pick"
