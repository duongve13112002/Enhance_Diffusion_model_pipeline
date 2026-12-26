"""R-267: settings, id grammars, paid gate and labels of the R3 test UI (no server, no network).

Every configuration row has an override test and a refusal test; the id and path grammars carry
Hypothesis properties of their invariant; the paid gate and the label store are tried with the
attack classes of the pre-mortem (replay, expiry, wrong profile, overwrite, drift, traversal).
"""

from __future__ import annotations

import hashlib
import json
import threading
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import yaml
from hypothesis import given
from hypothesis import strategies as st

from image_correction.config import ConfigurationError, load_runtime_settings
from image_correction.generation_reference_send import REFERENCE_SEND_SCHEMA, _digest
from image_correction.judging_report import (
    UI_USER_VERDICTS_SCHEMA,
    report_digest,
    run_evidence,
    ui_case_digest,
    ui_report_digest,
)
from image_correction.paths import ProjectPaths
from image_correction.test_ui.documents import encode_document, has_lone_surrogate
from image_correction.test_ui.ids import (
    MAX_PATH_CHARACTERS,
    IdRefusedError,
    check_case_id,
    check_profile_id,
    check_run_id,
    contained_child,
    is_reserved_name,
)
from image_correction.test_ui.labels import LabelRefusedError, LabelStore
from image_correction.test_ui.outcome import (
    LABEL_UNRECOGNISED,
    clean_reason_codes,
    clean_token,
    flow_outcome,
    stage_outcome,
    stored_label,
    with_outcome,
)
from image_correction.test_ui.paid_gate import (
    PaidGate,
    PaidGateRefusedError,
    WindowReading,
    WindowUnreadableError,
)
from image_correction.test_ui.paid_surfaces import (
    PaidSurfaceUnreadableError,
    runtime_paid_providers,
)
from image_correction.test_ui.settings import (
    RUN_ID,
    ProfileSettings,
    UiSettings,
    load_ui_settings,
)
from image_correction.test_ui.views import generation_details
from tests.support.ui_catalog import per_flow

_LABELS = ["passed", "unverified", "not_met", "not_edited", "awaiting_review"]
_STAGE_LABEL = st.one_of(st.none(), st.sampled_from(_LABELS), st.text(max_size=12), st.integers())


@given(
    state=st.sampled_from(["finished", "running", "failed", "cancelled", "interrupted", "skipped"]),
    passed=st.one_of(st.none(), st.booleans(), st.integers(), st.text(max_size=4)),
    label=_STAGE_LABEL,
)
def test_a_stage_outcome_reads_passed_only_for_a_verified_pass(
    state: str, passed: object, label: object
) -> None:
    """Invariant: the word ``passed`` needs a finished stage with ``passed is True`` and a label
    that is absent or ``passed``; every other record reads some other token."""

    stage = {"kind": "generation", "state": state, "passed": passed, "label": label}
    outcome = stage_outcome(stage)
    verified = state == "finished" and passed is True and label in {None, "passed"}
    assert (outcome == "passed") == verified
    if state == "finished" and label in set(_LABELS) - {"passed"} and passed is False:
        assert outcome == label
    assert flow_outcome("failed", [stage]) == "failed"
    assert flow_outcome("completed", [stage]) == outcome or outcome == "not_run"


@given(value=st.one_of(st.none(), st.integers(), st.text(max_size=80), st.lists(st.text())))
def test_a_stored_label_is_none_only_when_the_service_gave_none(value: object) -> None:
    """Invariant: a present label never becomes None, so the flag alone cannot pass it."""

    stored = stored_label(value)
    assert (stored is None) == (value is None)
    assert stored in {None, value, LABEL_UNRECOGNISED} if isinstance(value, str | None) else True
    stage = {"kind": "edit", "state": "finished", "passed": True, "label": stored}
    assert (stage_outcome(stage) == "passed") == (value is None or value == "passed")


@pytest.mark.parametrize("label", [5, ["passed"], {"a": 1}, True, 1.5])
def test_a_stored_non_string_label_reads_unknown_not_a_crash(label: object) -> None:
    stage = {"kind": "edit", "state": "finished", "passed": True, "label": label}
    assert stage_outcome(stage) == "unknown"


@given(
    value=st.one_of(
        st.none(),
        st.integers(),
        st.text(max_size=80),
        st.lists(st.one_of(st.text(max_size=70), st.integers(), st.none()), max_size=40),
    )
)
def test_cleaning_keeps_only_bounded_lowercase_tokens(value: object) -> None:
    token = clean_token(value)
    assert token is None or (isinstance(value, str) and value == token and len(token) <= 64)
    codes = clean_reason_codes(value)
    assert len(codes) <= 16 and all(clean_token(code) == code for code in codes)


def test_with_outcome_tolerates_a_record_with_odd_stage_entries() -> None:
    document = {"state": "completed", "error_code": None, "stages": ["x", 3, None]}
    assert with_outcome(document)["outcome"] == "unknown"
    assert with_outcome({"state": "completed", "stages": None})["stages"] == []
    assert with_outcome({"state": "weird", "stages": []})["outcome"] == "unknown"


ROOT = Path(__file__).resolve().parents[2]
EXAMPLE = "configs/evaluation/r3-test-ui.example.yaml"


def raw_settings() -> dict[str, Any]:
    loaded: dict[str, Any] = yaml.safe_load((ROOT / EXAMPLE).read_text("utf-8"))
    return loaded


def ui_settings(**updates: Any) -> UiSettings:
    return UiSettings.model_validate(raw_settings() | updates)


def profile_with(index: int = 0, **updates: Any) -> dict[str, Any]:
    profile: dict[str, Any] = raw_settings()["profiles"][index]
    return per_flow(profile | updates)


# --- settings ----------------------------------------------------------------------------


def test_the_committed_example_loads_with_the_8gb_profile_and_the_798_haiku_entry() -> None:
    loaded = load_ui_settings(ProjectPaths(ROOT), EXAMPLE)
    assert [item.profile_id for item in loaded.profiles] == [
        "local-8gb",
        "haiku-primary-arm",
        "local-8gb-edit",
    ]
    free, paid, edit_only = loaded.profiles
    assert free.paid is None and set(free.flows) == {"generation", "edit", "generate_edit"}
    assert paid.paid is not None and paid.paid.window_decision == "798"
    assert paid.flows == ("generation",)
    assert edit_only.paid is None and edit_only.flows == ("edit",)
    assert loaded.profile("nope") is None


