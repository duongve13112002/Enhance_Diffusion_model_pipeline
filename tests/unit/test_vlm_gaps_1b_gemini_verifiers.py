"""Decision 555 (1B): the Gemini reference verifier, model-memory confirmer and concept call.

Labelled doubles only: a fake SDK client, a real ledger file below the project-local temp root and
an owned dummy key file (no network, no real key, no paid call). The adapters are the real
``GeminiGenerationVerifier`` over the real ``GeminiVlmProvider`` and ledger.

Fail-closed allowlist invariant under test: a call is made only after ``admission_refusal`` answered
``None`` for this job in the calling context (or in a context copied from it); the stage then books
exactly one ledger row under its own stage name and mode; a reply is returned only when the
provider proved the answering model; every other case raises ``ReferenceVerifierError`` with a
closed code, books at most that one row and never falls back to another provider.
"""

from __future__ import annotations

import asyncio
import contextvars
import hashlib
import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

import image_correction.claude_reference_verifier as claude_module
import image_correction.gemini_generation_verifiers as gemini_module
from image_correction.claude_capabilities import ClaudeSetupError
from image_correction.concept_selection_schema import (
    CLOUD_NOT_ALLOWED,
    JOB_NOT_REGISTERED,
    WINDOW_EXHAUSTED,
)
from image_correction.gemini_generation_verifiers import (
    CODE_GEMINI_FAILED,
    CODE_IN_EVENT_LOOP,
    CODE_MODEL_UNVERIFIED,
    GEMINI_MODEL_MEMORY_CALL_PREFIX,
    GEMINI_REFERENCE_VERIFY_CALL_PREFIX,
    GEMINI_SAM_CONCEPT_CALL_PREFIX,
    GeminiGenerationVerifier,
    gemini_generation_verifier_from_settings,
)
from image_correction.gemini_vlm_ledger import GeminiVlmCallLedger
from image_correction.gemini_vlm_manifest import GeminiJobManifest, parse_gemini_job_manifest
from image_correction.gemini_vlm_provider import GeminiVlmProvider
from image_correction.gemini_vlm_settings import (
    GEMINI_MODEL_MEMORY_STAGE,
    GEMINI_REFERENCE_VERIFY_STAGE,
    GEMINI_SAM_CONCEPT_STAGE,
    GEMINI_VLM_STAGE_MODE_SETS,
    GeminiVlmSettings,
)
from image_correction.generation_pipeline_runtime import (
    model_memory_stage_from_settings,
    reference_verifier_from_settings,
)
from image_correction.generation_reference_verification import (
    ReferenceVerifierError,
    VerifierReply,
)
from image_correction.paths import ProjectPaths
from image_correction.qwen_client import InlineImageAttachment
from image_correction.sam_count_route import SAM_CONCEPT_REVISION
from image_correction.secrets import SecretLoader
from tests.support.network_guard import no_network  # noqa: F401
from tests.unit import gemini_vlm_fixtures as fx
from tests.unit.test_gemini_vlm_provider import (
    DUMMY_KEY,
    IMAGES,
    FakeClient,
    png,
    response,
    write_key,
)
from tests.unit.test_model_memory_stage import (
    ITEMS as MEMORY_ITEMS,
)
from tests.unit.test_model_memory_stage import (
    candidates as memory_candidates,
)
from tests.unit.test_model_memory_stage import (
    confirmer_stub,
    settings_stub,
)

pytestmark = pytest.mark.usefixtures("no_network")

MODEL = fx.MODEL


