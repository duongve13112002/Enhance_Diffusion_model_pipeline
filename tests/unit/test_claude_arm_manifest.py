"""The pre-registered job manifest of the Haiku arm (decision 412, R3-HAIKU-ARM).

Pre-mortem catalogue ``.tmp/agy-work/haiku-arm-pm/REVIEW.md`` (decision 130), class 2 (job
registration) and the parser classes (duplicate keys, non-finite numbers, size, shape, Unicode).
Pure bytes in, a frozen job set out; no ledger, route or network.
Fail-closed invariant under test: a job is admitted only when the manifest bytes match the digest
the profile pins and list that exact (mode, original-prompt digest) pair once. Schema v2
(decisions 315, 457) also binds the profile's call limits: a manifest that names other limits than
the profile (a raised or removed one) is refused, and an explicit ``null`` is a written limit.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction.claude_arm_manifest import (
    ARM_JOB_MODES,
    ARM_MANIFEST_SCHEMA,
    ARM_MANIFEST_SCHEMA_V1,
    ArmJobManifest,
    manifest_document,
    parse_arm_job_manifest,
)
from image_correction.claude_capabilities import ClaudeSetupError
from image_correction.claude_settings import LEGACY_ARM_GRANTS, ArmLimits, ClaudePrimaryVlmArm

DIGEST_A = hashlib.sha256(b"a").hexdigest()
DIGEST_B = hashlib.sha256(b"b").hexdigest()


def arm_for(data: bytes, **updates: Any) -> ClaudePrimaryVlmArm:
    values: dict[str, Any] = {
        "authorizing_decision": "412",
        "arm_id": "haiku-test-arm",
        "max_window_calls": 60,
        "repair_attempts": 1,
        "job_manifest_path": "./configs/evaluation/jobs.json",
        "job_manifest_sha256": hashlib.sha256(data).hexdigest(),
        "granted_roles": ["merged_vlm_primary", "verification_primary"],
    }
    values.update(updates)
    return ClaudePrimaryVlmArm.model_validate(values)


def limits_for(window_calls: int | None = 60, **updates: Any) -> ArmLimits:
    values: dict[str, Any] = {
        "window_calls": window_calls,
        "calls_per_job": 4,
        "calls_per_day": 80,
        "calls_per_key_per_day": 100,
        "ledger_path": "runs/claude-provider/call-ledger.sqlite3",
        "granted_roles": ("merged_vlm_primary", "verification_primary"),
    }
    values.update(updates)
    return ArmLimits(**values)


def document(window_calls: int | None = 60, **updates: Any) -> bytes:
    value: dict[str, Any] = {
        "schema": ARM_MANIFEST_SCHEMA,
        "authorizing_decision": "412",
        "limits": limits_for(window_calls).as_record(),
        "jobs": [{"mode": "generate", "original_sha256": DIGEST_A}],
    }
    value.update(updates)
    return json.dumps(value).encode("utf-8")


def legacy_document(**updates: Any) -> bytes:
    value: dict[str, Any] = {
        "schema": ARM_MANIFEST_SCHEMA_V1,
        "authorizing_decision": "412",
        "jobs": [{"mode": "generate", "original_sha256": DIGEST_A}],
    }
    value.update(updates)
    return json.dumps(value).encode("utf-8")


def parse(data: bytes, limits: ArmLimits | None = None, **arm: Any) -> ArmJobManifest:
    configured = arm_for(data, **arm)
    return parse_arm_job_manifest(
        data, configured, limits or limits_for(configured.max_window_calls)
    )


def test_a_pinned_manifest_admits_exactly_its_jobs() -> None:
    data = manifest_document("412", [("generate", DIGEST_A), ("edit", DIGEST_B)], limits_for())

    manifest = parse(data)

    assert manifest.authorizing_decision == "412"
    assert manifest.sha256 == hashlib.sha256(data).hexdigest()
    assert manifest.admits(mode="generate", original_sha256=DIGEST_A)
    assert manifest.admits(mode="edit", original_sha256=DIGEST_B)
    # A job is its mode and its prompt digest together.
    assert not manifest.admits(mode="edit", original_sha256=DIGEST_A)
    assert not manifest.admits(mode="generate", original_sha256=DIGEST_B)
    assert not manifest.admits(mode="generation", original_sha256=DIGEST_A)
    assert not manifest.admits(mode="generate", original_sha256=DIGEST_A.upper())


def test_the_registration_document_is_canonical_and_order_independent() -> None:
    forward = manifest_document("412", [("generate", DIGEST_A), ("edit", DIGEST_B)], limits_for())
    backward = manifest_document("412", [("edit", DIGEST_B), ("generate", DIGEST_A)], limits_for())

    assert forward == backward and forward.endswith(b"\n")
    assert json.loads(forward)["schema"] == ARM_MANIFEST_SCHEMA


def test_a_changed_byte_breaks_the_pinned_digest() -> None:
    data = document()
    arm = arm_for(data)

    for tampered in (data + b" ", data.replace(b"generate", b"edit  ."), data[:-1]):
        with pytest.raises(ClaudeSetupError, match="pinned digest"):
            parse_arm_job_manifest(tampered, arm, limits_for())


def test_an_oversized_file_is_refused_before_it_is_parsed() -> None:
    data = document(jobs=[{"mode": "edit", "original_sha256": DIGEST_A}]) + b" " * 1_048_577

    with pytest.raises(ClaudeSetupError, match="too large"):
        parse(data)


@pytest.mark.parametrize(
    "data",
    [
        b"",
        b"not json",
        b"[]",
        b"null",
        b'{"schema": "r3-haiku-arm-manifest-v2", "schema": "x"}',
        b'{"schema": "r3-haiku-arm-manifest-v2", "authorizing_decision": "412", "jobs": NaN}',
        b'{"schema": "r3-haiku-arm-manifest-v2", "authorizing_decision": "412", '
        b'"jobs": [-Infinity]}',
        b"\xef\xbb\xbf{}",
        b"\xff\xfe",
        b"[" * 5000,
    ],
)
def test_a_malformed_file_is_refused(data: bytes) -> None:
    with pytest.raises(ClaudeSetupError):
        parse(data)


def test_duplicate_keys_are_refused_even_inside_a_job() -> None:
    data = (
        b'{"schema": "r3-haiku-arm-manifest-v1", "authorizing_decision": "412", "jobs": ['
        b'{"mode": "generate", "mode": "edit", "original_sha256": "' + DIGEST_A.encode() + b'"}]}'
    )

    with pytest.raises(ClaudeSetupError, match="not valid JSON"):
        parse(data)


@pytest.mark.parametrize(
    "updates",
    [
        {"schema": "r3-haiku-arm-manifest-v3"},
        {"schema": None},
        {"authorizing_decision": "413"},
        {"authorizing_decision": 412},
        {"authorizing_decision": "0412"},
        {"jobs": {}},
        {"jobs": None},
        {"surplus": 1},
    ],
)
def test_the_document_shape_and_decision_are_exact(updates: dict[str, Any]) -> None:
    with pytest.raises(ClaudeSetupError):
        parse(document(**updates))


def test_a_missing_key_is_refused() -> None:
    value = json.loads(document())
    del value["jobs"]

    with pytest.raises(ClaudeSetupError, match="wrong shape"):
        parse(json.dumps(value).encode())


@pytest.mark.parametrize(
    "job",
    [
        {"mode": "generation", "original_sha256": DIGEST_A},
        {"mode": "GENERATE", "original_sha256": DIGEST_A},
        {"mode": "", "original_sha256": DIGEST_A},
        {"mode": None, "original_sha256": DIGEST_A},
        {"mode": "generate", "original_sha256": DIGEST_A.upper()},
        {"mode": "generate", "original_sha256": DIGEST_A[:-1]},
        {"mode": "generate", "original_sha256": DIGEST_A + "0"},
        {"mode": "generate", "original_sha256": "g" * 64},
        {"mode": "generate", "original_sha256": chr(0x660) * 64},
        {"mode": "generate", "original_sha256": 7},
        {"mode": "generate"},
        {"original_sha256": DIGEST_A},
        {"mode": "generate", "original_sha256": DIGEST_A, "surplus": 1},
        "generate",
        None,
        [],
    ],
)
def test_an_invalid_job_is_refused(job: Any) -> None:
    with pytest.raises(ClaudeSetupError, match="invalid job"):
        parse(document(jobs=[job]))


def test_a_repeated_job_is_refused() -> None:
    job = {"mode": "edit", "original_sha256": DIGEST_A}

    with pytest.raises(ClaudeSetupError, match="repeats a job"):
        parse(document(jobs=[job, dict(job)]))
    # The same prompt in the other mode is a different job.
    other = {"mode": "generate", "original_sha256": DIGEST_A}
    assert len(parse(document(jobs=[job, other])).jobs) == 2


def test_the_job_count_runs_from_one_to_the_window_size() -> None:
    def jobs(count: int) -> list[dict[str, str]]:
        return [
            {"mode": "generate", "original_sha256": hashlib.sha256(bytes([i])).hexdigest()}
            for i in range(count)
        ]

    with pytest.raises(ClaudeSetupError, match="between one job"):
        parse(document(jobs=[]))
    assert len(parse(document(window_calls=3, jobs=jobs(3)), max_window_calls=3).jobs) == 3
    with pytest.raises(ClaudeSetupError, match="between one job"):
        parse(document(window_calls=3, jobs=jobs(4)), max_window_calls=3)
    assert len(parse(document(jobs=jobs(60))).jobs) == 60
    with pytest.raises(ClaudeSetupError, match="between one job"):
        parse(document(jobs=jobs(61)))


def test_a_window_without_a_limit_holds_any_number_of_jobs() -> None:
    jobs = [
        {"mode": "generate", "original_sha256": hashlib.sha256(bytes([i])).hexdigest()}
        for i in range(61)
    ]

    manifest = parse(document(window_calls=None, jobs=jobs), max_window_calls=None)

    assert len(manifest.jobs) == 61 and manifest.limits == limits_for(None)
    with pytest.raises(ClaudeSetupError, match="between one job"):
        parse(document(window_calls=None, jobs=[]), max_window_calls=None)


def test_a_profile_without_an_arm_declares_no_manifest() -> None:
    null_arm = ClaudePrimaryVlmArm.model_validate(
        dict.fromkeys(
            (
                "authorizing_decision",
                "arm_id",
                "max_window_calls",
                "repair_attempts",
                "job_manifest_path",
                "job_manifest_sha256",
                "granted_roles",
            )
        )
    )

    with pytest.raises(ClaudeSetupError, match="declares no job manifest"):
        parse_arm_job_manifest(document(), null_arm, limits_for())


def test_a_window_limit_that_differs_from_the_profile_declares_no_manifest() -> None:
    data = document()

    with pytest.raises(ClaudeSetupError, match="declares no job manifest"):
        parse_arm_job_manifest(data, arm_for(data), limits_for(61))


def test_the_modes_are_the_merged_step_modes() -> None:
    assert ARM_JOB_MODES == ("generate", "edit")


@given(
    jobs=st.sets(
        st.tuples(
            st.sampled_from(ARM_JOB_MODES),
            st.binary(min_size=1, max_size=8).map(lambda raw: hashlib.sha256(raw).hexdigest()),
        ),
        min_size=1,
        max_size=60,
    ),
    probe=st.tuples(
        st.sampled_from([*ARM_JOB_MODES, "generation", ""]),
        st.binary(min_size=1, max_size=8).map(lambda raw: hashlib.sha256(raw).hexdigest()),
    ),
)
def test_property_a_job_is_admitted_exactly_when_it_was_registered(
    jobs: set[tuple[str, str]], probe: tuple[str, str]
) -> None:
    data = manifest_document("412", sorted(jobs), limits_for())

    manifest = parse(data)

    assert manifest.jobs == frozenset(jobs)
    assert manifest.admits(mode=probe[0], original_sha256=probe[1]) == (probe in jobs)


# ------------------------------------------------------------------ bound call limits (v2)


def test_a_v2_manifest_binds_the_profiles_limits_and_a_v1_manifest_does_not() -> None:
    bound = parse(document())
    legacy = parse(legacy_document())

    assert bound.limits == limits_for() and bound.limits_bound
    assert legacy.limits is None and not legacy.limits_bound
    assert legacy.admits(mode="generate", original_sha256=DIGEST_A)


@pytest.mark.parametrize("decision", sorted(LEGACY_ARM_GRANTS))
def test_a_v1_manifest_still_loads_for_each_of_the_four_legacy_decisions(decision: str) -> None:
    data = legacy_document(authorizing_decision=decision)

    manifest = parse(data, authorizing_decision=decision, granted_roles=None)

    assert manifest.authorizing_decision == decision
    assert manifest.limits is None and not manifest.limits_bound


@pytest.mark.parametrize("decision", ["413", "470", "4120", "1", "999999"])
def test_a_v1_manifest_is_refused_for_every_other_decision(decision: str) -> None:
    # Fix round 2, item 1: v1 binds no limit table, ledger file or grants, so a new window needs v2.
    data = legacy_document(authorizing_decision=decision)

    with pytest.raises(ClaudeSetupError, match="wrong shape or decision"):
        parse(data, authorizing_decision=decision)


def test_a_new_window_in_another_ledger_directory_cannot_pin_a_v1_manifest() -> None:
    # The reviewer's OTHER-DIR probe: decision 470 with a ledger in another directory parsed as a
    # v1 manifest with ``limits_bound=False``. v1 is refused; a v2 manifest binds the ledger file.
    other = limits_for(ledger_path="runs/other-dir/call-ledger.sqlite3")
    roles = list(other.granted_roles)

    with pytest.raises(ClaudeSetupError, match="wrong shape or decision"):
        parse(
            legacy_document(authorizing_decision="470"),
            other,
            authorizing_decision="470",
            granted_roles=roles,
        )
    bound = manifest_document("470", [("generate", DIGEST_A)], limits_for())
    with pytest.raises(ClaudeSetupError, match="other call limits"):
        parse(bound, other, authorizing_decision="470", granted_roles=roles)
    assert parse(
        manifest_document("470", [("generate", DIGEST_A)], other),
        other,
        authorizing_decision="470",
        granted_roles=roles,
    ).limits_bound


@pytest.mark.parametrize(
    "changed",
    [
        {"window_calls": 61},
        {"window_calls": None},
        {"calls_per_job": 5},
        {"calls_per_job": None},
        {"calls_per_day": 81},
        {"calls_per_day": None},
        {"calls_per_key_per_day": 101},
        {"calls_per_key_per_day": None},
    ],
)
def test_a_manifest_that_binds_other_limits_than_the_profile_is_refused(
    changed: dict[str, int | None],
) -> None:
    # A raised or removed limit needs a new manifest: the profile alone cannot authorize it.
    table = limits_for().as_record() | changed
    data = document(limits=table)

    with pytest.raises(ClaudeSetupError, match="other call limits"):
        parse(data)


@pytest.mark.parametrize(
    "table",
    [
        None,
        [],
        {},
        {"window_calls": 60},
        {**limits_for().as_record(), "surplus": 1},
        {**limits_for().as_record(), "window_calls": 0},
        {**limits_for().as_record(), "window_calls": -1},
        {**limits_for().as_record(), "window_calls": True},
        {**limits_for().as_record(), "window_calls": 60.0},
        {**limits_for().as_record(), "window_calls": "unlimited"},
        {**limits_for().as_record(), "calls_per_day": "none"},
    ],
)
def test_a_malformed_limit_table_is_refused(table: Any) -> None:
    with pytest.raises(ClaudeSetupError, match="invalid limit table"):
        parse(document(limits=table))


def test_a_v2_manifest_without_its_limit_table_and_a_v1_with_one_are_refused() -> None:
    value = json.loads(document())
    del value["limits"]

    with pytest.raises(ClaudeSetupError, match="wrong shape"):
        parse(json.dumps(value).encode())
    with pytest.raises(ClaudeSetupError, match="wrong shape"):
        parse(legacy_document(limits=limits_for().as_record()))


def test_the_registration_document_writes_an_explicit_null_for_an_unlimited_limit() -> None:
    table = limits_for(None, calls_per_job=None)
    data = manifest_document("412", [("generate", DIGEST_A)], table)

    assert json.loads(data)["limits"] == {
        "window_calls": None,
        "calls_per_job": None,
        "calls_per_day": 80,
        "calls_per_key_per_day": 100,
        "ledger_path": "runs/claude-provider/call-ledger.sqlite3",
        "granted_roles": ["merged_vlm_primary", "verification_primary"],
    }
    assert parse(data, table, max_window_calls=None).limits == table


@given(
    window=st.one_of(st.none(), st.integers(1, 10_000)),
    job=st.one_of(st.none(), st.integers(1, 10_000)),
    day=st.one_of(st.none(), st.integers(1, 10_000)),
    key=st.one_of(st.none(), st.integers(1, 10_000)),
    other=st.one_of(st.none(), st.integers(1, 10_000)),
)
def test_property_the_bound_table_equals_the_profile_table_exactly(
    window: int | None, job: int | None, day: int | None, key: int | None, other: int | None
) -> None:
    table = limits_for(window, calls_per_job=job, calls_per_day=day, calls_per_key_per_day=key)
    data = manifest_document("412", [("generate", DIGEST_A)], table)

    assert parse(data, table, max_window_calls=window).limits == table
    changed = limits_for(window, calls_per_job=job, calls_per_day=day, calls_per_key_per_day=other)
    if changed != table:
        with pytest.raises(ClaudeSetupError, match="other call limits"):
            parse(data, changed, max_window_calls=window)


@pytest.mark.parametrize(
    "changed",
    [
        {"ledger_path": "runs/claude-provider/other-ledger.sqlite3"},
        {"granted_roles": ("concept_select_primary", "merged_vlm_primary")},
        {"granted_roles": ("merged_vlm_primary",)},
    ],
    ids=["ledger-path", "widened-roles", "narrowed-roles"],
)
def test_a_manifest_binds_the_ledger_file_and_the_role_grants(changed: dict[str, Any]) -> None:
    # Item 1 and 4 of the fix round: naming another ledger file (a fresh window) or widening the
    # grants needs a new manifest, never a profile edit alone.
    data = manifest_document("412", [("generate", DIGEST_A)], limits_for())

    assert parse(data, limits_for()).limits == limits_for()
    with pytest.raises(ClaudeSetupError, match="other call limits"):
        parse(data, limits_for(**changed))


@pytest.mark.parametrize(
    "bad",
    [
        {"ledger_path": "./runs/x.sqlite3"},
        {"ledger_path": "runs//x.sqlite3"},
        {"ledger_path": 7},
        {"granted_roles": ["verification_primary", "merged_vlm_primary"]},
        {"granted_roles": ["merged_vlm_primary", "merged_vlm_primary"]},
        {"granted_roles": "merged_vlm_primary"},
        {"granted_roles": [7]},
    ],
    ids=repr,
)
def test_a_v2_table_with_a_malformed_path_or_role_list_is_refused(bad: dict[str, Any]) -> None:
    record = limits_for().as_record() | bad

    with pytest.raises(ClaudeSetupError, match="invalid limit table"):
        parse(document(limits=record))