@pytest.mark.parametrize("field", sorted(UiSettings.model_fields))
def test_every_ui_setting_must_be_declared(field: str) -> None:
    values = raw_settings()
    del values[field]
    with pytest.raises(ValueError, match="declare every setting"):
        UiSettings.model_validate(values)


@pytest.mark.parametrize("field", sorted(ProfileSettings.model_fields))
def test_every_profile_setting_must_be_declared(field: str) -> None:
    values = profile_with()
    del values[field]
    with pytest.raises(ValueError, match="declare every setting"):
        ProfileSettings.model_validate(values)


def test_non_default_values_are_accepted() -> None:
    chosen = ui_settings(
        port=9100,
        allowed_hosts=["127.0.0.1:9100"],
        allowed_origins=["http://127.0.0.1:9100"],
        max_concurrent_runs=3,
        max_prompt_characters=10,
        max_upload_bytes=1_000,
        max_upload_pixels=2_000,
        max_reference_bytes=700,
        max_reference_pixels=900,
        max_reference_label_characters=3,
        accepted_image_media_types=["image/webp"],
        max_note_characters=0,
        max_request_bytes=5_000,
        confirm_token_lifetime_seconds=5.5,
        shutdown_grace_seconds=0.0,
        runs_subdir="runs/other/ui",
    )
    assert (chosen.port, chosen.max_concurrent_runs, chosen.runs_subdir) == (
        9100,
        3,
        "runs/other/ui",
    )
    assert (
        chosen.max_reference_bytes,
        chosen.max_reference_pixels,
        chosen.max_reference_label_characters,
        chosen.accepted_image_media_types,
    ) == (700, 900, 3, ("image/webp",))
    changed = ProfileSettings.model_validate(
        profile_with(flows=["edit"], images=3, seed=7, poll_interval_seconds=0.5)
    )
    assert (changed.flows, changed.images, changed.seed) == (("edit",), 3, 7)
    referencing = ProfileSettings.model_validate(
        profile_with(
            1,
            flows=["edit"],
            max_reference_images=4,
            reference_cloud_comparison=True,
            paid={"provider": "claude", "window_decision": "798", "calls_per_run": {"edit": 12}},
        )
    )
    assert (referencing.max_reference_images, referencing.reference_cloud_comparison) == (4, True)


@pytest.mark.parametrize(
    "updates",
    [
        {"bind_host": "0.0.0.0"},
        {"bind_host": "localhost"},
        {"bind_host": "::ffff:127.0.0.1"},
        {"bind_host": "10.0.0.5"},
        {"allowed_hosts": ["127.0.0.1:1"]},
        {"allowed_hosts": ["evil.example.test:8765"]},
        {"allowed_hosts": ["127.0.0.1:8765", "127.0.0.1:8765"]},
        {"allowed_hosts": []},
        {"allowed_origins": ["http://evil.example.test:8765"]},
        {"allowed_origins": ["https://127.0.0.1:8765"]},
        {"allowed_origins": []},
        {"max_concurrent_runs": 0},
        {"max_concurrent_runs": True},
        {"max_prompt_characters": 0},
        {"max_upload_bytes": 0},
        {"max_reference_bytes": 0},
        {"max_reference_bytes": True},
        {"max_reference_pixels": 0},
        {"max_reference_pixels": "16"},
        {"max_reference_label_characters": 0},
        {"accepted_image_media_types": []},
        {"accepted_image_media_types": ["image/gif"]},
        {"accepted_image_media_types": ["image/png", "image/png"]},
        {"accepted_image_media_types": "image/png"},
        {"max_request_bytes": 0},
        {"confirm_token_lifetime_seconds": 0.0},
        {"confirm_token_lifetime_seconds": float("inf")},
        {"shutdown_grace_seconds": -1.0},
        {"port": 0},
        {"port": 70_000},
        {"runs_subdir": "data/test-ui"},
        {"runs_subdir": "runs/../x"},
        {"runs_subdir": "/runs/x"},
        {"runs_subdir": "runs/"},
        {"contract": "r3-test-ui/2"},
        {"profiles": []},
        {"unknown_setting": 1},
    ],
)
def test_an_unsafe_or_incomplete_ui_configuration_is_refused(updates: dict[str, Any]) -> None:
    with pytest.raises(ValueError):
        ui_settings(**updates)


def test_duplicate_profile_ids_are_refused() -> None:
    profiles = raw_settings()["profiles"]
    with pytest.raises(ValueError):
        ui_settings(profiles=[profiles[0], profiles[0]])


@pytest.mark.parametrize(
    "updates",
    [
        {"profile_id": "Upper"},
        {"profile_id": "-x"},
        {"flows": []},
        {"flows": ["edit", "edit"]},
        {"flows": ["export"]},
        {"run_deadline_seconds": 10.0, "job_deadline_seconds": 20.0},
        {"job_deadline_seconds": 0.0},
        {"poll_interval_seconds": 0.0},
        {"images": 0},
        {"seed": -1},
        {"max_reference_images": -1},
        {"max_reference_images": True},
        {"max_reference_images": "2"},
        {"flows": ["generation"], "max_reference_images": 1},
        {"reference_cloud_comparison": "yes"},
        {"reference_cloud_comparison": 1},
        # The free entry requests no cloud call, so it cannot send pictures to a cloud judge.
        {"reference_cloud_comparison": True},
        {"aspect_ratio": "1:1", "size": "512x512"},
        {"generation_runtime_profile": "../x.yaml"},
        {"edit_runtime_profile": "configs/x.json"},
        {"edit_policy": {"allow_cloud": False}},
        {"paid": {"provider": "Claude", "window_decision": None, "calls_per_run": 1}},
        {"paid": {"provider": "claude", "window_decision": None, "calls_per_run": 0}},
        {"paid": {"provider": "claude", "window_decision": "bad id", "calls_per_run": 1}},
        {"paid": {"provider": "claude", "window_decision": None}},
        {"edit_route": "auto"},
        {"edit_route": None},
        {"edit_provider_profile_id": None},
        {"edit_policy": None},
        {"ocr_service_profile": "../ocr.yaml"},
        {"ocr_service_profile": 1},
    ],
)
def test_an_unsafe_profile_is_refused(updates: dict[str, Any]) -> None:
    with pytest.raises(ValueError):
        ProfileSettings.model_validate(per_flow(profile_with() | updates))


CALLS = {"generation": 16, "edit": 12, "generate_edit": 28}


