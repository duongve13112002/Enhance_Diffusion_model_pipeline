"""R3-PF-FALLBACK: the preflight prompt check for an enhancement fallback.

Invariant under test (fail-closed allowlist): a `fallback` job passes only with an allowlisted
reason, the `enhancement_unavailable` cap, no enhanced prompt, and a generator prompt proven to be
the original or exactly `compose_prompt(original, roster)` with the roster recomputed from the
recorded references of the digest-bound trim and the original text from the arm's plan copy.
"""

from __future__ import annotations

import copy
import hashlib
import unicodedata
from collections.abc import Callable
from pathlib import Path
from typing import Any, cast

import pytest
from hypothesis import assume, given, settings
from hypothesis import strategies as st

from image_correction.generation_pipeline import CAP_ENHANCEMENT_UNAVAILABLE
from image_correction.generation_prompt_composition import (
    RosterBasisError,
    compose_prompt,
    recompute_roster,
    roster_basis,
)
from image_correction.generation_references import (
    ROSTER_STYLES,
    GenerationReferenceError,
    RosterStyle,
    compile_generation_roster,
)
from scripts.r3_e2e import preflight_check as pf
from tests.unit.generation_retrieval_doubles import reference_record
from tests.unit.test_r3_e2e_preflight import (
    CONFIG_TEXT,
    config,
    make_tree,
    run,
    trimmed,
    write_json,
)

ORIGINAL_TEXT = "Một cô gái mặc áo tứ thân đang cười mỉm với người đàn ông"
REASON = "candidate_ledger_structured_incomplete"
IDS = ("asset-1", "asset-2")


def sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def roster_of(subjects: tuple[str, ...], style: str = "image_n") -> str:
    """The roster the runtime compiles, through the real compile function and real records."""

    records = [reference_record(index, name) for index, name in enumerate(subjects, 1)]
    if not records:
        return ""
    return compile_generation_roster(records, style=cast(RosterStyle, style)).text


def basis_of(subjects: tuple[str, ...], ids: tuple[str, ...], style: str = "image_n") -> Any:
    return {
        "style": style,
        "sent": [
            {"reference_asset_id": asset, "subject": name}
            for asset, name in zip(ids, subjects, strict=True)
        ],
    }


def fallback_dir(
    tmp_path: Path,
    *,
    subjects: tuple[str, ...] = ("hat1", "hat2"),
    ids: tuple[str, ...] = IDS,
    trim_ids: tuple[str, ...] | None = None,
    style: str = "image_n",
    original: str = ORIGINAL_TEXT,
    plan_text: str | None = ORIGINAL_TEXT,
    generator_text: str | None = None,
    basis: Any = "default",
    caps: list[str] | None = None,
    reason: str = REASON,
    enhanced: str | None = None,
    send: Any = "default",
) -> Path:
    """A fallback job whose generator prompt is the original plus its recorded roster."""

    job, terminal = trimmed(list(ids if trim_ids is None else trim_ids), [])
    record = job["record"]
    record["original_prompt_sha256"] = sha(original)
    record["request"]["prompt_sha256"] = sha(original)
    text = generator_text
    if text is None:
        text = compose_prompt(original, roster_of(subjects, style))
    prompt = record["prompt"]
    prompt["generator_prompt_sha256"] = sha(text)
    prompt["enhanced_prompt_sha256"] = enhanced
    # The runtime stores `send_references` true exactly when the roster is in the prompt.
    prompt["send_references"] = bool(subjects) if send == "default" else send
    if send is None:
        del prompt["send_references"]
    lineage = prompt["lineage"]
    lineage.update(
        enhancement_status="fallback",
        reason=reason,
        original_prompt_sha256=sha(original),
    )
    if basis == "default":
        basis = basis_of(subjects, ids, style)
    if basis is not None:
        lineage["roster"] = basis
    record["caps"] = [CAP_ENHANCEMENT_UNAVAILABLE] if caps is None else caps
    job_dir = make_tree(tmp_path, job, terminal)
    if plan_text is not None:
        write_plan(job_dir.parent, plan_text)
    return job_dir


def write_plan(directory: Path, text: str, name: str = "plan.json") -> None:
    write_json(
        directory / name,
        {"plan_sha256": "0" * 64, "plan": {"cases": [{"case_id": "req-gen-08", "prompt": text}]}},
    )


def prompt_of(job_dir: Path, **kwargs: Any) -> dict[str, Any]:
    verdict = run(job_dir, **kwargs)
    return dict(verdict["checks"]["prompt"])


def failed_with(job_dir: Path, code: str, **kwargs: Any) -> dict[str, Any]:
    result = prompt_of(job_dir, **kwargs)
    assert result["status"] == "fail" and result.get("code") == code, result
    return result


# --- the two passing arms --------------------------------------------------------------------


def test_a_plain_fallback_with_nothing_sent_passes(tmp_path: Path) -> None:
    job_dir = fallback_dir(tmp_path, subjects=(), ids=())
    result = prompt_of(job_dir)
    assert result["status"] == "pass"
    assert result["detail"]["outcome"] == "prompt_fallback_plain"


