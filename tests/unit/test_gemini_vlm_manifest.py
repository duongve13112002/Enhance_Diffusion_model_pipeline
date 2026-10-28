"""R3-VLMN-R3 A1: the pre-registered job list of the Gemini VLM window (decisions 412, 456, 457).

The shared core (``job_manifest``) is exercised through the Gemini rules; the Claude arm keeps its
own tests. A list for one provider is never a valid list for the other. CPU only, no network.
"""

from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction.claude_arm_manifest import (
    ARM_MANIFEST_RULES,
    ARM_MANIFEST_SCHEMA,
    ARM_MANIFEST_SCHEMA_V1,
    bound_arm_limits,
    manifest_document,
)
from image_correction.claude_settings import ArmLimits
from image_correction.gemini_vlm_manifest import (
    GEMINI_JOB_MODES,
    GEMINI_MANIFEST_RULES,
    GEMINI_MANIFEST_SCHEMA,
    gemini_manifest_document,
    load_gemini_job_manifest,
    parse_gemini_job_manifest,
)
from image_correction.gemini_vlm_settings import GeminiVlmError, GeminiVlmSettings
from image_correction.job_manifest import MAX_MANIFEST_BYTES, parse_job_manifest
from image_correction.paths import ProjectPathError, ProjectPaths
from tests.support.network_guard import no_network  # noqa: F401
from tests.unit.gemini_vlm_fixtures import (
    DECISION,
    LEDGER_PATH,
    MODE,
    job_digest,
    registered_jobs,
    with_changes,
)

pytestmark = pytest.mark.usefixtures("no_network")


def profile(**changes: Any) -> dict[str, Any]:
    return with_changes(changes)


def pinned(raw: dict[str, Any], data: bytes) -> GeminiVlmSettings:
    """The profile ``raw`` pinned to the digest of ``data``."""

    raw = copy.deepcopy(raw)
    raw["window"]["job_manifest_sha256"] = hashlib.sha256(data).hexdigest()
    return GeminiVlmSettings.model_validate(raw)


def document(raw: dict[str, Any] | None = None, jobs: int = 3) -> dict[str, Any]:
    settings = GeminiVlmSettings.model_validate(raw or profile())
    data = gemini_manifest_document(DECISION, registered_jobs(jobs), settings.arm_limits())
    return json.loads(data)


def dump(content: Any) -> bytes:
    return (json.dumps(content, indent=2, sort_keys=True) + "\n").encode("utf-8")


def parse(content: Any, raw: dict[str, Any] | None = None) -> Any:
    """Parse ``content`` (a document or raw bytes) under a profile pinned to exactly those bytes."""

    data = content if isinstance(content, bytes) else dump(content)
    return parse_gemini_job_manifest(data, pinned(raw or profile(), data))


# ----------------------------------------------------------------------------- the good file


def test_a_manifest_of_the_profiles_own_table_parses_and_admits_only_its_jobs() -> None:
    settings = GeminiVlmSettings.model_validate(profile())
    data = gemini_manifest_document(DECISION, registered_jobs(3), settings.arm_limits())

    manifest = parse_gemini_job_manifest(data, pinned(profile(), data))

    assert manifest.authorizing_decision == DECISION
    assert manifest.sha256 == hashlib.sha256(data).hexdigest()
    assert manifest.limits == settings.arm_limits()
    assert manifest.jobs == frozenset(registered_jobs(3))
    assert manifest.admits(mode=MODE, original_sha256=job_digest(0))
    assert not manifest.admits(mode=MODE, original_sha256=job_digest(3))
    assert not manifest.admits(mode="edit", original_sha256=job_digest(0))
    assert not manifest.admits(mode="", original_sha256="")


