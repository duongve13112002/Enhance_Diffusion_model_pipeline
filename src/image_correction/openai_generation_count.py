"""OpenAI generation COUNT qualification through the ordinary candidate verifier."""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass
from hashlib import sha256
from importlib.metadata import version
from pathlib import Path
from typing import TYPE_CHECKING, Final, Literal, Self

from pydantic import Field, StrictStr, model_validator

from image_correction import count_qualification as edit
from image_correction import generation_count_reader as gen
from image_correction.audit_plan import RequirementStatus
from image_correction.claude_escalation import escalation_call_id
from image_correction.contracts import Sha256Digest
from image_correction.generation_verifier_route import OpenAIGenerationVerifierSource
from image_correction.observation_verify import GEN_SCOPED_REVISION
from image_correction.openai_visual_verifier import (
    VisualStageRequest,
    VisualVerifierCodec,
    _observation_schema,
    _wire_images,
)
from image_correction.openai_vlm_ledger import LedgerError, OpenAILedger
from image_correction.openai_vlm_provider import (
    OpenAIVlmProvider,
    _encoded,
    bound_attempt_body,
    transfer_receipt,
)
from image_correction.openai_vlm_settings import SDK_VERSION, CallAdmission, Mode, registered_stage
from image_correction.verification_contracts import verification_relation, verification_trust
from image_correction.visual_composition import (
    VisualEvidenceStore,
    visual_verifier_settings_from_runtime,
)
from image_correction.visual_verifier import (
    GenerationVerificationRequest,
    VisualVerifierCall,
    _validate_generation_output,
    generation_prompt_sha256,
)
from image_correction.vlm_selection import identity_digest

if TYPE_CHECKING:
    from image_correction.config import (
        GenerationQualificationSettings,
        ResolvedRuntimeSettings,
        RuntimeSettings,
    )
    from image_correction.paths import ProjectPaths

# Protocol-bound: this report measures the existing verifier's generation stage.
_ROLE: Final = "generation_verifier"
_MODE: Final = "generate"
_REPORT_SCHEMA: Final = "openai-generation-count-qualification/1"


def validate_openai_selection(settings: RuntimeSettings) -> None:
    selection = settings.generation_verification
    block = settings.openai_vlm
    pipeline = settings.generation_pipeline
    if (
        pipeline is None
        or not pipeline.enabled
        or settings.named_generation_verification is not None
        or block is None
        or _ROLE not in block.window.role_limits
        or settings.policy.allow_cloud is not True
        or selection.model_id != block.model
    ):
        raise ValueError("OpenAI generation count requires its configured generation verifier")
    VisualVerifierCodec(settings, _ROLE)
    projection = gen.active_projection(settings)
    if projection is not None:
        from image_correction.openai_vlm_settings import GENERATION_COUNT_STAGE

        if (
            block.window.role_limits.get(GENERATION_COUNT_STAGE, 0) < projection.max_calls_per_job
            or block.window.max_calls_per_job <= projection.max_calls_per_job
            or block.window.max_window_calls <= projection.max_calls_per_job
        ):
            raise ValueError("generation projection requires its OpenAI role and attempt room")
        VisualVerifierCodec(settings, GENERATION_COUNT_STAGE)
    if not verification_trust(
        verification_relation(*gen._planner(settings), selection.provider_id, selection.model_id),
        selection.independence_scope,
    ):
        raise ValueError("OpenAI generation count requires a trusted verification identity")


class RouteIdentity(edit._Model):
    mode: Literal["generate"]
    stage: Literal["generation_verifier", "generation_count"]
    revision: Literal["GEN_OBSERVATION_VERIFY_V06"]
    wire_api: Literal["responses", "chat_completions"]
    sdk: StrictStr
    httpx2: StrictStr
    model: StrictStr
    planner: tuple[StrictStr, StrictStr]
    variant_sha256: Sha256Digest
    manifest_sha256: Sha256Digest
    contract_sha256: Sha256Digest

    def digest(self) -> str:
        return identity_digest(self.model_dump(mode="json"))


class OpenAIResult(gen.Result):
    reply: StrictStr = Field(repr=False)