def test_a_pre_change_plain_fallback_without_a_roster_record_passes_as_plain(
    tmp_path: Path,
) -> None:
    job_dir = fallback_dir(tmp_path, subjects=(), ids=(), basis=None, plan_text=None)
    assert prompt_of(job_dir)["detail"]["outcome"] == "prompt_fallback_plain"


@pytest.mark.parametrize("style", sorted(ROSTER_STYLES))
def test_a_composed_fallback_passes_for_every_roster_style(tmp_path: Path, style: str) -> None:
    job_dir = fallback_dir(tmp_path, style=style)
    result = prompt_of(job_dir)
    assert result["status"] == "pass", result
    assert result["detail"]["outcome"] == "prompt_fallback_composed"
    assert result["detail"]["enhancement_status"] == "fallback"


def test_the_composed_prompt_really_carries_the_roster_lines(tmp_path: Path) -> None:
    # Guards the fixture: the passing arm is not the plain prompt in disguise.
    assert roster_of(("hat1", "hat2")) == "Image 1 shows the hat1.\nImage 2 shows the hat2."
    job_dir = fallback_dir(tmp_path)
    record = pf._read_json(job_dir / "job.json", 1 << 20)["record"]
    assert record["prompt"]["generator_prompt_sha256"] != record["original_prompt_sha256"]


# --- the allowlist rows ----------------------------------------------------------------------


def test_a_reason_outside_the_allowlist_fails(tmp_path: Path) -> None:
    job_dir = fallback_dir(tmp_path, reason="some_other_reason")
    failed_with(job_dir, "prompt_fallback_reason_not_allowed")


def test_the_fallback_reason_allowlist_is_a_configured_value(tmp_path: Path) -> None:
    job_dir = fallback_dir(tmp_path, reason="operator_reason")
    failed_with(job_dir, "prompt_fallback_reason_not_allowed")
    cfg = config(allowed_fallback_reasons=["operator_reason"])
    assert prompt_of(job_dir, cfg=cfg)["status"] == "pass"
    # The default reason is refused once the list no longer holds it, including the empty list.
    default = fallback_dir(tmp_path / "d")
    failed_with(default, "prompt_fallback_reason_not_allowed", cfg=cfg)
    empty = config(allowed_fallback_reasons=[])
    failed_with(default, "prompt_fallback_reason_not_allowed", cfg=empty)


@pytest.mark.parametrize("caps", [[], ["identity_unreferenced"], ["enhancement_timeout"]])
def test_a_fallback_without_the_unavailable_cap_fails(tmp_path: Path, caps: list[str]) -> None:
    failed_with(fallback_dir(tmp_path, caps=caps), "prompt_fallback_cap_missing")


def test_a_job_with_no_caps_field_fails_closed(tmp_path: Path) -> None:
    job_dir = fallback_dir(tmp_path)
    job = pf._read_json(job_dir / "job.json", 1 << 20)
    del job["record"]["caps"]
    write_json(job_dir / "job.json", job)
    failed_with(job_dir, "field_missing")


def test_a_fallback_with_an_enhanced_prompt_fails(tmp_path: Path) -> None:
    failed_with(fallback_dir(tmp_path, enhanced="e" * 64), "prompt_fallback_enhanced_present")
    job_dir = fallback_dir(tmp_path / "lineage")
    job = pf._read_json(job_dir / "job.json", 1 << 20)
    job["record"]["prompt"]["lineage"]["enhanced_prompt_sha256"] = "e" * 64
    write_json(job_dir / "job.json", job)
    failed_with(job_dir, "prompt_fallback_enhanced_present")


def test_a_generator_prompt_equal_to_neither_fails_as_a_binding_mismatch(tmp_path: Path) -> None:
    job_dir = fallback_dir(tmp_path, generator_text="a prompt nobody composed")
    failed_with(job_dir, "prompt_binding_mismatch")


def test_a_composed_prompt_without_a_roster_record_is_unrecorded(tmp_path: Path) -> None:
    failed_with(fallback_dir(tmp_path, basis=None), "prompt_roster_unrecorded")


def test_the_other_status_arms_are_unchanged(tmp_path: Path) -> None:
    job_dir = fallback_dir(tmp_path)
    job = pf._read_json(job_dir / "job.json", 1 << 20)
    job["record"]["prompt"]["lineage"]["enhancement_status"] = "accepted"
    write_json(job_dir / "job.json", job)
    # An accepted rewrite still needs the enhanced hash to equal the generator hash.
    failed_with(job_dir, "prompt_binding_mismatch")


# --- an accepted rewrite sent with its roster ------------------------------------------------

REWRITE_TEXT = "Một cô gái mặc áo tứ thân, nắng chiều, đang cười mỉm với người đàn ông"
CHECKS = ("same_intent_verified", "same_intent_verified_untrusted_ledger")