def test_the_document_is_canonical_sorted_and_carries_no_free_text() -> None:
    settings = GeminiVlmSettings.model_validate(profile())
    shuffled = list(reversed(registered_jobs(4)))

    first = gemini_manifest_document(DECISION, shuffled, settings.arm_limits())
    second = gemini_manifest_document(DECISION, registered_jobs(4), settings.arm_limits())

    assert first == second and first.endswith(b"\n") and b"\r" not in first
    content = json.loads(first)
    assert set(content) == {"schema", "authorizing_decision", "limits", "jobs"}
    assert content["schema"] == GEMINI_MANIFEST_SCHEMA == "r3-gemini-vlm-manifest-v1"
    assert content["limits"]["granted_roles"] == ["concept_select"]
    assert content["limits"]["ledger_path"] == LEDGER_PATH
    assert [entry["original_sha256"] for entry in content["jobs"]] == sorted(
        job_digest(index) for index in range(4)
    )


def test_the_rules_are_geminis_own_with_no_legacy_form() -> None:
    assert GEMINI_MANIFEST_RULES.schema == GEMINI_MANIFEST_SCHEMA
    assert GEMINI_MANIFEST_RULES.legacy_schema is None
    assert GEMINI_MANIFEST_RULES.legacy_decisions == frozenset()
    assert GEMINI_MANIFEST_RULES.modes == GEMINI_JOB_MODES == ("generate", "edit")
    assert GEMINI_MANIFEST_SCHEMA not in {ARM_MANIFEST_SCHEMA, ARM_MANIFEST_SCHEMA_V1}


# ----------------------------------------------------------------------------- refusals


def mutated(change: Any) -> dict[str, Any]:
    content = document()
    change(content)
    return content


def drop(key: str) -> Any:
    return lambda content: content.pop(key)


def set_key(key: str, value: Any) -> Any:
    return lambda content: content.__setitem__(key, value)


def set_limit(key: str, value: Any) -> Any:
    return lambda content: content["limits"].__setitem__(key, value)


def set_job(index: int, key: str, value: Any) -> Any:
    return lambda content: content["jobs"][index].__setitem__(key, value)


STRUCTURAL = [
    ("schema-claude-v2", set_key("schema", ARM_MANIFEST_SCHEMA)),
    ("schema-claude-v1", set_key("schema", ARM_MANIFEST_SCHEMA_V1)),
    ("schema-next-revision", set_key("schema", "r3-gemini-vlm-manifest-v2")),
    ("schema-empty", set_key("schema", "")),
    ("schema-missing", drop("schema")),
    ("schema-not-text", set_key("schema", 1)),
    ("decision-other", set_key("authorizing_decision", "476")),
    ("decision-int", set_key("authorizing_decision", 475)),
    ("decision-missing", drop("authorizing_decision")),
    ("limits-missing", drop("limits")),
    ("jobs-missing", drop("jobs")),
    ("jobs-not-a-list", set_key("jobs", {"a": 1})),
    ("jobs-empty", set_key("jobs", [])),
    ("extra-top-key", set_key("note", "free text")),
    ("job-extra-key", set_job(0, "note", "x")),
    ("job-missing-digest", lambda c: c["jobs"][0].pop("original_sha256")),
    ("job-missing-mode", lambda c: c["jobs"][0].pop("mode")),
    ("job-mode-unknown", set_job(0, "mode", "verify")),
    ("job-mode-case", set_job(0, "mode", "Generate")),
    ("job-mode-not-text", set_job(0, "mode", None)),
    ("job-digest-short", set_job(0, "original_sha256", "ab" * 31)),
    ("job-digest-upper", set_job(0, "original_sha256", "AB" * 32)),
    ("job-digest-not-text", set_job(0, "original_sha256", 7)),
    ("job-not-an-object", lambda c: c["jobs"].__setitem__(0, "abc")),
    ("job-repeated", lambda c: c["jobs"].append(copy.deepcopy(c["jobs"][0]))),
    ("limits-not-an-object", set_key("limits", [])),
    ("limits-extra-key", set_limit("usd_cap", 1)),
    ("limits-missing-key", lambda c: c["limits"].pop("calls_per_day")),
    ("limits-window", set_limit("window_calls", 51)),
    ("limits-window-null", set_limit("window_calls", None)),
    ("limits-job", set_limit("calls_per_job", 5)),
    ("limits-job-null", set_limit("calls_per_job", None)),
    ("limits-day", set_limit("calls_per_day", 21)),
    ("limits-key-day", set_limit("calls_per_key_per_day", 21)),
    ("limits-ledger-other", set_limit("ledger_path", "runs/other/ledger.sqlite3")),
    ("limits-ledger-backslash", set_limit("ledger_path", "runs\\gemini-vlm\\call-ledger.sqlite3")),
    ("limits-ledger-dot-part", set_limit("ledger_path", "runs/./gemini-vlm/call-ledger.sqlite3")),
    ("limits-roles-wider", set_limit("granted_roles", ["concept_select", "verification"])),
    ("limits-roles-empty", set_limit("granted_roles", [])),
    ("limits-roles-other", set_limit("granted_roles", ["verification"])),
    ("limits-roles-repeat", set_limit("granted_roles", ["concept_select", "concept_select"])),
    ("limits-roles-not-list", set_limit("granted_roles", "concept_select")),
    ("limits-roles-not-text", set_limit("granted_roles", [1])),
    ("limits-bool", set_limit("calls_per_job", True)),
    ("limits-zero", set_limit("calls_per_job", 0)),
    ("limits-string", set_limit("calls_per_job", "4")),
    ("limits-float", set_limit("calls_per_job", 4.0)),
]