STAGES = (GEMINI_REFERENCE_VERIFY_STAGE, GEMINI_MODEL_MEMORY_STAGE, GEMINI_SAM_CONCEPT_STAGE)
PREFIXES = {
    GEMINI_REFERENCE_VERIFY_STAGE: GEMINI_REFERENCE_VERIFY_CALL_PREFIX,
    GEMINI_MODEL_MEMORY_STAGE: GEMINI_MODEL_MEMORY_CALL_PREFIX,
    GEMINI_SAM_CONCEPT_STAGE: GEMINI_SAM_CONCEPT_CALL_PREFIX,
}
GENERATE_JOB = fx.job_digest(0)
EDIT_JOB = fx.job_digest(1)
# A second registered generate job: the ledger counts a job by its id or by its mode and digest.
SECOND_GENERATE_JOB = fx.job_digest(2)
SCHEMA = {
    "type": "object",
    "properties": {"verdict": {"type": "string"}},
    "required": ["verdict"],
    "additionalProperties": False,
}
REPLY = json.dumps({"verdict": "keep"})


@dataclass
class Rig:
    root: Path
    settings: GeminiVlmSettings
    manifest: GeminiJobManifest
    ledger: GeminiVlmCallLedger
    paths: ProjectPaths
    clients: list[FakeClient] = field(default_factory=list)

    def verifier(
        self,
        stage: str,
        reply: Any = None,
        *,
        role_cap: int | None = None,
    ) -> GeminiGenerationVerifier:
        def factory(**_kwargs: Any) -> FakeClient:
            client = FakeClient(response(REPLY) if reply is None else reply)
            self.clients.append(client)
            return client

        provider = GeminiVlmProvider(
            settings=self.settings,
            manifest=self.manifest,
            ledger=self.ledger,
            secret_loader=SecretLoader(self.paths),
            stage=stage,
            call_prefix=PREFIXES[stage],
            model_id=self.settings.model,
            client_factory=factory,
        )
        return GeminiGenerationVerifier(
            provider,
            stage=stage,
            call_prefix=PREFIXES[stage],
            prompt_revision=SAM_CONCEPT_REVISION if stage == GEMINI_SAM_CONCEPT_STAGE else "rev-1",
            role_cap=role_cap,
            candidate_image=stage == GEMINI_MODEL_MEMORY_STAGE,
        )

    def rows(self) -> list[tuple[str, str, str]]:
        with closing(sqlite3.connect(self.root / fx.LEDGER_PATH)) as connection:
            return list(
                connection.execute(
                    "SELECT job_id, job_mode, stage FROM gemini_vlm_reservations ORDER BY rowid"
                ).fetchall()
            )

    def sent(self) -> int:
        return sum(len(client.models.calls) for client in self.clients)


def rig(root: Path, stages: tuple[str, ...] = STAGES) -> Rig:
    raw = fx.with_changes(
        {
            "stages": list(stages),
            "stage_limits": dict.fromkeys(stages, 20),
            "send_images": True,
            "images": IMAGES,
            "max_calls_per_job": 8,
        }
    )
    jobs = [("generate", GENERATE_JOB), ("edit", EDIT_JOB), ("generate", SECOND_GENERATE_JOB)]
    settings, data = fx.bound(raw, jobs)
    manifest = parse_gemini_job_manifest(data, settings)
    root.mkdir(parents=True, exist_ok=True)
    write_key(root, DUMMY_KEY + "\n")
    paths = ProjectPaths(root)
    ledger = GeminiVlmCallLedger(paths, settings, manifest, clock=fx.Clock())
    return Rig(root, settings, manifest, ledger, paths)


def attachment(label: str = "ref-1") -> InlineImageAttachment:
    data = png()
    return InlineImageAttachment(
        label, f"id-{label}", hashlib.sha256(data).hexdigest(), "image/png", 256, 256, data
    )


def ask(
    verifier: GeminiGenerationVerifier,
    *,
    images: tuple[InlineImageAttachment, ...] = (),
    text: str = "request",
    owner: str = "job-1",
) -> Any:
    return verifier(
        system_text="system",
        user_text=text,
        images=images,
        owner_run_id=owner,
        response_schema=SCHEMA,
        timeout_seconds=20.0,
    )


