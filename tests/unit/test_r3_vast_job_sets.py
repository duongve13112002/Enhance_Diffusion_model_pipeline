"""CPU tests for the frozen R3 Vast job sets and the edit-source approval gate (decisions 484-487,
485; R-258, R-261).

Nothing here starts a model, reads a store or calls a provider. The tests prove three things: the
registered plans carry the user-approved proposal text byte for byte with the decision-486 values;
an edit plan cannot run on a zero digest or on sources the user has not approved; and the binding
script writes a runnable plan only from an approval whose files match.

Fail-closed allowlist invariant: an edit plan runs only when (a) its approval parses with
closed keys and non-zero digests, (b) the plan's case ids, paths and digests equal the approved
ones exactly, and (c) every source file hashes to its approved digest. Every other combination,
including each single-field change of an approved manifest, is refused with a closed code.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from test_r3_e2e_generation_driver import drv

from image_correction.edit_source_approval import (
    APPROVAL_SCHEMA,
    ZERO_SHA256,
    SourceApprovalError,
    bind_template,
    parse_source_approval,
    verify_plan_sources,
)
from image_correction.paths import ProjectPaths

_REPOSITORY = Path(__file__).resolve().parents[2]
_EVALUATION = _REPOSITORY / "configs" / "evaluation"
_BIND_SCRIPT = _REPOSITORY / "scripts" / "r3_e2e" / "bind_edit_sources.py"

# Safety-bound: the proposals are refused history; their bytes are pinned so a silent edit of an
# unfrozen proposal cannot change what the user approved on 2026-10-23.
_PROPOSAL_SHA256 = {
    "r3-e2e-generation-plan.proposal-unfrozen.json": (
        "6abcf47eff6c7e1a7af6aa631aee8d9f51a1cd56657da92dd6741dadc0fb5763"
    ),
    "r3-e2e-generate-edit-plan.proposal-unfrozen.json": (
        "78dd0a4f4a67c8c37e724384fea01fc57eb3130b66c231e90a186f370723f83a"
    ),
    "r3-e2e-edit-plan.proposal-unfrozen.json": (
        "ad58db8dd74e93bd3459c1df8a7eb8eb667821ca34b8347cc0b5adef827d2ec0"
    ),
    "r3-e2e-generate-edit-followups.proposal-unfrozen.json": (
        "8066e0afa1a33adf3100a8e3a580905ef1da62ed720ea8047a12236d14569048"
    ),
    # Batch F: the cases of extra_cases.txt (decisions 341, 343) that no registered plan covers.
    "r3-e2e-set-extra-generation.proposal-unfrozen.json": (
        "679b8d8fb73ddd8800507856f086b66f63776ed47f62325566da55143d2082df"
    ),
    "r3-e2e-set-extra-edit.proposal-unfrozen.json": (
        "73657fc216d53e91e2bbf7e88816ea56e8220d2d9b18c57161992b83b2aa908b"
    ),
}
_EXTRA_PROPOSALS = {
    "r3-e2e-set-extra-generation.proposal-unfrozen.json": 26,
    "r3-e2e-set-extra-edit.proposal-unfrozen.json": 13,
}
_EDIT_TEMPLATES = (
    ("r3-vast-edit-plan.json", "flux2-klein-images-edit", "runs/r3-vast-edit-flux"),
    ("r3-vast-edit-qwen-plan.json", "qwen-image-images-edit", "runs/r3-vast-edit-qwen"),
    ("r3-vast-edit-sdxl-plan.json", "sdxl-images-edit", "runs/r3-vast-edit-sdxl"),
)
_CATEGORIES = {"obj", "attr", "cnt", "idn", "rel", "evt", "glb", "neg", "vn"}


def _load_json(name: str) -> Any:
    return json.loads((_EVALUATION / name).read_text(encoding="utf-8"))


def _load_bind() -> ModuleType:
    name = "r3_vast_bind_edit_sources_under_test"
    spec = importlib.util.spec_from_file_location(name, _BIND_SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


bind_script = _load_bind()


def _prompts(document: dict[str, Any], key: str = "prompt") -> list[tuple[str, str]]:
    return [(case["case_id"], case[key]) for case in document["cases"]]


# --- frozen plans -----------------------------------------------------------------------------


@pytest.mark.parametrize("name", sorted(_PROPOSAL_SHA256))
def test_the_refused_proposals_are_unchanged(name: str) -> None:
    data = (_EVALUATION / name).read_bytes().replace(b"\r\n", b"\n")
    assert hashlib.sha256(data).hexdigest() == _PROPOSAL_SHA256[name]
    assert drv.UNFROZEN_PROPOSAL_MARKER in name


@pytest.mark.parametrize(("name", "count"), sorted(_EXTRA_PROPOSALS.items()))
def test_an_extra_case_proposal_is_refused_but_has_the_shape_of_a_runnable_plan(
    name: str, count: int
) -> None:
    """Decision 490: absent plans are drafted as unfrozen proposals, never frozen by an agent."""

    document = _load_json(name)
    ids = [case["case_id"] for case in document["cases"]]
    assert len(ids) == count == len(set(ids))
    assert document["registered_set"].startswith("PROPOSAL-UNFROZEN")
    with pytest.raises(drv.E2EError) as refused:
        drv.parse_plan(document)
    assert refused.value.code == "plan_unfrozen_proposal"
    # Without the marker the same bytes parse: the draft is in the runner's own format.
    document["registered_set"] = "stand-in"
    plan = drv.parse_plan(document)
    assert len(plan.cases) == count
    assert document["inter_job_cooldown_seconds"] == 10
    if "n" in document["cases"][0]:
        assert {case["n"] for case in document["cases"]} == {1}
    else:
        assert document["provider_profile_id"] == "flux2-klein-images-edit"
        assert all(case["source_sha256"] != ZERO_SHA256 for case in document["cases"])


@pytest.mark.skipif(
    not (_REPOSITORY / "data/requirement_experiment/extra_cases.txt").is_file(),
    reason="the user's gitignored requirement-experiment set is not in this checkout",
)
def test_the_extra_generation_proposal_carries_the_user_approved_prompts() -> None:
    text = (_REPOSITORY / "data/requirement_experiment/extra_cases.txt").read_text("utf-8")
    for case in _load_json("r3-e2e-set-extra-generation.proposal-unfrozen.json")["cases"]:
        assert case["prompt"] in text, case["case_id"]


@pytest.mark.parametrize(
    ("registered", "proposal", "set_id"),
    [
        (
            "r3-vast-generation-plan.json",
            "r3-e2e-generation-plan.proposal-unfrozen.json",
            "r3-vast-generation-v1",
        ),
        (
            "r3-vast-generate-edit-plan.json",
            "r3-e2e-generate-edit-plan.proposal-unfrozen.json",
            "r3-vast-generate-edit-v1",
        ),
        (
            "r3-vast-edit-plan.json",
            "r3-e2e-edit-plan.proposal-unfrozen.json",
            "r3-vast-edit-flux-v1",
        ),
    ],
)
def test_a_registered_plan_carries_the_proposal_prompts_byte_for_byte(
    registered: str, proposal: str, set_id: str
) -> None:
    frozen, drafted = _load_json(registered), _load_json(proposal)
    assert _prompts(frozen) == _prompts(drafted)
    assert [case["case_id"] for case in frozen["cases"]] == [
        case["case_id"] for case in drafted["cases"]
    ]
    assert len(frozen["cases"]) == 30
    assert frozen["registered_set"].startswith(set_id)
    assert drv.UNFROZEN_PROPOSAL_MARKER not in frozen["registered_set"].casefold()
    assert drv.UNFROZEN_PROPOSAL_MARKER not in registered
    assert {case["case_id"].split("-")[1] for case in frozen["cases"]} == _CATEGORIES


_FROZEN_EXTRA = (
    (
        "r3-vast-set-extra-generation-plan.json",
        "r3-e2e-set-extra-generation.proposal-unfrozen.json",
        "r3-vast-set-extra-generation-v1",
        26,
    ),
    (
        "r3-vast-set-extra-edit-plan.json",
        "r3-e2e-set-extra-edit.proposal-unfrozen.json",
        "r3-vast-set-extra-edit-v1",
        13,
    ),
)


@pytest.mark.parametrize(("registered", "proposal", "set_id", "count"), _FROZEN_EXTRA)
def test_a_frozen_extra_plan_carries_the_proposal_cases_byte_for_byte(
    registered: str, proposal: str, set_id: str, count: int
) -> None:
    """Decision 496: the user approved the two proposals; the kit runs the frozen copies."""

    frozen, drafted = _load_json(registered), _load_json(proposal)
    assert frozen["cases"] == drafted["cases"] and len(frozen["cases"]) == count
    assert len({case["case_id"] for case in frozen["cases"]}) == count
    assert frozen["registered_set"].startswith(set_id)
    assert drv.UNFROZEN_PROPOSAL_MARKER not in frozen["registered_set"].casefold()
    assert drv.UNFROZEN_PROPOSAL_MARKER not in registered
    # Only the identity text and the output folder differ from the refused history.
    changed = {key for key in frozen if frozen[key] != drafted[key]}
    assert changed == {"registered_set", "output_root"}
    assert frozen["output_root"] == f"runs/{set_id.rsplit('-v', 1)[0]}"
    assert frozen["output_root"] != drafted["output_root"]
    plan = drv.parse_plan(frozen)
    assert len(plan.cases) == count and plan.inter_job_cooldown_seconds == 10
    assert drv.parse_plan(drv._plan_document(plan)) == plan
    if plan.edit is None:
        assert {case.n for case in plan.cases} == {1} and plan.gemini_success_budget == 0
        assert all(case.allow_cloud is None for case in plan.cases)
    else:
        assert frozen["provider_profile_id"] == "flux2-klein-images-edit"
        assert frozen["policy"]["allow_cloud"] is False
        assert all(case.source_sha256 != ZERO_SHA256 for case in plan.cases)


def test_a_frozen_extra_plan_changed_by_one_byte_no_longer_matches_the_flow_pin() -> None:
    raw = json.loads((_REPOSITORY / "configs/vast/flow-profiles.json").read_text("utf-8"))
    for flow_id, (registered, *_rest) in zip(
        ("set-extra-generation", "set-extra-edit"), _FROZEN_EXTRA, strict=True
    ):
        body = raw["flows"][flow_id]
        assert body["plan"] == f"configs/evaluation/{registered}"
        data = (_EVALUATION / registered).read_bytes()
        assert hashlib.sha256(data).hexdigest() == body["plan_sha256"]
        assert hashlib.sha256(data + b" ").hexdigest() != body["plan_sha256"]


@pytest.mark.parametrize(
    "registered", ["r3-vast-generation-plan.json", "r3-vast-generate-edit-plan.json"]
)
def test_generation_plans_apply_decision_486_as_plan_values(registered: str) -> None:
    document = _load_json(registered)
    plan = drv.parse_plan(document)
    assert plan.edit is None and plan.gemini_success_budget == 0
    assert {case.n for case in plan.cases} == {1}
    assert plan.inter_job_cooldown_seconds == 10
    assert all(case.allow_cloud is None for case in plan.cases)
    assert drv.parse_plan(drv._plan_document(plan)) == plan


@pytest.mark.parametrize(("name", "profile", "root"), _EDIT_TEMPLATES)
def test_edit_templates_are_the_same_30_cases_for_each_arm(
    name: str, profile: str, root: str
) -> None:
    document = _load_json(name)
    plan = drv.parse_plan(document)
    assert plan.edit is not None
    assert document["provider_profile_id"] == profile
    assert document["output_root"] == root
    assert plan.inter_job_cooldown_seconds == 10
    assert {case.source_sha256 for case in plan.cases} == {ZERO_SHA256}
    flux = _load_json("r3-vast-edit-plan.json")
    assert _prompts(document) == _prompts(flux)
    assert [case["source_image"] for case in document["cases"]] == [
        case["source_image"] for case in flux["cases"]
    ]
    assert document["policy"] == flux["policy"]


def test_the_followup_plan_carries_the_proposal_prompts_and_the_flow_targets() -> None:
    frozen = _load_json("r3-vast-generate-edit-followups.json")
    drafted = _load_json("r3-e2e-generate-edit-followups.proposal-unfrozen.json")
    assert [(c["case_id"], c["edit_prompt"]) for c in frozen["cases"]] == [
        (c["case_id"], c["edit_prompt"]) for c in drafted["followups"]
    ]
    generation = _load_json("r3-vast-generate-edit-plan.json")
    assert [c["case_id"] for c in frozen["cases"]] == [c["case_id"] for c in generation["cases"]]
    assert (frozen["flow_target_seconds"], frozen["step_limit_seconds"]) == (40, 60)
    assert frozen["generation_plan"] == "configs/evaluation/r3-vast-generate-edit-plan.json"
    assert frozen["provider_profile_id"] == "flux2-klein-images-edit"


def test_a_changed_cooldown_loads_and_a_missing_one_is_refused() -> None:
    document = _load_json("r3-vast-generation-plan.json")
    document["inter_job_cooldown_seconds"] = 3
    assert drv.parse_plan(document).inter_job_cooldown_seconds == 3
    del document["inter_job_cooldown_seconds"]
    with pytest.raises(drv.E2EError):
        drv.parse_plan(document)


def test_a_changed_n_loads_and_a_missing_n_is_refused() -> None:
    document = _load_json("r3-vast-generation-plan.json")
    document["cases"][0]["n"] = 2
    assert drv.parse_plan(document).cases[0].n == 2
    del document["cases"][0]["n"]
    with pytest.raises(drv.E2EError):
        drv.parse_plan(document)


# --- the plan reader and the zero-digest refusal ----------------------------------------------


def _project(root: Path, names: tuple[str, ...] = ("r3-vast-edit-plan.json",)) -> None:
    (root / "configs").mkdir(parents=True, exist_ok=True)
    for name in names:
        (root / "configs" / name).write_bytes((_EVALUATION / name).read_bytes())


def test_read_plan_refuses_a_template_with_zero_digests_before_reading_any_source(
    tmp_path: Path,
) -> None:
    _project(tmp_path)
    with pytest.raises(drv.E2EError) as error:
        drv.read_plan(ProjectPaths(tmp_path), Path("configs/r3-vast-edit-plan.json"))
    assert error.value.code == "plan_source_digest_unset"


def test_read_plan_refuses_the_unfrozen_proposal_by_name(tmp_path: Path) -> None:
    name = "r3-e2e-edit-plan.proposal-unfrozen.json"
    _project(tmp_path, (name,))
    with pytest.raises(drv.E2EError) as error:
        drv.read_plan(ProjectPaths(tmp_path), Path("configs") / name)
    assert error.value.code == "plan_unfrozen_proposal"


# --- approval manifest -----------------------------------------------------------------------


def _png_bytes(shade: int) -> bytes:
    return b"\x89PNG\r\n\x1a\n" + bytes([shade]) * 32


def _approval_document(cases: list[tuple[str, str, str]], **overrides: Any) -> dict[str, Any]:
    document: dict[str, Any] = {
        "schema": APPROVAL_SCHEMA,
        "approved_by": "user",
        "approved_at": "2026-10-24T08:00:00Z",
        "entries": [
            {
                "case_id": case_id,
                "source_image": image,
                "source_sha256": digest,
                "origin": "flux2-laptop",
                "approved": True,
            }
            for case_id, image, digest in cases
        ],
    }
    document.update(overrides)
    return document


def _bytes(document: dict[str, Any]) -> bytes:
    return json.dumps(document).encode("utf-8")


_CASES = [
    ("edit-a", "data/s/edit-a.png", hashlib.sha256(b"a").hexdigest()),
    ("edit-b", "data/s/edit-b.png", hashlib.sha256(b"b").hexdigest()),
]


def test_a_valid_approval_parses_and_carries_the_hash_of_its_bytes() -> None:
    data = _bytes(_approval_document(_CASES))
    approval = parse_source_approval(data)
    assert approval.sha256 == hashlib.sha256(data).hexdigest()
    assert [source.case_id for source in approval.sources] == ["edit-a", "edit-b"]


def _mutate_entry(document: dict[str, Any], key: str, value: Any) -> dict[str, Any]:
    document["entries"][0][key] = value
    return document


@pytest.mark.parametrize(
    ("mutate", "code"),
    [
        (lambda d: _mutate_entry(d, "source_sha256", ZERO_SHA256), "approval_digest_unset"),
        (lambda d: _mutate_entry(d, "source_sha256", "A" * 64), "approval_digest_invalid"),
        (lambda d: _mutate_entry(d, "source_sha256", "ab"), "approval_digest_invalid"),
        (lambda d: _mutate_entry(d, "approved", False), "approval_entry_not_approved"),
        (lambda d: _mutate_entry(d, "approved", "true"), "approval_entry_not_approved"),
        (lambda d: _mutate_entry(d, "approved", 1), "approval_entry_not_approved"),
        (lambda d: _mutate_entry(d, "origin", "gemini"), "approval_origin_invalid"),
        (lambda d: _mutate_entry(d, "case_id", "Edit A"), "approval_case_id_invalid"),
        (lambda d: _mutate_entry(d, "source_image", " "), "approval_source_image_invalid"),
        (lambda d: _mutate_entry(d, "extra", 1), "approval_entry_keys_invalid"),
        (
            lambda d: d.update(schema="r3-e2e-edit-source-approval/2") or d,
            "approval_schema_unsupported",
        ),
        (lambda d: d.update(approved_at="2026-10-24") or d, "approval_time_invalid"),
        (lambda d: d.update(approved_by="") or d, "approval_approver_invalid"),
        (lambda d: d.update(entries=[]) or d, "approval_entries_invalid"),
        (lambda d: d.update(extra=1) or d, "approval_keys_invalid"),
        (
            lambda d: d.update(entries=[d["entries"][0], dict(d["entries"][0])]) or d,
            "approval_case_id_duplicate",
        ),
        (
            lambda d: d["entries"][1].update(source_image=d["entries"][0]["source_image"]) or d,
            "approval_source_image_duplicate",
        ),
    ],
)
def test_the_approval_parser_refuses_each_malformed_field(mutate: Any, code: str) -> None:
    with pytest.raises(SourceApprovalError) as error:
        parse_source_approval(_bytes(mutate(_approval_document(_CASES))))
    assert error.value.code == code


@pytest.mark.parametrize(
    ("data", "code"),
    [
        (b"\xef\xbb\xbf{}", "approval_has_bom"),
        (b"\xff\xfe", "approval_not_utf8"),
        (b"{", "approval_not_json"),
        (b'{"schema": NaN}', "approval_not_json"),
        pytest.param(b"[" * 65 + b"]" * 65, "approval_not_json", id="too-deep"),
        (b'{"schema": 1, "schema": 2}', "approval_duplicate_key"),
        (b"[]", "approval_keys_invalid"),
        pytest.param(b" " * 300_000, "approval_too_large", id="too-large"),
    ],
)
def test_the_approval_parser_refuses_bad_bytes(data: bytes, code: str) -> None:
    with pytest.raises(SourceApprovalError) as error:
        parse_source_approval(data)
    assert error.value.code == code


def test_verify_plan_sources_accepts_exactly_the_approved_cases() -> None:
    approval = parse_source_approval(_bytes(_approval_document(_CASES)))
    verify_plan_sources(approval, list(reversed(_CASES)))


@pytest.mark.parametrize(
    ("cases", "code"),
    [
        (_CASES[:1], "approval_cases_differ_from_plan"),
        ([*_CASES, ("edit-c", "data/s/edit-c.png", "1" * 64)], "approval_cases_differ_from_plan"),
        ([*_CASES, _CASES[0]], "plan_case_id_duplicate"),
        ([_CASES[0], ("edit-b", "data/s/edit-b.png", ZERO_SHA256)], "plan_source_digest_unset"),
        (
            [_CASES[0], ("edit-b", "data/s/other.png", _CASES[1][2])],
            "approval_source_image_differs_from_plan",
        ),
        ([_CASES[0], ("edit-b", _CASES[1][1], "2" * 64)], "approval_digest_differs_from_plan"),
    ],
)
def test_verify_plan_sources_refuses_every_difference(
    cases: list[tuple[str, str, str]], code: str
) -> None:
    approval = parse_source_approval(_bytes(_approval_document(_CASES)))
    with pytest.raises(SourceApprovalError) as error:
        verify_plan_sources(approval, cases)
    assert error.value.code == code


def test_verify_plan_sources_accepts_a_subset_only_when_asked() -> None:
    """Decision 505: a derived arm plan names the first N approved cases and nothing else."""

    approval = parse_source_approval(_bytes(_approval_document(_CASES)))
    verify_plan_sources(approval, _CASES[:1], allow_subset=True)
    verify_plan_sources(approval, list(reversed(_CASES)), allow_subset=True)
    with pytest.raises(SourceApprovalError) as error:
        verify_plan_sources(approval, _CASES[:1])
    assert error.value.code == "approval_cases_differ_from_plan"


@pytest.mark.parametrize(
    ("cases", "code"),
    [
        ([], "approval_cases_differ_from_plan"),
        ([*_CASES, ("edit-c", "data/s/edit-c.png", "1" * 64)], "approval_cases_differ_from_plan"),
        ([("edit-c", "data/s/edit-c.png", "1" * 64)], "approval_cases_differ_from_plan"),
        ([_CASES[0], _CASES[0]], "plan_case_id_duplicate"),
        ([("edit-b", "data/s/edit-b.png", ZERO_SHA256)], "plan_source_digest_unset"),
        (
            [("edit-b", "data/s/other.png", _CASES[1][2])],
            "approval_source_image_differs_from_plan",
        ),
        ([("edit-b", _CASES[1][1], "2" * 64)], "approval_digest_differs_from_plan"),
    ],
)
def test_a_subset_plan_still_refuses_an_unapproved_or_changed_case(
    cases: list[tuple[str, str, str]], code: str
) -> None:
    approval = parse_source_approval(_bytes(_approval_document(_CASES)))
    with pytest.raises(SourceApprovalError) as error:
        verify_plan_sources(approval, cases, allow_subset=True)
    assert error.value.code == code


_FIELDS = st.sampled_from(["case_id", "source_image", "source_sha256", "origin"])


@given(
    index=st.integers(min_value=0, max_value=1),
    field=_FIELDS,
    value=st.text(min_size=0, max_size=12),
)
def test_any_single_field_change_of_an_approval_is_refused_by_the_plan_check(
    index: int, field: str, value: str
) -> None:
    """The plan was bound to the original approval; a changed approval never verifies it, and a
    changed one that still parses must name a different case, path or digest."""

    original = _approval_document(_CASES)
    changed = _approval_document(_CASES)
    if changed["entries"][index][field] == value:
        return
    changed["entries"][index][field] = value
    try:
        approval = parse_source_approval(_bytes(changed))
    except SourceApprovalError:
        return
    if field == "origin":
        return  # the origin is a record, not part of the plan binding
    with pytest.raises(SourceApprovalError):
        verify_plan_sources(approval, _CASES)
    assert original != changed


def test_bind_template_replaces_only_the_digests() -> None:
    template = {
        "schema": "r3-e2e-edit-plan/1",
        "cases": [
            {"case_id": c, "prompt": f"p {c}", "source_image": i, "source_sha256": ZERO_SHA256}
            for c, i, _ in _CASES
        ],
        "output_root": "runs/x",
    }
    approval = parse_source_approval(_bytes(_approval_document(_CASES)))
    bound = bind_template(template, approval)
    assert [case["source_sha256"] for case in bound["cases"]] == [d for _, _, d in _CASES]
    assert {key: value for key, value in bound.items() if key != "cases"} == {
        "schema": "r3-e2e-edit-plan/1",
        "output_root": "runs/x",
    }
    assert [case["prompt"] for case in bound["cases"]] == ["p edit-a", "p edit-b"]
    assert template["cases"][0]["source_sha256"] == ZERO_SHA256


@pytest.mark.parametrize(
    ("template", "code"),
    [
        ({}, "template_cases_invalid"),
        ({"cases": []}, "template_cases_invalid"),
        ({"cases": ["x"]}, "template_cases_invalid"),
        ({"cases": [{"case_id": "edit-a"}]}, "template_cases_invalid"),
        (
            {
                "cases": [
                    {"case_id": "edit-a", "source_image": _CASES[0][1], "source_sha256": "1" * 64}
                ]
            },
            "template_digest_already_set",
        ),
        (
            {
                "cases": [
                    {
                        "case_id": "edit-a",
                        "source_image": _CASES[0][1],
                        "source_sha256": ZERO_SHA256,
                    }
                ]
            },
            "approval_cases_differ_from_plan",
        ),
        (
            {
                "cases": [
                    {
                        "case_id": "edit-a",
                        "source_image": "data/s/z.png",
                        "source_sha256": ZERO_SHA256,
                    },
                    {
                        "case_id": "edit-b",
                        "source_image": _CASES[1][1],
                        "source_sha256": ZERO_SHA256,
                    },
                ]
            },
            "approval_source_image_differs_from_plan",
        ),
    ],
)
def test_bind_template_refuses_a_template_that_does_not_match(
    template: dict[str, Any], code: str
) -> None:
    approval = parse_source_approval(_bytes(_approval_document(_CASES)))
    with pytest.raises(SourceApprovalError) as error:
        bind_template(template, approval)
    assert error.value.code == code


# --- bind script ------------------------------------------------------------------------------


def _bound_project(tmp_path: Path) -> tuple[ProjectPaths, list[tuple[str, str, str]], Path]:
    """A project with the real flux template, 30 source files and a matching approval."""

    _project(tmp_path, tuple(name for name, _, _ in _EDIT_TEMPLATES))
    template = _load_json("r3-vast-edit-plan.json")
    cases: list[tuple[str, str, str]] = []
    for position, case in enumerate(template["cases"]):
        data = _png_bytes(position + 1)
        target = tmp_path / case["source_image"]
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        cases.append((case["case_id"], case["source_image"], hashlib.sha256(data).hexdigest()))
    approval = tmp_path / "data" / "approval.json"
    approval.write_bytes(_bytes(_approval_document(cases)))
    return ProjectPaths(tmp_path), cases, Path("data/approval.json")


def _arguments(approval: Path) -> list[str]:
    arguments = ["--approval", str(approval), "--output-dir", "data/bound"]
    for name, _, _ in _EDIT_TEMPLATES:
        arguments += ["--template", f"configs/{name}"]
    return arguments


def test_the_bind_script_writes_a_runnable_plan_per_arm(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _, cases, approval = _bound_project(tmp_path)
    code = bind_script.main(["--project-root", str(tmp_path), *_arguments(approval)])
    assert code == 0
    report = json.loads(capsys.readouterr().out)
    assert report["status"] == "bound" and len(report["plans"]) == 3
    paths = ProjectPaths(tmp_path)
    for name, profile, _ in _EDIT_TEMPLATES:
        plan, _ = drv.read_plan(paths, Path("data/bound") / name)
        assert plan.edit is not None
        assert [(c.case_id, c.source_sha256) for c in plan.cases] == [
            (case_id, digest) for case_id, _, digest in cases
        ]
        document = json.loads((tmp_path / "data" / "bound" / name).read_text(encoding="utf-8"))
        assert document["provider_profile_id"] == profile
    # The approval check of the driver accepts the bound plan and refuses the template.
    plan, _ = drv.read_plan(paths, Path("data/bound/r3-vast-edit-plan.json"))
    assert len(drv.check_source_approval(paths, plan, approval)) == 64


def test_the_bind_script_refuses_a_changed_source_file(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _, cases, approval = _bound_project(tmp_path)
    (tmp_path / cases[3][1]).write_bytes(b"changed after approval")
    assert bind_script.main(["--project-root", str(tmp_path), *_arguments(approval)]) == 2
    assert json.loads(capsys.readouterr().out)["reason"] == "source_file_differs_from_approval"
    assert not (tmp_path / "data" / "bound").exists()


def test_the_bind_script_refuses_a_missing_source_file(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _, cases, approval = _bound_project(tmp_path)
    (tmp_path / cases[0][1]).unlink()
    assert bind_script.main(["--project-root", str(tmp_path), *_arguments(approval)]) == 2
    assert json.loads(capsys.readouterr().out)["reason"] == "source_unreadable"


def test_the_bind_script_refuses_an_approval_for_a_different_case_set(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _, cases, approval = _bound_project(tmp_path)
    (tmp_path / approval).write_bytes(_bytes(_approval_document(cases[:-1])))
    assert bind_script.main(["--project-root", str(tmp_path), *_arguments(approval)]) == 2
    assert json.loads(capsys.readouterr().out)["reason"] == "approval_cases_differ_from_plan"


def test_the_bind_script_never_overwrites_a_bound_plan(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _, _, approval = _bound_project(tmp_path)
    arguments = ["--project-root", str(tmp_path), *_arguments(approval)]
    assert bind_script.main(arguments) == 0
    capsys.readouterr()
    assert bind_script.main(arguments) == 2
    assert json.loads(capsys.readouterr().out)["reason"] == "bound_plan_exists"


def test_the_bind_script_refuses_an_output_directory_outside_data_and_runs(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _, _, approval = _bound_project(tmp_path)
    arguments = ["--project-root", str(tmp_path), *_arguments(approval)]
    arguments[arguments.index("data/bound")] = "configs/bound"
    assert bind_script.main(arguments) == 2
    assert json.loads(capsys.readouterr().out)["reason"] == "output_dir_refused"


def test_the_bind_script_refuses_a_template_outside_configs(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _, _, approval = _bound_project(tmp_path)
    (tmp_path / "data" / "template.json").write_bytes(
        (_EVALUATION / "r3-vast-edit-plan.json").read_bytes()
    )
    arguments = [
        "--project-root",
        str(tmp_path),
        "--approval",
        str(approval),
        "--template",
        "data/template.json",
        "--output-dir",
        "data/bound",
    ]
    assert bind_script.main(arguments) == 2
    assert json.loads(capsys.readouterr().out)["reason"] == "template_unreadable"


# --- the driver's gate ------------------------------------------------------------------------


def _bound_plan(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> tuple[ProjectPaths, Path, Path]:
    paths, _, approval = _bound_project(tmp_path)
    assert bind_script.main(["--project-root", str(tmp_path), *_arguments(approval)]) == 0
    capsys.readouterr()
    return paths, Path("data/bound/r3-vast-edit-plan.json"), approval


def test_check_source_approval_accepts_the_bound_plan_and_refuses_a_tampered_one(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    paths, plan_path, approval = _bound_plan(tmp_path, capsys)
    plan, _ = drv.read_plan(paths, plan_path)
    assert (
        drv.check_source_approval(paths, plan, approval)
        == hashlib.sha256((tmp_path / approval).read_bytes()).hexdigest()
    )
    # An approval that names the same cases with other digests no longer matches the plan.
    other = json.loads((tmp_path / approval).read_text(encoding="utf-8"))
    other["entries"][0]["source_sha256"] = "9" * 64
    (tmp_path / "data" / "other.json").write_bytes(_bytes(other))
    with pytest.raises(drv.E2EError) as error:
        drv.check_source_approval(paths, plan, Path("data/other.json"))
    assert error.value.code == "source_approval_digest_differs_from_plan"


def _subset_plan(tmp_path: Path, plan_path: Path, count: int) -> Path:
    """The first ``count`` cases of a bound plan, as a derived experiment-arm plan."""

    raw = json.loads((tmp_path / plan_path).read_text(encoding="utf-8"))
    raw["cases"] = raw["cases"][:count]
    target = Path("data/bound/subset-plan.json")
    (tmp_path / target).write_text(json.dumps(raw), encoding="utf-8")
    return target


def test_check_source_approval_accepts_an_arm_subset_only_with_the_flag(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Decision 505: the 10-case arm plans run on the first approved sources; the flag is the
    only way to run a plan that names fewer cases than the approval."""

    paths, plan_path, approval = _bound_plan(tmp_path, capsys)
    subset, _ = drv.read_plan(paths, _subset_plan(tmp_path, plan_path, 10))
    assert len(subset.cases) == 10
    with pytest.raises(drv.E2EError) as error:
        drv.check_source_approval(paths, subset, approval)
    assert error.value.code == "source_approval_cases_differ_from_plan"
    digest = hashlib.sha256((tmp_path / approval).read_bytes()).hexdigest()
    assert drv.check_source_approval(paths, subset, approval, allow_subset=True) == digest
    # The flag does not loosen the per-case binding: another digest for a named case is refused.
    other = json.loads((tmp_path / approval).read_text(encoding="utf-8"))
    other["entries"][0]["source_sha256"] = "9" * 64
    (tmp_path / "data" / "other.json").write_bytes(_bytes(other))
    with pytest.raises(drv.E2EError) as error:
        drv.check_source_approval(paths, subset, Path("data/other.json"), allow_subset=True)
    assert error.value.code == "source_approval_digest_differs_from_plan"
    # A case the approval does not name is refused even with the flag.
    short = json.loads((tmp_path / approval).read_text(encoding="utf-8"))
    short["entries"] = short["entries"][1:]
    (tmp_path / "data" / "short.json").write_bytes(_bytes(short))
    with pytest.raises(drv.E2EError) as error:
        drv.check_source_approval(paths, subset, Path("data/short.json"), allow_subset=True)
    assert error.value.code == "source_approval_cases_differ_from_plan"