@pytest.mark.parametrize(("name", "change"), STRUCTURAL, ids=[row[0] for row in STRUCTURAL])
def test_a_manifest_that_breaks_a_rule_is_refused_even_when_its_digest_is_pinned(
    name: str, change: Any
) -> None:
    del name
    with pytest.raises(GeminiVlmError):
        parse(mutated(change))


def test_more_jobs_than_the_window_has_calls_is_refused_and_exactly_that_many_is_not() -> None:
    raw = profile(**{"window.max_window_calls": 3})

    parse(document(raw, jobs=3), raw)
    with pytest.raises(GeminiVlmError, match="between one job and the window size"):
        parse(document(raw, jobs=4), raw)


def test_an_unlimited_window_lists_any_number_of_jobs() -> None:
    raw = profile(**{"window.max_window_calls": None})

    assert len(parse(document(raw, jobs=40), raw).jobs) == 40


def test_a_manifest_whose_bytes_changed_after_pinning_is_refused() -> None:
    data = dump(document())
    settings = pinned(profile(), data)

    for changed in (
        data + b" ",
        data.replace(b"\n", b"\r\n"),
        data[:-1],
        data.replace(b"475", b"476"),
    ):
        with pytest.raises(GeminiVlmError, match="pinned digest"):
            parse_gemini_job_manifest(changed, settings)


def test_a_crlf_manifest_pinned_by_its_own_bytes_parses_and_the_lf_pin_does_not_match_it() -> None:
    lf = dump(document())
    crlf = lf.replace(b"\n", b"\r\n")

    assert len(parse(crlf).jobs) == 3
    with pytest.raises(GeminiVlmError, match="pinned digest"):
        parse_gemini_job_manifest(crlf, pinned(profile(), lf))


@pytest.mark.parametrize(
    "data",
    [
        b"",
        b"not json",
        b"[]",
        b'"text"',
        b"null",
        b'{"schema": "r3-gemini-vlm-manifest-v1", "schema": "r3-gemini-vlm-manifest-v1"}',
        b'{"jobs": [NaN]}',
        b'{"jobs": [Infinity]}',
        b"[" * 500 + b"]" * 500,
        b'{"a":' * 500 + b"1" + b"}" * 500,
        "﻿{}".encode(),
    ],
    ids=[
        "empty",
        "text",
        "list",
        "string",
        "null",
        "duplicate-key",
        "nan",
        "infinity",
        "deep-list",
        "deep-object",
        "bom",
    ],
)
def test_bytes_that_are_not_a_plain_json_object_are_refused(data: bytes) -> None:
    with pytest.raises(GeminiVlmError):
        parse_gemini_job_manifest(data, pinned(profile(), data))


