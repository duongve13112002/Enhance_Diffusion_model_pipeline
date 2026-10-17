"""The pre-registered job manifest of the Haiku arm (decision 412, R3-HAIKU-ARM).

Pre-mortem catalogue ``.tmp/agy-work/haiku-arm-pm/REVIEW.md`` (decision 130), class 2 (job
registration) and the parser classes (duplicate keys, non-finite numbers, size, shape, Unicode).
Pure bytes in, a frozen job set out; no ledger, route or network.
Fail-closed invariant under test: a job is admitted only when the manifest bytes match the digest
the profile pins and list that exact (mode, original-prompt digest) pair once.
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
    ArmJobManifest,
    manifest_document,
    parse_arm_job_manifest,
)
from image_correction.claude_capabilities import ClaudeSetupError
from image_correction.claude_settings import ClaudePrimaryVlmArm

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
    }
    values.update(updates)
    return ClaudePrimaryVlmArm.model_validate(values)


def document(**updates: Any) -> bytes:
    value: dict[str, Any] = {
        "schema": ARM_MANIFEST_SCHEMA,
        "authorizing_decision": "412",
        "jobs": [{"mode": "generate", "original_sha256": DIGEST_A}],
    }
    value.update(updates)
    return json.dumps(value).encode("utf-8")


def parse(data: bytes, **arm: Any) -> ArmJobManifest:
    return parse_arm_job_manifest(data, arm_for(data, **arm))


def test_a_pinned_manifest_admits_exactly_its_jobs() -> None:
    data = manifest_document("412", [("generate", DIGEST_A), ("edit", DIGEST_B)])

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
    forward = manifest_document("412", [("generate", DIGEST_A), ("edit", DIGEST_B)])
    backward = manifest_document("412", [("edit", DIGEST_B), ("generate", DIGEST_A)])

    assert forward == backward and forward.endswith(b"\n")
    assert json.loads(forward)["schema"] == ARM_MANIFEST_SCHEMA


def test_a_changed_byte_breaks_the_pinned_digest() -> None:
    data = document()
    arm = arm_for(data)

    for tampered in (data + b" ", data.replace(b"generate", b"edit  ."), data[:-1]):
        with pytest.raises(ClaudeSetupError, match="pinned digest"):
            parse_arm_job_manifest(tampered, arm)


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
        b'{"schema": "r3-haiku-arm-manifest-v1", "schema": "x"}',
        b'{"schema": "r3-haiku-arm-manifest-v1", "authorizing_decision": "412", "jobs": NaN}',
        b'{"schema": "r3-haiku-arm-manifest-v1", "authorizing_decision": "412", '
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
        {"schema": "r3-haiku-arm-manifest-v2"},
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
    assert len(parse(document(jobs=jobs(3)), max_window_calls=3).jobs) == 3
    with pytest.raises(ClaudeSetupError, match="between one job"):
        parse(document(jobs=jobs(4)), max_window_calls=3)
    assert len(parse(document(jobs=jobs(60))).jobs) == 60
    with pytest.raises(ClaudeSetupError, match="between one job"):
        parse(document(jobs=jobs(61)))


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
            )
        )
    )

    with pytest.raises(ClaudeSetupError, match="declares no job manifest"):
        parse_arm_job_manifest(document(), null_arm)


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
    data = manifest_document("412", sorted(jobs))

    manifest = parse(data)

    assert manifest.jobs == frozenset(jobs)
    assert manifest.admits(mode=probe[0], original_sha256=probe[1]) == (probe in jobs)
