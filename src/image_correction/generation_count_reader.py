"""Register and score blind generation calls on labelled candidates (R-261).

The sole measured topology is an ENTITY followed by its COUNT, no reference.
All other topologies remain outside this report. The edit reader and its schemas
have no authority here. Labels are PM input and never estimated from words.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Iterator
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal, Self

from pydantic import Field, StrictInt, StrictStr, model_validator

from image_correction import count_qualification as edit
from image_correction.add_counts import COUNT_VALUE_MAX
from image_correction.audit_plan import RequirementStatus
from image_correction.claude_settings import CLAUDE_RUNTIME_REVISION
from image_correction.claude_visual_transport import claude_evaluation_verification_id
from image_correction.config import MAX_COUNT_QUALIFICATION_CASES
from image_correction.contracts import Sha256Digest
from image_correction.count_observation import CountObservation, attested_match, blind_count_status
from image_correction.editor_contracts import ImageMediaType, ImagePayload, ImageRole
from image_correction.generation_count_projection import (
    blind_generation_count_request,
    local_count_candidate_fits,
)
from image_correction.language_fields import CountReading as FieldCountReading
from image_correction.observation_verify import GEN_SCOPED_REVISION
from image_correction.paths import ProjectPathError, ProjectPaths
from image_correction.preservation_calibration import clopper_pearson_upper
from image_correction.verification_contracts import VerificationEvidenceSource
from image_correction.verifier_attestation import verifier_may_attest
from image_correction.visual_verifier import (
    GenerationVerificationProvenance,
    GenerationVerificationRequest,
    VisualVerifier,
    VisualVerifierError,
    generation_prompt_sha256,
    generation_references_sha256,
    generation_requirements_sha256,
    scoped_text,
)
from image_correction.vlm_selection import identity_digest

if TYPE_CHECKING:
    from image_correction.config import (
        GenerationCountProjectionSettings,
        GenerationCountSettings,
        GenerationQualificationSettings,
        ResolvedRuntimeSettings,
        RuntimeSettings,
    )
    from image_correction.openai_generation_count import OpenAIGenerationReport
    from image_correction.visual_verifier import VisualVerifierCall


class Picture(edit._Model):
    case_id: edit.CaseId
    origin: StrictStr = Field(min_length=1)
    image: edit.ImagePath
    sha256: Sha256Digest
    scope: Literal["main_subject", "whole_scene"]
    language: StrictStr
    true_total: StrictInt = Field(ge=1, le=COUNT_VALUE_MAX)
    claims: tuple[edit.ClaimLabel, ...]

    @model_validator(mode="after")
    def check_claims(self) -> Self:
        if not edit.tag_languages((self.language,)):
            raise ValueError("expected a registered language tag")
        required = edit._required_totals("total", self.true_total, 0)
        if sorted(c.expected_total for c in self.claims) != sorted(required):
            raise ValueError("register each valid neighbouring claim and the truth exactly once")
        if (
            len({c.text for c in self.claims}) != len(required)
            or len({c.noun_quote for c in self.claims}) != 1
        ):
            raise ValueError("one noun and distinct claims required")
        for claim in self.claims:
            edit.registered_label(claim, claim.noun_quote, 0)
            if claim.kind != "total":
                raise ValueError("generation measures totals only")
        return self


class PictureSet(edit._Model):
    schema_version: Literal["generation-count-set/1"]
    flow: Literal["generation"]
    set_id: edit.CaseId
    cases: tuple[Picture, ...] = Field(min_length=1, max_length=MAX_COUNT_QUALIFICATION_CASES)

    @model_validator(mode="after")
    def distinct(self) -> Self:
        if len({c.sha256 for c in self.cases}) != len(self.cases) or len(
            {c.case_id for c in self.cases}
        ) != len(self.cases):
            raise ValueError("candidate digests and case ids must be unique")
        return self

    def digest(self) -> str:
        return identity_digest(self.model_dump(mode="json"))


def registered_set(paths: ProjectPaths, name: str) -> PictureSet:
    path = paths.resolve(name, approved_directories=edit.SET_DIRECTORIES, require_exists=True)
    return PictureSet.model_validate(
        edit._read_json(path, limit=edit.MAX_SET_BYTES, label="generation count set")
    )


@dataclass(frozen=True, slots=True)
class MeasuredReading:
    scope: str | None
    required: int
    observed: int | None
    text: str
    entities: tuple[str, ...]
    languages: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class QualifiedGenerationRoute:
    report_sha256: str
    route_sha256: str
    route_kind: str
    provider_id: str
    model_id: str
    planner: tuple[str, str]
    cells: frozenset[tuple[str, frozenset[str], int]]
    flow: Literal["generation"]
    openai_variant_sha256: str | None = None
    openai_manifest_sha256: str | None = None
    projection: bool = False

    def reader_admits(
        self, counter: str, provenance: GenerationVerificationProvenance, kind: str
    ) -> bool:
        return (
            self.flow == "generation"
            and isinstance(provenance, GenerationVerificationProvenance)
            and counter == self.route_kind
            and kind == "total"
            and provenance.prompt_revision == GEN_SCOPED_REVISION
            and provenance.verifier_provider_id == self.provider_id
            and provenance.verifier_model_id == self.model_id
            and self._runtime_admits(provenance)
            and (provenance.planner_provider_id, provenance.planner_model_id) == self.planner
            and provenance.escalation is None
            and provenance.evidence_source is VerificationEvidenceSource.LIVE_SERVICE
            and provenance.references_sha256 == generation_references_sha256(())
        )

    def _runtime_admits(self, provenance: GenerationVerificationProvenance) -> bool:
        if self.route_kind == "openai":
            proof = provenance.openai_count
            return (
                proof is not None
                and proof.projection is self.projection
                and proof.binds(provenance)
                and proof.variant_sha256 == self.openai_variant_sha256
                and proof.manifest_sha256 == self.openai_manifest_sha256
            )
        return provenance.verifier_runtime_revision == (
            None if self.route_kind == "vlm" else CLAUDE_RUNTIME_REVISION
        )

    def covers(self, scope: str, languages: tuple[str, ...], number: int | None) -> bool:
        tags = edit.tag_languages(languages)
        return bool(tags) and type(number) is int and (scope, tags, number) in self.cells

    def admits(
        self, provenance: GenerationVerificationProvenance, readings: tuple[MeasuredReading, ...]
    ) -> bool:
        if not self.reader_admits(self.route_kind, provenance, "total") or len(readings) != 1:
            return False
        row = readings[0]
        if not isinstance(row, MeasuredReading) or row.scope not in ("main_subject", "whole_scene"):
            return False
        if len(row.entities) != 1 or not row.entities[0].strip():
            return False
        return all(
            self.covers(row.scope, row.languages, number) for number in (row.required, row.observed)
        )


def selection(settings: RuntimeSettings) -> GenerationCountSettings:
    block = settings.count_verification
    if block is None or block.generation is None:
        raise ValueError("no generation qualification configured")
    return block.generation


def active_projection(settings: RuntimeSettings) -> GenerationCountProjectionSettings | None:
    count = settings.count_verification
    if count is None or count.generation is None:
        return None
    projection = count.generation.projection
    if projection is None or not projection.enabled:
        return None
    return projection


def validate_selection(settings: RuntimeSettings) -> None:
    from image_correction.generation_verifier_route import named_verifier_refusal

    block = selection(settings)
    planner = settings.requirement_planner
    if (
        planner is None
        or not planner.enabled
        or planner.language_fields.mode != "required"
        or settings.count_verification is None
        or settings.count_verification.enforcement.generation != "qualified_route"
        or (settings.merged_vlm is not None and settings.merged_vlm.mode != "off")
    ):
        raise ValueError("generation count requires standalone planning with required fields")
    verifier = settings.generation_verification
    projection = active_projection(settings)
    if projection is not None:
        pipeline = settings.generation_pipeline
        if (
            projection.provider_id != verifier.provider_id
            or pipeline is None
            or not pipeline.enabled
            or pipeline.acceptance.selection != "automatic"
            or verifier.timeout_seconds * (1 + projection.max_calls_per_job)
            > pipeline.deadlines.verification_seconds
        ):
            raise ValueError("generation projection requires its verifier and spare deadline")
        if projection.provider_id == "local" and block.route == "vlm":
            if verifier.protocol != "observation_first_v1" or not verifier_may_attest(
                verifier.provider_id, verifier.attesting_providers
            ):
                raise ValueError("generation projection needs an attesting local verifier")
            return
        if projection.provider_id == "claude" and (
            settings.claude is None
            or settings.claude.attempts_per_call != 1
            or verifier.transport_error_retries
        ):
            raise ValueError("generation projection requires one Claude transport attempt")
    if block.route != verifier.provider_id:
        raise ValueError("generation count route must match an implemented named generation reader")
    if block.route == "openai":
        from image_correction.openai_generation_count import validate_openai_selection

        validate_openai_selection(settings)
        return
    if settings.named_generation_verification is None:
        raise ValueError("generation count route must match an implemented named generation reader")
    refusal = named_verifier_refusal(
        settings, allow_cloud=settings.policy.allow_cloud, registered=True, bound=True
    )
    if refusal is not None:
        raise ValueError(f"generation qualification refused: {refusal}")


def _planner(settings: RuntimeSettings) -> tuple[str, str]:
    from image_correction.config import _planner_identity

    identity = _planner_identity(settings)
    if identity is None:
        raise ValueError("unbound planner")
    return identity


async def _offline(call: VisualVerifierCall) -> object:
    raise RuntimeError("the offline renderer cannot dispatch")


def _renderer(settings: RuntimeSettings, paths: ProjectPaths) -> VisualVerifier:
    from image_correction.visual_composition import visual_verifier_settings_from_runtime

    return VisualVerifier(
        paths.root,
        visual_verifier_settings_from_runtime(
            settings,
            selection=settings.generation_verification,
            verifier_role="generation_verifier",
        ),
        _offline,
    )


def _request(
    case: Picture,
    claim: edit.ClaimLabel,
    image: ImagePayload,
    planner: tuple[str, str],
    job_id: str,
) -> GenerationVerificationRequest:
    return blind_generation_count_request(
        request_id=f"{job_id}-c0",
        allow_cloud=True,
        original_prompt=claim.text,
        ledger_sha256=identity_digest(
            {"case": case.model_dump(mode="json"), "claim": claim.model_dump(mode="json")}
        ),
        entity_id="subject",
        count_id=edit.REQUIREMENT_ID,
        claim=claim.text,
        noun=claim.noun_quote,
        total=claim.expected_total,
        scope=case.scope,
        image=image,
        planner=planner,
    )


def _contract_digest() -> str:
    """A wire or application-comparison change retires both measured scopes."""
    from hashlib import sha256
    from pathlib import Path

    sources = (
        "requirement_planner",
        "planner_wire_schema",
        "claude_schema",
        "visual_verifier",
        "observation_verify",
        "count_observation",
        "image_transfer",
        "language_fields",
        "requirement_ledger",
        "claude_visual_transport",
        "generation_count_reader",
        "generation_count_projection",
        "generation_acceptance",
        "qwen_client",
    )
    return identity_digest(
        {
            name: sha256(Path(__file__).with_name(name + ".py").read_bytes()).hexdigest()
            for name in sources
        }
    )


def _identity(settings: RuntimeSettings, renderer: VisualVerifier, *, inline: bool = False) -> str:
    """Fingerprint real scoped calls without dispatch, including the output grammar."""
    planner = _planner(settings)
    image = edit._payload(edit._probe_png(0), ImageRole.CANDIDATE, ImageMediaType.PNG, 1, 1)
    probes = []
    for scope in ("main_subject", "whole_scene"):
        # Protocol probes only. No response or measured label is assumed.
        claim = edit.ClaimLabel(
            text=edit._PROBE_CLAIMS["total"],
            kind="total",
            expected_total=2,
            noun_quote=edit._PROBE_ENTITY,
        )
        case = Picture.model_construct(
            scope=scope,
            case_id="probe",
            origin="protocol",
            language="en",
            image="runs/probe.png",
            sha256=image.descriptor.sha256,
            true_total=claim.expected_total,
            claims=(claim,),
        )
        call = renderer.build_generation_call(_request(case, claim, image, planner, "probe"))
        if call.prompt_revision != GEN_SCOPED_REVISION:
            raise ValueError("scoped generation revision mismatch")
        probes.append((call.prompt_revision, call.prompt_sha256))
    selection_row = settings.generation_verification
    identity = {
        "flow": "generation",
        "probes": probes,
        "planner": planner,
        "contract": _contract_digest(),
        "selection": selection_row.model_dump(mode="json"),
    }
    if selection_row.provider_id == "local":
        vision = settings.local_verifier_vision("generation_verifier")
        return identity_digest(identity | {"vision": vision.model_dump(mode="json")})
    claude = settings.claude
    assert claude is not None
    return identity_digest(
        identity
        | {
            "sdk": CLAUDE_RUNTIME_REVISION,
            "exact_candidate": not inline and active_projection(settings) is not None,
            "reader": claude.role_inference.for_role("verification").model_dump(mode="json"),
            "format": claude.effective_response_format_mode("verification"),
            "client": {
                key: edit._json_list(getattr(claude, key)) for key in edit.CLAUDE_ROUTE_FIELDS
            },
        }
    )


class Result(edit._Model):
    request_id: StrictStr
    candidate_sha256: Sha256Digest
    prompt_sha256: Sha256Digest
    scope: Literal["main_subject", "whole_scene"]
    target: StrictInt
    status: RequirementStatus
    observation: CountObservation
    reservation_id: StrictStr
    elapsed: edit.Seconds
    provenance: GenerationVerificationProvenance


class Score(edit._Model):
    images: StrictInt
    positive_hits: StrictInt
    negatives: StrictInt
    false_attestations: StrictInt
    false_upper: edit.UnitFloat
    passed: bool


def score(pictures: PictureSet, rows: tuple[Result, ...], thresholds: edit.Thresholds) -> Score:
    trials = [(case, claim) for case in pictures.cases for claim in case.claims]
    correct = false = negatives = 0
    if len({r.reservation_id for r in rows}) != len(trials):
        raise ValueError("missing or reused generation reservation")
    for (case, claim), row in zip(trials, rows, strict=True):
        if (row.candidate_sha256, row.scope, row.target) != (
            case.sha256,
            case.scope,
            claim.expected_total,
        ):
            raise ValueError("misbound generation trial")
        reading = FieldCountReading("total", row.target, None, "single", False, claim.noun_quote)
        if row.status is not blind_count_status(
            row.observation, claim.text, (claim.noun_quote,), fields=True, reading=reading
        ):
            raise ValueError("stored status differs from application comparison")
        attested = row.status is RequirementStatus.SATISFIED and attested_match(
            claim.text, row.observation, (claim.noun_quote,), fields=True, reading=reading
        )
        if row.status is RequirementStatus.SATISFIED and not attested:
            raise ValueError("inconsistent generation reading")
        if row.target == case.true_total:
            correct += int(attested)
        else:
            negatives += 1
            false += int(attested)
    images = len({case.sha256 for case in pictures.cases})
    return Score(
        images=images,
        positive_hits=correct,
        negatives=negatives,
        false_attestations=false,
        false_upper=clopper_pearson_upper(false, negatives, thresholds.confidence),
        passed=images >= thresholds.min_cases
        and negatives > 0
        and false <= thresholds.max_false_attestations
        and correct / images >= thresholds.min_attested_positive_rate,
    )


class GenerationReport(edit._Model):
    schema_version: Literal["generation-count-qualification/1"]
    flow: Literal["generation"]
    count_set: PictureSet
    set_sha256: Sha256Digest
    route_sha256: Sha256Digest
    thresholds: edit.Thresholds
    share_id: StrictStr | None
    reader_window: StrictStr | None
    model: StrictStr
    provider: StrictStr
    rows: tuple[Result, ...]
    summary: Score

    @model_validator(mode="after")
    def recompute(self) -> Self:
        if (
            self.flow != self.count_set.flow
            or self.set_sha256 != self.count_set.digest()
            or score(self.count_set, self.rows, self.thresholds) != self.summary
        ):
            raise ValueError("generation set or score mismatch")
        return self


def _bound_windows(settings: RuntimeSettings) -> tuple[str, str, int]:
    claude = settings.claude
    assert claude is not None
    roles = claude.escalation.named_primary_roles
    if roles is None or not roles.admits_unregistered:
        raise ValueError("generation qualification requires share admission for blind trials")
    grant = claude.ledger.window_share
    window = claude.ledger.reader_window
    if grant is None or not window:
        raise ValueError("qualification requires a capped share inside the named reader window")
    return window, grant.share_id, grant.max_calls


def _image(
    settings: RuntimeSettings,
    paths: ProjectPaths,
    case: Picture,
    *,
    profile: GenerationQualificationSettings | None = None,
) -> ImagePayload:
    limits = selection(settings).qualification if profile is None else profile
    try:
        image = edit.read_image(
            paths,
            case.image,
            case.sha256,
            ImageRole.CANDIDATE,
            limits.max_image_pixels,
            limits.max_image_bytes,
        )
    except edit.CountQualificationError as error:
        raise ValueError(str(error)) from error
    if settings.generation_verification.provider_id == "local" and not local_count_candidate_fits(
        image, settings.local_verifier_vision("generation_verifier")
    ):
        raise ValueError("local generation count needs an exact candidate transfer")
    return image


def _job(digest: str, index: int) -> str:
    return f"gen-count-{digest}-{index}"


def _bindings(
    request: GenerationVerificationRequest,
    call: VisualVerifierCall,
    provenance: GenerationVerificationProvenance,
    settings: RuntimeSettings,
) -> None:
    selection_row = settings.generation_verification
    if (
        provenance.request_id != request.request_id
        or provenance.candidate_sha256 != request.candidate.descriptor.sha256
        or provenance.ledger_sha256 != request.ledger_sha256
        or provenance.original_prompt_sha256 != generation_prompt_sha256(request.original_prompt)
        or provenance.references_sha256 != generation_references_sha256(())
        or provenance.requirements_sha256
        != generation_requirements_sha256(
            (item.requirement_id, item.kind.value, scoped_text(item.text, item.count_scope))
            for item in request.requirements
        )
        or provenance.prompt_revision != GEN_SCOPED_REVISION
        or provenance.prompt_revision != call.prompt_revision
        or provenance.prompt_sha256 != call.prompt_sha256
        or provenance.verifier_provider_id != selection_row.provider_id
        or provenance.verifier_model_id != selection_row.model_id
        or provenance.verifier_runtime_revision
        != (CLAUDE_RUNTIME_REVISION if selection_row.provider_id == "claude" else None)
        or (provenance.planner_provider_id, provenance.planner_model_id) != _planner(settings)
        or provenance.escalation is not None
        or provenance.evidence_source is not VerificationEvidenceSource.LIVE_SERVICE
    ):
        raise ValueError("wrong generation request, prompt, flow or reader")


def _trials(pictures: PictureSet) -> Iterator[tuple[str, Picture, edit.ClaimLabel]]:
    digest = pictures.digest()
    index = 0
    for picture in pictures.cases:
        for label in picture.claims:
            yield _job(digest, index), picture, label
            index += 1


def verified_generation_route(
    settings: RuntimeSettings, project_paths: ProjectPaths, *, inline: bool = False
) -> QualifiedGenerationRoute:
    validate_selection(settings)
    block = selection(settings)
    profile = block.inline_qualification if inline else block.qualification
    if (
        block.use != "attest"
        or profile is None
        or not profile.report_path
        or not profile.report_sha256
    ):
        raise ValueError("generation use attest requires a pinned report")
    path = project_paths.resolve(
        profile.report_path, approved_directories=edit.REPORT_DIRECTORIES, require_exists=True
    )
    try:
        raw = edit._read_json(path, limit=edit.MAX_REPORT_BYTES, label="generation qualification")
        if identity_digest(raw) != profile.report_sha256:
            raise ValueError("unregistered report")
        if block.route == "openai":
            from image_correction.openai_generation_count import verify_openai_report

            return verify_openai_report(settings, project_paths, raw, profile, inline=inline)
        report = GenerationReport.model_validate(raw)
        renderer = _renderer(settings, project_paths)
        local = block.route == "vlm"
        if local:
            if report.share_id is not None or report.reader_window is not None:
                raise ValueError("local generation qualification has foreign cloud allowance")
        elif (
            settings.claude is None
            or not report.share_id
            or report.reader_window != settings.claude.ledger.reader_window
        ):
            raise ValueError("generation count report has no matching Claude allowance")
        if (
            report.set_sha256 != profile.set_sha256
            or report.thresholds != edit.thresholds_of(profile)
            or not report.summary.passed
            or report.route_sha256 != _identity(settings, renderer, inline=inline)
            or report.model != settings.generation_verification.model_id
            or report.provider != settings.generation_verification.provider_id
        ):
            raise ValueError("failed, stale or misbound generation report")
        measured = set()
        for (job, picture, label), row in zip(_trials(report.count_set), report.rows, strict=True):
            image = _image(settings, project_paths, picture, profile=profile)
            request = _request(picture, label, image, _planner(settings), job)
            call = renderer.build_generation_call(request)
            _bindings(request, call, row.provenance, settings)
            if (
                row.request_id != request.request_id
                or row.prompt_sha256 != call.prompt_sha256
                or row.reservation_id
                != (
                    request.request_id
                    if local
                    else claude_evaluation_verification_id(request.request_id)
                )
            ):
                raise ValueError("wrong generation job binding")
            if (
                label.expected_total == picture.true_total
                and row.status is RequirementStatus.SATISFIED
            ):
                measured.add(
                    (picture.scope, edit.tag_languages((picture.language,)), picture.true_total)
                )
        return QualifiedGenerationRoute(
            profile.report_sha256,
            report.route_sha256,
            block.route,
            report.provider,
            report.model,
            _planner(settings),
            frozenset(measured),
            report.flow,
        )
    except (edit.CountQualificationError, ProjectPathError, VisualVerifierError, OSError) as error:
        raise ValueError("generation count evidence refused") from error


def require_capacity(resolved: ResolvedRuntimeSettings, trials: int) -> None:
    from image_correction.claude_call_ledger import read_capacity_snapshot

    settings = resolved.settings
    claude = settings.claude
    assert claude is not None
    _bound_windows(settings)
    snapshot = read_capacity_snapshot(resolved.project_paths, claude.ledger)
    key = ("evaluation", "verification")
    limit = snapshot.role_ceilings.get(key)
    room = snapshot.share_remaining
    needed = (
        trials
        * claude.attempts_per_call
        * (1 + settings.generation_verification.transport_error_retries)
    )
    if (
        room is None
        or room < needed
        or snapshot.window_remaining is None
        or snapshot.window_remaining < needed
        or snapshot.evaluation_error_stop
        or limit is None
        or limit - snapshot.role_spend.get(key, 0) < needed
    ):
        raise ValueError("qualification cannot fit share, role or reader window")


async def run_generation(
    resolved: ResolvedRuntimeSettings, pictures: PictureSet, *, concurrency: int, confirm_live: bool
) -> GenerationReport | OpenAIGenerationReport:
    from image_correction.claude_call_ledger import (
        ClaudeCallLedger,
        read_capacity_snapshot,
        read_ledger_share_calls,
    )
    from image_correction.generation_verifier_route import (
        GenerationVerifierSession,
        GenerationVerifierSource,
        LocalGenerationVerifierSource,
        NamedClaudeGenerationVerifierSource,
    )
    from image_correction.visual_composition import qwen_visual_verifier_from_settings

    settings = resolved.settings
    paths = resolved.project_paths
    validate_selection(settings)
    block = selection(settings)
    profile = block.qualification
    if (
        confirm_live is not True
        or block.use != "qualify_only"
        or profile.set_sha256 != pictures.digest()
        or type(concurrency) is not int
        or concurrency < 1
    ):
        raise ValueError(
            "live qualification needs confirmation, positive concurrency and registered set"
        )
    if block.route == "openai":
        from image_correction.openai_generation_count import run_openai_generation

        return await run_openai_generation(resolved, pictures, concurrency=concurrency)
    planner = _planner(settings)
    thresholds = edit.thresholds_of(profile)
    renderer = _renderer(settings, paths)
    route = _identity(settings, renderer)
    trials = list(_trials(pictures))
    # Freeze all inputs before admission. Re-read the bytes before each dispatch.
    for job, picture, label in trials:
        request = _request(picture, label, _image(settings, paths, picture), planner, job)
        renderer.build_generation_call(request)
    local = block.route == "vlm"
    source: GenerationVerifierSource
    window = share = ledger_path = transport = None
    verification = settings.generation_verification
    if local:
        verifier, transport = qwen_visual_verifier_from_settings(
            resolved, verifier_role="generation_verifier"
        )
        source = LocalGenerationVerifierSource(
            verifier,
            provider_id=verification.provider_id,
            model_id=verification.model_id,
            attesting_providers=verification.attesting_providers,
            transfers=transport.image_transfers,
        )
    else:
        window, share, _ = _bound_windows(settings)
        require_capacity(resolved, len(trials))
        assert settings.claude is not None
        ledger_path = read_capacity_snapshot(paths, settings.claude.ledger).path
        entries = read_ledger_share_calls(ledger_path, settings.claude.ledger)
        if any(claude_evaluation_verification_id(f"{job}-c0") in entries for job, _, _ in trials):
            raise ValueError("generation trial already reserved, request a reviewed run plan")
        ledger = ClaudeCallLedger(paths, settings.claude.ledger)
        source = NamedClaudeGenerationVerifierSource(resolved, ledger=ledger)
    slots = asyncio.Semaphore(concurrency)

    async def measure(job: str, picture: Picture, label: edit.ClaimLabel) -> Result:
        async with slots:
            request = _request(picture, label, _image(settings, paths, picture), planner, job)
            call = renderer.build_generation_call(request)
            record = source.new_record()
            started = time.monotonic()
            session_args = GenerationVerifierSession(
                job_id=job,
                allow_cloud=not local,
                original_prompt_sha256=generation_prompt_sha256(request.original_prompt),
                record=record,
            )
            if isinstance(source, NamedClaudeGenerationVerifierSource):
                session = source.session(
                    **session_args,
                    expected_requests={request.request_id: request},
                    exact_candidate=active_projection(settings) is not None,
                )
            else:
                session = source.session(**session_args)
            try:
                async with session as verifier:
                    answer = await verifier.verify_generation_live(
                        request, deadline_monotonic=started + verification.timeout_seconds
                    )
            finally:
                record.release()
            if record.calls_dispatched != 1 or record.calls_ok != 1 or record.failures:
                raise ValueError(
                    "generation trial needs one successful call and no failed attempts"
                )
            _bindings(request, call, answer.provenance, settings)
            checks = [
                item for item in answer.payload.checks if item.requirement_id == edit.REQUIREMENT_ID
            ]
            if len(checks) != 1 or checks[0].count is None:
                raise ValueError("generation response missing its count check")
            return Result(
                request_id=request.request_id,
                candidate_sha256=picture.sha256,
                prompt_sha256=call.prompt_sha256,
                scope=picture.scope,
                target=label.expected_total,
                status=checks[0].status,
                observation=checks[0].count,
                reservation_id=request.request_id
                if local
                else claude_evaluation_verification_id(request.request_id),
                elapsed=time.monotonic() - started,
                provenance=answer.provenance,
            )

    try:
        async with asyncio.TaskGroup() as group:
            tasks = [group.create_task(measure(*trial)) for trial in trials]
    finally:
        if transport is not None:
            from image_correction.resources import run_non_abandonable_thread

            await run_non_abandonable_thread(transport.close)
    rows = tuple(task.result() for task in tasks)
    if ledger_path is not None and settings.claude is not None:
        entries = read_ledger_share_calls(ledger_path, settings.claude.ledger)
        if any(entries.get(item.reservation_id) != share for item in rows):
            raise ValueError("generation qualification reservation does not belong to the grant")
    return GenerationReport(
        schema_version="generation-count-qualification/1",
        flow="generation",
        count_set=pictures,
        set_sha256=pictures.digest(),
        route_sha256=route,
        thresholds=thresholds,
        share_id=share,
        reader_window=window,
        model=settings.generation_verification.model_id,
        provider=verification.provider_id,
        rows=rows,
        summary=score(pictures, rows, thresholds),
    )