@pytest.mark.parametrize(
    "calls",
    [
        1,
        None,
        {},
        {"generation": 16, "edit": 12},
        CALLS | {"generate_edit": 0},
        CALLS | {"generate_edit": True},
        CALLS | {"generate_edit": "28"},
        CALLS | {"generate_edit": None},
        CALLS | {"other": 1},
    ],
)
def test_the_paid_calls_state_one_positive_value_for_exactly_the_flows(calls: Any) -> None:
    paid = {"provider": "claude", "window_decision": "798"}
    entry = profile_with() | {"paid": paid | {"calls_per_run": CALLS}}
    loaded = ProfileSettings.model_validate(entry)
    assert loaded.paid is not None and loaded.paid.calls_per_run == CALLS
    with pytest.raises(ValueError, match="calls_per_run"):
        ProfileSettings.model_validate(entry | {"paid": paid | {"calls_per_run": calls}})
    # A value for a flow the entry does not offer would be ignored, so it is refused too.
    with pytest.raises(ValueError, match="each flow of the profile"):
        ProfileSettings.model_validate(entry | {"flows": ["generation"]})


def pipeline_entry(**updates: Any) -> dict[str, Any]:
    """The first entry with its edits sent to the generation pipeline."""

    entry = profile_with()
    return entry | {
        "edit_route": "pipeline",
        "edit_runtime_profile": entry["generation_runtime_profile"],
        "edit_client_config": entry["generation_client_config"],
        "edit_provider_profile_id": None,
        "edit_policy": None,
        **updates,
    }


def test_the_pipeline_route_is_accepted_with_its_one_service() -> None:
    chosen = ProfileSettings.model_validate(pipeline_entry(max_reference_images=3))
    assert (chosen.edit_route, chosen.edit_policy) == ("pipeline", None)
    assert chosen.edit_allows_cloud is False
    # Every tracked entry keeps the correction service.
    shipped = load_ui_settings(ProjectPaths(ROOT), EXAMPLE)
    assert {item.edit_route for item in shipped.profiles} == {"correction"}


@pytest.mark.parametrize(
    ("updates", "message"),
    [
        ({"flows": ["generation"]}, "edit stage"),
        ({"edit_policy": profile_with()["edit_policy"]}, "null"),
        ({"edit_provider_profile_id": "flux2-klein-images-edit"}, "null"),
        ({"edit_runtime_profile": profile_with()["edit_runtime_profile"]}, "one service"),
        ({"edit_client_config": profile_with()["edit_client_config"]}, "one service"),
    ],
)
def test_the_pipeline_route_refuses_every_value_it_would_ignore(
    updates: dict[str, Any], message: str
) -> None:
    with pytest.raises(ValueError, match=message):
        ProfileSettings.model_validate(pipeline_entry(**updates))


@pytest.mark.parametrize("field_name", [None, "label"])
def test_the_plan_grammar_validator_refuses_a_field_without_a_grammar(
    field_name: str | None,
) -> None:
    # Pydantic always names the field; the validator still refuses instead of guessing a grammar.
    info = SimpleNamespace(field_name=field_name)
    for value in (None, "1:1"):
        with pytest.raises(ValueError, match="no plan grammar"):
            ProfileSettings.require_plan_grammar(value, info)


def test_the_loader_refuses_unreadable_oversized_and_non_mapping_files(tmp_path: Path) -> None:
    paths = ProjectPaths(tmp_path)
    (tmp_path / "configs").mkdir()
    (tmp_path / "configs" / "list.yaml").write_text("- 1\n", encoding="utf-8")
    (tmp_path / "configs" / "dup.yaml").write_text("a: 1\na: 2\n", encoding="utf-8")
    (tmp_path / "configs" / "partial.yaml").write_text("contract: r3-test-ui/1\n", "utf-8")
    for name in ("list", "dup", "partial", "absent"):
        with pytest.raises(ConfigurationError):
            load_ui_settings(paths, f"configs/{name}.yaml")
    with pytest.raises(ConfigurationError):
        load_ui_settings(paths, "elsewhere/ui.yaml")


# --- ids and paths -----------------------------------------------------------------------


@given(st.text(max_size=80))
def test_a_run_id_is_accepted_only_if_it_matches_the_ascii_grammar(value: str) -> None:
    try:
        checked = check_run_id(value)
    except IdRefusedError:
        assert RUN_ID.fullmatch(value) is None or not value.isascii()
    else:
        assert checked == value and RUN_ID.fullmatch(value) and "." not in value
        assert "/" not in value and "\\" not in value and ".." not in value


@given(st.text(max_size=80))
def test_profile_and_case_ids_never_admit_a_separator_or_a_dot(value: str) -> None:
    for check in (check_profile_id, check_case_id):
        try:
            checked = check(value)
        except IdRefusedError:
            continue
        assert checked == value
        assert not set(checked) & set("/\\.:\x00 ")