class OpenAIGenerationReport(edit._Model):
    schema_version: Literal["openai-generation-count-qualification/1"]
    flow: Literal["generation"]
    provider: Literal["openai"]
    count_set: gen.PictureSet
    set_sha256: Sha256Digest
    route: RouteIdentity
    route_sha256: Sha256Digest
    thresholds: edit.Thresholds
    rows: tuple[OpenAIResult, ...]
    summary: gen.Score

    @model_validator(mode="after")
    def recompute(self) -> Self:
        responses = set()
        for row in self.rows:
            proof = row.provenance.openai_count
            if proof is None or proof.response_id_sha256 in responses:
                raise ValueError("generation count report needs a unique settled reply per trial")
            responses.add(proof.response_id_sha256)
        if (
            self.set_sha256 != self.count_set.digest()
            or self.route_sha256 != self.route.digest()
            or gen.score(self.count_set, self.rows, self.thresholds) != self.summary
        ):
            raise ValueError("OpenAI generation set, route or score mismatch")
        return self


def trial_original_prompt(job: str, claim: edit.ClaimLabel) -> str:
    """The registered offline original. The generation codec never sends it for V06 COUNT."""
    return f"OpenAI generation count qualification {job}\n{claim.text}"


@dataclass(frozen=True, slots=True)
class _Trial:
    request: GenerationVerificationRequest
    call: VisualVerifierCall
    original: str
    candidate_receipt: str
    reservation_sha256: str
    wire_binding_sha256: str