# --- the three stages ------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("stage", "digest", "mode", "images"),
    [
        (GEMINI_REFERENCE_VERIFY_STAGE, GENERATE_JOB, "generate", (attachment(),)),
        (GEMINI_MODEL_MEMORY_STAGE, GENERATE_JOB, "generate", (attachment("candidate-0"),)),
        (GEMINI_SAM_CONCEPT_STAGE, EDIT_JOB, "edit", ()),
    ],
)
def test_each_stage_books_one_row_under_its_own_stage_and_mode(
    project_tmp: Path, stage: str, digest: str, mode: str, images: tuple[Any, ...]
) -> None:
    harness = rig(project_tmp)
    verifier = harness.verifier(stage)
    assert verifier.admission_refusal(allow_cloud=True, original_prompt_sha256=digest) is None

    reply = ask(verifier, images=images)

    assert json.loads(reply.content) == {"verdict": "keep"}
    assert reply.model == MODEL == verifier.model_id
    assert reply.sha256 == hashlib.sha256(reply.content.encode()).hexdigest()
    assert reply.call_id is not None and reply.call_id.startswith(f"{PREFIXES[stage]}:")
    assert harness.rows() == [("job-1", mode, stage)] and harness.sent() == 1


def test_the_mode_of_each_stage_is_its_single_manifest_mode() -> None:
    assert GEMINI_VLM_STAGE_MODE_SETS[GEMINI_REFERENCE_VERIFY_STAGE] == {"generate"}
    assert GEMINI_VLM_STAGE_MODE_SETS[GEMINI_MODEL_MEMORY_STAGE] == {"generate"}
    assert GEMINI_VLM_STAGE_MODE_SETS[GEMINI_SAM_CONCEPT_STAGE] == {"edit"}


@pytest.mark.parametrize(
    ("stage", "wrong_digest"),
    [
        (GEMINI_REFERENCE_VERIFY_STAGE, EDIT_JOB),
        (GEMINI_MODEL_MEMORY_STAGE, EDIT_JOB),
        (GEMINI_SAM_CONCEPT_STAGE, GENERATE_JOB),
    ],
)
def test_a_job_of_the_other_mode_is_refused_before_any_call(
    project_tmp: Path, stage: str, wrong_digest: str
) -> None:
    harness = rig(project_tmp)
    verifier = harness.verifier(stage)

    assert (
        verifier.admission_refusal(allow_cloud=True, original_prompt_sha256=wrong_digest)
        == JOB_NOT_REGISTERED
    )
    with pytest.raises(ReferenceVerifierError) as refused:
        ask(verifier)

    assert refused.value.code == JOB_NOT_REGISTERED
    assert harness.rows() == [] and harness.sent() == 0


def test_a_cloud_forbidden_or_unlisted_job_is_refused_before_any_call(project_tmp: Path) -> None:
    harness = rig(project_tmp)
    verifier = harness.verifier(GEMINI_REFERENCE_VERIFY_STAGE)

    assert verifier.admission_refusal(allow_cloud=False, original_prompt_sha256=GENERATE_JOB) == (
        CLOUD_NOT_ALLOWED
    )
    assert verifier.admission_refusal(
        allow_cloud=True, original_prompt_sha256=fx.digest("unregistered")
    ) == (JOB_NOT_REGISTERED)
    with pytest.raises(ReferenceVerifierError) as refused:
        ask(verifier, images=(attachment(),))

    assert refused.value.code == JOB_NOT_REGISTERED
    assert harness.rows() == [] and harness.sent() == 0


def test_a_refused_admission_clears_the_previous_one(project_tmp: Path) -> None:
    # A refused job must never ride on the digest of an earlier admitted one.
    harness = rig(project_tmp)
    verifier = harness.verifier(GEMINI_REFERENCE_VERIFY_STAGE)
    assert verifier.admission_refusal(allow_cloud=True, original_prompt_sha256=GENERATE_JOB) is None
    assert verifier.admission_refusal(allow_cloud=False, original_prompt_sha256=GENERATE_JOB)

    with pytest.raises(ReferenceVerifierError) as refused:
        ask(verifier, images=(attachment(),))

    assert refused.value.code == JOB_NOT_REGISTERED and harness.sent() == 0


