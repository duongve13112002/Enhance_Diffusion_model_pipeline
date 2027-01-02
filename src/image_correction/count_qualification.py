"""Count-verifier qualification (R-073, R-253, R-256, R-110; R3-COUNT-VERIFIER-QUAL, -ROUTES).

``count_verification.use: attest`` lets the configured count route's own typed reading skip
the human final count (decision 295 F4, G17). This module measures that reading on a labelled
set the user registers, and binds the gate to the measured result.

Fail-closed allowlist invariant: a route attests a count ONLY when the configured route kind
and identity (for ``vlm``: provider, model, runtime, weights, request parameters and the
rendered prompt fingerprint) equal the route of a loaded, hash-bound report whose set digest
and thresholds equal the profile's, whose rows recompute to a passing run-wide verdict, which
measured the count kind used (``total`` read at V04, ``relative`` at V06), whose qualified
maximum of that kind covers the attested total, and one of whose trials was labelled with
exactly the same language set as the attested reading (decision 317(2), T-LANG-MODEL-FIRST:
the planner's language tags compared by primary subtag, no grammar decides a language).
Anything else (no report, an unreadable or altered report,
another route kind, any differing route field, an escalated or other-revision reading, a
larger total, an unread or unmeasured language set) never attests.

- The set (``count-verifier-set/1``) is the user's: per case a SOURCE and a CANDIDATE image
  with their SHA-256 and true counts, the counted entity text, a language tag and the
  claims. A ``/3`` set registers each claim's label (kind, expected total and the declared
  ``noun_quote`` of the thing counted, decision 637) as user data and the entity as a quote of
  the claim (``ClaimLabel``); a ``/1`` or ``/2`` set carries plain claim
  texts, which no reader labels any more (the grammar is gone, decisions 576, 577), so it is
  refused until it is re-registered as ``/3``. Scoring never reads a claim by grammar (the label
  is the reading). A claim that cannot be labelled refuses the set, and every case probes the
  totals N, N-1 and N+1 of each kind it uses wherever that total is valid. One CANDIDATE
  image belongs to one case (its claims hold every probe of it), so cases count images.
- The runner makes one live call per claim through the configured verifier and decides
  attestation with the F4 functions (``attested_match``; ``relative_attested`` under method B,
  the registered SOURCE count standing in for the SAM count). A false attestation is an
  attested reading of a claim whose total differs from the true count.
- Decision 325: a ``count-verifier-set/2`` case may list counts the user also accepts for an
  ambiguous image (``source_alternatives``, ``candidate_alternatives``). A claim then holds
  at any accepted count, a false attestation is an attested claim that holds at none, an
  exact reading is of any accepted count, and each row of the case records the accepted
  counts its claim held at (``accepted``). A /1 set and its digest are unchanged.
- The report (``count-verifier-qualification/2``) embeds the set, the route identity (its
  ``kind`` first) and the rows; the row flags, the summary with its per-kind breakdown and the
  verdict are recomputed on load. A ``/1`` report (before R3-COUNT-ROUTES) stays readable as a
  ``vlm`` route whose identity is the ``vlm`` part of today's identity.
- ``agreement`` (design 5): no calls. ``combine_agreement`` builds one report from the two
  member reports on the same set (each member's route equal to its configured identity);
  each row stores both member readings and attests only when both are clean typed readings
  of the same count that both satisfy the claim (``agreement_reading``, rule
  ``equal_typed_total_v1``). Members need not pass alone, and a member report never
  qualifies the pair.
- Representativeness limit: each call carries one COUNT row with the claim as the prompt, not
  the production request (ENTITY rows, preservation goals, region scope, references), so the
  measured rate is of that simpler request (``QualificationSummary.measured_request``).
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import math
import os
import re
import secrets
import struct
import time
import unicodedata
import zlib
from collections.abc import Callable, Iterable, Mapping, Sequence
from contextlib import AbstractContextManager
from dataclasses import asdict, dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Annotated, Any, Final, Literal, Protocol, Self

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictFloat,
    StrictInt,
    StrictStr,
    ValidationError,
    field_validator,
    model_validator,
)

from image_correction.add_counts import COUNT_VALUE_MAX
from image_correction.audit_plan import RequirementKind, RequirementStatus
from image_correction.claude_settings import (
    CLAUDE_COUNT_ROLE,
    CLAUDE_COUNT_TRIGGER,
    CLAUDE_PROVIDER_ID,
    CLAUDE_RUNTIME_REVISION,
    CLAUDE_SAM_CONCEPT_ROLE,
)
from image_correction.config import (
    MAX_COUNT_QUALIFICATION_CASES,
    ConfigurationError,
    CountRouteKind,
    CountVerifierQualificationSettings,
    RuntimeSettings,
)
from image_correction.contracts import FrozenJsonMapping, ImageSize, Sha256Digest
from image_correction.count_observation import (
    CountObservation,
    attested_match,
    quotes_bound,
)
from image_correction.count_removal import CountBinding
from image_correction.count_source import SAM_CROSS_CHECK, relative_attested
from image_correction.editor_contracts import (
    ImageDescriptor,
    ImageMediaType,
    ImagePayload,
    ImageRole,
)
from image_correction.gemini_vlm_settings import (
    GEMINI_COUNT_STAGE,
    GEMINI_SAM_CONCEPT_STAGE,
    GEMINI_VLM_RUNTIME_REVISION,
)
from image_correction.image_headers import read_encoded_image_header
from image_correction.immutables import deep_thaw
from image_correction.json_depth import MAX_STORED_JSON_DEPTH, loads_bounded
from image_correction.language_fields import CountReading as FieldCountReading
from image_correction.method_comparison import nearest_rank
from image_correction.observation_verify import (
    COUNT_VERIFY_REVISION,
    SOURCE_COUNT_VERIFY_REVISION,
    EditRevision,
)
from image_correction.openai_vlm_settings import (
    COUNT_STAGE,
    SAM_CONCEPT_STAGE,
    SDK_VERSION,
    CountTrialGrant,
)
from image_correction.paths import ProjectPathError, ProjectPaths
from image_correction.preservation_calibration import clopper_pearson_upper
from image_correction.requirement_ledger import LANGUAGE_TAG_PATTERN
from image_correction.safe_artifact_io import read_at_most
from image_correction.sam3_contracts import SAM_QUERY_MAX_TEXT_CHARACTERS, SamThresholds
from image_correction.sam_count_route import (
    SAM_CONCEPT_REVISION,
    SAM_COUNT_RULE,
    ConceptClient,
    ConceptRefusal,
    ConceptSource,
    SamConceptRecord,
    SamCountExecutor,
    SamCountIdentity,
    SamCountStatus,
    SamImageCount,
    clean_count,
    concept_prompt_sha256,
    concept_source,
    count_on_image,
    english_concept,
    record_sha256,
    sam_reading,
)
from image_correction.verification_contracts import (
    OpenAIEditCountEvidence,
    VerificationEvidenceSource,
    VerificationReport,
)
from image_correction.visual_verifier import (
    VerificationCountReading,
    VerificationCountSource,
    VerificationRequirementInput,
    VisualVerificationRequest,
    VisualVerifierError,
    generation_prompt_sha256,
    observation_prompt,
)
from image_correction.vlm_provider_ids import (
    LEGACY_PROVIDER_ALIASES,
    PROVIDER_CLAUDE,
    PROVIDER_GEMINI,
    PROVIDER_LOCAL,
    PROVIDER_OPENAI,
    same_provider,
)
from image_correction.vlm_selection import identity_digest

SET_SCHEMA: Final = "count-verifier-set/1"
# Protocol-bound: a set with accepted alternative counts (decision 325); a /1 set has none.
SET_SCHEMA_ALTERNATIVES: Final = "count-verifier-set/2"
# Protocol-bound: a set whose claims carry their registered label (kind and expected total) as
# user-registered data, so no reader of any language labels a claim (T-LANG-MODEL-FIRST G2).
SET_SCHEMA_LABELLED: Final = "count-verifier-set/3"
REPORT_SCHEMA: Final = "count-verifier-qualification/2"
# Protocol-bound: the report before route kinds (R3-COUNT-VERIFIER-QUAL), read as route vlm.
REPORT_SCHEMA_V1: Final = "count-verifier-qualification/1"
# Protocol-bound: the route kinds a /2 report may name (``count_verification.route``).
REPORT_ROUTE_KINDS: Final[tuple[CountRouteKind, ...]] = (
    "vlm",
    "claude",
    "gemini",
    "openai",
    "sam",
    "agreement",
)
# Protocol-bound: a set digest of all zeros names no registered set (the example's value).
UNREGISTERED_SHA256: Final = "0" * 64
# Protocol-bound parser limits (they bound what the loader reads into memory and never change
# spend, a route or a pass rule): a set and a report are bounded JSON records.
MAX_SET_BYTES: Final = 8 * 1024 * 1024
MAX_REPORT_BYTES: Final = 64 * 1024 * 1024
# Protocol-bound record shape: the claims one case lists and the alternative counts one claim
# accepts are bounded lists of a set file; a larger set is refused, a smaller one is not padded.
MAX_CLAIMS_PER_CASE: Final = 16
MAX_ALTERNATIVE_COUNTS: Final = 16
# Protocol-bound report size accounting (a set is refused when its report could exceed
# MAX_REPORT_BYTES): the bytes of one row without its claim, case id and language (pinned
# by a test on the longest value of every field), and the room kept for the route, the
# thresholds and the summary; the route alone is bounded before any call. They are derived
# from the record layout, not chosen: a deployment cannot change them without a new schema.
ROW_FIXED_BYTES: Final = 6144
# An OpenAI row adds one ASCII request ID and bounded SHA-256 fields plus JSON field names.
OPENAI_PROOF_ROW_BYTES: Final = 1024
REPORT_RESERVE_BYTES: Final = 1024 * 1024
MAX_ROUTE_BYTES: Final = 256 * 1024
# Protocol-bound project areas: set images, the set file, and reports (containment roots, not
# a choice; a path outside them is refused).
IMAGE_DIRECTORIES: Final = frozenset({"data", "runs"})
SET_DIRECTORIES: Final = frozenset({"configs", "data", "runs"})
REPORT_DIRECTORIES: Final = frozenset({"runs"})
# Protocol-bound: the single COUNT row of a qualification call.
REQUIREMENT_ID: Final = "count"
# Safety-bound: libm may differ by an ulp when the stored bound is re-derived on another OS.
_BOUND_TOLERANCE: Final = 1e-9

CountKind = Literal["total", "relative"]
# Protocol-bound: the routes whose reading is one verifier call (``CountReading`` admission).
VERIFIER_CALL_ROUTES: Final = frozenset({"vlm", "claude", "gemini", "openai"})
# Protocol-bound: the routes that read through a labelled, ledger-budgeted CLOUD call.
CLOUD_CALL_ROUTES: Final = frozenset({"claude", "gemini", "openai"})
# The F4 prompt revision of each kind: a total is attested from a V04 call, a relative COUNT
# or a T2 removal from a V06 call (both SOURCE rows, wire-identical, research question 3).
KIND_REVISIONS: Final[Mapping[str, EditRevision]] = MappingProxyType(
    {"total": COUNT_VERIFY_REVISION, "relative": SOURCE_COUNT_VERIFY_REVISION}
)
# The ``sam`` route reads both kinds by its count rule (design 4), not by a VLM prompt.
SAM_KIND_REVISIONS: Final[Mapping[str, str]] = MappingProxyType(
    {"total": SAM_COUNT_RULE, "relative": SAM_COUNT_RULE}
)
# Protocol-bound: the sam outcomes that are a failed call (the run cannot pass), not a
# measured reading of the route: the VLM concept call or the SAM call did not answer, or
# answered from another identity.
SAM_FAILED_CALLS: Final = frozenset(
    {"sam_concept_vlm_failed", "sam_failed", "sam_unavailable", "provenance_mismatch"}
)
# Protocol-bound: the agreement rule (design 5): both members clean, typed and equal.
AGREEMENT_RULE: Final = "equal_typed_total_v1"
AGREEMENT_KIND_REVISIONS: Final[Mapping[str, str]] = MappingProxyType(
    {"total": AGREEMENT_RULE, "relative": AGREEMENT_RULE}
)
# Protocol-bound: the error code of an agreement row when a member's call failed (each
# member's own code stays in its reading).
AGREEMENT_MEMBER_FAILED: Final = "agreement_member_call_failed"
# How independent the two members' readings are (decision 318, Q-N4): ``shared_translation``
# when the sam member's English concept is written by the same VLM as the vlm member.
AgreementIndependence = Literal["independent", "shared_translation"]
MemberKind = Literal["vlm", "claude", "sam"]
# Route identity allowlist: every vision field that changes what the verifier reads, and the
# compute path (offload, split, strategy and device selection), since kernels and reduction
# order may move a reading near the boundary: a report qualified on one compute path does not
# carry over to another. Ports, URLs, timeouts, paths and the gateway are plumbing.
ROUTE_VISION_FIELDS: Final = (
    "runtime",
    "deployment_mode",
    "model_alias",
    "required_weight_format",
    "required_quantization_bits",
    "quantization_variant",
    "weight_quantization",
    "artifact_repository",
    "artifact_revision",
    "gguf_filename",
    "gguf_sha256",
    "mmproj_filename",
    "mmproj_sha256",
    "runtime_os",
    "runtime_architecture",
    "runtime_accelerator",
    "runtime_distribution",
    "runtime_release",
    "runtime_revision",
    "placement",
    "server_reasoning",
    "server_reasoning_budget_tokens",
    "structured_output",
    "context_size",
    "server_parallel_slots",
    "image_min_tokens",
    "image_max_tokens",
    "image_transfer",
    "mmproj_offload",
    "server_gpu_layers",
    "server_split_mode",
    "server_strategy",
    "server_tensor_split",
    "server_device",
    "server_gpu_devices",
    "server_main_gpu",
)
# Route identity allowlist of the claude counter: every Claude client setting that changes
# what the model reads or answers (output budget, sampling, response format, prompt and image
# bounds, inference location, the capability snapshot that bounds image normalisation) plus the
# count role's ``inference`` row (thinking, effort). Budgets, timeouts, retries, the key file and
# the base URL are plumbing.
CLAUDE_ROUTE_FIELDS: Final = (
    "max_output_tokens",
    "sampling_temperature",
    "response_format_mode",
    "max_prompt_bytes",
    "max_images",
    "max_total_image_bytes",
    "image_transfer",
    "inference_geo",
    "capability_snapshot_sha256",
)
# Route identity allowlist of a Claude SAM-concept translator: the text-only subset of
# ``CLAUDE_ROUTE_FIELDS`` (no image bounds: only the ENTITY text is sent) plus the
# ``sam_concept`` role's ``inference`` row. One rule for both cloud identities (decision 564): a
# client setting is named when a different value can change a row, which includes the bound above
# which a reply is refused (``max_response_bytes``); budgets, timeouts, retries, the key file and
# the base URL are plumbing. ``CLAUDE_ROUTE_FIELDS`` (the count reader, other pins) is unchanged.
CLAUDE_CONCEPT_FIELDS: Final = (
    "max_output_tokens",
    "sampling_temperature",
    "response_format_mode",
    "max_prompt_bytes",
    "max_response_bytes",
    "inference_geo",
    "capability_snapshot_sha256",
)
# Protocol-bound: the label of a qualification job's original-prompt identity.
CONCEPT_JOB_LABEL: Final = "sam-concept-qualification"
# Artifact-bound fixed probe of the prompt fingerprint: a change to any rendered text changes
# the fingerprint, and so the route. The two strings are rendered into the probe prompt as data
# (nothing reads them: no claim grammar is left), but their bytes are part of the fingerprint
# every existing qualification report binds, so changing them requalifies every route.
_PROBE_ENTITY: Final = "cups"
_PROBE_CLAIMS: Final[Mapping[str, str]] = MappingProxyType(
    {"total": "2 cups", "relative": "add 1 more cups"}
)

CaseId = Annotated[StrictStr, Field(pattern=r"^[a-z0-9][a-z0-9._-]{0,63}$")]
# POSIX project-relative path under data/ or runs/: no backslash, drive, dot segment or
# hidden name, so one spelling resolves alike on Windows and Linux.
ImagePath = Annotated[
    StrictStr,
    Field(
        max_length=512,
        pattern=r"^(?:data|runs)(?:/[A-Za-z0-9_-][A-Za-z0-9._-]*)+$",
    ),
]
ClaimText = Annotated[StrictStr, Field(min_length=1, max_length=512)]
TrueCount = Annotated[StrictInt, Field(ge=0, le=COUNT_VALUE_MAX)]
AlternativeCounts = Annotated[
    tuple[TrueCount, ...], Field(min_length=1, max_length=MAX_ALTERNATIVE_COUNTS)
]
ErrorCode = Annotated[StrictStr, Field(pattern=r"^[a-z0-9_]{1,64}$")]
Seconds = Annotated[StrictFloat, Field(ge=0.0, allow_inf_nan=False)]
UnitFloat = Annotated[StrictFloat, Field(ge=0.0, le=1.0, allow_inf_nan=False)]


class CountQualificationError(Exception):
    """The set, run or report cannot qualify the route; the message names the precondition."""


class CountRouteStopError(Exception):
    """A route refused a call before dispatch (a paid budget); the run stops with no report.

    Pre-mortem Flaw 4: a refused paid call is never a failed row of a partial report.
    """


class _Model(BaseModel):
    # Not model-strict: tuples and enums are read back from JSON; scalars are strict per field.
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)


def noun_quote_problem(value: str) -> str | None:
    """Why ``value`` is not a well-formed declared noun quote, else ``None`` (structure only).

    Stripped and non-blank, already NFC (the declared bytes are the bound quote, so no
    normalization can make two registrations of one noun differ), no Unicode category ``C*``
    character (control, format, surrogate, private use, unassigned) and no leading combining
    mark (a quote never starts inside another character's combining sequence).
    """

    if not value or value != value.strip():
        return "must be non-blank without surrounding whitespace"
    if unicodedata.normalize("NFC", value) != value:
        return "must be NFC-normalized"
    if any(unicodedata.category(character).startswith("C") for character in value):
        return "holds a control, format, surrogate or unassigned character"
    if unicodedata.combining(value[0]):
        return "starts with a combining mark"
    return None


def noun_occurrences(text: str, noun: str) -> tuple[int, ...]:
    """Every start of ``noun`` in ``text`` after NFC normalization of both, overlaps included.

    The scan advances one code point after each hit, so ``aa`` occurs twice in ``aaa``. No case,
    compatibility (NFKC), accent or space folding: only canonical equivalence is accepted.
    """

    folded = unicodedata.normalize("NFC", text)
    needle = unicodedata.normalize("NFC", noun)
    starts: list[int] = []
    at = folded.find(needle) if needle else -1
    while at >= 0:
        starts.append(at)
        at = folded.find(needle, at + 1)
    return tuple(starts)


def noun_binding_problem(text: str, noun: str) -> str | None:
    """Why ``noun`` is not bound to exactly one place of the claim ``text``, else ``None``."""

    starts = noun_occurrences(text, noun)
    if not starts:
        return "does not occur in the claim (exact NFC)"
    folded = unicodedata.normalize("NFC", text)
    width = len(unicodedata.normalize("NFC", noun))
    for start in starts:
        end = start + width
        # A match that ends inside a combining sequence quotes part of a character.
        if end < len(folded) and unicodedata.combining(folded[end]):
            return "ends inside a combining sequence of the claim"
    if len(starts) > 1:
        return f"is ambiguous: it occurs {len(starts)} times in the claim"
    return None


class ClaimLabel(_Model):
    """One claim of a /3 set with its registered truth (user data, digest-bound).

    ``kind`` says whether the claim states a total or a change against SOURCE, and
    ``expected_total`` is the total of the CANDIDATE it asks for (for a change, SOURCE plus the
    change). The claim text must hold the case's entity as a quote (``quotes_bound``).

    ``noun_quote`` (decision 637) is the registrant's declared quote of the thing the claim
    counts: required, digest-bound with the set, and the only noun a qualification reading
    carries. It is never derived from ``entity``, the claim text or the registered truth. Its
    shape is checked here; ``registered_label`` requires exactly one exact NFC occurrence.
    """

    text: ClaimText
    kind: CountKind
    expected_total: StrictInt = Field(ge=1, le=COUNT_VALUE_MAX)
    noun_quote: ClaimText

    @field_validator("noun_quote")
    @classmethod
    def require_exact_noun_quote(cls, value: str) -> str:
        problem = noun_quote_problem(value)
        if problem is not None:
            raise ValueError(f"noun_quote {problem}")
        return value


_LANGUAGE_TAG: Final = re.compile(LANGUAGE_TAG_PATTERN)


def primary_subtag(tag: str) -> str:
    """The casefolded primary subtag of a BCP 47 tag: its structure, not a language list."""

    return tag.split("-", 1)[0].casefold()


def tag_languages(tags: Iterable[str]) -> frozenset[str]:
    """The language set a list of BCP 47 tags names, by primary subtag.

    A tag comes from the planner or from a labelled case, never from reading a text. No tag, or any
    tag that is not a well-formed tag, gives the empty set, which lies in no qualification (fail
    closed); ``en-GB`` and ``en`` name the same language, ``und`` only itself.
    """

    values = tuple(tags)
    if not values or not all(
        isinstance(tag, str) and _LANGUAGE_TAG.fullmatch(tag) for tag in values
    ):
        return frozenset()
    return frozenset(primary_subtag(tag) for tag in values)


@dataclass(frozen=True, slots=True)
class Trial:
    """One labelled probe: a claim the application read, against the case's true counts."""

    case_id: str
    index: int
    language: str
    entity: str
    claim: str
    kind: CountKind
    expected_total: int
    true_total: int
    source_total: int
    # The CANDIDATE image read: the summary counts distinct images by this digest.
    candidate_sha256: str
    # Decision 637: the claim's registered ``noun_quote``; required, never filled from ``entity``.
    noun: str
    # Decision 325: the case's accepted alternative counts (none on an unambiguous case).
    source_alternatives: tuple[int, ...] = ()
    candidate_alternatives: tuple[int, ...] = ()

    @property
    def ambiguous(self) -> bool:
        return bool(self.source_alternatives or self.candidate_alternatives)

    @property
    def languages(self) -> frozenset[str]:
        """The language set the case was labelled with (its tag's primary subtag)."""

        return tag_languages((self.language,))

    @property
    def reading(self) -> FieldCountReading:
        """The registered label as the checked reading the production F4 functions consume.

        A total reads as a total of ``expected_total`` single things; a change as the added or
        removed amount against SOURCE. It is registered data, never a reading of the claim text
        at scoring time; its noun is the claim's declared ``noun_quote`` (decision 637).
        """

        if self.kind == "total":
            return FieldCountReading(
                "total", self.expected_total, None, "single", False, noun=self.noun
            )
        change = self.expected_total - self.source_total
        basis = "added" if change > 0 else "removed"
        return FieldCountReading(basis, abs(change), None, "single", False, noun=self.noun)

    @property
    def accepted_sources(self) -> tuple[int, ...]:
        return (self.source_total, *self.source_alternatives)

    @property
    def accepted_candidates(self) -> tuple[int, ...]:
        return (self.true_total, *self.candidate_alternatives)

    def held_at(self) -> tuple[int | None, int] | None:
        """The accepted ``(SOURCE, CANDIDATE)`` counts the claim holds at, else ``None``.

        A total holds when it is an accepted CANDIDATE count (no SOURCE). A relative claim
        holds when an accepted SOURCE count plus the claim's change is an accepted CANDIDATE
        count; the registered SOURCE count is tried first, then the alternatives in order.
        """

        if self.kind == "total":
            held = self.expected_total in self.accepted_candidates
            return (None, self.expected_total) if held else None
        change = self.expected_total - self.source_total
        for source in self.accepted_sources:
            if source + change in self.accepted_candidates:
                return source, source + change
        return None

    @property
    def positive(self) -> bool:
        return self.held_at() is not None


def registered_label(label: ClaimLabel, entity: str, source_total: int) -> tuple[CountKind, int]:
    """The kind and expected total a /3 claim registers, checked structurally, else ``ValueError``.

    No reader decides: the user registered the label. Only structure is checked: the claim holds
    the case's entity as a quote, its declared ``noun_quote`` occurs exactly once (exact NFC), and
    a change needs a SOURCE of at least one and a total other than SOURCE (a claim never names M
    itself).
    """

    if not quotes_bound(label.text, (entity,)):
        raise ValueError(f"claim {label.text!r} does not quote the entity {entity!r}")
    problem = noun_binding_problem(label.text, label.noun_quote)
    if problem is not None:
        raise ValueError(f"claim {label.text!r} noun_quote {label.noun_quote!r} {problem}")
    if label.kind == "relative" and (source_total < 1 or label.expected_total == source_total):
        raise ValueError(
            f"relative claim {label.text!r} needs source_count >= 1 and a total other than it"
        )
    return label.kind, label.expected_total


def _required_totals(kind: CountKind, true_total: int, source_total: int) -> set[int]:
    # N, N-1 and N+1 wherever valid: a total is 1..999; a relative claim never names M itself.
    return {
        value
        for value in (true_total - 1, true_total, true_total + 1)
        if 1 <= value <= COUNT_VALUE_MAX and (kind == "total" or value != source_total)
    }


class CountCase(_Model):
    """One labelled case: a SOURCE and a CANDIDATE image with their true counts and claims."""

    case_id: CaseId
    language: StrictStr
    # A verbatim entity is itself the SAM concept phrase, so it shares the SamQuery text width
    # (``sam_count_route.CONCEPT_MAX_CHARACTERS`` is this constant).
    entity: Annotated[StrictStr, Field(min_length=1, max_length=SAM_QUERY_MAX_TEXT_CHARACTERS)]
    source_image: ImagePath
    source_sha256: Sha256Digest
    source_count: StrictInt = Field(ge=0, le=COUNT_VALUE_MAX)
    candidate_image: ImagePath
    candidate_sha256: Sha256Digest
    candidate_count: StrictInt = Field(ge=0, le=COUNT_VALUE_MAX)
    # A /1 or /2 set carries plain claim texts (labelled by the legacy grammar at load); a /3 set
    # carries ``ClaimLabel`` objects (labelled by the registered data). The set checks the form.
    claims: Annotated[
        tuple[ClaimText | ClaimLabel, ...], Field(min_length=1, max_length=MAX_CLAIMS_PER_CASE)
    ]
    # Decision 325: counts the user also accepts for an ambiguous image, ascending and without
    # the registered count (which stays the case's count); only a /2 set carries them.
    source_alternatives: AlternativeCounts | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    candidate_alternatives: AlternativeCounts | None = Field(
        default=None, exclude_if=lambda value: value is None
    )

    @field_validator("language")
    @classmethod
    def require_language_tag(cls, value: str) -> str:
        if not tag_languages((value,)):
            raise ValueError(f"language {value!r} is not a well-formed language tag")
        return value

    @field_validator("entity")
    @classmethod
    def require_trimmed_entity(cls, value: str) -> str:
        if value != value.strip() or not value:
            raise ValueError("entity text must be non-blank without surrounding whitespace")
        return value

    @field_validator("claims")
    @classmethod
    def require_trimmed_unique_claims(
        cls, value: tuple[str | ClaimLabel, ...]
    ) -> tuple[str | ClaimLabel, ...]:
        texts = [item if isinstance(item, str) else item.text for item in value]
        if any(item != item.strip() or not item for item in texts):
            raise ValueError("claims must be non-blank without surrounding whitespace")
        if len(texts) != len(set(texts)):
            raise ValueError("claims of one case must be unique")
        if len({isinstance(item, str) for item in value}) != 1:
            raise ValueError("a case's claims are all texts or all labelled claims")
        return value

    @model_validator(mode="after")
    def validate_case(self) -> Self:
        for name in ("source_sha256", "candidate_sha256"):
            if getattr(self, name) == UNREGISTERED_SHA256:
                raise ValueError(f"case {self.case_id} {name} is not registered (all zeros)")
        if self.source_sha256 == self.candidate_sha256 or self.source_image == self.candidate_image:
            raise ValueError(f"case {self.case_id} needs distinct SOURCE and CANDIDATE images")
        for side, registered, alternatives in (
            ("source", self.source_count, self.source_alternatives),
            ("candidate", self.candidate_count, self.candidate_alternatives),
        ):
            if alternatives is None:
                continue
            if list(alternatives) != sorted(set(alternatives)):
                raise ValueError(
                    f"case {self.case_id} {side}_alternatives must be distinct and ascending"
                )
            if registered in alternatives:
                raise ValueError(
                    f"case {self.case_id} {side}_alternatives repeat {side}_count "
                    "(the registered count is always accepted; list only the others)"
                )
        case_trials(self)
        return self


def case_trials(case: CountCase) -> tuple[Trial, ...]:
    """Read every claim of ``case`` and require the N, N-1, N+1 probes of each kind it uses."""

    trials: list[Trial] = []
    for index, item in enumerate(case.claims):
        try:
            if isinstance(item, ClaimLabel):
                claim = item.text
                noun = item.noun_quote
                kind, expected = registered_label(item, case.entity, case.source_count)
            else:
                # The grammar that labelled a plain claim text is gone (decisions 576, 577): the
                # user registers each claim's kind and total as a /3 label.
                raise ValueError(
                    f"claim {item!r} is a plain text; register it as a labelled claim "
                    f"({SET_SCHEMA_LABELLED})"
                )
        except ValueError as error:
            raise ValueError(f"case {case.case_id}: {error}") from None
        trials.append(
            Trial(
                case_id=case.case_id,
                index=index,
                language=case.language,
                entity=case.entity,
                claim=claim,
                kind=kind,
                expected_total=expected,
                true_total=case.candidate_count,
                source_total=case.source_count,
                candidate_sha256=case.candidate_sha256,
                noun=noun,
                source_alternatives=case.source_alternatives or (),
                candidate_alternatives=case.candidate_alternatives or (),
            )
        )
    for kind in sorted({item.kind for item in trials}):
        probed = {item.expected_total for item in trials if item.kind == kind}
        missing = _required_totals(kind, case.candidate_count, case.source_count) - probed
        if missing:
            raise ValueError(
                f"case {case.case_id} {kind} claims miss the totals {sorted(missing)} "
                "(N, N-1 and N+1 wherever valid)"
            )
    return tuple(trials)


class CountVerifierSet(_Model):
    """The labelled count set the user registers by its digest before any run."""

    schema_version: Literal["count-verifier-set/1", "count-verifier-set/2", "count-verifier-set/3"]
    set_id: CaseId
    cases: Annotated[
        tuple[CountCase, ...], Field(min_length=1, max_length=MAX_COUNT_QUALIFICATION_CASES)
    ]

    @model_validator(mode="after")
    def validate_cases(self) -> Self:
        case_ids = [case.case_id for case in self.cases]
        if len(case_ids) != len(set(case_ids)):
            raise ValueError("case ids must be unique")
        # One form per set: a /1 set (and its digest) stays unchanged.
        alternatives = any(
            case.source_alternatives or case.candidate_alternatives for case in self.cases
        )
        if self.schema_version != SET_SCHEMA_LABELLED and alternatives != (
            self.schema_version == SET_SCHEMA_ALTERNATIVES
        ):
            raise ValueError(
                f"a {SET_SCHEMA_ALTERNATIVES} set carries accepted alternative counts and a "
                f"{SET_SCHEMA} set none (decision 325)"
            )
        labelled = [isinstance(claim, ClaimLabel) for case in self.cases for claim in case.claims]
        if any(labelled) != (self.schema_version == SET_SCHEMA_LABELLED) or (
            self.schema_version == SET_SCHEMA_LABELLED and not all(labelled)
        ):
            raise ValueError(
                f"a {SET_SCHEMA_LABELLED} set carries labelled claims only and an earlier set "
                "plain claim texts only (the label is registered data)"
            )
        digests: dict[str, str] = {}
        spellings: dict[str, str] = {}
        candidates: dict[str, str] = {}
        for case in self.cases:
            # Decision 309: one CANDIDATE image per case, by digest (any path, any SOURCE),
            # so the case count is the image count; more claims of it go in the same case.
            first = candidates.setdefault(case.candidate_sha256, case.case_id)
            if first != case.case_id:
                raise ValueError(
                    f"cases {first} and {case.case_id} register one CANDIDATE image "
                    "(one image per case; put every claim of it in one case)"
                )
            for path, digest in (
                (case.source_image, case.source_sha256),
                (case.candidate_image, case.candidate_sha256),
            ):
                if digests.setdefault(path, digest) != digest:
                    raise ValueError(f"image {path} is registered with two digests")
                # A case-insensitive file system reads both spellings as one file.
                if spellings.setdefault(path.casefold(), path) != path:
                    raise ValueError(f"image paths {path} and {spellings[path.casefold()]} collide")
        document = self.model_dump(mode="json")
        defect = _json_defect(document)
        if defect is not None:
            raise ValueError(f"set text at {defect} is not UTF-8 (a lone surrogate)")
        bound = report_bytes_bound(document, self.trials())
        if bound > MAX_REPORT_BYTES:
            raise ValueError(
                f"the set's report could reach {bound} bytes, over the {MAX_REPORT_BYTES}-byte "
                "report bound; split the set or shorten its claims"
            )
        return self

    def trials(self) -> tuple[Trial, ...]:
        return tuple(trial for case in self.cases for trial in case_trials(case))


def _report_text(document: Any) -> str:
    # The report's one serialization (LF, sorted keys, two-space indent, UTF-8 text).
    return json.dumps(document, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False)


def _text_bytes(value: str) -> int:
    return len(json.dumps(value, ensure_ascii=False).encode("utf-8"))


def report_bytes_bound(set_document: Mapping[str, Any], trials: Iterable[Trial]) -> int:
    """An upper bound of the report's bytes for this set, before any call.

    The embedded set is measured exactly at its report indentation; each row is at most
    ``ROW_FIXED_BYTES`` plus its own texts; ``REPORT_RESERVE_BYTES`` holds the rest (the route
    is refused above ``MAX_ROUTE_BYTES`` before any call).
    """

    embedded = len(_report_text({"count_set": set_document}).encode("utf-8"))
    rows = sum(
        ROW_FIXED_BYTES
        + _text_bytes(trial.claim)
        + _text_bytes(trial.noun)
        + _text_bytes(trial.case_id)
        + _text_bytes(trial.language)
        for trial in trials
    )
    return embedded + rows + REPORT_RESERVE_BYTES


def set_digest(count_set: CountVerifierSet) -> str:
    """The canonical digest the profile pins (``count_verification.qualification.set_sha256``)."""

    return identity_digest(count_set.model_dump(mode="json"))


def source_set(count_set: CountVerifierSet) -> CountVerifierSet:
    """Decision 326: the set a ``/2`` or ``/3`` set was built from: the same document without its
    accepted alternatives (a ``/2`` set reads as its ``/1`` source, a ``/3`` set stays ``/3``). A
    ``/1`` set is its own source."""

    if count_set.schema_version == SET_SCHEMA:
        return count_set
    document = count_set.model_dump(mode="json")
    if count_set.schema_version == SET_SCHEMA_ALTERNATIVES:
        document["schema_version"] = SET_SCHEMA
    for case in document["cases"]:
        case.pop("source_alternatives", None)
        case.pop("candidate_alternatives", None)
    return CountVerifierSet.model_validate(document)


def _no_duplicates(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    document: dict[str, Any] = {}
    for key, value in pairs:
        if key in document:
            raise ValueError("duplicate key")
        document[key] = value
    return document


def _no_constant(_name: str) -> Any:
    raise ValueError("non-finite number")


def _utf8(text: str) -> bool:
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def _dotted(path: tuple[str, ...]) -> str:
    # Printable on any stream: a lone surrogate in a key shows as its escape.
    return ".".join(part.encode("utf-8", "backslashreplace").decode() for part in path) or (
        "document"
    )


def _json_defect(value: Any, path: tuple[str, ...] = ()) -> str | None:
    """The dotted path of the first non-finite number (``1e999`` parses as infinity) or text
    that is not UTF-8 (a lone surrogate escape), which the canonical digest cannot encode."""

    if isinstance(value, float):
        return None if math.isfinite(value) else _dotted(path)
    if isinstance(value, str):
        return None if _utf8(value) else _dotted(path)
    if isinstance(value, Mapping):
        for key, item in value.items():
            text = str(key)
            if not _utf8(text):
                return _dotted((*path, text))
            found = _json_defect(item, (*path, text))
            if found is not None:
                return found
    elif isinstance(value, list | tuple):
        for index, item in enumerate(value):
            found = _json_defect(item, (*path, str(index)))
            if found is not None:
                return found
    return None


def _read_json(path: Path, *, limit: int, label: str) -> Any:
    try:
        with path.open("rb") as handle:
            data = read_at_most(handle, limit + 1)
    except OSError as error:
        raise CountQualificationError(f"{label} could not be read") from error
    if len(data) > limit:
        raise CountQualificationError(f"{label} exceeds the size bound")
    try:
        document = loads_bounded(
            data,
            max_depth=MAX_STORED_JSON_DEPTH,
            object_pairs_hook=_no_duplicates,
            parse_constant=_no_constant,
        )
    except ValueError as error:
        raise CountQualificationError(
            f"{label} is not strict JSON (duplicate key, non-finite number, depth or encoding)"
        ) from error
    defect = _json_defect(document)
    if defect is not None:
        raise CountQualificationError(
            f"{label} is not strict JSON: a non-finite number or a text that is not UTF-8 "
            f"(a lone surrogate) at {defect}"
        )
    return document


def _invalid(label: str, error: ValidationError) -> CountQualificationError:
    first = error.errors(include_input=False)[0]
    where = ".".join(str(part) for part in first["loc"]) or "document"
    return CountQualificationError(
        f"{label} is invalid ({error.error_count()} error(s)); first at {where}: {first['msg']}"
    )


def load_set(project_paths: ProjectPaths, candidate: str | Path) -> CountVerifierSet:
    """Read a labelled set under configs/, data/ or runs/; every refusal names its cause."""

    try:
        path = project_paths.resolve(
            candidate, approved_directories=SET_DIRECTORIES, require_exists=True
        )
    except ProjectPathError as error:
        raise CountQualificationError(f"count set path is refused: {error}") from error
    document = _read_json(path, limit=MAX_SET_BYTES, label="count set")
    try:
        return CountVerifierSet.model_validate(document)
    except ValidationError as error:
        raise _invalid("count set", error) from None


class SamCountReading(_Model):
    """One image's SAM count of the trial's concept (``sam-count-v1``, compact)."""

    status: SamCountStatus
    count: StrictInt | None = Field(ge=0, le=COUNT_VALUE_MAX)
    response_sha256: Sha256Digest | None


class SamTrialReading(_Model):
    """The ``sam`` route's reading of one trial: the English concept and the counts.

    ``concept_sha256`` binds the full ``sam-concept-v1`` record (entity text, languages,
    translator identity digest, prompt and response digests); ``candidate`` and ``source``
    are absent when no SAM query was made (a refused concept, or a total's SOURCE).
    """

    concept_sha256: Sha256Digest
    concept_source: ConceptSource
    # The SamQuery text width, which ``concept_phrase`` admits (``CONCEPT_MAX_CHARACTERS``).
    phrase: StrictStr | None = Field(max_length=SAM_QUERY_MAX_TEXT_CHARACTERS)
    concept_refusal: ConceptRefusal | None
    candidate: SamCountReading | None
    source: SamCountReading | None


class MemberReading(_Model):
    """One agreement member's reading of a trial (its row in its own report, compact)."""

    kind: MemberKind
    outcome: Literal["answered", "call_failed"]
    error_code: ErrorCode | None
    prompt_sha256: Sha256Digest | None
    status: RequirementStatus | None
    count: CountObservation | None
    latency_seconds: Seconds
    sam: SamTrialReading | None = Field(default=None, exclude_if=lambda value: value is None)


class AgreementReading(_Model):
    """Both members' readings of one trial, in the route's sorted member order."""

    members: tuple[MemberReading, MemberReading]


class AgreementMemberReport(_Model):
    """A member report a combined agreement report was built from."""

    kind: MemberKind
    report_sha256: Sha256Digest
    route_sha256: Sha256Digest


class RescoredFrom(_Model):
    """Decision 326: the report whose readings a rescored report reuses, with no call.

    ``set_sha256`` is that report's set: the rescored report's own set with its accepted
    alternatives removed (``source_set``) must have exactly this digest, so the readings were
    measured on the same cases, images, claims and languages.
    """

    # POSIX project-relative under runs/, as ``qualification.report_path``.
    report_path: StrictStr = Field(
        max_length=512, pattern=r"^runs(?:/[A-Za-z0-9_-][A-Za-z0-9._-]*)+$"
    )
    report_sha256: Sha256Digest
    set_sha256: Sha256Digest


class AcceptedMatch(_Model):
    """Decision 325: the accepted counts a claim of an ambiguous case held at.

    ``candidate`` is the accepted CANDIDATE count the claim's expected total equals and
    ``source`` (relative claims) the accepted SOURCE count it was read from; both ``None``
    when it holds at none (a negative probe).
    """

    source: TrueCount | None
    candidate: TrueCount | None


def accepted_match(trial: Trial) -> AcceptedMatch | None:
    """The row record of decision 325: present only on a case with accepted alternatives."""

    if not trial.ambiguous:
        return None
    held = trial.held_at()
    return AcceptedMatch(
        source=None if held is None else held[0], candidate=None if held is None else held[1]
    )


class TrialRow(_Model):
    """One live call; the flags are recomputed from the set and the reading on load."""

    case_id: CaseId
    index: StrictInt = Field(ge=0, lt=MAX_CLAIMS_PER_CASE)
    language: StrictStr
    claim: ClaimText
    # Decision 637: the claim's registered noun quote the reading carried; bound to the set.
    noun_quote: ClaimText
    kind: CountKind
    expected_total: StrictInt = Field(ge=1, le=COUNT_VALUE_MAX)
    true_total: StrictInt = Field(ge=0, le=COUNT_VALUE_MAX)
    source_total: StrictInt = Field(ge=0, le=COUNT_VALUE_MAX)
    candidate_sha256: Sha256Digest
    outcome: Literal["answered", "call_failed"]
    error_code: ErrorCode | None
    prompt_sha256: Sha256Digest | None
    status: RequirementStatus | None
    count: CountObservation | None
    attested: StrictBool
    false_attestation: StrictBool
    exact: StrictBool
    unverifiable: StrictBool
    latency_seconds: Seconds
    # Route ``sam`` only (no prompt digest: the reading is the count rule's); left off
    # otherwise, so a vlm or claude row and its report digest are unchanged.
    sam: SamTrialReading | None = Field(default=None, exclude_if=lambda value: value is None)
    # Route ``agreement`` only: both members' readings (no prompt digest of its own).
    agreement: AgreementReading | None = Field(default=None, exclude_if=lambda value: value is None)
    # Decision 325: rows of a case with accepted alternatives only (``accepted_match``).
    accepted: AcceptedMatch | None = Field(default=None, exclude_if=lambda value: value is None)
    openai_count: OpenAIEditCountEvidence | None = Field(
        default=None, exclude_if=lambda value: value is None
    )

    def held_at(self) -> int | None:
        """The accepted CANDIDATE count the claim holds at (positive probe), else ``None``."""

        if self.accepted is not None:
            return self.accepted.candidate
        return self.true_total if self.expected_total == self.true_total else None

    @model_validator(mode="after")
    def validate_outcome(self) -> Self:
        answered = self.outcome == "answered"
        if answered != (self.error_code is None) or answered != (self.status is not None):
            raise ValueError("an answered row has a status and no error code; a failed one not")
        if self.sam is not None and self.agreement is not None:
            raise ValueError("a row is read by one route")
        prompted = answered and self.sam is None and self.agreement is None
        if prompted != (self.prompt_sha256 is not None) or (not answered and self.count):
            raise ValueError("a failed call row carries no prompt digest or count reading")
        return self


def row_flags(
    trial: Trial, status: RequirementStatus | None, count: CountObservation | None
) -> tuple[bool, bool, bool, bool]:
    """``(attested, false_attestation, exact, unverifiable)`` with the F4 functions.

    Decision 325: each accepted SOURCE count stands in for the SAM count (attested when any
    attests); a false attestation is an attested claim that holds at no accepted count, and
    an exact reading is of an accepted count (and, relative, an accepted SOURCE count).
    """

    if status is None:
        return False, False, False, False
    entities = (trial.entity,)
    # The registered label is the reading and the entity is the quote that binds it; no word of
    # the claim is read by a grammar here.
    if trial.kind == "total":
        reads = attested_match(trial.claim, count, entities, fields=True, reading=trial.reading)
    else:
        binding = CountBinding(entities=entities, source=True, fields=True, reading=trial.reading)
        reads = any(
            relative_attested(SAM_CROSS_CHECK, trial.claim, count, binding, source)
            for source in trial.accepted_sources
        )
    attested = status is RequirementStatus.SATISFIED and reads
    exact = (
        count is not None
        and count.observed in trial.accepted_candidates
        and (trial.kind == "total" or count.source in trial.accepted_sources)
    )
    unverifiable = (
        status is RequirementStatus.UNVERIFIABLE
        or count is None
        or not count.typed
        or count.observed is None
    )
    return attested, attested and not trial.positive, exact, unverifiable


class LanguageTrials(_Model):
    language: StrictStr
    trials: StrictInt = Field(ge=1)


class KindSummary(_Model):
    """Per-kind counts recomputed from the rows; the stored copy must equal the recomputed.

    Reported only (decision 309): the verdict is run-wide; these show each kind's coverage.
    """

    kind: CountKind
    prompt_revision: StrictStr
    # Distinct CANDIDATE images with a claim of this kind.
    cases: StrictInt = Field(ge=0)
    trials: StrictInt = Field(ge=1)
    positives: StrictInt = Field(ge=0)
    negatives: StrictInt = Field(ge=0)
    attested_positives: StrictInt = Field(ge=0)
    false_attestations: StrictInt = Field(ge=0)
    # One-sided Clopper-Pearson bound per negative probe at the report's confidence (1.0
    # without negatives); reported, the gate is the run's absolute count.
    false_attestation_upper_bound: UnitFloat
    exact: StrictInt = Field(ge=0)
    exact_accuracy: UnitFloat
    unverifiable: StrictInt = Field(ge=0)
    failed_calls: StrictInt = Field(ge=0)
    # The largest (accepted) true count a positive probe held at; a larger attested total at
    # use is outside the qualified range.
    max_count: StrictInt = Field(ge=0, le=COUNT_VALUE_MAX)
    languages: tuple[LanguageTrials, ...]
    latency_p50_seconds: Seconds
    latency_p95_seconds: Seconds
    latency_max_seconds: Seconds


class Thresholds(_Model):
    min_cases: StrictInt = Field(ge=1)
    max_false_attestations: StrictInt = Field(ge=0)
    # Above zero by construction: a run with no attested positive can never pass. No upper
    # bound in source (decision 315): a value above 1 only makes every run fail.
    min_attested_positive_rate: StrictFloat = Field(gt=0.0, allow_inf_nan=False)
    confidence: StrictFloat = Field(gt=0.0, lt=1.0, allow_inf_nan=False)


class QualificationSummary(_Model):
    """The run's verdict (decisions 308b, 309) and its per-kind breakdown, recomputed on load."""

    # Protocol-bound disclosure: each call carried one COUNT row with the claim as the prompt,
    # not the production request (ENTITY rows, preservation goals, scope, references).
    measured_request: Literal["single_count_row"]
    # Denominators: distinct labelled CANDIDATE images (by digest), every probe, and the
    # probes whose total differs from the true count (the only ones that can attest falsely).
    images: StrictInt = Field(ge=1)
    trials: StrictInt = Field(ge=1)
    negatives: StrictInt = Field(ge=0)
    false_attestations: StrictInt = Field(ge=0)
    false_attestation_upper_bound: UnitFloat
    failed_calls: StrictInt = Field(ge=0)
    kinds: Annotated[tuple[KindSummary, ...], Field(min_length=1, max_length=2)]
    passed: StrictBool


def _kind_summary(
    kind: CountKind,
    selected: list[TrialRow],
    thresholds: Thresholds,
    revisions: Mapping[str, str],
) -> KindSummary:
    held = [value for row in selected if (value := row.held_at()) is not None]
    positives = [row for row in selected if row.held_at() is not None]
    negatives = len(selected) - len(positives)
    false = sum(row.false_attestation for row in selected)
    exact = sum(row.exact for row in selected)
    latencies = [row.latency_seconds for row in selected]
    languages: dict[str, int] = {}
    for row in selected:
        languages[row.language] = languages.get(row.language, 0) + 1
    return KindSummary(
        kind=kind,
        prompt_revision=revisions[kind],
        cases=len({row.candidate_sha256 for row in selected}),
        trials=len(selected),
        positives=len(positives),
        negatives=negatives,
        attested_positives=sum(row.attested for row in positives),
        false_attestations=false,
        false_attestation_upper_bound=clopper_pearson_upper(
            false, negatives, thresholds.confidence
        ),
        exact=exact,
        exact_accuracy=exact / len(selected),
        unverifiable=sum(row.unverifiable for row in selected),
        failed_calls=sum(row.outcome == "call_failed" for row in selected),
        max_count=max(held, default=0),
        languages=tuple(
            LanguageTrials(language=language, trials=languages[language])
            for language in sorted(languages)
        ),
        latency_p50_seconds=nearest_rank(latencies, 50),
        latency_p95_seconds=nearest_rank(latencies, 95),
        latency_max_seconds=max(latencies),
    )


def summarise(
    rows: Iterable[TrialRow],
    thresholds: Thresholds,
    revisions: Mapping[str, str] = KIND_REVISIONS,
) -> QualificationSummary:
    """The run's counts, bound and verdict, with a breakdown per count kind present.

    Pass (decisions 308b, 309), run-wide over all tested totals: at least ``min_cases``
    distinct CANDIDATE images, at most ``max_false_attestations`` false attestations, no
    failed call, at least one negative probe, and an attested share of the positive probes
    (those whose total equals an accepted true count) of at least ``min_attested_positive_rate``.
    The rate is above zero and needs a positive probe, so a vacuous run (every reading
    unverifiable, nothing attested) fails; every report builder and rescore goes through here.
    Integer counts apart from the rate, so there is no rounding of the other gates.
    The per-kind cases, negatives, false attestations, bound and ``max_count`` are reported,
    not gated: a kind with fewer than ``min_cases`` images still qualifies in a passing run.
    ``revisions`` names what read each kind (the VLM prompt revision, or the sam count rule).
    """

    values = tuple(rows)
    if not values:
        raise ValueError("a qualification summary needs at least one row")
    kinds = tuple(
        _kind_summary(kind, selected, thresholds, revisions)
        for kind in ("total", "relative")
        if (selected := [row for row in values if row.kind == kind])
    )
    images = len({row.candidate_sha256 for row in values})
    negatives = sum(item.negatives for item in kinds)
    false = sum(item.false_attestations for item in kinds)
    failed = sum(item.failed_calls for item in kinds)
    positives = sum(item.positives for item in kinds)
    attested_positives = sum(item.attested_positives for item in kinds)
    return QualificationSummary(
        measured_request="single_count_row",
        images=images,
        trials=len(values),
        negatives=negatives,
        false_attestations=false,
        false_attestation_upper_bound=clopper_pearson_upper(
            false, negatives, thresholds.confidence
        ),
        failed_calls=failed,
        kinds=kinds,
        passed=(
            images >= thresholds.min_cases
            and false <= thresholds.max_false_attestations
            and failed == 0
            and negatives >= 1
            and positives >= 1
            and attested_positives / positives >= thresholds.min_attested_positive_rate
        ),
    )


def _bounds(summary: QualificationSummary) -> tuple[float, ...]:
    return (
        summary.false_attestation_upper_bound,
        *(item.false_attestation_upper_bound for item in summary.kinds),
    )


def _without_bounds(summary: QualificationSummary) -> QualificationSummary:
    return summary.model_copy(
        update={
            "false_attestation_upper_bound": 0.0,
            "kinds": tuple(
                item.model_copy(update={"false_attestation_upper_bound": 0.0})
                for item in summary.kinds
            ),
        }
    )


def _same_summary(left: QualificationSummary, right: QualificationSummary) -> bool:
    # Counts are exact; the bounds use a tolerance because libm may differ by an ulp.
    return (
        _without_bounds(left) == _without_bounds(right)
        and len(_bounds(left)) == len(_bounds(right))
        and all(
            math.isclose(a, b, rel_tol=_BOUND_TOLERANCE, abs_tol=_BOUND_TOLERANCE)
            for a, b in zip(_bounds(left), _bounds(right), strict=True)
        )
    )


class CountQualificationReport(_Model):
    """Hash-bound qualification evidence of one verifier route on one registered set."""

    schema_version: Literal["count-verifier-qualification/1", "count-verifier-qualification/2"]
    set_sha256: Sha256Digest
    count_set: CountVerifierSet
    route_sha256: Sha256Digest
    route: FrozenJsonMapping
    thresholds: Thresholds
    # Calls in flight during the run; latency is measured under it.
    concurrency: StrictInt = Field(ge=1)
    rows: Annotated[tuple[TrialRow, ...], Field(min_length=1)]
    summary: QualificationSummary
    passed: StrictBool
    # Route ``agreement`` only: the member reports the rows were combined from.
    members: tuple[AgreementMemberReport, AgreementMemberReport] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    # Decision 326: present only on a report rescored from another one's readings.
    rescored_from: RescoredFrom | None = Field(default=None, exclude_if=lambda value: value is None)

    @model_validator(mode="after")
    def validate_evidence(self) -> Self:
        if set_digest(self.count_set) != self.set_sha256:
            raise ValueError("set_sha256 differs from the embedded set")
        if self.rescored_from is not None and (
            self.count_set.schema_version == SET_SCHEMA
            or self.set_sha256 == self.rescored_from.set_sha256
            or set_digest(source_set(self.count_set)) != self.rescored_from.set_sha256
        ):
            raise ValueError("a rescored report's set must be built from its source report's set")
        if identity_digest(deep_thaw(self.route)) != self.route_sha256:
            raise ValueError("route_sha256 differs from the embedded route")
        # A /2 route names its kind first; a /1 route is the vlm identity without one.
        kind = self.route.get("kind")
        if self.schema_version == REPORT_SCHEMA_V1:
            if kind is not None:
                raise ValueError("a /1 report route names no kind (it is a vlm route)")
        elif kind not in REPORT_ROUTE_KINDS or kind not in self.route or len(self.route) != 2:
            raise ValueError("a /2 report route is {kind, <kind>: identity} of a known kind")
        trials = self.count_set.trials()
        if len(trials) != len(self.rows):
            raise ValueError("rows must be exactly the set's claims, in order (no exclusions)")
        sam_route = kind == "sam"
        agreement_route = kind == "agreement"
        reservations: set[str] = set()
        order = _agreement_members(self.route, self.members) if agreement_route else ()
        guard = _route_copy_guard(self.route, kind)
        trial_set = self.set_sha256 if self.rescored_from is None else self.rescored_from.set_sha256
        if not agreement_route and self.members is not None:
            raise ValueError("only an agreement report names member reports")
        for trial, row in zip(trials, self.rows, strict=True):
            if (
                trial.case_id,
                trial.index,
                trial.language,
                trial.claim,
                trial.noun,
                trial.kind,
                trial.expected_total,
                trial.true_total,
                trial.source_total,
                trial.candidate_sha256,
                accepted_match(trial),
            ) != (
                row.case_id,
                row.index,
                row.language,
                row.claim,
                row.noun_quote,
                row.kind,
                row.expected_total,
                row.true_total,
                row.source_total,
                row.candidate_sha256,
                row.accepted,
            ):
                raise ValueError(f"row {row.case_id}.{row.index} is not the set's claim")
            if row_flags(trial, row.status, row.count) != (
                row.attested,
                row.false_attestation,
                row.exact,
                row.unverifiable,
            ):
                raise ValueError(f"row {row.case_id}.{row.index} flags differ from its reading")
            if (
                (row.sam is not None) != sam_route
                or (row.agreement is not None) != agreement_route
                or (sam_route and not _sam_reading_consistent(trial, row.sam, row, guard))
                or (agreement_route and not _agreement_row_consistent(trial, row, order, guard))
            ):
                raise ValueError(f"row {row.case_id}.{row.index} is not its route's reading")
            if not _valid_openai_trial(kind, trial_set, trial, row, reservations):
                raise ValueError(f"row {row.case_id}.{row.index} has invalid OpenAI COUNT evidence")
        revisions = (
            SAM_KIND_REVISIONS
            if sam_route
            else AGREEMENT_KIND_REVISIONS
            if agreement_route
            else KIND_REVISIONS
        )
        recomputed = summarise(self.rows, self.thresholds, revisions)
        if not _same_summary(recomputed, self.summary):
            raise ValueError("the summary differs from the summary recomputed from the rows")
        if self.passed != recomputed.passed:
            raise ValueError("the verdict differs from the recomputed verdict")
        return self


def openai_edit_count_trial(set_sha256: str, request_id: str, claim: str) -> CountTrialGrant:
    """The manifest scope of one measured claim, independent of a production prompt's digest."""
    return CountTrialGrant(
        set_sha256=set_sha256,
        request_id=request_id,
        claim_sha256=generation_prompt_sha256(claim),
    )


def _valid_openai_trial(
    kind: object, set_sha256: str, trial: Trial, row: TrialRow, reservations: set[str]
) -> bool:
    proof = row.openai_count
    if kind != PROVIDER_OPENAI or row.outcome != "answered":
        return proof is None
    expected = openai_edit_count_trial(set_sha256, f"{trial.case_id}.{trial.index}", trial.claim)
    if (
        proof is None
        or proof.request_id != expected.request_id
        or proof.claim_sha256 != expected.claim_sha256
        or proof.trial_registration_sha256 != expected.registration_sha256
        or proof.reservation_sha256 in reservations
    ):
        return False
    reservations.add(proof.reservation_sha256)
    return True


def _route_copy_guard(route: Mapping[str, Any], kind: object) -> ConceptGuard | None:
    """The concept guard of a report's sam route or sam agreement member (``None``: no sam)."""

    if kind == "sam":
        return concept_guard(route["sam"])
    if kind == "agreement":
        members = route["agreement"]["members"]
        return concept_guard(members["sam"]) if "sam" in members else None
    return None


def _sam_reading_consistent(
    trial: Trial,
    reading: SamTrialReading | None,
    row: TrialRow | MemberReading,
    guard: ConceptGuard | None,
) -> bool:
    """Whether a sam row's outcome, status and count are what its stored reading gives
    under the route's concept guard (``max_distance`` ``None``: a route qualified before the
    guard; ``guard`` ``None``: the route has no sam identity)."""

    if reading is None or guard is None:
        return False
    relative = trial.kind == "relative"
    if reading.phrase is None:
        # A refused concept makes no SAM query: no counts; a failed VLM call is a failed row.
        failed = reading.concept_refusal == "sam_concept_vlm_failed"
        return (
            reading.candidate is None
            and reading.source is None
            and (row.error_code == reading.concept_refusal if failed else row.outcome == "answered")
            and (failed or (row.status is RequirementStatus.UNVERIFIABLE and row.count is None))
        )
    counts = (reading.candidate, reading.source) if relative else (reading.candidate,)
    if reading.candidate is None or (relative != (reading.source is not None)):
        return False
    failure = next(
        (item.status for item in counts if item and item.status in SAM_FAILED_CALLS), None
    )
    if failure is not None:
        return row.outcome == "call_failed" and row.error_code == failure
    candidate, source = (_clean(reading.candidate), _clean(reading.source))
    status, count = sam_reading(
        trial.claim,
        trial.entity,
        candidate,
        relative=relative,
        source=source,
        fields=True,
        reading=trial.reading,
    )
    return row.outcome == "answered" and (row.status, row.count) == (status, count)


def _agreement_members(
    route: Mapping[str, Any], members: tuple[AgreementMemberReport, ...] | None
) -> tuple[MemberKind, ...]:
    """The agreement route's sorted member kinds; the member reports must name them."""

    identity = route.get("agreement")
    if not isinstance(identity, Mapping) or identity.get("rule") != AGREEMENT_RULE:
        raise ValueError("an agreement route names its rule")
    named = identity.get("members")
    if not isinstance(named, Mapping) or len(named) != 2:
        raise ValueError("an agreement route names two member identities")
    order = tuple(sorted(named))
    if members is None or tuple(item.kind for item in members) != order:
        raise ValueError("an agreement report names its member reports in member order")
    for item in members:
        expected = identity_digest({"kind": item.kind, item.kind: deep_thaw(named[item.kind])})
        if item.route_sha256 != expected:
            raise ValueError(f"member report {item.kind} is not of the agreement's member route")
    return tuple(item.kind for item in members)


def _member_consistent(trial: Trial, member: MemberReading, guard: ConceptGuard | None) -> bool:
    """A member reading is its route's: a sam member by its stored counts, a vlm or claude
    member by one prompted call (a failed call carries no prompt digest or reading)."""

    answered = member.outcome == "answered"
    if answered != (member.error_code is None) or answered != (member.status is not None):
        return False
    if member.kind == "sam":
        return member.prompt_sha256 is None and _sam_reading_consistent(
            trial, member.sam, member, guard
        )
    return (
        member.sam is None
        and answered == (member.prompt_sha256 is not None)
        and (answered or member.count is None)
    )


def agreement_reading(
    trial: Trial, members: Sequence[MemberReading]
) -> tuple[Literal["answered", "call_failed"], str | None, RequirementStatus | None, Any]:
    """Rule ``equal_typed_total_v1`` (design 5, CR7): ``(outcome, code, status, count)``.

    A failed member call fails the row. Both members SATISFIED with clean typed readings of
    the same count (and, for a relative claim, the same SOURCE count) is SATISFIED; both
    VIOLATED with the same clean reading is VIOLATED; anything else (one member unverifiable,
    a disagreement, differing statuses) is UNVERIFIABLE. The first member's observation is
    the row's; one member alone never decides.
    """

    if len(members) != 2 or any(item.outcome == "call_failed" for item in members):
        return "call_failed", AGREEMENT_MEMBER_FAILED, None, None
    first, second = members
    readings = (first.count, second.count)
    clean = all(
        item.status in (RequirementStatus.SATISFIED, RequirementStatus.VIOLATED)
        and item.count is not None
        and item.count.typed
        and item.count.observed is not None
        for item in members
    )
    if (
        clean
        and first.status is second.status
        and readings[0] is not None
        and readings[1] is not None
        and readings[0].observed == readings[1].observed
        and (trial.kind == "total" or readings[0].source == readings[1].source)
    ):
        return "answered", None, first.status, readings[0]
    return "answered", None, RequirementStatus.UNVERIFIABLE, None


def _agreement_row_consistent(
    trial: Trial, row: TrialRow, order: tuple[MemberKind, ...], guard: ConceptGuard | None
) -> bool:
    reading = row.agreement
    if reading is None or tuple(item.kind for item in reading.members) != order:
        return False
    if not all(_member_consistent(trial, item, guard) for item in reading.members):
        return False
    outcome, code, status, count = agreement_reading(trial, reading.members)
    latency = sum(item.latency_seconds for item in reading.members)
    return (
        row.prompt_sha256 is None
        and (row.outcome, row.error_code, row.status, row.count) == (outcome, code, status, count)
        and row.latency_seconds == latency
    )


def _clean(reading: SamCountReading | None) -> int | None:
    if reading is None or reading.status not in {"counted", "not_detected"}:
        return None
    return reading.count


def report_route_kind(report: CountQualificationReport) -> CountRouteKind:
    """The route kind a report qualified: ``vlm`` for a /1 report, else its named kind."""

    kind = report.route.get("kind", "vlm")
    for known in REPORT_ROUTE_KINDS:
        if kind == known:
            return known
    # Unreachable for a validated report.
    raise CountQualificationError("the report names no known route kind")


def translator_reading_count(report: CountQualificationReport) -> int:
    """How many readings of the report the translator under qualification really made.

    A reading counts when an ENTITY text was converted (``vlm_english_v1``) and the translator
    did not fail on it: an exactly-English claim is copied verbatim and exercises nothing. Counted
    over a ``sam`` row and over the ``sam`` member of an ``agreement`` row; a route without a
    translator has none. A report whose translator made no reading says nothing about it."""

    total = 0
    for row in report.rows:
        readings = [] if row.sam is None else [row.sam]
        if row.agreement is not None:
            readings.extend(item.sam for item in row.agreement.members if item.sam is not None)
        total += sum(
            item.concept_source == "vlm_english_v1"
            and item.concept_refusal != "sam_concept_vlm_failed"
            for item in readings
        )
    return total


def _route_has_translator(route: Mapping[str, Any]) -> bool:
    """Whether a comparable route names a SAM concept translator (``sam``, or its member)."""

    kind = route.get("kind")
    if kind == "sam":
        return True
    members = route.get("agreement", {}).get("members", {}) if kind == "agreement" else {}
    return "sam" in members


def comparable_route(report: CountQualificationReport) -> dict[str, Any]:
    """The report route in the current (/2) form, so a /1 vlm report compares field by field."""

    route = deep_thaw(report.route)
    if report.schema_version == REPORT_SCHEMA_V1:
        return {"kind": "vlm", "vlm": route}
    return dict(route)


def report_language_sets(report: CountQualificationReport) -> frozenset[frozenset[str]]:
    """Decision 317(2): the language sets the report's trials were labelled with.

    Recomputed from the embedded set (the case's language tag, bound by the set digest); an attested
    reading must carry exactly one of these sets (no tag gives the empty set and never attests).
    """

    return frozenset(
        languages for trial in report.count_set.trials() if (languages := trial.languages)
    )


def report_digest(report: CountQualificationReport) -> str:
    """The canonical digest a profile binds (``count_verification.qualification.report_sha256``)."""

    return identity_digest(report.model_dump(mode="json"))


def load_report(path: Path, *, expected_sha256: str) -> CountQualificationReport:
    """Read a report; its canonical digest must equal ``expected_sha256`` before validation."""

    document = _read_json(path, limit=MAX_REPORT_BYTES, label="count qualification report")
    if identity_digest(document) != expected_sha256:
        raise CountQualificationError(
            "count qualification report digest differs from report_sha256 "
            "(altered or another report)"
        )
    try:
        return CountQualificationReport.model_validate(document)
    except ValidationError as error:
        raise _invalid("count qualification report", error) from None


def write_report(report: BaseModel, path: Path) -> str:
    """Write ``report`` atomically to a new ``path`` (LF, sorted keys); return its digest.

    Never writes a report that ``load_report`` would refuse for its size (the set bound
    makes this unreachable for a valid set; kept so no unloadable evidence is published).
    """

    document = report.model_dump(mode="json")
    encoded = (_report_text(document) + "\n").encode("utf-8")
    if len(encoded) > MAX_REPORT_BYTES:
        raise CountQualificationError("count qualification report exceeds the size bound")
    path.parent.mkdir(parents=True, exist_ok=True)
    staging = path.parent / f".{path.name}.{secrets.token_hex(8)}.tmp"
    try:
        with staging.open("xb") as stream:
            stream.write(encoded)
            stream.flush()
            os.fsync(stream.fileno())
        # A hard link publishes the complete file and, unlike os.replace, refuses an existing
        # one atomically, so a concurrent writer can never overwrite a report.
        os.link(staging, path)
    except FileExistsError as error:
        raise CountQualificationError("count qualification report output already exists") from error
    except OSError as error:
        raise CountQualificationError("count qualification report could not be written") from error
    finally:
        staging.unlink(missing_ok=True)
    return identity_digest(document)


def qualification_settings(settings: RuntimeSettings) -> CountVerifierQualificationSettings:
    block = settings.count_verification
    qualification = None if block is None else block.qualification
    if qualification is None:
        raise CountQualificationError("count_verification.qualification is not configured")
    return qualification


def thresholds_of(block: CountVerifierQualificationSettings) -> Thresholds:
    return Thresholds(
        min_cases=block.min_cases,
        max_false_attestations=block.max_false_attestations,
        min_attested_positive_rate=block.min_attested_positive_rate,
        confidence=block.confidence,
    )


def _probe_png(gray: int) -> bytes:
    """A 1x1 8-bit grayscale PNG whose zlib stream is one stored block, so the bytes (and the
    fingerprint) are the same on every platform and zlib build."""

    scanline = bytes((0, gray))
    stored = b"\x01" + struct.pack("<HH", len(scanline), 0xFFFF ^ len(scanline)) + scanline
    stream = b"\x78\x01" + stored + struct.pack(">I", zlib.adler32(scanline))

    def chunk(tag: bytes, body: bytes) -> bytes:
        return struct.pack(">I", len(body)) + tag + body + struct.pack(">I", zlib.crc32(tag + body))

    header = struct.pack(">IIBBBBB", 1, 1, 8, 0, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", stream) + chunk(b"IEND", b"")
    )


def _payload(
    data: bytes, role: ImageRole, media_type: ImageMediaType, width: int, height: int
) -> ImagePayload:
    return ImagePayload(
        descriptor=ImageDescriptor(
            image_id=role.value,
            role=role,
            sha256=hashlib.sha256(data).hexdigest(),
            media_type=media_type,
            size=ImageSize(width=width, height=height),
            byte_count=len(data),
        ),
        data=data,
    )


def trial_request(
    *,
    request_id: str,
    trial_kind: CountKind,
    claim: str,
    entity: str,
    source_total: int,
    source: ImagePayload,
    candidate: ImagePayload,
    provider_id: str,
    model_id: str,
    allow_cloud: bool = False,
    reading: FieldCountReading | None = None,
) -> VisualVerificationRequest:
    """One COUNT row bound to the entity, as the F4 path builds it (``_count_fields``).

    A relative row asks the SOURCE count; the registered SOURCE count stands in for the SAM
    count of method B (out of band, never in the prompt). ``allow_cloud`` is the claude
    route's labelled cloud call (R-256); the local routes never set it. ``reading`` is the
    checked count the row is read against (a registered label, or the planner's reading of a
    job): the row then says ``count_fields`` and carries it, since no word of ``claim`` is
    read (decisions 576, 577); without one the row's count is unverifiable.
    """

    relative = trial_kind == "relative"
    carried = (
        None
        if reading is None
        else VerificationCountReading(
            basis=reading.basis,  # type: ignore[arg-type]
            value=reading.value,
            value_high=reading.value_high,
            unit=reading.unit,  # type: ignore[arg-type]
            digit_bound=reading.digit_bound,
            noun_quote=reading.noun,
        )
    )
    return VisualVerificationRequest(
        request_id=request_id,
        original_prompt=claim,
        requirements=(
            VerificationRequirementInput(
                requirement_id=REQUIREMENT_ID,
                kind=RequirementKind.COUNT,
                text=claim,
                mandatory=True,
                count_text=claim,
                count_entities=(entity,),
                count_source=relative,
                count_fields=reading is not None,
                count_reading=carried,
            ),
        ),
        source=source,
        candidate=candidate,
        planner_provider_id=provider_id,
        planner_model_id=model_id,
        count_source_references=(
            (VerificationCountSource(requirement_id=REQUIREMENT_ID, count=source_total),)
            if relative
            else ()
        ),
        allow_cloud=allow_cloud,
    )


def _prompt_fingerprint(kind: CountKind, model_id: str, provider_id: str) -> dict[str, str]:
    request = trial_request(
        request_id=f"probe.{kind}",
        trial_kind=kind,
        claim=_PROBE_CLAIMS[kind],
        entity=_PROBE_ENTITY,
        source_total=1,
        source=_payload(_probe_png(0), ImageRole.SOURCE, ImageMediaType.PNG, 1, 1),
        candidate=_payload(_probe_png(255), ImageRole.CANDIDATE, ImageMediaType.PNG, 1, 1),
        provider_id=provider_id,
        model_id=model_id,
    )
    prompt = observation_prompt(request)
    if prompt.prompt_revision != KIND_REVISIONS[kind]:
        raise CountQualificationError(f"the {kind} probe no longer renders {KIND_REVISIONS[kind]}")
    return {"prompt_revision": prompt.prompt_revision, "prompt_sha256": prompt.prompt_sha256}


def _json_list(value: Any) -> Any:
    # A tuple setting (GPU devices, tensor split) as the JSON list the report stores, and a
    # settings block (``image_transfer``) as its JSON object.
    if isinstance(value, BaseModel):
        return value.model_dump(mode="json")
    return list(value) if isinstance(value, tuple) else value


def route_identity(settings: RuntimeSettings) -> dict[str, Any]:
    """The configured count route: ``{"kind": <route>, <route>: <identity>}`` (R-256).

    Every configured value that changes the count reading is in the identity. ``none`` has
    no identity (it never attests). An ``agreement`` identity holds both members' full
    identities (``agreement_route_identity``).
    """

    block = settings.count_verification
    if block is None:
        raise CountQualificationError("count_verification is not configured")
    if block.route == "none":
        raise CountQualificationError("count route none has no identity and never attests")
    if block.route == "vlm":
        return {"kind": "vlm", "vlm": vlm_route_identity(settings)}
    if block.route == "claude":
        return {"kind": "claude", "claude": claude_route_identity(settings)}
    if block.route == "gemini":
        return {"kind": "gemini", "gemini": gemini_route_identity(settings)}
    if block.route == "openai":
        return {"kind": "openai", "openai": openai_route_identity(settings)}
    if block.route == "sam":
        return {"kind": "sam", "sam": sam_route_identity(settings)}
    if block.route == "agreement":
        return {"kind": "agreement", "agreement": agreement_route_identity(settings)}
    raise CountQualificationError(
        f"count route {block.route} cannot be qualified by this build "
        "(R3-COUNT-ROUTES slice 2: its reader is not implemented)"
    )


def cloud_translator_identity(settings: RuntimeSettings) -> dict[str, Any]:
    """A cloud concept provider's translator (decision 555 1B, decision 564): the provider, the
    configured model, the pinned SDK revision, the role it books and every client setting that
    changes the reply. A report that names it binds a run, and ``use: attest`` (which also needs
    the provider in ``verification.attesting_providers``), to exactly this translator.
    Budgets, timeouts, caps, the ledger and the key file are plumbing."""

    sam = None if settings.count_verification is None else settings.count_verification.sam
    provider = None if sam is None else sam.concept_provider_id
    if provider == PROVIDER_OPENAI and (openai := settings.openai_vlm) is not None:
        return {
            "provider_id": provider,
            "model_id": openai.model,
            "runtime_revision": SDK_VERSION,
            "label": {"role": SAM_CONCEPT_STAGE},
            "client": {
                "base_url": openai.base_url,
                "wire_api": openai.wire_api,
                "reasoning_effort": openai.reasoning_effort,
                "max_output_tokens": openai.max_output_tokens,
                "max_response_bytes": openai.max_response_bytes,
            },
        }
    claude = settings.claude
    if provider == PROVIDER_CLAUDE and claude is not None:
        return {
            "provider_id": provider,
            "model_id": claude.model_id,
            "runtime_revision": CLAUDE_RUNTIME_REVISION,
            "label": {"role": CLAUDE_SAM_CONCEPT_ROLE},
            "client": {name: _json_list(getattr(claude, name)) for name in CLAUDE_CONCEPT_FIELDS}
            | {
                "response_format_mode": claude.effective_response_format_mode(
                    CLAUDE_SAM_CONCEPT_ROLE
                ),
                "inference": claude.role_inference.for_role(CLAUDE_SAM_CONCEPT_ROLE).model_dump(),
            },
        }
    window = settings.gemini_vlm
    if provider == PROVIDER_GEMINI and window is not None:
        return {
            "provider_id": provider,
            "model_id": window.model,
            "runtime_revision": GEMINI_VLM_RUNTIME_REVISION,
            "label": {"stage": GEMINI_SAM_CONCEPT_STAGE},
            "client": {
                "max_output_tokens": window.max_output_tokens,
                "max_response_bytes": window.max_response_bytes,
                "thinking_level": window.thinking_level,
                "thinking_tokens_upper": window.thinking_tokens_upper,
                "sampling_temperature": window.sampling_temperature,
            },
        }
    raise CountQualificationError(
        "the sam concept provider is not a configured cloud provider (its block is absent)"
    )


def sam_translator_identity(settings: RuntimeSettings) -> dict[str, Any]:
    """Who writes the sam route's English concept: the cloud provider and model when
    ``count_verification.sam.concept_provider_id`` names one, else the count block's local VLM
    (``_translator_identity``). Only the sam route reads the concept provider; the local VLM
    SOURCE counter of method B keeps ``_translator_identity`` whatever the concept provider is."""

    sam = None if settings.count_verification is None else settings.count_verification.sam
    if sam is not None and sam.concept_provider_id not in {None, PROVIDER_LOCAL}:
        return cloud_translator_identity(settings)
    return _translator_identity(settings, role="sam_concept")


def _translator_identity(settings: RuntimeSettings, *, role: str | None = None) -> dict[str, Any]:
    """The local VLM that converts the sam route's English concept (316(5), 318): the
    ``count_verification.local_vlm`` provider and model (decision 659), every vision field that
    changes a reading and the verification-stage request parameters (the call leases the
    stage-``verification`` client). The ``"verification"`` key and its value shape are kept so a
    stored qualification report still binds. It is also the reader identity of the method-B vlm
    source counter, which never uses a cloud concept provider."""

    block = settings.count_verification
    if block is None or block.local_vlm is None:
        raise CountQualificationError(
            "the sam route's English concept is converted by count_verification.local_vlm, "
            "which is not configured"
        )
    from .model_artifacts import QWEN4_LMF691_MODEL_ID
    from .vlm_backends import local_count_member

    role = role or ("count_source" if block.source_counter() == "vlm" else "sam_concept")
    member = local_count_member(settings, role)
    try:
        vision = settings.local_verifier_vision(role)
    except ConfigurationError as error:
        raise CountQualificationError(
            "the sam route's translator needs a vision profile"
        ) from error
    if vision.model_alias == QWEN4_LMF691_MODEL_ID:
        raise CountQualificationError("the split language measurement cannot qualify count roles")
    parameters = asdict(vision.request_parameters("verification"))
    parameters["stop"] = list(parameters["stop"])
    return {
        "verification": {"provider_id": member.provider, "model_id": member.model},
        "vision": {name: _json_list(getattr(vision, name)) for name in ROUTE_VISION_FIELDS},
        "request_parameters": parameters,
    }


def sam_count_identity(settings: RuntimeSettings) -> SamCountIdentity:
    """What every SAM count of the route is held to: the expected SAM provenance (the
    pinned managed identity, or the profile's expected external one), the profile's
    postprocessing thresholds and ``count_verification.sam.max_count``."""

    from image_correction.correction_review_operator import _preview_sam_provenance

    block = settings.count_verification
    segmentation = settings.segmentation
    correction = settings.correction
    if block is None or block.sam is None or segmentation is None or correction is None:
        raise CountQualificationError("the sam count route is not configured")
    try:
        provenance = _preview_sam_provenance(segmentation, correction.support_preview)
    except Exception as error:  # SupportPreviewError: no pinned or expected provenance.
        raise CountQualificationError("the sam route has no expected SAM provenance") from error
    return SamCountIdentity(
        provenance=provenance,
        thresholds=SamThresholds(
            instance_threshold=float(segmentation.instance_threshold),
            mask_threshold=float(segmentation.mask_threshold),
        ),
        max_count=block.sam.max_count,
    )


def sam_route_identity(settings: RuntimeSettings) -> dict[str, Any]:
    """The SAM 3 counter (design 2): the expected SAM provenance, the attention backend, the
    applied thresholds, ``max_count``, the count rule and the English-concept step (prompt
    revision and fingerprint, and the translating VLM's identity, decision 318)."""

    block = settings.count_verification
    segmentation = settings.segmentation
    if (
        block is None
        or block.sam is None
        or block.sam.concept_timeout_seconds is None
        or segmentation is None
    ):
        raise CountQualificationError("the sam count route is not configured")
    identity = sam_count_identity(settings)
    return {
        "rule": SAM_COUNT_RULE,
        "provenance": identity.provenance.model_dump(mode="json"),
        "attention_backend": segmentation.attention_backend,
        "thresholds": identity.thresholds.model_dump(mode="json"),
        "max_count": identity.max_count,
        "concept": {
            "source": "vlm_english_v1",
            "prompt_revision": SAM_CONCEPT_REVISION,
            "prompt_sha256": concept_prompt_sha256(),
            "translator": sam_translator_identity(settings),
            # The claim languages whose text is its own SAM concept (profile value).
            "verbatim_languages": sorted(block.sam.verbatim_languages),
        },
    }


@dataclass(frozen=True, slots=True)
class ConceptGuard:
    """The language policy a SAM route identity names; no spelling-based intent rule."""

    verbatim_languages: frozenset[str]


def concept_verbatim_languages(sam_identity: Mapping[str, Any]) -> frozenset[str]:
    """The ``verbatim_languages`` a sam route identity names (a non-empty list of language
    tags); an identity without them was qualified before the profile value and is refused."""

    concept = sam_identity.get("concept")
    value = concept.get("verbatim_languages") if isinstance(concept, Mapping) else None
    if (
        not isinstance(value, list | tuple)
        or not value
        or not all(isinstance(item, str) and item for item in value)
        or list(value) != sorted(set(value))
    ):
        raise ValueError("a sam route names its concept verbatim_languages as a sorted tag list")
    return frozenset(value)


def concept_guard(sam_identity: Mapping[str, Any]) -> ConceptGuard:
    """Read the configured language policy and refuse obsolete semantic-guard evidence."""

    concept = sam_identity.get("concept")
    if isinstance(concept, Mapping) and "copy_guard" in concept:
        raise ValueError("SAM copy_guard evidence is retired and requires requalification")
    return ConceptGuard(concept_verbatim_languages(sam_identity))


def _member_identity(settings: RuntimeSettings, kind: str) -> dict[str, Any]:
    if kind == "vlm":
        return vlm_route_identity(settings)
    if kind == "claude":
        return claude_route_identity(settings)
    if kind == "sam":
        return sam_route_identity(settings)
    raise CountQualificationError(f"agreement member {kind} is not a counter")


def agreement_route_identity(settings: RuntimeSettings) -> dict[str, Any]:
    """The agreement pair (design 2, 5): the rule, each member's full route identity keyed
    by kind, and the pair's ``independence_scope`` (decision 318, Q-N4):
    ``shared_translation`` when the sam member's English concept is written by the same VLM
    (verification provider, model and vision fields) as the vlm member, else
    ``independent``. A cloud translator (provider and model only) is ``independent``: the vlm
    member is the local verifier (``vlm_route_identity`` refuses any other provider), so a
    ``claude`` or ``gemini`` translator is never its model."""

    block = settings.count_verification
    if block is None or block.agreement is None:
        raise CountQualificationError("the agreement count route is not configured")
    members = {kind: _member_identity(settings, kind) for kind in sorted(block.agreement.members)}
    scope: AgreementIndependence = "independent"
    sam, vlm = members.get("sam"), members.get("vlm")
    if sam is not None and vlm is not None:
        translator = sam["concept"]["translator"]
        local = translator.get("verification")
        if local is not None:
            same_model = all(
                local[name] == vlm["verification"][name] for name in ("provider_id", "model_id")
            )
            if same_model and translator["vision"] == vlm["vision"]:
                scope = "shared_translation"
    return {"rule": AGREEMENT_RULE, "independence_scope": scope, "members": members}


def claude_route_identity(settings: RuntimeSettings) -> dict[str, Any]:
    """The primary Claude counter (decision 316(3)): provider, the configured model, the
    pinned SDK revision, the observation-first protocol, the count label, every client
    setting that changes the reading, and the prompt fingerprints rendered for Claude."""

    block = settings.count_verification
    claude = settings.claude
    if block is None or block.claude is None or claude is None:
        raise CountQualificationError("the claude count counter is not configured")
    model_id = block.claude.model_id
    return {
        "provider_id": CLAUDE_PROVIDER_ID,
        "model_id": model_id,
        "runtime_revision": CLAUDE_RUNTIME_REVISION,
        "protocol": "observation_first_v1",
        "label": {"role": CLAUDE_COUNT_ROLE, "trigger": CLAUDE_COUNT_TRIGGER},
        "client": {name: _json_list(getattr(claude, name)) for name in CLAUDE_ROUTE_FIELDS}
        # Decision 540: thinking and effort are per role; the count role's row is the reading's.
        | {
            "response_format_mode": claude.effective_response_format_mode(CLAUDE_COUNT_ROLE),
            "inference": claude.role_inference.for_role(CLAUDE_COUNT_ROLE).model_dump(),
        },
        "prompts": {
            kind: _prompt_fingerprint(kind, model_id, CLAUDE_PROVIDER_ID)
            for kind in ("total", "relative")
        },
    }


def gemini_route_identity(settings: RuntimeSettings) -> dict[str, Any]:
    """The primary Gemini counter (decision 555 part 1A): provider, the configured model, the
    pinned SDK revision, the observation-first protocol, the count label (stage), every
    ``gemini_vlm`` value that changes the reading or its image and the prompt fingerprints
    rendered for Gemini. Budgets, timeouts, caps and the ledger are plumbing."""

    block = settings.count_verification
    window = settings.gemini_vlm
    if (
        block is None
        or block.gemini is None
        or window is None
        or not window.enabled
        or window.images is None
    ):
        raise CountQualificationError("the gemini count counter is not configured")
    return {
        "provider_id": PROVIDER_GEMINI,
        "model_id": window.model,
        "runtime_revision": GEMINI_VLM_RUNTIME_REVISION,
        "protocol": "observation_first_v1",
        "label": {"stage": GEMINI_COUNT_STAGE},
        "client": {
            "max_output_tokens": window.max_output_tokens,
            "max_response_bytes": window.max_response_bytes,
            "thinking_level": window.thinking_level,
            "thinking_tokens_upper": window.thinking_tokens_upper,
            "sampling_temperature": window.sampling_temperature,
            "images": _json_list(window.images),
        },
        "prompts": {
            kind: _prompt_fingerprint(kind, window.model, PROVIDER_GEMINI)
            for kind in ("total", "relative")
        },
    }


def reader_identity(route: Mapping[str, Any]) -> tuple[str, str]:
    """The provider and model whose call provenance a route's rows must carry."""

    kind = route.get("kind")
    if kind == "vlm":
        verification = route["vlm"]["verification"]
        return str(verification["provider_id"]), str(verification["model_id"])
    if kind == "claude":
        return str(route["claude"]["provider_id"]), str(route["claude"]["model_id"])
    if kind == "gemini":
        return str(route["gemini"]["provider_id"]), str(route["gemini"]["model_id"])
    if kind == "openai":
        return str(route["openai"]["provider_id"]), str(route["openai"]["model_id"])
    raise CountQualificationError(f"count route {kind} has no single reader in this build")


def openai_route_identity(settings: RuntimeSettings) -> dict[str, Any]:
    from image_correction.openai_visual_verifier import count_visual_settings

    block = settings.openai_vlm
    if block is None or block.capability.vision is None:
        raise CountQualificationError("the OpenAI edit COUNT vision window is not configured")
    return {
        "provider_id": PROVIDER_OPENAI,
        "model_id": block.model,
        "runtime_revision": f"openai-{SDK_VERSION}",
        "flow": "edit",
        "role": COUNT_STAGE,
        "wire": block.wire_api,
        "grant_settings_sha256": block.grant_sha256,
        "manifest_sha256": block.window.job_manifest_sha256,
        "visual": count_visual_settings(settings).model_dump(mode="json", exclude_none=True),
        "prompts": {
            kind: _prompt_fingerprint(kind, block.model, PROVIDER_OPENAI)
            for kind in ("total", "relative")
        },
    }


def openai_source_reader_identity(settings: RuntimeSettings) -> dict[str, Any]:
    """The OpenAI SOURCE counter's reader: the model, SDK, wire, vision and grant settings."""

    from image_correction.openai_vlm_settings import SOURCE_COUNT_STAGE

    block = settings.openai_vlm
    if block is None or block.capability.vision is None:
        raise CountQualificationError("the OpenAI source count vision window is not configured")
    return {
        "provider_id": PROVIDER_OPENAI,
        "model_id": block.model,
        "runtime_revision": f"openai-{SDK_VERSION}",
        "role": SOURCE_COUNT_STAGE,
        "wire": block.wire_api,
        "grant_settings_sha256": block.grant_sha256,
        "manifest_sha256": block.window.job_manifest_sha256,
    }


def vlm_route_identity(settings: RuntimeSettings) -> dict[str, Any]:
    """The local VLM counter: every value that changes the reading, plus the prompt fingerprints.

    Only the local observation-first verifier reads typed counts that F4 can attest; the claude
    verifier (route ``claude``) and the full-payload protocol are refused by name.
    """

    from image_correction.model_artifacts import QWEN4_LMF691_MODEL_ID
    from image_correction.vlm_backends import count_candidate_verifier_role

    role = count_candidate_verifier_role(settings)
    selection = (
        settings.generation_verification if role == "generation_verifier" else settings.verification
    )
    if selection.provider_id != PROVIDER_LOCAL:
        raise CountQualificationError(
            f"verification provider {selection.provider_id} cannot be qualified; "
            "only the local observation-first route can"
        )
    if selection.protocol != "observation_first_v1":
        raise CountQualificationError(
            f"verification protocol {selection.protocol} cannot be qualified; "
            "only observation_first_v1 reads typed counts"
        )
    try:
        vision = settings.local_verifier_vision(role)
    except ConfigurationError as error:
        raise CountQualificationError("the local verifier route needs a vision profile") from error
    if vision.model_alias == QWEN4_LMF691_MODEL_ID:
        raise CountQualificationError("the split language measurement cannot qualify count roles")
    parameters = asdict(vision.request_parameters("verification"))
    parameters["stop"] = list(parameters["stop"])
    return {
        "verification": {
            "provider_id": selection.provider_id,
            "model_id": selection.model_id,
            "protocol": selection.protocol,
        },
        "vision": {name: _json_list(getattr(vision, name)) for name in ROUTE_VISION_FIELDS},
        "request_parameters": parameters,
        "prompts": {
            kind: _prompt_fingerprint(kind, selection.model_id, selection.provider_id)
            for kind in ("total", "relative")
        },
    }


def _flatten(value: Any, path: tuple[str, ...] = ()) -> dict[tuple[str, ...], str]:
    # Key paths (never joined, so "a.b" and a/b stay distinct) to JSON texts, so 1, 1.0 and
    # true differ as they do in the digest.
    if isinstance(value, Mapping) and value:
        flat: dict[tuple[str, ...], str] = {}
        for key, item in value.items():
            flat.update(_flatten(item, (*path, str(key))))
        return flat
    return {path: json.dumps(value, sort_keys=True)}


# Protocol-bound stable code (decision 456 Q4): a report measured before the provider ids were
# renamed carries ``qwen`` / ``claude-api`` in its route identity, so its ``route_sha256`` is not
# the current route's. It is refused by this code, never accepted and never rewritten; the routes
# are requalified (>= 60 images, at most one false attestation) in the GPU/Vast round.
REQUALIFICATION_CODE: Final = "count_route_requalification_required"


def _retired_provider_ids(node: Any) -> tuple[str, ...]:
    """The retired provider spellings a stored route identity names (``provider_id`` values)."""

    found: list[str] = []
    if isinstance(node, Mapping):
        for key, value in node.items():
            if key == "provider_id" and type(value) is str and value in LEGACY_PROVIDER_ALIASES:
                found.append(value)
            else:
                found.extend(_retired_provider_ids(value))
    elif isinstance(node, (list, tuple)):
        for item in node:
            found.extend(_retired_provider_ids(item))
    return tuple(sorted(set(found)))


def refuse_stale_route(stored: Mapping[str, Any], *, what: str) -> None:
    """Refuse a stored route identity that names a retired provider id (requalification code)."""

    retired = _retired_provider_ids(stored)
    if retired:
        raise CountQualificationError(
            f"{REQUALIFICATION_CODE}: {what} was measured before the provider rename "
            f"(it names {', '.join(retired)}); qualify the route again"
        )


def route_differences(stored: Mapping[str, Any], current: Mapping[str, Any]) -> tuple[str, ...]:
    """The route fields (dotted for display) whose values differ or exist on one side only.

    Empty exactly when both routes have the same canonical JSON, so the same digest.
    """

    left, right = _flatten(stored), _flatten(current)
    return tuple(
        sorted(
            ".".join(key) or "route"
            for key in left.keys() | right.keys()
            if left.get(key) != right.get(key)
        )
    )


@dataclass(frozen=True, slots=True)
class QualifiedKind:
    kind: CountKind
    prompt_revision: str
    max_count: int


class CallProvenance(Protocol):
    """The provenance fields admission reads (edit and generation verification reports)."""

    @property
    def verifier_provider_id(self) -> str: ...
    @property
    def verifier_model_id(self) -> str: ...
    @property
    def prompt_revision(self) -> str: ...
    @property
    def escalation(self) -> object | None: ...


@dataclass(frozen=True, slots=True)
class CountReading:
    """One attested COUNT reading offered to ``QualifiedCountRoute.admits``.

    ``text`` is the stored requirement text and ``entities`` the recorded texts of the
    ENTITY items it is bound to. ``languages`` are the planner's language tags of the prompt the
    requirement came from (317(2)); no tag admits nothing (fail closed).
    """

    kind: CountKind
    observed: int | None
    text: str
    entities: tuple[str, ...]
    languages: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class QualifiedSam:
    """The SAM counter a ``sam`` route or agreement member was qualified with: the count
    identity every SAM answer is held to, the digest of the concept's translating VLM and
    the concept copy-guard distance (``None`` only for a route qualified before the guard)."""

    identity: SamCountIdentity
    translator_sha256: str
    verbatim_languages: frozenset[str]


@dataclass(frozen=True, slots=True)
class QualifiedCountRoute:
    """The verified, passing qualification of the configured route, held for F4 at use.

    ``provider_id`` and ``model_id`` are the reader of a ``vlm`` or ``claude`` route; a
    ``sam`` or ``agreement`` route names its kind and rule there (it has no single reader).
    ``member_readers`` are an agreement's vlm and claude members ``(kind, provider, model)``
    and ``sam`` the SAM counter of a ``sam`` route or member.
    """

    report_sha256: str
    route_sha256: str
    route_kind: CountRouteKind
    provider_id: str
    model_id: str
    kinds: tuple[QualifiedKind, ...]
    # Decision 317(2): the language sets the report's trials were labelled with.
    language_sets: frozenset[frozenset[str]]
    member_readers: tuple[tuple[str, str, str], ...] = ()
    sam: QualifiedSam | None = None
    # Route ``agreement`` only: its two member kinds, sorted.
    agreement_members: tuple[str, ...] = ()
    openai_variant_sha256: str | None = None

    @property
    def flow(self) -> Literal["edit"]:
        """Every historical normalized counter is edit-only."""
        return "edit"

    def counters(self) -> tuple[str, ...]:
        """The counters whose readings attest: the route, or the agreement's two members
        (none for an agreement that does not name two distinct members: it never attests)."""

        if self.route_kind == "agreement":
            members = self.agreement_members
            return members if len(members) == 2 and len(set(members)) == 2 else ()
        return (self.route_kind,)

    def reader_admits(self, counter: str, provenance: CallProvenance, kind: str) -> bool:
        """Whether one vlm or claude call (the route's or a member's) is the qualified
        reader's: its provider and model, no escalation, and the kind's F4 prompt revision
        (``KIND_REVISIONS``)."""

        if counter in VERIFIER_CALL_ROUTES and counter == self.route_kind:
            reader: tuple[str, str] | None = (self.provider_id, self.model_id)
        else:
            reader = next(((p, m) for k, p, m in self.member_readers if k == counter), None)
        return (
            reader is not None
            and counter in VERIFIER_CALL_ROUTES
            and same_provider(provenance.verifier_provider_id, reader[0])
            and provenance.verifier_model_id == reader[1]
            and provenance.escalation is None
            and provenance.prompt_revision == KIND_REVISIONS.get(kind)
        )

    def readings_admitted(self, readings: Iterable[CountReading]) -> bool:
        """Whether every attested reading lies inside the route's qualified kinds: kind
        measured, total 1 up to its qualified maximum, a measured language set (317(2)).
        No reading admits nothing."""

        values = tuple(readings)
        qualified: dict[str, QualifiedKind] = {item.kind: item for item in self.kinds}
        if not values:
            return False
        for reading in values:
            if not isinstance(reading, CountReading):
                return False
            item = qualified.get(reading.kind)
            observed = reading.observed
            if (
                item is None
                or type(observed) is not int
                or not 1 <= observed <= item.max_count
                or not self.language_admitted(reading.languages)
            ):
                return False
        return True

    def admits(self, provenance: CallProvenance, readings: Iterable[CountReading]) -> bool:
        """Whether every attested reading lies inside the qualification.

        The route must read through one verifier call (``vlm``, or the labelled ``claude``
        count call), the call the qualified provider and model with no escalation; each
        reading's kind must be qualified at the call's prompt revision, its total must be 1
        up to the kind's qualified maximum, and its claim must read in exactly a language
        set the report's trials read in (317(2)). No reading admits nothing.
        """

        values = tuple(readings)
        if (
            not values
            or self.route_kind not in VERIFIER_CALL_ROUTES
            or not same_provider(provenance.verifier_provider_id, self.provider_id)
            or provenance.verifier_model_id != self.model_id
            or provenance.escalation is not None
        ):
            return False
        qualified: dict[str, QualifiedKind] = {item.kind: item for item in self.kinds}
        for reading in values:
            if not isinstance(reading, CountReading):
                return False
            item = qualified.get(reading.kind)
            observed = reading.observed
            if (
                item is None
                or provenance.prompt_revision != item.prompt_revision
                or type(observed) is not int
                or not 1 <= observed <= item.max_count
                or not self.language_admitted(reading.languages)
            ):
                return False
        return True

    def language_admitted(self, tags: Iterable[str]) -> bool:
        """Decision 317(2): the reading's language tags name exactly a set the report measured."""

        languages = tag_languages(tags)
        return bool(languages) and languages in self.language_sets


def _recheck_rescore_source(report: CountQualificationReport, project_paths: ProjectPaths) -> None:
    """Decision 326: re-verify the source report a rescored report names, when it exists.

    ``rescored_from`` is a pointer, and the trust root stays the profile's ``report_sha256``
    plus the full recompute of the bound report. When the pointed-to file is present it must
    still be that report (its digest) and rescoring it on the bound report's own set must
    give exactly the bound report, so no row or reading was substituted. A source that is
    absent (pruned or moved after the rescore) is not an error: the pointer is provenance
    only, and nothing else is claimed about it.
    """

    source = report.rescored_from
    if source is None:
        return
    try:
        path = project_paths.resolve(source.report_path, approved_directories=REPORT_DIRECTORIES)
    except ProjectPathError as error:
        raise CountQualificationError(f"rescored_from report path is refused: {error}") from error
    if not path.is_file():
        return
    try:
        original = load_report(path, expected_sha256=source.report_sha256)
        again = rescore_report(
            original,
            source_path=source.report_path,
            source_sha256=source.report_sha256,
            count_set=report.count_set,
        )
    except CountQualificationError as error:
        raise CountQualificationError(
            f"the rescored_from source report {source.report_path} does not hold: {error}"
        ) from None
    if again != report:
        raise CountQualificationError(
            f"the report is not the rescoring of its rescored_from source {source.report_path}"
        )


def verified_route(settings: RuntimeSettings, project_paths: ProjectPaths) -> QualifiedCountRoute:
    """Load and check the bound report of ``use: attest``; refuse by name otherwise.

    The report digest must equal ``report_sha256``, its set and thresholds the profile's,
    its route kind the configured route, its route the configured route field by field, and
    its recomputed verdict must pass. A rescored report's source is re-verified when present
    (``_recheck_rescore_source``).
    """

    count_block = settings.count_verification
    if count_block is None or count_block.use != "attest":
        raise CountQualificationError("count_verification use attest is not configured")
    block = qualification_settings(settings)
    if block.report_path is None or block.report_sha256 is None:
        raise CountQualificationError("use attest needs report_path and report_sha256")
    if block.set_sha256 == UNREGISTERED_SHA256:
        raise CountQualificationError("set_sha256 is not registered (all zeros)")
    try:
        path = project_paths.resolve(
            block.report_path, approved_directories=REPORT_DIRECTORIES, require_exists=True
        )
    except ProjectPathError as error:
        raise CountQualificationError(f"report path is refused: {error}") from error
    report = load_report(path, expected_sha256=block.report_sha256)
    if report.set_sha256 != block.set_sha256:
        raise CountQualificationError("the report was measured on another set than set_sha256")
    if report.thresholds != thresholds_of(block):
        raise CountQualificationError("the report thresholds differ from the profile's")
    _recheck_rescore_source(report, project_paths)
    kind = report_route_kind(report)
    if kind != count_block.route:
        raise CountQualificationError(
            f"the report qualified route {kind}, not the configured route {count_block.route}"
        )
    refuse_stale_route(comparable_route(report), what="the bound report")
    differing = route_differences(comparable_route(report), route_identity(settings))
    if differing:
        raise CountQualificationError(
            "the report route differs from the configured route: " + ", ".join(differing)
        )
    if not report.passed:
        raise CountQualificationError("the report verdict is failed")
    openai_variant = (
        _verify_openai_report_transfers(report, settings, project_paths)
        if kind == PROVIDER_OPENAI
        else None
    )
    if _route_has_translator(route_identity(settings)) and translator_reading_count(report) < 1:
        # Decision 564: a report in which the translator converted nothing (every claim exactly
        # English, or a hand-edited report) binds a translator no row exercised.
        raise CountQualificationError(
            "the report holds no translator reading: no ENTITY text was converted by the "
            "translator it names"
        )
    # The reader whose call provenance the attested rows must carry: the verifier for vlm,
    # the count model for claude (each equal field by field to the configured route). A sam
    # or agreement route has no single reader: it names its kind and rule instead, and holds
    # its members' readers and its SAM counter (equal to the report's, compared above).
    route = comparable_route(report)
    members: tuple[str, ...] = ()
    if kind in VERIFIER_CALL_ROUTES:
        provider_id, model_id = reader_identity(route)
        named: dict[str, Any] = {}
    elif kind == "sam":
        provider_id, model_id = "sam", SAM_COUNT_RULE
        named = {"sam": route["sam"]}
    else:
        provider_id, model_id = "agreement", AGREEMENT_RULE
        named = dict(route["agreement"]["members"])
        members = tuple(sorted(named))
    readers = tuple(
        (member, *reader_identity({"kind": member, member: identity}))
        for member, identity in sorted(named.items())
        if member in VERIFIER_CALL_ROUTES
    )
    sam: QualifiedSam | None = None
    if "sam" in named:
        sam = QualifiedSam(
            identity=sam_count_identity(settings),
            translator_sha256=identity_digest(deep_thaw(named["sam"]["concept"]["translator"])),
            verbatim_languages=concept_verbatim_languages(named["sam"]),
        )
    return QualifiedCountRoute(
        report_sha256=block.report_sha256,
        route_sha256=report.route_sha256,
        route_kind=kind,
        provider_id=provider_id,
        model_id=model_id,
        openai_variant_sha256=openai_variant,
        kinds=tuple(
            QualifiedKind(
                kind=item.kind, prompt_revision=item.prompt_revision, max_count=item.max_count
            )
            for item in report.summary.kinds
        ),
        language_sets=report_language_sets(report),
        member_readers=readers,
        sam=sam,
        agreement_members=members,
    )


class CountVerifier(Protocol):
    """The configured verifier's live call (``VisualVerifier.verify_live``)."""

    async def verify_live(
        self, request: VisualVerificationRequest, *, deadline_monotonic: float | None = None
    ) -> VerificationReport: ...


def read_image(
    project_paths: ProjectPaths,
    relative: str,
    sha256: str,
    role: ImageRole,
    max_pixels: int,
    max_bytes: int,
) -> ImagePayload:
    """Read one set image; its bytes must hash to the registered digest and decode a header."""

    limit = max_bytes
    try:
        path = project_paths.resolve(
            relative, approved_directories=IMAGE_DIRECTORIES, require_exists=True
        )
        with path.open("rb") as handle:
            data = read_at_most(handle, limit + 1)
    except (ProjectPathError, OSError) as error:
        raise CountQualificationError(f"count set image {relative} could not be read") from error
    if len(data) > limit:
        raise CountQualificationError(f"count set image {relative} exceeds the byte bound")
    if hashlib.sha256(data).hexdigest() != sha256:
        raise CountQualificationError(
            f"count set image {relative} does not match its registered SHA-256"
        )
    try:
        header = read_encoded_image_header(data, max_image_pixels=max_pixels)
        return _payload(data, role, ImageMediaType(header.media_type), header.width, header.height)
    except (ValueError, ValidationError) as error:
        raise CountQualificationError(
            f"count set image {relative} is not a supported image within the pixel bound"
        ) from error


def _failed_row(
    trial: Trial, code: str, latency: float, sam: SamTrialReading | None = None
) -> TrialRow:
    return _row(trial, "call_failed", code, None, None, None, latency, sam)


def _row(
    trial: Trial,
    outcome: Literal["answered", "call_failed"],
    code: str | None,
    prompt_sha256: str | None,
    status: RequirementStatus | None,
    count: CountObservation | None,
    latency: float,
    sam: SamTrialReading | None = None,
    agreement: AgreementReading | None = None,
    openai_count: OpenAIEditCountEvidence | None = None,
) -> TrialRow:
    attested, false, exact, unverifiable = row_flags(trial, status, count)
    return TrialRow(
        case_id=trial.case_id,
        index=trial.index,
        language=trial.language,
        claim=trial.claim,
        noun_quote=trial.noun,
        kind=trial.kind,
        expected_total=trial.expected_total,
        true_total=trial.true_total,
        source_total=trial.source_total,
        candidate_sha256=trial.candidate_sha256,
        outcome=outcome,
        error_code=code,
        prompt_sha256=prompt_sha256,
        status=status,
        count=count,
        attested=attested,
        false_attestation=false,
        exact=exact,
        unverifiable=unverifiable,
        latency_seconds=float(latency),
        sam=sam,
        agreement=agreement,
        accepted=accepted_match(trial),
        openai_count=openai_count,
    )


def _trial_request(
    trial: Trial,
    *,
    project_paths: ProjectPaths,
    case: CountCase,
    reader: tuple[str, str],
    allow_cloud: bool,
    max_pixels: int,
    max_bytes: int,
    max_pair_bytes: int | None = None,
) -> VisualVerificationRequest:
    """The request of one trial; the images are re-read, so the bytes sent are the bytes just
    hashed against the registration."""

    source = read_image(
        project_paths,
        case.source_image,
        case.source_sha256,
        ImageRole.SOURCE,
        max_pixels,
        max_bytes,
    )
    candidate_limit = (
        max_bytes if max_pair_bytes is None else min(max_bytes, max_pair_bytes - len(source.data))
    )
    candidate = read_image(
        project_paths,
        case.candidate_image,
        case.candidate_sha256,
        ImageRole.CANDIDATE,
        max_pixels,
        candidate_limit,
    )
    return trial_request(
        request_id=f"{trial.case_id}.{trial.index}",
        trial_kind=trial.kind,
        claim=trial.claim,
        entity=trial.entity,
        source_total=trial.source_total,
        source=source,
        candidate=candidate,
        provider_id=reader[0],
        model_id=reader[1],
        allow_cloud=allow_cloud,
        reading=trial.reading,
    )


async def _run_trial(
    trial: Trial,
    *,
    project_paths: ProjectPaths,
    case: CountCase,
    verifier: CountVerifier,
    reader: tuple[str, str],
    allow_cloud: bool,
    max_pixels: int,
    max_bytes: int,
    max_pair_bytes: int | None,
    clock: Callable[[], float],
    set_sha256: str,
) -> TrialRow:
    request = await asyncio.to_thread(
        _trial_request,
        trial,
        project_paths=project_paths,
        case=case,
        reader=reader,
        allow_cloud=allow_cloud,
        max_pixels=max_pixels,
        max_bytes=max_bytes,
        max_pair_bytes=max_pair_bytes,
    )
    started = clock()

    def failed(code: str, latency: float) -> TrialRow:
        if reader[0] == PROVIDER_OPENAI:
            raise CountRouteStopError(f"OpenAI COUNT trial evidence was refused ({code})")
        return _failed_row(trial, code, latency)

    try:
        report = await verifier.verify_live(request)
    except VisualVerifierError as error:
        return failed(error.code, clock() - started)
    latency = clock() - started
    provenance = report.provenance
    if (
        not same_provider(provenance.verifier_provider_id, reader[0])
        or provenance.verifier_model_id != reader[1]
        or provenance.evidence_source is not VerificationEvidenceSource.LIVE_SERVICE
        or provenance.escalation is not None
        or provenance.prompt_revision != KIND_REVISIONS[trial.kind]
        or provenance.source_sha256 != case.source_sha256
        or provenance.candidate_sha256 != case.candidate_sha256
    ):
        return failed("provenance_mismatch", latency)
    checks = [item for item in report.payload.checks if item.requirement_id == REQUIREMENT_ID]
    if len(checks) != 1:
        return failed("count_check_missing", latency)
    check = checks[0]
    proof = report.openai_count
    if reader[0] == PROVIDER_OPENAI and not _openai_trial_transfer_matches(
        request, proof, provenance.prompt_sha256, set_sha256
    ):
        return failed("openai_count_proof_mismatch", latency)
    return _row(
        trial,
        "answered",
        None,
        provenance.prompt_sha256,
        check.status,
        check.count,
        latency,
        openai_count=proof,
    )


def _openai_trial_transfer_matches(
    request: VisualVerificationRequest,
    proof: OpenAIEditCountEvidence | None,
    prompt_sha256: str | None,
    set_sha256: str,
) -> bool:
    from image_correction.openai_count_route import count_media_receipts

    expected = openai_edit_count_trial(set_sha256, request.request_id, request.original_prompt)
    return (
        proof is not None
        and proof.request_id == request.request_id
        and proof.original_sha256 is None
        and proof.claim_sha256 == expected.claim_sha256
        and proof.trial_registration_sha256 == expected.registration_sha256
        and (proof.source_receipt, proof.candidate_receipt) == count_media_receipts(request)
        and prompt_sha256 == observation_prompt(request).prompt_sha256
    )


def _verify_openai_report_transfers(
    report: CountQualificationReport, settings: RuntimeSettings, paths: ProjectPaths
) -> str:
    block = settings.openai_vlm
    correction = settings.correction
    if block is None or block.capability.vision is None or correction is None:
        raise CountQualificationError("OpenAI count report needs its edit profile")
    vision = block.capability.vision
    max_bytes = min(correction.service.max_image_bytes, vision.max_image_bytes)
    try:
        grants, _, variant = block.resolve_grant(paths)
        cases = {case.case_id: case for case in report.count_set.cases}
        reader = reader_identity(report.route)
        trial_set = (
            report.set_sha256 if report.rescored_from is None else report.rescored_from.set_sha256
        )
        for trial, row in zip(report.count_set.trials(), report.rows, strict=True):
            request = _trial_request(
                trial,
                project_paths=paths,
                case=cases[trial.case_id],
                reader=reader,
                allow_cloud=True,
                max_pixels=correction.service.max_image_pixels,
                max_bytes=max_bytes,
                max_pair_bytes=vision.max_total_bytes,
            )
            proof = row.openai_count
            if (
                proof is None
                or proof.variant_sha256 != variant
                or not _openai_trial_transfer_matches(request, proof, row.prompt_sha256, trial_set)
            ):
                raise CountQualificationError("OpenAI count report has a foreign trial receipt")
            trial_grant = openai_edit_count_trial(
                trial_set, request.request_id, request.original_prompt
            )
            grant = grants.get(("edit", trial_grant.registration_sha256))
            if (
                grant is None
                or grant.count_trial != trial_grant
                or grant.receipts(COUNT_STAGE) != (proof.source_receipt, proof.candidate_receipt)
            ):
                raise CountQualificationError("OpenAI count report lacks an exact trial grant")
        return variant
    except (OSError, ValueError, VisualVerifierError) as error:
        raise CountQualificationError(
            "OpenAI count report transfers could not be verified"
        ) from error


def _prepared_run(
    settings: RuntimeSettings,
    project_paths: ProjectPaths,
    count_set: CountVerifierSet,
    concurrency: int,
) -> tuple[
    CountVerifierQualificationSettings,
    dict[str, Any],
    tuple[int, int],
    dict[str, CountCase],
    tuple[Trial, ...],
]:
    """Every refusal a run makes before any call (shared by every route)."""

    if type(concurrency) is not int or concurrency < 1:
        raise CountQualificationError("concurrency must be a positive integer")
    block = qualification_settings(settings)
    if block.set_sha256 == UNREGISTERED_SHA256:
        raise CountQualificationError("set_sha256 is not registered (all zeros)")
    if set_digest(count_set) != block.set_sha256:
        raise CountQualificationError("the count set digest differs from set_sha256")
    route = route_identity(settings)
    # The set bound keeps REPORT_RESERVE_BYTES for this; refused here, before any call.
    if len(_report_text({"route": route}).encode("utf-8")) > MAX_ROUTE_BYTES:
        raise CountQualificationError(
            f"the route identity exceeds {MAX_ROUTE_BYTES} bytes, so the report could exceed "
            "its size bound"
        )
    correction = settings.correction
    if correction is None:  # qualification_settings already refused; kept for the type checker
        raise CountQualificationError("correction is not configured")
    max_pixels = correction.service.max_image_pixels
    max_bytes = correction.service.max_image_bytes
    # OpenAI's streaming preflight validates each request under its stricter transfer bounds.
    for case in () if route["kind"] == PROVIDER_OPENAI else count_set.cases:
        read_image(
            project_paths,
            case.source_image,
            case.source_sha256,
            ImageRole.SOURCE,
            max_pixels,
            max_bytes,
        )
        read_image(
            project_paths,
            case.candidate_image,
            case.candidate_sha256,
            ImageRole.CANDIDATE,
            max_pixels,
            max_bytes,
        )
    cases = {case.case_id: case for case in count_set.cases}
    trials = count_set.trials()
    if (
        route["kind"] == PROVIDER_OPENAI
        and report_bytes_bound(count_set.model_dump(mode="json"), trials)
        + len(trials) * OPENAI_PROOF_ROW_BYTES
        > MAX_REPORT_BYTES
    ):
        raise CountQualificationError("OpenAI COUNT proof rows could exceed the report size bound")
    return block, route, (max_pixels, max_bytes), cases, trials


async def run_qualification(
    settings: RuntimeSettings,
    project_paths: ProjectPaths,
    count_set: CountVerifierSet,
    verifier: CountVerifier,
    *,
    concurrency: int,
    clock: Callable[[], float] = time.monotonic,
    preflight: Callable[[Iterable[VisualVerificationRequest]], None] | None = None,
) -> CountQualificationReport:
    """Run every claim of the registered set once through ``verifier``; build the report.

    Refused before any call: no thresholds block, an unregistered or different set digest,
    an unqualifiable or oversized route, an image that does not read, hash or decode (an
    oversized set is already refused when it is validated), or a ``preflight`` refusal of
    the whole batch of requests (the claude route's budget, pre-mortem Flaw 4). Calls run on
    a dynamic pool of ``concurrency`` workers; a failed call is a failed row (the run cannot
    pass); a ``CountRouteStopError`` (a refused paid call) and any other error abort the run
    without a report.
    """

    block, route, (max_pixels, max_bytes), cases, trials = _prepared_run(
        settings, project_paths, count_set, concurrency
    )
    reader = reader_identity(route)
    allow_cloud = route["kind"] in CLOUD_CALL_ROUTES
    openai_route = route["kind"] == PROVIDER_OPENAI
    max_pair_bytes = None
    if openai_route:
        block_openai = settings.openai_vlm
        if preflight is None or block_openai is None or block_openai.capability.vision is None:
            raise CountQualificationError("OpenAI edit COUNT requires whole-batch vision preflight")
        vision = block_openai.capability.vision
        max_bytes = min(max_bytes, vision.max_image_bytes)
        max_pair_bytes = vision.max_total_bytes
    if preflight is not None:
        requests = (
            _trial_request(
                trial,
                project_paths=project_paths,
                case=cases[trial.case_id],
                reader=reader,
                allow_cloud=allow_cloud,
                max_pixels=max_pixels,
                max_bytes=max_bytes,
                max_pair_bytes=max_pair_bytes,
            )
            for trial in trials
        )
        preflight(requests if openai_route else tuple(requests))
    rows: list[TrialRow | None] = [None] * len(trials)
    pending = iter(range(len(trials)))

    async def worker() -> None:
        # Dynamic dispatch: each worker takes the next unclaimed trial when it is free.
        for index in pending:
            trial = trials[index]
            rows[index] = await _run_trial(
                trial,
                project_paths=project_paths,
                case=cases[trial.case_id],
                verifier=verifier,
                reader=reader,
                allow_cloud=allow_cloud,
                max_pixels=max_pixels,
                max_bytes=max_bytes,
                max_pair_bytes=max_pair_bytes,
                clock=clock,
                set_sha256=block.set_sha256,
            )

    try:
        async with asyncio.TaskGroup() as group:
            for _ in range(min(concurrency, len(trials))):
                group.create_task(worker())
    except ExceptionGroup as group:
        first = group.exceptions[0]
        if isinstance(first, CountRouteStopError):
            raise CountQualificationError(
                f"the run stopped at a refused route call ({first}); no report is written"
            ) from None
        raise first from None
    finished = tuple(row for row in rows if row is not None)
    if len(finished) != len(trials):
        raise CountQualificationError("the run ended before every claim was called")
    thresholds = thresholds_of(block)
    summary = summarise(finished, thresholds)
    return CountQualificationReport(
        schema_version="count-verifier-qualification/2",
        set_sha256=block.set_sha256,
        count_set=count_set,
        route_sha256=identity_digest(route),
        route=route,
        thresholds=thresholds,
        concurrency=concurrency,
        rows=finished,
        summary=summary,
        passed=summary.passed,
    )


def read_member_report(
    project_paths: ProjectPaths, candidate: str | Path, *, label: str = "member report"
) -> tuple[CountQualificationReport, str]:
    """A report under ``runs/`` and its canonical digest (validated on read)."""

    try:
        path = project_paths.resolve(
            candidate, approved_directories=REPORT_DIRECTORIES, require_exists=True
        )
    except ProjectPathError as error:
        raise CountQualificationError(f"{label} path is refused: {error}") from error
    document = _read_json(path, limit=MAX_REPORT_BYTES, label=label)
    try:
        report = CountQualificationReport.model_validate(document)
    except ValidationError as error:
        raise _invalid(label, error) from None
    return report, identity_digest(document)


def _member_reading(kind: MemberKind, row: TrialRow) -> MemberReading:
    return MemberReading(
        kind=kind,
        outcome=row.outcome,
        error_code=row.error_code,
        prompt_sha256=row.prompt_sha256,
        status=row.status,
        count=row.count,
        latency_seconds=row.latency_seconds,
        sam=row.sam,
    )


def combine_agreement(
    settings: RuntimeSettings,
    count_set: CountVerifierSet,
    members: Sequence[tuple[CountQualificationReport, str]],
) -> CountQualificationReport:
    """The agreement report of two member reports, without any call (design 5, 6).

    Refused by name unless the configured route is ``agreement``, the set is the registered
    one, and there is exactly one report per member kind, each on that set with the
    profile's thresholds, with its stated digest, and with a route equal field by field to
    the member's configured identity (a ``/1`` report reads as ``vlm``). Each row holds both
    member readings and its status is ``agreement_reading``'s; the verdict is recomputed from
    the combined rows (a member need not pass alone).
    """

    block = qualification_settings(settings)
    if block.set_sha256 == UNREGISTERED_SHA256:
        raise CountQualificationError("set_sha256 is not registered (all zeros)")
    if set_digest(count_set) != block.set_sha256:
        raise CountQualificationError("the count set digest differs from set_sha256")
    route = route_identity(settings)
    if route["kind"] != "agreement":
        raise CountQualificationError("the configured count route is not agreement")
    if len(_report_text({"route": route}).encode("utf-8")) > MAX_ROUTE_BYTES:
        raise CountQualificationError(f"the route identity exceeds {MAX_ROUTE_BYTES} bytes")
    identities = route["agreement"]["members"]
    thresholds = thresholds_of(block)
    by_kind: dict[str, tuple[CountQualificationReport, str]] = {}
    for report, digest in members:
        kind = report_route_kind(report)
        if kind not in identities or kind in by_kind:
            raise CountQualificationError(
                f"member report of route {kind} is not one of the members {sorted(identities)}"
                " (one report per member)"
            )
        if report_digest(report) != digest:
            raise CountQualificationError(f"member report {kind} differs from its digest")
        if report.set_sha256 != block.set_sha256:
            raise CountQualificationError(f"member report {kind} is of another set")
        if report.thresholds != thresholds:
            raise CountQualificationError(f"member report {kind} has other thresholds")
        expected = {"kind": kind, kind: identities[kind]}
        refuse_stale_route(comparable_route(report), what=f"member report {kind}")
        differences = route_differences(comparable_route(report), expected)
        if differences:
            raise CountQualificationError(
                f"member report {kind} was qualified on another route: " + ", ".join(differences)
            )
        by_kind[kind] = (report, digest)
    order = tuple(sorted(identities))
    if tuple(sorted(by_kind)) != order:
        raise CountQualificationError(f"the agreement needs one report of each member {order}")
    trials = count_set.trials()
    rows: list[TrialRow] = []
    for index, trial in enumerate(trials):
        readings = tuple(_member_reading(kind, by_kind[kind][0].rows[index]) for kind in order)
        outcome, code, status, count = agreement_reading(trial, readings)
        rows.append(
            _row(
                trial,
                outcome,
                code,
                None,
                status,
                count,
                sum(item.latency_seconds for item in readings),
                agreement=AgreementReading(members=(readings[0], readings[1])),
            )
        )
    summary = summarise(rows, thresholds, AGREEMENT_KIND_REVISIONS)
    references = tuple(
        AgreementMemberReport(
            kind=kind,
            report_sha256=by_kind[kind][1],
            route_sha256=identity_digest({"kind": kind, kind: identities[kind]}),
        )
        for kind in order
    )
    return CountQualificationReport(
        schema_version="count-verifier-qualification/2",
        set_sha256=block.set_sha256,
        count_set=count_set,
        route_sha256=identity_digest(route),
        route=route,
        thresholds=thresholds,
        # The members ran separately; the larger of their concurrencies is reported.
        concurrency=max(item[0].concurrency for item in by_kind.values()),
        rows=tuple(rows),
        summary=summary,
        passed=summary.passed,
        members=(references[0], references[1]),
    )


def _kind_revisions(kind: CountRouteKind) -> Mapping[str, str]:
    if kind == "sam":
        return SAM_KIND_REVISIONS
    if kind == "agreement":
        return AGREEMENT_KIND_REVISIONS
    return KIND_REVISIONS


def rescore_rows(trials: Sequence[Trial], rows: Sequence[TrialRow]) -> tuple[TrialRow, ...]:
    """Decision 326: each row's reading unchanged, its flags and accepted record re-derived.

    The reading is everything the call returned (outcome, error code, prompt digest,
    status, count, latency, the sam or agreement reading); ``row_flags`` and
    ``accepted_match`` judge it against ``trials``, exactly as a live run does.
    """

    if len(trials) != len(rows):
        raise CountQualificationError("rescoring needs one row per claim of the set")
    rescored: list[TrialRow] = []
    for trial, row in zip(trials, rows, strict=True):
        if (trial.case_id, trial.index, trial.claim, trial.candidate_sha256) != (
            row.case_id,
            row.index,
            row.claim,
            row.candidate_sha256,
        ):
            raise CountQualificationError(f"row {row.case_id}.{row.index} is not the set's claim")
        rescored.append(
            _row(
                trial,
                row.outcome,
                row.error_code,
                row.prompt_sha256,
                row.status,
                row.count,
                row.latency_seconds,
                row.sam,
                row.agreement,
                row.openai_count,
            )
        )
    return tuple(rescored)


def rescore_report(
    source: CountQualificationReport,
    *,
    source_path: str,
    source_sha256: str,
    count_set: CountVerifierSet,
) -> CountQualificationReport:
    """Decision 326: ``source``'s readings rescored on ``count_set``, without any call.

    Refused by name unless ``source`` is a live (not rescored) report on a
    ``count-verifier-set/1`` or ``/3`` set, ``source_sha256`` is its canonical digest, and
    ``count_set`` is the matching ``/2`` or ``/3`` set whose source set (``source_set``: the
    same document without the accepted alternatives) has exactly the report's set digest, so
    every case, image, claim, language and count matches. The route, its digest, the
    thresholds, the concurrency and any member references are kept; the rows are
    ``rescore_rows``'s, the summary and verdict are recomputed, and ``rescored_from`` names
    the source report.
    """

    if source.rescored_from is not None:
        raise CountQualificationError("a rescored report is never rescored again")
    if report_digest(source) != source_sha256:
        raise CountQualificationError("the source report differs from its digest")
    reads = source.count_set.schema_version
    if reads not in (SET_SCHEMA, SET_SCHEMA_LABELLED):
        raise CountQualificationError(
            f"rescoring reads a report on a {SET_SCHEMA} or {SET_SCHEMA_LABELLED} set "
            "(decision 326: no alternatives to accepted alternatives only)"
        )
    writes = SET_SCHEMA_ALTERNATIVES if reads == SET_SCHEMA else SET_SCHEMA_LABELLED
    # A /3 set equal to the report's own set carries no alternatives: nothing to rescore.
    if count_set.schema_version != writes or set_digest(count_set) == source.set_sha256:
        raise CountQualificationError(
            f"rescoring writes a report on a {writes} set (accepted alternatives)"
        )
    if set_digest(source_set(count_set)) != source.set_sha256:
        raise CountQualificationError(
            "the new set was not built from the report's set: without its accepted "
            "alternatives it must equal it exactly (cases, images, claims, languages, counts)"
        )
    rows = rescore_rows(count_set.trials(), source.rows)
    summary = summarise(rows, source.thresholds, _kind_revisions(report_route_kind(source)))
    return CountQualificationReport(
        schema_version=source.schema_version,
        set_sha256=set_digest(count_set),
        count_set=count_set,
        route_sha256=source.route_sha256,
        route=deep_thaw(source.route),
        thresholds=source.thresholds,
        concurrency=source.concurrency,
        rows=rows,
        summary=summary,
        passed=summary.passed,
        members=source.members,
        rescored_from=RescoredFrom(
            report_path=source_path, report_sha256=source_sha256, set_sha256=source.set_sha256
        ),
    )


ConceptClientContext = Callable[[], AbstractContextManager[ConceptClient]]
ConceptKey = tuple[str, frozenset[str]]


def concept_job_sha256(set_sha256: str) -> str:
    """The original-prompt identity of a set's cloud concept qualification job (decision 564).

    A qualification run has no user prompt, so the job the pinned arm manifest registers (mode
    ``edit``) is named by the registered set and the concept prompt revision; a new set or a new
    revision is a new job. No call is made to derive it."""

    return hashlib.sha256(
        "\x00".join((CONCEPT_JOB_LABEL, set_sha256, SAM_CONCEPT_REVISION)).encode("utf-8")
    ).hexdigest()


@dataclass(frozen=True, slots=True)
class ConceptPlan:
    """The cloud calls a set needs, from its claims alone (no profile, no call)."""

    set_sha256: str
    distinct: tuple[ConceptKey, ...]
    converted: tuple[ConceptKey, ...]

    @property
    def calls(self) -> int:
        """K: one provider call per converted key (an English claim converts nothing)."""

        return len(self.converted)


def concept_plan(count_set: CountVerifierSet, *, verbatim_languages: frozenset[str]) -> ConceptPlan:
    """Distinct (ENTITY text, claim language set) keys of ``count_set``, in trial order, and the
    ones the cloud translator would be asked about (the run's own key rule, under the profile's
    ``sam.verbatim_languages``)."""

    keys = tuple(dict.fromkeys((trial.entity, trial.languages) for trial in count_set.trials()))
    return ConceptPlan(
        set_digest(count_set),
        keys,
        tuple(
            key for key in keys if concept_source(key[1], verbatim_languages) == "vlm_english_v1"
        ),
    )


def require_translator_reading(conversions: int) -> None:
    """Refuse, before any call, a run whose translator would make no reading (decision 564).

    A set whose claims are all exactly English converts nothing, so the translator under
    qualification (cloud or local) would read nothing and the report would bind it as qualified
    without evidence. ``verified_route`` refuses such a report as well (a hand-edited one)."""

    if conversions < 1:
        raise CountQualificationError(
            "the set converts no ENTITY text (every claim is exactly English): the translator "
            "under qualification would make no reading, so there is nothing to qualify"
        )


def concept_job_family(set_sha256: str) -> str:
    """The ledger job-id prefix shared by every job of a set's qualification (smoke and runs).

    Each invocation books its own ledger job (``<family>.smoke.<owner>``, ``<family>.<owner>``)
    because a call id never repeats; the family is what the run ceiling counts together."""

    return f"count-qual-{set_sha256[:12]}"


def bind_concept_client(
    client: ConceptClient, settings: RuntimeSettings, set_sha256: str, job_id: str, *, calls: int
) -> None:
    """Bind a cloud client to the set's qualification job and refuse before the first call.

    The client must be the configured provider's (a local client under a cloud translator
    identity, or the reverse, would write a report about a translator that did not read). A
    job the pinned manifest or the cloud policy does not admit is refused by name here, so the
    run neither spends a call nor ends as a failed row. ``calls`` is what this invocation is
    about to make: the operator ceiling (counted with what the set's earlier jobs booked) and
    the provider window must hold it, else the run is refused before its first call."""

    from image_correction.concept_provider_clients import CloudConceptClient

    sam = None if settings.count_verification is None else settings.count_verification.sam
    provider = None if sam is None else sam.concept_provider_id
    cloud = provider not in {None, PROVIDER_LOCAL}
    if not cloud:
        if isinstance(client, CloudConceptClient):
            raise CountQualificationError("a cloud concept client under a local concept provider")
        return
    if not isinstance(client, CloudConceptClient) or client.provider_id != provider:
        raise CountQualificationError(
            f"the concept client is not the configured {provider} provider's"
        )
    client.bind_job(
        job_id=job_id,
        allow_cloud=settings.policy.allow_cloud is True,
        original_prompt_sha256=concept_job_sha256(set_sha256),
    )
    refusal = client.admission_refusal()
    if refusal is not None:
        raise CountQualificationError(
            f"the cloud concept qualification job is not admitted before its first call: {refusal}"
        )
    refusal = client.capacity_refusal(calls, job_family=concept_job_family(set_sha256) + ".")
    if refusal is not None:
        raise CountQualificationError(
            f"the cloud concept ceiling or window cannot hold {calls} call(s) before the first "
            f"call: {refusal}"
        )


@dataclass(frozen=True, slots=True)
class ConceptSmoke:
    """The smoke's conversion and the calls the ledger booked for it (read, never assumed).

    ``booked`` is the ledger's count of the set's qualification jobs after the smoke minus
    before it (``None`` when the ledger could not be read afterwards)."""

    key: ConceptKey
    record: SamConceptRecord
    booked: int | None


def run_concept_smoke(
    settings: RuntimeSettings,
    count_set: CountVerifierSet,
    *,
    concept_client: ConceptClientContext,
    owner_run_id: str,
) -> ConceptSmoke:
    """One real conversion of the plan's first converted key; no report, no SAM.

    The refusals are the run's (route sam, registered set), then the job is bound and admitted
    like a run's. A set with no converted key has nothing to smoke."""

    block = qualification_settings(settings)
    if block.set_sha256 == UNREGISTERED_SHA256:
        raise CountQualificationError("set_sha256 is not registered (all zeros)")
    if set_digest(count_set) != block.set_sha256:
        raise CountQualificationError("the count set digest differs from set_sha256")
    route = route_identity(settings)
    count_block = settings.count_verification
    if route["kind"] != "sam" or count_block is None or count_block.sam is None:
        raise CountQualificationError("the configured count route is not sam")
    timeout = count_block.sam.concept_timeout_seconds
    if timeout is None:
        raise CountQualificationError("count_verification.sam.concept_timeout_seconds is unset")
    plan = concept_plan(count_set, verbatim_languages=frozenset(count_block.sam.verbatim_languages))
    if not plan.converted:
        raise CountQualificationError("the set converts no ENTITY text: there is nothing to smoke")
    key = plan.converted[0]
    job_id = concept_job_family(block.set_sha256)
    with concept_client() as client:
        bind_concept_client(
            client, settings, block.set_sha256, f"{job_id}.smoke.{owner_run_id}", calls=1
        )
        before = _booked_calls(client, job_id)
        record = english_concept(
            job_id=job_id,
            entity=key[0],
            languages=key[1],
            client=client,
            vlm_identity_sha256=identity_digest(route["sam"]["concept"]["translator"]),
            owner_run_id=owner_run_id,
            timeout_seconds=float(timeout),
            verbatim_languages=concept_verbatim_languages(route["sam"]),
        )
        after = _booked_calls(client, job_id)
    booked = None if before is None or after is None else after - before
    return ConceptSmoke(key, record, booked)


def _booked_calls(client: ConceptClient, job_family: str) -> int | None:
    """The calls the ledger holds under the set's qualification jobs, or ``None`` (not read)."""

    from image_correction.concept_provider_clients import CloudConceptClient

    if not isinstance(client, CloudConceptClient):
        return None
    try:
        return client.booked_calls(job_family + ".")
    except Exception:  # an unreadable ledger is reported as unknown, never as a number
        return None


def _sam_trial_reading(
    concept: SamConceptRecord,
    candidate: SamImageCount | None,
    source: SamImageCount | None,
) -> SamTrialReading:
    def compact(record: SamImageCount | None) -> SamCountReading | None:
        if record is None:
            return None
        return SamCountReading(
            status=record.status, count=record.count, response_sha256=record.sam_response_sha256
        )

    return SamTrialReading(
        concept_sha256=record_sha256(concept),
        concept_source=concept.concept_source,
        phrase=concept.phrase,
        concept_refusal=concept.refusal,
        candidate=compact(candidate),
        source=compact(source),
    )


async def run_sam_qualification(
    settings: RuntimeSettings,
    project_paths: ProjectPaths,
    count_set: CountVerifierSet,
    *,
    concept_client: ConceptClientContext | None,
    sam_executor: SamCountExecutor | None,
    concurrency: int,
    owner_run_id: str,
    clock: Callable[[], float] = time.monotonic,
) -> CountQualificationReport:
    """Run every claim of the registered set through the ``sam`` route; build the report.

    Two phases, one heavy model at a time (design 4a, 6): first every distinct (ENTITY text,
    claim language set) gets its English concept (verbatim for an exactly-English claim,
    otherwise one call through ``concept_client``, whose context owns the VLM and releases
    it on exit); then SAM counts every concept on each image it is needed on, one request
    per image, on a dynamic pool of ``concurrency`` workers. The refusals before any call are
    ``run_qualification``'s. A failed VLM or SAM call, or a SAM answer from another identity,
    is a failed row (the run cannot pass); a refused concept, an over-limit, review-required
    or resource-limited count is a measured unverifiable reading.
    """

    block, route, (max_pixels, max_bytes), cases, trials = _prepared_run(
        settings, project_paths, count_set, concurrency
    )
    count_block = settings.count_verification
    if route["kind"] != "sam" or count_block is None or count_block.sam is None:
        raise CountQualificationError("the configured count route is not sam")
    concept_timeout = count_block.sam.concept_timeout_seconds
    if concept_timeout is None:  # the config validator already requires it for route sam
        raise CountQualificationError("count_verification.sam.concept_timeout_seconds is unset")
    sam_timeout = count_block.sam.timeout_seconds
    identity = sam_count_identity(settings)
    translator_sha256 = identity_digest(route["sam"]["concept"]["translator"])
    guard = concept_guard(route["sam"])
    job_id = concept_job_family(block.set_sha256)

    keys = tuple(dict.fromkeys((trial.entity, trial.languages) for trial in trials))
    concepts: dict[tuple[str, frozenset[str]], SamConceptRecord] = {}

    def concept_of(key: tuple[str, frozenset[str]], client: ConceptClient | None) -> None:
        concepts[key] = english_concept(
            job_id=job_id,
            entity=key[0],
            languages=key[1],
            client=client,
            vlm_identity_sha256=translator_sha256,
            owner_run_id=owner_run_id,
            timeout_seconds=float(concept_timeout),
            verbatim_languages=guard.verbatim_languages,
        )

    converted = [
        key for key in keys if concept_source(key[1], guard.verbatim_languages) == "vlm_english_v1"
    ]
    require_translator_reading(len(converted))
    for key in keys:
        if key not in converted:
            concept_of(key, None)  # verbatim: no call
    if concept_client is None:
        for key in converted:
            concept_of(key, None)
    else:

        def convert_all() -> None:
            with concept_client() as client:
                # A cloud client is bound to this run's own job (a rerun never reuses a ledger
                # job or call id) and admitted, with its ceiling and window, before its first
                # call (decision 564).
                bind_concept_client(
                    client,
                    settings,
                    block.set_sha256,
                    f"{job_id}.{owner_run_id}",
                    calls=len(converted),
                )
                for key in converted:
                    concept_of(key, client)

        await asyncio.to_thread(convert_all)

    # SAM phase: the concepts each image needs (candidate always; source for relative).
    needed: dict[str, tuple[str, str, ImageRole, list[str]]] = {}
    for trial in trials:
        phrase = concepts[(trial.entity, trial.languages)].phrase
        if phrase is None:
            continue
        case = cases[trial.case_id]
        images = [(case.candidate_image, case.candidate_sha256, ImageRole.CANDIDATE)]
        if trial.kind == "relative":
            images.append((case.source_image, case.source_sha256, ImageRole.SOURCE))
        for path, sha256, role in images:
            entry = needed.setdefault(sha256, (path, sha256, role, []))
            if phrase not in entry[3]:
                entry[3].append(phrase)
    counts: dict[tuple[str, str], SamImageCount] = {}
    elapsed: dict[str, float] = {}
    pending = iter(tuple(needed.values()))

    def count_image(path: str, sha256: str, role: ImageRole, phrases: list[str]) -> None:
        payload = read_image(project_paths, path, sha256, role, max_pixels, max_bytes)
        started = clock()
        records = count_on_image(
            executor=sam_executor,
            identity=identity,
            request_id=f"count-qual.{sha256[:24]}",
            image_id=f"count-image.{sha256[:24]}",
            image_sha256=sha256,
            image_bytes=payload.data,
            width=payload.descriptor.size.width,
            height=payload.descriptor.size.height,
            phrases=phrases,
            timeout_seconds=sam_timeout,
        )
        elapsed[sha256] = max(0.0, clock() - started)
        for record in records:
            counts[(sha256, record.phrase)] = record

    async def worker() -> None:
        # Dynamic dispatch: each worker takes the next uncounted image when it is free.
        for path, sha256, role, phrases in pending:
            await asyncio.to_thread(count_image, path, sha256, role, phrases)

    try:
        async with asyncio.TaskGroup() as group:
            for _ in range(min(concurrency, max(1, len(needed)))):
                group.create_task(worker())
    except ExceptionGroup as group:
        raise group.exceptions[0] from None

    rows: list[TrialRow] = []
    for trial in trials:
        concept = concepts[(trial.entity, trial.languages)]
        case = cases[trial.case_id]
        if concept.phrase is None:
            reading = _sam_trial_reading(concept, None, None)
            if concept.refusal == "sam_concept_vlm_failed":
                rows.append(_failed_row(trial, concept.refusal, 0.0, reading))
            else:
                rows.append(
                    _row(
                        trial,
                        "answered",
                        None,
                        None,
                        RequirementStatus.UNVERIFIABLE,
                        None,
                        0.0,
                        reading,
                    )
                )
            continue
        candidate = counts[(case.candidate_sha256, concept.phrase)]
        source = counts[(case.source_sha256, concept.phrase)] if trial.kind == "relative" else None
        reading = _sam_trial_reading(concept, candidate, source)
        latency = elapsed.get(case.candidate_sha256, 0.0)
        failure = next(
            (
                item.status
                for item in (candidate, source)
                if item is not None and item.status in SAM_FAILED_CALLS
            ),
            None,
        )
        if failure is not None:
            rows.append(_failed_row(trial, failure, latency, reading))
            continue
        guarded_candidate, guarded_source = (clean_count(candidate), clean_count(source))
        status, observation = sam_reading(
            trial.claim,
            trial.entity,
            guarded_candidate,
            relative=trial.kind == "relative",
            source=guarded_source,
            fields=True,
            reading=trial.reading,
        )
        rows.append(_row(trial, "answered", None, None, status, observation, latency, reading))
    thresholds = thresholds_of(block)
    summary = summarise(rows, thresholds, SAM_KIND_REVISIONS)
    return CountQualificationReport(
        schema_version="count-verifier-qualification/2",
        set_sha256=block.set_sha256,
        count_set=count_set,
        route_sha256=identity_digest(route),
        route=route,
        thresholds=thresholds,
        concurrency=concurrency,
        rows=tuple(rows),
        summary=summary,
        passed=summary.passed,
    )


__all__ = [
    "AGREEMENT_KIND_REVISIONS",
    "AGREEMENT_MEMBER_FAILED",
    "AGREEMENT_RULE",
    "CLAUDE_CONCEPT_FIELDS",
    "CLAUDE_ROUTE_FIELDS",
    "CONCEPT_JOB_LABEL",
    "KIND_REVISIONS",
    "MAX_ALTERNATIVE_COUNTS",
    "REPORT_ROUTE_KINDS",
    "REPORT_SCHEMA",
    "REPORT_SCHEMA_V1",
    "REQUALIFICATION_CODE",
    "SAM_FAILED_CALLS",
    "SAM_KIND_REVISIONS",
    "SET_SCHEMA",
    "SET_SCHEMA_ALTERNATIVES",
    "UNREGISTERED_SHA256",
    "AcceptedMatch",
    "AgreementMemberReport",
    "AgreementReading",
    "ConceptGuard",
    "ConceptPlan",
    "ConceptSmoke",
    "CountCase",
    "CountQualificationError",
    "CountQualificationReport",
    "CountReading",
    "CountRouteStopError",
    "CountVerifier",
    "CountVerifierSet",
    "KindSummary",
    "MemberReading",
    "QualificationSummary",
    "QualifiedCountRoute",
    "QualifiedKind",
    "QualifiedSam",
    "RescoredFrom",
    "SamCountReading",
    "SamTrialReading",
    "Thresholds",
    "Trial",
    "TrialRow",
    "accepted_match",
    "agreement_reading",
    "agreement_route_identity",
    "bind_concept_client",
    "case_trials",
    "claude_route_identity",
    "cloud_translator_identity",
    "combine_agreement",
    "comparable_route",
    "concept_guard",
    "concept_job_family",
    "concept_job_sha256",
    "concept_plan",
    "concept_verbatim_languages",
    "load_report",
    "load_set",
    "noun_binding_problem",
    "noun_occurrences",
    "noun_quote_problem",
    "qualification_settings",
    "read_image",
    "read_member_report",
    "reader_identity",
    "refuse_stale_route",
    "report_bytes_bound",
    "report_digest",
    "report_language_sets",
    "report_route_kind",
    "require_translator_reading",
    "rescore_report",
    "rescore_rows",
    "route_differences",
    "route_identity",
    "row_flags",
    "run_concept_smoke",
    "run_qualification",
    "run_sam_qualification",
    "sam_count_identity",
    "sam_route_identity",
    "set_digest",
    "source_set",
    "summarise",
    "thresholds_of",
    "translator_reading_count",
    "trial_request",
    "verified_route",
    "vlm_route_identity",
    "write_report",
]