class _Qualification:
    def __init__(
        self,
        settings: RuntimeSettings,
        paths: ProjectPaths,
        *,
        profile: GenerationQualificationSettings | None = None,
        inline: bool = False,
    ) -> None:
        self.settings = settings
        self.paths = paths
        block = settings.openai_vlm
        if block is None:
            raise ValueError("missing OpenAI qualification window")
        if version("openai") != SDK_VERSION:
            raise ValueError("OpenAI generation qualification SDK version mismatch")
        self.block = block
        self.profile = profile
        from image_correction.openai_vlm_settings import GENERATION_COUNT_STAGE

        self.stage: Literal["generation_verifier", "generation_count"] = (
            GENERATION_COUNT_STAGE if not inline and gen.active_projection(settings) else _ROLE
        )
        self.grants, _, variant = block.resolve_grant(paths)
        self.renderer = gen._renderer(settings, paths)
        self.codec = VisualVerifierCodec(settings, self.stage)
        selection = settings.generation_verification
        planner = gen._planner(settings)
        source_files = (
            "generation_verifier_route",
            "openai_audit_enhancement",
            "openai_generation_count",
            "openai_visual_verifier",
            "openai_vlm_ledger",
            "openai_vlm_provider",
            "openai_vlm_settings",
            "route_a_reply_capture",
        )
        self.route = RouteIdentity(
            mode=_MODE,
            stage=self.stage,
            revision=GEN_SCOPED_REVISION,
            wire_api=block.wire_api,
            sdk=SDK_VERSION,
            httpx2=version("httpx2"),
            model=selection.model_id,
            planner=planner,
            variant_sha256=variant,
            manifest_sha256=block.window.job_manifest_sha256,
            contract_sha256=identity_digest(
                {
                    "generation": gen._contract_digest(),
                    "runtime": {
                        name: sha256(
                            Path(__file__).with_name(f"{name}.py").read_bytes()
                        ).hexdigest()
                        for name in source_files
                    },
                    "selection": selection.model_dump(mode="json"),
                    "watermark_check": self.codec.watermark_check,
                }
            ),
        )

    def prepare(self, job: str, picture: gen.Picture, label: edit.ClaimLabel) -> _Trial:
        image = gen._image(self.settings, self.paths, picture, profile=self.profile)
        request = gen._request(picture, label, image, self.route.planner, job).model_copy(
            update={"original_prompt": trial_original_prompt(job, label)}
        )
        original = generation_prompt_sha256(request.original_prompt)
        call = self.renderer.build_generation_call(request)
        if call.prompt_revision != GEN_SCOPED_REVISION:
            raise ValueError("OpenAI generation COUNT needs the scoped observation grammar")
        images = _wire_images(call.images)
        (candidate,) = images
        receipt = transfer_receipt(0, candidate)
        grant = self.grants.get((_MODE, original))
        if (
            grant is None
            or grant.parent is not None
            or grant.roles != (self.stage,)
            or grant.receipts(self.stage) != (receipt,)
        ):
            raise ValueError("generation qualification needs an exact standalone candidate grant")
        logical = escalation_call_id(f"openai-{self.stage}", job, request.request_id)
        admission = CallAdmission(
            role=self.stage, mode=_MODE, original_sha256=original, source_receipts=(receipt,)
        )
        body, _, _ = OpenAIVlmProvider.prepare(
            VisualStageRequest(
                call_id=logical,
                prompt_revision=call.prompt_revision,
                system_text=call.system_text,
                user_text=call.user_text,
                schema=_observation_schema(call.response_schema),
                images=images,
                observation=request,
                count_original_sha256=None,
            ),
            admission,
            settings=self.block,
            codec=self.codec,
            grant=grant,
        )
        # Protocol-bound: only the first attempt can qualify the blind reading.
        attempt = f"{logical}-0"
        variant = self.route.variant_sha256
        wire, binding = bound_attempt_body(
            body,
            self.block,
            admission,
            variant=variant,
            job_id=job,
            call_id=attempt,
            revision=call.prompt_revision,
        )
        if len(_encoded(wire)) > self.block.max_request_bytes:
            raise ValueError("OpenAI generation qualification request exceeds its byte allowance")
        return _Trial(
            request,
            call,
            original,
            receipt,
            sha256(f"{variant}:{attempt}".encode()).hexdigest(),
            binding,
        )

    def check_row(self, trial: _Trial, row: OpenAIResult) -> None:
        request, call = trial.request, trial.call
        provenance = row.provenance
        gen._bindings(request, call, provenance, self.settings)
        proof = provenance.openai_count
        if (
            proof is None
            or not proof.binds(provenance)
            or proof.projection is (self.stage == _ROLE)
            or not provenance.is_trusted_verifier
            or row.request_id != request.request_id
            or row.prompt_sha256 != call.prompt_sha256
            or row.reservation_id != trial.reservation_sha256
            or proof.reservation_sha256 != trial.reservation_sha256
            or proof.candidate_receipt != trial.candidate_receipt
            or proof.variant_sha256 != self.route.variant_sha256
            or proof.manifest_sha256 != self.route.manifest_sha256
            or proof.wire_binding_sha256 != trial.wire_binding_sha256
            or proof.reply_sha256 != sha256(row.reply.encode()).hexdigest()
        ):
            raise ValueError("wrong OpenAI generation trial binding")
        payload = _validate_generation_output(
            row.reply,
            request=request,
            max_response_bytes=self.settings.generation_verification.max_response_bytes,
        )
        (check,) = (item for item in payload.checks if item.requirement_id == edit.REQUIREMENT_ID)
        if check.status != row.status or check.count != row.observation:
            raise ValueError("OpenAI generation reply differs from its recorded reading")


def verify_openai_report(
    settings: RuntimeSettings,
    paths: ProjectPaths,
    raw: object,
    profile: GenerationQualificationSettings,
    *,
    inline: bool = False,
) -> gen.QualifiedGenerationRoute:
    if profile.report_sha256 is None:
        raise ValueError("missing OpenAI generation report pin")
    report = OpenAIGenerationReport.model_validate(raw)
    qualification = _Qualification(settings, paths, profile=profile, inline=inline)
    if (
        report.set_sha256 != profile.set_sha256
        or report.thresholds != edit.thresholds_of(profile)
        or not report.summary.passed
        or report.route != qualification.route
    ):
        raise ValueError("failed, stale or misbound OpenAI generation report")
    cells = set()
    for (job, picture, label), row in zip(gen._trials(report.count_set), report.rows, strict=True):
        qualification.check_row(qualification.prepare(job, picture, label), row)
        if label.expected_total == picture.true_total and row.status is RequirementStatus.SATISFIED:
            cells.add((picture.scope, edit.tag_languages((picture.language,)), picture.true_total))
    return gen.QualifiedGenerationRoute(
        profile.report_sha256,
        report.route_sha256,
        report.provider,
        report.provider,
        report.route.model,
        report.route.planner,
        frozenset(cells),
        report.flow,
        report.route.variant_sha256,
        report.route.manifest_sha256,
        projection=report.route.stage != _ROLE,
    )