def test_the_admission_follows_a_copied_context_and_never_a_plain_thread(
    project_tmp: Path,
) -> None:
    # The model-memory stage asks from a worker pool: it copies the caller's context per task.
    harness = rig(project_tmp)
    verifier = harness.verifier(GEMINI_MODEL_MEMORY_STAGE)
    assert verifier.admission_refusal(allow_cloud=True, original_prompt_sha256=GENERATE_JOB) is None
    images = (attachment("candidate-0"),)

    with ThreadPoolExecutor(max_workers=2) as pool:
        copied = pool.submit(contextvars.copy_context().run, ask, verifier, images=images)
        plain = pool.submit(ask, verifier, images=images)
        assert json.loads(copied.result().content) == {"verdict": "keep"}
        with pytest.raises(ReferenceVerifierError) as refused:
            plain.result()

    assert refused.value.code == JOB_NOT_REGISTERED
    assert harness.rows() == [("job-1", "generate", GEMINI_MODEL_MEMORY_STAGE)]


def test_a_synchronous_call_inside_a_running_loop_is_refused(project_tmp: Path) -> None:
    harness = rig(project_tmp)
    verifier = harness.verifier(GEMINI_SAM_CONCEPT_STAGE)
    assert verifier.admission_refusal(allow_cloud=True, original_prompt_sha256=EDIT_JOB) is None

    async def inside() -> None:
        ask(verifier)

    with pytest.raises(ReferenceVerifierError) as refused:
        asyncio.run(inside())

    assert refused.value.code == CODE_IN_EVENT_LOOP and harness.sent() == 0


def test_a_reply_that_does_not_prove_the_model_is_billed_but_is_no_verdict(
    project_tmp: Path,
) -> None:
    harness = rig(project_tmp)
    verifier = harness.verifier(
        GEMINI_REFERENCE_VERIFY_STAGE, response(REPLY, model_version="another-model")
    )
    assert verifier.admission_refusal(allow_cloud=True, original_prompt_sha256=GENERATE_JOB) is None

    with pytest.raises(ReferenceVerifierError) as unverified:
        ask(verifier, images=(attachment(),))

    assert unverified.value.code == CODE_MODEL_UNVERIFIED
    assert unverified.value.reply_sha256s == (hashlib.sha256(REPLY.encode()).hexdigest(),)
    assert len(harness.rows()) == 1


def test_a_provider_failure_is_a_closed_code_with_one_row_and_no_fallback(
    project_tmp: Path,
) -> None:
    harness = rig(project_tmp)
    verifier = harness.verifier(GEMINI_SAM_CONCEPT_STAGE, RuntimeError("boom"))
    assert verifier.admission_refusal(allow_cloud=True, original_prompt_sha256=EDIT_JOB) is None

    with pytest.raises(ReferenceVerifierError) as failed:
        ask(verifier)

    assert failed.value.code in {CODE_GEMINI_FAILED, "provider_failure"}
    assert harness.rows() == [("job-1", "edit", GEMINI_SAM_CONCEPT_STAGE)]
    assert harness.sent() >= 1


def test_the_role_cap_is_the_profiles_per_job_limit(project_tmp: Path) -> None:
    harness = rig(project_tmp)
    capped = harness.verifier(GEMINI_REFERENCE_VERIFY_STAGE, role_cap=1)
    assert capped.admission_refusal(allow_cloud=True, original_prompt_sha256=GENERATE_JOB) is None

    ask(capped, images=(attachment("one"),), text="first")
    with pytest.raises(ReferenceVerifierError) as spent:
        ask(capped, images=(attachment("two"),), text="second")
    # Another job has its own limit.
    other = harness.verifier(GEMINI_REFERENCE_VERIFY_STAGE, role_cap=1)
    assert (
        other.admission_refusal(allow_cloud=True, original_prompt_sha256=SECOND_GENERATE_JOB)
        is None
    )
    ask(other, images=(attachment("three"),), text="third", owner="job-2")

    assert spent.value.code == WINDOW_EXHAUSTED
    assert [row[0] for row in harness.rows()] == ["job-1", "job-2"]