def rewrite_dir(tmp_path: Path, *, reason: str = CHECKS[0], **changes: Any) -> Path:
    """An accepted rewrite whose generator prompt is the rewrite plus the recorded roster."""

    rewrite = changes.pop("rewrite", REWRITE_TEXT)
    recorded = changes.pop("recorded", rewrite)
    subjects = changes.get("subjects", ("hat1", "hat2"))
    style = changes.get("style", "image_n")
    changes.setdefault("generator_text", compose_prompt(rewrite, roster_of(subjects, style)))
    job_dir = fallback_dir(tmp_path, reason=reason, enhanced=sha(rewrite), caps=[], **changes)
    job = pf._read_json(job_dir / "job.json", 1 << 20)
    prompt = job["record"]["prompt"]
    prompt["lineage"].update(
        accepted_lineage(reason, enhanced=sha(rewrite), composed=prompt["generator_prompt_sha256"])
    )
    if recorded is not None:
        prompt["enhanced_prompt_text"] = recorded
    write_json(job_dir / "job.json", job)
    return job_dir


def accepted_lineage(reason: str, *, enhanced: str, composed: str) -> dict[str, Any]:
    """What the enhancer writes when it accepts a rewrite that travels with a roster."""

    lineage: dict[str, Any] = {
        "enhancement_status": "accepted",
        "candidate_prompt_sha256": enhanced,
        "enhanced_prompt_sha256": enhanced,
        "composed_prompt_sha256": composed,
    }
    if reason in CHECKS:
        lineage["same_intent"] = {"verdict": "same"}
    if reason == CHECKS[1]:
        unchecked = "not_applicable"
        lineage |= {
            "origin": "vlm",
            "verified": False,
            "ledger_check": unchecked,
            "candidate_ledger_sha256": None,
            "untrusted_ledger": {
                "ledger_comparison": unchecked,
                "candidate_ledger": unchecked,
                "accepted_by": "same_intent",
            },
        }
    return lineage


def edited(job_dir: Path, change: Callable[[dict[str, Any]], None]) -> Path:
    job = pf._read_json(job_dir / "job.json", 1 << 20)
    change(job["record"]["prompt"])
    write_json(job_dir / "job.json", job)
    return job_dir


@pytest.mark.parametrize("reason", CHECKS)
@pytest.mark.parametrize("style", sorted(ROSTER_STYLES))
def test_an_accepted_rewrite_with_its_recorded_roster_passes(
    tmp_path: Path, style: str, reason: str
) -> None:
    # A trusted and an untrusted ledger's rewrite; no plan copy is needed for the text.
    result = prompt_of(rewrite_dir(tmp_path, style=style, reason=reason, plan_text=None))
    assert result["status"] == "pass", result
    assert result["detail"]["outcome"] == "prompt_rewrite_composed"


@pytest.mark.parametrize("reason", CHECKS)
def test_a_rewrite_the_judge_never_saw_is_refused(tmp_path: Path, reason: str) -> None:
    def swap(prompt: dict[str, Any]) -> None:
        # The text and both digests agree with each other; only the lineage names the judged text.
        sent = compose_prompt("a dog", roster_of(("hat1", "hat2")))
        prompt["enhanced_prompt_text"] = "a dog"
        prompt["enhanced_prompt_sha256"] = sha("a dog")
        prompt["generator_prompt_sha256"] = sha(sent)

    failed_with(edited(rewrite_dir(tmp_path, reason=reason), swap), "prompt_binding_mismatch")


@pytest.mark.parametrize("value", [None, "missing", "e" * 64])
@pytest.mark.parametrize(
    "field", ["candidate_prompt_sha256", "enhanced_prompt_sha256", "composed_prompt_sha256"]
)
def test_each_lineage_digest_of_the_accepted_rewrite_is_bound(
    tmp_path: Path, field: str, value: str | None
) -> None:
    def change(prompt: dict[str, Any]) -> None:
        prompt["lineage"][field] = value
        if value == "missing":
            del prompt["lineage"][field]

    result = failed_with(edited(rewrite_dir(tmp_path), change), "prompt_binding_mismatch")
    assert result["detail"]["field"] == f"lineage.{field}"


@pytest.mark.parametrize("subjects", [("hat1", "cap"), ("cap", "hat2")])
def test_a_roster_changed_together_with_the_generator_digest_is_refused(
    tmp_path: Path, subjects: tuple[str, ...]
) -> None:
    def change(prompt: dict[str, Any]) -> None:
        prompt["lineage"]["roster"] = basis_of(subjects, IDS)
        sent = compose_prompt(REWRITE_TEXT, roster_of(subjects))
        prompt["generator_prompt_sha256"] = sha(sent)

    result = failed_with(edited(rewrite_dir(tmp_path), change), "prompt_binding_mismatch")
    assert result["detail"]["field"] == "lineage.composed_prompt_sha256"


@pytest.mark.parametrize(
    ("reason", "change"),
    [
        (CHECKS[0], {"same_intent": {"verdict": "different"}}),
        (CHECKS[0], {"same_intent": None}),
        ("ledger_additive_verified", {"same_intent": {"verdict": "uncertain"}}),
        (CHECKS[1], {"same_intent": {"verdict": "different"}}),
        (CHECKS[1], {"untrusted_ledger": {"accepted_by": None}}),
        # An untrusted ledger's row under a trusted ledger's reason.
        (CHECKS[0], {"untrusted_ledger": {"accepted_by": "same_intent"}}),
    ],
)
def test_a_rewrite_its_own_judge_record_does_not_accept_is_refused(
    tmp_path: Path, reason: str, change: dict[str, Any]
) -> None:
    job_dir = rewrite_dir(tmp_path, reason=reason)
    edited(job_dir, lambda prompt: prompt["lineage"].update(change))
    result = failed_with(job_dir, "prompt_binding_mismatch")
    assert result["detail"]["field"] == "lineage.same_intent"


