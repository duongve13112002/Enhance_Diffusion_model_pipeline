"""T-VLM-GAPS-1A part A (decision 555): the count counters on Gemini, pre-mortem layer A.

Fail-closed allowlist invariant under test: a Gemini count reading exists only when the profile
names the route (or the SOURCE counter) ``gemini`` spelled exactly, lists the ``count`` stage in
the same window, keeps the cloud policy, a correction profile and ``gemini`` in
``verification.attesting_providers``, and the job's call is admitted by the pinned job manifest
under the stage, job and window caps. Every other outcome is a closed record status, never a
number: no repair, no retry, no fallback to another provider, and a refusal stops every later
target. CPU only: the SDK client is a labelled double, the ledger is a real file below the
project-local temp root and the key is an owned dummy (no network, no real key, no paid call).
"""

from __future__ import annotations

import asyncio
import hashlib
import io
import itertools
import sqlite3
import subprocess
import sys
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from PIL import Image
from pydantic import ValidationError

from image_correction import count_route_reading
from image_correction import count_source_counter as source_counters
from image_correction.config import CountVerificationSettings
from image_correction.count_route_reading import (
    COUNT_ROUTE_CALL_FAILED,
    COUNT_ROUTE_CLOUD_FORBIDDEN,
    COUNT_ROUTE_GEMINI_BUDGET_REFUSED,
    COUNT_ROUTE_REASONS,
    COUNT_ROUTE_ROW_UNMEASURED,
    GeminiCountRouteReader,
)
from image_correction.count_source import SourceCounterIdentity
from image_correction.count_source_counter import (
    GeminiSourceCounter,
    SourceImage,
    run_counter_sources,
)
from image_correction.gemini_count_route import (
    GEMINI_COUNT_SOURCE_CALL_PREFIX,
    GeminiCountBudgetRefusedError,
    GeminiCountSetupRefusedError,
    gemini_source_refusal,
)
from image_correction.gemini_vlm_ledger import GeminiVlmCallLedger
from image_correction.gemini_vlm_provider import GeminiVlmProvider
from image_correction.gemini_vlm_settings import GEMINI_COUNT_STAGE
from image_correction.secrets import SecretLoader
from image_correction.vlm_providers import ProviderSetupError
from tests.support.counter_handoff import (
    HandoffClock,
    delay_handoff,
    pause_at,
    pause_between_handoff_samples,
)
from tests.support.network_guard import no_network  # noqa: F401
from tests.unit import gemini_vlm_fixtures as fx
from tests.unit.test_count_routes import block
from tests.unit.test_gemini_edit_profiles import edit_raw, load, refused, with_path
from tests.unit.test_gemini_vlm_provider import (
    DUMMY_KEY,
    IMAGES,
    FakeClient,
    png,
    response,
    write_key,
)
from tests.unit.test_rotated_picture_checks import displayed_size, unturnable
from tests.unit.test_vlm_gaps_1a_ledger_modes import ModeRig

pytestmark = pytest.mark.usefixtures("no_network")

GEMINI = {"timeout_seconds": 60.0, "max_calls_per_job": 2}
FAR = 1e12  # test-only deadline far in the future (monotonic seconds)
TARGETS = (("q1", "mugs"), ("q2", "red apples"), ("q3", "cats"))
IDENTITY = SourceCounterIdentity("gemini", "4" * 64)


# --- the profile (A1, A2, A4, A5) ---------------------------------------------------------------


def count_raw(*, source: bool = False, **gemini: Any) -> dict[str, Any]:
    """The edit-overlay profile with the ``count`` stage granted and a Gemini counter."""

    raw = edit_raw()
    window = raw["gemini_vlm"]
    window["stages"] = [*window["stages"], GEMINI_COUNT_STAGE]
    window["stage_limits"] = {**window["stage_limits"], GEMINI_COUNT_STAGE: 50}
    window["max_calls_per_job"] = 6
    if source:
        raw["vlm_role_backends"]["count_source"] = "gemini_vlm"
        raw["count_verification"] = block(
            relative_count={"method": "cross_check", "source_counter": "gemini"},
            gemini=GEMINI | gemini,
            sam=None,
        )
    else:
        raw["count_verification"] = block(
            route="gemini",
            gemini=GEMINI | gemini,
            relative_count={"method": "unverified"},
            sam=None,
        )
    return raw


def test_a_gemini_route_and_a_gemini_source_counter_load_from_the_profile() -> None:
    route = load(count_raw()).count_verification
    assert route is not None and route.route == "gemini" and route.gemini is not None
    assert (route.gemini.timeout_seconds, route.gemini.max_calls_per_job) == (60.0, 2)
    assert route.counters() == ("gemini",)
    source = load(count_raw(source=True)).count_verification
    assert source is not None and source.route == "vlm"
    assert source.source_counter() == "gemini"


@pytest.mark.parametrize(
    ("path", "value"),
    [
        ("count_verification.gemini.timeout_seconds", 17.5),
        ("count_verification.gemini.max_calls_per_job", 5),
        ("count_verification.gemini.max_calls_per_job", 1),
        ("gemini_vlm.stage_limits", {"edit_planner": 7, "edit_verifier": 9, "count": 3}),
    ],
)
def test_a_non_default_count_value_is_taken_from_the_profile(path: str, value: Any) -> None:
    settings = load(with_path(count_raw(), path, value))
    node: Any = settings
    for part in path.split("."):
        node = getattr(node, part)
    assert node == value or (isinstance(value, dict) and dict(node) == value)