def test_a_manifest_over_the_size_bound_is_refused_before_it_is_hashed_or_parsed() -> None:
    data = b" " * (MAX_MANIFEST_BYTES + 1)

    with pytest.raises(GeminiVlmError, match="too large"):
        parse_gemini_job_manifest(data, pinned(profile(), data))


def test_a_duplicate_json_key_in_a_job_is_refused() -> None:
    settings = GeminiVlmSettings.model_validate(profile())
    good = dump(document()).decode()
    data = good.replace('"mode": "generate"', '"mode": "generate", "mode": "edit"', 1).encode()

    with pytest.raises(GeminiVlmError):
        parse_gemini_job_manifest(data, pinned(profile(), data))
    assert settings.window.max_window_calls == 50


# ----------------------------------------------------------------------------- not Claude's list


def test_a_claude_manifest_is_not_a_valid_gemini_manifest() -> None:
    settings = GeminiVlmSettings.model_validate(profile())
    claude = manifest_document(DECISION, registered_jobs(3), settings.arm_limits())

    with pytest.raises(GeminiVlmError, match="wrong shape or decision"):
        parse_gemini_job_manifest(claude, pinned(profile(), claude))


def test_a_gemini_manifest_is_not_a_valid_claude_manifest() -> None:
    settings = GeminiVlmSettings.model_validate(profile())
    limits = settings.arm_limits()
    data = gemini_manifest_document(DECISION, registered_jobs(3), limits)

    with pytest.raises(ValueError, match="wrong shape or decision"):
        parse_job_manifest(
            data,
            rules=ARM_MANIFEST_RULES,
            pinned_sha256=hashlib.sha256(data).hexdigest(),
            decision=DECISION,
            window_calls=50,
            parse_limits=bound_arm_limits,
            expected_limits=limits,
            fail=ValueError,
        )


def test_the_legacy_claude_schema_is_not_honored_for_any_decision() -> None:
    legacy = document()
    legacy["schema"] = ARM_MANIFEST_SCHEMA_V1
    legacy.pop("limits")

    with pytest.raises(GeminiVlmError):
        parse(legacy)


# --- loading from configs/


def configs_root(project_tmp: Path, data: bytes | None) -> ProjectPaths:
    target = project_tmp / "configs/evaluation"
    target.mkdir(parents=True, exist_ok=True)
    if data is not None:
        (target / "gemini-vlm-jobs.json").write_bytes(data)
    return ProjectPaths(project_tmp)


def test_the_loader_reads_the_pinned_file_below_configs(project_tmp: Path) -> None:
    data = dump(document())

    manifest = load_gemini_job_manifest(configs_root(project_tmp, data), pinned(profile(), data))

    assert manifest.jobs == frozenset(registered_jobs(3))


def test_the_loader_refuses_a_missing_file_a_tampered_file_and_a_directory(
    project_tmp: Path,
) -> None:
    data = dump(document())
    settings = pinned(profile(), data)

    with pytest.raises((ProjectPathError, GeminiVlmError, OSError)):
        load_gemini_job_manifest(configs_root(project_tmp, None), settings)
    with pytest.raises(GeminiVlmError, match="pinned digest"):
        load_gemini_job_manifest(configs_root(project_tmp, data + b"\n"), settings)
    (project_tmp / "configs/evaluation/gemini-vlm-jobs.json").unlink()
    (project_tmp / "configs/evaluation/gemini-vlm-jobs.json").mkdir()
    with pytest.raises((ProjectPathError, GeminiVlmError, OSError)):
        load_gemini_job_manifest(ProjectPaths(project_tmp), settings)