def test_a_rewrite_accepted_without_a_judge_passes(tmp_path: Path) -> None:
    result = prompt_of(rewrite_dir(tmp_path, reason="ledger_additive_verified"))
    assert result["detail"]["outcome"] == "prompt_rewrite_composed"


@pytest.mark.parametrize("omitted", [False, True])
def test_a_rewrite_whose_text_was_not_recorded_stays_refused(tmp_path: Path, omitted: bool) -> None:
    job_dir = rewrite_dir(tmp_path, recorded=None)
    if omitted:
        job = pf._read_json(job_dir / "job.json", 1 << 20)
        job["record"]["prompt"]["prompt_text_omitted"] = {"enhanced_prompt_text": "too_large"}
        write_json(job_dir / "job.json", job)
    result = failed_with(job_dir, "prompt_binding_mismatch")
    assert result["detail"]["field"] == "enhanced_prompt_sha256"


@pytest.mark.parametrize(
    "recorded",
    [
        "a dog",
        7,
        REWRITE_TEXT + " ",
        REWRITE_TEXT + "\n",
        unicodedata.normalize("NFD", REWRITE_TEXT),
        "\ud800",
    ],
)
def test_a_recorded_text_that_is_not_the_accepted_rewrite_is_refused(
    tmp_path: Path, recorded: Any
) -> None:
    result = failed_with(rewrite_dir(tmp_path, recorded=recorded), "prompt_binding_mismatch")
    assert result["detail"]["field"] == "enhanced_prompt_text"


@pytest.mark.parametrize(
    ("changes", "code"),
    [
        # The roster names other or reordered references than the trim, or fewer.
        ({"ids": ("asset-2", "asset-1"), "trim_ids": IDS}, "prompt_roster_unbound"),
        ({"ids": ("asset-1", "asset-9"), "trim_ids": IDS}, "prompt_roster_unbound"),
        (
            {"subjects": ("hat1",), "ids": ("asset-1",), "trim_ids": IDS},
            "prompt_roster_unbound",
        ),
        # The roster is not the one in the prompt.
        ({"basis": basis_of(("hat1", "cap"), IDS)}, "prompt_binding_mismatch"),
        ({"basis": basis_of(("hat1", "hat2"), IDS, "caption")}, "prompt_binding_mismatch"),
        ({"basis": {"style": "bogus", "sent": []}}, "prompt_roster_invalid"),
        ({"basis": None}, "prompt_binding_mismatch"),
        ({"send": False}, "prompt_binding_mismatch"),
        ({"send": 1}, "prompt_binding_mismatch"),
        # The generator got something else.
        ({"generator_text": "a prompt nobody composed"}, "prompt_binding_mismatch"),
        (
            {"generator_text": compose_prompt(ORIGINAL_TEXT, roster_of(("hat1", "hat2")))},
            "prompt_binding_mismatch",
        ),
        # The bare rewrite or the bare original, although the record claims a roster.
        ({"generator_text": REWRITE_TEXT}, "prompt_binding_mismatch"),
        ({"generator_text": ORIGINAL_TEXT}, "prompt_binding_mismatch"),
    ],
)
def test_a_generator_prompt_that_is_not_rewrite_plus_roster_is_refused(
    tmp_path: Path, changes: dict[str, Any], code: str
) -> None:
    failed_with(rewrite_dir(tmp_path, **changes), code)


def test_an_unchanged_rewrite_with_a_roster_needs_the_allowlisted_reason(tmp_path: Path) -> None:
    job_dir = rewrite_dir(tmp_path, rewrite=ORIGINAL_TEXT, reason="operator_reason")
    failed_with(job_dir, "prompt_unenhanced")
    cfg = config(allowed_prompt_reasons=["operator_reason"])
    assert prompt_of(job_dir, cfg=cfg)["status"] == "pass"


@given(
    rewrite=st.text(st.characters(blacklist_categories=["Cs"]), min_size=1, max_size=20),
    sent=st.text(st.characters(blacklist_categories=["Cs"]), min_size=1, max_size=20),
    subjects=st.sampled_from([("hat1",), ("hat1", "hat2")]),
)
@settings(max_examples=100, deadline=None)
def test_only_the_recorded_rewrite_and_roster_reproduce_an_accepted_prompt(
    rewrite: str, sent: str, subjects: tuple[str, ...]
) -> None:
    ids = IDS[: len(subjects)]
    job, _terminal = trimmed(list(ids), [])
    record = job["record"]
    record["original_prompt_sha256"] = record["request"]["prompt_sha256"] = sha(ORIGINAL_TEXT)
    record["prompt"].update(
        generator_prompt_sha256=sha(compose_prompt(sent, roster_of(subjects))),
        enhanced_prompt_sha256=sha(rewrite),
        enhanced_prompt_text=rewrite,
        send_references=True,
    )
    composed = record["prompt"]["generator_prompt_sha256"]
    record["prompt"]["lineage"].update(
        accepted_lineage(CHECKS[0], enhanced=sha(rewrite), composed=composed),
        reason=CHECKS[0],
        original_prompt_sha256=sha(ORIGINAL_TEXT),
        roster=basis_of(subjects, ids),
    )
    try:
        pf.check_prompt(job, config())
        passed = True
    except pf._CheckError:
        passed = False
    assert passed is (sent == rewrite)