def test_two_calls_of_one_job_with_other_texts_are_two_counted_calls(project_tmp: Path) -> None:
    harness = rig(project_tmp)
    verifier = harness.verifier(GEMINI_REFERENCE_VERIFY_STAGE)
    assert verifier.admission_refusal(allow_cloud=True, original_prompt_sha256=GENERATE_JOB) is None

    first = ask(verifier, images=(attachment(),), text="first")
    second = ask(verifier, images=(attachment(),), text="second")

    assert first.call_id != second.call_id and len(harness.rows()) == 2


def test_a_reference_image_sent_to_gemini_is_recorded_as_a_transfer(project_tmp: Path) -> None:
    # A reference image that reaches a third party is in the job record, like the Claude path.
    harness = rig(project_tmp)
    verifier = harness.verifier(GEMINI_REFERENCE_VERIFY_STAGE)
    assert verifier.admission_refusal(allow_cloud=True, original_prompt_sha256=GENERATE_JOB) is None
    first, second = attachment("ref-1"), attachment("ref-2")

    reply = ask(verifier, images=(first, second))

    assert [item["image_id"] for item in reply.image_transfers] == [first.image_id, second.image_id]
    for item in reply.image_transfers:
        assert len(item["transfer_sha256"]) == 64 and item["transfer_bytes"] > 0
        assert "data" not in item and "base64" not in json.dumps(item)


def test_a_call_without_an_image_records_no_transfer(project_tmp: Path) -> None:
    harness = rig(project_tmp)
    verifier = harness.verifier(GEMINI_SAM_CONCEPT_STAGE)
    assert verifier.admission_refusal(allow_cloud=True, original_prompt_sha256=EDIT_JOB) is None

    assert ask(verifier).image_transfers == ()


def test_two_verifiers_admit_independently_in_one_context(project_tmp: Path) -> None:
    # The admission lives in one context variable: it must be keyed per verifier instance, or the
    # second verifier's admission would overwrite (or satisfy) the first one's.
    harness = rig(project_tmp)
    reference = harness.verifier(GEMINI_REFERENCE_VERIFY_STAGE)
    memory = harness.verifier(GEMINI_MODEL_MEMORY_STAGE)
    assert (
        reference.admission_refusal(allow_cloud=True, original_prompt_sha256=GENERATE_JOB) is None
    )

    # The memory verifier was never admitted in this context: it must not ride on the reference one.
    with pytest.raises(ReferenceVerifierError) as refused:
        ask(memory, images=(attachment("candidate-0"),))
    assert refused.value.code == JOB_NOT_REGISTERED and harness.sent() == 0

    assert memory.admission_refusal(allow_cloud=False, original_prompt_sha256=GENERATE_JOB)
    # Refusing the memory verifier leaves the reference verifier's admission intact.
    assert json.loads(ask(reference, images=(attachment(),)).content) == {"verdict": "keep"}
    assert harness.rows() == [("job-1", "generate", GEMINI_REFERENCE_VERIFY_STAGE)]


def test_concurrent_jobs_in_separate_contexts_keep_their_own_admission(project_tmp: Path) -> None:
    harness = rig(project_tmp)
    verifier = harness.verifier(GEMINI_REFERENCE_VERIFY_STAGE)

    def admitted_job(digest: str, owner: str) -> Any:
        assert verifier.admission_refusal(allow_cloud=True, original_prompt_sha256=digest) is None
        return ask(verifier, images=(attachment(owner),), owner=owner)

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [
            pool.submit(contextvars.copy_context().run, admitted_job, GENERATE_JOB, "job-1"),
            pool.submit(contextvars.copy_context().run, admitted_job, SECOND_GENERATE_JOB, "job-2"),
        ]
        replies = [future.result() for future in futures]

    assert all(json.loads(reply.content) == {"verdict": "keep"} for reply in replies)
    assert sorted(row[0] for row in harness.rows()) == ["job-1", "job-2"]