@pytest.fixture(scope="module")
def shared_root(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return tmp_path_factory.mktemp("contained")


@given(parts=st.lists(st.text(max_size=12), min_size=1, max_size=4))
def test_a_contained_child_never_leaves_its_root(shared_root: Path, parts: list[str]) -> None:
    try:
        child = contained_child(shared_root, *parts)
    except IdRefusedError:
        return
    assert child.resolve().is_relative_to(shared_root.resolve())
    assert child.parent.resolve().is_relative_to(shared_root.resolve())


@pytest.mark.parametrize("name", ["..", ".", "a/b", "a\\b", "", "C:x", "x\x00y", "a:b"])
def test_contained_child_refuses_traversal_spellings(tmp_path: Path, name: str) -> None:
    with pytest.raises(IdRefusedError):
        contained_child(tmp_path, name)


def test_contained_child_refuses_a_link_out_of_the_root(tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    root = tmp_path / "root"
    root.mkdir()
    link = root / "link"
    try:
        link.symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip("symlinks are not available here")
    with pytest.raises(IdRefusedError):
        contained_child(root, "link", "x")


RESERVED_NAMES = [
    "nul",
    "NUL",
    "con",
    "prn",
    "aux",
    "com1",
    "com9",
    "lpt1",
    "lpt9",
    "nul.txt",
    "con.json",
    "aux.png.bak",
    "conin$",
    "conout$",
    "x.",
    "x ",
    "x. ",
]


@pytest.mark.parametrize("name", RESERVED_NAMES)
def test_platform_reserved_names_are_refused_by_every_id_check_and_by_containment(
    tmp_path: Path, name: str
) -> None:
    assert is_reserved_name(name)
    for check in (check_run_id, check_case_id, check_profile_id):
        with pytest.raises(IdRefusedError):
            check(name)
    with pytest.raises(IdRefusedError) as caught:
        contained_child(tmp_path, name)
    assert caught.value.code == "path_refused"


@pytest.mark.parametrize("name", ["ui-run-1", "case-1", "nuls", "console", "com10", "lpt0", "a-b"])
def test_ordinary_names_are_not_reserved(name: str) -> None:
    assert not is_reserved_name(name)


def test_a_path_over_the_length_bound_is_refused_and_one_under_it_is_not(tmp_path: Path) -> None:
    room = MAX_PATH_CHARACTERS - len(str(tmp_path.resolve())) - 1
    assert room > 8
    contained_child(tmp_path, "a" * room)
    with pytest.raises(IdRefusedError) as caught:
        contained_child(tmp_path, "a" * (room + 1))
    assert caught.value.code == "path_refused"


def test_a_missing_root_and_an_os_error_while_probing_are_refusals(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with pytest.raises(IdRefusedError):
        contained_child(tmp_path / "absent", "x")

    def broken(self: Path) -> bool:
        raise OSError("device name")

    monkeypatch.setattr(Path, "is_symlink", broken)
    with pytest.raises(IdRefusedError):
        contained_child(tmp_path, "x")


@given(st.text(alphabet="abcnulcomptx0123456789-. $", max_size=14))
def test_a_reserved_component_is_never_a_contained_child(shared_root: Path, name: str) -> None:
    try:
        child = contained_child(shared_root, name)
    except IdRefusedError:
        return
    assert not is_reserved_name(name) and child.name == name


# --- lossless documents (C3) -------------------------------------------------------------


@pytest.mark.parametrize("text", ["plain", "café \U0001f600", "lone \ud800 surrogate", "\udfff"])
def test_a_document_round_trips_every_text_including_a_lone_surrogate(text: str) -> None:
    data = encode_document({"text": text, "n": 1})
    assert data.isascii() and json.loads(data) == {"text": text, "n": 1}


def test_a_document_refuses_a_non_finite_number() -> None:
    with pytest.raises(ValueError):
        encode_document({"x": float("nan")})


@given(st.text(max_size=40))
def test_has_lone_surrogate_matches_the_utf8_encoder(text: str) -> None:
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        assert has_lone_surrogate(text)
    else:
        assert not has_lone_surrogate(text)
        assert json.loads(encode_document({"t": text}))["t"] == text


# --- removed ceilings and the cloud cross-rule (C2) --------------------------------------


def test_the_paid_calls_per_run_has_no_source_ceiling() -> None:
    huge = granted_profile(calls_per_run=10**9)
    assert huge.paid is not None and huge.paid.calls_per_run == {"generation": 10**9}
    one = ProfileSettings.model_validate(
        profile_with(1, paid={"provider": "claude", "window_decision": None, "calls_per_run": 1})
    )
    assert one.paid is not None and one.paid.calls_per_run == {"generation": 1}


@pytest.mark.parametrize(
    "updates",
    [
        {"allow_cloud": True},
        {"edit_policy": {**profile_with()["edit_policy"], "allow_cloud": True}},
    ],
)
def test_a_profile_that_requests_cloud_calls_must_declare_its_paid_block(
    updates: dict[str, Any],
) -> None:
    with pytest.raises(ValueError, match="paid block"):
        ProfileSettings.model_validate(profile_with() | updates)
    declared = {"provider": "gemini", "window_decision": None, "calls_per_run": 2}
    entry = per_flow(profile_with() | updates | {"paid": declared})
    assert ProfileSettings.model_validate(entry).paid


# --- paid surface derived from the loaded runtime profile (C2) ---------------------------


def _switch(enabled: bool) -> SimpleNamespace:
    return SimpleNamespace(enabled=enabled)


def fake_runtime(**changes: Any) -> SimpleNamespace:
    """A runtime profile with every paid surface off; ``changes`` turns surfaces on."""

    roles = SimpleNamespace(
        planner_primary=_switch(False),
        audit=_switch(False),
        verification=_switch(False),
        reader=_switch(False),
    )
    escalation_roles = SimpleNamespace(
        **{
            name: _switch(False)
            for name in (
                "merged_vlm_primary",
                "prompt_enhancement",
                "verification",
                "count",
                "concept_card",
                "merged_vlm",
                "audit",
            )
        }
    )
    escalation = SimpleNamespace(
        enabled=False,
        primary_vlm_arm=SimpleNamespace(declared=False),
        named_primary_roles=None,
        roles=escalation_roles,
    )
    base: dict[str, Any] = {
        "claude": SimpleNamespace(enabled=True, roles=roles, escalation=escalation),
        "gemini_vlm": None,
        "openai_vlm": None,
        "vlm_diagnostic": None,
        "requirement_planner": SimpleNamespace(planner_provider_id="local"),
        "editor": SimpleNamespace(gemini=None),
        "enabled_gemini_generators": lambda: (),
    }
    return SimpleNamespace(**(base | changes))


def test_the_shipped_local_profile_can_spend_nothing_unless_cloud_is_requested() -> None:
    resolved = load_runtime_settings(
        ROOT / "configs/evaluation/r3-gen-8gb-correction.example.yaml", ROOT
    )
    assert runtime_paid_providers(resolved.settings, cloud_requested=False) == frozenset()
    # Decision 1011: the profile ships Claude off (its only escalation planner role is retired).
    assert runtime_paid_providers(resolved.settings, cloud_requested=True) == {"gemini"}


def test_a_profile_with_every_surface_off_derives_nothing() -> None:
    assert runtime_paid_providers(fake_runtime(), cloud_requested=True) == frozenset()


def test_each_always_on_surface_is_derived_without_a_cloud_request() -> None:
    settings = fake_runtime()
    settings.claude.roles.audit.enabled = True
    assert runtime_paid_providers(settings, cloud_requested=False) == {"claude"}
    # Decision 589: the cloud reader is a paid surface of its own, whatever the audit provider is.
    reader = fake_runtime()
    reader.claude.roles.reader.enabled = True
    assert runtime_paid_providers(reader, cloud_requested=False) == {"claude"}
    arm = fake_runtime()
    arm.claude.escalation.primary_vlm_arm.declared = True
    assert runtime_paid_providers(arm, cloud_requested=False) == {"claude"}
    merged = fake_runtime()
    merged.claude.escalation.enabled = True
    merged.claude.escalation.roles.merged_vlm_primary.enabled = True
    assert runtime_paid_providers(merged, cloud_requested=False) == {"claude"}
    for field in ("gemini_vlm", "vlm_diagnostic"):
        assert runtime_paid_providers(
            fake_runtime(**{field: _switch(True)}), cloud_requested=False
        ) == {"gemini"}
    assert runtime_paid_providers(
        fake_runtime(enabled_gemini_generators=lambda: ("g",)), cloud_requested=False
    ) == {"gemini"}
    # Decision 1011: the one planner backend is a paid surface when it is a cloud provider.
    for provider, expected in (
        ("local", frozenset()),
        ("claude", {"claude"}),
        ("gemini", {"gemini"}),
    ):
        backend = SimpleNamespace(planner_provider_id=provider)
        assert (
            runtime_paid_providers(fake_runtime(requirement_planner=backend), cloud_requested=False)
            == expected
        )


def test_the_request_gated_surfaces_are_derived_only_when_cloud_is_requested() -> None:
    escalated = fake_runtime()
    escalated.claude.escalation.enabled = True
    escalated.claude.escalation.roles.count.enabled = True
    assert runtime_paid_providers(escalated, cloud_requested=False) == frozenset()
    assert runtime_paid_providers(escalated, cloud_requested=True) == {"claude"}
    editor = fake_runtime(editor=SimpleNamespace(gemini=_switch(True)))
    assert runtime_paid_providers(editor, cloud_requested=False) == frozenset()
    assert runtime_paid_providers(editor, cloud_requested=True) == {"gemini"}


def test_a_profile_whose_surfaces_cannot_be_read_is_an_error_never_an_empty_set() -> None:
    with pytest.raises(PaidSurfaceUnreadableError) as caught:
        runtime_paid_providers(SimpleNamespace(), cloud_requested=False)
    assert caught.value.code == "paid_surface_unclassifiable"


# --- the generation details projection ---------------------------------------------------


def job_document(**record: Any) -> dict[str, Any]:
    return {"state": "completed", "reason_code": None, "record": record}


def test_nothing_is_projected_without_a_job_record() -> None:
    jobs: tuple[Any, ...] = (None, [], {}, {"record": None}, {"record": "x"})
    for job in jobs:
        assert generation_details(job, None, None) is None


def test_the_verdict_is_unverified_when_the_selected_candidate_is_unverifiable() -> None:
    job = job_document(
        ranking=[
            {"candidate_index": 0, "unverifiable": False},
            {"candidate_index": 1, "unverifiable": True, "mandatory_total": 2},
        ],
        result={"selected_candidate": 1, "passed": True, "status": "completed"},
    )
    details = generation_details(job, None, None)
    assert details is not None and details["verdict"]["outcome"] == "unverified"
    assert details["requirements"]["mandatory_total"] == 2
    assert details["preservation"] is None and details["stage_timings"] is None


@pytest.mark.parametrize(("passed", "outcome"), [(True, "pass"), (False, "fail"), (None, None)])
def test_the_verdict_outcome_follows_the_stored_result(passed: object, outcome: object) -> None:
    result = {"selected_candidate": 0, "passed": passed}
    job = job_document(ranking=[{"candidate_index": 0}], result=result)
    details = generation_details(job, {"driver_wall_seconds": 3.0}, {"status": "completed"})
    assert details is not None and details["verdict"]["outcome"] == outcome
    assert details["stage_timings"]["driver_wall_seconds"] == 3.0
    assert details["status"]["status"] == "completed"


def test_the_dropped_reference_codes_of_the_row_are_shown_only_when_there_are_some() -> None:
    job = job_document(ranking=[{"candidate_index": 0}], result={"selected_candidate": 0})
    codes = ["reference_dropped_by_keyword_limit", "reference_dropped_reference_off_concept"]
    shown = generation_details(
        job, None, {"reference_trim": {"sent": []}, "reference_drop_codes": codes}
    )
    assert shown is not None and shown["references"]["drop_codes"] == codes
    for row in ({"reference_trim": {"sent": []}, "reference_drop_codes": []}, {"status": "x"}):
        quiet = generation_details(job, None, row)
        assert quiet is None or "drop_codes" not in (quiet["references"] or {})


def _edit_send_plan(*, route_id: str = "flux2-klein-images-edit") -> dict[str, Any]:
    rows = []
    for index, digest in enumerate(("a" * 64, "b" * 64), start=1):
        rows.append(
            {
                "source_roster_index": index,
                "roster_index": index,
                "reference_asset_id": f"user-ref-{digest[:16]}",
                "original_sha256": digest,
                "original_width": 512,
                "original_height": 512,
                "original_byte_count": 1000,
                "sent_sha256": digest,
                "sent_width": 512,
                "sent_height": 512,
                "sent_byte_count": 1000,
                "downscaled": False,
            }
        )
    body = {
        "schema": REFERENCE_SEND_SCHEMA,
        "family": "flux2",
        "size_policy": "keep_first_size",
        "max_pixels": 1048576,
        "size_multiple": 16,
        "max_decode_pixels": 16777216,
        "max_aspect_error": 0.02,
        "judged_against": "original",
        "sent": rows,
        "dropped": [],
    }
    return {"route_id": route_id, **body, "sha256": _digest(body)}


def test_failed_input_image_edit_shows_the_plan_and_unavailable_dispatch() -> None:
    plan = _edit_send_plan()
    job = job_document(
        edit_reference_send=plan,
        correction={"status": "failed", "reason": "correction_failed"},
        # The parent job's counters refer to generation, even for an input-image edit.
        reference_payload={"sent": 0, "user_sent": 2, "wire_sent": 2, "dispatches": 1},
    )
    details = generation_details(job, None, None)
    assert details is not None
    refs = details["references"]
    assert refs["sent"] is None
    assert refs["edit_plan"] == {
        "route_id": "flux2-klein-images-edit",
        "sha256": plan["sha256"],
        "planned": [
            {
                "reference_asset_id": row["reference_asset_id"],
                "roster_index": row["roster_index"],
                "original_sha256": row["original_sha256"],
                "planned_sha256": row["sent_sha256"],
                "planned_width": 512,
                "planned_height": 512,
                "downscaled": False,
            }
            for row in plan["sent"]
        ],
    }
    assert refs["edit_dispatch"] == {
        "available": False,
        "correction_status": "failed",
        "correction_reason": "correction_failed",
    }


@pytest.mark.parametrize(
    ("automatic", "user", "dispatches"), [(0, 2, 1), (1, 1, 2), (0, 0, 1), (0, 0, 0)]
)
def test_edit_dispatch_counts_come_from_the_child_receipt(
    automatic: int, user: int, dispatches: int
) -> None:
    job = job_document(
        edit_reference_send=_edit_send_plan(),
        correction={
            "status": "not_corrected",
            "reason": "candidate_not_completed",
            "reference_payload": {
                "sent": automatic,
                "user_sent": user,
                "wire_sent": automatic + user,
                "dispatches": dispatches,
                "unexpected_metadata": "private unprojected data",
            },
        },
    )
    details = generation_details(job, None, None)
    assert details is not None
    assert details["references"]["edit_dispatch"] == {
        "available": True,
        "correction_status": "not_corrected",
        "correction_reason": "candidate_not_completed",
        "automatic_sent": automatic,
        "user_sent": user,
        "wire_sent": automatic + user,
        "dispatches": dispatches,
    }
    assert "private unprojected data" not in json.dumps(details)


@pytest.mark.parametrize(
    "change",
    [
        {"dispatches": None},
        {"dispatches": 0},
        {"dispatches": True},
        {"sent": -1, "user_sent": 3},
        {"user_sent": "2"},
        {"user_sent": False, "wire_sent": 0},
        {"wire_sent": 3},
        {"dispatch_evidence": "legacy_unavailable"},
        {"dispatch_evidence": "unknown"},
        {"legacy_dispatches": 1},
    ],
)
def test_edit_dispatch_never_confirms_incomplete_or_contradictory_counts(
    change: dict[str, object],
) -> None:
    payload = {"sent": 0, "user_sent": 2, "wire_sent": 2, "dispatches": 1} | change
    job = job_document(
        edit_reference_send=_edit_send_plan(),
        correction={
            "status": "failed",
            "reason": "provider private text",
            "reference_payload": payload,
        },
    )
    details = generation_details(job, None, None)
    assert details is not None
    assert details["references"]["edit_dispatch"] == {
        "available": False,
        "correction_status": "failed",
        "correction_reason": None,
    }
    assert "provider private text" not in json.dumps(details)


def test_generation_reference_panel_keeps_its_existing_shape() -> None:
    send = {"sent": 2}
    parent_payload = {"sent": 2, "user_sent": 0, "wire_sent": 2, "dispatches": 1}
    job = job_document(reference_send=send, reference_payload=parent_payload)
    details = generation_details(job, None, {"reference_trim": {"sent": []}})
    assert details is not None
    assert details["references"] == {"sent": send, "trim": {"sent": []}}
    only_parent = generation_details(job_document(reference_payload=parent_payload), None, None)
    assert only_parent is not None and only_parent["references"] is None


def test_confirmed_correction_dispatch_can_be_shown_without_an_edit_source_plan() -> None:
    send = {"sent": 1}
    job = job_document(
        reference_send=send,
        correction={
            "status": "corrected",
            "reference_payload": {"sent": 1, "user_sent": 0, "wire_sent": 1, "dispatches": 1},
        },
    )
    details = generation_details(job, None, None)
    assert details is not None
    assert details["references"]["sent"] == send
    assert details["references"]["edit_plan"] is None
    assert details["references"]["edit_dispatch"]["wire_sent"] == 1


@pytest.mark.parametrize("problem", ["digest", "duplicate", "row", "route", "extra", "transmitted"])
def test_malformed_edit_plan_rows_never_enter_the_panel(problem: str) -> None:
    plan = _edit_send_plan()
    if problem == "digest":
        plan["sha256"] = "c" * 64
    elif problem == "duplicate":
        plan["sent"][1]["reference_asset_id"] = plan["sent"][0]["reference_asset_id"]
    elif problem == "row":
        plan["sent"][0]["roster_index"] = True
    elif problem == "route":
        plan["route_id"] = "private/path text"
    elif problem == "extra":
        plan["sent"][0]["metadata"] = "private raw data"
    else:
        plan["transmitted"] = True
    if problem != "digest":
        plan["sha256"] = _digest(
            {
                key: value
                for key, value in plan.items()
                if key not in {"sha256", "route_id", "transmitted"}
            }
        )
    details = generation_details(job_document(edit_reference_send=plan), None, None)
    assert details is not None
    assert details["references"]["edit_plan"] is None
    assert details["references"]["edit_dispatch"]["available"] is False
    assert "private" not in json.dumps(details)


def test_oversized_edit_plan_keeps_the_bounded_marker_and_dispatch_availability() -> None:
    plan = {**_edit_send_plan(), "metadata": "x" * 70_000}
    details = generation_details(job_document(edit_reference_send=plan), None, None)
    assert details is not None
    refs = details["references"]
    assert refs["edit_plan"]["truncated"] is True
    assert refs["edit_plan"]["bytes"] == len(json.dumps(plan, ensure_ascii=True, allow_nan=False))
    assert refs["edit_dispatch"]["available"] is False


def test_a_job_without_a_result_has_no_verdict_and_an_oversized_slot_is_replaced() -> None:
    huge = job_document(planner={"x": "y" * 70_000}, ledger_sha256="b" * 64)
    details = generation_details(huge, None, None)
    assert details is not None and details["verdict"] is None
    requirements = details["requirements"]
    assert requirements["truncated"] is True and requirements["bytes"] > 65_536


# --- paid gate ---------------------------------------------------------------------------


_ALL_FLOWS = frozenset({"generation", "edit", "generate_edit"})


def _reading(used: int, ceiling: int | None, flows: frozenset[str] = _ALL_FLOWS) -> WindowReading:
    return WindowReading(used, ceiling, flows)


_GRANTED_READING = _reading(0, 60)


class Window:
    def __init__(self, reading: WindowReading | None = _GRANTED_READING) -> None:
        self.reading: WindowReading | Exception | None = reading

    def __call__(self, _paid: Any) -> WindowReading | None:
        if isinstance(self.reading, Exception):
            raise self.reading
        return self.reading


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def granted_profile(**paid: Any) -> ProfileSettings:
    base = {"provider": "claude", "window_decision": "ui-1", "calls_per_run": 60}
    return ProfileSettings.model_validate(profile_with(1, paid=base | paid))


def make_gate(window: Window, clock: Clock | None = None, lifetime: float = 120.0) -> PaidGate:
    return PaidGate(window, lifetime_seconds=lifetime, monotonic=clock or Clock())


def test_a_token_is_single_use_and_spends_the_allowance_until_released() -> None:
    window, profile = Window(), granted_profile()
    gate = make_gate(window)
    token, calls, lifetime = gate.issue(profile)
    assert (calls, lifetime) == (60, 120.0)
    gate.reserve(profile, token, "ui-1", "generation")
    assert gate.reserved_runs == 1
    with pytest.raises(PaidGateRefusedError) as replay:
        gate.reserve(profile, token, "ui-2", "generation")
    assert replay.value.code == "paid_token_invalid"
    # The reserved calls are held: nothing is left for a second run of the same window.
    with pytest.raises(PaidGateRefusedError) as low:
        gate.issue(profile)
    assert low.value.code == "paid_allowance_too_low"
    gate.release(profile.profile_id, "ui-1")
    assert gate.reserved_runs == 0
    gate.issue(profile)


@pytest.mark.parametrize(
    ("reading", "code"),
    [
        (None, "paid_window_not_granted"),
        (WindowUnreadableError(), "paid_ledger_unreadable"),
        (_reading(0, None), "paid_window_unbounded"),
        (_reading(10, 60), "paid_allowance_too_low"),
        (_reading(61, 60), "paid_allowance_too_low"),
        (_reading(-1, 60), "paid_ledger_unreadable"),
    ],
)
def test_an_unusable_window_refuses_with_one_fixed_code(reading: Any, code: str) -> None:
    with pytest.raises(PaidGateRefusedError) as caught:
        make_gate(Window(reading)).issue(granted_profile())
    assert caught.value.code == code


def test_the_shipped_haiku_entry_is_the_798_generation_window() -> None:
    shipped = load_ui_settings(ProjectPaths(ROOT), EXAMPLE).profiles[1]
    assert shipped.profile_id == "haiku-primary-arm"
    assert shipped.paid is not None and shipped.paid.window_decision == "798"
    assert (shipped.flows, shipped.allow_cloud, shipped.paid.calls_per_run) == (
        ("generation",),
        True,
        {"generation": 60},
    )


def test_ui_haiku_arm_755_generation_only() -> None:
    # Scenario 31 (C10): a named window covers generation only; edit and generate_edit are
    # refused with room left, and generation is admitted up to the window's remaining room.
    named = _reading(0, 285, frozenset({"generation"}))
    profile = ProfileSettings.model_validate(
        profile_with(1, paid={"provider": "claude", "window_decision": "755", "calls_per_run": 60})
    )
    gate = make_gate(Window(named))
    for flow in ("edit", "generate_edit"):
        token, _, _ = gate.issue(profile)
        with pytest.raises(PaidGateRefusedError) as caught:
            gate.reserve(profile, token, f"ui-{flow.replace('_', '-')}", flow)
        assert caught.value.code == "paid_flow_not_granted"
    assert gate.reserved_runs == 0
    token, _, _ = gate.issue(profile)
    gate.reserve(profile, token, "ui-gen", "generation")
    assert gate.reserved_runs == 1
    # 285 - 225 used = 60 left, held by the running run: a second run gets nothing.
    near = make_gate(Window(_reading(225, 285, frozenset({"generation"}))))
    token, _, _ = near.issue(profile)
    near.reserve(profile, token, "ui-a", "generation")
    with pytest.raises(PaidGateRefusedError) as low:
        near.issue(profile)
    assert low.value.code == "paid_allowance_too_low"
    with pytest.raises(PaidGateRefusedError) as short:
        make_gate(Window(_reading(226, 285, frozenset({"generation"})))).issue(profile)
    assert short.value.code == "paid_allowance_too_low"


def test_a_window_covering_none_of_the_entry_flows_issues_no_token() -> None:
    edit_only = ProfileSettings.model_validate(
        profile_with(
            1,
            flows=["edit"],
            paid={"provider": "claude", "window_decision": "755", "calls_per_run": 1},
        )
    )
    with pytest.raises(PaidGateRefusedError) as caught:
        make_gate(Window(_reading(0, 285, frozenset({"generation"})))).issue(edit_only)
    assert caught.value.code == "paid_flow_not_granted"
    with pytest.raises(PaidGateRefusedError) as malformed:
        make_gate(
            Window(WindowReading(0, 285, {"generation"}))  # type: ignore[arg-type]
        ).issue(edit_only)
    assert malformed.value.code == "paid_ledger_unreadable"


def test_a_free_profile_never_gets_a_token() -> None:
    free = load_ui_settings(ProjectPaths(ROOT), EXAMPLE).profiles[0]
    with pytest.raises(PaidGateRefusedError) as caught:
        make_gate(Window()).issue(free)
    assert caught.value.code == "profile_not_paid"


def test_an_expired_foreign_or_unknown_token_is_refused() -> None:
    clock, window, profile = Clock(), Window(), granted_profile()
    gate = make_gate(window, clock, lifetime=10.0)
    token, _, _ = gate.issue(profile)
    clock.now += 10.0
    with pytest.raises(PaidGateRefusedError):
        gate.reserve(profile, token, "ui-1", "generation")
    token, _, _ = gate.issue(profile)
    other = granted_profile(calls_per_run=30)
    with pytest.raises(PaidGateRefusedError):
        # Bound to the calls the token was issued for.
        gate.reserve(other, token, "ui-1", "generation")
    for bad in (None, "", 5, "not-a-token", b"x"):
        with pytest.raises(PaidGateRefusedError):
            gate.reserve(profile, bad, "ui-1", "generation")


def test_the_window_is_read_again_when_the_token_is_spent() -> None:
    window, profile = Window(), granted_profile()
    gate = make_gate(window)
    token, _, _ = gate.issue(profile)
    window.reading = _reading(55, 60)  # another consumer used the allowance meanwhile
    with pytest.raises(PaidGateRefusedError) as caught:
        gate.reserve(profile, token, "ui-1", "generation")
    assert caught.value.code == "paid_allowance_too_low"
    assert gate.reserved_runs == 0


def test_the_gate_needs_a_positive_lifetime() -> None:
    with pytest.raises(ValueError):
        PaidGate(Window(), lifetime_seconds=0.0)


# --- labels ------------------------------------------------------------------------------


def make_run(
    runs: Path, run_id: str = "ui-run-1", case_id: str = "case-1", body: str = "{}"
) -> Path:
    case = runs / run_id / case_id
    case.mkdir(parents=True)
    (case / "terminal.json").write_text(body, encoding="utf-8")
    return runs / run_id


@pytest.fixture
def store(tmp_path: Path) -> tuple[LabelStore, Path, Path]:
    runs, labels = tmp_path / "runs", tmp_path / "labels"
    runs.mkdir()
    labels.mkdir()
    return LabelStore(labels, runs, max_note_characters=40), runs, tmp_path / "exports"


def test_a_label_is_create_only_and_the_newest_wins(store: tuple[LabelStore, Path, Path]) -> None:
    labels, runs, _ = store
    make_run(runs)
    first = labels.add("ui-run-1", "case-1", verdict="pass", criteria={"T4": "pass"}, note="ok")
    second = labels.add("ui-run-1", "case-1", verdict="fail", criteria={}, note="changed my mind")
    assert (first, second) == (1, 2)
    latest = labels.latest("ui-run-1", "case-1")
    assert latest is not None and latest["verdict"] == "fail" and latest["ordinal"] == 2
    # The first file is untouched.
    first_file = next((labels._labels / "ui-run-1" / "case-1").glob("user-label.1.json"))
    assert json.loads(first_file.read_text("utf-8"))["verdict"] == "pass"


def test_concurrent_labels_get_distinct_ordinals(store: tuple[LabelStore, Path, Path]) -> None:
    labels, runs, _ = store
    make_run(runs)
    seen: list[int] = []

    def work() -> None:
        seen.append(labels.add("ui-run-1", "case-1", verdict="pass", criteria={}, note=""))

    threads = [threading.Thread(target=work) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert sorted(seen) == list(range(1, 9))


@pytest.mark.parametrize(
    "bad",
    [
        {"verdict": "maybe"},
        {"verdict": None},
        {"criteria": {"T9": "pass"}},
        {"criteria": {"T4": "great"}},
        {"criteria": []},
        {"note": "x" * 41},
        {"note": "nul\x00"},
        {"note": "bell\x07"},
        {"note": 5},
    ],
)
def test_an_invalid_label_is_refused_and_stores_nothing(
    store: tuple[LabelStore, Path, Path], bad: dict[str, Any]
) -> None:
    labels, runs, _ = store
    make_run(runs)
    fields: dict[str, Any] = {"verdict": "pass", "criteria": {}, "note": ""} | bad
    with pytest.raises(LabelRefusedError):
        labels.add("ui-run-1", "case-1", **fields)
    assert labels.latest("ui-run-1", "case-1") is None


@pytest.mark.parametrize(
    ("run_id", "case_id"),
    [("../x", "case-1"), ("ui-run-1", "../x"), ("ui-run-1", "a/b"), ("UI", "case-1"), ("", "c")],
)
def test_label_ids_cannot_traverse(
    store: tuple[LabelStore, Path, Path], run_id: str, case_id: str
) -> None:
    labels, runs, _ = store
    make_run(runs)
    with pytest.raises(IdRefusedError):
        labels.add(run_id, case_id, verdict="pass", criteria={}, note="")


def test_a_label_for_an_unknown_case_is_refused(store: tuple[LabelStore, Path, Path]) -> None:
    labels, runs, _ = store
    make_run(runs)
    with pytest.raises(LabelRefusedError) as caught:
        labels.add("ui-run-1", "case-2", verdict="pass", criteria={}, note="")
    assert caught.value.code == "label_case_unknown"


def test_the_export_binds_the_run_digest_and_is_create_only(
    store: tuple[LabelStore, Path, Path],
) -> None:
    labels, runs, exports = store
    run_dir = make_run(runs, body='{"a": 1}')
    labels.add("ui-run-1", "case-1", verdict="pass", criteria={"T7": "na"}, note="n")
    first = labels.export("ui-run-1", exports)
    second = labels.export("ui-run-1", exports)
    assert first != second and first.exists() and second.exists()
    document = json.loads(first.read_text("utf-8"))
    assert document["schema"] == UI_USER_VERDICTS_SCHEMA
    assert document["run_id"] == "ui-run-1"
    evidence = run_evidence(run_dir)
    assert document["report_digest"] == ui_report_digest(
        evidence, {"case-1": ui_case_digest(run_dir, evidence, "case-1")}
    )
    assert document["verdicts"] == [
        {"case_id": "case-1", "verdict": "pass", "criteria": {"T7": "na"}, "note": "n"}
    ]


def test_an_export_refuses_a_label_whose_evidence_changed(
    store: tuple[LabelStore, Path, Path],
) -> None:
    labels, runs, exports = store
    run_dir = make_run(runs, body='{"a": 1}')
    labels.add("ui-run-1", "case-1", verdict="pass", criteria={}, note="")
    (run_dir / "case-1" / "terminal.json").write_text('{"a": 2}', encoding="utf-8")
    with pytest.raises(LabelRefusedError) as caught:
        labels.export("ui-run-1", exports)
    assert caught.value.code == "label_evidence_changed"
    assert not exports.exists() or not list(exports.iterdir())


def test_ui_display_change_refuses_stale_save_and_export(
    store: tuple[LabelStore, Path, Path],
) -> None:
    labels, runs, exports = store
    run_dir = make_run(runs, body="{}")
    image = run_dir / "case-1" / "display-only.png"
    image.write_bytes(b"first")
    snapshot = labels.display_digest("ui-run-1", "case-1")
    labels.add(
        "ui-run-1", "case-1", verdict="pass", criteria={}, note="", expected_display_digest=snapshot
    )
    image.write_bytes(b"second")
    with pytest.raises(LabelRefusedError, match="label_evidence_changed"):
        labels.add(
            "ui-run-1",
            "case-1",
            verdict="pass",
            criteria={},
            note="",
            expected_display_digest=snapshot,
        )
    with pytest.raises(LabelRefusedError, match="label_evidence_changed"):
        labels.export("ui-run-1", exports)


def test_an_export_without_labels_or_without_a_run_is_refused(
    store: tuple[LabelStore, Path, Path],
) -> None:
    labels, runs, exports = store
    make_run(runs)
    for run_id in ("ui-run-1", "ui-run-9"):
        with pytest.raises(LabelRefusedError):
            labels.export(run_id, exports)


def test_the_note_limit_is_a_setting() -> None:
    with pytest.raises(ValueError):
        LabelStore(Path("a"), Path("b"), max_note_characters=-1)


def test_report_digest_is_the_digest_build_report_binds(tmp_path: Path) -> None:
    run_dir = make_run(tmp_path, body="{}")
    digest = report_digest(run_dir)
    assert len(digest) == 64
    (run_dir / "case-1" / "terminal.json").write_text('{"x":1}', encoding="utf-8")
    assert report_digest(run_dir) != digest
    expected_row = [["case-1", hashlib.sha256(b'{"x":1}').hexdigest()]]
    text = json.dumps(expected_row, separators=(",", ":"), ensure_ascii=True)
    assert run_evidence(run_dir).legacy_digest == hashlib.sha256(text.encode("ascii")).hexdigest()
    assert report_digest(run_dir) != run_evidence(run_dir).legacy_digest