# --- configuration refusals and overrides ----------------------------------------------------


@pytest.mark.parametrize("field", ["allowed_fallback_reasons", "plan_file_name"])
def test_a_missing_fallback_field_is_refused(field: str) -> None:
    import yaml

    values = yaml.safe_load(CONFIG_TEXT)
    del values[field]
    with pytest.raises(ValueError):
        pf.PreflightConfig.model_validate(values)


@pytest.mark.parametrize(
    ("field", "bad"),
    [
        ("allowed_fallback_reasons", ["a", "a"]),
        ("allowed_fallback_reasons", [""]),
        ("allowed_fallback_reasons", ["  "]),
        ("allowed_fallback_reasons", "candidate_ledger_structured_incomplete"),
        ("allowed_fallback_reasons", [1]),
        ("plan_file_name", "../plan.json"),
        ("plan_file_name", "dir/plan.json"),
        ("plan_file_name", ""),
        ("plan_file_name", 7),
    ],
)
def test_an_invalid_fallback_field_is_refused(field: str, bad: Any) -> None:
    import yaml

    with pytest.raises(ValueError):
        pf.PreflightConfig.model_validate({**yaml.safe_load(CONFIG_TEXT), field: bad})


def test_the_plan_file_name_is_a_configured_value(tmp_path: Path) -> None:
    job_dir = fallback_dir(tmp_path, plan_text=None)
    write_plan(job_dir.parent, ORIGINAL_TEXT, name="driver-plan.json")
    failed_with(job_dir, "prompt_plan_unbound")
    assert prompt_of(job_dir, cfg=config(plan_file_name="driver-plan.json"))["status"] == "pass"


# --- attack catalogue: the plan text -----------------------------------------------------------


def test_the_plan_text_is_hashed_as_stored_without_unicode_folding(tmp_path: Path) -> None:
    nfd = unicodedata.normalize("NFD", ORIGINAL_TEXT)
    assert nfd != ORIGINAL_TEXT
    result = failed_with(fallback_dir(tmp_path, plan_text=nfd), "prompt_plan_unbound")
    assert result["detail"]["reason"] == "plan_prompt_not_found"
    # The reverse: the job's original is the NFD text and the plan holds the NFC one.
    reverse = fallback_dir(tmp_path / "r", original=nfd, plan_text=ORIGINAL_TEXT)
    failed_with(reverse, "prompt_plan_unbound")
    assert prompt_of(fallback_dir(tmp_path / "ok", original=nfd, plan_text=nfd))["status"] == "pass"


@pytest.mark.parametrize("variant", ["{}\n", "{}\r\n", "{} ", " {}", "{}​"])
def test_line_ending_and_whitespace_variants_of_the_plan_text_are_a_different_text(
    tmp_path: Path, variant: str
) -> None:
    job_dir = fallback_dir(tmp_path, plan_text=variant.format(ORIGINAL_TEXT))
    failed_with(job_dir, "prompt_plan_unbound")


def test_a_job_whose_original_has_a_trailing_newline_binds_only_that_exact_text(
    tmp_path: Path,
) -> None:
    text = ORIGINAL_TEXT + "\r\n"
    assert prompt_of(fallback_dir(tmp_path, original=text, plan_text=text))["status"] == "pass"
    other = fallback_dir(tmp_path / "x", original=text, plan_text=ORIGINAL_TEXT)
    failed_with(other, "prompt_plan_unbound")


def test_a_plan_for_another_job_is_refused(tmp_path: Path) -> None:
    job_dir = fallback_dir(tmp_path, plan_text="a different job's prompt")
    assert failed_with(job_dir, "prompt_plan_unbound")["detail"]["reason"] == (
        "plan_prompt_not_found"
    )


def test_the_nearest_plan_copy_is_the_only_one_read(tmp_path: Path) -> None:
    # A wrong copy beside the job shadows the right one above it; a second file never rescues.
    job_dir = fallback_dir(tmp_path)
    assert prompt_of(job_dir)["status"] == "pass"
    write_plan(job_dir, "another plan file's prompt")
    failed_with(job_dir, "prompt_plan_unbound")


def test_a_plan_file_that_is_missing_is_refused(tmp_path: Path) -> None:
    job_dir = fallback_dir(tmp_path, plan_text=None)
    assert failed_with(job_dir, "prompt_plan_unbound")["detail"]["reason"] == "plan_missing"


@pytest.mark.parametrize(
    ("content", "reason"),
    [
        ("{not json", "plan_unreadable"),
        ('["a list"]', "plan_unreadable"),
        ('{"plan": []}', "plan_shape"),
        ('{"plan": {"cases": "x"}}', "plan_shape"),
        ('{"plan": {"cases": [1]}}', "plan_shape"),
        ('{"plan": {"cases": [{"prompt": 5}]}}', "plan_shape"),
        ('{"plan": {"cases": [{"prompt": "\\ud800"}]}}', "plan_shape"),
    ],
)
def test_a_malformed_plan_copy_is_refused_with_its_own_reason(
    tmp_path: Path, content: str, reason: str
) -> None:
    job_dir = fallback_dir(tmp_path, plan_text=None)
    (job_dir.parent / "plan.json").write_text(content, encoding="utf-8")
    assert failed_with(job_dir, "prompt_plan_unbound")["detail"]["reason"] == reason