def test_an_explicit_null_count_cap_is_parsed_as_no_cap_by_the_block_itself() -> None:
    # The block alone takes ``null`` (no per-stage cap); the profile then refuses it beside a
    # finite window cap (row "unlimited-count-cap-beside-a-finite-window-cap" below).
    parsed = CountVerificationSettings.model_validate(
        block(
            route="gemini",
            gemini=GEMINI | {"max_calls_per_job": None},
            relative_count={"method": "unverified"},
            sam=None,
        )
    )
    assert parsed.gemini is not None and parsed.gemini.max_calls_per_job is None


# Spellings of the route that must never be read as ``gemini`` (A1).
SPELLINGS = (
    "Gemini",
    "GEMINI",
    " gemini",
    "gemini ",
    "gemini\n",
    "gemini​",
    "ｇｅｍｉｎｉ",  # noqa: RUF001
    "gemin1",
    "gemini-count",
    "",
    None,
    1,
    ("gemini",),
)


@pytest.mark.parametrize("spelling", SPELLINGS, ids=repr)
def test_only_the_exact_gemini_spelling_names_the_route(spelling: object) -> None:
    document = block(
        route=spelling,
        gemini=GEMINI,
        relative_count={"method": "unverified"},
        sam=None,
    )
    with pytest.raises(ValidationError):
        CountVerificationSettings.model_validate(document)


@pytest.mark.parametrize("spelling", [s for s in SPELLINGS if s is not None], ids=repr)
def test_only_the_exact_gemini_spelling_names_the_source_counter(spelling: object) -> None:
    document = block(
        gemini=GEMINI,
        relative_count={"method": "cross_check", "source_counter": spelling},
        sam=None,
    )
    with pytest.raises(ValidationError):
        CountVerificationSettings.model_validate(document)


def test_gemini_is_not_an_agreement_member_in_this_slice() -> None:
    document = block(
        route="agreement",
        agreement={"members": ["vlm", "gemini"]},
        gemini=GEMINI,
        relative_count={"method": "unverified"},
        sam=None,
    )
    with pytest.raises(ValidationError, match="members"):
        CountVerificationSettings.model_validate(document)


@pytest.mark.parametrize(
    ("document", "message"),
    [
        (block(route="gemini", relative_count={"method": "unverified"}, sam=None),
         "gemini block belongs exactly"),
        (block(gemini=GEMINI), "gemini block belongs exactly"),
        (block(route="gemini", gemini=GEMINI | {"extra": 1},
               relative_count={"method": "unverified"}, sam=None), "Extra inputs"),
        (block(route="gemini", gemini={"max_calls_per_job": 1},
               relative_count={"method": "unverified"}, sam=None), "timeout_seconds"),
        (block(route="gemini", gemini={"timeout_seconds": 60.0},
               relative_count={"method": "unverified"}, sam=None), "max_calls_per_job"),
        *[
            (block(route="gemini", gemini=GEMINI | {"timeout_seconds": bad},
                   relative_count={"method": "unverified"}, sam=None), "timeout_seconds")
            for bad in (0.0, -1.0, float("nan"), float("inf"), True, "60")
        ],
        *[
            (block(route="gemini", gemini=GEMINI | {"max_calls_per_job": bad},
                   relative_count={"method": "unverified"}, sam=None), "max_calls_per_job")
            for bad in (0, -1, True, 1.5, "1")
        ],
    ],
)  # fmt: skip
def test_the_gemini_block_refuses_every_inconsistent_choice(
    document: dict[str, Any], message: str
) -> None:
    with pytest.raises(ValidationError, match=message):
        CountVerificationSettings.model_validate(document)


def _drop_count_stage(raw: dict[str, Any]) -> dict[str, Any]:
    window = raw["gemini_vlm"]
    window["stages"] = [stage for stage in window["stages"] if stage != GEMINI_COUNT_STAGE]
    del window["stage_limits"][GEMINI_COUNT_STAGE]
    return raw


def _no_gemini_counter(raw: dict[str, Any]) -> dict[str, Any]:
    # No Gemini counter and no SAM source counter (a SAM counter would need a concept provider
    # that matches this profile's Gemini verifier, G2j): only the stage grant is under test.
    raw["count_verification"] = block(relative_count={"method": "unverified"}, sam=None)
    return raw


def _set(path: str, value: Any) -> Any:
    return lambda raw: with_path(raw, path, value)


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (_drop_count_stage, "lists count exactly when"),
        (_no_gemini_counter, "lists count exactly when"),
        (_set("gemini_vlm.images.max_images_per_call", 1), "max_images_per_call|room for"),
        (_set("verification.attesting_providers", ["local"]), "attesting_providers"),
        (_set("verification.attesting_providers", ["local", "claude"]), "attesting_providers"),
        (_set("policy.allow_cloud", False), "allow_cloud"),
        (_set("gemini_vlm.max_calls_per_job", 1), "max_calls_per_job"),
        (_set("count_verification.gemini.max_calls_per_job", None), "cannot hold one count call"),
        (_set("count_verification.gemini.max_calls_per_job", 7), "cannot hold one count call"),
        (_set("gemini_vlm.stage_limits", {"edit_planner": 7, "edit_verifier": 9, "count": 0}),
         "stage_limits"),
    ],
    ids=[
        "stage-not-granted",
        "stage-granted-but-unused",
        "no-room-for-two-images",
        "gemini-not-attesting",
        "only-claude-attesting-beside-local",
        "cloud-policy-off",
        "window-job-cap-below-the-count-cap",
        "unlimited-count-cap-beside-a-finite-window-cap",
        "count-cap-above-the-window-cap",
        "stage-limit-of-zero",
    ],
)  # fmt: skip
def test_the_cross_validators_refuse_each_inconsistent_profile(mutate: Any, message: str) -> None:
    refused(mutate(count_raw()), message)