def test_the_subset_flag_needs_an_approval_and_does_not_skip_the_approval_check(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _, plan_path, approval = _bound_plan(tmp_path, capsys)
    subset = _subset_plan(tmp_path, plan_path, 10)
    parser_arguments = _preflight_arguments(subset, None, tmp_path)
    parser_arguments.approved_subset = True
    with pytest.raises(drv.E2EError) as error:
        drv._preflight_refusal(parser_arguments, "run")
    assert error.value.code == "source_approval_required"
    # With the approval the subset passes the source gate (the run then stops at the next gate,
    # which is the missing preflight profile of this synthetic project).
    allowed = _preflight_arguments(subset, approval, tmp_path)
    allowed.approved_subset = True
    with pytest.raises(drv.E2EError) as error:
        drv._preflight_refusal(allowed, "run")
    assert not error.value.code.startswith("source_")
    refused = _preflight_arguments(subset, approval, tmp_path)
    assert refused.approved_subset is False
    with pytest.raises(drv.E2EError) as error:
        drv._preflight_refusal(refused, "run")
    assert error.value.code == "source_approval_cases_differ_from_plan"
    flag_without_approval = drv.build_parser().parse_args(
        [
            "--project-root",
            str(tmp_path),
            "--config",
            "configs/x.yaml",
            "--plan",
            "configs/p.json",
            "--gpu-probe-timeout-seconds",
            "15",
            "--approved-subset",
            "--preflight-profile",
            "configs/preflight/none.yaml",
            "--verdict-gate",
            "configs/evaluation/r3-verdict-gate.example.yaml",
            "--confirm-live",
        ]
    )
    assert flag_without_approval.approved_subset is True
    assert flag_without_approval.source_approval is None


def test_a_generation_run_with_the_subset_flag_and_no_approval_is_refused(tmp_path: Path) -> None:
    _project(tmp_path, ("r3-vast-generation-plan.json",))
    arguments = _preflight_arguments(Path("configs/r3-vast-generation-plan.json"), None, tmp_path)
    arguments.approved_subset = True
    with pytest.raises(drv.E2EError) as error:
        drv._preflight_refusal(arguments, "run")
    assert error.value.code == "approved_subset_needs_source_approval"


@pytest.mark.parametrize(
    ("path", "code"),
    [
        ("configs/r3-vast-edit-plan.json", "source_approval_path_refused"),
        ("data/missing.json", "source_approval_path_refused"),
    ],
)
def test_check_source_approval_refuses_a_bad_approval_path(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], path: str, code: str
) -> None:
    paths, plan_path, _ = _bound_plan(tmp_path, capsys)
    plan, _ = drv.read_plan(paths, plan_path)
    with pytest.raises(drv.E2EError) as error:
        drv.check_source_approval(paths, plan, Path(path))
    assert error.value.code == code