def test_check_prompt_without_a_job_directory_cannot_prove_a_composed_prompt(
    tmp_path: Path,
) -> None:
    job = pf._read_json(fallback_dir(tmp_path) / "job.json", 1 << 20)
    with pytest.raises(pf._CheckError) as refused:
        pf.check_prompt(job, config())
    assert refused.value.code == "prompt_plan_unbound"


# --- attack catalogue: the roster record -------------------------------------------------------


def test_a_subject_in_nfd_recomputes_to_the_same_roster_as_the_runtime(tmp_path: Path) -> None:
    nfd = unicodedata.normalize("NFD", "áo tứ thân")
    job_dir = fallback_dir(tmp_path, subjects=(nfd, "hat2"))
    assert prompt_of(job_dir)["status"] == "pass"
    # A generator prompt built from the unfolded subject is not what the compiler writes.
    raw = f"{ORIGINAL_TEXT}\nImage 1 shows the {nfd}.\nImage 2 shows the hat2."
    failed_with(
        fallback_dir(tmp_path / "raw", subjects=(nfd, "hat2"), generator_text=raw),
        "prompt_binding_mismatch",
    )


def test_an_empty_roster_with_a_composed_generator_prompt_fails(tmp_path: Path) -> None:
    # `sent: []` claims no reference was composed, yet the generator prompt carries a roster.
    composed = compose_prompt(ORIGINAL_TEXT, roster_of(("hat1",)))
    job_dir = fallback_dir(
        tmp_path, subjects=(), ids=(), generator_text=composed, basis=basis_of((), ())
    )
    failed_with(job_dir, "prompt_binding_mismatch")


def test_a_roster_with_a_plain_generator_prompt_fails(tmp_path: Path) -> None:
    job_dir = fallback_dir(tmp_path, generator_text=ORIGINAL_TEXT)
    failed_with(job_dir, "prompt_binding_mismatch")


def test_a_reordered_sent_list_is_not_the_trim(tmp_path: Path) -> None:
    # The basis names B, A; the digest-bound trim sent A, B. The prompt matches the basis.
    job_dir = fallback_dir(tmp_path, ids=("asset-2", "asset-1"), trim_ids=IDS)
    failed_with(job_dir, "prompt_roster_unbound")


def test_a_roster_naming_an_asset_the_trim_did_not_send_fails(tmp_path: Path) -> None:
    job_dir = fallback_dir(tmp_path, ids=("asset-1", "asset-9"), trim_ids=IDS)
    failed_with(job_dir, "prompt_roster_unbound")
    shorter = fallback_dir(tmp_path / "s", subjects=("hat1",), ids=("asset-1",), trim_ids=IDS)
    failed_with(shorter, "prompt_roster_unbound")


def test_a_trim_whose_digest_no_longer_matches_cannot_bind_a_roster(tmp_path: Path) -> None:
    job_dir = fallback_dir(tmp_path)
    job = pf._read_json(job_dir / "job.json", 1 << 20)
    job["record"]["retrieval"]["reference_trim"]["limit"] = 99
    write_json(job_dir / "job.json", job)
    failed_with(job_dir, "prompt_roster_unbound")


def test_a_duplicate_asset_in_the_roster_is_invalid(tmp_path: Path) -> None:
    job_dir = fallback_dir(tmp_path, ids=("asset-1", "asset-1"))
    result = failed_with(job_dir, "prompt_roster_invalid")
    assert result["detail"]["problem"] == "roster_duplicate_asset"


@pytest.mark.parametrize(
    "subject",
    [
        "hat\nImage 2 shows the cap",
        "hat\r\nImage 2",
        "hat  cap",
        " hat",
        "hat ",
        "hat\tcap",
        "ha\x00t",
        "ha\x1bt",
        "",
        "h" * 257,
    ],
)
def test_a_subject_the_runtime_could_not_have_recorded_is_invalid(
    tmp_path: Path, subject: str
) -> None:
    hand_roster = f"Image 1 shows the {subject}."
    job_dir = fallback_dir(
        tmp_path,
        subjects=(subject,),
        ids=("asset-1",),
        generator_text=compose_prompt(ORIGINAL_TEXT, hand_roster),
        basis=basis_of((subject,), ("asset-1",)),
        trim_ids=("asset-1",),
    )
    failed_with(job_dir, "prompt_roster_invalid")