def test_the_count_stage_without_a_correction_profile_is_refused() -> None:
    raw = count_raw()
    del raw["correction"]

    with pytest.raises(ValidationError):
        load(raw)


def test_a_gemini_counter_never_attests_without_a_bound_report_it_cannot_have() -> None:
    # No Gemini qualification report exists in 1A, so ``attest`` cannot name a bound report that
    # qualifies route gemini; the profile loads only as ``qualify_only`` (PM decision, 555).
    settings = load(count_raw())
    assert settings.count_verification is not None
    assert settings.count_verification.use == "qualify_only"


# --- the SOURCE counter against a real ledger and a labelled SDK double (A8, A11-A14) ----------


def count_rig(root: Path, *, per_job: int = 4) -> ModeRig:
    """One window granting only ``count``, one registered edit job (index 0), images allowed."""

    raw = fx.with_changes(
        {
            "stages": [GEMINI_COUNT_STAGE],
            "stage_limits": {GEMINI_COUNT_STAGE: 20},
            "send_images": True,
            "images": IMAGES,
            "max_calls_per_job": per_job,
        }
    )
    settings, data = fx.bound(raw, [("edit", fx.job_digest(0))])
    from image_correction.gemini_vlm_manifest import parse_gemini_job_manifest
    from image_correction.paths import ProjectPaths

    manifest = parse_gemini_job_manifest(data, settings)
    root.mkdir(parents=True, exist_ok=True)
    write_key(root, DUMMY_KEY + "\n")
    paths = ProjectPaths(root)
    ledger = GeminiVlmCallLedger(paths, settings, manifest, clock=fx.Clock())
    return ModeRig(root, settings, manifest, ledger, paths)


def counter_for(
    rig: ModeRig, behaviours: list[Any], *, cap: int | None = 4
) -> tuple[GeminiSourceCounter, list[FakeClient]]:
    """A source counter whose SDK double answers ``behaviours`` in order (last one repeats)."""

    clients: list[FakeClient] = []
    queue = list(behaviours)

    def factory(**_kwargs: Any) -> FakeClient:
        behaviour = queue.pop(0) if len(queue) > 1 else queue[0]
        client = FakeClient(behaviour)
        clients.append(client)
        return client

    provider = GeminiVlmProvider(
        settings=rig.settings,
        manifest=rig.manifest,
        ledger=rig.ledger,
        secret_loader=SecretLoader(rig.paths),
        stage=GEMINI_COUNT_STAGE,
        call_prefix=GEMINI_COUNT_SOURCE_CALL_PREFIX,
        model_id=rig.settings.model,
        client_factory=factory,
    )
    counter = GeminiSourceCounter(IDENTITY, provider, max_calls_per_job=cap, timeout_seconds=30.0)
    return counter, clients


def source_image(root: Path) -> SourceImage:
    data = png()
    path = root / "source.png"
    path.write_bytes(data)
    digest = hashlib.sha256(data).hexdigest()
    return SourceImage("source-image", digest, "image/png", 256, 256, path, data)


def run(
    counter: GeminiSourceCounter,
    root: Path,
    *,
    targets: tuple[tuple[str, str], ...] = TARGETS[:1],
    allow_cloud: bool = True,
    digest: str | None = None,
) -> Any:
    return counter.count(
        targets,
        job_id="job-e",
        source=source_image(root),
        allow_cloud=allow_cloud,
        deadline_monotonic=FAR,
        original_prompt_sha256=fx.job_digest(0) if digest is None else digest,
    )


def statuses(records: Any) -> list[str]:
    return [record.status for record in records]


def test_one_counted_reply_is_a_counted_record_bound_to_its_response(project_tmp: Path) -> None:
    rig = count_rig(project_tmp)
    counter, clients = counter_for(rig, [response('{"count": 3}')])

    (record,) = run(counter, project_tmp)

    assert (record.status, record.count) == ("counted", 3)
    assert record.counter == "gemini" and record.counter_response_sha256 is not None
    assert rig.rows() == [("job-e", "edit", GEMINI_COUNT_STAGE)]
    assert len(clients) == 1


def recount(counter: GeminiSourceCounter, root: Path, prior: tuple[Any, ...]) -> Any:
    (record,) = run_counter_sources(
        counter,
        targets=TARGETS[:1],
        job_id="job-e",
        source=rotated_source(root),
        allow_cloud=True,
        deadline_monotonic=FAR,
        prior=prior,
        original_prompt_sha256=fx.job_digest(0),
    )
    return record


def rotated_source(root: Path) -> SourceImage:
    exif = Image.Exif()
    exif[274] = 6
    with Image.new("RGB", (64, 48), "white") as picture, io.BytesIO() as output:
        picture.save(output, format="PNG", exif=exif)
        data = output.getvalue()
    path = root / "rotated.png"
    path.write_bytes(data)
    digest = hashlib.sha256(data).hexdigest()
    return SourceImage("source-image", digest, "image/png", 48, 64, path, data)