def test_the_loader_refuses_a_file_outside_configs(project_tmp: Path) -> None:
    data = dump(document())
    (project_tmp / "runs").mkdir()
    (project_tmp / "runs/jobs.json").write_bytes(data)
    raw = profile()
    settings = pinned(raw, data)
    outside = settings.model_copy(
        update={
            "window": settings.window.model_copy(update={"job_manifest_path": "runs/jobs.json"})
        }
    )

    with pytest.raises((ProjectPathError, GeminiVlmError)):
        load_gemini_job_manifest(ProjectPaths(project_tmp), outside)


# ----------------------------------------------------------------------------- properties

BASE = {
    "window_calls": 50,
    "calls_per_job": 4,
    "calls_per_day": 20,
    "calls_per_key_per_day": 20,
    "ledger_path": LEDGER_PATH,
    "granted_roles": ("concept_select",),
}
CHOICES = {
    "window_calls": [50, 51, None],
    "calls_per_job": [4, 5, None],
    "calls_per_day": [20, 21, None],
    "calls_per_key_per_day": [20, 21, None],
    "ledger_path": [LEDGER_PATH, "runs/gemini-vlm/other.sqlite3"],
    "granted_roles": [("concept_select",), ("concept_select", "verification"), ()],
}


@given(
    table=st.fixed_dictionaries({key: st.sampled_from(values) for key, values in CHOICES.items()}),
)
def test_property_a_manifest_binds_exactly_the_profiles_table(table: dict[str, Any]) -> None:
    limits = ArmLimits(**table)
    data = gemini_manifest_document(DECISION, registered_jobs(1), limits)

    try:
        manifest = parse_gemini_job_manifest(data, pinned(profile(), data))
    except GeminiVlmError:
        assert table != BASE
    else:
        assert table == BASE and manifest.limits == limits


@given(
    schema=st.one_of(
        st.sampled_from(
            [
                GEMINI_MANIFEST_SCHEMA,
                ARM_MANIFEST_SCHEMA,
                ARM_MANIFEST_SCHEMA_V1,
                "r3-gemini-vlm-manifest-v2",
            ]
        ),
        st.text(max_size=40),
    ),
    decision=st.sampled_from([DECISION, "476", "4750", ""]),
)
def test_property_only_geminis_schema_and_the_profiles_decision_open_a_window(
    schema: str, decision: str
) -> None:
    content = document()
    content["schema"] = schema
    content["authorizing_decision"] = decision
    data = dump(content)

    try:
        parse_gemini_job_manifest(data, pinned(profile(), data))
    except GeminiVlmError:
        assert schema != GEMINI_MANIFEST_SCHEMA or decision != DECISION
    else:
        assert schema == GEMINI_MANIFEST_SCHEMA and decision == DECISION


@given(
    modes=st.lists(
        st.sampled_from(["generate", "edit", "verify", "Generate", ""]), min_size=1, max_size=4
    ),
    seeds=st.lists(st.integers(0, 3), min_size=1, max_size=4),
)
def test_property_jobs_are_unique_known_mode_pairs(modes: list[str], seeds: list[int]) -> None:
    pairs = list(zip(modes, [job_digest(seed) for seed in seeds], strict=False))
    settings = GeminiVlmSettings.model_validate(profile())
    content = document()
    content["jobs"] = [{"mode": mode, "original_sha256": digest} for mode, digest in pairs]
    data = dump(content)

    try:
        manifest = parse_gemini_job_manifest(data, pinned(profile(), data))
    except GeminiVlmError:
        assert any(mode not in GEMINI_JOB_MODES for mode, _ in pairs) or len(set(pairs)) != len(
            pairs
        )
    else:
        assert manifest.jobs == frozenset(pairs) and len(pairs) == len(manifest.jobs)
    assert settings.window.max_window_calls == 50