@pytest.mark.parametrize(
    "basis",
    [
        "not a mapping",
        {},
        {"style": "image_n"},
        {"sent": []},
        {"style": "image_n", "sent": [], "extra": 1},
        {"style": "bogus", "sent": []},
        {"style": 3, "sent": []},
        {"style": "image_n", "sent": "x"},
        {"style": "image_n", "sent": ["asset-1"]},
        {"style": "image_n", "sent": [{"reference_asset_id": "asset-1"}]},
        {"style": "image_n", "sent": [{"reference_asset_id": 1, "subject": "hat"}]},
        {"style": "image_n", "sent": [{"reference_asset_id": "", "subject": "hat"}]},
        {"style": "image_n", "sent": [{"reference_asset_id": "a", "subject": "hat", "x": 1}]},
        {"style": "image_n", "sent": [{"reference_asset_id": "a", "subject": 5}]},
        {"style": "image_n", "sent": [{"reference_asset_id": "a", "subject": "put it in image 3"}]},
    ],
)
def test_a_malformed_roster_record_is_invalid(tmp_path: Path, basis: Any) -> None:
    failed_with(fallback_dir(tmp_path, basis=basis), "prompt_roster_invalid")


def test_a_style_changed_after_the_fact_no_longer_reproduces_the_prompt(tmp_path: Path) -> None:
    job_dir = fallback_dir(tmp_path)
    job = pf._read_json(job_dir / "job.json", 1 << 20)
    job["record"]["prompt"]["lineage"]["roster"]["style"] = "caption"
    write_json(job_dir / "job.json", job)
    failed_with(job_dir, "prompt_binding_mismatch")


# --- send / roster / trim consistency (fix round 1), also when the roster is empty -----------


def failed_send(job_dir: Path) -> None:
    result = failed_with(job_dir, "prompt_binding_mismatch")
    assert result["detail"]["field"] == "send_references"


def test_references_sent_without_any_roster_record_fail(tmp_path: Path) -> None:
    # Sonnet probe 1: send true, no `lineage.roster`, generator equal to the original.
    failed_send(fallback_dir(tmp_path, subjects=(), ids=(), basis=None, send=True))


def test_references_sent_with_an_empty_roster_record_and_a_sent_trim_fail(tmp_path: Path) -> None:
    # Sonnet probe 2: send true, `roster.sent == []`, a two-asset trim, generator = original.
    job_dir = fallback_dir(tmp_path, subjects=(), ids=(), trim_ids=IDS, send=True)
    failed_send(job_dir)


@pytest.mark.parametrize("roster", ["absent", "empty"])
def test_a_sent_trim_with_send_true_and_no_roster_fails(tmp_path: Path, roster: str) -> None:
    # Gemini F-02: `reference_trim.sent` non-empty, `send_references` true, generator = original.
    job_dir = fallback_dir(
        tmp_path,
        subjects=(),
        ids=(),
        trim_ids=("asset-1",),
        send=True,
        basis=None if roster == "absent" else basis_of((), ()),
    )
    failed_send(job_dir)


@pytest.mark.parametrize("roster", ["absent", "empty"])
def test_retrieved_references_that_were_not_sent_do_not_bind_an_empty_roster(
    tmp_path: Path, roster: str
) -> None:
    # Sibling: send false, a non-empty trim, nothing in the roster -> the trim is not the roster,
    # and the failure is its own code (a capped runtime state, not a binding corruption).
    job_dir = fallback_dir(
        tmp_path,
        subjects=(),
        ids=(),
        trim_ids=("asset-1",),
        basis=None if roster == "absent" else basis_of((), ()),
    )
    result = failed_with(job_dir, "prompt_references_not_sent")
    assert result["detail"]["references_planned"] == 1


def test_a_corrupted_trim_digest_fails_even_when_the_roster_is_empty(tmp_path: Path) -> None:
    # Gemini F-03: plain fallback, `sent: []`, generator = original, trim digest no longer verifies.
    job_dir = fallback_dir(tmp_path, subjects=(), ids=())
    job = pf._read_json(job_dir / "job.json", 1 << 20)
    job["record"]["retrieval"]["reference_trim"]["limit"] = 99
    write_json(job_dir / "job.json", job)
    failed_with(job_dir, "prompt_roster_unbound")


def test_a_retrieval_block_without_a_stored_bundle_cannot_bind_an_empty_roster(
    tmp_path: Path,
) -> None:
    job_dir = fallback_dir(tmp_path, subjects=(), ids=())
    job = pf._read_json(job_dir / "job.json", 1 << 20)
    del job["record"]["retrieval"]["bundle_sha256"]
    write_json(job_dir / "job.json", job)
    failed_with(job_dir, "prompt_roster_unbound")


def test_a_record_with_no_retrieval_stage_binds_only_an_empty_roster(tmp_path: Path) -> None:
    plain = fallback_dir(tmp_path, subjects=(), ids=())
    job = pf._read_json(plain / "job.json", 1 << 20)
    del job["record"]["retrieval"]
    write_json(plain / "job.json", job)
    assert prompt_of(plain)["detail"]["outcome"] == "prompt_fallback_plain"
    composed = fallback_dir(tmp_path / "c")
    job = pf._read_json(composed / "job.json", 1 << 20)
    del job["record"]["retrieval"]
    write_json(composed / "job.json", job)
    failed_with(composed, "prompt_roster_unbound")


def test_send_false_with_a_roster_in_the_prompt_fails(tmp_path: Path) -> None:
    failed_send(fallback_dir(tmp_path, send=False))


def test_send_true_with_an_empty_roster_and_an_empty_trim_fails(tmp_path: Path) -> None:
    failed_send(fallback_dir(tmp_path, subjects=(), ids=(), send=True))