# --- construction and composition ------------------------------------------------------------


def test_a_verifier_serves_only_its_three_stages(project_tmp: Path) -> None:
    harness = rig(project_tmp, (*STAGES, "count"))
    provider = GeminiVlmProvider(
        settings=harness.settings,
        manifest=harness.manifest,
        ledger=harness.ledger,
        secret_loader=SecretLoader(harness.paths),
        stage="count",
        call_prefix="gv-count",
        model_id=harness.settings.model,
        client_factory=lambda **_: FakeClient(response(REPLY)),
    )

    with pytest.raises(ValueError, match="reference, memory or concept stage"):
        GeminiGenerationVerifier(
            provider,
            stage="count",
            call_prefix="gv-count",
            prompt_revision="rev",
            role_cap=None,
            candidate_image=False,
        )
    with pytest.raises(ValueError, match="not this stage's provider"):
        GeminiGenerationVerifier(
            provider,
            stage=GEMINI_SAM_CONCEPT_STAGE,
            call_prefix="gv-sam",
            prompt_revision="rev",
            role_cap=None,
            candidate_image=False,
        )
    with pytest.raises(ValueError, match="Gemini provider"):
        GeminiGenerationVerifier(
            object(),  # type: ignore[arg-type]
            stage=GEMINI_SAM_CONCEPT_STAGE,
            call_prefix="gv-sam",
            prompt_revision="rev",
            role_cap=None,
            candidate_image=False,
        )


class ClaudeConfirmerDouble:
    """Labelled double of the metered Claude confirmer: always recognises, books nothing."""

    model = "claude-haiku-5-5"

    def admission_refusal(self, **_: Any) -> str | None:
        return None

    def __call__(self, **_: Any) -> VerifierReply:
        text = json.dumps({"verdict": "recognised"})
        return VerifierReply(text, hashlib.sha256(text.encode()).hexdigest(), self.model, (), "c-1")