def test_a_count_keeps_both_hashes_of_a_rotated_source_and_its_row_proves_them(
    project_tmp: Path,
) -> None:
    rig = count_rig(project_tmp)
    counter, clients = counter_for(rig, [response('{"count": 3}'), response('{"count": 5}')])
    record = recount(counter, project_tmp, ())
    (call,) = clients[0].models.calls
    (sent,) = [part.inline_data.data for part in call["contents"].parts if part.inline_data]
    source = rotated_source(project_tmp)
    picture = record.counter_picture
    assert picture is not None and sent != source.data
    assert picture.original_sha256 == source.sha256
    assert picture.transfer_sha256 == hashlib.sha256(sent).hexdigest()

    # The same record is reused without a call: its ledger row shows the same picture.
    again = recount(counter, project_tmp, (record,))
    assert (again.reused, again.count, len(clients)) == (True, 3, 1)

    # A replaced sent hash is well formed, but no row of this job holds it: it is asked again.
    forged = picture.model_copy(update={"transfer_sha256": "0" * 64})
    asked = recount(counter, project_tmp, (record.model_copy(update={"counter_picture": forged}),))
    assert (asked.reused, asked.count, len(clients)) == (False, 5, 2)


@pytest.mark.parametrize("state", ["record", "row"])
def test_a_count_of_the_older_form_is_asked_again(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, state: str
) -> None:
    rig = count_rig(project_tmp)
    counter, clients = counter_for(rig, [response('{"count": 3}'), response('{"count": 5}')])
    if state == "row":
        # Labelled: a row settled before the picture digest existed.
        settle = type(rig.ledger).settle

        def older(ledger: Any, held: Any, outcome: Any, receipt: Any = None) -> None:
            kept = {k: v for k, v in (receipt or {}).items() if k != "image_transfers_sha256"}
            settle(ledger, held, outcome, kept)

        monkeypatch.setattr(type(rig.ledger), "settle", older)
    record = recount(counter, project_tmp, ())
    if state == "record":
        record = record.model_copy(update={"counter_picture": None})
    asked = recount(counter, project_tmp, (record,))
    assert (asked.reused, asked.count, len(clients)) == (False, 5, 2)


@pytest.mark.parametrize("shown", [(), ({"original_sha256": "9" * 64},)])
def test_an_answer_whose_transport_does_not_prove_its_source_is_failed(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, shown: tuple[Any, ...]
) -> None:
    rig = count_rig(project_tmp)
    counter, _ = counter_for(rig, [response('{"count": 3}')])
    complete = GeminiVlmProvider.complete

    async def unproven(provider: Any, *args: Any, seen: Any, **kwargs: Any) -> Any:
        reply = await complete(provider, *args, seen=seen, **kwargs)
        seen.image_transfers = shown
        return reply

    monkeypatch.setattr(GeminiVlmProvider, "complete", unproven)
    record = recount(counter, project_tmp, ())
    assert (record.status, record.count, record.counter_picture) == ("counter_failed", None, None)