def test_a_roster_with_an_empty_trim_fails(tmp_path: Path) -> None:
    job_dir = fallback_dir(tmp_path, trim_ids=())
    failed_with(job_dir, "prompt_roster_unbound")


@pytest.mark.parametrize("send", [None, "true", 1, 0, [], {}])
def test_send_references_that_is_not_a_bool_fails(tmp_path: Path, send: Any) -> None:
    for subjects, ids in (((), ()), (("hat1", "hat2"), IDS)):
        job_dir = fallback_dir(tmp_path / str(len(ids)), subjects=subjects, ids=ids, send=send)
        failed_send(job_dir)


def test_a_pre_change_plain_job_needs_send_false_and_an_empty_trim(tmp_path: Path) -> None:
    ok = fallback_dir(tmp_path, subjects=(), ids=(), basis=None, plan_text=None)
    assert prompt_of(ok)["detail"]["outcome"] == "prompt_fallback_plain"
    sent = fallback_dir(tmp_path / "s", subjects=(), ids=(), basis=None, trim_ids=("asset-1",))
    failed_with(sent, "prompt_references_not_sent")


# --- PM ruling: a plain fallback is proven by the three equal hashes, not by the plan --------


def test_a_plain_fallback_passes_without_a_plan_only_when_the_three_hashes_are_equal(
    tmp_path: Path,
) -> None:
    for name, plan in (("missing", None), ("foreign", "another job's prompt")):
        job_dir = fallback_dir(tmp_path / name, subjects=(), ids=(), plan_text=plan)
        assert prompt_of(job_dir)["detail"]["outcome"] == "prompt_fallback_plain"
    for field, path in (
        ("request", ("request", "prompt_sha256")),
        ("original", ("original_prompt_sha256",)),
        ("lineage", ("prompt", "lineage", "original_prompt_sha256")),
    ):
        job_dir = fallback_dir(tmp_path / field, subjects=(), ids=(), plan_text=None)
        job = pf._read_json(job_dir / "job.json", 1 << 20)
        holder = job["record"]
        for key in path[:-1]:
            holder = holder[key]
        holder[path[-1]] = "d" * 64
        write_json(job_dir / "job.json", job)
        failed_with(job_dir, "prompt_binding_mismatch")
    # The generator hash must be the original's too.
    job_dir = fallback_dir(
        tmp_path / "gen", subjects=(), ids=(), plan_text=None, generator_text="something else"
    )
    failed_with(job_dir, "prompt_binding_mismatch")


# --- the recompute is the compile function ---------------------------------------------------

_SUBJECTS = st.lists(
    st.text(st.characters(blacklist_categories=["Cs"]), min_size=0, max_size=24),
    min_size=0,
    max_size=4,
)


@given(
    subjects=_SUBJECTS,
    style=st.sampled_from(sorted(ROSTER_STYLES)),
    candidate=st.text(max_size=40),
)
@settings(max_examples=150, deadline=None)
def test_the_preflight_recomposition_equals_the_runtime_composition(
    subjects: list[str], style: str, candidate: str
) -> None:
    # Runtime side: real records, `compile_generation_roster`, `compose_prompt`.
    # Reader side: the recorded basis, `recompute_roster`, the same join.
    cleaned = [" ".join(item.split()) for item in subjects]
    assume(all(cleaned))  # the record model refuses an empty subject, so none is ever sent
    records = [reference_record(index, name) for index, name in enumerate(cleaned, 1)]
    try:
        runtime_text = (
            compile_generation_roster(records, style=cast(RosterStyle, style)).text
            if records
            else ""
        )
    except (GenerationReferenceError, ValueError):
        runtime_text = None
    basis = roster_basis(records, cast(RosterStyle, style))
    try:
        ids, text = recompute_roster(basis)
    except RosterBasisError:
        # The reader refuses whatever the runtime refuses or could not have recorded.
        assert runtime_text is None or not all(_recordable(name) for name in cleaned)
        return
    assert runtime_text is not None
    assert ids == tuple(item.reference_asset_id for item in records)
    assert compose_prompt(candidate, text) == compose_prompt(candidate, runtime_text)


def _recordable(subject: str) -> bool:
    return 0 < len(subject) <= 256 and not any(unicodedata.category(c) == "Cc" for c in subject)


@given(subject=st.text(max_size=30))
@settings(max_examples=150, deadline=None)
def test_a_subject_is_recomputable_only_in_its_collapsed_printable_form(subject: str) -> None:
    basis = {"style": "image_n", "sent": [{"reference_asset_id": "asset-1", "subject": subject}]}
    expected_ok = (
        0 < len(subject) <= 256
        and subject == " ".join(subject.split())
        and not any(unicodedata.category(c) == "Cc" for c in subject)
    )
    try:
        recompute_roster(basis)
        recomputed = True
    except RosterBasisError:
        recomputed = False
    # A subject that names an image index is also refused by the compiler, never accepted here.
    assert not recomputed or expected_ok
    if not expected_ok:
        assert not recomputed


def test_recompute_roster_does_not_mutate_its_input() -> None:
    basis = basis_of(("hat1",), ("asset-1",))
    before = copy.deepcopy(basis)
    recompute_roster(basis)
    assert basis == before