def test_the_memory_factory_composes_a_gemini_confirmer_that_runs_through_the_real_pool(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The pool copies the caller's context per task; the Gemini admission lives in that context.
    harness = rig(project_tmp)
    seen: dict[str, Any] = {}

    def build(resolved: Any, *, stage: str, role_cap: int | None, **_: Any) -> Any:
        seen.update(stage=stage, role_cap=role_cap)
        return harness.verifier(
            stage, response(json.dumps({"verdict": "recognised"})), role_cap=role_cap
        )

    monkeypatch.setattr(gemini_module, "gemini_generation_verifier_from_settings", build)
    monkeypatch.setattr(
        claude_module,
        "claude_reference_verifier_from_settings",
        lambda *_, **__: ClaudeConfirmerDouble(),
    )

    stage = model_memory_stage_from_settings(
        settings_stub(
            "on", confirmer_stub("gemini", MODEL), confirmer_stub("claude", "claude-haiku-5-5")
        ),
        stage_contexts={},
        ledger=None,
    )

    assert stage is not None
    # The profile's per-job limit (12) is divided over the two confirmers.
    assert seen == {"stage": GEMINI_MODEL_MEMORY_STAGE, "role_cap": 6}
    stored = stage.confirm(
        job_id="job-1",
        allow_cloud=True,
        ledger_sha256="a" * 64,
        original_prompt_sha256=GENERATE_JOB,
        items=MEMORY_ITEMS,
        candidates=memory_candidates(),
        remaining=lambda: 60.0,
        cancelled=lambda: False,
    )
    assert stored["status"] == "confirmed" and stored["calls"] == 4
    assert harness.rows() == [("job-1", "generate", GEMINI_MODEL_MEMORY_STAGE)] * 2

    # A job the manifest does not list is refused before any call, through the same pool.
    refused = stage.confirm(
        job_id="job-2",
        allow_cloud=True,
        ledger_sha256="a" * 64,
        original_prompt_sha256=EDIT_JOB,
        items=MEMORY_ITEMS,
        candidates=memory_candidates(),
        remaining=lambda: 60.0,
        cancelled=lambda: False,
    )
    assert refused["status"] == "not_confirmed" and len(harness.rows()) == 2


def test_the_reference_factory_composes_the_gemini_verifier_with_its_limit_and_admission(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    harness = rig(project_tmp)
    seen: dict[str, Any] = {}

    def build(resolved: Any, *, stage: str, role_cap: int | None, **_: Any) -> Any:
        seen.update(stage=stage, role_cap=role_cap)
        return harness.verifier(stage, role_cap=role_cap)

    monkeypatch.setattr(gemini_module, "gemini_generation_verifier_from_settings", build)
    block = SimpleNamespace(mode="on", provider_id="gemini", max_calls_per_job=3, calls_per_job=3)
    asked: list[str] = []

    def reference_role_calls(provider_id: str) -> int | None:
        # The real method sums the check's and the identity judge's limits for the provider
        # (decision 950); the double returns the check's own limit and records who was asked.
        asked.append(provider_id)
        return block.calls_per_job

    resolved = SimpleNamespace(
        settings=SimpleNamespace(
            generation_pipeline=SimpleNamespace(
                retrieval=SimpleNamespace(reference_verification=block),
                reference_role_calls=reference_role_calls,
            ),
            verification=SimpleNamespace(attesting_providers=("gemini",)),
        )
    )

    verifier, rule = reference_verifier_from_settings(
        resolved, local_context=lambda: None, ledger=None
    )

    assert seen == {"stage": GEMINI_REFERENCE_VERIFY_STAGE, "role_cap": 3}
    assert asked == ["gemini"]
    assert rule == verifier.admission_refusal  # type: ignore[attr-defined]
    assert rule(allow_cloud=True, original_prompt_sha256=GENERATE_JOB) is None  # type: ignore[misc]

    resolved.settings.verification.attesting_providers = ("local",)
    with pytest.raises(ClaudeSetupError, match="reference_verifier_not_listed"):
        reference_verifier_from_settings(resolved, local_context=lambda: None, ledger=None)


def _resolved(*, listed: tuple[str, ...], stages: tuple[str, ...], enabled: bool = True) -> Any:
    block = SimpleNamespace(enabled=enabled, stages=stages, model=MODEL)
    return SimpleNamespace(
        settings=SimpleNamespace(
            gemini_vlm=block, verification=SimpleNamespace(attesting_providers=listed)
        )
    )


@pytest.mark.parametrize("stage", [GEMINI_REFERENCE_VERIFY_STAGE, GEMINI_MODEL_MEMORY_STAGE])
def test_a_verdict_stage_needs_gemini_in_attesting_providers(stage: str) -> None:
    # Decision 537: an unlisted provider's verdict would admit references or lift a cap without
    # being an attester; the composition refuses before opening a ledger.
    with pytest.raises(ValueError, match="attesting_providers"):
        gemini_generation_verifier_from_settings(
            _resolved(listed=("local",), stages=(stage,)), stage=stage, role_cap=None
        )


@pytest.mark.parametrize("stage", STAGES)
def test_a_stage_the_window_does_not_grant_or_enable_is_refused(stage: str) -> None:
    with pytest.raises(ValueError, match="does not enable"):
        gemini_generation_verifier_from_settings(
            _resolved(listed=("gemini",), stages=()), stage=stage, role_cap=None
        )
    with pytest.raises(ValueError, match="does not enable"):
        gemini_generation_verifier_from_settings(
            _resolved(listed=("gemini",), stages=(stage,), enabled=False),
            stage=stage,
            role_cap=None,
        )


def test_an_unknown_stage_is_refused_by_the_composition() -> None:
    with pytest.raises(ValueError, match="reference, memory or concept stage"):
        gemini_generation_verifier_from_settings(
            _resolved(listed=("gemini",), stages=("count",)), stage="count", role_cap=None
        )