def test_check_source_approval_is_not_for_a_generation_plan(tmp_path: Path) -> None:
    _project(tmp_path, ("r3-vast-generation-plan.json",))
    paths = ProjectPaths(tmp_path)
    plan, _ = drv.read_plan(paths, Path("configs/r3-vast-generation-plan.json"))
    with pytest.raises(drv.E2EError) as error:
        drv.check_source_approval(paths, plan, Path("data/approval.json"))
    assert error.value.code == "source_approval_unexpected"


def _preflight_arguments(plan: Path, approval: Path | None, root: Path) -> Any:
    profile = "configs/runtime.yaml"
    (root / profile).write_bytes((_REPOSITORY / "configs/dev.yaml").read_bytes())
    return drv.build_parser().parse_args(
        [
            "--project-root",
            str(root),
            "--config",
            profile,
            "--plan",
            str(plan),
            "--gpu-probe-timeout-seconds",
            "15",
            *([] if approval is None else ["--source-approval", str(approval)]),
            "--preflight-profile",
            "configs/preflight/none.yaml",
            "--verdict-gate",
            "configs/evaluation/r3-verdict-gate.example.yaml",
            "--confirm-live",
        ]
    )


def test_an_edit_run_without_an_approval_is_refused_before_any_service(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _, plan_path, _ = _bound_plan(tmp_path, capsys)
    with pytest.raises(drv.E2EError) as error:
        drv._preflight_refusal(_preflight_arguments(plan_path, None, tmp_path), "run")
    assert error.value.code == "source_approval_required"


def test_a_generation_run_with_an_approval_is_refused(tmp_path: Path) -> None:
    _project(tmp_path, ("r3-vast-generation-plan.json",))
    arguments = _preflight_arguments(
        Path("configs/r3-vast-generation-plan.json"), Path("data/approval.json"), tmp_path
    )
    with pytest.raises(drv.E2EError) as error:
        drv._preflight_refusal(arguments, "run")
    assert error.value.code == "source_approval_unexpected"


def test_main_refuses_an_edit_template_with_the_closed_code(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _project(tmp_path)
    code = drv.main(
        [
            "--project-root",
            str(tmp_path),
            "--config",
            "configs/r3-vast-edit-plan.json",
            "--plan",
            "configs/r3-vast-edit-plan.json",
            "--gpu-probe-timeout-seconds",
            "15",
            "--preflight-profile",
            "configs/preflight/none.yaml",
            "--verdict-gate",
            "configs/evaluation/r3-verdict-gate.example.yaml",
            "--confirm-live",
        ]
    )
    assert code == 2
    assert json.loads(capsys.readouterr().out) == {
        "status": "failed",
        "reason": "plan_source_digest_unset",
    }