async def run_openai_generation(
    resolved: ResolvedRuntimeSettings, pictures: gen.PictureSet, *, concurrency: int
) -> OpenAIGenerationReport:
    settings, paths = resolved.settings, resolved.project_paths
    qualification = _Qualification(settings, paths)
    block = qualification.block
    trials = list(gen._trials(pictures))
    prepared = {}
    demands: dict[tuple[Mode, str], tuple[int, int]] = {}
    for job, picture, label in trials:
        trial = qualification.prepare(job, picture, label)
        prepared[job] = trial.wire_binding_sha256
        demands[_MODE, trial.original] = (1, block.max_output_tokens)
    try:
        ledger = OpenAILedger(paths, block, stage=registered_stage(qualification.stage, _MODE))
        ledger.require_batch_capacity(
            demands, unused_jobs=frozenset(prepared), send_once=qualification.stage != _ROLE
        )
    except LedgerError as error:
        raise ValueError("OpenAI generation trial batch has no reviewed capacity") from error
    source = OpenAIGenerationVerifierSource(
        resolved,
        visual_verifier_settings_from_runtime(
            settings,
            selection=settings.generation_verification,
            verifier_role=_ROLE,
        ),
        projection=qualification.stage != _ROLE,
    )
    slots = asyncio.Semaphore(concurrency)

    async def measure(job: str, picture: gen.Picture, label: edit.ClaimLabel) -> OpenAIResult:
        async with slots:
            trial = qualification.prepare(job, picture, label)
            if trial.wire_binding_sha256 != prepared[job]:
                raise ValueError("generation trial changed after preflight")
            request = trial.request
            evidence = VisualEvidenceStore()
            record = source.new_record()
            started = time.monotonic()
            try:
                async with source.session(
                    job_id=job,
                    allow_cloud=request.allow_cloud,
                    original_prompt_sha256=trial.original,
                    record=record,
                    candidate_sha256s={request.request_id: picture.sha256},
                    evidence_store=evidence,
                ) as verifier:
                    answer = await verifier.verify_generation_live(
                        request,
                        deadline_monotonic=started
                        + settings.generation_verification.timeout_seconds,
                    )
                raw = evidence.for_request(request.request_id)
                proof = answer.provenance.openai_count
                if (
                    record.calls_dispatched != 1
                    or record.calls_ok != 1
                    or record.ledger_calls != 1
                    or record.failures
                    or raw is None
                    or proof is None
                    or raw.image_manifest_sha256 != trial.call.image_manifest_sha256
                    or raw.response.sha256 != proof.reply_sha256
                    or raw.response.request_sha256 != proof.request_sha256
                    or raw.response.call_id_sha256 != proof.reservation_sha256
                ):
                    raise ValueError(
                        "OpenAI generation trial needs one settled attempt and its owned reply"
                    )
                (check,) = (
                    item
                    for item in answer.payload.checks
                    if item.requirement_id == edit.REQUIREMENT_ID
                )
                if check.count is None:
                    raise ValueError("OpenAI generation response missing its count check")
                row = OpenAIResult(
                    request_id=request.request_id,
                    candidate_sha256=picture.sha256,
                    prompt_sha256=trial.call.prompt_sha256,
                    scope=picture.scope,
                    target=label.expected_total,
                    status=check.status,
                    observation=check.count,
                    reservation_id=trial.reservation_sha256,
                    elapsed=time.monotonic() - started,
                    provenance=answer.provenance,
                    reply=raw.response.content,
                )
                qualification.check_row(trial, row)
                return row
            finally:
                record.release()

    async with asyncio.TaskGroup() as group:
        tasks = [group.create_task(measure(*trial)) for trial in trials]
    rows = tuple(task.result() for task in tasks)
    thresholds = edit.thresholds_of(gen.selection(settings).qualification)
    return OpenAIGenerationReport(
        schema_version=_REPORT_SCHEMA,
        flow="generation",
        provider="openai",
        count_set=pictures,
        set_sha256=pictures.digest(),
        route=qualification.route,
        route_sha256=qualification.route.digest(),
        thresholds=thresholds,
        rows=rows,
        summary=gen.score(pictures, rows, thresholds),
    )