@pytest.mark.parametrize("kind", ["broken-pixels", "truncated-jpeg", "conflicting-exif"])
def test_a_source_that_cannot_be_turned_is_refused_before_key_client_and_row(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    rig = count_rig(project_tmp)
    counter, clients = counter_for(rig, [response('{"count": 3}')])
    keys: list[Any] = []
    monkeypatch.setattr(SecretLoader, "load", lambda *args: keys.append(args))
    data, media_type = unturnable(kind)
    digest = hashlib.sha256(data).hexdigest()
    records = counter.count(
        TARGETS[:2],
        job_id="job-e",
        source=SourceImage(
            "source-image", digest, media_type, *displayed_size(6), project_tmp / "unused", data
        ),
        allow_cloud=True,
        deadline_monotonic=FAR,
        original_prompt_sha256=fx.job_digest(0),
    )
    assert statuses(records) == ["counter_refused"] * 2
    assert keys == clients == rig.rows() == []


def test_a_released_gemini_charge_leaves_no_picture_proof_to_reuse(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig = count_rig(project_tmp)
    counter, _ = counter_for(rig, [response('{"count": 3}')])
    answered = recount(counter, project_tmp, ())
    picture = answered.counter_picture
    assert picture is not None and answered.counter_response_sha256 is not None

    # The same picture under a job whose committed mark is released: nothing was sent.
    released = count_rig(project_tmp / "released")
    late, late_clients = counter_for(released, [response('{"count": 3}')])
    clock = late._monotonic = HandoffClock(10.0)
    dispatch = GeminiVlmCallLedger.dispatch

    def committed(self: GeminiVlmCallLedger, *args: Any) -> None:
        dispatch(self, *args)
        clock.now = 80.0

    with monkeypatch.context() as patch:
        patch.setattr(GeminiVlmCallLedger, "dispatch", committed)
        (record,) = late.count(
            TARGETS[:1],
            job_id="job-e",
            source=rotated_source(project_tmp),
            allow_cloud=True,
            deadline_monotonic=70.0,
            original_prompt_sha256=fx.job_digest(0),
        )
    assert (record.status, record.counter_picture) == ("counter_failed", None)
    assert sum(len(client.models.calls) for client in late_clients) == 0
    with closing(sqlite3.connect(released.root / fx.LEDGER_PATH)) as connection:
        ((state, receipt),) = connection.execute(
            "SELECT state, receipt_json FROM gemini_vlm_reservations"
        ).fetchall()
    # The released row still names the picture, but it is not a succeeded row with a reply.
    assert state == "cancelled" and "image_transfers_sha256" in receipt
    assert counter.picture_held(answered) and not late.picture_held(answered)
    late._monotonic = clock = HandoffClock(10.0)
    asked = recount(late, project_tmp, (answered,))
    assert (asked.reused, asked.count) == (False, 3)


def test_an_explicit_zero_is_not_detected_and_a_null_is_unreadable(project_tmp: Path) -> None:
    rig = count_rig(project_tmp)
    counter, _ = counter_for(rig, [response('{"count": 0}'), response('{"count": null}')])

    records = run(counter, project_tmp, targets=TARGETS[:2])

    assert statuses(records) == ["not_detected", "counter_unreadable"]
    assert [record.count for record in records] == [0, None]


@pytest.mark.parametrize(
    "text",
    [
        "not json",
        "[]",
        "{}",
        '{"count": -1}',
        '{"count": "3"}',
        '{"count": 3.5}',
        '{"count": 3, "extra": 1}',
        '{"count": 1000000000000}',
        "",
    ],
)
def test_a_reply_that_does_not_validate_is_counter_failed_and_never_repaired(
    project_tmp: Path, text: str
) -> None:
    rig = count_rig(project_tmp)
    counter, clients = counter_for(rig, [response(text)])

    records = run(counter, project_tmp)

    assert statuses(records) == ["counter_failed"] and records[0].count is None
    # One billed call, no repair and no retry.
    assert len(rig.rows()) == 1 and len(clients) == 1
    assert sum(len(client.models.calls) for client in clients) == 1


def test_a_reply_that_does_not_prove_the_configured_model_is_no_evidence(
    project_tmp: Path,
) -> None:
    rig = count_rig(project_tmp)
    counter, _ = counter_for(rig, [response('{"count": 3}', model_version="gemini-other-1")])

    records = run(counter, project_tmp)

    assert statuses(records) == ["counter_failed"] and records[0].count is None
    assert len(rig.rows()) == 1


@pytest.mark.parametrize("finish", ["MAX_TOKENS", "SAFETY", "RECITATION", "OTHER"])
def test_a_truncated_or_blocked_reply_is_counter_failed(project_tmp: Path, finish: str) -> None:
    rig = count_rig(project_tmp)
    counter, _ = counter_for(rig, [response('{"count": 3}', finish=finish)])

    assert statuses(run(counter, project_tmp)) == ["counter_failed"]


def test_a_provider_error_fails_that_target_and_the_next_target_still_runs(
    project_tmp: Path,
) -> None:
    rig = count_rig(project_tmp)
    counter, _ = counter_for(rig, [RuntimeError("labelled: api error"), response('{"count": 2}')])

    records = run(counter, project_tmp, targets=TARGETS[:2])

    assert statuses(records) == ["counter_failed", "counted"]
    assert len(rig.rows()) == 2


def test_the_job_cap_refuses_the_target_it_cannot_hold_and_every_later_one(
    project_tmp: Path,
) -> None:
    rig = count_rig(project_tmp)
    counter, clients = counter_for(rig, [response('{"count": 3}')], cap=1)

    records = run(counter, project_tmp, targets=TARGETS)

    assert statuses(records) == ["counted", "counter_refused", "counter_refused"]
    # The refused target reserved nothing and sent nothing (a client may be built before the
    # reservation, but it never dispatches).
    assert len(rig.rows()) == 1
    assert sum(len(client.models.calls) for client in clients) == 1


def test_the_window_job_cap_is_held_beside_the_count_cap(project_tmp: Path) -> None:
    rig = count_rig(project_tmp, per_job=2)
    counter, _ = counter_for(rig, [response('{"count": 3}')], cap=None)

    records = run(counter, project_tmp, targets=TARGETS)

    assert statuses(records) == ["counted", "counted", "counter_refused"]
    assert len(rig.rows()) == 2


@pytest.mark.parametrize("digest", [None, "", "0" * 64, "A" * 64, fx.job_digest(1)])
def test_an_unregistered_or_missing_prompt_digest_makes_no_call(
    project_tmp: Path, digest: str | None
) -> None:
    rig = count_rig(project_tmp)
    counter, clients = counter_for(rig, [response('{"count": 3}')])
    # ``run`` maps None to the registered digest, so pass the raw value through the API.
    records = counter.count(
        TARGETS,
        job_id="job-e",
        source=source_image(project_tmp),
        allow_cloud=True,
        deadline_monotonic=FAR,
        original_prompt_sha256=digest,
    )

    assert statuses(records) == ["counter_refused"] * len(TARGETS)
    assert rig.rows() == [] and clients == []


def test_a_job_that_forbids_the_cloud_makes_no_call(project_tmp: Path) -> None:
    rig = count_rig(project_tmp)
    counter, clients = counter_for(rig, [response('{"count": 3}')])

    records = run(counter, project_tmp, targets=TARGETS, allow_cloud=False)

    assert statuses(records) == ["counter_refused"] * len(TARGETS)
    assert rig.rows() == [] and clients == []


def test_a_counter_inside_a_running_loop_is_refused_without_a_call(project_tmp: Path) -> None:
    rig = count_rig(project_tmp)
    counter, clients = counter_for(rig, [response('{"count": 3}')])

    async def inside() -> Any:
        return run(counter, project_tmp, targets=TARGETS)

    records = asyncio.run(inside())

    assert statuses(records) == ["counter_refused"] * len(TARGETS)
    assert rig.rows() == [] and clients == []


def test_a_passed_deadline_makes_no_call(project_tmp: Path) -> None:
    rig = count_rig(project_tmp)
    counter, clients = counter_for(rig, [response('{"count": 3}')])

    records = counter.count(
        TARGETS[:1],
        job_id="job-e",
        source=source_image(project_tmp),
        allow_cloud=True,
        deadline_monotonic=0.0,
        original_prompt_sha256=fx.job_digest(0),
    )

    assert statuses(records) == ["counter_unavailable"]
    assert rig.rows() == [] and clients == []


@pytest.mark.parametrize("late", ["handoff", "reply"])
def test_the_job_deadline_holds_across_the_handoff_and_the_reply(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, late: str
) -> None:
    rig = count_rig(project_tmp)
    clock = HandoffClock(10.0)

    counter, clients = counter_for(rig, [response('{"count": 3}')])
    counter._monotonic = clock
    if late == "handoff":
        delay_handoff(monkeypatch, clock, 80.0)
    else:
        complete = GeminiVlmProvider.complete

        async def slow(self: GeminiVlmProvider, *args: Any, **options: Any) -> Any:
            answer = await complete(self, *args, **options)
            clock.now = 80.0
            return answer

        monkeypatch.setattr(GeminiVlmProvider, "complete", slow)

    (record,) = counter.count(
        TARGETS[:1],
        job_id="job-e",
        source=source_image(project_tmp),
        allow_cloud=True,
        deadline_monotonic=70.0,
        original_prompt_sha256=fx.job_digest(0),
    )

    sent = sum(len(client.models.calls) for client in clients)
    if late == "handoff":
        assert (record.status, record.count) == ("counter_unavailable", None)
        assert rig.rows() == [] and sent == 0
    else:
        assert (record.status, record.count) == ("counter_failed", None)
        assert len(rig.rows()) == sent == 1


def test_a_pause_after_any_clock_read_before_the_gemini_debit_sends_and_debits_nothing(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = HandoffClock(10.0)
    asked: list[int] = []
    dispatch = GeminiVlmCallLedger.dispatch

    def counted(self: GeminiVlmCallLedger, *args: Any) -> Any:
        asked.append(clock.reads)  # The dispatch mark is the debit: a cancelled row is free.
        return dispatch(self, *args)

    def count(step: str) -> tuple[Any, list[str], int]:
        rig = count_rig(project_tmp / step)
        counter, clients = counter_for(rig, [response('{"count": 3}')])
        counter._monotonic = clock
        (record,) = counter.count(
            TARGETS[:1],
            job_id="job-e",
            source=picture,
            allow_cloud=True,
            deadline_monotonic=70.0,
            original_prompt_sha256=fx.job_digest(0),
        )
        with closing(sqlite3.connect(rig.root / fx.LEDGER_PATH)) as connection:
            states = [
                state
                for (state,) in connection.execute("SELECT state FROM gemini_vlm_reservations")
                if state != "cancelled"
            ]
        return record, states, sum(len(client.models.calls) for client in clients)

    picture = source_image(project_tmp)
    monkeypatch.setattr(GeminiVlmCallLedger, "dispatch", counted)
    record, debited, sent = count("undisturbed")
    assert (record.count, debited, sent) == (3, ["succeeded"], 1)
    (reads,) = asked
    for read in range(1, reads + 3):
        clock = HandoffClock(10.0)
        clock.pause_after(read, 80.0)
        record, debited, sent = count(str(read))
        assert record.status in {"counter_unavailable", "counter_failed"}, read
        assert (record.count, debited, sent) == (None, [], 0), read

    def committed(self: GeminiVlmCallLedger, *args: Any) -> None:
        dispatch(self, *args)
        clock.now = 80.0

    clock = HandoffClock(10.0)
    with monkeypatch.context() as patch:
        patch.setattr(GeminiVlmCallLedger, "dispatch", committed)
        record, debited, sent = count("committed")
    assert (record.status, debited, sent) == ("counter_failed", [], 0)
    # Time lost as a ledger step begins, whatever was read before it.
    for step in ("reserve", "dispatch"):
        clock = HandoffClock(10.0)
        with monkeypatch.context() as patch:
            pause_at(patch, GeminiVlmCallLedger, step, clock, 80.0)
            record, debited, sent = count(step)
        assert clock.now == 80.0, step
        assert (record.status, debited, sent) == ("counter_failed", [], 0), step


def test_gemini_a_two_second_reply_fits_the_five_second_call_after_a_four_second_handoff_pause(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def delayed() -> Any:
        await asyncio.sleep(2)
        return response('{"count": 3}')

    rig = count_rig(project_tmp)
    counter, clients = counter_for(rig, [delayed])
    counter._timeout = 5.0
    counter._monotonic = clock = HandoffClock(10.0)
    pause_between_handoff_samples(monkeypatch, source_counters, clock)

    (record,) = counter.count(
        TARGETS[:1],
        job_id="job-e",
        source=source_image(project_tmp),
        allow_cloud=True,
        deadline_monotonic=70.0,
        original_prompt_sha256=fx.job_digest(0),
    )

    assert record.count == 3 and sum(len(client.models.calls) for client in clients) == 1
    assert rig.ledger.counts() == {"succeeded": 1}


def test_nonlate_gemini_guard_preserves_the_settled_row_and_balances(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    dispatch = GeminiVlmCallLedger.dispatch

    def without_guard(self: GeminiVlmCallLedger, reservation: Any, _guard: Any) -> None:
        dispatch(self, reservation)

    def snapshot(root: Path) -> tuple[Any, ...]:
        rig = count_rig(root)
        counter, clients = counter_for(rig, [response('{"count": 3}')])
        counter._monotonic = HandoffClock(10.0)
        (record,) = counter.count(
            TARGETS[:1],
            job_id="job-e",
            source=source_image(root),
            allow_cloud=True,
            deadline_monotonic=70.0,
            original_prompt_sha256=fx.job_digest(0),
        )
        assert record.count == 3 and sum(len(client.models.calls) for client in clients) == 1
        with closing(sqlite3.connect(root / fx.LEDGER_PATH)) as db:
            rows = db.execute(
                "SELECT call_id, request_sha256, stage, job_id, state, receipt_json, "
                "reserved_at, settled_at, attempts FROM gemini_vlm_reservations"
            ).fetchall()
        assert len(rows) == 1 and rows[0][4] == "succeeded"
        return rows, rig.ledger.window_status(), rig.ledger.usd_status()

    guarded = snapshot(project_tmp / "guarded")
    monkeypatch.setattr(GeminiVlmCallLedger, "dispatch", without_guard)
    assert snapshot(project_tmp / "control") == guarded


@pytest.mark.parametrize(
    ("end", "expected"), [(1000.0, 30.0), (19.0, 5.0)], ids=["call-timeout", "job-deadline"]
)
def test_gemini_setup_time_is_charged_to_the_job_and_not_to_the_call_timeout(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, end: float, expected: float
) -> None:
    counter, _ = counter_for(count_rig(project_tmp), [response('{"count": 3}')])
    counter._monotonic = clock = HandoffClock(10.0)
    left: list[float] = []
    complete = GeminiVlmProvider.complete

    async def timed(self: GeminiVlmProvider, *args: Any, **options: Any) -> Any:
        left.append(options["deadline"] - asyncio.get_running_loop().time())
        return await complete(self, *args, **options)

    monkeypatch.setattr(GeminiVlmProvider, "complete", timed)
    delay_handoff(monkeypatch, clock, 14.0)
    (record,) = counter.count(
        TARGETS[:1],
        job_id="job-e",
        source=source_image(project_tmp),
        allow_cloud=True,
        deadline_monotonic=end,
        original_prompt_sha256=fx.job_digest(0),
    )
    assert record.count == 3 and left == [pytest.approx(expected, abs=2.0)]


@pytest.mark.parametrize("cap", [0, -1, True, 1.5, "1"])
def test_the_source_counter_refuses_an_invalid_cap(project_tmp: Path, cap: Any) -> None:
    rig = count_rig(project_tmp)
    with pytest.raises(ValueError, match="per-job cap"):
        counter_for(rig, [response()], cap=cap)


@pytest.mark.parametrize("seconds", [0.0, -1.0, float("nan"), float("inf"), 5, True])
def test_the_source_counter_refuses_an_invalid_timeout(project_tmp: Path, seconds: Any) -> None:
    rig = count_rig(project_tmp)
    counter, _ = counter_for(rig, [response()])
    with pytest.raises(ValueError, match="timeout"):
        GeminiSourceCounter(
            IDENTITY, counter._provider, max_calls_per_job=1, timeout_seconds=seconds
        )


def test_the_source_counter_needs_a_gemini_identity_and_a_gemini_provider(
    project_tmp: Path,
) -> None:
    rig = count_rig(project_tmp)
    counter, _ = counter_for(rig, [response()])
    with pytest.raises(ValueError, match="gemini identity"):
        GeminiSourceCounter(
            SourceCounterIdentity("claude", "4" * 64),
            counter._provider,
            max_calls_per_job=1,
            timeout_seconds=1.0,
        )
    with pytest.raises(ValueError, match="Gemini provider"):
        GeminiSourceCounter(
            IDENTITY,
            SimpleNamespace(),  # type: ignore[arg-type]
            max_calls_per_job=1,
            timeout_seconds=1.0,
        )


# --- the refusal classifier (A12) ---------------------------------------------------------------


def _chain(*errors: BaseException) -> BaseException:
    """Link ``errors`` outermost-first through ``__cause__``."""

    for outer, inner in itertools.pairwise(errors):
        outer.__cause__ = inner
    return errors[0]


REFUSING = (
    ProviderSetupError("labelled: setup"),
    GeminiCountBudgetRefusedError("window_calls_exhausted"),
)
PLAIN = (RuntimeError("labelled"), ValueError("labelled"), TimeoutError("labelled"))


@given(errors=st.lists(st.sampled_from([*REFUSING, *PLAIN]), min_size=1, max_size=5, unique_by=id))
def test_the_source_refusal_holds_exactly_when_a_refusal_is_in_the_chain(
    errors: list[BaseException],
) -> None:
    refusing = (ProviderSetupError, GeminiCountBudgetRefusedError)
    expected = any(isinstance(error, refusing) for error in errors)
    clones = [type(error)(*error.args) for error in errors]

    assert gemini_source_refusal(_chain(*clones)) is expected


def test_a_cyclic_cause_chain_terminates() -> None:
    first, second = RuntimeError("a"), RuntimeError("b")
    first.__cause__, second.__cause__ = second, first

    assert gemini_source_refusal(first) is False


# --- the route reader (A6-A10) over a labelled reader double -----------------------------------


class ReaderDouble:
    """Labelled stand-in of ``GeminiCountReader``: no provider, no ledger, no network."""

    attempts_per_call = 1

    def __init__(
        self, *, spent: int | None = 0, cap: int | None = 4, outcomes: list[Any] | None = None
    ) -> None:
        self._spent = spent
        self.max_calls_per_job = cap
        self.outcomes = list(outcomes or [])
        self.requests: list[Any] = []

    async def calls_spent(self, job_id: str) -> int | None:
        return self._spent

    async def verify_for_job(self, request: Any, **_kwargs: Any) -> Any:
        self.requests.append(request)
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, BaseException):
            raise outcome
        return outcome


def read_with(
    reader: ReaderDouble,
    monkeypatch: pytest.MonkeyPatch,
    *,
    rows: tuple[Any, ...] = ("row-1", "row-2"),
    allow_cloud: bool = True,
    digest: str | None = "d" * 64,
) -> Any:
    monkeypatch.setattr(
        count_route_reading, "route_row_request", lambda row, **_kwargs: f"request:{row}"
    )
    route = GeminiCountRouteReader(reader)  # type: ignore[arg-type]
    return asyncio.run(
        route.read(
            job_id="job-e",
            service_id="svc",
            rows=rows,
            source=None,  # type: ignore[arg-type]
            candidate=None,  # type: ignore[arg-type]
            planner_provider_id="local",
            planner_model_id="model",
            allow_cloud=allow_cloud,
            original_prompt_sha256=digest,
        )
    )


def test_the_gemini_route_has_its_own_kind_and_a_named_budget_reason() -> None:
    assert GeminiCountRouteReader(ReaderDouble()).route_kind == "gemini"  # type: ignore[arg-type]
    assert COUNT_ROUTE_GEMINI_BUDGET_REFUSED in COUNT_ROUTE_REASONS


def test_every_row_is_read_in_order_when_the_job_can_hold_them(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    reader = ReaderDouble(outcomes=["report-1", "report-2"])

    readings = read_with(reader, monkeypatch)

    assert readings.refusal is None and len(readings.readings) == 2
    assert reader.requests == ["request:row-1", "request:row-2"]


@pytest.mark.parametrize(
    ("kwargs", "reason"),
    [
        ({"rows": ()}, COUNT_ROUTE_ROW_UNMEASURED),
        ({"allow_cloud": False}, COUNT_ROUTE_CLOUD_FORBIDDEN),
        ({"digest": None}, COUNT_ROUTE_GEMINI_BUDGET_REFUSED),
        ({"digest": ""}, COUNT_ROUTE_GEMINI_BUDGET_REFUSED),
    ],
)
def test_a_reading_that_cannot_start_spends_nothing(
    monkeypatch: pytest.MonkeyPatch, kwargs: dict[str, Any], reason: str
) -> None:
    reader = ReaderDouble(outcomes=["report"])

    readings = read_with(reader, monkeypatch, **kwargs)

    assert readings.readings == () and readings.refusal == reason
    assert reader.requests == []


@pytest.mark.parametrize(("spent", "cap"), [(None, 4), (3, 4), (4, 4), (1, 1), (0, 1)])
def test_a_job_that_cannot_hold_every_row_is_refused_before_any_call(
    monkeypatch: pytest.MonkeyPatch, spent: int | None, cap: int
) -> None:
    reader = ReaderDouble(spent=spent, cap=cap, outcomes=["report-1", "report-2"])

    readings = read_with(reader, monkeypatch)

    assert readings.readings == () and readings.refusal == COUNT_ROUTE_GEMINI_BUDGET_REFUSED
    assert reader.requests == []


def test_an_unlimited_cap_admits_any_number_of_rows(monkeypatch: pytest.MonkeyPatch) -> None:
    reader = ReaderDouble(spent=99, cap=None, outcomes=["report-1", "report-2"])

    assert read_with(reader, monkeypatch).refusal is None


def test_a_budget_refusal_mid_job_keeps_the_rows_read_and_names_the_budget_reason(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    reader = ReaderDouble(outcomes=["report-1", GeminiCountBudgetRefusedError("window_closed")])

    readings = read_with(reader, monkeypatch)

    assert readings.refusal == COUNT_ROUTE_GEMINI_BUDGET_REFUSED
    assert len(readings.readings) == 1


@pytest.mark.parametrize("error", [GeminiCountSetupRefusedError()])
def test_a_setup_failure_is_a_failed_call_not_a_budget_refusal(
    monkeypatch: pytest.MonkeyPatch, error: BaseException
) -> None:
    reader = ReaderDouble(outcomes=[error])

    readings = read_with(reader, monkeypatch)

    assert readings.readings == () and readings.refusal == COUNT_ROUTE_CALL_FAILED


# --- laziness (A15) -----------------------------------------------------------------------------


def test_importing_the_count_modules_does_not_import_the_gemini_sdk() -> None:
    code = (
        "import sys; "
        "import image_correction.count_source_counter, image_correction.count_route_reading, "
        "image_correction.count_qualification; "
        "sys.exit(1 if any(name == 'google.genai' or name.startswith('google.genai.') "
        "for name in sys.modules) else 0)"
    )
    result = subprocess.run(
        [sys.executable, "-B", "-c", code],
        capture_output=True,
        text=True,
        check=False,
        timeout=120,
    )

    assert result.returncode == 0, result.stderr
