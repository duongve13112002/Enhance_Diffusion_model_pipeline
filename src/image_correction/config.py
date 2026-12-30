"""Validated Sprint 1 configuration without credential loading."""

from __future__ import annotations

import hashlib
import importlib.util
import ipaddress
import json
import math
import os
import re
import unicodedata
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import timedelta
from fractions import Fraction
from pathlib import Path, PurePosixPath, PureWindowsPath
from types import MappingProxyType
from typing import Annotated, Any, ClassVar, Final, Literal, Self, cast, get_args
from urllib.parse import urlsplit

import yaml
from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    SerializerFunctionWrapHandler,
    StrictBool,
    StrictFloat,
    StrictInt,
    StrictStr,
    StringConstraints,
    ValidationError,
    ValidationInfo,
    ValidatorFunctionWrapHandler,
    field_serializer,
    field_validator,
    model_serializer,
    model_validator,
)

from image_correction.image_vector_cache import IMAGE_VECTOR_FAMILIES, ImageVectorSettings
from image_correction.reference_representatives import ReferenceSelectionSettings
from image_correction.references import ConceptKind, ReferenceRole
from image_correction.wait_limits import SQLITE_COUNT_LIMIT_MAX

from .call_limits import (
    CALL_LIMIT_KEYS,
    CALL_LIMIT_MAPPING_KEYS,
    UNLIMITED_WORDS,
    CallLimit,
    CallLimitOrZero,
    admits,
    fits_within,
)
from .capture_directory_guard import CaptureNeighbours, directory_parts, parts_overlap
from .change_kinds import (
    ChangeKind,
    ChangeScope,
    GrantList,
    flags_from_pairs,
    grant_pairs,
    validate_grants,
)
from .claude_capabilities import ClaudeModelCapabilities, load_capabilities, resolve_claude_storage
from .claude_settings import (
    CLAUDE_CONCEPT_SELECT_ROLE,
    CLAUDE_MODEL_MEMORY_ROLE,
    CLAUDE_NAMED_EDIT_PROFILE_CONTEXT,
    CLAUDE_PRIMARY_REWRITE_ROLE,
    CLAUDE_PROVIDER_ID,
    CLAUDE_REFERENCE_VERIFY_ROLE,
    CLAUDE_SAM_CONCEPT_ROLE,
    ClaudeCallRole,
    ClaudeSettings,
)
from .concept_pool_contracts import MAX_WIRE_POOL_CONCEPTS
from .concept_pool_contracts import ConceptRestoredScoring as ConceptRestoredScoring
from .concept_retrieval_contracts import MAX_WIRE_TEXT_CHARACTERS
from .concept_selection_schema import SelectionBatchPolicy
from .contracts import (
    ENHANCER_LEDGER_CALLS,
    ENHANCER_REWRITE_CALLS,
    LEGACY_PLACEMENT_PROPOSAL_MAX_BYTES,
    PLANNER_ATTEMPT_PROTOCOL_LIMIT,
    CountRemovalTieBreakPolicy,
    PlannerWireRevision,
    RegistryId,
    Sha256Digest,
)
from .csv_glossary import (
    CompiledGlossary,
    GlossaryError,
    load_configured_glossary,
)
from .deterministic_composite import (
    DILATION_BELOW_FEATHER_MESSAGE,
    MAX_PNG_COMPRESS_LEVEL,
    MaskDilationOperation,
    dilation_inside_feather,
)
from .embedding_families import (
    EMBEDDING_IMAGE_MEDIA_TYPES,
    IMAGE_EMBEDDING_FAMILIES,
    MISTRAL_EMBEDDING_FAMILY,
    MISTRAL_EMBEDDING_REVISION,
    EmbeddingFamily,
    EmbeddingModality,
    MistralImageSettings,
    validate_embedding_family_contract,
)
from .embedding_families import approved_identity as approved_embedding_identity
from .embedding_inputs import base64_encoded_length
from .embedding_resources import embedding_device_ids, validate_embedding_resources
from .endpoint_settings import (
    DispatchSettings,
    EndpointEntry,
    check_dispatch_block,
    endpoint_alias_input,
    endpoint_urls,
    refuse_endpoint_list,
    refuse_removed_max_attempts,
    single_endpoint_url,
)
from .flux2_operations import FluxGlobalEditSettings
from .flux_prompt_contract import FLUX_IMAGES_MODEL_VARIANTS
from .gemini_call_ledger import GEMINI_CALL_LIMIT_STORAGE_BOUND
from .gemini_models import (
    GEMINI_REVIEWED_MODELS,
    GeminiModelKind,
    require_output_resolution,
    require_reviewed_gemini_model,
)
from .gemini_vlm_manifest import GeminiJobManifest, load_gemini_job_manifest
from .gemini_vlm_settings import (
    GEMINI_AUDIT_STAGE,
    GEMINI_COUNT_STAGE,
    GEMINI_EDIT_PLANNER_STAGE,
    GEMINI_EDIT_VERIFIER_STAGE,
    GEMINI_ENHANCEMENT_STAGE,
    GEMINI_MODEL_MEMORY_STAGE,
    GEMINI_READER_STAGE,
    GEMINI_REFERENCE_JUDGE_STAGE,
    GEMINI_REFERENCE_VERIFY_STAGE,
    GEMINI_SAM_CONCEPT_STAGE,
    GEMINI_VLM_STAGE_MODE_SETS,
    GeminiVlmSettings,
)
from .generation_registry import (
    GEMINI_FLASH_LITE_MAX_EXTRA_REFERENCES as GEMINI_FLASH_LITE_MAX_EXTRA_REFERENCES,
)
from .generation_registry import (
    LEGACY_GENERATION_MESSAGE,
    DeadlineInfeasibleError,
    GeminiGeneratorSettings,
    GeneratorSettings,
    OpenAIImageGeneratorSettings,
    check_deadline_feasible,
)
from .generation_registry import GenerationPipelineSettings as GeneratorRegistrySettings
from .global_structure_metrics import GlobalStructureParameters
from .image_generation import (
    GEOMETRY_MULTIPLE,
    MAX_CANDIDATES_PER_JOB,
    FluxGenerationSettings,
    GenerationError,
    GenerationSettings,
    limit_detail,
    strict_generation_json,
)
from .image_generation_client import GenerationClientSettings
from .image_transfer import ImageTransferSettings
from .knowledge_text_projection import (
    LexicalColumn,
    LexicalForm,
    TextProjection,
    validate_lexical_column_weights,
)
from .language_tag import LanguageTag
from .method_registry import DenseBackend, DiagnosticProvider, FusionAlgorithm, LexicalBackend
from .model_artifacts import APPROVED_VLM_GGUF_IDENTITIES, QWEN4_LMF691_MODEL_ID
from .model_memory_pass import MODEL_ID as MODEL_MEMORY_MODEL_ID
from .model_memory_pass import independence_refusal as model_memory_independence_refusal
from .model_memory_pass import provider_refusal as model_memory_provider_refusal
from .named_edit_manifest import NamedEditSettings
from .ocr_worker_wire import MAX_FRAME_BYTES as WORKER_MAX_FRAME_BYTES
from .openai_image_settings import OpenAIImageSettings
from .openai_image_settings import parse_size as parse_openai_image_size
from .openai_transport_safety import validate_openai_model_identifier
from .openai_vlm_settings import (
    ATTESTING_ROLES as OPENAI_ATTESTING_ROLES,
)
from .openai_vlm_settings import (
    MODEL_TEXT_READER_STAGE,
    PLANNER_STAGE,
    REVIEWED_READER_STAGE,
    OpenAIVlmSettings,
    check_selection_schema,
)
from .openai_vlm_settings import (
    Role as OpenAIRole,
)
from .outbound_tls import (
    OutboundTlsError,
    validate_ca_bundle_location,
    validate_ca_bundle_setting,
)
from .paths import (
    APPROVED_PROJECT_DIRECTORIES,
    ProjectPathError,
    ProjectPaths,
    is_managed_service_id,
)
from .placement_verification import normalized_model_id
from .preservation_calibration import (
    CalibrationError,
    load_manifest,
    validate_gate_precondition,
    verify_pre_registration,
)
from .preservation_metric import PreservationMetricParameters
from .prompt_contract import (
    PromptContract,
    family_for_backend,
    family_for_variant,
    projection_spec,
    refuse_legacy_contract_keys,
    upgrade_legacy_prompt_contract_keys,
    validate_route_prompt_binding,
)
from .qualification_settings import QualificationCriteria
from .reference_generation import QWEN21_MAX_CONDITION_IMAGES
from .resource_admission import check_warm_binding
from .resource_settings import ResourceCapabilities, ResourceSettings, check_capabilities
from .rights_classes import (
    RightsClassUse,
    canonical_rights_class_uses,
    parse_rights_class_uses,
)
from .sam3_contracts import SAM_QUERY_MAX_CANDIDATES, SAM_REQUEST_MAX_QUERIES, SamProvenance
from .secrets import LoadedSecret, SecretLoader
from .service_signals import Replication, StoreInterface, check_replicas
from .sqlite_driver import SqlitePolicy, sqlite_version_tuple, wal_reset_fixed
from .verifier_attestation import (
    VERIFIER_PROVIDER_RULES,
    configured_verifier_rule,
    require_listed_verifier,
    verifier_may_attest,
    verifier_provider_rule,
)
from .vlm_backends import (
    CODE_FALLBACK,
    CODE_ROLE_MISSING,
    VLM_BACKEND_MODEL_ID_PATTERN,
    BackendName,
    VlmBackendDefinition,
    VlmRoleBackendsSettings,
    bind_settings,
    bound_backend,
    compile_role_leaves,
    count_candidate_verifier_role,
    local_count_member,
    planner_writer_role,
    warn_shared_backends,
)
from .vlm_evidence import (
    EvidenceWriteFailurePolicy,
)
from .vlm_identity import (
    QWEN35_2B_SAFETENSORS_REPOSITORY,
    QWEN35_2B_SAFETENSORS_REVISION,
    RUNTIME_WEIGHT_FORMAT,
    WEIGHT_FORMAT_BITS,
    expected_server_quantization_arguments,
)
from .vlm_prompts import GENERATION_ENHANCER_PROMPT_IDS
from .vlm_provider_ids import (
    PROVIDER_CLAUDE,
    PROVIDER_GEMINI,
    PROVIDER_LOCAL,
    PROVIDER_OPENAI,
    UNKNOWN_ATTESTER_CODE,
    UNKNOWN_ID_CODE,
    attesting_provider_ids,
    profile_provider_id,
    resolve_pinned_window_ids,
    role_provider_id,
)
from .vlm_runtime import (
    MAX_SEED,
    MAX_TOP_K,
    VLM_STAGE_ROLES,
    VlmRequestParameters,
    VlmRuntime,
    VlmStageRole,
    attached_freshness_seconds,
    runtime_adapter,
    validate_stop_sequences,
)
from .vlm_selection import (
    LEGACY_VERIFIER_ROLE_MESSAGE,
    STAGE_TO_ROLE,
    VlmSelectionSettings,
    require_vision_registry_identity,
)
from .vlm_served_identity import (
    IDENTITY_MISMATCH_CODE,
    ServedModelExpectation,
    served_text_matches,
)
from .wait_limits import INT32_MAX, UINT32_MAX

MAX_CONFIG_BYTES = 262_144
# Safety-bound: cap YAML container nesting, including paths through aliases,
# before recursive composition/construction; JSON guards do not protect YAML.
MAX_CONFIG_DEPTH = 64
# Protocol-bound YAML 1.1 core tags the call-limit spelling rule reads off a scalar node.
_YAML_STR_TAG = "tag:yaml.org,2002:str"
_YAML_NULL_TAG = "tag:yaml.org,2002:null"
# Safety-bound: the only (Git-ignored) profile location that may enable the paid
# VLM diagnostic arm (R2 WP9).
_VLM_DIAGNOSTIC_PROFILE_DIRECTORY = "configs/evaluation"
# Vision keys added after profiles were written (R2 WP12-A2); absent means null. The warm
# footprint is null unless the execution warm pool is on, and then it is required.
_OPTIONAL_VISION_KEYS = frozenset({"weight_quantization", "warm_footprint", "served_model"})
# Parser-bound: the declared shape of a served model's source (owner/name, 40-hex revision).
_DECLARED_REPOSITORY = re.compile(r"[A-Za-z0-9._-]+/[A-Za-z0-9._-]+")
_DECLARED_REVISION = re.compile(r"[0-9a-f]{40}")
# Safety-bound (section 6): the digest/CLI record of offline loading, read by
# generation_listener_digest and the SAM 3 bootstrap in cli. Evidence that bound the former
# profile keys records these values. The loaders do not read it: each hard-wires
# local_files_only=True (sam3_adapter, editor_safetensors, local_editor,
# qwen21_component_mapping).
OFFLINE_ARTIFACT_LOADING: Mapping[str, bool] = MappingProxyType(
    {"local_files_only": True, "offline_only_startup": True}
)
# Wire-bound: a decision number as written in tasks/DECISIONS_INDEX.md ("275", "188a").
APPROVAL_DECISION_PATTERN = r"[0-9]{3}[a-z]?"
# Wire-bound: the warm-pool profile label, also reported in the residency status.
WARM_PROFILE_LABEL_PATTERN = r"[a-z0-9][a-z0-9._-]{0,63}"


def _validate_explicit_origins(
    origins: tuple[str, ...],
    *,
    boundary_name: str,
    require_loopback: bool,
) -> None:
    """Reject wildcard, ambiguous, non-canonical, or non-loopback CORS origins."""

    if len(origins) != len(set(origins)):
        raise ValueError(f"{boundary_name} origins must be unique")
    for origin in origins:
        parsed = urlsplit(origin)
        try:
            port = parsed.port
        except ValueError as error:
            raise ValueError(f"{boundary_name} origin has an invalid port") from error
        hostname = parsed.hostname
        if (
            origin in {"*", "null"}
            or parsed.scheme not in {"http", "https"}
            or hostname is None
            or parsed.username is not None
            or parsed.password is not None
            or parsed.path
            or parsed.query
            or parsed.fragment
        ):
            raise ValueError(f"{boundary_name} origin is invalid")
        canonical_host = f"[{hostname}]" if ":" in hostname else hostname
        canonical_netloc = canonical_host if port is None else f"{canonical_host}:{port}"
        if origin != f"{parsed.scheme}://{canonical_netloc}":
            raise ValueError(f"{boundary_name} origin must be normalized")
        if require_loopback and hostname not in {"127.0.0.1", "::1", "localhost"}:
            raise ValueError(f"development {boundary_name} origins must be loopback")


def _undeclared_settings(label: str, missing: set[str]) -> ValueError:
    """Refuse an omitted setting by its schema name (decision 315); never a value."""

    return ValueError(
        f"{label} must declare every setting explicitly; missing: {', '.join(sorted(missing))}"
    )


KNOWLEDGE_IMPORT_MEDIA_TYPES = frozenset(
    {"application/json", "image/jpeg", "image/png", "image/webp", "text/plain"}
)
# Protocol-bound (R3-A2, R3-CONCEPT-WIRING, R3-ROUTE-A): the only scopes a knowledge service
# principal can hold; ``concepts:retrieve`` opens the concept-retrieval route and
# ``concepts:pool`` the concept-pool route, each nothing else.
KNOWLEDGE_AUTO_BUNDLE_SCOPES = frozenset(
    {
        "auto_bundles:create",
        "auto_bundles:read",
        "auto_bundles:blobs:read",
        "concepts:retrieve",
        "concepts:pool",
    }
)
# Protocol-bound allowlist (GEN-RETRIEVAL): the only automatic-bundle principal ids. The
# knowledge service stores each bundle under its creator's id and serves it only to that
# id, so a new consumer needs a new id here, a key of its own and a client that sends it.
KNOWLEDGE_SERVICE_PRINCIPAL_IDS = ("correction_retrieval", "generation_retrieval")
# Protocol-bound (R3-A2): raster formats the blob route can structurally decode-check.
KNOWLEDGE_AUTO_BUNDLE_MEDIA_TYPES = frozenset({"image/jpeg", "image/png", "image/webp"})
# Protocol-bound (R3-A2): the bundle contract caps one normalized keyword at this many
# characters, so an enabled route refuses an index query bound above it.
KNOWLEDGE_AUTO_BUNDLE_MAX_QUERY_CHARACTERS = 4_096

# Protocol-bound: the JSON envelope of one ``messages`` image request (model, role,
# part type, data-URI header, encoding and dimensions) around its base64 payload.
EMBEDDING_IMAGE_REQUEST_ENVELOPE_BYTES = 4_096
# Protocol-bound: a decoded embedding image is held as RGB (``EmbeddingImage.pixels``), so the
# pixels of one batch cost this many bytes each against the engine's RAM budget.
EMBEDDING_DECODED_BYTES_PER_PIXEL = 3
WORKER_BATCH_ENVELOPE_OVERHEAD_BYTES = 1_024
WORKER_RESPONSE_ENVELOPE_OVERHEAD_BYTES = 1_024
WORKER_RESPONSE_BYTES_PER_QUERY = 512
WORKER_RESPONSE_BYTES_PER_REQUEST = 1_024
SAM3_REPOSITORY = "facebook/sam3"
SAM3_REVISION = "3c879f39826c281e95690f02c7821c4de09afae7"
SAM3_ARTIFACT_MANIFEST_PATH = (
    "./configs/artifacts/sam3-facebook-3c879f39826c281e95690f02c7821c4de09afae7.json"
)
SAM3_MODEL_SNAPSHOT_PATH = "./models/sam3/facebook-sam3-3c879f39826c281e95690f02c7821c4de09afae7"
SAM3_ARTIFACT_MANIFEST_SHA256 = "44bf04805d21af7f7517150c84711a6b69b7618880493c325b8c594850a2f06c"
SDXL_INPAINT_REPOSITORY = "diffusers/stable-diffusion-xl-1.0-inpainting-0.1"
SDXL_INPAINT_REVISION = "115134f363124c53c7d878647567d04daf26e41e"
SDXL_INPAINT_MODEL_ID = "sdxl-inpaint-0.1"  # Approved artifact identity, not a deployment default.
SDXL_INPAINT_ARTIFACT_MANIFEST_PATH = (
    "./configs/artifacts/sdxl-inpaint-115134f363124c53c7d878647567d04daf26e41e.json"
)
SDXL_INPAINT_MODEL_SNAPSHOT_PATH = (
    "./models/editors/sdxl-inpaint-115134f363124c53c7d878647567d04daf26e41e"
)
SDXL_INPAINT_ARTIFACT_MANIFEST_SHA256 = (
    "df80762f069c13d6e6bab23f72f77934e4ac3554b98d2dc1d02495d3234017dd"
)
# Artifact-bound (decision 889), never a ceiling: the limit that runtime evidence and
# qualification digests carried implicitly before decision 889 made
# ``max_negative_prompt_characters`` a profile field. A profile may state any other value; one
# equal to this is only left out of the digest projection so earlier evidence keeps its bytes.
# No validation or admission reads it as a cap.
LEGACY_SDXL_NEGATIVE_PROMPT_MAX_CHARACTERS = 1_024
# Protocol-bound (runtime capability) and artifact-bound: a runtime other than vLLM accepts
# sampling temperatures up to 2.0 only (``VisionSettings.validate_deployment_and_artifacts``);
# the profile's ``sampling_temperature_max`` may be higher on vLLM, and a value equal to this
# is left out of the digest projection so earlier evidence keeps its bytes.
LEGACY_VISION_SAMPLING_TEMPERATURE_MAX = 2.0
FLUX2_KLEIN_REPOSITORY = "black-forest-labs/FLUX.2-klein-4B"
FLUX2_KLEIN_REVISION = "e7b7dc27f91deacad38e78976d1f2b499d76a294"
FLUX2_KLEIN_COMPONENT_MANIFEST_PATH = (
    "./configs/artifacts/flux2-klein-components-e7b7dc27f91deacad38e78976d1f2b499d76a294.json"
)
FLUX2_KLEIN_COMPONENT_SNAPSHOT_PATH = "./models/editors/flux2-klein-native-mask/components"
FLUX2_KLEIN_COMPONENT_MANIFEST_SHA256 = (
    "7319c7e1226218780b5dc529d570dfcf3b8e5a379a24e9e77174b19616335e4d"
)
FLUX2_KLEIN_TRANSFORMER_REPOSITORY = "unsloth/FLUX.2-klein-4B-GGUF"
FLUX2_KLEIN_TRANSFORMER_REVISION = "0084d1df98e2e2137fe776d55170bc4792ec1d66"
FLUX2_KLEIN_TRANSFORMER_MANIFEST_PATH = (
    "./configs/artifacts/flux2-klein-transformer-q4-k-m-"
    "0084d1df98e2e2137fe776d55170bc4792ec1d66.json"
)
FLUX2_KLEIN_TRANSFORMER_PATH = (
    "./models/editors/flux2-klein-native-mask/transformer/flux-2-klein-4b-Q4_K_M.gguf"
)
FLUX2_KLEIN_TRANSFORMER_MANIFEST_SHA256 = (
    "3815af9bea1052fa3f4fff82b9c5848deed543074a0f5616cc1f459ac3e41e6f"
)
FLUX2_KLEIN_TEXT_ENCODER_REPOSITORY = "unsloth/Qwen3-4B-GGUF"
FLUX2_KLEIN_TEXT_ENCODER_REVISION = "22c9fc8a8c7700b76a1789366280a6a5a1ad1120"
FLUX2_KLEIN_TEXT_ENCODER_MANIFEST_PATH = (
    "./configs/artifacts/flux2-klein-text-encoder-q5-k-m-"
    "22c9fc8a8c7700b76a1789366280a6a5a1ad1120.json"
)
FLUX2_KLEIN_TEXT_ENCODER_PATH = (
    "./models/editors/flux2-klein-native-mask/text-encoder/Qwen3-4B-Q5_K_M.gguf"
)
FLUX2_KLEIN_TEXT_ENCODER_MANIFEST_SHA256 = (
    "f316b8133d3b08f9bfbd30647fbd44b51d3f104929544fbc649cff0a81cc97bd"
)
# Approved Qwen-Image-2.1 package (R2 WP4, N033): official metadata and F32 VAE from
# the model owner, and the community Q4_K_M transformer GGUF plus int8 ConvRot Qwen3-VL
# text encoder. These are immutable artifact identities, not deployment defaults.
QWEN21_REPOSITORY = "Qwen/Qwen-Image-2.1"
QWEN21_REVISION = "b3179ad355be050328e483a9dfdd9e60cd62adfa"
QWEN21_COMPONENT_REPOSITORY = "abenzerps/Qwen-Image-2.1-Uncensored-GGUF"
QWEN21_COMPONENT_REVISION = "9413f0d899d055df39504a93561ca4671d11e3b6"
QWEN21_PACKAGE_ID = "qwen-image-2.1-weellm-components-v1"
QWEN21_METADATA_MANIFEST_PATH = (
    "./configs/artifacts/qwen-image-2.1-official-metadata-"
    "b3179ad355be050328e483a9dfdd9e60cd62adfa.json"
)
QWEN21_METADATA_SNAPSHOT_PATH = "./models/editors/qwen-image-2.1/official"
QWEN21_METADATA_MANIFEST_SHA256 = "c6abd8954c582b2ac3bbb893c71dc37fbd8d9686dc5eed675d14ffe6b763e949"
QWEN21_TRANSFORMER_MANIFEST_PATH = (
    "./configs/artifacts/qwen-image-2.1-transformer-q4-k-m-"
    "9413f0d899d055df39504a93561ca4671d11e3b6.json"
)
QWEN21_TRANSFORMER_PATH = "./models/editors/qwen-image-2.1/transformer/qwen-image-2.1-Q4_K_M.gguf"
QWEN21_TRANSFORMER_MANIFEST_SHA256 = (
    "3bb746c00d6fb28449b468fbc69458be63f782ffd062a0e7eeb64dc8d913c7a1"
)
QWEN21_TEXT_ENCODER_MANIFEST_PATH = (
    "./configs/artifacts/qwen-image-2.1-text-encoder-int8-convrot-"
    "9413f0d899d055df39504a93561ca4671d11e3b6.json"
)
QWEN21_TEXT_ENCODER_DIRECTORY = "./models/editors/qwen-image-2.1/text_encoder"
QWEN21_TEXT_ENCODER_FILENAME = "text_encoders/qwen3vl_8b_int8_convrot.safetensors"
QWEN21_TEXT_ENCODER_MANIFEST_SHA256 = (
    "9373b0dffbc247b176016c5a2370f65d71526830bf5b81a473670df578b06492"
)
QWEN21_VAE_MANIFEST_PATH = (
    "./configs/artifacts/qwen-image-2.1-vae-f32-b3179ad355be050328e483a9dfdd9e60cd62adfa.json"
)
QWEN21_VAE_DIRECTORY = "./models/editors/qwen-image-2.1/vae"
QWEN21_VAE_FILENAME = "vae/diffusion_pytorch_model.safetensors"
QWEN21_VAE_MANIFEST_SHA256 = "2ba3cbc7415398a3332356e9d33375ce28ce26e75068ee32c207f74380cfbd48"
# Artifact-bound: the pinned ``QwenImage21Rope`` builds 8,192 positive positions. Text
# tokens plus max(height, width) of every latent image block must stay below it, or
# the frame index silently wraps into the negative-position table.
QWEN21_ROPE_POSITION_LIMIT = 8_192
# Artifact-bound: the Qwen-Image-2.1 model card documents up to ten input images,
# which include the SOURCE image, so at most nine ordered references.
QWEN21_MAX_REFERENCE_IMAGES = 9
# Artifact-bound: BFL documents FLUX.2 [klein] editing with up to four references (N086
# E2). ``LocalEditorSettings.reference_hard_limit`` selects the operator's bound below it.
FLUX2_KLEIN_MAX_REFERENCE_IMAGES = 4
# ``QWEN21_MAX_CONDITION_IMAGES`` (ten, no SOURCE) and the wire bounds of the reference
# list are defined in ``reference_generation`` and imported above (``config`` imports that
# module's clients, so the constants cannot live here without a cycle). The FLUX.2 Klein
# operating limit is the listener setting (decision 229); the constant above is only the
# documented ceiling that setting may not exceed.
# Artifact-bound WeeLLM Git commit: upstream main HEAD committed 2026-10-01, selected by
# R3 user decision 158 (N031 decision-158 addendum); it replaces the R2 pin de0fa799329d.
WEELLM_REVISION = "f9330d1edf9c93424ba156b278245f153abd6cf7"
# Protocol-bound prefix of a route runtime label that names a WeeLLM build
# (``weellm:<commit>``). Such a label may name only ``WEELLM_REVISION``.
WEELLM_RUNTIME_LABEL_PREFIX = "weellm"


def validate_weellm_runtime_label(value: str, *, label: str) -> None:
    """Refuse a ``weellm:`` route runtime label that does not name the approved commit.

    Evidence alone cannot catch a profile and its evidence that both name a
    superseded WeeLLM build, so profile loading binds the label to the pin
    (R2 decision 39, PM ruling on finding 2). The prefix is compared without case,
    so a respelled prefix cannot bypass the rule; ``weellm:<WEELLM_REVISION>`` is
    the only accepted spelling. Labels with any other prefix, or none, keep their
    own validation.
    """

    prefix, separator, _ = value.partition(":")
    if not separator or prefix.casefold() != WEELLM_RUNTIME_LABEL_PREFIX:
        return
    approved = f"{WEELLM_RUNTIME_LABEL_PREFIX}:{WEELLM_REVISION}"
    if value != approved:
        raise ValueError(f"{label} names a WeeLLM build other than the approved {approved}")


class UniqueKeySafeLoader(yaml.SafeLoader):  # type: ignore[misc]
    """Reject duplicates before schema validation, including mappings used by aliases."""

    def compose_node(self, parent: Any, index: Any) -> Any:
        container = isinstance(self.peek_event(), (yaml.MappingStartEvent, yaml.SequenceStartEvent))
        depth = getattr(self, "_config_depth", 0) + int(container)
        if depth > MAX_CONFIG_DEPTH:
            raise yaml.constructor.ConstructorError(
                None, None, "configuration depth exceeded", None
            )
        self._config_depth = depth
        try:
            return super().compose_node(parent, index)
        finally:
            self._config_depth = depth - int(container)

    def get_single_node(self) -> Any:
        root = super().get_single_node()
        if root is None:
            return root
        # Aliases can form a deeper graph than their physical nesting (or a cycle).
        # Memoized postorder visits each node once, before any constructor runs.
        depths: dict[int, int] = {}
        active: set[int] = set()
        stack = [(root, False)]
        while stack:
            node, leaving = stack.pop()
            identity = id(node)
            if identity in depths:
                continue
            children = (
                [child for pair in node.value for child in pair]
                if node.id == "mapping"
                else node.value
                if node.id == "sequence"
                else []
            )
            if leaving:
                depth = int(node.id in {"mapping", "sequence"}) + max(
                    (depths[id(child)] for child in children), default=0
                )
                if depth > MAX_CONFIG_DEPTH:
                    raise yaml.constructor.ConstructorError(
                        None, None, "configuration depth exceeded", node.start_mark
                    )
                depths[identity] = depth
                active.remove(identity)
            else:
                if identity in active:
                    raise yaml.constructor.ConstructorError(
                        None, None, "recursive configuration alias", node.start_mark
                    )
                active.add(identity)
                stack.append((node, True))
                stack.extend((child, False) for child in children)
        return root

    def construct_mapping(self, node: Any, deep: bool = False) -> dict[Any, Any]:
        # Inspect physical keys before merge flattening, then inspect expanded keys too.
        keys = [
            self.construct_object(key, deep=deep)
            for key, _ in node.value
            if key.tag != "tag:yaml.org,2002:merge"
        ]
        try:
            unique = set(keys)
        except TypeError as error:
            raise yaml.constructor.ConstructorError(
                None, None, "unhashable configuration key", node.start_mark
            ) from error
        if len(keys) != len(unique):
            raise yaml.constructor.ConstructorError(
                None, None, "duplicate configuration key", node.start_mark
            )
        self.flatten_mapping(node)
        # Preserve established YAML merge overrides for unrelated settings. Precision
        # selections must have one source even when inherited through a merge.
        precision_keys = {
            "dtype",
            "allow_tf32",
            "weights_variant",
            "artifact_manifest_path",
            "artifact_manifest_sha256",
        }
        keys = [
            self.construct_object(key, deep=deep)
            for key, _ in node.value
            if key.tag == "tag:yaml.org,2002:str" and key.value in precision_keys
        ]
        if len(keys) != len(set(keys)):
            raise yaml.constructor.ConstructorError(
                None, None, "duplicate or conflicting configuration key", node.start_mark
            )
        limit_scalars = self._call_limit_scalars(node)
        result: dict[Any, Any] = super().construct_mapping(node, deep=deep)
        # An explicit ``None`` is no limit; PyYAML reads it as the text "None", mapped here.
        result.update(limit_scalars)
        return result

    @staticmethod
    def _call_limit_scalars(node: Any) -> dict[str, None]:
        """Apply the call-limit spelling rule (decisions 457, 461) to one mapping node.

        Under a key of ``CALL_LIMIT_KEYS``, or below a key of ``CALL_LIMIT_MAPPING_KEYS``: an empty
        value and ``~`` are refused (a forgotten value is not "no limit"); ``null`` and ``None`` in
        any case, written plain, mean no limit. A quoted ``"None"`` stays text and an integer
        stays for the model to judge. Returns the keys that were an explicit ``None`` text.
        """

        under_limit_mapping = bool(getattr(node, "_call_limit_children", False))
        unlimited: dict[str, None] = {}
        for key_node, value_node in node.value:
            if (
                not isinstance(key_node, yaml.ScalarNode)
                or key_node.tag != _YAML_STR_TAG
                or not isinstance(key_node.value, str)
            ):
                continue
            name = key_node.value
            if name in CALL_LIMIT_MAPPING_KEYS and isinstance(value_node, yaml.MappingNode):
                value_node._call_limit_children = True
            if not (under_limit_mapping or name in CALL_LIMIT_KEYS) or not isinstance(
                value_node, yaml.ScalarNode
            ):
                continue
            text = str(value_node.value)
            if value_node.tag == _YAML_NULL_TAG:
                if text.casefold() not in UNLIMITED_WORDS:
                    raise yaml.constructor.ConstructorError(
                        None,
                        None,
                        f"call limit {name!r} is empty or ~; write null or None for no limit",
                        value_node.start_mark,
                    )
            elif (
                value_node.tag == _YAML_STR_TAG
                and value_node.style is None
                and text.casefold() in UNLIMITED_WORDS
            ):
                unlimited[name] = None
        return unlimited


# Artifact-bound historical input -> (migrated fragment, reviewed digest), decision 1011.
# These windows were frozen before per-role selection. The raw document is identified
# before merging: a decision number or a matching filename cannot enable translation.
_PINNED_ROLE_OVERLAYS: Final[Mapping[str, tuple[str, str]]] = {
    "907bf7f8cd27904ed5c81969e01f25fcf4df517cb9fb30cc5870b26abfb3d9b3": (
        "claude-haiku-primary-arm.example.yaml",
        "cedf81a5a6b037c7f74a48c191d99ad3bf254afb67137acba0a9284fe9cf996e",
    ),
    "a5c1988bdf157d06c97a8fa2aa81df0e3b59530d213190888acf5c2ad1f89bb8": (
        "claude-haiku-primary-verifier.example.yaml",
        "5d7c34c10519c41d3f9b5b46cbdf8e6594f9d9088ed070f5ca3c7ad88e410bd7",
    ),
    "17e3e719ca61433059edffb1385a16d1d9d439ef75806228b9f5c7cc96695b45": (
        "merged-concepts.example.yaml",
        "4e8c68acd449f713b7c5962ee6ab4971f034018bb730a5991108e45e86125066",
    ),
    "f5d23a6a6c9dcb0e805619f66ef089e65e458853a21f714c2d6b24e751660821": (
        "c11-haiku-laptop-gen.example.yaml",
        "4c1a435f7b0e558e0dd9618b4ec48222f25a2d6ac400dfcbbd8b2fa0d7c8e9da",
    ),
    "d8d71e84ac4ab1f9497e0c0b551e95e8780f71ad749334dde4b246bf2fbf76dc": (
        "c11-haiku-laptop-edit.example.yaml",
        "eae8b166bc075e3b339bb383a5e527660c57117807e845b85044af75bf87c2f0",
    ),
    "4c4bacb872e0368e51fbb39c956982c38a4b99f43f8976e7ccac47793b3df983": (
        "c11-haiku-laptop-2-gen.example.yaml",
        "797e219f4f0acc6cefc8bcadbd352604dcc6e653cb4a219b27288b1d4d7c206a",
    ),
    "02f4bead4dddcb9c697d9fb3e6bc1812d5d80dc0dbafa16842ce14af6430ec00": (
        "c11-haiku-laptop-3-gen.example.yaml",
        "9ea4348060e11b05b375c6c7363a50bc5bbb4d7e08eeca5ca06e77fcda707f58",
    ),
}


def _pinned_role_overlay(text: str) -> str:
    """Read the approved migration for an exact frozen fragment without changing its bytes."""
    from .safe_artifact_io import read_bounded_project_file

    pair = _PINNED_ROLE_OVERLAYS.get(hashlib.sha256(text.encode("utf-8")).hexdigest())
    if pair is None:
        return text
    name, expected = pair
    root = Path(__file__).resolve().parents[2]
    try:
        replacement = read_bounded_project_file(
            root / "configs" / "overlays" / name,
            project_root=root,
            max_bytes=MAX_CONFIG_BYTES,
            expected_sha256=expected,
            require_single_link=True,
        )
        return replacement.decode("utf-8")
    except (OSError, ValueError) as error:
        raise yaml.YAMLError(
            f"vlm_backend_legacy_shape: cannot verify migration for {name}"
        ) from error


def load_profile_yaml(text: str) -> Any:
    """Parse the text of a runtime profile or overlay with the strict profile loader.

    Every reader that loads profile data to merge, re-dump or re-validate it goes through here, not
    ``yaml.safe_load``: a plain safe load reads an empty call limit as ``null`` and a re-dump then
    writes that as "no limit" (decisions 457, 461). Raises ``yaml.YAMLError`` like the loader.
    """

    # Depth is bounded by the loader itself: ``UniqueKeySafeLoader`` refuses nesting (physical or
    # through aliases) beyond MAX_CONFIG_DEPTH and any alias cycle before a constructor runs.
    return yaml.load(_pinned_role_overlay(text), Loader=UniqueKeySafeLoader)


# A float that refuses NaN and infinity, for tuple elements that cannot carry ``Field`` directly.
_FiniteFloat = Annotated[StrictFloat, Field(allow_inf_nan=False)]


class ConfigurationError(ValueError):
    """Raised when configuration cannot be loaded without changing its meaning."""


class _PendingStoreSettingError(ValueError):
    """A safe diagnostic about an explicit, currently disabled store setting."""


def _require_pending_store_keys(missing: set[str], reserved: set[str]) -> None:
    if omitted := missing & reserved:
        raise _PendingStoreSettingError(f"missing required setting: {', '.join(sorted(omitted))}")


class FrozenConfigModel(BaseModel):
    """Base class for immutable configuration with strict unknown-field handling."""

    model_config = ConfigDict(
        extra="forbid", frozen=True, str_strip_whitespace=True, allow_inf_nan=False
    )


# Protocol-bound listener vocabulary (R2 WP12-A1). Loopback binds may stay plain HTTP
# without a key; every other bind is a network listener.
LOOPBACK_BIND_HOSTS = frozenset({"127.0.0.1", "::1"})
# A wildcard bind also serves loopback, so a managed profile's own client URL stays on
# the loopback address of the same family while remote clients use the interface.
WILDCARD_BIND_LOOPBACK: Mapping[str, str] = MappingProxyType({"0.0.0.0": "127.0.0.1", "::": "::1"})
_ACTOR_ID_PATTERN = r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}"


def _require_direct_secret_child(value: str, label: str) -> None:
    """Reject a credential path that is not a direct ``.secrets`` child (no read)."""

    relative = Path(value)
    if (
        relative.is_absolute()
        or len(relative.parts) != 2
        or relative.parts[0] != ".secrets"
        or relative.name in {"", ".", ".."}
    ):
        raise ValueError(f"{label} must be a direct child of .secrets")


class ServiceTlsSettings(FrozenConfigModel):
    """Inbound transport security for one service listener (R2 WP12-A1).

    ``service`` terminates TLS in the service process with a certificate and key under
    ``.secrets/``. ``proxy`` trusts a TLS-terminating reverse proxy on the same host:
    the listener stays on loopback and forwarded headers are honoured only from the
    listed loopback proxy addresses (PM decision pending user review).
    """

    mode: Literal["none", "service", "proxy"]
    certificate_file: str | None
    private_key_file: str | None
    # No source count cap (decision 315): the proxy set is the deployment's own list; every
    # entry must be an explicit loopback network and the set must be unique (``validate_mode``).
    trusted_proxy_addresses: tuple[str, ...]

    @model_validator(mode="after")
    def validate_mode(self) -> ServiceTlsSettings:
        files = (self.certificate_file, self.private_key_file)
        if self.mode == "service":
            if self.certificate_file is None or self.private_key_file is None:
                raise ValueError("service TLS requires a certificate file and a private key file")
            _require_direct_secret_child(self.certificate_file, "TLS certificate file")
            _require_direct_secret_child(self.private_key_file, "TLS private key file")
            if Path(self.certificate_file) == Path(self.private_key_file):
                raise ValueError("TLS certificate and private key must be separate files")
        elif any(value is not None for value in files):
            raise ValueError("only service TLS may configure certificate and key files")
        if self.mode != "proxy":
            if self.trusted_proxy_addresses:
                raise ValueError("only proxy TLS may configure trusted proxy addresses")
            return self
        if not self.trusted_proxy_addresses:
            raise ValueError("proxy TLS requires explicit trusted proxy addresses")
        networks = []
        for value in self.trusted_proxy_addresses:
            try:
                network = ipaddress.ip_network(value, strict=True)
            except ValueError:
                raise ValueError("trusted proxy address must be an explicit IP or CIDR") from None
            if not network.is_loopback:
                raise ValueError("trusted proxy addresses must be loopback addresses")
            networks.append(network)
        if len(set(networks)) != len(networks):
            raise ValueError("trusted proxy addresses must be unique")
        return self


def validate_service_listener(
    *,
    label: str,
    bind_host: str,
    allow_remote_bind: bool,
    tls: ServiceTlsSettings,
    inbound_api_key_file: str | None,
    proxy_headers_enabled: bool,
) -> None:
    """Apply the shared WP12 listener rules: key, TLS and proxy-header coupling."""

    loopback = bind_host in LOOPBACK_BIND_HOSTS
    if not loopback:
        if not allow_remote_bind:
            raise ValueError(f"non-loopback {label} bind requires explicit approval")
        try:
            ipaddress.ip_address(bind_host)
        except ValueError:
            raise ValueError(f"non-loopback {label} bind must be an IP address literal") from None
        if tls.mode != "service":
            raise ValueError(f"non-loopback {label} bind requires service TLS")
        if inbound_api_key_file is None:
            raise ValueError(f"non-loopback {label} bind requires an inbound API key file")
    if tls.mode == "proxy" and inbound_api_key_file is None:
        raise ValueError(f"proxy TLS for the {label} requires an inbound API key file")
    if inbound_api_key_file is not None:
        _require_direct_secret_child(inbound_api_key_file, f"{label} inbound API key file")
    if proxy_headers_enabled != (tls.mode == "proxy"):
        raise ValueError(f"{label} proxy headers must be enabled exactly in proxy TLS mode")


def _validate_gateway_identity(
    *,
    label: str,
    trusted_gateway_required: bool,
    development_actor_id: str | None,
    gateway_actor_id: str | None,
    inbound_api_key_file: str | None,
    tls: ServiceTlsSettings,
) -> None:
    """A key file maps to exactly one configured actor (PM decision pending user review)."""

    if development_actor_id is not None and tls.mode != "none":
        raise ValueError(f"{label} development identity requires a plain loopback listener")
    if gateway_actor_id is None:
        if trusted_gateway_required and inbound_api_key_file is not None:
            raise ValueError(f"{label} key-file gateway mode requires a gateway actor ID")
        return
    if not trusted_gateway_required or inbound_api_key_file is None:
        raise ValueError(f"{label} gateway actor requires trusted-gateway mode and a key file")
    if re.fullmatch(_ACTOR_ID_PATTERN, gateway_actor_id) is None:
        raise ValueError(f"{label} gateway actor identity is invalid")


class GpuSharingSettings(FrozenConfigModel):
    """How one managed GPU service coordinates devices with other services on its host.

    ``dedicated`` never waits: another holder of a configured GPU is a configuration
    error, and the declared host service set proves exclusivity before serving.
    ``host_lease`` waits a bounded time for an OS-level per-GPU lock that is held only
    while models are resident and released on unload, crash or process exit.
    ``budgeted`` (``gpu-lease/3``) holds that lock shared beside other budgeted members and
    records its byte need in the host ledger; only a ``resources`` block can select it
    (``share: budgeted``), never a legacy ``gpu_sharing`` block.

    ``lease_timeout_seconds`` is a profile value with no source ceiling (decision 315).
    """

    mode: Literal["dedicated", "host_lease", "budgeted"]
    lease_directory: str = Field(min_length=1)
    lease_timeout_seconds: StrictFloat | None = Field(gt=0.0, allow_inf_nan=False)
    host_service_set: str | None = Field(min_length=1)

    @model_validator(mode="after")
    def validate_sharing(self) -> GpuSharingSettings:
        lease = PurePosixPath(self.lease_directory.replace("\\", "/"))
        if (
            lease.is_absolute()
            or ":" in self.lease_directory
            or not lease.parts
            or lease.parts[0] != ".tmp"
            or len(lease.parts) < 2
            or any(part in {"", ".", ".."} for part in lease.parts)
        ):
            raise ValueError("GPU lease directory must be a project-local .tmp subdirectory")
        if self.host_service_set is not None:
            host_set = PurePosixPath(self.host_service_set.replace("\\", "/"))
            if (
                host_set.is_absolute()
                or ":" in self.host_service_set
                or host_set.parts[:2] != ("configs", "hosts")
                or len(host_set.parts) != 3
                or host_set.suffix != ".yaml"
            ):
                raise ValueError("host service set must be a configs/hosts/*.yaml file")
        if self.mode == "dedicated":
            if self.host_service_set is None:
                raise ValueError("dedicated GPU sharing requires a declared host service set")
            if self.lease_timeout_seconds is not None:
                raise ValueError("dedicated GPU sharing never waits and cannot set a lease timeout")
        else:
            if self.lease_timeout_seconds is None or not math.isfinite(self.lease_timeout_seconds):
                raise ValueError("host-lease GPU sharing requires a finite lease timeout")
            if self.mode == "budgeted" and self.host_service_set is None:
                # The host profile declares the GPU totals the ledger admits against (Q1, Q2).
                raise ValueError("budgeted GPU sharing requires a declared host profile")
        return self


# Safety-bound (PM answer Q2): caps that bound one budgeted member's allocations so that
# co-resident members cannot take each other's bytes. ``none`` sizes only; ``watcher`` is B5.
BUDGETED_ENFORCED_CAPS = frozenset({"allocator_fraction", "library_budget"})


class GpuLeaseSettings(FrozenConfigModel):
    """Host-local lease placement of a service whose GPU use is declared by ``resources``.

    ``resources.share`` replaces ``GpuSharingSettings.mode`` (exclusive = dedicated,
    time_shared = host_lease, budgeted = budgeted). The lease runtime reads a
    ``GpuSharingSettings`` view of the pair. ``lease_timeout_seconds`` has no source ceiling.
    """

    lease_directory: str = Field(min_length=1)
    lease_timeout_seconds: StrictFloat | None = Field(gt=0.0, allow_inf_nan=False)
    host_service_set: str | None = Field(min_length=1)


def gpu_sharing_view(
    resources: ResourceSettings, lease: GpuLeaseSettings | None
) -> GpuSharingSettings | None:
    """The lease view of one ``resources`` + ``gpu_lease`` pair (``None`` for a CPU).

    ``share: budgeted`` co-resides under the ``gpu-lease/3`` ledger; it needs an enforced cap
    (an allocator fraction or a library budget; the watcher cap is batch B5) because members
    share one board, and a host profile with the GPU totals (PM answers Q1, Q2).
    """

    if resources.device == "cpu":
        if lease is not None:
            raise ValueError("a cpu resource block cannot configure a gpu_lease")
        return None
    if lease is None:
        raise ValueError("a cuda resource block requires an explicit gpu_lease block")
    if resources.share == "budgeted" and resources.cap not in BUDGETED_ENFORCED_CAPS:
        raise ValueError(
            "share=budgeted needs an enforced cap (allocator_fraction or library_budget), "
            f"not cap={resources.cap}"
        )
    modes: dict[str, Literal["dedicated", "host_lease", "budgeted"]] = {
        "exclusive": "dedicated",
        "time_shared": "host_lease",
        "budgeted": "budgeted",
    }
    return GpuSharingSettings(
        mode=modes[resources.share],
        lease_directory=lease.lease_directory,
        lease_timeout_seconds=lease.lease_timeout_seconds,
        host_service_set=lease.host_service_set,
    )


def validate_resource_lease(
    resources: ResourceSettings,
    lease: GpuLeaseSettings | None,
    *,
    deadline_seconds: float,
    label: str,
) -> GpuSharingSettings | None:
    """Refuse an inconsistent ``resources``/``gpu_lease`` pair and return the sharing view."""

    sharing = gpu_sharing_view(resources, lease)
    _validate_gpu_sharing(
        sharing,
        uses_gpu=resources.device == "cuda",
        deadline_seconds=deadline_seconds,
        label=label,
        allow_budgeted=True,
    )
    return sharing


def refuse_removed_resource_keys(value: object, removed: Mapping[str, str], label: str) -> None:
    """Name each pre-``resources`` key found in a raw profile and say where it moved."""

    if not isinstance(value, Mapping):
        return
    found = sorted(key for key in removed if key in value)
    if found:
        moves = "; ".join(f"{key} -> {removed[key]}" for key in found)
        raise ValueError(f"{label} no longer accepts {', '.join(found)} ({moves})")


class WarmPoolSettings(FrozenConfigModel):
    """Budgets and approval of one resident (warm) worker pool (decisions 275, 320).

    The block is the explicit, user-approved profile that the lifecycle rules require
    before a model stays loaded after its queue drains. Every value is a deployment
    choice: there is no source ceiling, only finite positive numbers.
    """

    approval_decision: str = Field(pattern=rf"^{APPROVAL_DECISION_PATTERN}$")
    profile_label: str = Field(pattern=rf"^{WARM_PROFILE_LABEL_PATTERN}$")
    max_resident_workers: StrictInt = Field(ge=1)
    ram_budget_bytes: StrictInt = Field(ge=1)
    vram_budget_bytes: StrictInt | None = Field(ge=1)
    cpu_threads_budget: StrictInt = Field(ge=1)
    shared_gpu_residency: Literal["refuse", "allow"]
    contention_poll_seconds: StrictFloat | None = Field(gt=0.0, allow_inf_nan=False)

    @model_validator(mode="after")
    def validate_contention_poll(self) -> WarmPoolSettings:
        poll = self.contention_poll_seconds
        if self.shared_gpu_residency == "allow":
            if poll is None or not math.isfinite(poll):
                raise ValueError(
                    "warm pool shared_gpu_residency allow requires a finite contention_poll_seconds"
                )
        elif poll is not None:
            raise ValueError("warm pool contention_poll_seconds is only valid with allow")
        return self


class WarmFootprintSettings(FrozenConfigModel):
    """What one resident managed resource occupies, charged against a warm pool's budgets.

    A deployment choice measured by the operator for the exact model and runtime; the pool
    never infers it. ``vram_bytes`` is null for a CPU-only resource.
    """

    ram_bytes: StrictInt = Field(ge=1)
    vram_bytes: StrictInt | None = Field(ge=1)
    cpu_threads: StrictInt = Field(ge=1)


def _validate_warm_residency(
    *,
    label: str,
    residency: str,
    idle_grace_seconds: float,
    allow_warm_pool: bool,
    warm_pool: WarmPoolSettings | None,
) -> bool:
    """Check that the residency keys describe one state; return whether it is warm."""

    warm = residency == "warm_pool"
    if allow_warm_pool != warm:
        raise ValueError(f"{label} allow_warm_pool must equal (resource_residency == warm_pool)")
    if not math.isfinite(idle_grace_seconds) or idle_grace_seconds < 0:
        raise ValueError(f"{label} idle_grace_seconds must be finite and non-negative")
    if warm != (idle_grace_seconds > 0):
        raise ValueError(f"{label} idle_grace_seconds is positive if and only if the pool is warm")
    if warm != (warm_pool is not None):
        raise ValueError(f"{label} warm_pool block is present if and only if the pool is warm")
    return warm


def _validate_worker_warm_pool(
    pool: WarmPoolSettings,
    *,
    uses_gpu: bool,
    workers: int,
    worker_cpu_threads: int,
    teardown_seconds: float,
    sharing: GpuSharingSettings | None,
) -> None:
    """Check a process-worker warm pool against its workers, devices and GPU sharing."""

    if uses_gpu:
        if pool.vram_budget_bytes is None:
            raise ValueError("warm pool on a GPU requires vram_budget_bytes")
    elif pool.vram_budget_bytes is not None:
        raise ValueError("warm pool on the CPU cannot declare vram_budget_bytes")
    if pool.max_resident_workers > workers:
        raise ValueError("warm pool max_resident_workers exceeds the configured workers")
    if pool.cpu_threads_budget < worker_cpu_threads:
        raise ValueError("warm pool cpu_threads_budget cannot be below worker_cpu_threads")
    shared = sharing is not None and sharing.mode == "host_lease"
    if shared and pool.shared_gpu_residency != "allow":
        raise ValueError(
            "warm_pool_shared_gpu_refused: a warm pool on a shared GPU (host_lease) "
            "requires shared_gpu_residency allow"
        )
    if not shared and pool.shared_gpu_residency == "allow":
        raise ValueError("warm pool shared_gpu_residency allow requires gpu_sharing host_lease")
    if sharing is not None and sharing.lease_timeout_seconds is not None:
        assert pool.contention_poll_seconds is not None
        if pool.contention_poll_seconds + teardown_seconds >= sharing.lease_timeout_seconds:
            raise ValueError(
                "warm pool contention poll plus worker teardown must be shorter than "
                "the GPU lease timeout"
            )


def _validate_gpu_sharing(
    sharing: GpuSharingSettings | None,
    *,
    uses_gpu: bool,
    deadline_seconds: float,
    label: str,
    allow_budgeted: bool = False,
) -> None:
    if not uses_gpu:
        if sharing is not None:
            raise ValueError(f"{label} without a local GPU cannot configure GPU sharing")
        return
    if sharing is None:
        raise ValueError(f"{label} on a GPU requires explicit GPU sharing settings")
    if sharing.mode == "budgeted" and not allow_budgeted:
        # A legacy gpu_sharing block has no byte budget for the ledger to admit.
        raise ValueError(f"{label} gpu_sharing cannot be budgeted; use a resources block")
    if sharing.lease_timeout_seconds is not None and (
        sharing.lease_timeout_seconds >= deadline_seconds
    ):
        raise ValueError(f"{label} GPU lease timeout must be shorter than its deadline")


class ManagedServiceApiSettings(FrozenConfigModel):
    """Explicit ASGI runner settings for one stateful managed service."""

    service_id: str = Field(min_length=1, max_length=128)
    bind_host: str = Field(min_length=1)
    port: StrictInt = Field(ge=1, le=65_535)
    allow_remote_bind: StrictBool
    inbound_api_key_file: str | None
    tls: ServiceTlsSettings
    server_backlog: StrictInt = Field(ge=16)
    keep_alive_timeout_seconds: StrictInt = Field(ge=1)
    graceful_shutdown_seconds: StrictInt = Field(ge=1)
    access_log_enabled: StrictBool
    proxy_headers_enabled: StrictBool
    server_header_enabled: StrictBool
    capability_evidence_path: str | None = None
    capability_evidence_sha256: str | None = None
    concurrency_evidence_path: str | None = None
    concurrency_evidence_sha256: str | None = None

    @field_validator("service_id")
    @classmethod
    def validate_service_id(cls, value: str) -> str:
        if not is_managed_service_id(value):
            raise ValueError("managed service ID is invalid")
        return value

    @field_validator("capability_evidence_sha256", "concurrency_evidence_sha256")
    @classmethod
    def validate_evidence_digest(cls, value: str | None) -> str | None:
        if value is not None and re.fullmatch(r"[0-9a-f]{64}", value) is None:
            raise ValueError("managed service evidence SHA-256 is invalid")
        return value

    @model_validator(mode="after")
    def validate_bind(self) -> ManagedServiceApiSettings:
        validate_service_listener(
            label="managed service",
            bind_host=self.bind_host,
            allow_remote_bind=self.allow_remote_bind,
            tls=self.tls,
            inbound_api_key_file=self.inbound_api_key_file,
            proxy_headers_enabled=self.proxy_headers_enabled,
        )
        if (self.capability_evidence_path is None) != (self.capability_evidence_sha256 is None):
            raise ValueError("managed capability evidence path and hash must be paired")
        if (self.concurrency_evidence_path is None) != (self.concurrency_evidence_sha256 is None):
            raise ValueError("managed concurrency evidence path and hash must be paired")
        return self

    def validate_client_url(self, base_url: str, *, label: str) -> None:
        """Bind a managed profile's own client URL to this listener (loopback only)."""

        parsed = urlsplit(base_url)
        expected_host = (
            self.bind_host
            if self.bind_host in LOOPBACK_BIND_HOSTS
            else WILDCARD_BIND_LOOPBACK.get(self.bind_host)
        )
        if expected_host is None:
            raise ValueError(
                f"non-loopback {label} bind must be a wildcard address so its own "
                "client URL can stay on loopback"
            )
        if parsed.hostname != expected_host or parsed.port != self.port:
            raise ValueError(f"{label} service bind must match its configured base URL")
        if parsed.scheme != ("https" if self.tls.mode == "service" else "http"):
            raise ValueError(f"{label} base URL scheme must match its TLS mode")


class PathSettings(FrozenConfigModel):
    # Only roots that runtime reads are settings. Model artifacts, credentials, wheelhouses and
    # builds stay in the fixed project directories models/, .secrets/, wheelhouse/ and build/
    # (safety-bound, section 6): each artifact path is resolved against its approved directory.
    cache_root: str
    temp_root: str
    output_root: str


class ModelSetupSettings(FrozenConfigModel):
    download_missing: StrictBool
    allow_network: StrictBool
    hf_token_file: str | None
    # Age after which an artifact-bootstrap lock whose owner stopped heartbeating may be
    # taken over (crash recovery). A live owner refreshes the lock and fails closed
    # before this age, so the value trades crash-recovery latency only (R2 WP12-A1).
    bootstrap_stale_lock_seconds: StrictFloat = Field(ge=1.0, allow_inf_nan=False)
    # QA P3-9: how long one acquisition waits for another holder of the same artifact
    # lock before failing closed. Explicit in every profile that declares model_setup.
    bootstrap_lock_timeout_seconds: StrictFloat = Field(gt=0.0, allow_inf_nan=False)
    bootstrap_lock_poll_seconds: StrictFloat = Field(gt=0.0, allow_inf_nan=False)
    bootstrap_max_extracted_bytes: StrictInt = Field(ge=1)
    release_download_timeout_seconds: StrictFloat = Field(gt=0.0, allow_inf_nan=False)

    @model_validator(mode="after")
    def download_requires_network_permission(self) -> ModelSetupSettings:
        if self.download_missing and not self.allow_network:
            raise ValueError("download_missing requires allow_network")
        if not math.isfinite(self.bootstrap_stale_lock_seconds):
            raise ValueError("bootstrap stale-lock age must be finite")
        if not math.isfinite(self.bootstrap_lock_timeout_seconds):
            raise ValueError("bootstrap lock wait must be finite")
        return self


def _reject_whitespace_stop(value: object) -> object:
    """Refuse stop sequences the whitespace-stripping config model would alter silently."""

    if isinstance(value, (list, tuple)) and any(
        not isinstance(item, str) or item != item.strip() for item in value
    ):
        raise ValueError("stop sequences must be strings without surrounding whitespace")
    return value


_NON_NULLABLE_STAGE_OVERRIDES = frozenset(
    {
        "thinking",
        "max_output_tokens",
        "sampling_temperature",
        "sampling_top_p",
        "sampling_presence_penalty",
        "sampling_frequency_penalty",
        "sampling_stop",
    }
)


class VisionStageOverrides(FrozenConfigModel):
    """Per-stage request overrides; only keys present in the profile replace ``vision``.

    Limited to sampling, thinking and output-token fields (R2 WP10). An explicit
    ``null`` on an optional field means "do not send it for this stage".
    """

    thinking: StrictBool | None = None
    thinking_budget_tokens: StrictInt | None = Field(default=None, ge=1)
    max_output_tokens: StrictInt | None = Field(default=None, ge=1)
    sampling_temperature: StrictFloat | None = Field(default=None, ge=0.0, allow_inf_nan=False)
    sampling_top_p: StrictFloat | None = Field(default=None, gt=0.0, le=1.0)
    # Protocol-bound: ``MAX_TOP_K`` is the llama.cpp ``int32_t`` wire width (vlm_runtime).
    sampling_top_k: StrictInt | None = Field(default=None, ge=0, le=MAX_TOP_K)
    sampling_min_p: StrictFloat | None = Field(default=None, ge=0.0, le=1.0)
    sampling_presence_penalty: StrictFloat | None = Field(default=None, ge=-2.0, le=2.0)
    sampling_frequency_penalty: StrictFloat | None = Field(default=None, ge=-2.0, le=2.0)
    sampling_repetition_penalty: StrictFloat | None = Field(
        default=None, gt=0.0, allow_inf_nan=False
    )
    # Protocol-bound: the seed range valid on all three runtimes (``vlm_runtime.MAX_SEED``).
    sampling_seed: StrictInt | None = Field(default=None, ge=0, le=MAX_SEED)
    sampling_stop: tuple[str, ...] | None = None

    @field_validator("sampling_stop", mode="before")
    @classmethod
    def reject_stripped_stop(cls, value: object) -> object:
        return _reject_whitespace_stop(value)

    @field_validator("sampling_stop")
    @classmethod
    def validate_stop(cls, value: tuple[str, ...] | None) -> tuple[str, ...] | None:
        return None if value is None else validate_stop_sequences(value)

    @model_validator(mode="after")
    def validate_override_keys(self) -> VisionStageOverrides:
        if not self.model_fields_set:
            raise ValueError("an empty vision stage override must be written as null")
        for name in self.model_fields_set & _NON_NULLABLE_STAGE_OVERRIDES:
            if getattr(self, name) is None:
                raise ValueError(f"vision stage override {name} cannot be null")
        return self


class VisionStageOverrideSet(FrozenConfigModel):
    """Explicit override slot for each VLM stage; ``null`` inherits ``vision`` fully."""

    planner: VisionStageOverrides | None
    audit: VisionStageOverrides | None
    verification: VisionStageOverrides | None


class VisionReasoningEvidenceSettings(FrozenConfigModel):
    """Evaluation evidence for separated reasoning (user decision 17).

    Token counts are always written; reasoning text only when explicitly enabled. The
    directory must stay under the ignored ``runs/`` tree and never feeds a contract.
    """

    persist_reasoning_text: StrictBool
    output_directory: str = Field(min_length=1)
    # ``fail`` rejects a completion whose record cannot be written; ``warn_and_continue``
    # keeps the completion and logs a warning; the mark stays on the internal raw
    # response and never reaches a job result (R2 WP10 QA P2-1 and P3-3, PM decision
    # pending review). ``configs/linux-h200.yaml`` uses ``warn_and_continue`` (R2 WP12-A2
    # decision 26); every other tracked profile uses ``fail``.
    on_write_failure: EvidenceWriteFailurePolicy
    # Oldest-first pruning bounds inside ``output_directory`` only.
    retention_seconds: StrictInt = Field(ge=1)
    max_records: StrictInt = Field(ge=1)

    @field_validator("output_directory")
    @classmethod
    def validate_output_directory(cls, value: str) -> str:
        normalized = PurePosixPath(value.replace("\\", "/"))
        parts = normalized.parts
        if parts and parts[0] == ".":
            parts = parts[1:]
        if (
            normalized.is_absolute()
            or len(parts) < 2
            or parts[0] != "runs"
            or any(part in {"", ".", ".."} for part in parts)
        ):
            raise ValueError("reasoning evidence directory must be a subdirectory of runs/")
        return value


class VisionServiceSettings(FrozenConfigModel):
    """Project-owned authenticated gateway in front of the managed llama.cpp replicas.

    ``llama-server`` itself stays on loopback: its API-key comparison is not constant
    time and the native binary would read the key (N037). The gateway owns inbound
    authentication, TLS, admission and deadlines (PM decision pending user review).
    """

    service_id: str = Field(min_length=1, max_length=128)
    bind_host: str = Field(min_length=1)
    port: StrictInt = Field(ge=1, le=65_535)
    allow_remote_bind: StrictBool
    inbound_api_key_file: str | None
    tls: ServiceTlsSettings
    server_backlog: StrictInt = Field(ge=16)
    keep_alive_timeout_seconds: StrictInt = Field(ge=1)
    graceful_shutdown_seconds: StrictInt = Field(ge=1)
    access_log_enabled: StrictBool
    proxy_headers_enabled: StrictBool
    server_header_enabled: StrictBool
    max_concurrent_requests: StrictInt = Field(ge=1)
    # QA P3-10: uvicorn ``limit_concurrency``. Open connections (authenticated or not,
    # idle keep-alive included) beyond it get uvicorn's 503; below it an admission-full
    # gateway answers 429 ``overloaded``.
    max_open_connections: StrictInt = Field(ge=2)
    max_request_bytes: StrictInt = Field(ge=1_024)
    max_response_bytes: StrictInt = Field(ge=1_024)
    request_timeout_seconds: StrictFloat = Field(gt=0.0, allow_inf_nan=False)
    # QA round 2: request-shape caps enforced before any replica sees a byte. The
    # visual verifier sends at most 66 images; the upper bounds are parser limits.
    max_images_per_request: StrictInt = Field(ge=1)
    # Pixel bound for the lazy header check of every inline image (magic bytes).
    max_image_pixels: StrictInt = Field(ge=1)
    # ``response_format.json_schema`` bounds: compact UTF-8 bytes of the whole object
    # and container nesting of ``schema`` (the schema root counts as depth 1).
    max_json_schema_bytes: StrictInt = Field(ge=1_024)
    max_json_schema_depth: StrictInt = Field(ge=2, le=64)

    @field_validator("service_id")
    @classmethod
    def validate_service_id(cls, value: str) -> str:
        if not is_managed_service_id(value):
            raise ValueError("vision gateway service ID is invalid")
        return value

    @model_validator(mode="after")
    def validate_connection_guard(self) -> VisionServiceSettings:
        # One extra slot so a request beyond admission reaches the app and gets 429.
        if self.max_open_connections <= self.max_concurrent_requests:
            raise ValueError("vision gateway open connections must exceed admission")
        if self.max_json_schema_bytes > self.max_request_bytes:
            raise ValueError("vision gateway JSON schema cap exceeds the request byte cap")
        return self

    @model_validator(mode="after")
    def validate_listener(self) -> VisionServiceSettings:
        validate_service_listener(
            label="vision gateway",
            bind_host=self.bind_host,
            allow_remote_bind=self.allow_remote_bind,
            tls=self.tls,
            inbound_api_key_file=self.inbound_api_key_file,
            proxy_headers_enabled=self.proxy_headers_enabled,
        )
        if not math.isfinite(self.request_timeout_seconds):
            raise ValueError("vision gateway deadline must be finite")
        return self


VISION_REMOVED_RESOURCE_KEYS: Final[Mapping[str, str]] = MappingProxyType(
    {
        "placement": "resources.device",
        "server_device": "resources.gpu_ids",
        "server_gpu_devices": "resources.gpu_ids",
        "gpu_sharing": "resources.share and the gpu_lease block",
    }
)

# B3 VLM capability table (R-254): llama.cpp has no allocator cap, so only ``none`` (sizing
# checks) is honoured; ``budgeted`` needs an enforced cap (B2). ``warm`` is the execution warm
# pool keeping replicas loaded (``RuntimeSettings`` binds the two); ``llama-server`` exit
# proves the release.
VLM_CUDA_CAPABILITIES: Final = ResourceCapabilities(
    caps=frozenset({"none"}),
    shares=frozenset({"exclusive", "time_shared"}),
    unloads=frozenset({"on_drain", "warm"}),
    release_proofs=frozenset({"process_exit"}),
)

# S5 attached backend (decisions 371, 408): a vLLM or SGLang server the operator started. The
# gateway owns no process and takes no lease, so it can cap nothing (``none``), prove no release
# (``none``) and never unloads (``resident``). The server takes most of its board by engine
# default (vLLM ``gpu_memory_utilization`` 0.92 in v0.30.0; SGLang v0.5.20 derives
# ``mem_fraction_static`` from the board), so only ``exclusive`` is honest: the host file proves
# the GPU is not shared. A co-resident share would need a lease and a cap the gateway lacks.
ATTACHED_VLM_CAPABILITIES: Final = ResourceCapabilities(
    caps=frozenset({"none"}),
    shares=frozenset({"exclusive"}),
    unloads=frozenset({"resident"}),
    release_proofs=frozenset({"none"}),
)


class VisionParallelism(FrozenConfigModel):
    """How many GPUs an attached server spreads one model over (engine launch arguments).

    ``tensor`` and ``pipeline`` shard one engine; ``data`` is the number of engines one URL
    fronts (vLLM ``--data-parallel-size``, SGLang ``--dp``). The product is the GPU count the
    operator declares in ``resources.gpu_ids``; no ceiling, because a deployment decides it.
    """

    tensor: StrictInt = Field(ge=1)
    pipeline: StrictInt = Field(ge=1)
    data: StrictInt = Field(ge=1)

    @property
    def gpu_count(self) -> int:
        return self.tensor * self.pipeline * self.data


class VisionBackendSettings(FrozenConfigModel):
    """Declared sizing of an attached vLLM or SGLang server (the gateway cannot read or set it).

    The kind is ``vision.runtime``, the version pin ``runtime_release``/``runtime_revision``, the
    concurrent sequences per engine ``server_parallel_slots``, the context ``context_size`` and the
    weight quantization ``weight_quantization``; this block holds only what has no other home.
    ``max_queue_requests`` is the server's own queue limit (vLLM ``--max-num-queued-reqs``, SGLang
    ``--max-queued-requests``), null when it queues without limit; ``image_limit_per_prompt`` is
    its per-prompt image cap (vLLM ``--limit-mm-per-prompt``). Remote media fetching is never
    enabled: the gateway forwards inline ``data:`` images only (a safety rule in source).
    """

    parallelism: VisionParallelism
    max_queue_requests: StrictInt | None = Field(ge=1)
    image_limit_per_prompt: StrictInt = Field(ge=1)


class VisionSettings(FrozenConfigModel):
    """Every field except the optional keys (``_OPTIONAL_VISION_KEYS``) is a required profile value.

    ``provider`` and ``protocol`` are required too (G9a, decision 315): each tracked profile
    declares them, so no profile is completed from a source default.
    """

    provider: Literal["openai_compatible"]
    protocol: Literal["openai_chat_completions"]
    # Chat runtime identity; its request fields come only from the N030 adapter table.
    runtime: VlmRuntime
    # ``attached`` (S5): the gateway fronts a vLLM or SGLang server an operator started on
    # loopback; it owns no process and no artifact (``vlm_backend.py``).
    deployment_mode: Literal["managed_local", "external", "attached"]
    # R3-SERVICE-RESOURCES S3: the replicas of the VLM service (``base_url`` is an input alias
    # for one URL). A managed-local deployment is one process, so exactly one endpoint.
    endpoints: tuple[EndpointEntry, ...] = Field(min_length=1)
    dispatch: DispatchSettings
    allow_remote_endpoint: StrictBool
    service_api_key_file: str | None
    # R2 WP12-A1 QA P1-1: explicit CA trust for this HTTPS binding (null: defaults).
    tls_ca_bundle_file: str | None
    # The wire alias of the served model, a profile value; its identity is checked against the
    # registry or the ``served_model`` expectation (``validate_weight_identity``).
    model_alias: str
    # Weight identity per runtime (R2 WP12-A2 decisions 31-33; ``vlm_identity.py``):
    # llama.cpp serves the 2-bit GGUF; vLLM and SGLang serve the pinned BF16 safetensors
    # identity, optionally with online FP8 (``weight_quantization``) on that server.
    required_weight_format: Literal["gguf", "safetensors"]
    required_quantization_bits: Literal[2, 3, 16]
    quantization_variant: str | None
    # Optional key: absent means null, the only valid value for llama.cpp.
    weight_quantization: Literal["none", "fp8"] | None = None
    artifact_repository: str | None
    artifact_revision: str | None
    gguf_filename: str | None
    gguf_sha256: str | None
    mmproj_filename: str | None
    mmproj_sha256: str | None
    artifact_manifest_path: str | None
    gguf_model_path: str | None
    mmproj_path: str | None
    runtime_os: Literal["windows", "linux"] | None
    runtime_architecture: Literal["x86_64", "aarch64"] | None
    runtime_accelerator: Literal["cpu", "cuda", "rocm", "vulkan"] | None
    runtime_distribution: Literal["release_archive", "source_build"] | None
    runtime_release: str | None
    runtime_revision: str | None
    runtime_artifact_manifest_path: str | None
    runtime_executable_path: str | None
    # Managed llama.cpp launch defaults (``--reasoning``/``--reasoning-budget``). They
    # only apply to a request that omits its own thinking fields, which this client
    # never does; they are kept distinct from the per-request ``thinking`` below.
    server_reasoning: StrictBool | None
    server_reasoning_budget_tokens: StrictInt | None = Field(ge=0)
    # Per-request settings, mapped by the runtime adapter (``vlm_runtime.py``).
    thinking: StrictBool
    thinking_budget_tokens: StrictInt | None = Field(ge=1)
    structured_output: Literal["json_schema", "json_object"]
    # Artifact-bound ceiling (B3 R11): ``qwen35.context_length`` of the pinned GGUF header is
    # 262144, the trained context of the only approved VLM identity.
    context_size: StrictInt | None = Field(ge=1_024)
    max_output_tokens: StrictInt = Field(ge=1)
    sampling_temperature: StrictFloat = Field(ge=0.0, allow_inf_nan=False)
    sampling_temperature_max: StrictFloat = Field(ge=0.0, allow_inf_nan=False)
    sampling_top_p: StrictFloat = Field(gt=0.0, le=1.0)
    # Protocol-bound: ``MAX_TOP_K`` is the llama.cpp ``int32_t`` wire width (vlm_runtime).
    sampling_top_k: StrictInt | None = Field(ge=0, le=MAX_TOP_K)
    sampling_min_p: StrictFloat | None = Field(ge=0.0, le=1.0)
    sampling_presence_penalty: StrictFloat = Field(ge=-2.0, le=2.0)
    sampling_frequency_penalty: StrictFloat = Field(ge=-2.0, le=2.0)
    sampling_repetition_penalty: StrictFloat | None = Field(gt=0.0, allow_inf_nan=False)
    # Protocol-bound: the seed range valid on all three runtimes (``vlm_runtime.MAX_SEED``).
    sampling_seed: StrictInt | None = Field(ge=0, le=MAX_SEED)
    sampling_stop: tuple[str, ...]
    stage_overrides: VisionStageOverrideSet
    reasoning_evidence: VisionReasoningEvidenceSettings
    max_response_bytes: StrictInt = Field(ge=1)
    max_image_bytes: StrictInt = Field(ge=1)
    max_total_image_bytes: StrictInt = Field(ge=1)
    # The bound every wire image is fitted to before it is sent (run 439); required.
    image_transfer: ImageTransferSettings
    image_min_tokens: StrictInt | None = Field(ge=1)
    image_max_tokens: StrictInt | None = Field(ge=1)
    # User timeouts: a finite positive floor, no source ceiling (decision 315).
    request_timeout_seconds: StrictFloat = Field(gt=0, allow_inf_nan=False)
    startup_timeout_seconds: StrictFloat | None = Field(gt=0, allow_inf_nan=False)
    shutdown_timeout_seconds: StrictFloat | None = Field(gt=0, allow_inf_nan=False)
    readiness_poll_interval_seconds: StrictFloat | None = Field(gt=0, allow_inf_nan=False)
    readiness_probe_timeout_seconds: StrictFloat | None = Field(gt=0, allow_inf_nan=False)
    # Decision 369 (Q3): the OpenAI SDK's ``max_retries`` for every VLM request (openai 3.13.0
    # retries timeouts, connection errors, 408/409/429/5xx and ``x-should-retry``; each attempt
    # gets the full request timeout). Required; committed profiles state 0 (no retry).
    transport_retries: StrictInt = Field(ge=0)
    # Concurrent sequences per engine. A managed llama-server needs 2..16 slots (checked in
    # ``validate_deployment_and_artifacts``); an attached server declares its own count.
    server_parallel_slots: StrictInt | None = Field(ge=1)
    # llama.cpp offloads at most the model's layers, so a larger value means "all" (no ceiling).
    server_gpu_layers: StrictInt | None = Field(ge=0)
    server_strategy: Literal["replicated", "sharded"] | None
    server_split_mode: Literal["none", "layer", "row", "tensor"] | None
    server_tensor_split: tuple[StrictFloat, ...] | None
    server_main_gpu: StrictInt | None = Field(ge=0, le=INT32_MAX)
    server_failure_cooldown_seconds: StrictFloat | None = Field(gt=0, allow_inf_nan=False)
    mmproj_offload: StrictBool | None
    # B3 (decisions 364, 366): device, GPU ids (one llama-server replica per id, or one
    # sharded process over all of them, ``--device CUDA<id>``), ``--threads``, the
    # per-process VRAM budget and reserve, RAM, share, cap and lifecycle; null for an external
    # VLM, and ``gpu_lease`` null on the CPU. llama.cpp has no allocator cap, so ``cap: none``
    # only sizes: before a replica starts its GPUs must have budget plus reserve free and the
    # host its RAM budget available, and after readiness its board-use delta must stay within
    # budget plus reserve (``watcher`` enforcement is batch B5).
    resources: ResourceSettings | None
    gpu_lease: GpuLeaseSettings | None
    # Deadline of the bounded host-memory and nvidia-smi probe behind that sizing check.
    resource_probe_timeout_seconds: StrictFloat | None = Field(gt=0, allow_inf_nan=False)
    # S5: the declared sizing of an attached server; null for managed llama.cpp and external.
    backend: VisionBackendSettings | None
    # R2 WP12-A1: the optional authenticated gateway used by ``vlm-serve``.
    service: VisionServiceSettings | None
    # Footprint of one managed replica for the execution warm pool (decision 320(2)); the
    # runtime profile requires it exactly when ``execution.allow_warm_pool`` is on.
    warm_footprint: WarmFootprintSettings | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    # R3-VLM-NEUTRAL R2: the admin's pinned expectation of a vLLM or SGLang model. Absent means
    # the registry rule (the one registered Qwen3.5-2B identity); present, every field of the
    # block is required. Omitted from the dump while absent so existing profiles keep their digest.
    served_model: ServedModelExpectation | None = Field(
        default=None, exclude_if=lambda value: value is None
    )

    @model_validator(mode="before")
    @classmethod
    def require_explicit_profile(cls, value: object) -> object:
        if not isinstance(value, Mapping):
            return value
        if "verification_protocol" in value:
            raise ValueError(
                "vision.verification_protocol moved to verification.protocol; remove it"
            )
        refuse_removed_resource_keys(value, VISION_REMOVED_RESOURCE_KEYS, "vision")
        if set(cls.model_fields).difference(value, _OPTIONAL_VISION_KEYS):
            raise ValueError("vision profile must declare every setting explicitly")
        return value

    # Read-only views of ``resources`` under the pre-B3 names, so callers keep one meaning.
    @property
    def placement(self) -> Literal["cpu", "cuda"] | None:
        return None if self.resources is None else self.resources.device

    @property
    def server_gpu_devices(self) -> tuple[str, ...] | None:
        """The llama.cpp ``--device`` names of the configured GPUs, in config order.

        ``None`` off CUDA, as the removed field was, so route fingerprints keep their values.
        """

        if self.resources is None or self.resources.device != "cuda":
            return None
        return tuple(f"CUDA{gpu}" for gpu in self.resources.gpu_ids)

    @property
    def server_device(self) -> str | None:
        devices = self.server_gpu_devices
        return devices[0] if devices else None

    @property
    def gpu_sharing(self) -> GpuSharingSettings | None:
        if self.resources is None:
            return None
        return gpu_sharing_view(self.resources, self.gpu_lease)

    def replica_device_groups(self) -> tuple[tuple[int, ...], ...]:
        """Return the CUDA indices each managed server process occupies."""

        if self.deployment_mode == "external" or self.placement != "cuda":
            return ()
        assert self.resources is not None
        indices = tuple(self.resources.gpu_ids)
        if self.deployment_mode == "attached":
            # One server (possibly sharded or data-parallel inside) holds every declared GPU.
            return (indices,)
        if self.server_strategy == "sharded":
            return (indices,)
        return tuple((index,) for index in indices)

    @field_validator("required_quantization_bits", mode="before")
    @classmethod
    def require_exact_invariants(cls, value: object) -> object:
        allowed = {
            *WEIGHT_FORMAT_BITS.values(),
            *(identity.quantization_bits for identity in APPROVED_VLM_GGUF_IDENTITIES.values()),
        }
        if type(value) is not int or value not in allowed:
            raise ValueError("vision safety invariant has the wrong exact type or value")
        return value

    @model_validator(mode="after")
    def validate_weight_identity(self) -> VisionSettings:
        """Bind each runtime to the one Qwen3.5-2B identity it can serve (N038)."""

        if self.served_model is not None:
            # First: a llama.cpp or managed block must be refused before the GGUF branch returns.
            self.served_model.require_fits(self.runtime, self.deployment_mode)
        expected_format = RUNTIME_WEIGHT_FORMAT[self.runtime]
        if self.required_weight_format != expected_format:
            if self.runtime == "llama_cpp":
                raise ValueError("llama.cpp serves only the approved Qwen3.5-2B GGUF identity")
            raise ValueError(
                f"{self.runtime} cannot serve the GGUF and mmproj identity as a vision model; "
                "declare the pinned Qwen/Qwen3.5-2B safetensors identity"
            )
        bits = WEIGHT_FORMAT_BITS[expected_format]
        if self.model_alias == QWEN4_LMF691_MODEL_ID:
            if self.deployment_mode != "managed_local" or expected_format != "gguf":
                raise ValueError("the LMF691 Qwen4 arm requires managed local GGUF")
            bits = APPROVED_VLM_GGUF_IDENTITIES[self.model_alias].quantization_bits
        if self.required_quantization_bits != bits:
            raise ValueError("vision weight bits do not match the approved weight format")
        if expected_format == "gguf":
            if self.weight_quantization is not None:
                raise ValueError("llama.cpp GGUF identity cannot set a server weight quantization")
            return self
        if self.weight_quantization is None:
            raise ValueError(f"{self.runtime} requires an explicit weight_quantization")
        if self.quantization_variant is not None:
            raise ValueError("the safetensors identity has no GGUF quantization variant")
        if self.served_model is not None:
            return self._validate_served_model()
        if (
            self.artifact_repository != QWEN35_2B_SAFETENSORS_REPOSITORY
            or self.artifact_revision != QWEN35_2B_SAFETENSORS_REVISION
        ):
            raise ValueError("the safetensors identity must name the pinned repository revision")
        return self

    def _validate_served_model(self) -> VisionSettings:
        """R3-VLM-NEUTRAL R2: the admin pins the served model instead of the 2B registry entry.

        The repository and revision are the admin's declared claim (the runtime cannot prove
        them; ``served_model.artifact_proof`` says so); they must still be present and well-formed.
        """

        expectation = self.served_model
        assert expectation is not None
        if not served_text_matches(expectation.served_model_id, self.model_alias):
            raise ValueError(
                f"{IDENTITY_MISMATCH_CODE}: vision.model_alias must equal "
                "vision.served_model.served_model_id exactly"
            )
        if self.artifact_repository is None or not _DECLARED_REPOSITORY.fullmatch(
            self.artifact_repository
        ):
            raise ValueError(
                "vision.served_model needs a declared artifact_repository of the form owner/name"
            )
        if self.artifact_revision is None or not _DECLARED_REVISION.fullmatch(
            self.artifact_revision
        ):
            raise ValueError(
                "vision.served_model needs a declared artifact_revision of 40 lowercase hex digits"
            )
        return self

    def expected_server_arguments(self) -> tuple[str, ...]:
        """Return the weight arguments the external vLLM or SGLang server must use."""

        if self.weight_quantization is None:
            return ()
        return expected_server_quantization_arguments(self.runtime, self.weight_quantization)

    @field_validator("sampling_stop", mode="before")
    @classmethod
    def reject_stripped_stop(cls, value: object) -> object:
        return _reject_whitespace_stop(value)

    @field_validator("sampling_stop")
    @classmethod
    def validate_stop(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        return validate_stop_sequences(value)

    def request_parameters(self, stage: VlmStageRole) -> VlmRequestParameters:
        """Return the effective request settings for one stage (overrides over base)."""

        # The enhancer and the concept-card builder have no override slot of their own; they
        # take the planner's.
        override: VisionStageOverrides | None = (
            None
            if stage == "base"
            else getattr(
                self.stage_overrides,
                "planner" if stage in {"prompt_enhancer", "concept_cards"} else stage,
            )
        )

        def pick[T](name: str, base: T) -> T:
            if override is not None and name in override.model_fields_set:
                return cast(T, getattr(override, name))
            return base

        temperature = pick("sampling_temperature", self.sampling_temperature)
        if temperature > self.sampling_temperature_max:
            raise ValueError("sampling temperature exceeds the vision profile limit")
        return VlmRequestParameters(
            thinking=pick("thinking", self.thinking),
            thinking_budget_tokens=pick("thinking_budget_tokens", self.thinking_budget_tokens),
            max_output_tokens=pick("max_output_tokens", self.max_output_tokens),
            temperature=temperature,
            top_p=pick("sampling_top_p", self.sampling_top_p),
            top_k=pick("sampling_top_k", self.sampling_top_k),
            min_p=pick("sampling_min_p", self.sampling_min_p),
            presence_penalty=pick("sampling_presence_penalty", self.sampling_presence_penalty),
            frequency_penalty=pick("sampling_frequency_penalty", self.sampling_frequency_penalty),
            repetition_penalty=pick(
                "sampling_repetition_penalty", self.sampling_repetition_penalty
            ),
            seed=pick("sampling_seed", self.sampling_seed),
            stop=pick("sampling_stop", self.sampling_stop),
        )

    @model_validator(mode="before")
    @classmethod
    def accept_base_url_alias(cls, value: object) -> object:
        return endpoint_alias_input(value, label="vision")

    @property
    def base_url(self) -> str:
        """The one URL of a single-endpoint section; several are read from ``endpoints``."""
        url = single_endpoint_url(self.endpoints, label="vision")
        assert url is not None
        return url

    @model_validator(mode="after")
    def validate_tls_ca_bundle(self) -> VisionSettings:
        for url in endpoint_urls(self.endpoints):
            validate_ca_bundle_setting(self.tls_ca_bundle_file, base_url=url, label="vision")
        return self

    @model_validator(mode="after")
    def validate_endpoint_block(self) -> VisionSettings:
        check_dispatch_block(
            self.endpoints,
            self.dispatch,
            label="vision",
            retry_class="pure_compute",
            # A managed-local gateway and an attached gateway are one process: one endpoint.
            max_endpoints=None if self.deployment_mode == "external" else 1,
            transport_retries=self.transport_retries,
            canonical=canonical_service_endpoint,
        )
        return self

    @model_validator(mode="after")
    def validate_deployment_and_artifacts(self) -> VisionSettings:
        from image_correction.qwen_client import validate_base_url

        if self.sampling_temperature_max > LEGACY_VISION_SAMPLING_TEMPERATURE_MAX and (
            self.runtime != "vllm"
        ):
            raise ValueError("only vLLM supports an extended vision temperature range")
        for url in endpoint_urls(self.endpoints):
            validate_base_url(url, allow_remote_endpoint=self.allow_remote_endpoint)
        adapter = runtime_adapter(self.runtime)
        if self.runtime_release is None or self.runtime_revision is None:
            raise ValueError("vision runtime requires a pinned release and revision")
        adapter.validate_pin(self.runtime_release, self.runtime_revision)
        stage_max_output_tokens: list[int] = []
        for stage in VLM_STAGE_ROLES:
            try:
                parameters = self.request_parameters(stage)
                adapter.validate(parameters)
            except ValueError as error:
                raise ValueError(f"vision {stage} request settings are invalid: {error}") from None
            if self.deployment_mode == "managed_local" and (
                parameters.top_k is None or parameters.min_p is None
            ):
                # The managed baseline always states top-k and min-p; a stage cannot
                # hand them back to an unpinned server default (R2 WP10 QA P3-3).
                raise ValueError(
                    f"managed Qwen {stage} settings require explicit top-k and min-p values"
                )
            stage_max_output_tokens.append(parameters.max_output_tokens)
        if self.deployment_mode == "attached":
            if self.runtime == "llama_cpp":
                raise ValueError(
                    "attached vision deployment serves only vllm or sglang; llama.cpp is "
                    "supervised (managed_local)"
                )
        elif self.backend is not None:
            raise ValueError("vision.backend is declared only by an attached vision deployment")
        if self.deployment_mode == "managed_local":
            if self.runtime != "llama_cpp":
                raise ValueError("managed-local vision deployment supports only llama.cpp")
            if self.server_reasoning is None or self.server_reasoning_budget_tokens is None:
                raise ValueError("managed Qwen requires an explicit launch reasoning default")
            if self.server_reasoning:
                if not 0 < self.server_reasoning_budget_tokens < self.max_output_tokens:
                    raise ValueError("thinking requires a bounded positive reasoning budget")
            elif self.server_reasoning_budget_tokens != 0:
                raise ValueError("non-thinking Qwen requires a zero reasoning budget")
        elif self.server_reasoning is not None or self.server_reasoning_budget_tokens is not None:
            raise ValueError(
                "external or attached vision deployment cannot set server launch defaults"
            )
        if self.deployment_mode == "attached" and self.backend is None:
            raise ValueError("attached vision deployment requires the vision.backend block")
        if self.deployment_mode == "external":
            if not self.allow_remote_endpoint:
                raise ValueError("external vision deployment requires remote endpoint approval")
            if self.service_api_key_file is None:
                raise ValueError("external vision deployment requires a service credential file")
        elif self.allow_remote_endpoint or self.service_api_key_file is not None:
            raise ValueError(
                "managed-local and attached vision deployments cannot use remote credentials"
            )
        artifact_values = (
            self.artifact_repository,
            self.artifact_revision,
            self.gguf_filename,
            self.gguf_sha256,
            self.mmproj_filename,
            self.mmproj_sha256,
            self.artifact_manifest_path,
            self.gguf_model_path,
            self.mmproj_path,
            self.runtime_executable_path,
            self.runtime_os,
            self.runtime_architecture,
            self.runtime_accelerator,
            self.runtime_distribution,
            self.runtime_artifact_manifest_path,
        )
        if self.deployment_mode == "managed_local" and any(
            value is None for value in artifact_values
        ):
            raise ValueError("managed-local vision deployment requires pinned artifacts")
        # The safetensors identity names the repository revision the external server
        # must serve (a declared expectation); it still owns no local artifact.
        claimed = (
            artifact_values[2:] if self.required_weight_format == "safetensors" else artifact_values
        )
        if self.deployment_mode != "managed_local" and any(value is not None for value in claimed):
            raise ValueError("external or attached vision deployment cannot claim local artifacts")
        if (
            self.deployment_mode == "managed_local"
            and self.context_size is not None
            and self.server_parallel_slots is not None
            and self.image_max_tokens is not None
            and max(stage_max_output_tokens) + self.image_max_tokens
            >= self.context_size // self.server_parallel_slots
        ):
            raise ValueError("Qwen output and image budgets must fit below per-slot context")
        if (
            self.deployment_mode == "managed_local"
            and self.server_parallel_slots is not None
            and self.server_parallel_slots < 2
        ):
            # Safety-bound floor (CLAUDE.md section 8: a service overlaps requests); the slot
            # count has no source ceiling, the profile chooses it (decision 315).
            raise ValueError("a managed llama-server runs at least 2 parallel slots")
        if self.deployment_mode == "attached":
            self._validate_attached(max(stage_max_output_tokens))
        local_server_values = (
            self.resources,
            self.resource_probe_timeout_seconds,
            self.context_size,
            self.image_min_tokens,
            self.image_max_tokens,
            self.startup_timeout_seconds,
            self.shutdown_timeout_seconds,
            self.server_parallel_slots,
            self.server_gpu_layers,
            self.mmproj_offload,
            self.server_failure_cooldown_seconds,
            self.readiness_poll_interval_seconds,
            self.readiness_probe_timeout_seconds,
        )
        if self.deployment_mode == "managed_local" and any(
            value is None for value in local_server_values
        ):
            raise ValueError("managed-local vision deployment requires server settings")
        if self.deployment_mode == "external" and (
            any(value is not None for value in local_server_values) or self.gpu_lease is not None
        ):
            raise ValueError("external vision deployment cannot configure server placement")
        if self.deployment_mode == "attached" and self.resource_probe_timeout_seconds is not None:
            # No replica starts here, so there is no sizing probe for the setting to bound.
            raise ValueError("attached vision deployment starts no replica and probes no sizing")
        if (
            self.deployment_mode == "managed_local"
            and self.placement == "cpu"
            and (self.server_gpu_layers != 0 or self.mmproj_offload is not False)
        ):
            raise ValueError("CPU vision placement cannot allocate GPU resources")
        if (
            self.deployment_mode == "managed_local"
            and self.placement == "cuda"
            and self.server_gpu_layers == 0
        ):
            raise ValueError("CUDA vision placement requires an explicit GPU device")
        strategy = self.server_strategy
        devices = self.server_gpu_devices or ()
        if self.deployment_mode != "managed_local" and any(
            value is not None
            for value in (
                self.server_strategy,
                self.server_split_mode,
                self.server_tensor_split,
                self.server_main_gpu,
                self.server_failure_cooldown_seconds,
            )
        ):
            raise ValueError("external or attached vision deployment cannot claim local topology")
        if self.deployment_mode == "managed_local":
            if strategy is None:
                raise ValueError("managed local vision must declare server_strategy")
            assert self.resources is not None
            self._validate_resources(self.resources)
            if strategy == "replicated" and any(
                value is not None
                for value in (
                    self.server_split_mode,
                    self.server_tensor_split,
                    self.server_main_gpu,
                )
            ):
                raise ValueError("replicated Qwen servers cannot configure sharding flags")
            if strategy == "sharded":
                if len(devices) < 2 or self.server_split_mode in {None, "none"}:
                    raise ValueError("sharded Qwen requires multiple devices and split mode")
                if self.server_main_gpu is not None and self.server_split_mode != "row":
                    raise ValueError("Qwen main GPU is supported only for row split mode")
                if self.server_main_gpu is not None and self.server_main_gpu >= len(devices):
                    raise ValueError("Qwen main GPU index exceeds configured devices")
                if self.server_split_mode == "tensor":
                    weights = self.server_tensor_split
                    if (
                        weights is None
                        or len(weights) != len(devices)
                        or any(not math.isfinite(weight) or weight <= 0 for weight in weights)
                    ):
                        raise ValueError("tensor-split weights must match Qwen devices")
                elif self.server_tensor_split is not None:
                    raise ValueError("tensor-split weights require tensor split mode")
        for digest in (self.gguf_sha256, self.mmproj_sha256):
            if digest is not None and not re.fullmatch(r"[0-9a-f]{64}", digest):
                raise ValueError("vision artifact sha256 is invalid")
        for revision in (self.artifact_revision, self.runtime_revision):
            if revision is not None and not re.fullmatch(r"[0-9a-f]{40}", revision):
                raise ValueError("vision artifact revision must be immutable")
        for filename in (self.gguf_filename, self.mmproj_filename):
            if filename is not None and Path(filename).name != filename:
                raise ValueError("vision artifact filename must not contain a path")
        if self.deployment_mode == "managed_local":
            assert self.gguf_model_path is not None
            assert self.mmproj_path is not None
            assert self.gguf_filename is not None
            assert self.mmproj_filename is not None
            model_path = PurePosixPath(self.gguf_model_path.replace("\\", "/"))
            projector_path = PurePosixPath(self.mmproj_path.replace("\\", "/"))
            assert self.artifact_manifest_path is not None
            marker_path = PurePosixPath(self.artifact_manifest_path.replace("\\", "/"))
            if self.model_alias == QWEN4_LMF691_MODEL_ID:
                approved = APPROVED_VLM_GGUF_IDENTITIES[self.model_alias]
                directory = marker_path.parent
                if (
                    self.gguf_filename != approved.entrypoint_basename
                    or self.mmproj_filename != approved.projector_filename
                    or model_path != directory / approved.model_filename
                    or projector_path != directory / approved.projector_filename
                    or marker_path.name != ".artifact-manifest.json"
                ):
                    raise ValueError("managed Qwen4 paths must match the ordered bundle layout")
            else:
                if (
                    model_path.name != self.gguf_filename
                    or projector_path.name != self.mmproj_filename
                    or model_path.parent != projector_path.parent
                ):
                    raise ValueError("managed Qwen paths must identify the pinned pair together")
                if marker_path != model_path.parent / ".artifact-manifest.json":
                    raise ValueError("Qwen artifact marker must stay beside the configured pair")
        if self.max_total_image_bytes < self.max_image_bytes:
            raise ValueError("total image budget cannot be smaller than one image budget")
        if self.image_transfer.max_transfer_bytes > self.max_image_bytes:
            raise ValueError("image transfer bound cannot exceed the per-image byte budget")
        if (
            self.image_min_tokens is not None
            and self.image_max_tokens is not None
            and self.image_min_tokens > self.image_max_tokens
        ):
            raise ValueError("minimum image tokens cannot exceed the maximum")
        if self.runtime_accelerator == "rocm" and self.runtime_os != "linux":
            raise ValueError("ROCm vision runtime requires Linux")
        if self.deployment_mode == "managed_local":
            manifest = str(self.runtime_artifact_manifest_path).replace("\\", "/")
            if (
                self.runtime_distribution == "release_archive"
                and not manifest.startswith("configs/")
                and not manifest.startswith("./configs/")
            ):
                raise ValueError("release runtime manifest must be a project config")
            if (
                self.runtime_distribution == "source_build"
                and not manifest.startswith("models/")
                and not manifest.startswith("./models/")
            ):
                raise ValueError("source-build manifest must be stored with the runtime")
        self._validate_gateway()
        return self

    def _validate_resources(self, resources: ResourceSettings) -> None:
        cuda = resources.device == "cuda"
        if resources.cap == "watcher":
            # Accepting it now would be a setting with no effect.
            raise ValueError("vision cap=watcher needs the VRAM watcher of batch B5; use cap none")
        check_capabilities(resources, VLM_CUDA_CAPABILITIES if cuda else CPU_PROCESS_CAPABILITIES)
        if resources.workers_per_gpu != 1:
            raise ValueError("managed Qwen runs one llama-server process per GPU group")
        validate_resource_lease(
            resources,
            self.gpu_lease,
            deadline_seconds=self.startup_timeout_seconds or 0.0,
            label="managed Qwen vision",
        )
        if self.resource_probe_timeout_seconds is not None and not math.isfinite(
            self.resource_probe_timeout_seconds
        ):
            raise ValueError("vision resource probe timeout must be finite")

    def _validate_attached(self, max_output_tokens: int) -> None:
        """An attached vLLM or SGLang server: declared sizing, loopback, nothing it would own."""

        backend, resources = self.backend, self.resources
        if backend is None or resources is None or self.gpu_lease is None or self.service is None:
            raise ValueError(
                "attached vision deployment requires backend, resources, gpu_lease and service"
            )
        if (
            self.context_size is None
            or self.server_parallel_slots is None
            or self.readiness_poll_interval_seconds is None
            or self.readiness_probe_timeout_seconds is None
        ):
            raise ValueError("attached vision deployment requires server settings")
        # No source ceiling on the two timeouts (decision 315), so the invariant the derived
        # window needs is checked here: an infinite window trusts a dead backend's last reading.
        if not math.isfinite(
            attached_freshness_seconds(
                self.readiness_poll_interval_seconds, self.readiness_probe_timeout_seconds
            )
        ):
            raise ValueError(
                "attached vision readiness window (poll interval plus two cycles of "
                "probe timeouts) must be finite"
            )
        if any(
            value is not None
            for value in (
                self.image_min_tokens,
                self.image_max_tokens,
                self.startup_timeout_seconds,
                self.shutdown_timeout_seconds,
                self.server_gpu_layers,
                self.mmproj_offload,
                self.warm_footprint,
            )
        ):
            raise ValueError("attached vision deployment cannot claim llama-server launch settings")
        if max_output_tokens >= self.context_size:
            raise ValueError("attached vision output budget must fit below the declared context")
        if resources.device != "cuda":
            raise ValueError("an attached vision backend declares the GPUs it occupies (cuda)")
        check_capabilities(resources, ATTACHED_VLM_CAPABILITIES)
        if resources.workers_per_gpu != 1:
            raise ValueError("an attached vision backend is one server process per GPU group")
        if backend.parallelism.gpu_count != len(resources.gpu_ids):
            raise ValueError("vision.backend.parallelism must multiply to the number of gpu_ids")
        validate_resource_lease(
            resources,
            self.gpu_lease,
            deadline_seconds=self.request_timeout_seconds,
            label="attached vision",
        )

    def _validate_gateway(self) -> None:
        service = self.service
        if service is None:
            return
        if self.deployment_mode == "attached":
            self._validate_attached_gateway(service)
            return
        if self.deployment_mode != "managed_local":
            raise ValueError("only managed-local vision can run the project VLM gateway")
        assert self.server_parallel_slots is not None
        assert self.startup_timeout_seconds is not None
        assert self.shutdown_timeout_seconds is not None
        parsed = urlsplit(self.base_url)
        assert parsed.port is not None
        replicas = max(1, len(self.replica_device_groups()))
        if service.port in range(parsed.port, parsed.port + replicas):
            raise ValueError("vision gateway port collides with a managed replica port")
        if service.max_concurrent_requests > replicas * self.server_parallel_slots:
            raise ValueError("vision gateway admission exceeds the replicas' parallel slots")
        if service.max_request_bytes < 4 * ((self.max_total_image_bytes + 2) // 3):
            raise ValueError("vision gateway request limit cannot carry the image budget")
        if service.max_response_bytes < self.max_response_bytes:
            raise ValueError("vision gateway response limit undercuts the vision response limit")
        if service.request_timeout_seconds < (
            self.startup_timeout_seconds + self.request_timeout_seconds
        ):
            raise ValueError("vision gateway deadline must cover replica startup plus inference")
        if service.graceful_shutdown_seconds < self.shutdown_timeout_seconds * 2:
            raise ValueError("vision gateway shutdown must cover both replica stop phases")

    def _validate_attached_gateway(self, service: VisionServiceSettings) -> None:
        backend = self.backend
        assert backend is not None and self.server_parallel_slots is not None
        parsed = urlsplit(self.base_url)
        assert parsed.port is not None
        if service.port == parsed.port:
            raise ValueError("vision gateway port collides with the attached backend port")
        if service.max_concurrent_requests > backend.parallelism.data * self.server_parallel_slots:
            raise ValueError("vision gateway admission exceeds the attached sequences")
        if service.max_images_per_request > backend.image_limit_per_prompt:
            raise ValueError(
                "vision gateway image count exceeds the backend per-prompt image limit"
            )
        if service.max_request_bytes < 4 * ((self.max_total_image_bytes + 2) // 3):
            raise ValueError("vision gateway request limit cannot carry the image budget")
        if service.max_response_bytes < self.max_response_bytes:
            raise ValueError("vision gateway response limit undercuts the vision response limit")
        if service.request_timeout_seconds < self.request_timeout_seconds:
            raise ValueError("vision gateway deadline must cover one inference")


SEGMENTATION_REMOVED_RESOURCE_KEYS: Final[Mapping[str, str]] = MappingProxyType(
    {
        "device": "resources.device",
        "gpu_ids": "resources.gpu_ids",
        "max_gpu_workers": "resources.workers_per_gpu",
        "max_cpu_workers": "resources.workers_per_gpu",
        "worker_cpu_threads": "resources.cpu_threads",
        "resource_residency": "resources.lifecycle.unload",
        "idle_grace_seconds": "resources.lifecycle.idle_timeout_seconds",
        "allow_warm_pool": "resources.lifecycle.unload",
        "gpu_sharing": "resources.share and the gpu_lease block",
    }
)

# B3 capability tables (R-254). A SAM 3 or SDXL CUDA worker is a child process that sets its
# own allocator fraction before loading, so process exit proves the release. ``budgeted`` is
# not offered: their lease paths pass no ledger claim (the B2 ``budget=`` hook); PM decision
# pending user review. ``warm`` needs the approved ``warm_pool`` block (``check_warm_binding``).
SAM3_CUDA_CAPABILITIES: Final = ResourceCapabilities(
    caps=frozenset({"allocator_fraction"}),
    shares=frozenset({"exclusive", "time_shared"}),
    unloads=frozenset({"on_drain", "warm"}),
    release_proofs=frozenset({"process_exit"}),
)
# A CPU worker process holds no GPU memory: no cap, no sharing, process exit as the proof.
CPU_PROCESS_CAPABILITIES: Final = ResourceCapabilities(
    caps=frozenset({"none"}),
    shares=frozenset({"exclusive"}),
    unloads=frozenset({"on_drain", "warm"}),
    release_proofs=frozenset({"process_exit"}),
)


class SegmentationSettings(FrozenConfigModel):
    # R-255: every field is declared by the profile (``require_explicit_profile``); external
    # routes declare local fields null. Offline loading is safety-bound, not a profile key: the
    # adapter hard-wires local_files_only=True; OFFLINE_ARTIFACT_LOADING records it for digests.
    backend: Literal["transformers_sam3"]
    deployment_mode: Literal["managed_local", "external"]
    # R3-SERVICE-RESOURCES S3: the replicas of the SAM 3 service (``base_url`` is an input alias
    # for one URL). A managed-local deployment is one process, so exactly one endpoint.
    endpoints: tuple[EndpointEntry, ...] = Field(min_length=1)
    dispatch: DispatchSettings
    allow_remote_endpoint: StrictBool
    service_api_key_file: str | None
    # R2 WP12-A1 QA P1-1: explicit CA trust for this HTTPS binding (null: defaults).
    tls_ca_bundle_file: str | None
    artifact_repository: str | None
    artifact_revision: str | None
    artifact_manifest_path: str | None
    model_snapshot_path: str | None
    dtype: Literal["float32", "float16", "bfloat16"] | None
    allow_tf32: StrictBool
    attention_backend: Literal["sdpa", "eager"] | None
    instance_threshold: StrictFloat = Field(ge=0, le=1)
    mask_threshold: StrictFloat = Field(ge=0, le=1)
    reuse_vision_features: StrictBool
    # Protocol-bound: a SAM request carries at most ``SAM_REQUEST_MAX_QUERIES`` queries, so a
    # larger service limit could never be reached.
    max_queries_per_request: StrictInt = Field(ge=1, le=SAM_REQUEST_MAX_QUERIES)
    max_query_bytes: StrictInt = Field(ge=1)
    max_image_bytes: StrictInt = Field(ge=1)
    max_image_pixels: StrictInt = Field(ge=1)
    max_request_body_bytes: StrictInt = Field(ge=1)
    max_queue_depth: StrictInt = Field(ge=2)
    max_batch_size: StrictInt = Field(ge=2)
    max_concurrent_requests: StrictInt = Field(ge=2)
    batch_window_milliseconds: StrictInt = Field(ge=0)
    request_deadline_seconds: StrictFloat = Field(gt=0, allow_inf_nan=False)
    # Spawn-to-ready budget of one transient SAM worker: a managed profile declares it,
    # an external profile declares null.
    worker_startup_timeout_seconds: StrictFloat | None = Field(gt=0, allow_inf_nan=False)
    worker_shutdown_seconds: StrictFloat | None = Field(gt=0, allow_inf_nan=False)
    worker_kill_seconds: StrictFloat | None = Field(gt=0, allow_inf_nan=False)
    worker_max_frame_bytes: StrictInt | None = Field(ge=1, le=UINT32_MAX)
    worker_max_response_bytes: StrictInt | None = Field(ge=1, le=UINT32_MAX)
    # B3: device, GPU ids, workers, CPU threads, per-worker VRAM budget and reserve, RAM,
    # share, cap and lifecycle (decisions 364, 366). ``lifecycle.unload: warm`` keeps the SAM
    # worker resident for ``idle_timeout_seconds`` under the approved ``warm_pool`` block
    # (decisions 275, 320). Both blocks are null for external segmentation; ``gpu_lease`` is
    # null on the CPU.
    resources: ResourceSettings | None
    gpu_lease: GpuLeaseSettings | None
    warm_pool: WarmPoolSettings | None
    service: ManagedServiceApiSettings | None

    @model_validator(mode="before")
    @classmethod
    def require_explicit_profile(cls, value: object) -> object:
        value = endpoint_alias_input(value, label="segmentation")
        if not isinstance(value, Mapping):
            return value
        refuse_removed_resource_keys(value, SEGMENTATION_REMOVED_RESOURCE_KEYS, "segmentation")
        missing = set(cls.model_fields).difference(value)
        if missing:
            raise _undeclared_settings("segmentation profile", missing)
        return value

    @property
    def base_url(self) -> str:
        """The one URL of a single-endpoint section; several are read from ``endpoints``."""
        url = single_endpoint_url(self.endpoints, label="segmentation")
        assert url is not None
        return url

    @field_validator(
        "worker_shutdown_seconds",
        "worker_kill_seconds",
        "worker_startup_timeout_seconds",
        mode="before",
    )
    @classmethod
    def require_finite_worker_timeouts(cls, value: object) -> object:
        if value is None:
            return value
        if isinstance(value, bool) or not isinstance(value, float) or not math.isfinite(value):
            raise ValueError("segmentation worker timeout must be a finite float")
        return value

    @property
    def end_to_end_deadline_seconds(self) -> float:
        """Return the caller budget: worker startup plus inference when managed."""

        return self.request_deadline_seconds + (self.worker_startup_timeout_seconds or 0.0)

    # Read-only views of ``resources`` under the pre-B3 names, so callers keep one meaning.
    @property
    def device(self) -> Literal["cpu", "cuda"] | None:
        return None if self.resources is None else self.resources.device

    @property
    def gpu_ids(self) -> tuple[int, ...] | None:
        return None if self.resources is None else tuple(self.resources.gpu_ids)

    @property
    def max_gpu_workers(self) -> int | None:
        if self.resources is None:
            return None
        return self.resources.worker_count if self.resources.device == "cuda" else 0

    @property
    def max_cpu_workers(self) -> int | None:
        if self.resources is None:
            return None
        return self.resources.worker_count if self.resources.device == "cpu" else 1

    @property
    def worker_cpu_threads(self) -> int | None:
        return None if self.resources is None else self.resources.cpu_threads

    @property
    def resource_residency(self) -> Literal["unload_when_idle", "warm_pool"]:
        return "warm_pool" if self.allow_warm_pool else "unload_when_idle"

    @property
    def allow_warm_pool(self) -> bool:
        return self.resources is not None and self.resources.lifecycle.unload == "warm"

    @property
    def idle_grace_seconds(self) -> float:
        if self.resources is None:
            return 0.0
        return self.resources.lifecycle.idle_timeout_seconds or 0.0

    @property
    def gpu_sharing(self) -> GpuSharingSettings | None:
        if self.resources is None:
            return None
        return gpu_sharing_view(self.resources, self.gpu_lease)

    @model_validator(mode="after")
    def validate_tls_ca_bundle(self) -> SegmentationSettings:
        for url in endpoint_urls(self.endpoints):
            validate_ca_bundle_setting(self.tls_ca_bundle_file, base_url=url, label="segmentation")
        return self

    @model_validator(mode="after")
    def validate_endpoint_block(self) -> SegmentationSettings:
        check_dispatch_block(
            self.endpoints,
            self.dispatch,
            label="segmentation",
            retry_class="pure_compute",
            max_endpoints=1 if self.deployment_mode == "managed_local" else None,
            transport_retries=None,
            canonical=canonical_service_endpoint,
        )
        return self

    @model_validator(mode="after")
    def validate_deployment_and_limits(self) -> SegmentationSettings:
        from image_correction.qwen_client import validate_base_url

        for url in endpoint_urls(self.endpoints):
            validate_base_url(url, allow_remote_endpoint=self.allow_remote_endpoint)
        if self.max_request_body_bytes < self.max_image_bytes:
            raise ValueError("segmentation request body budget cannot be smaller than image budget")
        if self.max_batch_size > self.max_concurrent_requests:
            raise ValueError("segmentation batch size cannot exceed concurrent request limit")
        if self.worker_max_frame_bytes is not None:
            required_frame_bytes = minimum_worker_frame_bytes(
                max_image_bytes=self.max_image_bytes,
                max_request_body_bytes=self.max_request_body_bytes,
                max_batch_size=self.max_batch_size,
            )
            if self.worker_max_frame_bytes < required_frame_bytes:
                raise ValueError(
                    "segmentation worker frame must cover one maximum micro-batch: "
                    "1024 + batch_size * (base64(max_image_bytes) + "
                    "max_request_body_bytes + 1024)"
                )
        if self.worker_max_response_bytes is not None:
            minimum_response_bytes = minimum_worker_response_bytes(
                max_queries_per_request=self.max_queries_per_request,
                max_batch_size=self.max_batch_size,
            )
            if self.worker_max_response_bytes < minimum_response_bytes:
                raise ValueError(
                    "segmentation worker response budget cannot represent every "
                    "resource_limited query outcome"
                )
            if (
                self.worker_max_frame_bytes is not None
                and self.worker_max_response_bytes > self.worker_max_frame_bytes
            ):
                raise ValueError("segmentation worker response budget exceeds its frame budget")
        local_artifacts = (
            self.artifact_repository,
            self.artifact_revision,
            self.artifact_manifest_path,
            self.model_snapshot_path,
        )
        local_execution = (
            self.resources,
            self.dtype,
            self.attention_backend,
            self.worker_shutdown_seconds,
            self.worker_kill_seconds,
            self.worker_max_frame_bytes,
            self.worker_max_response_bytes,
            self.worker_startup_timeout_seconds,
        )
        if self.deployment_mode == "managed_local":
            if self.allow_remote_endpoint or self.service_api_key_file is not None:
                raise ValueError("managed-local segmentation cannot use remote credentials")
            if (
                local_artifacts[:3]
                != (
                    SAM3_REPOSITORY,
                    SAM3_REVISION,
                    SAM3_ARTIFACT_MANIFEST_PATH,
                )
                or self.model_snapshot_path is None
            ):
                raise ValueError("managed-local segmentation requires the approved SAM3 snapshot")
            if any(value is None for value in local_execution):
                raise ValueError("managed-local segmentation requires local execution settings")
            resources = self.resources
            assert resources is not None
            cuda = resources.device == "cuda"
            check_capabilities(
                resources, SAM3_CUDA_CAPABILITIES if cuda else CPU_PROCESS_CAPABILITIES
            )
            if not cuda and self.dtype != "float32":
                raise ValueError("CPU segmentation requires float32")
            if cuda and resources.workers_per_gpu != 1:
                raise ValueError("CUDA segmentation requires one worker for every selected GPU")
            if cuda and resources.worker_count > self.max_concurrent_requests:
                raise ValueError("segmentation concurrency must admit every selected GPU worker")
            if self.service is None:
                raise ValueError("managed segmentation requires service runner settings")
            self.service.validate_client_url(self.base_url, label="segmentation")
            validate_resource_lease(
                resources,
                self.gpu_lease,
                deadline_seconds=self.end_to_end_deadline_seconds,
                label="managed segmentation",
            )
            check_warm_binding(resources, self.warm_pool)
            assert self.worker_shutdown_seconds is not None
            assert self.worker_kill_seconds is not None
            if self.service.graceful_shutdown_seconds < (
                self.worker_shutdown_seconds + self.worker_kill_seconds
            ):
                raise ValueError("segmentation server shutdown cannot cover worker teardown")
            self._validate_warm_pool()
        else:
            if self.warm_pool is not None:
                raise ValueError("external segmentation cannot claim a warm pool")
            if not self.allow_remote_endpoint:
                raise ValueError("external segmentation requires remote endpoint approval")
            if self.service_api_key_file is None:
                raise ValueError("external segmentation requires a service credential file")
            if any(value is not None for value in local_artifacts):
                raise ValueError("external segmentation cannot claim local artifacts")
            if any(value is not None for value in local_execution):
                raise ValueError("external segmentation cannot claim local execution settings")
            if self.allow_tf32:
                raise ValueError("external segmentation cannot select local allow_tf32")
            if self.service is not None:
                raise ValueError("external segmentation cannot claim a managed service runner")
            if self.gpu_lease is not None:
                raise ValueError("external segmentation cannot claim GPU sharing settings")
        return self

    def _validate_warm_pool(self) -> None:
        pool = self.warm_pool
        resources = self.resources
        if pool is None or resources is None:
            return
        # The managed SAM route always runs a child process (``warm_pool_requires_process_worker``):
        # only process exit is accepted as the proof that a worker released its memory.
        assert self.worker_shutdown_seconds is not None
        assert self.worker_kill_seconds is not None
        _validate_worker_warm_pool(
            pool,
            uses_gpu=resources.device == "cuda",
            workers=resources.worker_count,
            worker_cpu_threads=resources.cpu_threads,
            teardown_seconds=self.worker_shutdown_seconds + self.worker_kill_seconds,
            sharing=self.gpu_sharing,
        )


def minimum_worker_frame_bytes(
    *,
    max_image_bytes: int,
    max_request_body_bytes: int,
    max_batch_size: int,
) -> int:
    """Return a conservative frame bound for JSON/base64 worker micro-batches."""

    base64_image_bytes = 4 * ((max_image_bytes + 2) // 3)
    per_request_bytes = (
        base64_image_bytes + max_request_body_bytes + WORKER_BATCH_ENVELOPE_OVERHEAD_BYTES
    )
    return WORKER_BATCH_ENVELOPE_OVERHEAD_BYTES + max_batch_size * per_request_bytes


def minimum_worker_response_bytes(
    *,
    max_queries_per_request: int,
    max_batch_size: int,
) -> int:
    """Reserve compact explicit outcomes for every query in one worker result frame."""

    return WORKER_RESPONSE_ENVELOPE_OVERHEAD_BYTES + max_batch_size * (
        WORKER_RESPONSE_BYTES_PER_REQUEST
        + max_queries_per_request * WORKER_RESPONSE_BYTES_PER_QUERY
    )


# These budgets control request admission and micro-batching. A YAML profile must
# state them explicitly so a source default cannot change deployment cost or capacity.
SAM3_ADMISSION_BATCHING_FIELDS = frozenset(
    {
        "max_image_bytes",
        "max_image_pixels",
        "max_request_body_bytes",
        "max_queue_depth",
        "max_batch_size",
        "max_concurrent_requests",
        "batch_window_milliseconds",
        "request_deadline_seconds",
    }
)


class GeminiSettings(FrozenConfigModel):
    """Which reviewed hosted Gemini models this deployment may call (decision 319(5)).

    A model id is usable only when it is listed here AND reviewed in
    ``GEMINI_REVIEWED_MODELS`` for the requested kind; no USD price table exists, spend is
    bounded by the per-role call ledgers.
    """

    approved_models: tuple[str, ...] = Field(min_length=1)

    @field_validator("approved_models")
    @classmethod
    def require_reviewed_unique_ids(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if len(set(value)) != len(value):
            raise ValueError("gemini.approved_models must not repeat a model id")
        for model_id in value:
            if model_id not in GEMINI_REVIEWED_MODELS:
                raise ValueError(f"gemini.approved_models lists unreviewed model {model_id!r}")
        return value


class GeminiEditorSettings(FrozenConfigModel):
    enabled: StrictBool
    reference_manifest_required: StrictBool
    # Valid iff in ``gemini.approved_models`` AND reviewed as an image model (checked on the
    # runtime settings); the model, not source, decides which output sizes are admitted.
    model: StrictStr
    api_key_file: str
    output_resolution: StrictInt = Field(ge=1)
    thinking_level: Literal["minimal", "high"]
    # Required (decision 314(1), R-254): the image-edit call ceiling is the user's value; the
    # ledger's storage bound (signed 64-bit SQLite integer) is the only upper limit.
    # ``null`` is no limit (decisions 315, 457); the ledger counts every call, and an absent key
    # is refused.
    max_calls_per_run: CallLimit
    max_concurrent_requests: StrictInt = Field(ge=2)
    max_reference_images: StrictInt = Field(ge=0, le=GEMINI_FLASH_LITE_MAX_EXTRA_REFERENCES)
    max_image_bytes: StrictInt = Field(ge=1)
    max_total_image_bytes: StrictInt = Field(ge=1)
    max_output_bytes: StrictInt = Field(ge=1)
    max_output_pixels: StrictInt = Field(ge=1)
    request_timeout_seconds: StrictFloat = Field(gt=0, allow_inf_nan=False)
    # Counted retries after a durably recorded RATE_LIMITED response (decision 319(7)); the
    # profile states 0. Each retry is one more paid dispatch charged to ``max_calls_per_run``;
    # SDK-internal retries stay off (they are not countable before dispatch). Artifact-bound: the
    # SQLite INTEGER storage limit of the ledger count, not a deployment ceiling.
    transport_retries: StrictInt = Field(ge=0, le=GEMINI_CALL_LIMIT_STORAGE_BOUND)
    # Decision 479: whether the SDK client honours HTTP(S)_PROXY, SSL_CERT_FILE and similar. False
    # ignores them and pins the certifi CA bundle; true applies them (a proxy or custom CA can see
    # the traffic). Required, no default; the Google origin pin and the redirect refusal hold for
    # both (configs/README.md, "How to use a proxy").
    trust_env: StrictBool

    @model_validator(mode="before")
    @classmethod
    def require_explicit_profile(cls, value: object) -> object:
        if not isinstance(value, Mapping):
            return value
        missing = set(cls.model_fields).difference(value)
        if missing:
            raise ValueError("Gemini editor profile must declare every setting explicitly")
        return value

    @field_validator("model")
    @classmethod
    def require_reviewed_image_model(cls, value: str) -> str:
        require_reviewed_gemini_model(
            value,
            approved=GEMINI_REVIEWED_MODELS,
            kind=GeminiModelKind.IMAGE,
            what="editor.gemini.model",
        )
        return value

    @model_validator(mode="after")
    def validate_image_budgets(self) -> GeminiEditorSettings:
        if self.max_total_image_bytes < self.max_image_bytes:
            raise ValueError("Gemini total image budget cannot be smaller than one image")
        if not admits(self.transport_retries + 1, self.max_calls_per_run):
            raise ValueError(
                "Gemini editor max_calls_per_run cannot cover one call with its transport_retries"
            )
        return self


class QwenImageRouteSettings(FrozenConfigModel):
    """Qwen-Image-2.1 component bindings and inference choices (every field explicit)."""

    text_encoder_artifact_repository: str | None
    text_encoder_artifact_revision: str | None
    text_encoder_artifact_manifest_path: str | None
    text_encoder_directory: str | None
    vae_artifact_repository: str | None
    vae_artifact_revision: str | None
    vae_artifact_manifest_path: str | None
    vae_directory: str | None
    # Area side length the pipeline resizes every condition image to (its
    # ``output_resolution``); larger values cost more tokens, VRAM and time.
    condition_resolution: StrictInt = Field(ge=256)
    condition_size_policy: Literal["runtime_default", "match_output", "match_condition"]
    # Prefix KV cache of text and condition tokens after the first step. Enabled and
    # disabled runs are distinct but equally valid samples (pinned pipeline docstring).
    use_kv_cache: StrictBool

    @model_validator(mode="after")
    def require_pinned_components(self) -> QwenImageRouteSettings:
        component_values = (
            self.text_encoder_artifact_repository,
            self.text_encoder_artifact_revision,
            self.text_encoder_artifact_manifest_path,
            self.text_encoder_directory,
            self.vae_artifact_repository,
            self.vae_artifact_revision,
            self.vae_artifact_manifest_path,
            self.vae_directory,
        )
        if all(value is None for value in component_values):
            if self.condition_resolution % 32:
                raise ValueError("Qwen condition resolution must be a multiple of 32")
            return self
        if any(value is None for value in component_values):
            raise ValueError("Qwen legacy component binding is incomplete")
        if (
            self.text_encoder_artifact_repository,
            self.text_encoder_artifact_revision,
            self.text_encoder_artifact_manifest_path,
        ) != (
            QWEN21_COMPONENT_REPOSITORY,
            QWEN21_COMPONENT_REVISION,
            QWEN21_TEXT_ENCODER_MANIFEST_PATH,
        ) or (
            self.vae_artifact_repository,
            self.vae_artifact_revision,
            self.vae_artifact_manifest_path,
        ) != (QWEN21_REPOSITORY, QWEN21_REVISION, QWEN21_VAE_MANIFEST_PATH):
            raise ValueError("Qwen-Image-2.1 route requires the approved component manifests")
        if self.condition_resolution % 32:
            raise ValueError("Qwen-Image-2.1 condition resolution must be a multiple of 32")
        return self


_QWEN21_PACKAGE_IDENTITY = (
    QWEN21_PACKAGE_ID,
    "qwen_image",
    "qwen_image_2_1",
    "reference_edit",
    "architecture_components",
    "gguf",
    "transformer-q4-k-m-text-encoder-int8-convrot-vae-f32",
    "diffusers_qwen21_comfy_qwen3vl",
    "implemented",
)
# Managed backends that run through the pinned WeeLLM streamer (artifact-bound).
WEELLM_EDITOR_BACKENDS = frozenset({"flux2_klein_native_mask", "qwen_image_2_1"})
EDITOR_REMOVED_RESOURCE_KEYS: Final[Mapping[str, str]] = MappingProxyType(
    {
        "device": "resources.device",
        "gpu_ids": "resources.gpu_ids",
        "gpu_count": "resources.gpu_ids",
        "max_gpu_workers": "resources.workers_per_gpu",
        "max_cpu_workers": "resources.workers_per_gpu",
        "worker_cpu_threads": "resources.cpu_threads",
        "weellm_vram_budget_gb": (
            "resources.gpu_vram_budget_bytes, which excludes the reserve: "
            "(budget_gb - reserve_gb) * 2**30"
        ),
        "weellm_vram_reserve_gb": "resources.gpu_reserve_bytes (reserve_gb * 2**30)",
        "weellm_ram_budget_gb": "resources.ram_budget_bytes (gb * 2**30)",
        "minimum_host_ram_gb": "removed: resources.ram_budget_bytes is admitted or refused",
        "minimum_device_vram_gb": "removed: budget plus reserve is admitted or refused",
        "maximum_ram_fraction": "removed: a budget is never clamped",
        "maximum_vram_fraction": "removed: a budget is never clamped",
        "resource_residency": "resources.lifecycle.unload",
        "idle_grace_seconds": "resources.lifecycle.idle_timeout_seconds",
        "allow_warm_pool": "resources.lifecycle.unload",
        "gpu_sharing": "resources.share and the gpu_lease block",
    }
)
# SDXL runs in a child process that sets its own allocator fraction (same table as SAM 3).
SDXL_CUDA_CAPABILITIES: Final = ResourceCapabilities(
    caps=frozenset({"allocator_fraction"}),
    shares=frozenset({"exclusive", "time_shared"}),
    unloads=frozenset({"on_drain", "warm"}),
    release_proofs=frozenset({"process_exit"}),
)
# FLUX.2 and Qwen-Image stream weights under the WeeLLM budget (``library_budget``). They are
# heavy and single-use: no ``budgeted`` sharing (Q1) and no streamed warm residency.
WEELLM_CUDA_CAPABILITIES: Final = ResourceCapabilities(
    caps=frozenset({"library_budget"}),
    shares=frozenset({"exclusive", "time_shared"}),
    unloads=frozenset({"on_drain"}),
    release_proofs=frozenset({"process_exit"}),
)
# Versioned Images Edit extension form fields and mask encodings (protocol-bound).
ImagesEditExtensionField = Literal["seed", "strength"]
ImagesEditMaskEncoding = Literal["openai_alpha", "binary", "none"]


class ManagedImagesEditSettings(FrozenConfigModel):
    """The OpenAI Images Edit endpoint served by one managed ``editor-serve`` (R2 WP12-A2).

    ``mask_encoding`` declares how the endpoint reads the ``mask`` part: ``openai_alpha``
    (alpha 0 is editable, alpha 255 is preserved), ``binary`` (white is editable) or
    ``none`` (an instruction-only backend receives no mask). ``extension_fields`` is the
    versioned allowlist of non-OpenAI form fields the endpoint accepts.
    """

    mask_encoding: ImagesEditMaskEncoding
    extension_fields: tuple[ImagesEditExtensionField, ...] = Field(
        max_length=len(get_args(ImagesEditExtensionField))
    )

    @model_validator(mode="before")
    @classmethod
    def require_explicit_profile(cls, value: object) -> object:
        if isinstance(value, Mapping) and set(cls.model_fields).difference(value):
            raise ValueError("served Images Edit settings must declare every setting")
        return value

    @model_validator(mode="after")
    def validate_extension_fields(self) -> ManagedImagesEditSettings:
        if len(set(self.extension_fields)) != len(self.extension_fields):
            raise ValueError("served Images Edit extension fields must be unique")
        return self


class ReferenceGenerationListenerSettings(FrozenConfigModel):
    """The ``reference_generation`` capability of one managed Images Edit listener.

    A request that declares ``canvas=none`` on ``POST /v1/images/edits`` is generation
    conditioned on 1..``max_reference_images`` ordered references and no source (R3
    GEN-WIRE, N078 section 2). ``enabled`` is the only switch; the committed profiles
    keep it ``false``. ``max_reference_images`` is the listener's reference limit for
    every backend (decision 229, R-235): the committed FLUX.2 Klein profiles keep four,
    which is what the BFL Klein guide documents; a larger value is the operator's choice
    and is advertised and reported as configured. ``max_total_pixels`` bounds the summed
    pixels of the whole ordered list (the 8 GB budget; Klein area-caps each image at
    1024 x 1024 and Qwen resizes each to ``condition_resolution``). Per-image pixel and
    byte bounds reuse the listener's ``max_image_pixels`` and ``max_image_bytes``, the
    body bound reuses ``max_request_body_bytes`` and the output bounds reuse
    ``images_generations``. Enabling also needs ``worker_max_frame_bytes`` large enough
    for Base64 reference bytes (checked by ``LocalEditorSettings``), so a profile must
    raise it first.
    """

    enabled: StrictBool
    # The backend card limit is refused at load by ``LocalEditorSettings`` (artifact-bound).
    max_reference_images: StrictInt = Field(ge=1)
    max_total_pixels: StrictInt = Field(ge=1)

    @model_validator(mode="before")
    @classmethod
    def require_explicit_profile(cls, value: object) -> object:
        if isinstance(value, Mapping) and set(cls.model_fields).difference(value):
            raise ValueError("reference generation settings must declare every setting")
        return value


# Keys added by WP12-A2 whose omission keeps the pre-A2 behavior (no served Images Edit
# endpoint), so the ignored local evaluation profiles keep loading. Tracked profiles
# declare them (``tests/unit/test_wp12_a2_profiles.py``). ``concurrency_mode`` is required
# since G9b (decision 315): the listener mode is a deployment choice with no source default.
_LOCAL_EDITOR_OPTIONAL_KEYS = frozenset(
    {
        "safetensors_package",
        "images_edit",
        "images_generations",
        "reference_generation",
        "prompt_contract",
        "prompt_projections",
    }
)


class SafetensorsEditorPackageSettings(FrozenConfigModel):
    """Explicit offline package selection with an immutable reviewed manifest."""

    layout: Literal["complete_diffusers_snapshot", "architecture_components"]
    snapshot_path: str
    transformer_path: str | None
    manifest_path: str
    manifest_sha256: str
    source_key_convention: Literal["diffusers", "bfl_flux2", "comfyui"]

    @model_validator(mode="before")
    @classmethod
    def require_all_fields(cls, value: object) -> object:
        if isinstance(value, Mapping) and set(cls.model_fields).difference(value):
            raise ValueError("safetensors package must declare every setting")
        return value

    @model_validator(mode="after")
    def validate_selection(self) -> SafetensorsEditorPackageSettings:
        for name, directory in (
            ("snapshot_path", "models"),
            ("transformer_path", "models"),
            ("manifest_path", "configs"),
        ):
            value = getattr(self, name)
            if value is None:
                continue
            path = PurePosixPath(value.replace("\\", "/"))
            if (
                not path.parts
                or path.is_absolute()
                or ".." in path.parts
                or path.parts[0] != directory
            ):
                raise ValueError("safetensors package paths must be project-relative")
        if not re.fullmatch(r"[0-9a-f]{64}", self.manifest_sha256):
            raise ValueError("safetensors manifest hash must be lowercase SHA-256")
        snapshot = self.layout == "complete_diffusers_snapshot"
        if snapshot != (self.transformer_path is None):
            raise ValueError("only component layouts select a transformer file")
        if snapshot and self.source_key_convention != "diffusers":
            raise ValueError("snapshot keys must be Diffusers")
        return self


EDIT_EVIDENCE_EXCLUDED_POLICIES: Final[frozenset[str]] = frozenset(
    {"images_generations", "flux_global_edit", "reference_generation"}
)

# Validation context for parsing a recorded ``edit_evidence_projection()`` (protocol-bound).
EDIT_EVIDENCE_PROJECTION_CONTEXT: Final = "edit_evidence_projection"


class LocalEditorSettings(FrozenConfigModel):
    reference_manifest_required: StrictBool

    def edit_evidence_projection(self) -> dict[str, Any]:
        """Bind shared/native Edit settings, excluding independent operation policies."""
        return normalize_listener_evidence_projection(self)

    # Omission retains the existing GGUF route. New layouts have no implicit choices.
    safetensors_package: SafetensorsEditorPackageSettings | None = None
    backend: Literal["flux2_klein_native_mask", "qwen_image_2_1", "sdxl_inpainting"] | None
    # The one model-neutral prompt contract (``prompt_contract``): the per-model token limit and
    # the pinned tokenizer, required exactly when the backend's family has a tokenizer.
    prompt_contract: PromptContract | None = None
    # Projections the listener accepts, each owned by the contract's family (a registry row, see
    # ``prompt_contract``). ``flux_reference_compact_v1`` stays valid here because existing
    # listener evidence binds this list; R3-A1 adds v2, the only FLUX reference projection a
    # correction route can select.
    prompt_projections: tuple[str, ...] = ()
    model_package_id: (
        Literal[
            "flux2-klein-4b-distilled-native-mask-gguf-v1",
            "qwen-image-2.1-weellm-components-v1",
            "flux2-klein-4b-distilled-safetensors-snapshot-v1",
            "flux2-klein-4b-distilled-safetensors-components-v1",
            "qwen-image-2.1-safetensors-snapshot-v1",
            "qwen-image-2.1-safetensors-components-v1",
        ]
        | None
    )
    # Selection identities are separate from the verified package support check below.
    model_family: StrictStr | None = Field(min_length=1, max_length=128)
    model_variant: StrictStr | None = Field(min_length=1, max_length=128)
    model_task: StrictStr | None = Field(min_length=1, max_length=128)
    model_package_layout: Literal["architecture_components", "complete_diffusers_snapshot"] | None
    model_primary_format: StrictStr | None = Field(min_length=1, max_length=128)
    model_quantization_profile: StrictStr | None = Field(min_length=1, max_length=128)
    model_source_key_convention: (
        Literal["bfl_flux2", "diffusers_qwen21_comfy_qwen3vl", "diffusers", "comfyui"] | None
    )
    model_package_support_status: Literal["implemented"] | None
    deployment_mode: Literal["managed_local", "external"]
    external_protocol: Literal["project_editor_v1"] | None
    base_url: str
    allow_remote_endpoint: StrictBool
    service_api_key_file: str | None
    # R2 WP12-A1 QA P1-1: explicit CA trust for this HTTPS binding (null: defaults).
    tls_ca_bundle_file: str | None
    artifact_repository: str | None
    artifact_revision: str | None
    artifact_manifest_path: str | None
    model_snapshot_path: str | None
    transformer_artifact_repository: str | None
    transformer_artifact_revision: str | None
    transformer_artifact_manifest_path: str | None
    transformer_gguf_path: str | None
    text_encoder_artifact_repository: str | None
    text_encoder_artifact_revision: str | None
    text_encoder_artifact_manifest_path: str | None
    text_encoder_gguf_path: str | None
    weellm_revision: str | None
    # Qwen-Image-2.1-only component and inference settings; null for every other backend.
    qwen_image: QwenImageRouteSettings | None
    # Protocol-bound: white mask pixels mark the edit region on the Images Edit wire, so
    # mask polarity is not a profile value.
    dtype: Literal["float32", "float16", "bfloat16"] | None
    allow_tf32: StrictBool
    weights_variant: Literal["fp16", "none"] | None
    artifact_manifest_sha256: str | None
    source_min_side: StrictInt | None = Field(ge=8)
    source_max_side: StrictInt | None = Field(ge=8)
    source_max_pixels: StrictInt | None = Field(ge=64)
    source_size_multiple: StrictInt | None = Field(ge=1)
    reference_max_aspect_error: StrictFloat = Field(gt=0, lt=1)
    inference_steps: StrictInt | None = Field(ge=1)
    guidance_scale: StrictFloat | None = Field(ge=0, allow_inf_nan=False)
    strength: StrictFloat | None = Field(gt=0, lt=1)
    enable_model_cpu_offload: StrictBool | None
    enable_vae_tiling: StrictBool | None
    enable_vae_slicing: StrictBool | None
    weellm_prefetch: StrictBool | None
    # WeeLLM ``cache_to_ram``: hold the full safetensors shards in host RAM. True loads
    # only when ``resources.ram_budget_bytes`` covers those shards on disk; the worker
    # measures them and refuses otherwise (``resources.weellm_ram_cache_fits``, decision 369).
    weellm_cache_to_ram: StrictBool | None
    # B3 (decisions 364, 366): device, GPU ids, workers, CPU threads, the per-worker VRAM
    # budget and reserve, the per-worker RAM budget, share, cap and lifecycle; null on an
    # external listener, ``gpu_lease`` null on the CPU. The VRAM budget is allocator-level and
    # excludes the reserve: SDXL sets it as the child's allocator fraction, FLUX.2 and
    # Qwen-Image hand it to WeeLLM as ``vram_budget_gb`` (bytes / 2**30), and the parent admits
    # a worker only while every GPU has budget plus reserve free. The pre-B3 envelope clamps
    # (``maximum_*_fraction``) and floors (``minimum_*_gb``) are gone: a budget that does not
    # fit is refused, never reduced.
    resources: ResourceSettings | None
    gpu_lease: GpuLeaseSettings | None
    # Deadline of the bounded host-memory and nvidia-smi probe (no source ceiling, 315).
    resource_probe_timeout_seconds: StrictFloat | None = Field(gt=0, allow_inf_nan=False)
    max_image_bytes: StrictInt = Field(ge=1)
    max_image_pixels: StrictInt = Field(ge=1)
    max_request_body_bytes: StrictInt = Field(ge=1)
    reference_evaluation_enabled: StrictBool
    reference_hard_limit: StrictInt = Field(ge=0)
    reference_soft_limit: StrictInt = Field(ge=0)
    reference_overflow_mode: Literal["strict", "warning"]
    max_total_reference_pixels: StrictInt = Field(ge=1)
    # R2 WP12-B2c decision 59: the largest single reference a managed FLUX.2 Klein
    # reference listener admits. A larger one is refused with ``reference_too_large`` and
    # never resized by the provider. Required key with no default; null on every other
    # listener (``validate_deployment_and_limits``).
    max_pixels_per_reference: StrictInt | None = Field(ge=1)
    # Decision 447: whether that listener admits references of different sizes. Required
    # key with no default; a value exactly where ``max_pixels_per_reference`` is set. Under
    # ``per_reference`` the managed adapter installs its pinned-file-bound per-reference
    # preprocessing; under ``one_size`` the listener refuses a differing size.
    reference_size_policy: ReferenceSizePolicy | None = Field()
    max_output_bytes: StrictInt = Field(ge=1)
    max_prompt_characters: StrictInt = Field(ge=1_024)
    # R3-A1: an optional negative prompt sent on every call of a managed SDXL
    # inpainting listener. Null or an empty string sends none, so the pipeline keeps
    # its zero negative embeddings (the earlier behaviour). Any other listener
    # declares null. The worker refuses at load a value over either CLIP tokenizer's
    # token limit. Every local-editor profile declares a value, including explicit null.
    negative_prompt: str | None
    max_negative_prompt_characters: StrictInt = Field(ge=1)
    # At least 2 for a micro-batch listener, exactly 1 for ``capacity_one`` (validator).
    max_queue_depth: StrictInt | None = Field(ge=1)
    max_batch_size: StrictInt | None = Field(ge=1)
    max_concurrent_requests: StrictInt = Field(ge=1)
    batch_window_milliseconds: StrictInt | None = Field(ge=0)
    request_deadline_seconds: StrictFloat = Field(gt=0, allow_inf_nan=False)
    # Spawn-to-ready budget of one transient editor worker for this route. Every
    # profile declares it (``require_explicit_profile``); external routes use null.
    worker_startup_timeout_seconds: StrictFloat | None = Field(gt=0, allow_inf_nan=False)
    # Cadence of the parent's RSS checks while waiting for a worker frame.
    worker_memory_poll_seconds: StrictFloat | None = Field(gt=0, allow_inf_nan=False)
    worker_shutdown_seconds: StrictFloat | None = Field(gt=0, allow_inf_nan=False)
    worker_kill_seconds: StrictFloat | None = Field(gt=0, allow_inf_nan=False)
    worker_max_frame_bytes: StrictInt | None = Field(ge=1, le=UINT32_MAX)
    # R3 POLICY (320): ``resources.lifecycle.unload: warm`` keeps a managed SDXL compute child
    # resident for ``idle_timeout_seconds`` under this approved block. Required key (315);
    # null on an external listener. FLUX and Qwen cores are single-use, so they refuse a warm
    # pool (``validate_editor_warm_pool``).
    warm_pool: WarmPoolSettings | None
    # Every profile declares ``service`` explicitly (``require_explicit_profile``).
    service: ManagedServiceApiSettings | None
    # R2 WP12-A2: the served ``POST /v1/images/edits`` endpoint; null serves none.
    images_generations: GenerationSettings | FluxGenerationSettings | None = Field(
        default=None, exclude_if=lambda v: v is None
    )
    # Explicit on FLUX listeners; absent on older unrelated backend profiles.
    flux_global_edit: FluxGlobalEditSettings | None = Field(
        default=None, exclude_if=lambda v: v is None
    )
    images_edit: ManagedImagesEditSettings | None = None
    # R3 GEN-WIRE: reference-conditioned generation without a canvas on the Images Edit
    # endpoint. Optional key (``_LOCAL_EDITOR_OPTIONAL_KEYS``); absent means unavailable.
    # Outside ``edit_evidence_projection`` so edit evidence bytes do not change.
    reference_generation: ReferenceGenerationListenerSettings | None = Field(
        default=None, exclude_if=lambda v: v is None
    )
    # R2 WP12-B2b decision 56: ``capacity_one`` serves one request at a time with no
    # micro-batching and no concurrency evidence; a concurrent request is refused with
    # 429 ``overloaded``. Required key with no default (G9b, decision 315).
    concurrency_mode: Literal["micro_batch", "capacity_one"]

    @model_validator(mode="before")
    @classmethod
    def require_explicit_profile(cls, value: object, info: ValidationInfo) -> object:
        value = refuse_endpoint_list(value, label="local editor")
        if not isinstance(value, Mapping):
            return value
        # Also refuses a pre-B3 recorded projection: that evidence is stale, never reinterpreted.
        refuse_removed_resource_keys(value, EDITOR_REMOVED_RESOURCE_KEYS, "local editor")
        if info.context == EDIT_EVIDENCE_PROJECTION_CONTEXT:
            # Recorded evidence may still spell the retired per-family keys: read-side upgrade.
            upgraded = upgrade_legacy_prompt_contract_keys(value)
            assert isinstance(upgraded, Mapping)
            value = upgraded
            # A recorded ``edit_evidence_projection()`` carries every setting except the
            # independent operation policies. An absent policy keeps its unset default and
            # is never read from a projection; a present one is validated as usual.
            missing = (
                set(cls.model_fields).difference(value)
                - _LOCAL_EDITOR_OPTIONAL_KEYS
                - EDIT_EVIDENCE_EXCLUDED_POLICIES
            )
            if missing:
                raise ValueError("local editor profile must declare every setting explicitly")
            return value
        refuse_legacy_contract_keys(value, label="local editor")
        missing = set(cls.model_fields).difference(value) - _LOCAL_EDITOR_OPTIONAL_KEYS
        if (
            value.get("backend") != "flux2_klein_native_mask"
            or value.get("deployment_mode") != "managed_local"
        ):
            missing.discard("flux_global_edit")
        elif "images_generations" not in value:
            raise ValueError("FLUX listener must declare images_generations explicitly")
        if missing:
            raise ValueError("local editor profile must declare every setting explicitly")
        return value

    @field_validator(
        "worker_startup_timeout_seconds",
        "request_deadline_seconds",
        "resource_probe_timeout_seconds",
    )
    @classmethod
    def require_finite_editor_deadline(cls, value: float | None) -> float | None:
        if value is not None and not math.isfinite(value):
            raise ValueError("editor deadline must be finite")
        return value

    # Read-only views of ``resources`` under the pre-B3 names, so callers keep one meaning.
    @property
    def device(self) -> Literal["cpu", "cuda"] | None:
        return None if self.resources is None else self.resources.device

    @property
    def gpu_ids(self) -> tuple[int, ...] | None:
        return None if self.resources is None else tuple(self.resources.gpu_ids)

    @property
    def gpu_count(self) -> int | None:
        return None if self.resources is None else len(self.resources.gpu_ids)

    @property
    def max_gpu_workers(self) -> int | None:
        if self.resources is None:
            return None
        return self.resources.worker_count if self.resources.device == "cuda" else 0

    @property
    def max_cpu_workers(self) -> int | None:
        if self.resources is None:
            return None
        return self.resources.worker_count if self.resources.device == "cpu" else 1

    @property
    def worker_cpu_threads(self) -> int | None:
        return None if self.resources is None else self.resources.cpu_threads

    @property
    def resource_residency(self) -> Literal["unload_when_idle", "warm_pool"] | None:
        if self.resources is None:
            return None
        return "warm_pool" if self.resources.lifecycle.unload == "warm" else "unload_when_idle"

    @property
    def idle_grace_seconds(self) -> float | None:
        if self.resources is None:
            return None
        return self.resources.lifecycle.idle_timeout_seconds or 0.0

    @property
    def allow_warm_pool(self) -> bool | None:
        return None if self.resources is None else self.resources.lifecycle.unload == "warm"

    @property
    def gpu_sharing(self) -> GpuSharingSettings | None:
        if self.resources is None:
            return None
        return gpu_sharing_view(self.resources, self.gpu_lease)

    @property
    def vram_budget_bytes(self) -> int | None:
        """One worker's allocator-level VRAM budget (uniform over its GPUs; None on the CPU)."""

        if self.resources is None or not self.resources.gpu_vram_budget_bytes:
            return None
        return next(iter(self.resources.gpu_vram_budget_bytes.values()))

    @field_validator("negative_prompt", mode="before")
    @classmethod
    def empty_negative_prompt_is_none(cls, value: object) -> object:
        return None if value == "" else value

    @field_validator("negative_prompt")
    @classmethod
    def negative_prompt_is_printable(cls, value: str | None) -> str | None:
        if value is not None and (
            not value.strip() or any(unicodedata.category(char) == "Cc" for char in value)
        ):
            raise ValueError("SDXL negative prompt must be non-blank printable text")
        return value

    @property
    def end_to_end_deadline_seconds(self) -> float:
        """Return the caller budget: worker startup plus inference when managed."""

        return self.request_deadline_seconds + (self.worker_startup_timeout_seconds or 0.0)

    @model_validator(mode="after")
    def validate_generation_listener(self, info: ValidationInfo) -> LocalEditorSettings:
        gen = self.images_generations
        global_edit = self.flux_global_edit
        if info.context == EDIT_EVIDENCE_PROJECTION_CONTEXT and gen is None and global_edit is None:
            # The projection records neither policy, so their cross-checks have no subject.
            return self
        managed_flux = (
            self.backend == "flux2_klein_native_mask" and self.deployment_mode == "managed_local"
        )
        if managed_flux and (not isinstance(gen, FluxGenerationSettings) or global_edit is None):
            raise ValueError(
                "managed FLUX requires explicit FLUX generation and global edit objects"
            )
        if not managed_flux and (
            global_edit is not None or isinstance(gen, FluxGenerationSettings)
        ):
            raise ValueError("global Klein route requires a managed FLUX listener")
        if (
            global_edit is not None
            and global_edit.mode != "disabled"
            and global_edit.reference_hard_limit > FLUX2_KLEIN_MAX_REFERENCE_IMAGES
        ):
            # Artifact-bound, as for the native edit route (``validate_deployment_and_limits``): the
            # global projection feeds the same FLUX.2 Klein reference input.
            raise ValueError(
                "flux_global_edit.reference_hard_limit exceeds the FLUX.2 Klein input ceiling"
            )
        if (
            global_edit is not None
            and global_edit.mode != "disabled"
            and (self.deployment_mode != "managed_local" or self.images_edit is None)
        ):
            raise ValueError("global edit requires the managed Images Edit listener")
        if gen is not None and gen.mode != "disabled":
            if self.safetensors_package is not None and self.backend != "flux2_klein_native_mask":
                raise ValueError(
                    "generation package format is unsupported for this managed runtime"
                )
            if (
                self.deployment_mode != "managed_local"
                or self.backend not in WEELLM_EDITOR_BACKENDS
                or self.images_edit is None
            ):
                raise ValueError("generation requires one managed image listener with Edit")
            if gen.encoding is None:
                raise ValueError("managed generation requires explicit encoder settings")
            if gen.precision != self.dtype or gen.max_n > (self.max_batch_size or 0):
                raise ValueError("generation precision or batch envelope differs from shared model")
            assert self.source_max_side is not None and self.source_max_pixels is not None
            if (
                gen.max_side > self.source_max_side
                or gen.max_pixels > self.source_max_pixels
                or gen.min_side < (self.source_min_side or 0)
                or gen.max_prompt_characters > self.max_prompt_characters
            ):
                raise ValueError("generation geometry exceeds shared worker envelope")
            if self.prompt_contract is None or (
                gen.max_prompt_tokens > self.prompt_contract.max_prompt_tokens
            ):
                raise ValueError("generation tokens exceed the listener prompt contract")
            if self.backend == "qwen_image_2_1":
                if (
                    self.qwen_image is None
                    or gen.geometry_divisor() != GEOMETRY_MULTIPLE
                    or gen.guidance_policy() != "true_cfg"
                ):
                    raise ValueError("generation tokens or policy differ from Qwen runtime")
            elif (
                gen.geometry_divisor() != self.source_size_multiple
                or gen.guidance_policy() != "distilled"
                or gen.min_cfg != 1.0
                or gen.max_cfg != 1.0
                or gen.negative_prompt is not None
            ):
                raise ValueError("generation policy differs from distilled Klein runtime")
        return self

    @model_validator(mode="after")
    def validate_reference_generation_listener(self) -> LocalEditorSettings:
        """Refuse an enabled reference-generation listener the runtime cannot honour."""

        block = self.reference_generation
        # Artifact-bound Qwen-Image-2.1 model card (ten, no SOURCE): refused above, never
        # clamped. FLUX stays the operator's count (decision 229, R-235): BFL documents four,
        # the pinned pipeline has no count cap (``reference_generation`` note).
        if (
            block is not None
            and self.backend == "qwen_image_2_1"
            and block.max_reference_images > QWEN21_MAX_CONDITION_IMAGES
        ):
            raise ValueError(
                "reference_generation.max_reference_images exceeds the Qwen card limit"
            )
        if block is None or not block.enabled:
            return self
        gen = self.images_generations
        edit = self.images_edit
        if (
            self.deployment_mode != "managed_local"
            or self.backend not in WEELLM_EDITOR_BACKENDS
            or edit is None
        ):
            raise ValueError("reference generation requires a managed FLUX or Qwen Edit listener")
        if "seed" not in edit.extension_fields:
            raise ValueError("reference generation requires the seed extension field")
        if gen is None or gen.mode == "disabled":
            # The generation policy owns steps, guidance, output formats and size bounds.
            raise ValueError("reference generation requires an enabled generation policy")
        if self.concurrency_mode != "micro_batch":
            raise ValueError("reference generation requires the micro-batch listener")
        if self.backend == "qwen_image_2_1" and (
            self.qwen_image is None or self.qwen_image.condition_size_policy != "runtime_default"
        ):
            raise ValueError("reference generation requires the runtime_default size policy")
        if self.max_batch_size is None or self.worker_max_frame_bytes is None:
            raise ValueError("reference generation requires batch and frame bounds")
        from image_correction.editor_worker_protocol import minimum_reference_request_frame_bytes

        if self.worker_max_frame_bytes < minimum_reference_request_frame_bytes(
            max_request_body_bytes=self.max_request_body_bytes,
            max_batch_size=self.max_batch_size,
        ):
            raise ValueError("editor worker frame cannot contain a reference generation request")
        return self

    def _validate_qwen_image_binding(
        self,
        package_identity: tuple[object, ...],
        local_artifacts: tuple[object, ...],
    ) -> None:
        """Require the exact Qwen-Image-2.1 package and no settings it cannot honour."""

        if (
            package_identity != _QWEN21_PACKAGE_IDENTITY
            or local_artifacts[:3]
            != (QWEN21_REPOSITORY, QWEN21_REVISION, QWEN21_METADATA_MANIFEST_PATH)
            or self.model_snapshot_path is None
            or (
                self.transformer_artifact_repository,
                self.transformer_artifact_revision,
                self.transformer_artifact_manifest_path,
            )
            != (
                QWEN21_COMPONENT_REPOSITORY,
                QWEN21_COMPONENT_REVISION,
                QWEN21_TRANSFORMER_MANIFEST_PATH,
            )
            or self.transformer_gguf_path is None
            or PurePosixPath(self.transformer_gguf_path.replace("\\", "/")).name
            != PurePosixPath(QWEN21_TRANSFORMER_PATH).name
            or any(
                value is not None
                for value in (
                    self.text_encoder_artifact_repository,
                    self.text_encoder_artifact_revision,
                    self.text_encoder_artifact_manifest_path,
                    self.text_encoder_gguf_path,
                )
            )
            or self.weellm_revision != WEELLM_REVISION
            or self.qwen_image is None
            or self.qwen_image.text_encoder_directory is None
        ):
            raise ValueError("Qwen-Image-2.1 editor requires the approved component package")
        # The pinned pipeline has no strength and the adapter sends no negative prompt,
        # so neither a guidance scale nor a strength can be honoured (N033).
        if self.guidance_scale is not None or self.strength is not None:
            raise ValueError("Qwen-Image-2.1 editor has no guidance or strength control")

    def _validate_safetensors_binding(
        self,
        identity: tuple[object, ...],
        artifacts: tuple[object, ...],
        legacy: tuple[object, ...],
    ) -> None:
        package = self.safetensors_package
        assert package is not None
        flux = self.backend == "flux2_klein_native_mask"
        if self.backend not in WEELLM_EDITOR_BACKENDS:
            raise ValueError("safetensors layouts support only Klein 4B and Qwen-Image-2.1")
        prefix = "flux2-klein-4b-distilled" if flux else "qwen-image-2.1"
        suffix = "snapshot" if package.layout == "complete_diffusers_snapshot" else "components"
        expected = (
            f"{prefix}-safetensors-{suffix}-v1",
            "flux2" if flux else "qwen_image",
            "flux2_klein_4b_distilled" if flux else "qwen_image_2_1",
            "native_mask_edit" if flux else "reference_edit",
            package.layout,
            "safetensors",
            "bfloat16",
            package.source_key_convention,
            "implemented",
        )
        if identity != expected or any(value is not None for value in artifacts + legacy[:-1]):
            raise ValueError("safetensors selection cannot claim legacy GGUF artifact bindings")
        if self.weellm_revision != WEELLM_REVISION:
            raise ValueError("editor dependency revision must remain pinned")
        if package.layout == "architecture_components" and package.source_key_convention not in {
            "diffusers",
            "bfl_flux2" if flux else "comfyui",
        }:
            raise ValueError("single-file key convention does not match the selected family")
        if not flux and package.source_key_convention != "diffusers":
            raise ValueError("Qwen ComfyUI provenance is unverified; use official Diffusers files")
        if self.weellm_prefetch or self.weellm_cache_to_ram:
            raise ValueError("materialized Diffusers loading cannot use streaming controls")
        if flux and self.qwen_image is not None:
            raise ValueError("FLUX cannot select Qwen inference settings")
        if not flux and (
            self.qwen_image is None or self.guidance_scale is not None or self.strength is not None
        ):
            raise ValueError(
                "Qwen safetensors requires its inference settings without guidance/strength"
            )
        if not flux:
            assert self.qwen_image is not None
            if any(
                getattr(self.qwen_image, name) is not None
                for name in (
                    "text_encoder_artifact_repository",
                    "text_encoder_artifact_revision",
                    "text_encoder_artifact_manifest_path",
                    "text_encoder_directory",
                    "vae_artifact_repository",
                    "vae_artifact_revision",
                    "vae_artifact_manifest_path",
                    "vae_directory",
                )
            ):
                raise ValueError("Qwen safetensors companions belong to its package manifest")

    def _validate_reference_pixel_cap(self) -> None:
        """Require the per-reference cap exactly on a managed FLUX.2 Klein reference listener.

        Decision 59: that listener refuses a larger reference instead of letting the pinned
        pipeline see it (its own 1 MP resize is a no-op for the adapter's list input, N032),
        so the cap lies in ``[source_size_multiple**2, FLUX_REFERENCE_MAX_PIXELS]`` and
        cannot exceed the aggregate reference budget. Qwen-Image-2.1 resizes every reference
        itself, and every other listener takes no references, so they declare null.
        """

        cap = self.max_pixels_per_reference
        if not (self.reference_evaluation_enabled and self.backend == "flux2_klein_native_mask"):
            if cap is not None or self.reference_size_policy is not None:
                raise ValueError(
                    "max_pixels_per_reference and reference_size_policy apply only to a "
                    "managed FLUX.2 Klein listener with references"
                )
            return
        if cap is None:
            raise ValueError("a FLUX.2 Klein reference listener requires max_pixels_per_reference")
        if self.reference_size_policy is None:
            raise ValueError("a FLUX.2 Klein reference listener requires reference_size_policy")
        if self.source_size_multiple is None:
            raise ValueError("a FLUX.2 Klein reference listener requires source_size_multiple")
        if (
            not self.source_size_multiple**2 <= cap <= FLUX_REFERENCE_MAX_PIXELS
            or cap > self.max_total_reference_pixels
        ):
            raise ValueError("max_pixels_per_reference is outside its supported range")

    def _validate_concurrency_mode(self) -> None:
        """Keep micro-batch listeners at capacity 2+ and bound the capacity-one mode.

        Decision 56: capacity one is admitted only for the managed single-GPU
        Qwen-Image-2.1 Images Edit listener, whose 2048x2048 batch of two does not fit
        the 8 GB profile. It has no queue beyond the admitted request, no batch window
        and no references, and it binds only its base report.
        """

        if self.concurrency_mode == "micro_batch":
            if (
                self.max_concurrent_requests < 2
                or (self.max_batch_size is not None and self.max_batch_size < 2)
                or (self.max_queue_depth is not None and self.max_queue_depth < 2)
            ):
                raise ValueError(
                    "a micro-batch editor needs a queue, batch and concurrency of at least 2"
                )
            return
        if (
            self.deployment_mode != "managed_local"
            or self.backend != "qwen_image_2_1"
            or self.device != "cuda"
            or self.gpu_count != 1
            or self.max_gpu_workers != 1
            or self.max_concurrent_requests != 1
            or self.max_batch_size != 1
            or self.max_queue_depth != 1
            or self.batch_window_milliseconds != 0
            or self.reference_evaluation_enabled
            or self.images_edit is None
        ):
            raise ValueError(
                "a capacity-one editor must be a managed single-GPU Qwen-Image-2.1 Images "
                "Edit listener with capacity, batch and queue 1, no window and no references"
            )

    def _validate_editor_resources(self, resources: ResourceSettings) -> None:
        """Check the managed listener's resource block against its backend (B3, R-254)."""

        cuda = resources.device == "cuda"
        weellm = self.backend in WEELLM_EDITOR_BACKENDS
        if weellm and resources.share == "budgeted":
            # Q1: a heavy model holds the whole GPU while resident; the lease serialises it.
            raise ValueError(
                "FLUX.2 and Qwen-Image are heavy models: share budgeted is refused "
                "(use exclusive or time_shared)"
            )
        if not cuda:
            capabilities = CPU_PROCESS_CAPABILITIES
        elif self.backend == "flux2_klein_native_mask" and resources.lifecycle.unload == "warm":
            capabilities = replace(
                WEELLM_CUDA_CAPABILITIES,
                caps=(
                    frozenset({"allocator_fraction"})
                    if self.safetensors_package is not None
                    else WEELLM_CUDA_CAPABILITIES.caps
                ),
                unloads=frozenset({"warm"}),
            )
        elif weellm:
            capabilities = WEELLM_CUDA_CAPABILITIES
        else:
            capabilities = SDXL_CUDA_CAPABILITIES
        check_capabilities(resources, capabilities)
        budgets = set(resources.gpu_vram_budget_bytes.values())
        if len(budgets) > 1:
            # The envelope and the child config carry one budget for every worker slot.
            raise ValueError("editor gpu_vram_budget_bytes must be equal on every GPU")
        validate_resource_lease(
            resources,
            self.gpu_lease,
            deadline_seconds=self.end_to_end_deadline_seconds,
            label="managed local editor",
        )

    def _validate_editor_warm_pool(self) -> None:
        """Validate the managed listener's residency choice (decision 320)."""

        resources = self.resources
        assert resources is not None
        check_warm_binding(resources, self.warm_pool)
        pool = self.warm_pool
        if pool is None:
            return
        if self.backend == "flux2_klein_native_mask":
            if (
                resources.device != "cuda"
                or resources.worker_count != 1
                or self.images_edit is None
                or self.images_edit.mask_encoding == "none"
                or (
                    self.images_generations is not None
                    and self.images_generations.mode != "disabled"
                )
                or (self.flux_global_edit is not None and self.flux_global_edit.mode != "disabled")
                or (self.reference_generation is not None and self.reference_generation.enabled)
            ):
                raise ValueError(
                    "FLUX warm residency requires one CUDA native-mask "
                    "edit worker with all other operation modes disabled"
                )
        elif self.backend != "sdxl_inpainting":
            raise ValueError(
                "editor warm pool is supported only for SDXL inpainting and the materialized "
                "or streamed FLUX native-mask edit route"
            )
        assert self.worker_shutdown_seconds is not None
        assert self.worker_kill_seconds is not None
        _validate_worker_warm_pool(
            pool,
            uses_gpu=resources.device == "cuda",
            workers=resources.worker_count,
            worker_cpu_threads=resources.cpu_threads,
            teardown_seconds=self.worker_shutdown_seconds + self.worker_kill_seconds,
            sharing=self.gpu_sharing,
        )

    @model_validator(mode="after")
    def validate_tls_ca_bundle(self) -> LocalEditorSettings:
        validate_ca_bundle_setting(
            self.tls_ca_bundle_file, base_url=self.base_url, label="local editor"
        )
        return self

    @model_validator(mode="after")
    def validate_prompt_contract(self) -> LocalEditorSettings:
        family = family_for_backend(self.backend)
        contract = self.prompt_contract
        if (family is not None) != (contract is not None):
            raise ValueError("a tokenizer-bound listener requires its explicit prompt contract")
        if family is None or contract is None:
            if self.prompt_projections:
                raise ValueError("only a listener with a prompt contract has prompt projections")
            return self
        if contract.model_family != family.model_family:
            raise ValueError("the prompt contract belongs to another model family")
        if family.check_listener is not None:
            family.check_listener(contract, self)
        projections = self.prompt_projections
        if not projections or len(set(projections)) != len(projections):
            raise ValueError("listener prompt projections must be explicit and unique")
        for projection in projections:
            if projection_spec(projection).model_family != family.model_family:
                raise ValueError("a listener projection belongs to another model family")
        return self

    @model_validator(mode="after")
    def validate_deployment_and_limits(self) -> LocalEditorSettings:
        from image_correction.qwen_client import validate_base_url

        if self.safetensors_package is not None and (
            self.deployment_mode != "managed_local" or self.backend not in WEELLM_EDITOR_BACKENDS
        ):
            raise ValueError("safetensors package requires a supported managed editor")
        if self.negative_prompt is not None and (
            self.deployment_mode != "managed_local" or self.backend != "sdxl_inpainting"
        ):
            raise ValueError("negative_prompt applies only to a managed SDXL listener")
        if self.negative_prompt is not None and (
            len(self.negative_prompt) > self.max_negative_prompt_characters
        ):
            raise ValueError("negative_prompt exceeds the editor profile character limit")
        validate_base_url(self.base_url, allow_remote_endpoint=self.allow_remote_endpoint)
        if self.max_request_body_bytes < self.max_image_bytes:
            raise ValueError("editor request budget cannot be smaller than one image")
        if self.reference_soft_limit > self.reference_hard_limit:
            raise ValueError("editor reference soft limit exceeds hard limit")
        if self.reference_evaluation_enabled:
            if (
                self.backend not in WEELLM_EDITOR_BACKENDS
                or self.deployment_mode != "managed_local"
                or self.reference_hard_limit == 0
            ):
                raise ValueError(
                    "editor references require a managed FLUX or Qwen-Image route with a hard limit"
                )
            # reference_hard_limit is the operator's honoured bound; the model card caps it.
            if (
                self.backend == "flux2_klein_native_mask"
                and self.reference_hard_limit > FLUX2_KLEIN_MAX_REFERENCE_IMAGES
            ):
                raise ValueError("reference_hard_limit exceeds the FLUX.2 Klein input ceiling")
            if (
                self.backend == "qwen_image_2_1"
                and self.reference_hard_limit > QWEN21_MAX_REFERENCE_IMAGES
            ):
                raise ValueError("reference_hard_limit exceeds the Qwen-Image-2.1 input ceiling")
        elif self.reference_hard_limit or self.reference_soft_limit:
            raise ValueError("reference limits require reference_evaluation_enabled")
        self._validate_reference_pixel_cap()
        if self.max_batch_size is not None and self.max_batch_size > self.max_concurrent_requests:
            raise ValueError("editor batch size cannot exceed concurrency")
        self._validate_concurrency_mode()
        local_artifacts = (
            self.artifact_repository,
            self.artifact_revision,
            self.artifact_manifest_path,
            self.model_snapshot_path,
        )
        flux_artifacts = (
            self.transformer_artifact_repository,
            self.transformer_artifact_revision,
            self.transformer_artifact_manifest_path,
            self.transformer_gguf_path,
            self.text_encoder_artifact_repository,
            self.text_encoder_artifact_revision,
            self.text_encoder_artifact_manifest_path,
            self.text_encoder_gguf_path,
            self.weellm_revision,
        )
        package_identity = (
            self.model_package_id,
            self.model_family,
            self.model_variant,
            self.model_task,
            self.model_package_layout,
            self.model_primary_format,
            self.model_quantization_profile,
            self.model_source_key_convention,
            self.model_package_support_status,
        )
        local_execution = (
            self.resources,
            self.dtype,
            self.source_min_side,
            self.source_max_side,
            self.source_max_pixels,
            self.source_size_multiple,
            self.inference_steps,
            self.enable_model_cpu_offload,
            self.enable_vae_tiling,
            self.enable_vae_slicing,
            self.worker_memory_poll_seconds,
            self.worker_shutdown_seconds,
            self.worker_kill_seconds,
            self.worker_startup_timeout_seconds,
            self.worker_max_frame_bytes,
            self.max_queue_depth,
            self.max_batch_size,
            self.batch_window_milliseconds,
        )
        flux_execution = (self.weellm_prefetch, self.weellm_cache_to_ram)
        resource_execution = (self.resource_probe_timeout_seconds,)
        if self.deployment_mode == "managed_local":
            if self.external_protocol is not None:
                raise ValueError("managed local editor cannot select an external protocol")
            if self.backend is None:
                raise ValueError("managed local editor requires an explicit backend")
            if self.allow_remote_endpoint or self.service_api_key_file is not None:
                raise ValueError("managed local editor cannot use remote credentials")
            if self.service is None:
                raise ValueError("managed local editor requires service runner settings")
            self.service.validate_client_url(self.base_url, label="editor")
            if self.resources is None:
                raise ValueError("managed local editor requires local execution settings")
            self._validate_editor_resources(self.resources)
            assert self.worker_shutdown_seconds is not None
            assert self.worker_kill_seconds is not None
            if self.service.graceful_shutdown_seconds < (
                self.worker_shutdown_seconds + self.worker_kill_seconds
            ):
                raise ValueError("editor server shutdown cannot cover worker teardown")
            self._validate_editor_warm_pool()
            if self.service.capability_evidence_path is None:
                raise ValueError("managed local editor requires capability evidence")
            if self.images_edit is not None:
                # Qwen-Image-2.1 is instruction-only (no mask, no strength); SDXL and FLUX
                # are native-mask inpainters and require a mask part.
                instruction_only = self.backend == "qwen_image_2_1"
                if (self.images_edit.mask_encoding == "none") != instruction_only:
                    raise ValueError("served Images Edit mask encoding does not fit the backend")
                if instruction_only and "strength" in self.images_edit.extension_fields:
                    raise ValueError("Qwen-Image-2.1 cannot serve a strength extension field")
            if self.backend != "qwen_image_2_1" and self.qwen_image is not None:
                raise ValueError("Qwen-Image settings belong only to a Qwen-Image-2.1 editor")
            if self.backend != "qwen_image_2_1" and (
                self.guidance_scale is None or self.strength is None
            ):
                raise ValueError("managed local editor requires guidance and strength settings")
            if self.backend != "sdxl_inpainting" and (
                self.weights_variant is not None or self.artifact_manifest_sha256 is not None
            ):
                raise ValueError("SDXL variant and manifest digest belong only to SDXL")
            if self.backend == "sdxl_inpainting":
                if (
                    local_artifacts[:2] != (SDXL_INPAINT_REPOSITORY, SDXL_INPAINT_REVISION)
                    or self.artifact_manifest_path is None
                    or self.weights_variant is None
                    or self.artifact_manifest_sha256 is None
                    or not re.fullmatch(r"[0-9a-f]{64}", self.artifact_manifest_sha256)
                    or self.model_snapshot_path is None
                    or any(value is not None for value in flux_artifacts)
                    or any(value is not None for value in package_identity)
                ):
                    raise ValueError("SDXL editor requires only its approved snapshot")
                if any(value is not None for value in flux_execution):
                    raise ValueError("SDXL editor cannot claim WeeLLM execution settings")
            elif self.safetensors_package is not None:
                self._validate_safetensors_binding(
                    package_identity, local_artifacts, flux_artifacts
                )
            elif self.backend == "qwen_image_2_1":
                self._validate_qwen_image_binding(package_identity, local_artifacts)
            elif (
                package_identity
                != (
                    "flux2-klein-4b-distilled-native-mask-gguf-v1",
                    "flux2",
                    "flux2_klein_4b_distilled",
                    "native_mask_edit",
                    "architecture_components",
                    "gguf",
                    "transformer-q4-k-m-text-encoder-q5-k-m",
                    "bfl_flux2",
                    "implemented",
                )
                or local_artifacts[:3]
                != (
                    FLUX2_KLEIN_REPOSITORY,
                    FLUX2_KLEIN_REVISION,
                    FLUX2_KLEIN_COMPONENT_MANIFEST_PATH,
                )
                or self.model_snapshot_path is None
                or flux_artifacts[:3]
                != (
                    FLUX2_KLEIN_TRANSFORMER_REPOSITORY,
                    FLUX2_KLEIN_TRANSFORMER_REVISION,
                    FLUX2_KLEIN_TRANSFORMER_MANIFEST_PATH,
                )
                or self.transformer_gguf_path is None
                or flux_artifacts[4:7]
                != (
                    FLUX2_KLEIN_TEXT_ENCODER_REPOSITORY,
                    FLUX2_KLEIN_TEXT_ENCODER_REVISION,
                    FLUX2_KLEIN_TEXT_ENCODER_MANIFEST_PATH,
                )
                or self.text_encoder_gguf_path is None
                or self.weellm_revision != WEELLM_REVISION
            ):
                raise ValueError(
                    "FLUX editor requires the approved GGUF artifact bundle; "
                    "selected package or variant is unsupported by the managed loader"
                )
            if self.backend in WEELLM_EDITOR_BACKENDS and any(
                value is None for value in flux_execution
            ):
                raise ValueError("WeeLLM editor requires WeeLLM execution settings")
            if self.backend == "flux2_klein_native_mask" and self.safetensors_package is None:
                assert self.transformer_gguf_path is not None
                assert self.text_encoder_gguf_path is not None
                if (
                    PurePosixPath(self.transformer_gguf_path.replace("\\", "/")).name
                    != PurePosixPath(FLUX2_KLEIN_TRANSFORMER_PATH).name
                    or PurePosixPath(self.text_encoder_gguf_path.replace("\\", "/")).name
                    != PurePosixPath(FLUX2_KLEIN_TEXT_ENCODER_PATH).name
                ):
                    raise ValueError("FLUX editor paths must identify the pinned GGUF filenames")
            assert self.source_max_pixels is not None
            if self.backend in WEELLM_EDITOR_BACKENDS and self.enable_model_cpu_offload:
                # R2 WP12-A2 decision 34 (PM decision pending user review): the pinned
                # WeeLLM 0.1.0 builds every FLUX.2 and Qwen-Image component as a streamer
                # with meta-parameter placeholders and already streams weights from RAM
                # into VRAM under the WeeLLM budgets. Diffusers 0.41.0.dev0 model offload
                # would move the whole pipeline to CPU and re-hook each component, and
                # sequential offload needs materialised weights; neither is supported by
                # the pinned stack, so the setting is refused rather than ignored (N039).
                raise ValueError(
                    "FLUX.2 and Qwen-Image editors cannot enable Diffusers model CPU offload "
                    "on WeeLLM-streamed components; bound memory with "
                    "resources.gpu_vram_budget_bytes and resources.ram_budget_bytes"
                )
            flux_regular_float32 = self.dtype == "float32" and (
                (self.images_generations is not None and self.images_generations.mode != "disabled")
                or (self.flux_global_edit is not None and self.flux_global_edit.mode != "disabled")
            )
            if self.backend == "flux2_klein_native_mask" and (
                (self.device != "cuda" and not (self.device == "cpu" and flux_regular_float32))
                or self.dtype not in {"bfloat16", "float32"}
                or (self.device == "cuda" and self.gpu_count == 0)
                or self.source_size_multiple != 16
            ):
                raise ValueError(
                    "FLUX compute dtype requires CUDA and bfloat16 or float32; "
                    "float16 is not source-qualified; geometry/offload must match its profile"
                )
            if self.backend == "qwen_image_2_1" and (
                self.device != "cuda"
                or self.dtype not in {"bfloat16", "float32"}
                or self.gpu_count == 0
                or self.source_size_multiple != 32
            ):
                raise ValueError(
                    "Qwen-Image-2.1 compute dtype requires CUDA and bfloat16 or float32; "
                    "float16 is not source-qualified; geometry/offload must match its profile"
                )
            if any(value is None for value in local_execution):
                raise ValueError("managed local editor requires local execution settings")
            if any(value is None for value in resource_execution):
                raise ValueError("managed local editor requires resource-envelope settings")
            assert self.max_batch_size is not None
            assert self.source_min_side is not None
            assert self.source_max_side is not None
            assert self.source_max_pixels is not None
            assert self.source_size_multiple is not None
            smallest_valid_side = (
                (self.source_min_side + self.source_size_multiple - 1)
                // self.source_size_multiple
                * self.source_size_multiple
            )
            if (
                self.source_min_side > self.source_max_side
                or smallest_valid_side > self.source_max_side
                or self.source_max_pixels < smallest_valid_side**2
                or self.source_max_pixels > self.max_image_pixels
            ):
                raise ValueError("editor source-canvas bounds are contradictory")
            assert self.worker_max_frame_bytes is not None
            from image_correction.editor_worker_protocol import (
                minimum_reference_request_frame_bytes,
                minimum_result_frame_bytes,
            )

            if self.worker_max_frame_bytes < minimum_result_frame_bytes(
                max_output_bytes=self.max_output_bytes,
                max_batch_size=self.max_batch_size,
            ):
                raise ValueError("editor worker frame cannot contain a maximum result batch")
            if self.reference_evaluation_enabled and (
                self.worker_max_frame_bytes
                < minimum_reference_request_frame_bytes(
                    max_request_body_bytes=self.max_request_body_bytes,
                    max_batch_size=self.max_batch_size,
                )
            ):
                raise ValueError("editor worker frame cannot contain a reference input batch")
            resources = self.resources
            if resources.device == "cuda" and resources.workers_per_gpu != 1:
                raise ValueError("CUDA editor requires one worker for every selected GPU")
            if resources.device == "cuda" and resources.worker_count > self.max_concurrent_requests:
                raise ValueError("editor concurrency must admit every selected GPU worker")
            if resources.device == "cpu" and (
                self.dtype != "float32" or self.enable_model_cpu_offload
            ):
                raise ValueError("CPU editor cannot allocate GPU resources")
        else:
            if not self.allow_remote_endpoint or self.service_api_key_file is None:
                raise ValueError("external editor requires HTTPS approval and credential")
            if self.external_protocol != "project_editor_v1":
                raise ValueError("external editor must declare the project editor protocol")
            if self.service is not None:
                raise ValueError("external editor cannot claim a managed service runner")
            if self.images_edit is not None:
                raise ValueError("an external editor binding serves no Images Edit endpoint")
            if self.backend is not None:
                raise ValueError("external editor backend identity comes from capabilities")
            if any(
                value is not None
                for value in (
                    *local_artifacts,
                    *flux_artifacts,
                    *package_identity,
                    *local_execution,
                    self.warm_pool,
                    *flux_execution,
                    *resource_execution,
                    self.guidance_scale,
                    self.strength,
                    self.qwen_image,
                    self.safetensors_package,
                    self.gpu_lease,
                )
            ):
                raise ValueError("external editor cannot claim local artifacts or execution")
            if (
                self.allow_tf32
                or self.weights_variant is not None
                or self.artifact_manifest_sha256 is not None
            ):
                raise ValueError("external editor cannot select local precision policy")
        for revision in (
            self.artifact_revision,
            self.transformer_artifact_revision,
            self.text_encoder_artifact_revision,
            self.weellm_revision,
        ):
            if revision is not None and not re.fullmatch(r"[0-9a-f]{40}", revision):
                raise ValueError("editor artifact revision must be immutable")
        return self


def normalize_listener_evidence_projection(
    listener: LocalEditorSettings | Mapping[str, Any],
) -> dict[str, Any]:
    """Project listener settings for Edit evidence, without the independent operation policies."""

    if isinstance(listener, LocalEditorSettings):
        return listener.model_dump(mode="json", exclude=set(EDIT_EVIDENCE_EXCLUDED_POLICIES))
    if isinstance(listener, Mapping):
        return {
            key: value
            for key, value in listener.items()
            if key not in EDIT_EVIDENCE_EXCLUDED_POLICIES
        }
    raise ValueError(f"expected LocalEditorSettings or Mapping, got {type(listener).__name__}")


# Per-request Images Edit extension fields the adapter knows how to send (protocol-bound).
# A route enables a subset explicitly, and only when its capability evidence proves it.
OPENAI_IMAGES_EXTENSION_FIELDS = frozenset({"seed", "strength"})
OpenAIImagesDataBoundary = Literal["self_hosted", "third_party"]
EditorRouteDataBoundary = Literal["project_operated", "self_hosted", "third_party"]
# Explicit served-model variant identity. It is declared by the operator, bound in
# capability evidence and never inferred from ``model`` (the server's served name).
# ``operator-declared`` names a third-party model the project does not catalogue.
# ``sdxl-inpaint-0.1`` is the project's managed SDXL editor served over Images Edit.
OpenAIImagesModelVariant = Literal[
    "flux2-klein-4b", "flux2-klein-9b", "qwen-image-2.1", "sdxl-inpaint-0.1", "operator-declared"
]
# How the correction client turns a reviewed request into the Images Edit ``prompt``
# (R2 WP12-A2): the compiled V06 instruction, or the deterministic short projection an
# SDXL CLIP encoder can read without truncation (``local_editor.sdxl_native_prompt``).
# R2 WP12-B2b decision 54 adds the compact FLUX reference projection
# (``flux_reference_prompt``), which a FLUX.2 Klein reference route must use. R3-A1
# replaces it with the position-indexed ``flux_reference_compact_v2`` and adds
# ``qwen_image_indexed_v1``. The ids are a registry (``prompt_contract.projection_spec``):
# each names its owning family and whether references are required, forbidden or optional.
# Keys whose omission keeps the earlier behaviour, so the ignored local evaluation
# profiles keep loading: ``reference_tag_style`` (R3-A1) stays null. Tracked profiles declare
# them; a Qwen route must declare it. ``prompt_projection`` is required on every binding
# since G9a (decision 315). ``reference_max_pixels`` (WP12-B2b) is required on every binding
# since WP12-B2c (QA P3-3): a value on a FLUX.2 Klein reference route, null elsewhere.
_OPENAI_IMAGES_OPTIONAL_KEYS = frozenset(
    {
        "prompt_contract",
        "reference_tag_style",
    }
)
# Protocol-bound ``runtime_id`` of the project's own served ``editor-serve`` endpoint; a
# binding to a managed listener must name it. The token guard does not key on this label
# (R2 WP12-B2d, QA P3-2): ``managed_flux_listener_serves`` decides it by model identity.
PROJECT_EDITOR_RUNTIME_ID = "editor-serve"
# Protocol-bound backend of the managed FLUX.2 Klein listener, which counts prompt tokens
# itself and refuses ``prompt_too_long`` (decision 64).
MANAGED_FLUX_LISTENER_BACKEND = "flux2_klein_native_mask"
# Artifact-bound (never a deployment choice) upper bound of a FLUX.2 Klein route's reference
# cap (decision 55): the profile's ``reference_max_pixels`` may be lower and is refused above
# this value, because the model was built for no larger reference. It is the reference
# area the pinned ``Flux2KleinInpaintPipeline`` targets (1024 x 1024 pixels,
# ``pipeline_flux2_klein_inpaint.py``). That pipeline's own resize is a no-op for the
# managed adapter's list of references (``VaeImageProcessor.resize`` returns a list
# unchanged, as for the source in N032), so on the managed route this correction-side
# cap is what bounds the reference geometry the model sees (R2 WP12-B2b live finding).
FLUX_REFERENCE_MAX_PIXELS = 1_048_576
# Protocol-bound wire/profile values of a FLUX.2 Klein route's reference size policy
# (decision 447). ``one_size`` refuses a reference set whose sent sizes differ from the
# first one's (the pinned inpaint pipeline would centre-crop and black-pad the rest);
# ``per_reference`` lets every reference keep its own size (the regular pipeline does so
# natively; the managed inpaint adapter installs a pinned-file-bound hook). The choice is
# an operator's per-route profile value: it is a required key, never defaulted.
ReferenceSizePolicy = Literal["one_size", "per_reference"]
# Protocol-bound SDK credential for an unauthenticated loopback Images Edit binding: the
# OpenAI SDK needs a non-empty key, and such a listener checks none (it is not a secret).
OPENAI_IMAGES_LOOPBACK_PLACEHOLDER_KEY = "loopback-no-service-key"
# Protocol-bound allowance for multipart framing and the short Images Edit text fields
# when a client binding's byte budget is checked against a managed listener's body bound.
_IMAGES_EDIT_MULTIPART_ALLOWANCE = 65_536
# Variants whose weights carry a restrictive license; each needs the operator's
# explicit acknowledgement of exactly that license (see docs/note/N030 addendum).
OPENAI_IMAGES_RESTRICTED_LICENSES = MappingProxyType(
    {"flux2-klein-9b": "flux-non-commercial-license"}
)
# Safety invariant confirmed by the user (2026-09-25): an Images Edit route whose data
# boundary is listed here is evaluation-only, like Gemini. Configuration, the candidate
# coordinator and the route executor all enforce it; it is not an operator setting.
EVALUATION_ONLY_IMAGES_DATA_BOUNDARIES: frozenset[str] = frozenset({"third_party"})


_DEFAULT_URL_PORTS = MappingProxyType({"http": 80, "https": 443})


def canonical_ip_host(address: ipaddress.IPv4Address | ipaddress.IPv6Address) -> str:
    """Return the unbracketed URL host spelling of an IP literal, identical on every interpreter.

    CPython 3.12.11 (gh-87799) renders an IPv4-mapped IPv6 address in dotted form through
    ``str`` and ``compressed``; earlier releases render hex. The canonical spelling is
    therefore built here from the integer: lowercase hex groups without leading zeros, the
    longest run of two or more zero groups compressed (the first run on a tie, RFC 5952).
    """

    if isinstance(address, ipaddress.IPv4Address):
        return str(address)
    groups = [(int(address) >> shift) & 0xFFFF for shift in range(112, -16, -16)]
    best_start = best_length = 0
    index = 0
    while index < len(groups):
        if groups[index] != 0:
            index += 1
            continue
        end = index
        while end < len(groups) and groups[end] == 0:
            end += 1
        if end - index > best_length:
            best_start, best_length = index, end - index
        index = end
    parts = [f"{group:x}" for group in groups]
    if best_length >= 2:
        head = ":".join(parts[:best_start])
        tail = ":".join(parts[best_start + best_length :])
        text = f"{head}::{tail}"
    else:
        text = ":".join(parts)
    return f"{text}%{address.scope_id}" if address.scope_id else text


def canonical_service_endpoint(base_url: str) -> tuple[str | None, int, str]:
    """Return the ``(host, port, path)`` identity of the server a base URL reaches.

    Spelling must not change the answer: scheme and host case, a trailing dot, an omitted
    default port, a trailing slash and every loopback alias (``localhost``, ``127.0.0.0/8``,
    ``::1``, an IPv4-mapped ``::ffff:127.0.0.1``) name one server with a null host identity.
    The scheme is dropped because one host and port speaks one scheme.
    """

    parts = urlsplit(base_url)
    scheme = parts.scheme.casefold()
    host = (parts.hostname or "").rstrip(".").casefold()
    port = parts.port if parts.port is not None else _DEFAULT_URL_PORTS.get(scheme)
    if not host or port is None:
        raise ValueError("base_url needs a host and a known port")
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        address = None
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped is not None:
        address = address.ipv4_mapped
    if host == "localhost" or (address is not None and address.is_loopback):
        return None, port, parts.path.rstrip("/")
    if address is not None:
        host = canonical_ip_host(address)
    return host, port, parts.path.rstrip("/")


def served_model_key(model: str) -> str:
    """Compare served model names across the generator and editor schemas.

    A generator names ``Qwen/Qwen-Image-2.1`` where an editor names ``qwen-image-2.1``; the
    provider and runtime labels use different vocabularies in the two schemas, so only the
    model name is comparable across them.
    """

    return model.casefold().rsplit("/", 1)[-1]


class OpenAIImagesEditorSettings(FrozenConfigModel):
    """Evidence-bound external OpenAI Images Edit service settings."""

    reference_manifest_required: StrictBool
    protocol: Literal["openai_images_edit"]
    protocol_revision: Literal["openai-3.13.0"]
    endpoint_route: Literal["/images/edits"]
    base_url: str
    # True for any non-loopback endpoint (HTTPS). False is valid only for a loopback
    # endpoint, such as a managed ``editor-serve`` on the same host (R2 WP12-A2).
    allow_remote_endpoint: StrictBool
    # Null only for a loopback binding whose listener checks no key; the SDK then sends
    # the protocol-bound ``OPENAI_IMAGES_LOOPBACK_PLACEHOLDER_KEY``.
    service_api_key_file: str | None
    # R2 WP12-A1 QA P1-1: explicit CA trust for this HTTPS binding (null: defaults).
    tls_ca_bundle_file: str | None
    # Who operates the endpoint. Only the operator knows this; an address does not prove it.
    data_boundary: OpenAIImagesDataBoundary
    model: str
    model_variant: OpenAIImagesModelVariant
    # Required for a restrictively licensed variant, and null otherwise. The accepted value is
    # the variant's catalogued license (artifact-bound, OPENAI_IMAGES_RESTRICTED_LICENSES),
    # checked exactly (unstripped) by validate_endpoint_and_bounds, not a source pin.
    model_license_acknowledgement: (
        Annotated[StrictStr, StringConstraints(strip_whitespace=False)] | None
    )
    provider_id: str
    runtime_id: str
    runtime_revision: str
    mask_encoding: ImagesEditMaskEncoding
    extension_fields: tuple[ImagesEditExtensionField, ...] = Field(
        max_length=len(get_args(ImagesEditExtensionField))
    )
    # Required (G9a, decision 315); the SDXL variant requires sdxl_clip_v1.
    prompt_projection: str
    # Required exactly on a route whose model family has a tokenizer (``prompt_contract``).
    prompt_contract: PromptContract | None = None

    # R3-A1: how a Qwen-Image-2.1 prompt names its input images: ``qwen_angle``
    # (``<image1>`` is the canvas, ``<imageN>`` each reference) or ``picture_n``
    # ("Picture N"). Required and explicit on a Qwen route, null on every other route.
    # Bound in v7 capability evidence; the live A5 A/B decides the profile default.
    reference_tag_style: Literal["qwen_angle", "picture_n"] | None = None
    # Source width and height must both be multiples of this value; a violating source
    # is refused before transport and never resized.
    source_size_multiple: StrictInt = Field(ge=1)
    # ``live_endpoint`` declares that the bound evidence is a live production
    # qualification of this exact endpoint; it must agree with that evidence.
    production_qualification: Literal["none", "live_endpoint"]
    output_format: Literal["png", "jpeg", "webp"]
    fixed_output_width: StrictInt | None
    fixed_output_height: StrictInt | None
    max_reference_images: StrictInt = Field(ge=0)
    # R2 WP12-B2b decision 55: the pixel cap the correction pipeline applies to every
    # reference before transport (aspect kept, size multiple kept, never upscaled).
    # Required key with no default (WP12-B2c, QA P3-3): a FLUX.2 Klein route that sends
    # references sets it, and every other route declares null.
    reference_max_pixels: StrictInt | None
    # Decision 447: whether the references this route sends may differ in size. Required
    # key with no default: a value exactly where ``reference_max_pixels`` is set, else null.
    reference_size_policy: ReferenceSizePolicy | None
    # Decision 349 (batch E1b), the same value as ``generation_pipeline.reference_send``'s: the
    # long side in pixels a reference is brought down to before transport (ratio kept, never
    # enlarged), and on to ``reference_max_pixels`` when it still exceeds that. Absent (null) the
    # job is refused for a reference above ``reference_max_pixels``
    # (``reference_too_large_for_hardware``) instead of shrinking it on its own. Valid only where
    # ``reference_max_pixels`` is set; an explicit null is required and retained in dumps.
    reference_long_side: StrictInt | None = Field(ge=1)
    # Required on each binding; used when a reference cap is active.
    reference_max_aspect_error: StrictFloat = Field(gt=0, lt=1)
    # R2 WP12-B2c decision 63: the largest raw reference the correction pipeline admits and
    # decodes before downscaling it to ``reference_max_pixels``; a larger one is refused
    # before any decode. Required key: set exactly where ``reference_max_pixels`` is.
    max_raw_reference_pixels: StrictInt | None
    # R2 WP12-B2c decision 64: the project-local directory holding the approved FLUX.2
    # Klein tokenizer files (``flux_prompt_tokens``), which counts every prompt before it
    # is sent to a FLUX.2 Klein runtime. Required key: set exactly on a FLUX.2 Klein
    # binding that does not target this profile's managed FLUX.2 Klein listener, whatever
    # its ``runtime_id`` (WP12-B2d, ``EditorSettings.validate_managed_images_edit_bindings``).
    prompt_tokenizer_path: str | None
    # 1 only for a capacity-one endpoint (decision 56), whose evidence must say so.
    max_concurrent_requests: StrictInt = Field(ge=1)
    request_timeout_seconds: StrictFloat = Field(gt=0, allow_inf_nan=False)
    max_input_image_bytes: StrictInt = Field(ge=1)
    max_total_input_bytes: StrictInt = Field(ge=1)
    max_input_pixels: StrictInt = Field(ge=1)
    max_response_bytes: StrictInt = Field(ge=1)
    max_candidate_bytes: StrictInt = Field(ge=1)
    max_output_pixels: StrictInt = Field(ge=1)
    max_prompt_characters: StrictInt = Field(ge=1)
    # Decision 369 (Q3): the OpenAI SDK's ``max_retries`` for each Images Edit call (openai
    # 3.13.0 also retries a timeout, so a slow edit may run again on the service). Committed
    # profiles state 0 (no retry); a third-party binding is refused above 0 (safety-bound).
    transport_retries: StrictInt = Field(ge=0)
    backend_extension_policy: Literal["forbid"]
    capability_evidence_path: str
    capability_evidence_sha256: str

    @model_validator(mode="before")
    @classmethod
    def require_explicit_profile(cls, value: object) -> object:
        value = refuse_endpoint_list(value, label="OpenAI Images Edit")
        if not isinstance(value, Mapping):
            return value
        refuse_legacy_contract_keys(value, label="OpenAI Images Edit")
        family = family_for_variant(value.get("model_variant"))
        if (
            family is not None
            and family.reference_tags
            and not {
                "prompt_contract",
                "prompt_tokenizer_path",
                "prompt_projection",
                "reference_tag_style",
            }.issubset(value)
        ):
            # R3-A1: omission would silently pick the prompt or its image tag convention.
            raise ValueError(
                f"{family.model_family} Images Edit route must declare its prompt contract, "
                "tokenizer path, prompt projection and reference tag style"
            )
        references = value.get("max_reference_images")
        if (
            value.get("model_variant") in FLUX_IMAGES_MODEL_VARIANTS
            and type(references) is int
            and references >= 1
            and not {
                "prompt_projection",
                "reference_max_pixels",
                "reference_size_policy",
            }.issubset(value)
        ):
            # Omission would silently change the prompt or the sent reference size.
            raise ValueError(
                "a FLUX.2 Klein reference route must declare prompt_projection, "
                "reference_max_pixels and reference_size_policy explicitly"
            )
        missing = set(cls.model_fields).difference(value) - _OPENAI_IMAGES_OPTIONAL_KEYS
        if missing:
            raise ValueError("OpenAI Images Edit profile must declare every setting explicitly")
        return value

    @model_serializer(mode="wrap")
    def omit_unset_reference_tag_style(self, handler: SerializerFunctionWrapHandler) -> Any:
        # An unset optional key leaves the dump, and so the runtime settings hash of
        # every profile without a Qwen route, unchanged by R3-A1.
        data = handler(self)
        if isinstance(data, dict) and data.get("reference_tag_style", "") is None:
            del data["reference_tag_style"]
        return data

    @field_validator("model", mode="before")
    @classmethod
    def reject_unsafe_raw_model_identity(cls, value: object) -> object:
        if isinstance(value, str):
            try:
                validate_openai_model_identifier(value, max_length=128)
            except ValueError:
                raise ValueError(
                    "OpenAI Images Edit model must match the editor model identity"
                ) from None
        return value

    @field_validator("capability_evidence_sha256")
    @classmethod
    def validate_evidence_digest(cls, value: str) -> str:
        if not re.fullmatch(r"[0-9a-f]{64}", value):
            raise ValueError("capability evidence SHA-256 must be lowercase hexadecimal")
        return value

    @model_validator(mode="after")
    def validate_tls_ca_bundle(self) -> OpenAIImagesEditorSettings:
        validate_ca_bundle_setting(
            self.tls_ca_bundle_file, base_url=self.base_url, label="OpenAI Images Edit"
        )
        return self

    @model_validator(mode="after")
    def validate_endpoint_and_bounds(self) -> OpenAIImagesEditorSettings:
        from image_correction.qwen_client import validate_base_url

        validate_base_url(self.base_url, allow_remote_endpoint=self.allow_remote_endpoint)
        if self.service_api_key_file is None and self.allow_remote_endpoint:
            raise ValueError("a remote OpenAI Images Edit binding requires a service key file")
        if (self.model_variant == "sdxl-inpaint-0.1") != (self.prompt_projection == "sdxl_clip_v1"):
            # SDXL reads 77 CLIP tokens; the V06 instruction would be refused as too long,
            # and the short projection is meaningless for an instruction-tuned editor.
            raise ValueError("Images Edit prompt projection does not fit the model variant")
        flux_reference_route = (
            self.model_variant in FLUX_IMAGES_MODEL_VARIANTS and self.max_reference_images >= 1
        )
        family = validate_route_prompt_binding(
            model_variant=self.model_variant,
            model=self.model,
            provider_id=self.provider_id,
            runtime_id=self.runtime_id,
            runtime_revision=self.runtime_revision,
            source_size_multiple=self.source_size_multiple,
            max_reference_images=self.max_reference_images,
            prompt_contract=self.prompt_contract,
            prompt_projection=self.prompt_projection,
            reference_tag_style=self.reference_tag_style,
        )
        if flux_reference_route and self.reference_max_pixels is None:
            # Decisions 55 and 59: an uncapped reference could exceed what a FLUX.2 Klein
            # runtime admits (the managed listener refuses it), so the cap is never absent.
            raise ValueError("a FLUX.2 Klein reference route requires a reference_max_pixels cap")
        if self.reference_max_pixels is not None:
            if self.model_variant == "qwen-image-2.1":
                raise ValueError(
                    "reference_max_pixels is unsupported for qwen-image-2.1: its pipeline "
                    "resizes every reference to the output area"
                )
            if not flux_reference_route:
                raise ValueError(
                    "reference_max_pixels applies only to a FLUX.2 Klein route that sends "
                    "references"
                )
            if not (
                self.source_size_multiple**2
                <= self.reference_max_pixels
                <= min(FLUX_REFERENCE_MAX_PIXELS, self.max_input_pixels)
            ):
                # A sent reference must also pass the adapter's input pixel bound.
                raise ValueError("reference_max_pixels is outside its supported range")
        if (self.reference_size_policy is None) != (self.reference_max_pixels is None):
            raise ValueError(
                "reference_size_policy is required by, and only valid with, reference_max_pixels"
            )
        if self.reference_long_side is not None and (
            self.reference_max_pixels is None
            or self.reference_long_side < self.source_size_multiple
        ):
            raise ValueError(
                "reference_long_side is valid only with reference_max_pixels and not below "
                "source_size_multiple"
            )
        if (self.max_raw_reference_pixels is None) != (self.reference_max_pixels is None):
            raise ValueError(
                "max_raw_reference_pixels is required by, and only valid with, reference_max_pixels"
            )
        if self.max_raw_reference_pixels is not None and not (
            self.reference_max_pixels is not None
            and self.reference_max_pixels <= self.max_raw_reference_pixels
        ):
            raise ValueError("max_raw_reference_pixels is outside its supported range")
        if (self.prompt_tokenizer_path is not None) != (family is not None):
            raise ValueError(
                "a tokenizer-bound Images Edit route requires a project-local prompt tokenizer"
            )
        if not re.fullmatch(r"[a-z0-9][a-z0-9._-]{0,127}", self.model):
            raise ValueError("OpenAI Images Edit model must match the editor model identity")
        if not re.fullmatch(r"[a-z0-9][a-z0-9._-]{0,127}", self.provider_id):
            raise ValueError("OpenAI Images Edit provider_id is invalid")
        if not re.fullmatch(r"[a-z0-9][a-z0-9._-]{0,127}", self.runtime_id):
            raise ValueError("OpenAI Images Edit runtime_id is invalid")
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}", self.runtime_revision):
            raise ValueError("OpenAI Images Edit runtime_revision is invalid")
        validate_weellm_runtime_label(
            self.runtime_revision, label="OpenAI Images Edit runtime_revision"
        )
        if len(set(self.extension_fields)) != len(self.extension_fields):
            raise ValueError("OpenAI Images Edit extension fields must be unique")
        if (self.fixed_output_width is None) != (self.fixed_output_height is None):
            raise ValueError("fixed output width and height must be configured together")
        if self.fixed_output_width is not None:
            assert self.fixed_output_height is not None
            if self.fixed_output_width < 1:
                raise ValueError("fixed output width must be positive")
            if self.fixed_output_height < 1:
                raise ValueError("fixed output height must be positive")
            if self.fixed_output_width * self.fixed_output_height > self.max_output_pixels:
                raise ValueError("fixed output geometry exceeds the output pixel budget")
        if self.max_total_input_bytes < self.max_input_image_bytes:
            raise ValueError("total input budget cannot be smaller than the per-image budget")
        if self.max_input_pixels < self.source_size_multiple**2:
            raise ValueError("input pixel budget cannot admit one source size multiple")
        required_license = OPENAI_IMAGES_RESTRICTED_LICENSES.get(self.model_variant)
        if self.model_license_acknowledgement != required_license:
            raise ValueError(
                "OpenAI Images model license acknowledgement must equal the variant's license"
            )
        if self.model_variant == "operator-declared" and self.data_boundary != "third_party":
            raise ValueError("a self-hosted Images Edit route must name a catalogued variant")
        # Safety-bound (Batch 4 Q2, decision 369 review F1): a third-party call is paid and
        # the SDK re-sends timeouts and 408/409/429/5xx, which are ambiguous outcomes the
        # editor budget never counts, so it could pay twice. Self-hosted routes stay free.
        if self.data_boundary == "third_party" and self.transport_retries > 0:
            raise ValueError(
                "a third-party Images Edit binding cannot set transport_retries above 0: "
                "an ambiguous paid call is never re-sent"
            )
        if self.production_qualification == "live_endpoint" and (
            self.data_boundary != "self_hosted"
        ):
            raise ValueError("only a self-hosted Images Edit route can be production-qualified")
        # Live evidence must pin an exact commit: the existing `<label>:` prefix may stay,
        # but the commit itself must be the full lowercase 40-hex SHA-1.
        if self.production_qualification == "live_endpoint" and not re.fullmatch(
            r"(?:[A-Za-z0-9][A-Za-z0-9._-]{0,86}:)?[0-9a-f]{40}", self.runtime_revision
        ):
            raise ValueError(
                "a production-qualified Images Edit route needs a full 40-hex runtime commit"
            )
        return self


def managed_flux_listener_serves(
    binding: OpenAIImagesEditorSettings, listener: LocalEditorSettings | None
) -> bool:
    """Return whether a FLUX.2 Klein binding provably targets the managed FLUX listener.

    ``listener`` is the managed block this profile runs at the binding's URL (or None).
    Only that listener counts FLUX.2 Klein prompt tokens itself, so only a binding to it
    is exempt from the client-side guard (decision 64). The decision follows the model
    identity and the listener's backend, never the binding's ``runtime_id`` label (R2
    WP12-B2d, QA P3-2).
    """

    return (
        binding.model_variant in FLUX_IMAGES_MODEL_VARIANTS
        and listener is not None
        and listener.deployment_mode == "managed_local"
        and listener.backend == MANAGED_FLUX_LISTENER_BACKEND
    )


def binds_flux_global_projection(
    binding: OpenAIImagesEditorSettings, listener: LocalEditorSettings | None
) -> bool:
    """Return whether a binding targets the managed FLUX listener's global (mask-free) edit.

    Decision 299c: the listener serves a mask-less upload through its global projection
    (``flux2_operations.global_edit_capability``): no mask, capacity one, the global
    reference policy and no ``strength``. Only a ``mask_encoding: none`` binding to a
    managed FLUX listener that declares ``flux_global_edit`` can mean it; whether the
    projection is enabled and qualified is decided by the listener and the evidence.
    """

    return (
        binding.mask_encoding == "none"
        and managed_flux_listener_serves(binding, listener)
        and listener is not None
        and listener.flux_global_edit is not None
    )


def capacity_one_route_orderable(
    *,
    route_id: str,
    route_chain: Sequence[str],
    placement_fallback: str,
    editor_placed: bool,
    global_projection: bool,
    global_removal: bool = False,
) -> bool:
    """Decision 56 with the 299c/300 exception: when may a capacity-one route be ordered?

    A capacity-one endpoint cannot overlap, so ordering it normally lets concurrent
    correction jobs meet its refusal. The one admitted case is the primary route of an
    editor-placed placement job on the FLUX listener's global projection: the route is
    first in the chain, the placement fallback is ``primary_only``, and the route
    executor serializes its own calls through a bounded client-side admission
    (``openai_images_correction_route``). Being ordered is not being eligible: the
    route serves only an editor-placed ADD job (``route_ineligibility``,
    ``capacity_one_route_editor_placed_only``), so every other job skips it with zero
    calls for the mask routes ordered after it, and an editor-placed job never runs
    those (``editor_placed_route_mask_bound``). Everything else stays refused.

    Decision 943 adds one more per-job class: with ``global_removal`` (the profile's removal route
    is ``prompt_only``) the qualified projection may also be ordered at any position, because it
    serves only that mask-free whole-image removal job besides an editor-placed ADD (every other
    job, and every mask route for a removal job, is skipped with zero calls).
    """

    return global_projection and (
        global_removal
        or (
            editor_placed
            and placement_fallback == "primary_only"
            and tuple(route_chain[:1]) == (route_id,)
        )
    )


class HttpQualificationSettings(FrozenConfigModel):
    """Finite, project-local HTTP qualification lifecycle settings for a managed FLUX route."""

    output_directory: str = Field(min_length=1)
    startup_timeout_seconds: StrictFloat = Field(gt=0, allow_inf_nan=False)
    readiness_poll_milliseconds: StrictInt = Field(ge=10)
    teardown_timeout_seconds: StrictFloat = Field(gt=0, allow_inf_nan=False)

    @field_validator("startup_timeout_seconds", "teardown_timeout_seconds")
    @classmethod
    def require_finite_timeout(cls, value: float) -> float:
        if not math.isfinite(value):
            raise ValueError("HTTP qualification timeout must be finite")
        return value


# FLUX route controls whose omission would silently change admission or evidence.
_FLUX_ROUTE_EXPLICIT_FIELDS = frozenset(
    {"reference_evaluation_enabled", "http_evidence_path", "http_evidence_sha256"}
)
# Managed-only provider identities that an external route may never claim: the current
# WeeLLM provider and its retired R1 private-evaluation label (protocol-bound).
MANAGED_ONLY_EDITOR_PROVIDER_IDS = frozenset(
    {"weellm_diffusers", "weellm_diffusers_private_evaluation", "diffusers_local"}
)


class EditorServiceSelectionSettings(FrozenConfigModel):
    """One named editor route selected by the correction coordinator."""

    verify_with_diagnostic_support: StrictBool
    # ``openai_images_edit`` is a served Images Edit endpoint of a self-hosted model.
    # ``openai_image_api`` is OpenAI's own service, configured by ``openai_image``.
    protocol: Literal[
        "project_editor_v1", "gemini_interactions", "openai_images_edit", "openai_image_api"
    ]
    backend: Literal[
        "sdxl_inpainting",
        "flux2_klein_native_mask",
        "qwen_image_2_1",
        "gemini",
        "openai_image",
        "external",
    ]
    model_id: str = Field(min_length=1, max_length=128)
    base_url: str | None
    allow_remote_endpoint: StrictBool
    service_api_key_file: str | None
    # R2 WP12-A1 QA P1-1: explicit CA trust for this HTTPS binding (null: defaults).
    tls_ca_bundle_file: str | None
    enabled: StrictBool
    production_eligible: StrictBool
    evaluation_only: StrictBool
    # Managed WeeLLM route controls (FLUX.2 Klein and Qwen-Image-2.1). Such a route must
    # declare each of them explicitly (``_FLUX_ROUTE_EXPLICIT_FIELDS``); every other
    # route must leave them unset.
    reference_evaluation_enabled: StrictBool = False
    http_evidence_path: str | None = None
    http_evidence_sha256: str | None = None
    http_qualification: HttpQualificationSettings | None = None
    resource_domain: str = Field(min_length=1)
    capability_evidence_path: str | None = None
    capability_evidence_sha256: str | None = None
    expected_backend_id: str | None = None
    expected_provider_id: str | None = None
    expected_model_revision: str | None = None
    expected_runtime_revision: str | None = None
    gemini_mask_transport: Literal["none", "visual_hint"] | None = None
    gemini_concurrency_evidence_path: str | None = None
    gemini_concurrency_evidence_sha256: str | None = None
    gemini_reference_evidence_path: str | None = None
    gemini_reference_evidence_sha256: str | None = None
    # Required on an ``openai_image_api`` route. ``none`` edits the whole image. ``soft_alpha_mask``
    # sends the support as a hint: the provider may still change pixels outside it.
    openai_image_mask_transport: Literal["none", "soft_alpha_mask"] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )

    @model_validator(mode="before")
    @classmethod
    def refuse_endpoint_list_input(cls, value: object) -> object:
        return refuse_endpoint_list(value, label="editor route")

    @field_validator(
        "model_id",
        "expected_backend_id",
        "expected_provider_id",
        "expected_model_revision",
        "expected_runtime_revision",
    )
    @classmethod
    def validate_identifier(cls, value: str | None) -> str | None:
        if value is None:
            return None
        if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}", value) is None:
            raise ValueError("editor service identity is invalid")
        return value

    @field_validator("resource_domain")
    @classmethod
    def validate_resource_domain(cls, value: str) -> str:
        """Same alphabet as the other identifiers, no width: the deployment names the domain
        and only a shared domain name is compared (decision 315)."""

        if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:/-]*", value) is None:
            raise ValueError("editor service identity is invalid")
        return value

    @field_validator("expected_runtime_revision")
    @classmethod
    def bind_weellm_runtime_label(cls, value: str | None) -> str | None:
        if value is not None:
            validate_weellm_runtime_label(value, label="editor route expected_runtime_revision")
        return value

    @model_validator(mode="after")
    def validate_tls_ca_bundle(self) -> EditorServiceSelectionSettings:
        validate_ca_bundle_setting(
            self.tls_ca_bundle_file, base_url=self.base_url, label="editor route"
        )
        return self

    @model_validator(mode="after")
    def validate_route(self) -> EditorServiceSelectionSettings:
        if self.evaluation_only and self.production_eligible:
            raise ValueError("evaluation-only editor service cannot be production eligible")
        if self.backend in WEELLM_EDITOR_BACKENDS:
            # WeeLLM is accepted as MIT (user decision, 2026-09-24); the route is a normal
            # managed route whose admission depends on current hash-bound evidence.
            if _FLUX_ROUTE_EXPLICIT_FIELDS.difference(self.model_fields_set):
                raise ValueError(
                    "WeeLLM route must declare its reference and HTTP evidence settings"
                )
            if (
                self.protocol != "project_editor_v1"
                or self.allow_remote_endpoint
                or self.service_api_key_file is not None
            ):
                raise ValueError("WeeLLM route is a loopback managed project editor route")
            if self.http_qualification is None:
                raise ValueError("WeeLLM route requires HTTP qualification settings")
        elif self.reference_evaluation_enabled:
            raise ValueError("reference evaluation is only valid on a managed WeeLLM route")
        elif (
            self.http_evidence_path is not None
            or self.http_evidence_sha256 is not None
            or self.http_qualification is not None
        ):
            raise ValueError("HTTP qualification evidence belongs only to a managed WeeLLM route")
        if (self.http_evidence_path is None) != (self.http_evidence_sha256 is None):
            raise ValueError("HTTP evidence path and hash must be paired")
        if (
            self.http_evidence_sha256 is not None
            and re.fullmatch(r"[0-9a-f]{64}", self.http_evidence_sha256) is None
        ):
            raise ValueError("HTTP evidence hash is invalid")
        if self.protocol == "project_editor_v1":
            if self.backend not in {
                "sdxl_inpainting",
                "flux2_klein_native_mask",
                "qwen_image_2_1",
                "external",
            }:
                raise ValueError("project editor service backend is invalid")
            if self.base_url is None:
                raise ValueError("project editor service requires an endpoint")
            from image_correction.qwen_client import validate_base_url

            validate_base_url(
                self.base_url,
                allow_remote_endpoint=self.allow_remote_endpoint,
            )
            if self.allow_remote_endpoint and self.service_api_key_file is None:
                raise ValueError("remote project editor service requires a credential")
            if not self.allow_remote_endpoint and self.service_api_key_file is not None:
                raise ValueError("loopback project editor service cannot use a remote credential")
            if self.backend == "external":
                if not self.allow_remote_endpoint or not self.evaluation_only:
                    raise ValueError("external project editor requires HTTPS evaluation mode")
                if self.capability_evidence_path is None or self.capability_evidence_sha256 is None:
                    raise ValueError(
                        "external project editor requires hash-bound capability evidence"
                    )
                if re.fullmatch(r"[0-9a-f]{64}", self.capability_evidence_sha256) is None:
                    raise ValueError("external project editor evidence hash is invalid")
                if any(
                    value is None
                    for value in (
                        self.expected_backend_id,
                        self.expected_provider_id,
                        self.expected_model_revision,
                        self.expected_runtime_revision,
                    )
                ):
                    raise ValueError("external project editor requires exact runtime identity")
                if self.expected_provider_id in MANAGED_ONLY_EDITOR_PROVIDER_IDS:
                    raise ValueError("managed FLUX provider is not an external route capability")
            elif (
                self.capability_evidence_path is not None
                or self.capability_evidence_sha256 is not None
                or self.expected_backend_id is not None
                or self.expected_provider_id is not None
                or self.expected_model_revision is not None
                or self.expected_runtime_revision is not None
            ):
                raise ValueError("managed editor route evidence belongs to its service settings")
        elif self.protocol == "gemini_interactions":
            if (
                self.backend != "gemini"
                or self.base_url is not None
                or self.allow_remote_endpoint
                or self.service_api_key_file is not None
                or self.gemini_mask_transport is None
                or not self.evaluation_only
                or self.production_eligible
            ):
                raise ValueError("Gemini editor route must use its configured hosted boundary")
        elif self.protocol == "openai_image_api":
            if (
                self.backend != "openai_image"
                or self.base_url is not None
                or self.allow_remote_endpoint
                or self.service_api_key_file is not None
                or self.openai_image_mask_transport is None
            ):
                raise ValueError(
                    "OpenAI image route takes its endpoint and key from openai_image and must "
                    "declare openai_image_mask_transport"
                )
        else:
            if (
                self.backend != "external"
                or self.base_url is not None
                or self.allow_remote_endpoint
                or self.service_api_key_file is not None
            ):
                raise ValueError("OpenAI Images route must use its configured adapter boundary")
        if self.protocol != "project_editor_v1" and (
            self.capability_evidence_path is not None
            or self.capability_evidence_sha256 is not None
            or self.expected_backend_id is not None
            or self.expected_provider_id is not None
            or self.expected_model_revision is not None
            or self.expected_runtime_revision is not None
        ):
            raise ValueError("project editor evidence cannot bind a cloud route")
        if (
            self.protocol != "openai_image_api" and self.openai_image_mask_transport is not None
        ) or (self.protocol != "openai_image_api" and self.backend == "openai_image"):
            raise ValueError("OpenAI image route controls cannot bind another editor route")
        if self.protocol != "gemini_interactions" and (
            self.gemini_mask_transport is not None
            or self.gemini_concurrency_evidence_path is not None
            or self.gemini_concurrency_evidence_sha256 is not None
            or self.gemini_reference_evidence_path is not None
            or self.gemini_reference_evidence_sha256 is not None
        ):
            raise ValueError("Gemini route controls cannot bind another editor route")
        if (self.gemini_concurrency_evidence_path is None) != (
            self.gemini_concurrency_evidence_sha256 is None
        ):
            raise ValueError("Gemini concurrency evidence path and hash must be paired")
        if (
            self.gemini_concurrency_evidence_sha256 is not None
            and re.fullmatch(r"[0-9a-f]{64}", self.gemini_concurrency_evidence_sha256) is None
        ):
            raise ValueError("Gemini concurrency evidence hash is invalid")
        if (self.gemini_reference_evidence_path is None) != (
            self.gemini_reference_evidence_sha256 is None
        ):
            raise ValueError("Gemini reference evidence path and hash must be paired")
        if (
            self.gemini_reference_evidence_sha256 is not None
            and re.fullmatch(r"[0-9a-f]{64}", self.gemini_reference_evidence_sha256) is None
        ):
            raise ValueError("Gemini reference evidence hash is invalid")
        return self


class EditorSettings(FrozenConfigModel):
    gemini: GeminiEditorSettings | None = None
    local: LocalEditorSettings | None = None
    local_services: dict[str, LocalEditorSettings] = Field(default_factory=dict)
    openai_images: OpenAIImagesEditorSettings | None = None
    # R2 WP12-A2: one Images Edit binding per ``openai_images_edit`` route, for example a
    # route to each managed ``editor-serve``. A route without an entry here uses
    # ``openai_images``. Optional key: an empty mapping keeps the single-binding profile.
    openai_images_routes: dict[str, OpenAIImagesEditorSettings] = Field(default_factory=dict)
    services: dict[str, EditorServiceSelectionSettings] = Field(default_factory=dict)

    @field_validator("services", "openai_images_routes")
    @classmethod
    def validate_service_names(
        cls,
        value: dict[str, EditorServiceSelectionSettings],
    ) -> dict[str, EditorServiceSelectionSettings]:
        for service_id in value:
            if re.fullmatch(r"[a-z0-9][a-z0-9._-]{0,127}", service_id) is None:
                raise ValueError("editor service key is invalid")
        return value

    @field_validator("local_services")
    @classmethod
    def validate_local_service_names(
        cls, value: dict[str, LocalEditorSettings]
    ) -> dict[str, LocalEditorSettings]:
        for service_id in value:
            if re.fullmatch(r"[a-z0-9][a-z0-9._-]{0,127}", service_id) is None:
                raise ValueError("local editor service key is invalid")
        return value

    def local_for_route(self, service_id: str) -> LocalEditorSettings | None:
        named = self.local_services.get(service_id)
        if named is not None:
            return named
        if self.local_services:
            return None
        return self.local

    def openai_images_for_route(self, service_id: str) -> OpenAIImagesEditorSettings | None:
        """Return the Images Edit endpoint settings bound to one ``openai_images_edit`` route."""

        route = self.services.get(service_id)
        if route is None or route.protocol != "openai_images_edit":
            return None
        return self.openai_images_routes.get(service_id, self.openai_images)

    def managed_listener_for(
        self, binding: OpenAIImagesEditorSettings
    ) -> LocalEditorSettings | None:
        """Return the managed listener this profile runs at the binding's URL, if any."""

        from image_correction.qwen_client import validate_base_url

        url = validate_base_url(binding.base_url, allow_remote_endpoint=True)
        for local in (self.local, *self.local_services.values()):
            if (
                local is not None
                and local.deployment_mode == "managed_local"
                and local.base_url
                and validate_base_url(local.base_url, allow_remote_endpoint=True) == url
            ):
                return local
        return None

    def openai_images_bindings(self) -> tuple[OpenAIImagesEditorSettings, ...]:
        """Return every configured Images Edit binding: the shared one, then per route."""

        shared = () if self.openai_images is None else (self.openai_images,)
        return (*shared, *self.openai_images_routes.values())

    def route_data_boundary(self, service_id: str) -> EditorRouteDataBoundary:
        """Classify who operates one route's endpoint for reference and cloud policy.

        Gemini and the OpenAI image service are third-party hosted by invariant. A
        ``project_editor_v1`` route is project-operated. An ``openai_images_edit`` route
        reports the operator's explicit ``data_boundary``; there is no protocol- or
        address-based inference.
        """

        route = self.services.get(service_id)
        if route is None:
            raise ConfigurationError("editor route is not configured")
        if route.protocol in {"gemini_interactions", "openai_image_api"}:
            return "third_party"
        if route.protocol == "project_editor_v1":
            return "project_operated"
        images = self.openai_images_for_route(service_id)
        if images is None:
            raise ConfigurationError("OpenAI Images route lacks its endpoint settings")
        return images.data_boundary

    def route_uses_cloud_boundary(self, service_id: str) -> bool:
        """Return whether a route needs cloud policy and cloud reference projections."""

        return self.route_data_boundary(service_id) == "third_party"

    @model_validator(mode="after")
    def validate_project_route_ca_bundle(self) -> EditorSettings:
        # The project editor client trusts its local binding's CA bundle, so a differing
        # route copy would be silently ignored; every composition refuses it.
        for service_id, route in self.services.items():
            local = self.local_for_route(service_id)
            if (
                route.protocol == "project_editor_v1"
                and local is not None
                and route.tls_ca_bundle_file != local.tls_ca_bundle_file
            ):
                raise ValueError("project editor route CA bundle differs from its local binding")
        return self

    @model_validator(mode="after")
    def validate_openai_images_route_eligibility(self) -> EditorSettings:
        for route_id in self.openai_images_routes:
            route = self.services.get(route_id)
            if route is None or route.protocol != "openai_images_edit":
                raise ValueError(
                    "a per-route Images Edit binding needs its openai_images_edit route"
                )
        for route_id, route in self.services.items():
            images = self.openai_images_for_route(route_id)
            if not route.enabled or route.protocol != "openai_images_edit" or images is None:
                continue
            if images.data_boundary in EVALUATION_ONLY_IMAGES_DATA_BOUNDARIES and (
                route.production_eligible or not route.evaluation_only
            ):
                raise ValueError("third-party OpenAI Images route is evaluation-only")
            if route.production_eligible and images.production_qualification != "live_endpoint":
                raise ValueError(
                    "production OpenAI Images route requires live endpoint qualification"
                )
        return self

    @model_validator(mode="after")
    def validate_openai_images_route_endpoints_are_distinct(self) -> EditorSettings:
        """One Images Edit endpoint serves one model identity.

        R3-H200-PROFILE: an H200 profile declares a Qwen and a FLUX route side by side, and
        a copied ``base_url`` would send one model's requests to the other's server while
        each binding still passed its own identity checks. Routes may share an endpoint
        (alternative request profiles of one model) only with the same served identity.
        """

        from image_correction.qwen_client import validate_base_url

        served: dict[tuple[str | None, int, str, str], tuple[str, str, str, str, str]] = {}
        for route_id, route in self.services.items():
            images = self.openai_images_for_route(route_id)
            if not route.enabled or route.protocol != "openai_images_edit" or images is None:
                continue
            validate_base_url(images.base_url, allow_remote_endpoint=images.allow_remote_endpoint)
            endpoint = (
                *canonical_service_endpoint(images.base_url),
                "/" + images.endpoint_route.strip("/"),
            )
            identity = (
                images.model,
                images.model_variant,
                images.provider_id,
                images.runtime_id,
                images.runtime_revision,
            )
            if served.setdefault(endpoint, identity) != identity:
                raise ValueError("an OpenAI Images endpoint cannot serve two model identities")
        return self

    @model_validator(mode="after")
    def validate_managed_images_edit_bindings(self) -> EditorSettings:
        """An Images Edit binding to a managed ``editor-serve`` must fit what it serves.

        R2 WP12-A2: the binding and the listener's ``images_edit`` settings are two
        halves of one wire contract on the same host; a mismatch would only surface as
        a refused request at run time.
        """

        from image_correction.qwen_client import validate_base_url

        managed: dict[str, LocalEditorSettings] = {}
        for local in (self.local, *self.local_services.values()):
            if local is None or local.deployment_mode != "managed_local" or not local.base_url:
                continue
            url = validate_base_url(local.base_url, allow_remote_endpoint=True)
            # One listener URL is one runner: a legacy ``editor.local`` block may mirror
            # its ``local_services`` entry exactly, but two different managed blocks on
            # one URL would make the cross-check below pick one silently (QA P3-3).
            if managed.setdefault(url, local) != local:
                raise ValueError("two different managed editors share one listener URL")
        for images in self.openai_images_bindings():
            local = managed.get(validate_base_url(images.base_url, allow_remote_endpoint=True))
            listener_family = None if local is None else family_for_backend(local.backend)
            if (
                local is not None
                and listener_family is not None
                and (
                    family_for_variant(images.model_variant) != listener_family
                    or images.prompt_contract != local.prompt_contract
                    or images.prompt_projection not in local.prompt_projections
                    or (
                        listener_family.route_characters_match_listener
                        and images.max_prompt_characters != local.max_prompt_characters
                    )
                )
            ):
                raise ValueError("route prompt identity differs from its managed listener")
            if local is None:
                continue
            served = local.images_edit
            if served is None:
                raise ValueError("Images Edit binding targets an editor that serves no endpoint")
            global_projection = binds_flux_global_projection(images, local)
            global_policy = local.flux_global_edit if global_projection else None
            listener_key = None if local.service is None else local.service.inbound_api_key_file
            if (
                images.data_boundary != "self_hosted"
                # A binding to the project's listener names that runtime; the token guard
                # itself follows the listener backend, not this label (WP12-B2d).
                or images.runtime_id != PROJECT_EDITOR_RUNTIME_ID
                or (images.mask_encoding != served.mask_encoding and not global_projection)
                or not set(images.extension_fields).issubset(
                    set(served.extension_fields) - {"strength"}
                    if global_projection
                    else served.extension_fields
                )
                or images.source_size_multiple != local.source_size_multiple
                or images.reference_max_aspect_error != local.reference_max_aspect_error
            ):
                raise ValueError("Images Edit binding differs from its managed editor endpoint")
            if (listener_key is None) != (images.service_api_key_file is None):
                raise ValueError("Images Edit binding key differs from its managed listener")
            if global_projection:
                # Decision 299c: the global projection is capacity one on a micro-batch
                # listener; a binding that claims overlap on it, or a mask, is refused.
                if images.max_concurrent_requests != 1 or local.concurrency_mode != "micro_batch":
                    raise ValueError("Images Edit binding capacity differs from its managed editor")
            elif (images.max_concurrent_requests == 1) != (
                local.concurrency_mode == "capacity_one"
            ):
                # Decision 56: a capacity-one binding needs a capacity-one listener, and a
                # capacity-one listener cannot back a binding that claims overlap.
                raise ValueError("Images Edit binding capacity differs from its managed editor")
            if (
                local.max_pixels_per_reference is not None
                and images.max_reference_images
                and (
                    images.reference_max_pixels is None
                    or images.reference_max_pixels > local.max_pixels_per_reference
                )
            ):
                # Decision 59: the listener refuses any larger reference, so the binding's
                # client-side cap must bring every reference under it before transport.
                raise ValueError("Images Edit binding reference cap exceeds its managed editor")
            if (
                local.max_pixels_per_reference is not None
                and images.max_reference_images
                and images.reference_size_policy != local.reference_size_policy
            ):
                # Decision 447: a binding that sends mixed sizes to a listener that refuses
                # them (or the reverse) would fail, or pass unchecked, only at run time.
                raise ValueError(
                    "Images Edit binding reference size policy differs from its managed editor"
                )
            served_references = (
                global_policy.reference_hard_limit
                if global_policy is not None
                else local.reference_hard_limit
                if local.reference_evaluation_enabled
                else 0
            )
            if (
                images.max_reference_images > served_references
                or images.max_concurrent_requests > local.max_concurrent_requests
                or images.max_input_image_bytes > local.max_image_bytes
                or images.max_input_pixels > local.max_image_pixels
                or images.max_candidate_bytes < local.max_output_bytes
                or images.max_total_input_bytes
                + 4 * images.max_prompt_characters
                + _IMAGES_EDIT_MULTIPART_ALLOWANCE
                > local.max_request_body_bytes
            ):
                raise ValueError("Images Edit binding bounds exceed its managed editor")
            if images.request_timeout_seconds < local.end_to_end_deadline_seconds:
                # The listener may spend worker startup plus inference on one request.
                raise ValueError("Images Edit binding timeout undercuts its managed editor")
        return self

    @model_validator(mode="after")
    def validate_named_managed_service_ids(self) -> EditorSettings:
        managed_ids = [
            local.service.service_id
            for local in self.local_services.values()
            if local.deployment_mode == "managed_local" and local.service is not None
        ]
        if len(managed_ids) != len(set(managed_ids)):
            raise ValueError("named managed editor service IDs must be unique")
        return self

    @model_validator(mode="after")
    def validate_capacity_one_listeners(self) -> EditorSettings:
        """A capacity-one listener is a named route bound to its base report alone.

        Decision 56: it has no service-concurrency report because nothing overlaps, and
        no ``project_editor_v1`` route, whose binding requires micro-batch evidence.
        """

        for route_id, local in self.local_services.items():
            if local.concurrency_mode != "capacity_one":
                continue
            route = self.services.get(route_id)
            if route is not None and route.protocol == "project_editor_v1":
                raise ValueError("a capacity-one editor has no project_editor_v1 route")
            if (
                local.service is None
                or local.service.capability_evidence_path is None
                or local.service.concurrency_evidence_path is not None
            ):
                raise ValueError(
                    "a capacity-one editor binds its base report and no concurrency report"
                )
        if (
            self.local is not None
            and self.local.concurrency_mode == "capacity_one"
            and self.local not in self.local_services.values()
        ):
            raise ValueError("a capacity-one editor must be a named local_services entry")
        return self


class GeminiPlannerSettings(FrozenConfigModel):
    """The planner's own settings when its bound backend is a Gemini one (decision 1011).

    Never a fallback: ``requirement_planner.gemini_planner`` is present exactly when
    ``vlm_role_backends.edit_planner`` names a ``gemini`` backend.
    """

    # Valid iff approved AND reviewed as a text model (checked on the runtime settings).
    model: StrictStr
    # Counted retries after a recorded RATE_LIMITED response (decision 319(7)); each is one more
    # paid dispatch under the PLANNER call limit. 0 = none. Artifact-bound: the SQLite INTEGER
    # storage limit of the ledger count, not a deployment ceiling.
    transport_retries: StrictInt = Field(ge=0, le=GEMINI_CALL_LIMIT_STORAGE_BOUND)
    # One strict repair of a readable but untrusted reply is a further planner attempt (a
    # distinct paid call). Protocol-bound capability (R3-CEILING-SWEEP Q3): the provider
    # implements at most one repair (``claude_requirement_provider``,
    # ``claude_merged_escalation.py:95``).
    repair_attempts: StrictInt = Field(ge=0, le=1)
    sampling_temperature: StrictFloat | None = Field(default=None, ge=0.0, le=2.0)
    response_format_mode: Literal["provider_json_schema", "prompt_only"]
    # Sent as ``max_output_tokens`` (thinking included); a cut reply is a response failure.
    max_output_tokens: StrictInt = Field(ge=1)
    # Decision 479: whether the SDK client honours HTTP(S)_PROXY, SSL_CERT_FILE and similar (see
    # ``GeminiEditorSettings.trust_env``). Required, no default.
    trust_env: StrictBool

    @model_validator(mode="before")
    @classmethod
    def require_explicit_profile(cls, value: object) -> object:
        if not isinstance(value, Mapping):
            return value
        missing = set(cls.model_fields).difference(value)
        if missing:
            raise ValueError("Gemini planner profile must declare every setting explicitly")
        return value

    @field_validator("model")
    @classmethod
    def require_reviewed_text_model(cls, value: str) -> str:
        require_reviewed_gemini_model(
            value,
            approved=GEMINI_REVIEWED_MODELS,
            kind=GeminiModelKind.TEXT,
            what="requirement_planner.gemini_planner.model",
        )
        return value


# Artifact-bound: the local planner makes one normal call and at most one re-evaluation; the
# ledger refuses two attempts of one kind per provider (``requirement_ledger.py:458``), so a
# third local attempt could not be recorded. Also the bound of ``MergedVlmSettings.local_attempts``.
PLANNER_LOCAL_MAX_ATTEMPTS = 2


class SqliteSettings(FrozenConfigModel):
    """Required per-store runtime policy; operational defaults live in profiles."""

    sqlite_driver: Literal["stdlib", "pysqlite3"]
    sqlite_minimum_version: str
    sqlite_accepted_risk: Annotated[str, StringConstraints(strip_whitespace=False)] | None

    @model_validator(mode="after")
    def validate_sqlite_policy(self) -> SqliteSettings:
        SqlitePolicy(self.sqlite_driver, self.sqlite_minimum_version, self.sqlite_accepted_risk)
        return self

    @property
    def sqlite_policy(self) -> SqlitePolicy:
        return SqlitePolicy(
            self.sqlite_driver, self.sqlite_minimum_version, self.sqlite_accepted_risk
        )


class SqliteRuntimeIdentity(FrozenConfigModel):
    """Strict portable evidence of the engine measured by the selected adapter."""

    driver: Literal["stdlib", "pysqlite3"]
    module_version: str = Field(min_length=1)
    distribution_version: str = Field(min_length=1, max_length=64)
    sqlite_version: str
    sqlite_source_id: str = Field(min_length=1, max_length=256)
    minimum_version: str
    wal_reset_fixed: StrictBool
    accepted_risk: Annotated[str, StringConstraints(strip_whitespace=False)] | None

    @model_validator(mode="after")
    def validate_engine_policy(self) -> SqliteRuntimeIdentity:
        SqlitePolicy(self.driver, self.minimum_version, self.accepted_risk)
        version = sqlite_version_tuple(self.sqlite_version)
        if self.wal_reset_fixed != wal_reset_fixed(version):
            raise ValueError("SQLite evidence fix status differs from its engine version")
        if (
            version < sqlite_version_tuple(self.minimum_version) or not self.wal_reset_fixed
        ) and self.accepted_risk is None:
            raise ValueError("SQLite evidence requires an explicit accepted-risk reason")
        return self


class EditFoldCheckSettings(FrozenConfigModel):
    """The second key of the edit-fragment fold (T-FOLD-RISKS, decision 562).

    ``off`` folds a planner-flagged command event on the flag alone (today's behaviour).
    ``cross_check`` also asks the planner's own model one small text-only question per flagged
    event (``fold_order_check``) and drops an event only when it answers ``order``; the check
    can only keep more events. ``timeout_seconds`` caps that one call, always inside the planner
    attempt's own deadline. Required, no source default; a committed profile states both.
    """

    mode: Literal["off", "cross_check"]
    timeout_seconds: StrictFloat = Field(gt=0, allow_inf_nan=False)

    @model_validator(mode="before")
    @classmethod
    def require_explicit_profile(cls, value: object) -> object:
        if isinstance(value, Mapping) and set(cls.model_fields).difference(value):
            raise ValueError("edit_fold_check must declare every setting explicitly")
        return value


class LanguageFieldAuthorityIdentity(FrozenConfigModel):
    """One producing identity that may hold non-removal authority (T-LANG-MODEL-FIRST).

    Listed only after a passing LMF-1 report for exactly this provider and model; the report's
    bytes are hashed at composition (``language_fields.verify_authority_entries``), so a stale,
    edited or substituted report refuses the profile. Nothing is listed until a report exists.
    """

    provider_id: str
    model: str = Field(min_length=1)
    report_path: str = Field(min_length=1)
    report_sha256: Sha256Digest

    @model_validator(mode="before")
    @classmethod
    def require_explicit_profile(cls, value: object) -> object:
        if isinstance(value, Mapping) and set(cls.model_fields).difference(value):
            raise ValueError("language field authority entries must declare every field")
        return value

    @field_validator("provider_id", mode="before")
    @classmethod
    def require_current_provider_id(cls, value: object) -> str:
        return profile_provider_id(
            value, field="requirement_planner.language_fields.authority.provider_id"
        )

    @field_validator("report_path")
    @classmethod
    def validate_report_path(cls, value: str) -> str:
        parts = PurePosixPath(value.replace("\\", "/")).parts
        if (
            PurePosixPath(value.replace("\\", "/")).is_absolute()
            or ":" in value
            or not parts
            or any(part in {"", ".."} for part in parts)
            or not value.endswith(".json")
        ):
            raise ValueError("language field authority report_path must be a relative .json path")
        return value


class ReviewedSecondReaderSettings(FrozenConfigModel):
    """The independent reader of a reviewed-path segment (T-LANG-MODEL-FIRST, decision 577).

    ``judge`` makes the existing negation judge the second reader: the auto-reference stage turns
    the verdicts of the keyword judgement it already asked for into per-segment authority, and the
    reviewed fork asks it once about the reviewed ledger's wanted requirements and refuses the
    child unless every one is ``affirmed`` (no judge available is a refusal too). ``off`` asks
    nothing and grants no authority from the fields. The fork call stays inside the existing
    operator-path budget; ``timeout_seconds`` caps that one call. ``provider_id`` (``local``,
    ``claude`` or ``gemini``) is the provider that answers, independent of the audit provider:
    ``local`` reads on the VLM stage named by ``role`` (``vlm.roles``); a cloud provider reads
    through a client of that provider's own ``reader`` role (``claude.roles.reader``) or stage
    (``gemini_vlm.stages`` lists ``reader``), counted in a ledger window of its own (decision 589;
    the call limit is a profile value there) and whatever the audit provider is; ``role`` then
    names nothing the reader uses. ``require_different_model`` true refuses the profile at
    assembly when the reader's provider and model are one of the planner's (decision 528 shape);
    false allows the same model and the evidence records ``same_model``.
    """

    mode: Literal["off", "judge"]
    provider_id: StrictStr
    role: StrictStr
    require_different_model: StrictBool
    timeout_seconds: StrictFloat = Field(gt=0, allow_inf_nan=False)
    # C11 e3: the reader calls one generation job or one edit reference stage may make (the first
    # judgement plus the re-judge of split keywords). Required under ``judge`` and refused under
    # ``off`` (an ignored value is never kept, decision 315); ``None`` is only that absence, never
    # a default. No source ceiling: the profile decides.
    # Omitted from dumps while absent, so every ``off`` profile digest keeps its bytes.
    max_calls_per_job: StrictInt | None = Field(
        default=None, ge=1, exclude_if=lambda value: value is None
    )

    @model_validator(mode="before")
    @classmethod
    def require_explicit_profile(cls, value: object) -> object:
        if isinstance(value, Mapping) and set(cls.model_fields).difference(
            value, {"max_calls_per_job"}
        ):
            raise ValueError("reviewed_second_reader must declare every setting explicitly")
        return value

    @model_validator(mode="after")
    def calls_follow_the_mode(self) -> ReviewedSecondReaderSettings:
        if (self.mode == "judge") != (self.max_calls_per_job is not None):
            raise ValueError(
                "reviewed_second_reader.max_calls_per_job is required under mode judge "
                "and refused under mode off"
            )
        return self

    @field_validator("provider_id", mode="before")
    @classmethod
    def validate_provider_id(cls, value: object) -> str:
        return profile_provider_id(value, field="reviewed_second_reader.provider_id")

    @field_validator("role")
    @classmethod
    def validate_role(cls, value: str, info: ValidationInfo) -> str:
        if info.data.get("provider_id") == PROVIDER_OPENAI and value == REVIEWED_READER_STAGE:
            return value
        if value not in STAGE_TO_ROLE:
            raise ValueError(
                f"reviewed_second_reader.role must be one of the VLM stages {sorted(STAGE_TO_ROLE)}"
            )
        return value


class ReaderPolicySettings(FrozenConfigModel):
    """The six explicit reader-policy settings shared by every model-text reader block.

    ``judge`` asks the existing judge call once per request whether each image number the planner
    (or enhancer) stated with its quote is what the request says; ``off`` asks nothing and no
    stated number is confirmed. ``role`` names the VLM stage whose configured model and provider
    answer (any ``vlm.roles`` model and the provider id of that stage, never a name in logic);
    ``timeout_seconds`` caps one call and ``max_calls`` caps the calls one request may spend.
    ``provider_id`` and ``require_different_model`` as in ``ReviewedSecondReaderSettings``.
    """

    mode: Literal["off", "judge"]
    provider_id: StrictStr
    role: StrictStr
    require_different_model: StrictBool
    timeout_seconds: StrictFloat = Field(gt=0, allow_inf_nan=False)
    max_calls: StrictInt = Field(ge=1)

    @model_validator(mode="before")
    @classmethod
    def require_explicit_profile(cls, value: object) -> object:
        if isinstance(value, Mapping) and set(cls.model_fields).difference(value):
            raise ValueError("image_reader must declare every setting explicitly")
        return value

    @field_validator("provider_id", mode="before")
    @classmethod
    def validate_provider_id(cls, value: object) -> str:
        return role_provider_id(value, field="image_reader.provider_id")

    @field_validator("role")
    @classmethod
    def validate_role(cls, value: str, _info: ValidationInfo) -> str:
        if value not in STAGE_TO_ROLE:
            raise ValueError(f"reader role must be one of the VLM stages {sorted(STAGE_TO_ROLE)}")
        return value


class ImageReaderSettings(ReaderPolicySettings):
    """A reader whose reply is read through ``ModelTextReader.read`` (decision 936).

    ``max_unbound_rereads`` is the number of extra identical reader calls one job may spend after
    a reply was refused as unbound (``require_complete_answers``, e.g. a self-contradictory
    answer); ``0`` keeps the single call, no other refusal or failure is ever re-read. The
    re-reads are calls on top of ``max_calls`` and count in the cloud call budget projections.
    """

    max_unbound_rereads: StrictInt = Field(ge=0)

    @field_validator("provider_id", mode="before")
    @classmethod
    def validate_provider_id(cls, value: object) -> str:
        return profile_provider_id(value, field="provider_id")

    @field_validator("role")
    @classmethod
    def validate_role(cls, value: str, _info: ValidationInfo) -> str:
        if _info.data.get("provider_id") == PROVIDER_OPENAI and value == MODEL_TEXT_READER_STAGE:
            return value
        return super().validate_role(value, _info)

    @property
    def max_total_calls(self) -> int:
        """Calls one job may spend on this reader, re-reads included."""
        return self.max_calls + self.max_unbound_rereads


# Protocol-bound: the C11 e3 keys that exist only under ``language_fields.mode: required``.
_MIXED_SPAN_KEYS: Final = frozenset(
    {
        "mixed_span_repair_max_calls",
        "mixed_span_repair_timeout_seconds",
        "mixed_span_repair_max_split_items",
    }
)


class LanguageFieldsSettings(FrozenConfigModel):
    """Model-structured language fields of the planner reply (T-LANG-MODEL-FIRST, 576/577).

    ``off`` is the wire-v7 protocol and prompt V22 byte for byte, with no authority list and no
    second reader. ``required`` asks the planner for wire-v10 (prompt V23): the model reads
    polarity, counts and image positions in the prompt's own language, the code only checks
    structure, and no field grants non-removal authority without a listed identity and a second
    reader. ``max_quote_characters`` bounds one quoted span. Required, no source default.
    """

    mode: Literal["off", "required"]
    max_quote_characters: StrictInt = Field(ge=1)
    authority: tuple[LanguageFieldAuthorityIdentity, ...]
    reviewed_second_reader: ReviewedSecondReaderSettings
    image_reader: ImageReaderSettings
    model_text_reader: ImageReaderSettings
    # C11 e3 (``mixed_span_repair``): split calls one job may spend on requirements the planner
    # called affirmative and the second reader did not affirm (``0``: none, the exclusion stays),
    # and the timeout of one split call. Both required under ``required`` and refused under
    # ``off`` (decision 315); ``None`` is only that absence. No source ceiling.
    # Omitted from dumps while absent, so every ``off`` profile digest keeps its bytes.
    mixed_span_repair_max_calls: StrictInt | None = Field(
        default=None, ge=0, exclude_if=lambda value: value is None
    )
    mixed_span_repair_timeout_seconds: StrictFloat | None = Field(
        default=None, gt=0, allow_inf_nan=False, exclude_if=lambda value: value is None
    )
    # Items one split reply may list (the reply schema's ``maxItems`` and the parser bound). Same
    # presence rule as the two keys above; no source ceiling (decision 731).
    mixed_span_repair_max_split_items: StrictInt | None = Field(
        default=None, ge=1, exclude_if=lambda value: value is None
    )

    @model_validator(mode="before")
    @classmethod
    def require_explicit_profile(cls, value: object) -> object:
        if isinstance(value, Mapping) and set(cls.model_fields).difference(value, _MIXED_SPAN_KEYS):
            raise ValueError("language_fields must declare every setting explicitly")
        return value

    @model_validator(mode="after")
    def mixed_span_repair_follows_the_mode(self) -> LanguageFieldsSettings:
        present = (
            self.mixed_span_repair_max_calls is not None,
            self.mixed_span_repair_timeout_seconds is not None,
            self.mixed_span_repair_max_split_items is not None,
        )
        if present != ((self.mode == "required"),) * 3:
            raise ValueError(
                "language_fields.mixed_span_repair_max_calls, "
                "mixed_span_repair_timeout_seconds and mixed_span_repair_max_split_items "
                "are required under mode required and refused under mode off"
            )
        # Which judge re-judges a split depends on the path that reads the budget (generation:
        # the second reader; edit: ``references.negation_judgement``), so that cross-field rule
        # is ``RuntimeSettings.validate_mixed_span_repair_route`` (C11 fix E).
        return self

    @model_validator(mode="after")
    def validate_mode_consistency(self) -> LanguageFieldsSettings:
        if self.mode == "off" and (
            self.authority
            or self.reviewed_second_reader.mode != "off"
            or self.image_reader.mode != "off"
            or self.model_text_reader.mode != "off"
        ):
            # An ignored value is never kept (decision 315): ``off`` has no authority to list.
            raise ValueError(
                "requirement_planner.language_fields.mode off takes no authority list, "
                "reviewed_second_reader.mode off, image_reader.mode off "
                "and model_text_reader.mode off"
            )
        identities = [(item.provider_id, item.model) for item in self.authority]
        if len(set(identities)) != len(identities):
            raise ValueError("language_fields.authority repeats an identity")
        return self


class PlannerSchemaFailureCaptureSettings(FrozenConfigModel):
    """Opt-in saved copy of a planner or merged-VLM reply that failed the schema (decision 551).

    The reply is model text about the user's prompt, so it is written once per response digest
    under the ignored ``runs/`` tree and is never read back by the pipeline. The saved size is
    bounded by the path's own ``max_response_bytes``; there is no separate size key.
    """

    enabled: StrictBool
    directory: str = Field(min_length=1)

    @model_validator(mode="before")
    @classmethod
    def require_explicit_profile(cls, value: object) -> object:
        if isinstance(value, Mapping) and set(cls.model_fields).difference(value):
            raise ValueError("schema failure capture must declare every setting explicitly")
        return value

    @field_validator("directory")
    @classmethod
    def validate_directory(cls, value: str) -> str:
        normalized = PurePosixPath(value.replace("\\", "/"))
        parts = normalized.parts
        if parts and parts[0] == ".":
            parts = parts[1:]
        if (
            normalized.is_absolute()
            or len(parts) < 2
            or parts[0] != "runs"
            or ":" in value
            or any(part in {"", ".", ".."} for part in parts)
        ):
            raise ValueError("schema failure capture directory must be a subdirectory of runs/")
        return value


def _directory_parts(value: str) -> tuple[str, ...]:
    """The comparable parts of a validated ``runs/`` capture directory (the shared fold)."""

    return directory_parts(value)


class AuditFailureCaptureSettings(PlannerSchemaFailureCaptureSettings):
    """Opt-in saved copy of an audit reply that failed validation (decision 555), any provider.

    Same rules as the planner capture (project-local ``runs/`` subdirectory, written once per
    response digest, never read back) plus its own size cap: the cap bounds the saved record,
    whose ASCII escaping makes it up to about three times the reply text.
    """

    max_bytes: StrictInt = Field(ge=1)


class VerifierOutputFailureCaptureSettings(AuditFailureCaptureSettings):
    """Opt-in saved copy of a visual verifier reply the strict validator refused (b1fix B).

    Same rules as the audit capture: a project-local ``runs/`` subdirectory apart from every
    owned store and other capture, written once per response digest, never read back, its record
    bounded by ``max_bytes``. Required in every ``verification`` block (``enabled: false`` in the
    committed profiles); the job record names the closed reason either way.
    """


class CountReaderFailureCaptureSettings(AuditFailureCaptureSettings):
    """Opt-in saved copy of a prompt count-reader reply that failed validation (RC-4).

    Same rules as the audit capture: a project-local ``runs/`` subdirectory apart from every
    owned store and other capture, written once per response digest, never read back, its record
    bounded by ``max_bytes``. Required in every ``requirement_planner`` block (``enabled: false``
    in committed profiles); refused or invalid replies record closed rejection codes either way.
    """


class PlannerCountVerdictSettings(FrozenConfigModel):
    """Select the configured prompt reader for contextual edit quantities."""

    route: Literal["none", "reader"]


class RequirementPlannerSettings(SqliteSettings):
    """Qwen-first requirement planning admission and fallback policy."""

    # Schema-bound presence marker, not a deployment choice (decision 315 review P3): a profile
    # chooses planning by carrying or omitting the whole ``requirement_planner`` block (null =
    # off), so ``enabled: false`` would be a second, contradictory way to say "no planner".
    enabled: Literal[True]
    provider: str = Field(min_length=1)
    wire_revision: PlannerWireRevision
    count_verdict: PlannerCountVerdictSettings
    # No source defaults: ``require_explicit_profile`` refuses any construction that omits a
    # field, so a default here could never apply and only hid the deployment value.
    max_concurrent_requests: StrictInt = Field(ge=2)
    max_queue_depth: StrictInt = Field(ge=0)
    request_timeout_seconds: StrictFloat = Field(gt=0, allow_inf_nan=False)
    cleanup_timeout_seconds: StrictFloat = Field(gt=0, allow_inf_nan=False)
    max_response_bytes: StrictInt = Field(ge=1)
    # Most attribute texts (and facets) one reference keyword may state (decisions 731, 735):
    # extraction and the split repair leave a keyword over it unstated, and every reader that
    # holds these settings refuses a stored keyword over it. Needed under every
    # ``language_fields.mode`` (the ledger path states attributes in ``off`` too).
    max_stated_items: StrictInt = Field(ge=1)
    # Whether requirement extraction also sends SOURCE when the job has one (decision 1069).
    # ``true``: an edit whose image is missing is refused; text-to-image plans from text.
    include_source_image: StrictBool
    # Qwen audit protocol used after a complete ledger.
    audit_protocol: Literal["observation_first_v1", "full_audit_plan_v06"]
    # Decision 930 (M2): requirement kinds whose observation-first audit row may be answered
    # "not applicable to an image"; every other kind is always judged against the image.
    audit_not_applicable_kinds: tuple[str, ...]
    gemini_call_ledger_path: str
    gemini_ledger_busy_timeout_ms: StrictInt = Field(ge=1)
    # Paid-call limits (decisions 315, 457): an integer, or an explicit ``null`` for no limit.
    gemini_planner_logical_call_limit: CallLimit
    # Ceiling of the D2 reference-influence evidence role (decision 106 approved 6: the
    # five-call matrix plus one reserve call); required, no source default (decision 314(1)).
    gemini_reference_evidence_logical_call_limit: CallLimit
    # Most provider calls one planning request may make (normal, retry, escalation, repair).
    # Lowering it ends the sequence early into the review ledger; the evidence schema bounds it
    # (protocol-bound: ``PLANNER_ATTEMPT_PROTOCOL_LIMIT`` is the longest attempt sequence the
    # ledger evidence can carry).
    max_attempts: StrictInt = Field(ge=1, le=PLANNER_ATTEMPT_PROTOCOL_LIMIT)
    # Decision 1011: the one provider family that plans, copied from the backend that
    # ``vlm_role_backends.edit_planner`` binds (``vlm_backends.compile_role_leaves`` fills it; a
    # value the profile writes must agree). There is no chain and no fallback: a failing planner
    # backend ends in a planner error, never in another provider.
    planner_provider_id: str
    # Provider calls the local planner may make (normal, then one re-evaluation); an integer
    # exactly when the planner backend is local, else ``null``.
    local_attempts: StrictInt | None = Field(ge=1, le=PLANNER_LOCAL_MAX_ATTEMPTS)
    # The Gemini planner's own settings: a block exactly when the planner backend is Gemini.
    gemini_planner: GeminiPlannerSettings | None
    # Decision 551: required, ``enabled: false`` in every committed profile.
    schema_failure_capture: PlannerSchemaFailureCaptureSettings
    # Decision 555: the audit stage's provider (``local`` is any OpenAI-compatible deployment),
    # and the opt-in capture of an audit reply that failed validation. Both required.
    audit_provider_id: str
    audit_failure_capture: AuditFailureCaptureSettings
    count_reader_failure_capture: CountReaderFailureCaptureSettings
    # T-FOLD-RISKS (decision 562): the fold's second key; required, ``off`` in every committed
    # profile until the PM and the user adopt ``cross_check`` on measured numbers.
    edit_fold_check: EditFoldCheckSettings
    # T-LANG-MODEL-FIRST (decisions 576/577): required, ``off`` in every committed profile until
    # the LMF-1 report of the planner model passes.
    language_fields: LanguageFieldsSettings

    @field_validator("audit_provider_id", mode="before")
    @classmethod
    def require_current_audit_provider_id(cls, value: object) -> str:
        return profile_provider_id(value, field="requirement_planner.audit_provider_id")

    @field_validator("planner_provider_id", mode="before")
    @classmethod
    def require_current_planner_provider_id(cls, value: object) -> str:
        return profile_provider_id(value, field="requirement_planner.planner_provider_id")

    @field_validator("audit_not_applicable_kinds")
    @classmethod
    def validate_audit_not_applicable_kinds(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        from image_correction.audit_plan import RequirementKind
        from image_correction.observation_audit import AUDIT_ALWAYS_VISUAL_KINDS

        known = {item.value for item in RequirementKind}
        if len(set(value)) != len(value) or any(item not in known for item in value):
            raise ValueError("audit_not_applicable_kinds must be unique requirement kinds")
        # Safety-bound: these kinds always name something a picture shows (decision 930).
        if AUDIT_ALWAYS_VISUAL_KINDS & set(value):
            raise ValueError(
                "audit_not_applicable_kinds cannot list entity, count, relation or negative"
            )
        return value

    @model_validator(mode="before")
    @classmethod
    def require_explicit_profile(cls, value: object) -> object:
        if isinstance(value, Mapping) and "qwen_provider" in value:
            raise ValueError(
                "legacy qwen_provider is refused; migrate to provider and vlm.roles.planner"
            )
        if not isinstance(value, Mapping):
            return value
        retired = sorted({"chain", "gemini_fallback"}.intersection(value))
        if retired:
            raise ValueError(
                f"{CODE_FALLBACK}: requirement_planner."
                + ", requirement_planner.".join(retired)
                + " is retired (decision 1011): the planner runs on the one backend "
                "vlm_role_backends.edit_planner names and never falls back to another"
            )
        obsolete = {
            "max_atomic_excerpt_units",
            "min_blocking_uncovered_run_units",
            "max_uncovered_unit_fraction",
        }.intersection(value)
        if obsolete:
            raise ValueError(
                "obsolete planner measurement settings are refused; use model "
                "coverage_complete and atomic declarations: " + ", ".join(sorted(obsolete))
            )
        if "planner_provider_id" not in value:
            raise ValueError(
                f"{CODE_ROLE_MISSING}: requirement_planner.planner_provider_id comes from "
                "vlm_role_backends.edit_planner; declare vlm_backends and vlm_role_backends "
                "(and bind the edit_planner and audit roles) in the profile"
            )
        missing = set(cls.model_fields).difference(value)
        if missing:
            raise ValueError("requirement planner profile must declare every setting explicitly")
        return value

    @model_validator(mode="after")
    def validate_planner_provider(self) -> RequirementPlannerSettings:
        provider = self.planner_provider_id
        if (provider == PROVIDER_LOCAL) != (self.local_attempts is not None):
            raise ValueError(
                "requirement_planner.local_attempts is an integer exactly when the planner "
                "backend is local, and null otherwise"
            )
        if (provider == PROVIDER_GEMINI) != (self.gemini_planner is not None):
            raise ValueError(
                "requirement_planner.gemini_planner is a block exactly when the planner "
                "backend is gemini, and null otherwise"
            )
        if self.language_fields.mode == "required" and provider == PROVIDER_GEMINI:
            raise ValueError(
                "requirement_planner.language_fields.mode required has no Gemini acceptance "
                "evidence: bind edit_planner to another backend or set mode off"
            )
        if self.edit_fold_check.mode == "cross_check":
            if provider == PROVIDER_GEMINI:
                raise ValueError(
                    "requirement_planner.edit_fold_check.mode cross_check needs a local or "
                    "Claude primary planner: the Gemini planner cannot answer the order check"
                )
            if self.edit_fold_check.timeout_seconds >= self.request_timeout_seconds:
                raise ValueError(
                    "requirement_planner.edit_fold_check.timeout_seconds must be smaller than "
                    "the planner request_timeout_seconds"
                )
        return self

    @model_validator(mode="after")
    def validate_capture_directories_are_apart(self) -> RequirementPlannerSettings:
        # A record of one capture must never overwrite, or be mistaken for, another capture's.
        captures = (
            (
                "schema_failure_capture.directory",
                _directory_parts(self.schema_failure_capture.directory),
            ),
            (
                "audit_failure_capture.directory",
                _directory_parts(self.audit_failure_capture.directory),
            ),
            (
                "count_reader_failure_capture.directory",
                _directory_parts(self.count_reader_failure_capture.directory),
            ),
        )
        for index, (left_key, left_parts) in enumerate(captures):
            for right_key, right_parts in captures[index + 1 :]:
                if parts_overlap(left_parts, right_parts):
                    raise ValueError(
                        f"requirement_planner.{right_key} and "
                        f"{left_key} must not be equal or nested"
                    )
        return self

    @model_validator(mode="after")
    def cleanup_fits_absolute_deadline(self) -> RequirementPlannerSettings:
        if self.cleanup_timeout_seconds >= self.request_timeout_seconds:
            raise ValueError("planner cleanup timeout must be smaller than its absolute deadline")
        return self


# Protocol-bound: the Gemini Developer API limit for one request with inline data. Google writes
# "20MB" without saying MB or MiB, so the stricter reading (decimal, 20,000,000 bytes) fails closed.
GEMINI_INLINE_REQUEST_BYTE_LIMIT = 20_000_000
VlmDiagnosticStageProvider = Literal["configured_vision", "gemini_diagnostic"]
# Protocol-bound: the VLM stages a diagnostic arm can serve, in pipeline order.
VLM_DIAGNOSTIC_STAGES: tuple[VlmStageRole, ...] = ("planner", "audit", "verification")


class VlmDiagnosticStageProviders(FrozenConfigModel):
    """Per-stage provider selection for the evaluation-only diagnostic arm."""

    planner: VlmDiagnosticStageProvider
    audit: VlmDiagnosticStageProvider
    verification: VlmDiagnosticStageProvider

    @model_validator(mode="before")
    @classmethod
    def require_explicit_profile(cls, value: object) -> object:
        if isinstance(value, Mapping) and set(cls.model_fields).difference(value):
            raise ValueError("diagnostic stage providers must name every stage explicitly")
        return value

    def gemini_stages(self) -> tuple[VlmStageRole, ...]:
        """Return the stages routed to the Gemini diagnostic, in pipeline order."""

        return tuple(
            stage for stage in VLM_DIAGNOSTIC_STAGES if getattr(self, stage) == "gemini_diagnostic"
        )

    def provider_for(self, stage: VlmStageRole) -> VlmDiagnosticStageProvider:
        """Return one stage's configured provider; an unknown stage is a caller defect."""

        if stage not in VLM_DIAGNOSTIC_STAGES:
            raise ValueError("stage is not a diagnostic VLM stage")
        return cast(VlmDiagnosticStageProvider, getattr(self, stage))


class VlmDiagnosticSettings(SqliteSettings):
    """Evaluation-only Gemini diagnostic arm for the Qwen VLM stages (R2 WP9).

    It sends the Qwen stage prompts, images and schemas to a third-party provider
    under a durable paid-call cap. It is diagnostic evidence, never a production
    fallback: it does not change the configured production planner backend.
    """

    enabled: StrictBool
    purpose: Literal["evaluation_only"]
    data_boundary: Literal["third_party"]
    # A registry key (``method_registry``): the one diagnostic client in this build.
    provider: DiagnosticProvider
    # Valid iff approved AND reviewed as a text model (checked on the runtime settings).
    model: StrictStr
    thinking_level: Literal["minimal", "low", "medium", "high"]
    api_key_file: str = Field(min_length=1)
    # The user's paid-call cap (decisions 18, 47, 48 approved 25); required, no source ceiling
    # beyond the ledger's storage bound (decisions 314(1), 315; R-254). ``null`` is no cap: every
    # call is still counted (decisions 457, 461).
    max_paid_calls: CallLimit
    # Counted retries after a recorded 429 (decision 319(7)); ``max_attempts_per_call`` states
    # the same budget as paid dispatches per logical call and must equal 1 + transport_retries.
    # Artifact-bound: both fields stop at the SQLite INTEGER storage limit of the ledger count.
    transport_retries: StrictInt = Field(ge=0, le=GEMINI_CALL_LIMIT_STORAGE_BOUND)
    max_attempts_per_call: StrictInt = Field(ge=1, le=GEMINI_CALL_LIMIT_STORAGE_BOUND)
    call_ledger_path: str = Field(min_length=1)
    ledger_busy_timeout_ms: StrictInt = Field(ge=1)
    request_timeout_seconds: StrictFloat = Field(gt=0, allow_inf_nan=False)
    max_response_bytes: StrictInt = Field(ge=1)
    max_output_tokens: StrictInt = Field(ge=1)
    max_total_image_bytes: StrictInt = Field(ge=1, le=GEMINI_INLINE_REQUEST_BYTE_LIMIT)
    sampling_temperature: StrictFloat | None = Field(ge=0.0, le=2.0)
    response_format_mode: Literal["provider_json_schema", "prompt_only"]
    # Decision 479: whether the SDK client honours HTTP(S)_PROXY, SSL_CERT_FILE and similar (see
    # ``GeminiEditorSettings.trust_env``). Required, no default.
    trust_env: StrictBool
    evidence_directory: str = Field(min_length=1)
    stage_routes: VlmDiagnosticStageProviders

    @model_validator(mode="before")
    @classmethod
    def require_explicit_profile(cls, value: object) -> object:
        if isinstance(value, Mapping) and "stage_providers" in value:
            raise ValueError("legacy stage_providers is refused; migrate to stage_routes")
        if isinstance(value, Mapping) and set(cls.model_fields).difference(value):
            raise ValueError("VLM diagnostic profile must declare every setting explicitly")
        return value

    @field_validator("api_key_file")
    @classmethod
    def require_secret_child(cls, value: str) -> str:
        _require_direct_secret_child(value, "VLM diagnostic API key file")
        return value

    @field_validator("model")
    @classmethod
    def require_reviewed_text_model(cls, value: str) -> str:
        require_reviewed_gemini_model(
            value,
            approved=GEMINI_REVIEWED_MODELS,
            kind=GeminiModelKind.TEXT,
            what="vlm_diagnostic.model",
        )
        return value

    @model_validator(mode="after")
    def stage_routing_matches_switch(self) -> VlmDiagnosticSettings:
        if self.max_attempts_per_call != self.transport_retries + 1:
            raise ValueError(
                "the VLM diagnostic max_attempts_per_call must equal 1 + transport_retries"
            )
        if not admits(self.max_attempts_per_call, self.max_paid_calls):
            raise ValueError(
                "the VLM diagnostic max_paid_calls cannot cover one call with its retries"
            )
        routed = self.stage_routes.gemini_stages()
        if self.enabled and not routed:
            raise ValueError("an enabled VLM diagnostic must route at least one stage to Gemini")
        if not self.enabled and routed:
            raise ValueError(
                "a disabled VLM diagnostic must route every stage to configured_vision"
            )
        return self


class KnowledgeImportSettings(FrozenConfigModel):
    max_jsonl_bytes: StrictInt = Field(gt=0)
    max_line_bytes: StrictInt = Field(gt=0)
    max_records: StrictInt = Field(gt=0)
    max_archive_bytes: StrictInt = Field(gt=0)
    max_archive_members: StrictInt = Field(gt=0)
    max_archive_uncompressed_bytes: StrictInt = Field(gt=0)
    max_asset_bytes: StrictInt = Field(gt=0)
    max_total_asset_bytes: StrictInt = Field(gt=0)
    max_compression_ratio: StrictFloat = Field(ge=1.0, allow_inf_nan=False)
    max_image_pixels: StrictInt = Field(gt=0)
    allowed_media_types: tuple[str, ...] = Field(
        min_length=1, max_length=len(KNOWLEDGE_IMPORT_MEDIA_TYPES)
    )

    @field_validator("allowed_media_types")
    @classmethod
    def validate_media_types(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if len(value) != len(set(value)):
            raise ValueError("knowledge import media types must be unique")
        if set(value).difference(KNOWLEDGE_IMPORT_MEDIA_TYPES):
            raise ValueError(
                "knowledge import media types require an implemented structural validator"
            )
        return value


class KnowledgeStoreSettings(SqliteSettings):
    database_path: str
    blob_root: str
    busy_timeout_ms: StrictInt = Field(gt=0)
    max_records_per_transaction: StrictInt = Field(gt=0)
    max_read_records: StrictInt = Field(gt=0, le=SQLITE_COUNT_LIMIT_MAX)
    scan_page_rows: StrictInt = Field(gt=0)
    scan_page_bytes: StrictInt = Field(gt=0)
    scan_timeout_seconds: StrictFloat = Field(gt=0.0, allow_inf_nan=False)
    max_read_connections: StrictInt = Field(ge=2)
    max_write_connections: StrictInt = Field(ge=1)
    # safety-bound (R3 Batch 6, decision 315): a failed import never deletes a committed blob.
    # Blobs are content-addressed and shared across records, and the evidence digests and audit
    # events name them by hash, so retention is an integrity invariant and not a profile choice
    # (the former ``failed_import_blob_policy`` key admitted one value and is refused by name).


EMBEDDING_REMOVED_RESOURCE_KEYS: Final[Mapping[str, str]] = MappingProxyType(
    {
        "device_ids": "resources.device and resources.gpu_ids",
        "worker_count": "resources.workers_per_gpu",
        "max_ram_bytes": "resources.ram_budget_bytes",
        "max_vram_bytes_per_worker": "resources.gpu_vram_budget_bytes per GPU id",
        "unload_when_idle": "resources.lifecycle.unload",
        "idle_timeout_seconds": "resources.lifecycle.idle_timeout_seconds",
        "gpu_sharing": "resources.share and the gpu_lease block",
    }
)


class KnowledgeEmbeddingSettings(FrozenConfigModel):
    provider: Literal["managed_local", "openai_embeddings"]
    # R3-E2 (decision 160): the approved family; every shipped profile says qwen3_embedding.
    family: EmbeddingFamily
    mistral_manifest_path: str | None = Field(default=None, exclude_if=lambda v: v is None)
    mistral_image: MistralImageSettings | None = Field(default=None, exclude_if=lambda v: v is None)
    mistral_oom_split_limit: StrictInt | None = Field(
        default=None, ge=0, exclude_if=lambda v: v is None
    )
    mistral_role_parity_atol: StrictFloat | None = Field(
        default=None, ge=0, allow_inf_nan=False, exclude_if=lambda v: v is None
    )
    model: str
    dimensions: StrictInt = Field(ge=1)
    # Qwen and Qwen3-VL query instruction; null for embeddinggemma2 and for server-owned prompts.
    instruction: str | None = Field(min_length=1)
    # embeddinggemma2 prompt names from closed sets; the strings are read from the
    # verified snapshot (artifact-bound). Null for qwen3_embedding and external services.
    query_prompt_name: str | None = Field(max_length=64)
    document_prompt_name: str | None = Field(max_length=64)
    # Served input modalities: text, plus image for a managed embeddinggemma2 service.
    modalities: tuple[str, ...] = Field(min_length=1, max_length=len(get_args(EmbeddingModality)))
    image_max_soft_tokens: StrictInt | None
    max_images_per_input: StrictInt | None
    max_image_bytes: StrictInt | None
    max_image_pixels: StrictInt | None
    allowed_image_media_types: tuple[str, ...] = Field(max_length=len(EMBEDDING_IMAGE_MEDIA_TYPES))
    # External only: who applies the prompts, the client (Qwen envelope, third-party
    # server) or the server (our embed-serve, by the input-kind header). Null when managed.
    prompt_owner: Literal["client", "server"] | None
    max_batch_inputs: StrictInt = Field(ge=1)
    max_concurrent_requests: StrictInt = Field(ge=2)
    max_queue_requests: StrictInt = Field(ge=2)
    max_input_characters: StrictInt = Field(ge=1)
    max_total_characters: StrictInt = Field(ge=1)
    request_timeout_seconds: StrictFloat = Field(gt=0.0, allow_inf_nan=False)
    close_timeout_seconds: StrictFloat = Field(gt=0.0, allow_inf_nan=False)
    revision: str | None
    snapshot_path: str | None
    # No ``allow_download`` key: a served embedding model always loads offline from the verified
    # snapshot (safety-bound, section 6; ``knowledge_runtime.build_managed_embedding_settings``
    # passes ``False``); acquisition is the explicit ``embedding-bootstrap`` command.
    dtype: Literal["float32", "float16", "bfloat16"] | None
    # Required key with no default (G9b, decision 315): the matmul precision of a managed
    # embedding service is a deployment choice; every tracked profile declares it.
    allow_tf32: StrictBool
    attention_implementation: Literal["eager", "sdpa", "flash_attention_2"] | None
    max_length_tokens: StrictInt | None = Field(default=None, ge=1)
    backend_close_timeout_seconds: StrictFloat | None = Field(
        default=None, gt=0.0, allow_inf_nan=False
    )
    batch_window_seconds: StrictFloat | None = Field(default=None, ge=0.0, allow_inf_nan=False)
    idle_ram_tolerance_bytes: StrictInt | None = Field(default=None, ge=0)
    resource_probe_timeout_seconds: StrictFloat | None = Field(
        default=None, gt=0.0, allow_inf_nan=False
    )
    cache_path: str | None
    temp_path: str | None
    protocol_revision: Literal["openai-3.13.0"] | None
    backend_revision: str | None
    endpoint_route: Literal["/embeddings"] | None
    # R3-SERVICE-RESOURCES S3: the replicas of an external embedding service (``base_url`` is an
    # input alias for one URL; ``base_url: null`` or an empty list means a managed service).
    endpoints: tuple[EndpointEntry, ...]
    dispatch: DispatchSettings | None
    allow_remote_endpoint: StrictBool
    service_api_key_file: str | None
    # R2 WP12-A1 QA P1-1: explicit CA trust for this HTTPS binding (null: defaults).
    tls_ca_bundle_file: str | None
    capability_evidence_path: str | None
    capability_evidence_sha256: str | None
    # Protocol-bound wire value: the client decodes float vectors only (``openai_embeddings``),
    # so a second format needs a decoder, not a profile choice.
    encoding_format: Literal["float"] | None
    max_response_bytes: StrictInt | None = Field(default=None, ge=1)
    # External only (null when managed): the SDK retry count, a required profile value
    # (committed 0). ``KnowledgeSettings`` refuses a count whose (1 + n) x request timeout does
    # not fit the enclosing knowledge deadline.
    transport_retries: StrictInt | None = Field(ge=0)
    # ``input_kind_header_v1`` sends raw text plus the role header to this project's own
    # embed-serve, which applies the prompts (R3-E2 PM decision 1).
    backend_extension_policy: Literal["forbid", "input_kind_header_v1"] | None
    # Managed only (null for an external service): devices, workers, RAM, per-GPU VRAM budgets
    # and lifecycle (R-254); ``gpu_lease`` is required for a CUDA block and null otherwise.
    resources: ResourceSettings | None
    gpu_lease: GpuLeaseSettings | None

    @model_validator(mode="before")
    @classmethod
    def require_explicit_profile(cls, value: object) -> object:
        value = endpoint_alias_input(value, label="knowledge embedding")
        if not isinstance(value, Mapping):
            return value
        refuse_removed_resource_keys(value, EMBEDDING_REMOVED_RESOURCE_KEYS, "knowledge embedding")
        missing = (
            set(cls.model_fields)
            - set(value)
            - {
                "mistral_manifest_path",
                "mistral_image",
                "mistral_oom_split_limit",
                "mistral_role_parity_atol",
            }
        )
        if missing:
            raise ValueError("knowledge embedding profile must declare every setting explicitly")
        return value

    @property
    def base_url(self) -> str | None:
        """The one URL of a single-endpoint section; several are read from ``endpoints``."""
        return single_endpoint_url(self.endpoints, label="knowledge embedding")

    @property
    def device_ids(self) -> tuple[str, ...] | None:
        """Managed worker slots (``CUDA<n>`` per GPU or ``cpu``); ``None`` when external."""
        return None if self.resources is None else embedding_device_ids(self.resources)

    @property
    def worker_count(self) -> int | None:
        return None if self.resources is None else self.resources.worker_count

    @property
    def max_ram_bytes(self) -> int | None:
        return None if self.resources is None else self.resources.ram_budget_bytes

    @property
    def gpu_sharing(self) -> GpuSharingSettings | None:
        """The host lease view of ``resources`` + ``gpu_lease`` (``None`` for CPU/external)."""
        if self.resources is None:
            return None
        return gpu_sharing_view(self.resources, self.gpu_lease)

    def cuda_device_indices(self) -> tuple[int, ...]:
        """Return the CUDA indices of the managed workers."""
        return () if self.resources is None else tuple(self.resources.gpu_ids)

    @model_validator(mode="after")
    def validate_tls_ca_bundle(self) -> KnowledgeEmbeddingSettings:
        urls = endpoint_urls(self.endpoints) or (None,)
        for url in urls:
            validate_ca_bundle_setting(
                self.tls_ca_bundle_file, base_url=url, label="knowledge embedding"
            )
        return self

    @model_validator(mode="after")
    def validate_endpoint_block(self) -> KnowledgeEmbeddingSettings:
        check_dispatch_block(
            self.endpoints,
            self.dispatch,
            label="knowledge embedding",
            retry_class="pure_compute",
            max_endpoints=None,
            transport_retries=self.transport_retries,
            canonical=canonical_service_endpoint,
        )
        return self

    @model_validator(mode="after")
    def validate_provider(self) -> KnowledgeEmbeddingSettings:
        self._validate_mistral_settings()
        if self.provider != "managed_local" and self.allow_tf32:
            raise ValueError("only managed embedding selects local allow_tf32")
        managed = (
            self.revision,
            self.snapshot_path,
            self.resources,
            self.dtype,
            self.max_length_tokens,
            self.backend_close_timeout_seconds,
            self.batch_window_seconds,
            self.idle_ram_tolerance_bytes,
            self.resource_probe_timeout_seconds,
            self.cache_path,
            self.temp_path,
        )
        external = (
            self.protocol_revision,
            self.backend_revision,
            self.endpoint_route,
            self.endpoints or None,
            self.dispatch,
            self.service_api_key_file,
            self.capability_evidence_path,
            self.capability_evidence_sha256,
            self.encoding_format,
            self.max_response_bytes,
            self.transport_retries,
            self.backend_extension_policy,
            self.prompt_owner,
        )
        for name in (
            "request_timeout_seconds",
            "close_timeout_seconds",
            "backend_close_timeout_seconds",
            "batch_window_seconds",
            "resource_probe_timeout_seconds",
        ):
            value = getattr(self, name)
            if value is not None and not math.isfinite(value):
                raise ValueError(f"knowledge embedding {name} must be finite")
        if self.max_total_characters < self.max_input_characters:
            raise ValueError("embedding total character budget cannot be smaller than one input")
        if self.provider == "managed_local":
            if self.family != MISTRAL_EMBEDDING_FAMILY and self.attention_implementation is None:
                raise ValueError("managed embedding requires its attention implementation")
            if (self.model, self.revision) != approved_embedding_identity(self.family):
                raise ValueError("managed embedding identity must match the approved artifact")
            if any(value is None for value in managed):
                raise ValueError("managed embedding requires every local setting")
            if any(value is not None for value in external) or self.allow_remote_endpoint:
                raise ValueError("managed embedding cannot claim an external endpoint")
            assert self.resources is not None
            from .resources import validate_inprocess_embedding_precision

            validate_embedding_resources(self.resources)
            validate_inprocess_embedding_precision(self.allow_tf32, self.resources.worker_count)
            validate_resource_lease(
                self.resources,
                self.gpu_lease,
                deadline_seconds=self.request_timeout_seconds,
                label="managed embedding",
            )
            self._validate_family(managed=True)
            self._validate_image_decode_budget(self.resources)
            return self
        from image_correction.qwen_client import validate_base_url

        if any(
            value is not None for value in (*managed, self.attention_implementation, self.gpu_lease)
        ):
            raise ValueError("external embedding cannot claim managed model resources")
        if any(value is None for value in external):
            raise ValueError("external embedding requires every protocol setting")
        # Decision 426: a literal loopback IP needs no approval; every other host needs
        # ``allow_remote_endpoint`` plus HTTPS. The service key stays required either way
        # (decision 265), through the ``external`` tuple above.
        for url in endpoint_urls(self.endpoints):
            validate_base_url(url, allow_remote_endpoint=self.allow_remote_endpoint)
        validate_openai_model_identifier(self.model)
        assert self.backend_revision is not None
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}", self.backend_revision):
            raise ValueError("external embedding backend revision must be explicit and bounded")
        assert self.capability_evidence_sha256 is not None
        if not re.fullmatch(r"[0-9a-f]{64}", self.capability_evidence_sha256):
            raise ValueError("embedding capability evidence SHA-256 is invalid")
        self._validate_family(managed=False)
        return self

    def _validate_mistral_settings(self) -> None:
        if self.family != MISTRAL_EMBEDDING_FAMILY:
            if any(
                value is not None
                for value in (
                    self.mistral_manifest_path,
                    self.mistral_image,
                    self.mistral_oom_split_limit,
                    self.mistral_role_parity_atol,
                )
            ):
                raise ValueError("Mistral settings require the Mistral embedding family")
            return
        if (self.mistral_image is not None) != ("image" in self.modalities):
            raise ValueError("Mistral image settings must match the image modality")
        if self.provider == "managed_local":
            if self.mistral_manifest_path is None or self.mistral_role_parity_atol is not None:
                raise ValueError(
                    "managed Mistral requires a manifest and no client parity tolerance"
                )
            if self.attention_implementation is not None:
                raise ValueError("Mistral uses its artifact's attention implementation")
            if self.mistral_oom_split_limit is None:
                raise ValueError("managed Mistral requires an explicit OOM split limit")
            from .mistral_multimodal_embedding_artifacts import validate_mistral_manifest_path

            validate_mistral_manifest_path(self.mistral_manifest_path)
        elif (
            self.mistral_manifest_path is not None
            or self.mistral_oom_split_limit is not None
            or self.mistral_role_parity_atol is None
            or self.backend_revision != MISTRAL_EMBEDDING_REVISION
        ):
            raise ValueError("external Mistral requires its artifact revision and parity tolerance")

    def _validate_image_decode_budget(self, resources: ResourceSettings) -> None:
        """Bound the pixels of one decoded batch by the engine's own RAM budget.

        The pixel bound has no source ceiling (decision 457); the engine reads the image header
        before any decode, so a pixel bound the host cannot hold must be refused at load.
        """

        if "image" not in self.modalities:
            return
        assert self.max_image_pixels is not None
        decoded = EMBEDDING_DECODED_BYTES_PER_PIXEL * self.max_image_pixels * self.max_batch_inputs
        if self.mistral_image is not None:
            # The image processor stages RGB as float32 at the configured edge.
            decoded += (
                self.mistral_image.max_edge**2
                * EMBEDDING_DECODED_BYTES_PER_PIXEL
                * 4
                * self.max_batch_inputs
            )
        if decoded > resources.ram_budget_bytes:
            raise ValueError(
                "embedding max_image_pixels: one decoded batch of max_batch_inputs images "
                "exceeds resources.ram_budget_bytes"
            )

    def _validate_family(self, *, managed: bool) -> None:
        validate_embedding_family_contract(
            family=self.family,
            model=self.model,
            revision=self.revision,
            managed=managed,
            instruction=self.instruction,
            query_prompt_name=self.query_prompt_name,
            document_prompt_name=self.document_prompt_name,
            dimensions=self.dimensions,
            dtype=self.dtype,
            max_length_tokens=self.max_length_tokens,
            modalities=self.modalities,
            image_max_soft_tokens=self.image_max_soft_tokens,
            max_images_per_input=self.max_images_per_input,
            max_image_bytes=self.max_image_bytes,
            max_image_pixels=self.max_image_pixels,
            allowed_image_media_types=self.allowed_image_media_types,
            prompt_owner=self.prompt_owner,
            backend_extension_policy=self.backend_extension_policy,
        )


class StoreTransferReaderSettings(ReaderPolicySettings):
    """The index builder's required Reader 2 policy; no operational source defaults.

    A store batch has no unbound refusal path (a semantic refusal is a complete answer), so it
    carries no ``max_unbound_rereads`` and is never re-read.
    """

    max_envelope_bytes: StrictInt = Field(gt=0)

    @classmethod
    def from_consumer(
        cls, reader: ImageReaderSettings, *, max_envelope_bytes: int
    ) -> StoreTransferReaderSettings:
        return cls(
            **reader.model_dump(mode="python", exclude={"max_unbound_rereads"}),
            max_envelope_bytes=max_envelope_bytes,
        )


class KnowledgeIndexSettings(FrozenConfigModel):
    snapshot_path: str
    transfer_reader: StoreTransferReaderSettings
    # Decision 925: this identity can verify existing evidence without granting a reader transport.
    verification_reader_model_id: (
        Annotated[StrictStr, StringConstraints(strip_whitespace=False)] | None
    ) = Field(
        default=None, pattern=VLM_BACKEND_MODEL_ID_PATTERN, exclude_if=lambda value: value is None
    )
    build_timeout_seconds: StrictFloat = Field(gt=0.0, allow_inf_nan=False)
    max_snapshot_file_bytes: StrictInt = Field(gt=0)
    # Registry keys (``method_registry``): the implementation is a profile choice among the
    # registered ones; each profile names today's value.
    lexical_backend: LexicalBackend
    # Required, no default: the indexed text form changes retrieval quality and is bound
    # into the snapshot, the persisted manifest and the threshold-set digest (N076).
    text_projection: TextProjection
    # Required, no default (R3-KB-IMPORT): the FTS5 column layout and tokenizer, the per-column
    # BM25 weights (keys must equal the form's columns) and the uses each user-declared rights
    # class permits; all three are bound into the snapshot and the threshold-set digest.
    lexical_form: LexicalForm
    lexical_column_weights: dict[LexicalColumn, StrictFloat]
    rights_class_uses: dict[str, frozenset[RightsClassUse]]
    dense_backend: DenseBackend
    fusion_algorithm: FusionAlgorithm
    # Relative weights: the fusion divides by their sum (``validate_limits`` requires it finite
    # and positive), so a value above one is not out of domain (decision 315).
    lexical_weight: StrictFloat = Field(ge=0.0)
    dense_weight: StrictFloat = Field(ge=0.0)
    candidate_limit: StrictInt = Field(ge=20, le=SQLITE_COUNT_LIMIT_MAX)
    per_requirement_limit: StrictInt = Field(ge=1)
    max_query_characters: StrictInt = Field(ge=1)
    sqlite_timeout_seconds: StrictFloat = Field(gt=0.0, allow_inf_nan=False)

    @field_validator("rights_class_uses", mode="before")
    @classmethod
    def parse_class_uses(cls, value: object) -> object:
        return dict(parse_rights_class_uses(value))

    @field_serializer("rights_class_uses")
    def serialize_class_uses(self, value: dict[str, frozenset[RightsClassUse]]) -> object:
        """Sorted lists: a frozenset dumps in hash-seed order, which would make the runtime
        config digest differ between processes and a profile round trip unrepresentable."""

        return canonical_rights_class_uses(value)

    @model_validator(mode="after")
    def validate_limits(self) -> KnowledgeIndexSettings:
        validate_lexical_column_weights(self.lexical_form, self.lexical_column_weights)
        if not math.isfinite(self.build_timeout_seconds):
            raise ValueError("knowledge index build timeout must be finite")
        if not math.isfinite(self.lexical_weight + self.dense_weight):
            raise ValueError("knowledge index weights must be finite")
        if self.lexical_weight + self.dense_weight <= 0.0:
            raise ValueError("at least one knowledge index weight must be positive")
        if self.per_requirement_limit > self.candidate_limit:
            raise ValueError("per-requirement limit cannot exceed candidate limit")
        return self


class KnowledgeBundleSettings(FrozenConfigModel):
    contract_version: Literal["reference_bundle_v1"]
    max_entries: StrictInt = Field(ge=1)
    max_entries_per_requirement: StrictInt = Field(ge=1)
    cloud_projection_enabled: StrictBool
    require_cloud_retention_permission: StrictBool
    max_age_seconds: StrictInt = Field(ge=1)


class ManagedEmbeddingApiSettings(FrozenConfigModel):
    """Explicit HTTP boundary for the in-process managed embedding scheduler.

    The listener always runs one server process (``LISTENER_SERVER_WORKERS``, safety-bound:
    the admission queue and the scheduler are in-process state); ``server_workers`` is not a key.
    """

    enabled: StrictBool
    bind_host: str | None = Field(min_length=1)
    port: StrictInt | None = Field(default=None, ge=1, le=65_535)
    allow_remote_bind: StrictBool
    inbound_api_key_file: str | None
    tls: ServiceTlsSettings | None
    default_input_kind: Literal["query", "document"] | None
    max_request_bytes: StrictInt | None = Field(default=None, ge=1)
    max_response_bytes: StrictInt | None = Field(default=None, ge=1)
    max_concurrent_requests: StrictInt | None = Field(default=None, ge=2)
    request_timeout_seconds: StrictFloat | None = Field(default=None, gt=0.0, allow_inf_nan=False)
    cleanup_timeout_seconds: StrictFloat | None = Field(default=None, gt=0.0, allow_inf_nan=False)
    server_backlog: StrictInt | None = Field(default=None, ge=16)
    keep_alive_timeout_seconds: StrictInt | None = Field(default=None, ge=1)
    server_graceful_shutdown_seconds: StrictInt | None = Field(default=None, ge=1)
    access_log_enabled: StrictBool | None
    proxy_headers_enabled: StrictBool | None
    server_header_enabled: StrictBool | None

    @model_validator(mode="before")
    @classmethod
    def require_explicit_profile(cls, value: object) -> object:
        if not isinstance(value, Mapping):
            return value
        missing = set(cls.model_fields) - set(value)
        if missing:
            raise ValueError("managed embedding API profile must declare every setting")
        return value

    @model_validator(mode="after")
    def validate_boundary(self) -> ManagedEmbeddingApiSettings:
        operational = (
            self.bind_host,
            self.port,
            self.default_input_kind,
            self.max_request_bytes,
            self.max_response_bytes,
            self.max_concurrent_requests,
            self.request_timeout_seconds,
            self.cleanup_timeout_seconds,
            self.server_backlog,
            self.keep_alive_timeout_seconds,
            self.server_graceful_shutdown_seconds,
            self.access_log_enabled,
            self.proxy_headers_enabled,
            self.server_header_enabled,
            self.tls,
        )
        if not self.enabled:
            if (
                any(value is not None for value in operational)
                or self.allow_remote_bind
                or self.inbound_api_key_file is not None
            ):
                raise ValueError("disabled managed embedding API cannot claim server resources")
            return self
        if any(value is None for value in operational):
            raise ValueError("enabled managed embedding API requires every server setting")
        assert self.bind_host is not None
        assert self.tls is not None
        assert self.proxy_headers_enabled is not None
        validate_service_listener(
            label="embedding API",
            bind_host=self.bind_host,
            allow_remote_bind=self.allow_remote_bind,
            tls=self.tls,
            inbound_api_key_file=self.inbound_api_key_file,
            proxy_headers_enabled=self.proxy_headers_enabled,
        )
        assert self.request_timeout_seconds is not None
        assert self.cleanup_timeout_seconds is not None
        assert self.server_graceful_shutdown_seconds is not None
        if not math.isfinite(self.request_timeout_seconds) or not math.isfinite(
            self.cleanup_timeout_seconds
        ):
            raise ValueError("managed embedding API deadlines must be finite")
        if self.cleanup_timeout_seconds >= self.request_timeout_seconds:
            raise ValueError("embedding API cleanup deadline must be smaller than request deadline")
        if self.server_graceful_shutdown_seconds < self.cleanup_timeout_seconds:
            raise ValueError("embedding server shutdown must cover its cleanup deadline")
        return self


class EmbeddingServiceSettings(FrozenConfigModel):
    """Standalone embedding service section (R-255, decision 364): binding plus listener.

    ``engine`` is the managed binding (model, limits and ``resources``); knowledge reaches
    this service only through its external ``knowledge.embedding`` client binding.
    """

    engine: KnowledgeEmbeddingSettings
    api: ManagedEmbeddingApiSettings
    # R3-EMBED-PRELOAD (R-261): required, no default. True imports the family libraries (torch,
    # transformers, Auto* classes) before the listener binds, so the first request does not
    # spend its per-step deadline on the import; weights still load on demand and unload on
    # drain. False keeps the lazy import inside the first request (measured 11-56 s cold).
    preload_libraries_at_startup: StrictBool
    # R3-EMBED-PRIME (R-261): required, no default. A positive number runs one start-up
    # self-test inside the listener's own startup, before it answers /health: the backend loads
    # through the same lease and lifecycle path as a request, serves one tiny embed and (with a
    # zero idle timeout) unloads again, so the first real request no longer pays the checkpoint
    # hash and the first forward (measured ~40 s of a ~64 s cold request) and nothing stays
    # resident. The number is the deadline for that whole self-test in seconds; null disables
    # it. A failure or a timeout is a start-up failure with no lazy fallback.
    startup_priming_timeout_seconds: StrictFloat | None = Field(gt=0.0, allow_inf_nan=False)

    @model_validator(mode="after")
    def validate_service(self) -> EmbeddingServiceSettings:
        engine, api = self.engine, self.api
        if engine.provider != "managed_local":
            raise ValueError("an embedding service owns a managed_local binding")
        if not api.enabled:
            raise ValueError("an embedding service requires its enabled HTTP listener")
        assert api.max_concurrent_requests is not None
        assert api.request_timeout_seconds is not None
        assert api.max_request_bytes is not None
        if api.max_concurrent_requests > engine.max_concurrent_requests:
            raise ValueError("embedding HTTP admission exceeds scheduler concurrency")
        if api.request_timeout_seconds < engine.request_timeout_seconds:
            raise ValueError("embedding HTTP deadline cannot undercut inference deadline")
        if "image" in engine.modalities:
            assert engine.max_image_bytes is not None
            required = (
                base64_encoded_length(engine.max_image_bytes)
                + EMBEDDING_IMAGE_REQUEST_ENVELOPE_BYTES
            )
            if api.max_request_bytes < required:
                raise ValueError("embedding max_request_bytes cannot carry one maximum-size image")
        return self


class DinoApiSettings(FrozenConfigModel):
    """Standalone DINO listener; shared TLS and receiver-key policy."""

    bind_host: str = Field(min_length=1)
    port: StrictInt = Field(ge=1, le=65_535)
    allow_remote_bind: StrictBool
    inbound_api_key_file: str | None
    tls: ServiceTlsSettings
    max_request_bytes: StrictInt = Field(ge=1)
    max_response_bytes: StrictInt = Field(ge=1)
    max_concurrent_requests: StrictInt = Field(ge=2)
    cleanup_timeout_seconds: StrictFloat = Field(gt=0.0, allow_inf_nan=False)
    server_backlog: StrictInt = Field(ge=16)
    keep_alive_timeout_seconds: StrictInt = Field(ge=1)
    server_graceful_shutdown_seconds: StrictInt = Field(ge=1)
    access_log_enabled: StrictBool
    proxy_headers_enabled: StrictBool
    server_header_enabled: StrictBool

    @model_validator(mode="after")
    def validate_boundary(self) -> DinoApiSettings:
        validate_service_listener(
            label="DINO API",
            bind_host=self.bind_host,
            allow_remote_bind=self.allow_remote_bind,
            tls=self.tls,
            inbound_api_key_file=self.inbound_api_key_file,
            proxy_headers_enabled=self.proxy_headers_enabled,
        )
        if not math.isfinite(self.cleanup_timeout_seconds):
            raise ValueError("DINO cleanup timeout must be finite")
        if self.server_graceful_shutdown_seconds < self.cleanup_timeout_seconds:
            raise ValueError("DINO shutdown must cover cleanup")
        return self


DINO_REMOVED_RESOURCE_KEYS: Final[Mapping[str, str]] = MappingProxyType(
    {
        "device_ids": "resources.device and resources.gpu_ids",
        "worker_count": "resources.workers_per_gpu",
        "cpu_threads": "resources.cpu_threads",
        "max_ram_bytes": "resources.ram_budget_bytes",
        "max_vram_bytes_per_worker": "resources.gpu_vram_budget_bytes per GPU id",
        "gpu_sharing": "resources.share and the gpu_lease block",
    }
)

# DINO capability tables (R-254): the allocator-fraction cap, the allocator-zero proof and one
# worker per device slot are what the backend implements; a profile may only pick inside them.
# A CPU block has no GPU memory to prove, so it takes the one value that claims no allocator
# proof. ``budgeted`` (B2, PM answer Q2): the allocator-fraction cap bounds a co-resident
# worker. They live on the shared shape so a host set checks a DINO member's claim without
# importing any DINO module (qualified evidence scopes stay DINO-free).
DINO_CUDA_CAPABILITIES: Final = ResourceCapabilities(
    caps=frozenset({"allocator_fraction"}),
    shares=frozenset({"time_shared", "budgeted"}),
    unloads=frozenset({"on_drain"}),
    release_proofs=frozenset({"allocator_zero"}),
)
DINO_CPU_CAPABILITIES: Final = ResourceCapabilities(
    caps=frozenset({"none"}),
    shares=frozenset({"exclusive"}),
    unloads=frozenset({"on_drain"}),
    release_proofs=frozenset({"process_exit"}),
)


class DinoSettings(FrozenConfigModel):
    """Structural DINO profile DTO; semantic validation belongs to its owned loader."""

    family: Literal["dinov2", "dinov3"]
    model_variant: Literal[
        "small", "base", "large", "giant", "vits16", "vits16plus", "vitb16", "vitl16"
    ]
    model: str
    revision: str
    dimensions: StrictInt = Field(ge=1)
    # Artifact-bound: DINO checkpoints are image-only, so there is no modality choice.
    snapshot_path: str = Field(min_length=1)
    manifest_sha256: str
    dtype: Literal["float32", "bfloat16", "float16"]
    # float16 is admitted by its recorded drift evidence below, not by a restating flag.
    fp16_evidence_path: str | None
    fp16_evidence_sha256: str | None
    allow_tf32: StrictBool
    attention_implementation: Literal["eager", "sdpa", "flash_attention_2", "flex_attention"]
    pooling_mode: Literal["cls", "mean"]
    norm_epsilon: StrictFloat = Field(gt=0.0, allow_inf_nan=False)
    output_format: Literal["pooled", "patch_tokens"]
    preprocessing_mode: Literal["processor", "native"]
    rgb_mean: tuple[_FiniteFloat, _FiniteFloat, _FiniteFloat]
    rgb_std: tuple[_FiniteFloat, _FiniteFloat, _FiniteFloat]
    # Devices, workers, CPU threads, RAM and per-GPU VRAM budgets live in ``resources``; the
    # shape enforces the DINO capability tables above (one worker per device slot,
    # allocator-fraction cap, unload on drain with an allocator-zero proof).
    resources: ResourceSettings
    gpu_lease: GpuLeaseSettings | None
    # Deployment choices (decision 315; B2): required profile values with no source ceiling.
    # The owned loader refuses non-finite deadlines and windows.
    max_batch_size: StrictInt = Field(ge=1)
    batch_window_seconds: StrictFloat = Field(ge=0.0, allow_inf_nan=False)
    max_queue_depth: StrictInt = Field(ge=2)
    max_images_per_request: StrictInt = Field(ge=1)
    request_timeout_seconds: StrictFloat = Field(gt=0.0, allow_inf_nan=False)
    close_timeout_seconds: StrictFloat = Field(gt=0.0, allow_inf_nan=False)
    max_staging_bytes_per_worker: StrictInt = Field(ge=1)
    resource_probe_timeout_seconds: StrictFloat = Field(gt=0.0, allow_inf_nan=False)
    max_image_pixels: StrictInt = Field(ge=1)
    max_patch_tokens: StrictInt = Field(ge=1)
    max_image_bytes: StrictInt = Field(ge=1)
    allowed_image_media_types: tuple[Literal["image/png", "image/jpeg", "image/webp"], ...]
    cache_path: str = Field(min_length=1)
    temp_path: str = Field(min_length=1)
    api: DinoApiSettings

    @model_validator(mode="before")
    @classmethod
    def refuse_pre_resources_keys(cls, value: object) -> object:
        refuse_removed_resource_keys(value, DINO_REMOVED_RESOURCE_KEYS, "DINO")
        return value

    @model_validator(mode="after")
    def validate_resources(self) -> DinoSettings:
        """The resource claim rules, shared by the owned loader and host-set validation."""
        resources = self.resources
        # Every device slot runs one worker: the lease is one OS lock per GPU and the allocator
        # baseline is per device, so a second worker on a slot would deadlock or fail it.
        if resources.workers_per_gpu != 1:
            raise ValueError("DINO runs exactly one worker per device slot (workers_per_gpu 1)")
        cpu = resources.device == "cpu"
        check_capabilities(resources, DINO_CPU_CAPABILITIES if cpu else DINO_CUDA_CAPABILITIES)
        validate_resource_lease(
            resources,
            self.gpu_lease,
            deadline_seconds=self.request_timeout_seconds,
            label="DINO",
        )
        return self

    @property
    def device_ids(self) -> tuple[str, ...]:
        """Worker device slots: ``("cpu",)`` or ``cuda:<id>`` per configured GPU."""
        return tuple(f"cuda:{gpu}" for gpu in self.resources.gpu_ids) or ("cpu",)

    @property
    def worker_count(self) -> int:
        return self.resources.worker_count

    @property
    def cpu_threads(self) -> int:
        return self.resources.cpu_threads

    @property
    def max_ram_bytes(self) -> int:
        return self.resources.ram_budget_bytes

    @property
    def gpu_sharing(self) -> GpuSharingSettings | None:
        return gpu_sharing_view(self.resources, self.gpu_lease)

    def vram_budget_bytes(self, device: str) -> int:
        """The allocator budget of the worker on ``device`` (0 for the CPU slot)."""
        if device == "cpu":
            return 0
        return self.resources.gpu_vram_budget_bytes[int(device.split(":")[1])]


class OcrApiSettings(FrozenConfigModel):
    """Standalone OCR listener (``ocr-v1``); shared TLS and receiver-key policy.

    No deployment value is capped by a source constant (decision 315): limits are profile
    values and only the port range is a protocol bound.
    """

    bind_host: str = Field(min_length=1)
    port: StrictInt = Field(ge=1, le=65_535)
    allow_remote_bind: StrictBool
    inbound_api_key_file: str | None
    tls: ServiceTlsSettings
    max_request_bytes: StrictInt = Field(ge=1)
    max_response_bytes: StrictInt = Field(ge=1)
    max_concurrent_requests: StrictInt = Field(ge=2)
    cleanup_timeout_seconds: StrictFloat = Field(gt=0.0, allow_inf_nan=False)
    server_backlog: StrictInt = Field(ge=16)
    keep_alive_timeout_seconds: StrictInt = Field(ge=1)
    server_graceful_shutdown_seconds: StrictInt = Field(ge=1)
    access_log_enabled: StrictBool
    proxy_headers_enabled: StrictBool
    server_header_enabled: StrictBool

    @model_validator(mode="after")
    def validate_boundary(self) -> OcrApiSettings:
        validate_service_listener(
            label="OCR API",
            bind_host=self.bind_host,
            allow_remote_bind=self.allow_remote_bind,
            tls=self.tls,
            inbound_api_key_file=self.inbound_api_key_file,
            proxy_headers_enabled=self.proxy_headers_enabled,
        )
        if not math.isfinite(self.cleanup_timeout_seconds):
            raise ValueError("OCR cleanup timeout must be finite")
        if self.server_graceful_shutdown_seconds < self.cleanup_timeout_seconds:
            raise ValueError("OCR shutdown must cover cleanup")
        return self


class OcrSuryaSettings(FrozenConfigModel):
    """Surya inference values; the library's own defaults are not used."""

    detector_batch_size: StrictInt = Field(ge=1)
    recognition_batch_size: StrictInt = Field(ge=1)
    foundation_max_tokens: StrictInt = Field(ge=1)
    math_mode: StrictBool
    drop_repeated_text: StrictBool


class OcrPaddleSettings(FrozenConfigModel):
    """PaddleOCR-VL task and generation values."""

    task: Literal["ocr", "spotting", "table", "formula", "chart", "seal"]
    max_new_tokens: StrictInt = Field(ge=1)
    # Soft per-image decode deadline handed to ``generate(max_time=...)``.
    max_time_seconds: StrictFloat = Field(gt=0.0, allow_inf_nan=False)
    use_cache: StrictBool
    do_sample: StrictBool
    min_pixels: StrictInt = Field(ge=1)
    max_pixels: StrictInt = Field(ge=1)
    # Both sides below this many pixels: the image is upscaled 2x first (0 disables).
    spotting_upscale_threshold: StrictInt = Field(ge=0)


class OcrVlmSettings(FrozenConfigModel):
    """The configured VLM as an OCR reader: a client of an OpenAI-compatible VLM service.

    The OCR service holds no weights for this reader and never starts the VLM. The origin
    follows the project client rules (a loopback IP literal may use plain HTTP, every other
    host needs HTTPS and the explicit remote approval); ``api_key_file`` is the receiver's
    service key, a direct ``.secrets`` child, required for any non-loopback endpoint. There
    is no retry setting: a chat completion of unknown outcome is never repeated.
    """

    runtime: VlmRuntime
    base_url: str = Field(min_length=1)
    allow_remote_endpoint: StrictBool
    api_key_file: str | None
    tls_ca_bundle_file: str | None
    model_alias: str = Field(min_length=1)
    expected_upstream_model: Annotated[StrictStr, StringConstraints(strip_whitespace=False)]
    prompt: str = Field(min_length=1)
    # Sent on every request so a server launch default can never decide it.
    thinking: StrictBool
    temperature: StrictFloat = Field(ge=0.0)
    max_output_tokens: StrictInt = Field(ge=1)
    # The reply's ``bbox_2d`` values run 0..coordinate_scale across the image that was sent.
    coordinate_scale: StrictFloat = Field(gt=0.0)
    connect_timeout_seconds: StrictFloat = Field(gt=0.0, allow_inf_nan=False)
    call_timeout_seconds: StrictFloat = Field(gt=0.0, allow_inf_nan=False)
    max_response_bytes: StrictInt = Field(ge=1)

    @field_validator("api_key_file")
    @classmethod
    def require_secret_child(cls, value: str | None) -> str | None:
        if value is not None:
            _require_direct_secret_child(value, "OCR VLM API key file")
        return value

    @model_validator(mode="after")
    def validate_client(self) -> Self:
        from image_correction.ocr_identity import OCR_MODEL_ID_PATTERN

        if re.fullmatch(OCR_MODEL_ID_PATTERN, self.expected_upstream_model) is None:
            raise ValueError("OCR expected_upstream_model is invalid")
        normalized = validate_knowledge_client_url(
            self.base_url, allow_remote_endpoint=self.allow_remote_endpoint, label="OCR VLM"
        )
        if normalized != self.base_url:
            raise ValueError("OCR VLM base_url must be in canonical form")
        validate_ca_bundle_setting(self.tls_ca_bundle_file, base_url=self.base_url, label="OCR VLM")
        if not all(
            math.isfinite(value)
            for value in (
                self.temperature,
                self.coordinate_scale,
                self.connect_timeout_seconds,
                self.call_timeout_seconds,
            )
        ):
            raise ValueError("OCR VLM numeric values must be finite")
        if self.connect_timeout_seconds > self.call_timeout_seconds:
            raise ValueError("OCR VLM connect timeout cannot exceed the call timeout")
        from image_correction.qwen_client import endpoint_is_loopback

        if self.api_key_file is None and not endpoint_is_loopback(self.base_url):
            raise ValueError("a non-loopback OCR VLM endpoint requires its service key file")
        return self


OCR_REMOVED_RESOURCE_KEYS: Final[Mapping[str, str]] = MappingProxyType(
    {"gpu_sharing": "resources.share and the gpu_lease block"}
)


class OcrClaudeUsdSettings(FrozenConfigModel):
    """Reference the project profile that owns the shared monthly credit."""

    role: Literal["ocr_cloud"]
    owner_profile: Annotated[StrictStr, Field(min_length=1)]


class OcrCloudReaderSettings(SqliteSettings):
    """An explicit, finite OCR-only grant for one paid reader."""

    authorize_ocr_verification: StrictBool
    api_key_file: str = Field(min_length=1)
    expected_upstream_model: Annotated[StrictStr, StringConstraints(strip_whitespace=False)]
    prompt: str = Field(min_length=1)
    temperature: StrictFloat | None = Field(ge=0.0, allow_inf_nan=False)
    max_output_tokens: StrictInt = Field(ge=1)
    coordinate_scale: StrictFloat = Field(gt=0.0, allow_inf_nan=False)
    call_timeout_seconds: StrictFloat = Field(gt=0.0, allow_inf_nan=False)
    max_response_bytes: StrictInt = Field(ge=1)
    ledger_path: str = Field(min_length=1)
    claude_usd: OcrClaudeUsdSettings | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    window_id: str = Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9._-]{0,127}$")
    window_start: AwareDatetime
    window_end: AwareDatetime
    max_calls: StrictInt = Field(ge=1, le=SQLITE_COUNT_LIMIT_MAX)

    @model_validator(mode="after")
    def validate_grant(self) -> Self:
        from image_correction.ocr_identity import OCR_MODEL_ID_PATTERN

        _require_direct_secret_child(self.api_key_file, "OCR cloud API key file")
        if re.fullmatch(OCR_MODEL_ID_PATTERN, self.expected_upstream_model) is None:
            raise ValueError("OCR expected_upstream_model is invalid")
        if (
            self.window_start.utcoffset() != timedelta(0)
            or self.window_end.utcoffset() != timedelta(0)
            or self.window_start >= self.window_end
        ):
            raise ValueError("OCR call window must have increasing UTC bounds")
        path = PurePosixPath(self.ledger_path.replace("\\", "/"))
        if (
            path.parts[:1] != ("runs",)
            or len(path.parts) < 2
            or ".." in path.parts
            or ":" in self.ledger_path
        ):
            raise ValueError("OCR call ledger requires a project-local runs path")
        return self


class _OcrThreadCountError(ValueError):
    """Invalid OCR thread count for the native worker interface."""


class OcrSettings(FrozenConfigModel):
    """Structural OCR profile DTO; semantic validation belongs to its owned loader.

    The local readers (``surya``, ``paddleocr_vl``) need the worker fields (weights, venv,
    dtype, attention, frame limit, cache and temp paths and their own settings block); the
    ``vlm`` reader needs none of them and carries the ``vlm`` block instead. The owned
    loader refuses any mix.
    """

    reader: Literal["surya", "paddleocr_vl", "vlm", "gemini", "claude"]
    model: str = Field(min_length=1)
    revision: str = Field(min_length=1)
    weights_path: str | None = Field(min_length=1)
    venv_path: str | None = Field(min_length=1)
    dtype: Literal["float32", "bfloat16", "float16"] | None
    attention_implementation: Literal["eager", "sdpa"] | None
    surya: OcrSuryaSettings | None
    paddle: OcrPaddleSettings | None
    vlm: OcrVlmSettings | None
    cloud: OcrCloudReaderSettings | None = Field(default=None, exclude_if=lambda v: v is None)
    # Per-worker budget and reserve (decision 373, F-S1); the lease placement is the shared
    # ``gpu_lease`` block (F-S2), read through the ``gpu_sharing`` view.
    resources: ResourceSettings
    gpu_lease: GpuLeaseSettings | None
    max_long_side: StrictInt = Field(ge=1)
    exif_orientation: Literal["ignore", "apply"]
    # 8-bit channel values composited under any alpha channel (protocol-bound range).
    alpha_background: tuple[StrictInt, StrictInt, StrictInt]
    max_lines_per_image: StrictInt = Field(ge=1)
    max_images_per_request: StrictInt = Field(ge=1)
    max_image_pixels: StrictInt = Field(ge=1)
    max_image_bytes: StrictInt = Field(ge=1)
    allowed_image_media_types: tuple[Literal["image/png", "image/jpeg", "image/webp"], ...]
    max_queue_depth: StrictInt = Field(ge=1)
    batch_window_seconds: StrictFloat = Field(ge=0.0, allow_inf_nan=False)
    max_batch_images: StrictInt = Field(ge=1)
    request_timeout_seconds: StrictFloat = Field(gt=0.0, allow_inf_nan=False)
    worker_start_timeout_seconds: StrictFloat = Field(gt=0.0, allow_inf_nan=False)
    worker_close_timeout_seconds: StrictFloat = Field(gt=0.0, allow_inf_nan=False)
    worker_frame_max_bytes: StrictInt | None = Field(ge=1, le=WORKER_MAX_FRAME_BYTES)
    cache_path: str | None = Field(min_length=1)
    temp_path: str | None = Field(min_length=1)
    api: OcrApiSettings

    @field_validator("resources", mode="before")
    @classmethod
    def validate_native_thread_count(cls, value: object) -> object:
        # Validate the profile total before the OCR supervisor divides it among workers.
        if isinstance(value, ResourceSettings):
            threads = value.cpu_threads
        elif isinstance(value, Mapping) and "cpu_threads" in value:
            threads = value["cpu_threads"]
        else:
            return value
        if type(threads) is not int or not 1 <= threads <= INT32_MAX:
            raise _OcrThreadCountError(
                f"ocr.resources.cpu_threads must be an integer in [1, {INT32_MAX}]"
            )
        return value

    @model_validator(mode="before")
    @classmethod
    def refuse_pre_lease_keys(cls, value: object) -> object:
        refuse_removed_resource_keys(value, OCR_REMOVED_RESOURCE_KEYS, "OCR")
        return value

    @field_validator("alpha_background")
    @classmethod
    def channel_values(cls, value: tuple[int, int, int]) -> tuple[int, int, int]:
        if any(not 0 <= channel <= 255 for channel in value):
            raise ValueError("alpha_background channels must be 0-255")
        return value

    @property
    def gpu_sharing(self) -> GpuSharingSettings | None:
        """The lease view of ``resources`` + ``gpu_lease`` (``None`` on the CPU)."""
        return gpu_sharing_view(self.resources, self.gpu_lease)


class KnowledgeCurationLimits(FrozenConfigModel):
    # No source ceiling (decision 315): only ``knowledge_api`` reads this profile value.
    max_regions_per_asset: StrictInt = Field(ge=1)
    region_min_normalized_area: StrictFloat = Field(gt=0.0, le=1.0)
    max_region_links: StrictInt = Field(ge=1)
    max_conflict_members: StrictInt = Field(ge=2)
    max_conflict_summary_chars: StrictInt = Field(ge=1)
    max_conflict_payload_bytes: StrictInt = Field(ge=1)

    @field_validator("region_min_normalized_area")
    @classmethod
    def finite_area(cls, value: float) -> float:
        if not math.isfinite(value):
            raise ValueError("region minimum area must be finite")
        return value


class KnowledgeCuratorContextSettings(FrozenConfigModel):
    manifest_path: StrictStr = Field(min_length=1)
    manifest_sha256: StrictStr = Field(pattern=r"^[0-9a-f]{64}$")
    manifest_max_bytes: StrictInt = Field(gt=0)
    manifest_max_entries: StrictInt = Field(gt=0)
    receipt_ttl_seconds: StrictFloat = Field(gt=0, allow_inf_nan=False)
    receipt_max_entries: StrictInt = Field(gt=0)
    receipt_max_entries_per_actor: StrictInt = Field(gt=0)
    receipt_max_bytes: StrictInt = Field(gt=0)

    @field_validator("manifest_path")
    @classmethod
    def validate_manifest_path(cls, value: str) -> str:
        path = PurePosixPath(value)
        if (
            not path.parts
            or path.as_posix() != value
            or path.is_absolute()
            or {".secrets", ".."}.intersection(part.casefold() for part in path.parts)
            or any(
                part.endswith((" ", ".")) or PureWindowsPath(part).is_reserved()
                for part in path.parts
            )
            or any(char in value for char in '\\:*?"<>|\x00')
        ):
            raise ValueError("curator context manifest must name a project-relative artifact")
        return value

    @model_validator(mode="after")
    def validate_capacity(self) -> Self:
        if self.receipt_max_entries_per_actor > self.receipt_max_entries:
            raise ValueError("per-actor curator receipt capacity exceeds total capacity")
        return self


class KnowledgeApiSettings(FrozenConfigModel):
    # The listener always runs one server process (``LISTENER_SERVER_WORKERS``, safety-bound:
    # the admission queue, index builds and ledgers are in-process state); not a profile key.
    bind_host: str = Field(min_length=1)
    port: StrictInt = Field(ge=1, le=65_535)
    allow_remote_bind: StrictBool
    inbound_api_key_file: str | None
    tls: ServiceTlsSettings
    # No source count cap (decision 315): the origin list is the deployment's own set and each
    # entry is validated (``_validate_explicit_origins``: unique, canonical, no wildcard).
    allowed_origins: tuple[str, ...]
    trusted_gateway_required: StrictBool
    development_actor_id: str | None = Field(default=None, min_length=1, max_length=128)
    # The single curator identity a valid inbound key authenticates (R2 WP12-A1).
    gateway_actor_id: str | None = Field(min_length=1, max_length=128)
    max_request_bytes: StrictInt = Field(gt=0)
    max_response_bytes: StrictInt = Field(gt=0)
    max_concurrent_requests: StrictInt = Field(ge=2)
    request_timeout_seconds: StrictFloat = Field(gt=0.0, allow_inf_nan=False)
    cleanup_timeout_seconds: StrictFloat = Field(gt=0.0, allow_inf_nan=False)
    server_backlog: StrictInt = Field(ge=16)
    keep_alive_timeout_seconds: StrictInt = Field(ge=1)
    server_graceful_shutdown_seconds: StrictInt = Field(ge=1)
    access_log_enabled: StrictBool
    proxy_headers_enabled: StrictBool
    server_header_enabled: StrictBool
    record_scan_limit: StrictInt = Field(ge=1, le=SQLITE_COUNT_LIMIT_MAX)
    public_max_payload_bytes: StrictInt = Field(ge=1)
    public_request_timeout_ms: StrictInt = Field(ge=1)
    public_page_size: StrictInt = Field(ge=1)
    public_retrieval_default_limit: StrictInt = Field(ge=1)
    public_retrieval_max_limit: StrictInt = Field(ge=1)
    enable_asset_regions: StrictBool
    enable_conflicts: StrictBool
    curation_limits: KnowledgeCurationLimits
    enable_index: StrictBool
    enable_retrieval: StrictBool
    enable_bundles: StrictBool
    enable_audit_history: StrictBool
    curator_context: KnowledgeCuratorContextSettings | None

    @model_validator(mode="after")
    def validate_boundary(self) -> KnowledgeApiSettings:
        validate_service_listener(
            label="knowledge API",
            bind_host=self.bind_host,
            allow_remote_bind=self.allow_remote_bind,
            tls=self.tls,
            inbound_api_key_file=self.inbound_api_key_file,
            proxy_headers_enabled=self.proxy_headers_enabled,
        )
        _validate_gateway_identity(
            label="knowledge API",
            trusted_gateway_required=self.trusted_gateway_required,
            development_actor_id=self.development_actor_id,
            gateway_actor_id=self.gateway_actor_id,
            inbound_api_key_file=self.inbound_api_key_file,
            tls=self.tls,
        )
        if self.trusted_gateway_required and self.development_actor_id is not None:
            raise ValueError("trusted-gateway mode cannot mint a development curator identity")
        if self.development_actor_id is not None:
            if self.bind_host not in {"127.0.0.1", "::1"}:
                raise ValueError("development curator identity requires loopback bind")
            if (
                re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}", self.development_actor_id)
                is None
            ):
                raise ValueError("development curator identity is invalid")
        _validate_explicit_origins(
            self.allowed_origins,
            boundary_name="knowledge API",
            require_loopback=self.development_actor_id is not None,
        )
        if self.cleanup_timeout_seconds >= self.request_timeout_seconds:
            raise ValueError("knowledge API cleanup timeout must be smaller than its deadline")
        if self.server_graceful_shutdown_seconds < self.cleanup_timeout_seconds:
            raise ValueError("server shutdown must cover the API cleanup deadline")
        if self.public_max_payload_bytes > min(self.max_request_bytes, self.max_response_bytes):
            raise ValueError("public payload limit exceeds the API transport boundary")
        if self.curation_limits.max_conflict_payload_bytes > self.public_max_payload_bytes:
            raise ValueError("conflict payload limit exceeds the public payload boundary")
        if self.public_request_timeout_ms > self.request_timeout_seconds * 1_000:
            raise ValueError("public request timeout exceeds the API request deadline")
        if self.public_page_size > self.record_scan_limit:
            raise ValueError("public page size exceeds the configured record scan limit")
        if self.public_retrieval_default_limit > self.public_retrieval_max_limit:
            raise ValueError("public retrieval default exceeds its maximum")
        if len({self.enable_index, self.enable_retrieval, self.enable_bundles}) != 1:
            raise ValueError("index, retrieval and bundle capabilities must be enabled together")
        if self.curator_context is not None and not self.enable_retrieval:
            raise ValueError("curator context requires enabled retrieval and bundle routes")
        return self


class KnowledgeServicePrincipalSettings(FrozenConfigModel):
    """The scoped non-curator identity of the automatic-bundle route (R3-A2)."""

    api_key_file: str | None
    scopes: tuple[str, ...] = Field(min_length=1, max_length=len(KNOWLEDGE_AUTO_BUNDLE_SCOPES))

    @model_validator(mode="before")
    @classmethod
    def require_explicit_profile(cls, value: object) -> object:
        if not isinstance(value, Mapping):
            return value
        if set(cls.model_fields) - set(value):
            raise ValueError("knowledge service principal must declare every setting explicitly")
        return value

    @field_validator("api_key_file")
    @classmethod
    def require_secret_child(cls, value: str | None) -> str | None:
        if value is not None:
            _require_direct_secret_child(value, "knowledge service principal API key file")
        return value

    @field_validator("scopes")
    @classmethod
    def validate_scopes(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if len(value) != len(set(value)):
            raise ValueError("knowledge service principal scopes must be unique")
        if set(value).difference(KNOWLEDGE_AUTO_BUNDLE_SCOPES):
            raise ValueError("knowledge service principal scope is not a protocol scope")
        return value


class KnowledgeAutoBundleBlobSettings(FrozenConfigModel):
    """Bounds of the service-scoped reference blob route (R3-A2)."""

    max_blob_bytes: StrictInt = Field(ge=1)
    allowed_media_types: tuple[str, ...] = Field(
        min_length=1, max_length=len(KNOWLEDGE_AUTO_BUNDLE_MEDIA_TYPES)
    )

    @model_validator(mode="before")
    @classmethod
    def require_explicit_profile(cls, value: object) -> object:
        if not isinstance(value, Mapping):
            return value
        if set(cls.model_fields) - set(value):
            raise ValueError("knowledge auto-bundle blob profile must declare every setting")
        return value

    @field_validator("allowed_media_types")
    @classmethod
    def validate_media_types(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if len(value) != len(set(value)):
            raise ValueError("knowledge auto-bundle blob media types must be unique")
        if set(value).difference(KNOWLEDGE_AUTO_BUNDLE_MEDIA_TYPES):
            raise ValueError("knowledge auto-bundle blob media type has no raster decode check")
        return value


class KnowledgeAutoBundleSettings(FrozenConfigModel):
    """Service-side thresholds and limits of the automatic multi-keyword bundle (R3-A2).

    Clients never supply these values; the service binds them into each bundle as the
    threshold-set digest. ``min_dense_cosine`` is a raw cosine in [-1, 1].
    """

    enabled: StrictBool
    min_dense_cosine: StrictFloat = Field(ge=-1.0, le=1.0)
    per_keyword_max_references: StrictInt = Field(ge=1)
    max_keywords: StrictInt = Field(ge=1)
    max_age_seconds: StrictInt = Field(ge=1)
    min_rights_validity_seconds: StrictInt = Field(ge=0)
    # Headroom both lifetimes above must keep over the longest job deadline they protect
    # (``RuntimeSettings.validate_auto_bundle_outlives_job_deadlines``). At least 1 because a
    # lifetime equal to the horizon is already dropped (``expires_at <= horizon``).
    deadline_margin_seconds: StrictInt = Field(ge=1)
    # One scoped identity per consumer (GEN-RETRIEVAL): a bundle is owned by the
    # principal that created it and is served to that principal only.
    principals: dict[str, KnowledgeServicePrincipalSettings]
    blobs: KnowledgeAutoBundleBlobSettings

    @model_validator(mode="before")
    @classmethod
    def require_explicit_profile(cls, value: object) -> object:
        if not isinstance(value, Mapping):
            return value
        if "service_principal" in value:
            raise ValueError(
                "knowledge.auto_bundle.service_principal was replaced by "
                "knowledge.auto_bundle.principals.correction_retrieval"
            )
        if set(cls.model_fields) - set(value):
            raise ValueError("knowledge auto-bundle profile must declare every setting explicitly")
        return value

    @field_validator("principals")
    @classmethod
    def validate_principal_ids(
        cls, value: dict[str, KnowledgeServicePrincipalSettings]
    ) -> dict[str, KnowledgeServicePrincipalSettings]:
        # Fail-closed allowlist: only a known id may hold a key, and correction always exists.
        if set(value).difference(KNOWLEDGE_SERVICE_PRINCIPAL_IDS):
            raise ValueError("knowledge auto-bundle principal id is not a protocol principal")
        if KNOWLEDGE_SERVICE_PRINCIPAL_IDS[0] not in value:
            raise ValueError("knowledge auto-bundle principals must declare correction_retrieval")
        return value

    @model_validator(mode="after")
    def validate_switch(self) -> KnowledgeAutoBundleSettings:
        if not math.isfinite(self.min_dense_cosine):
            raise ValueError("knowledge auto-bundle min_dense_cosine must be finite")
        keys = [item.api_key_file for item in self.principals.values()]
        if self.enabled and any(key is None for key in keys):
            raise ValueError("an enabled knowledge auto-bundle route requires a service key file")
        if not self.enabled and any(key is not None for key in keys):
            raise ValueError("a disabled knowledge auto-bundle route cannot claim a service key")
        normalized = [
            PurePosixPath(str(key).replace("\\", "/").removeprefix("./")).as_posix().casefold()
            for key in keys
            if key is not None
        ]
        if len(normalized) != len(set(normalized)):
            raise ValueError("knowledge auto-bundle principals cannot share one key file")
        return self


# Protocol-bound vocabularies of the concept-retrieval stack (R3-CONCEPT-WIRING). Config cannot
# import the stack modules (their imports reach this module), so a unit test compares each
# literal with the stack's own ``get_args`` and refuses drift.


class ConceptWindowSettings(FrozenConfigModel):
    """Resource limit on explicitly model-quoted mentions, independent of words/scripts."""

    max_windows: StrictInt = Field(ge=1)

    @model_validator(mode="before")
    @classmethod
    def refuse_retired_windows(cls, value: object) -> object:
        if isinstance(value, Mapping) and set(value) & {
            "max_words",
            "max_unspaced_characters",
            "include_whole_prompt",
        }:
            raise ValueError("keyword-window settings are retired; model quotes define mentions")
        return value


class ConceptChannelSettings(FrozenConfigModel):
    """The dense and lexical channels and their reciprocal-rank fusion."""

    per_channel_limit: StrictInt = Field(ge=1)
    rrf_k: StrictInt = Field(ge=1)
    dense_weight: StrictFloat = Field(ge=0.0, allow_inf_nan=False)
    lexical_weight: StrictFloat = Field(ge=0.0, allow_inf_nan=False)

    @model_validator(mode="before")
    @classmethod
    def refuse_retired_lexical_input(cls, value: object) -> object:
        if isinstance(value, Mapping) and "lexical_input" in value:
            raise ValueError("lexical_input is retired; only model-quoted queries are executed")
        return value

    @model_validator(mode="after")
    def validate_weights(self) -> Self:
        if self.dense_weight <= 0.0 and self.lexical_weight <= 0.0:
            raise ValueError("at least one concept channel weight must be positive")
        return self


class ConceptPoolSettings(FrozenConfigModel):
    """The reranked pool: the fused top, the added groups and the prompt scoring."""

    fused_pool_size: StrictInt = Field(ge=1)
    whole_prompt_pool_size: StrictInt = Field(ge=0)
    restored_pool_size: StrictInt = Field(ge=0)
    restored_prompt_scoring: ConceptRestoredScoring

    @property
    def documents(self) -> int:
        """The most documents one reranker call can carry."""

        return self.fused_pool_size + self.whole_prompt_pool_size + self.restored_pool_size


class KnowledgeConceptRetrievalSettings(FrozenConfigModel):
    """R3-CONCEPT-WIRING: the knowledge service's concept-retrieval route (null: no route).

    The route hosts the fit-measured retrieval stack (decisions 387 and 403) over a catalogue of
    the store's concepts. Every value is a profile value (decision 315): the window, channel and
    pool numbers are the A0 fit's, ``sent_concepts`` is how many concepts one call may hand to the
    merged VLM, and the deadlines, admission and bounds belong to this host. The embedder is the
    external ``embed-serve`` bound by ``knowledge.embedding``; the reranker and the diacritics
    restorer are members of the pool named by ``model_pool_profile`` (loaded on demand under the
    host GPU lease, kept only by an approved warm profile).
    """

    windows: ConceptWindowSettings
    channels: ConceptChannelSettings
    pool: ConceptPoolSettings
    sent_concepts: StrictInt = Field(ge=1)
    model_pool_profile: str = Field(min_length=1)
    catalogue_directory: str = Field(min_length=1)
    max_prompt_characters: StrictInt = Field(ge=1, le=MAX_WIRE_TEXT_CHARACTERS)
    retrieval_seconds: StrictFloat = Field(gt=0.0, allow_inf_nan=False)
    catalogue_build_seconds: StrictFloat = Field(gt=0.0, allow_inf_nan=False)
    max_concurrent_requests: StrictInt = Field(ge=1)
    max_queue_requests: StrictInt = Field(ge=0)

    @model_validator(mode="before")
    @classmethod
    def require_explicit_profile(cls, value: object) -> object:
        if not isinstance(value, Mapping):
            return value
        if set(cls.model_fields) - set(value):
            raise ValueError("knowledge.concept_retrieval must declare every setting explicitly")
        return value

    @field_validator("model_pool_profile", "catalogue_directory")
    @classmethod
    def validate_relative_path(cls, value: str) -> str:
        path = PurePosixPath(value.replace("\\", "/"))
        if path.is_absolute() or ".." in path.parts or re.match(r"^[A-Za-z]:", value):
            raise ValueError("concept retrieval paths must be relative project paths")
        return value

    @model_validator(mode="after")
    def validate_counts(self) -> Self:
        if self.sent_concepts > self.pool.documents:
            raise ValueError("sent_concepts exceeds the pool the reranker scores")
        return self


class KnowledgeConceptPoolSettings(FrozenConfigModel):
    """R3-ROUTE-A W1: the knowledge service's concept-pool route (null: no route).

    The route serves the measured route-A pool (decisions 434, 435, 440): a concept scores by the
    best cosine of the query over its label vector and its label-plus-first-sentence vector, and
    the pool is the top ``k`` concepts scoring at least ``t``. Experimental: every committed
    profile keeps this null and an overlay turns it on. Every value is a profile value (decision
    315); the embedder is the external ``embed-serve`` bound by ``knowledge.embedding``, and the
    diacritics restorer, when ``restoration`` is on, is a member of the model pool named by
    ``model_pool_profile`` (loaded on demand under the host GPU lease).
    """

    k: StrictInt = Field(ge=1)
    t: StrictFloat = Field(ge=-1.0, le=1.0, allow_inf_nan=False)
    restoration: StrictBool
    restored_prompt_scoring: ConceptRestoredScoring | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    # The first sentence of a concept description is cut at a word boundary above this length.
    description_max_characters: StrictInt = Field(ge=1)
    # Null exactly when ``restoration`` is off (no model pool is composed then).
    model_pool_profile: str | None = Field(min_length=1)
    # protocol-bound: the wire text ceiling ``concept_pool_contracts`` (the same limit as above).
    max_prompt_characters: StrictInt = Field(ge=1, le=MAX_WIRE_TEXT_CHARACTERS)
    # The whole of one request, the wait for a running catalogue build included.
    pool_seconds: StrictFloat = Field(gt=0.0, allow_inf_nan=False)
    # One attempt of a catalogue build. A failed attempt is repeated in the background
    # ``catalogue_build_retries`` times (0: never), ``catalogue_build_retry_delay_seconds`` apart,
    # and finished embedding batches are kept. After the last one the same delay is the shortest
    # time before a request may start one more attempt.
    catalogue_build_seconds: StrictFloat = Field(gt=0.0, allow_inf_nan=False)
    catalogue_build_retries: StrictInt = Field(ge=0)
    catalogue_build_retry_delay_seconds: StrictFloat = Field(gt=0.0, allow_inf_nan=False)
    max_concurrent_requests: StrictInt = Field(ge=1)
    max_queue_requests: StrictInt = Field(ge=0)
    # How long and how many pool results the service remembers for a request-v3 binding.
    binding_ttl_seconds: StrictFloat = Field(gt=0.0, allow_inf_nan=False)
    binding_max_entries: StrictInt = Field(ge=1)
    # KNOWPRIME (R-261): required, no default. A positive number runs one start-up self-test of
    # the diacritics restorer inside the listener's own startup, before it answers /health: load
    # under the pool's host lease, one generation, and the unload the pool profile asks for. The
    # first request then no longer pays the library imports. The number is the deadline of
    # the whole self-test in seconds; a failure or a timeout is a start-up failure. Null: off.
    restorer_priming_timeout_seconds: StrictFloat | None = Field(gt=0.0, allow_inf_nan=False)

    @model_validator(mode="before")
    @classmethod
    def require_explicit_profile(cls, value: object) -> object:
        if not isinstance(value, Mapping):
            return value
        if set(cls.model_fields) - set(value) - {"restored_prompt_scoring"}:
            raise ValueError("knowledge.concept_pool must declare every setting explicitly")
        return value

    @field_validator("model_pool_profile")
    @classmethod
    def validate_relative_path(cls, value: str | None) -> str | None:
        if value is None:
            return value
        path = PurePosixPath(value.replace("\\", "/"))
        if path.is_absolute() or ".." in path.parts or re.match(r"^[A-Za-z]:", value):
            raise ValueError("concept pool paths must be relative project paths")
        return value

    @model_validator(mode="after")
    def validate_restorer(self) -> Self:
        if self.restoration != (self.restored_prompt_scoring is not None):
            raise ValueError(
                "concept_pool.restored_prompt_scoring is required with restoration on "
                "and must be absent or null with restoration off"
            )
        if self.restoration != (self.model_pool_profile is not None):
            raise ValueError(
                "concept_pool.model_pool_profile is set exactly when restoration is on"
            )
        if self.restorer_priming_timeout_seconds is not None and not self.restoration:
            raise ValueError(
                "concept_pool.restorer_priming_timeout_seconds primes a restorer; it needs "
                "restoration on"
            )
        return self


class KnowledgeImageChannelSettings(FrozenConfigModel):
    """The prompt-text to reference-image retrieval channel (decision 558).

    A present block turns the channel on; an explicit ``knowledge.image_channel: null`` keeps the
    text channel alone (the key itself is required). The channel embeds each indexed asset's
    pixels with the same embedding binding and merges its ranking with the text ranking by weighted
    reciprocal-rank fusion. Every value is a deployment choice, so each is declared; nothing is
    clamped here.
    """

    # How many best image hits join the fusion per keyword.
    top_k: StrictInt = Field(ge=1)
    # Raw query-to-image cosine an image-only hit needs to enter the candidate pool.
    min_cosine: StrictFloat = Field(ge=-1.0, le=1.0, allow_inf_nan=False)
    # Reciprocal-rank constant and the two channel weights of the fusion.
    rrf_k: StrictInt = Field(ge=1)
    text_weight: StrictFloat = Field(gt=0.0, allow_inf_nan=False)
    image_weight: StrictFloat = Field(gt=0.0, allow_inf_nan=False)
    # Cost bound of one index build: more eligible assets than this refuses the build.
    max_images_per_build: StrictInt = Field(ge=1)
    # The image bounds the knowledge service applies before it sends a reference to the
    # embedding service, which re-checks its own. An external provider cannot declare the image
    # modality in ``knowledge.embedding``, so the channel carries them. image_max_soft_tokens must
    # equal the served ``image_max_soft_tokens`` (the run identity does not echo it); it is bound
    # into the index digest, so another value rebuilds the image vectors.
    image_max_soft_tokens: StrictInt | None = Field(ge=1)
    max_image_bytes: StrictInt = Field(ge=1)
    max_image_pixels: StrictInt = Field(ge=1)
    allowed_media_types: tuple[str, ...] = Field(min_length=1)

    @model_validator(mode="before")
    @classmethod
    def require_explicit_profile(cls, value: object) -> object:
        if not isinstance(value, Mapping):
            return value
        if set(cls.model_fields) - set(value):
            raise ValueError("knowledge image channel profile must declare every setting")
        return value

    @model_validator(mode="after")
    def validate_weights(self) -> KnowledgeImageChannelSettings:
        if not math.isfinite(self.text_weight + self.image_weight):
            raise ValueError("knowledge image channel fusion weights must be finite")
        if (
            len(set(self.allowed_media_types)) != len(self.allowed_media_types)
            or not set(self.allowed_media_types) <= EMBEDDING_IMAGE_MEDIA_TYPES
        ):
            raise ValueError("knowledge image channel media types must be unique PNG, JPEG or WebP")
        return self


class KnowledgeSettings(FrozenConfigModel):
    enabled: StrictBool
    image_vectors: ImageVectorSettings | None
    reference_selection: ReferenceSelectionSettings | None
    store: KnowledgeStoreSettings
    import_limits: KnowledgeImportSettings
    embedding: KnowledgeEmbeddingSettings
    embedding_service: ManagedEmbeddingApiSettings
    index: KnowledgeIndexSettings
    bundle: KnowledgeBundleSettings
    api: KnowledgeApiSettings
    auto_bundle: KnowledgeAutoBundleSettings
    # The image channel (decision 558): a required key, so an absent key is refused (S23,
    # decisions 315, 457); an explicit null is off and is kept in dumps, so a dumped profile
    # still validates.
    image_channel: KnowledgeImageChannelSettings | None
    # The concept-retrieval route (absent or null: no route), omitted from dumps while null, so
    # the digest of every profile that keeps it null is unchanged and a dumped profile still
    # validates. Every tracked profile declares it (test_concept_wiring_config).
    concept_retrieval: KnowledgeConceptRetrievalSettings | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    # The concept-pool route of the experimental route A, with the same null rules.
    concept_pool: KnowledgeConceptPoolSettings | None = Field(
        default=None, exclude_if=lambda value: value is None
    )

    @model_validator(mode="before")
    @classmethod
    def require_explicit_profile(cls, value: object) -> object:
        if not isinstance(value, Mapping):
            return value
        optional = {"concept_retrieval", "concept_pool"}
        missing = set(cls.model_fields) - optional - set(value)
        _require_pending_store_keys(missing, {"image_vectors", "reference_selection"})
        if missing:
            raise _undeclared_settings("knowledge profile", missing)
        return value

    @model_validator(mode="after")
    def validate_store_extensions(self) -> Self:
        if self.reference_selection is not None and self.concept_retrieval is not None:
            raise _PendingStoreSettingError(
                "knowledge.reference_selection cannot be combined with concept-retrieval-v3"
            )
        vectors = self.image_vectors
        if self.reference_selection is not None and self.concept_retrieval is not None:
            raise _PendingStoreSettingError(
                "knowledge.reference_selection is incompatible with knowledge.concept_retrieval"
            )
        if vectors is None:
            if self.reference_selection is not None:
                raise _PendingStoreSettingError("knowledge.reference_selection needs image_vectors")
            return self
        embedding = self.embedding
        if (
            embedding.family not in IMAGE_VECTOR_FAMILIES
            or embedding.provider != "openai_embeddings"
            or embedding.prompt_owner != "server"
        ):
            raise _PendingStoreSettingError(
                "knowledge.image_vectors needs embed-serve with bound image preprocessing"
            )
        if embedding.family == MISTRAL_EMBEDDING_FAMILY:
            if vectors.image_max_soft_tokens is not None or embedding.mistral_image is None:
                raise ValueError(
                    "Mistral image vectors require its image preset and null soft tokens"
                )
        elif vectors.image_max_soft_tokens is None:
            raise ValueError("image vectors require a visual soft-token limit")
        if self.image_channel is not None and (
            self.image_channel.image_max_soft_tokens != vectors.image_max_soft_tokens
        ):
            raise ValueError("image vector and image channel preprocessing must agree")
        if (
            vectors.max_image_bytes > self.import_limits.max_asset_bytes
            or vectors.max_image_pixels > self.import_limits.max_image_pixels
        ):
            raise ValueError("image vector input bounds exceed the knowledge import bounds")
        return self

    @model_validator(mode="after")
    def validate_cross_component_limits(self) -> KnowledgeSettings:
        if self.import_limits.max_records > self.store.max_records_per_transaction:
            raise ValueError("knowledge import record limit exceeds one atomic store transaction")
        if self.api.record_scan_limit > self.store.max_read_records:
            raise ValueError("knowledge API scan limit exceeds the store read limit")
        if self.api.curation_limits.max_conflict_members > self.store.max_records_per_transaction:
            raise ValueError("conflict resolution exceeds the atomic store transaction limit")
        if self.api.public_retrieval_max_limit > self.index.per_requirement_limit:
            raise ValueError("public retrieval maximum exceeds the index result limit")
        self._validate_auto_bundle_limits()
        self._validate_concept_retrieval()
        self._validate_concept_pool()
        self._validate_image_channel()
        if self.embedding_service.enabled:
            raise ValueError(
                "knowledge.embedding_service must be disabled; use a standalone embedding "
                "service profile for the HTTP listener"
            )
        if self.embedding.provider == "managed_local":
            self._validate_embedding_image_limits()
        else:
            self._validate_embedding_retries()
        return self

    def _validate_image_channel(self) -> None:
        """The channel needs an image-capable external binding with server-owned prompts."""

        if self.image_channel is None:
            return
        embedding = self.embedding
        if embedding.family not in IMAGE_EMBEDDING_FAMILIES:
            raise ValueError("the image channel needs an image-capable embedding family")
        if embedding.provider != "openai_embeddings" or embedding.prompt_owner != "server":
            # The in-process managed runtime is the Qwen text path; images travel through the
            # role-aware embed-serve wire only.
            raise ValueError("the image channel needs an external embed-serve with server prompts")
        if not self.auto_bundle.enabled:
            raise ValueError("the image channel feeds the automatic bundle; enable auto_bundle")
        # The channel decodes only indexed assets, so its bounds sit inside the import limits
        # (decision 457: no source ceiling; the profile's own limits are the bound).
        limits = self.import_limits
        channel = self.image_channel
        if embedding.family == MISTRAL_EMBEDDING_FAMILY:
            if channel.image_max_soft_tokens is not None or embedding.mistral_image is None:
                raise ValueError(
                    "the Mistral image channel requires its image preset and no soft tokens"
                )
        elif channel.image_max_soft_tokens is None:
            raise ValueError("the image channel needs a visual soft-token limit")
        if channel.max_image_bytes > limits.max_asset_bytes:
            raise ValueError("image channel max_image_bytes exceeds the knowledge asset limit")
        if channel.max_image_pixels > limits.max_image_pixels:
            raise ValueError("image channel max_image_pixels exceeds the knowledge image limit")

    def _validate_embedding_retries(self) -> None:
        """Every SDK attempt gets the full embedding timeout, so (1 + n) of them must fit.

        The enclosing deadline is the concept route's ``retrieval_seconds`` when the route exists
        (it is below the API deadline, ``_validate_concept_retrieval``), else the API deadline.
        The SDK's own waits between attempts (backoff, a server ``Retry-After``) come on top and
        cannot be proven at load. Zero retries is exempt: one attempt cannot be a retry that the
        deadline never lets run, and the route's whole-call deadline already cuts it off (the
        committed H200 overlay pairs ``retrieval_seconds`` 19.0 with a 60 s attempt timeout).
        """

        embedding = self.embedding
        assert embedding.transport_retries is not None
        if embedding.transport_retries == 0:
            return
        concept = self.concept_retrieval
        pool = self.concept_pool
        # One list argument: ``min(x)`` of a lone float raises, and no route is the base case.
        deadline = min(
            [
                self.api.request_timeout_seconds,
                *([] if concept is None else [concept.retrieval_seconds]),
                *([] if pool is None else [pool.pool_seconds]),
            ]
        )
        worst_case = (1 + embedding.transport_retries) * embedding.request_timeout_seconds
        if worst_case > deadline:
            raise ValueError(
                "embedding transport_retries: (1 + n) x request_timeout_seconds exceeds the "
                "enclosing knowledge deadline"
            )

    def _validate_concept_retrieval(self) -> None:
        """The concept route and the scope that opens it exist together, inside the API bounds."""

        concept = self.concept_retrieval
        holders = [
            principal_id
            for principal_id, principal in self.auto_bundle.principals.items()
            if "concepts:retrieve" in principal.scopes
        ]
        if concept is None:
            if holders:
                raise ValueError(
                    "a service principal holds concepts:retrieve but knowledge.concept_retrieval "
                    "is null"
                )
            return
        if not (self.auto_bundle.enabled and holders):
            raise ValueError(
                "knowledge.concept_retrieval needs the enabled auto_bundle service and a "
                "principal holding concepts:retrieve"
            )
        if concept.retrieval_seconds >= self.api.request_timeout_seconds:
            raise ValueError(
                "concept retrieval_seconds must be below the knowledge API request deadline"
            )
        if concept.max_concurrent_requests > self.api.max_concurrent_requests:
            raise ValueError("concept admission exceeds the knowledge API concurrency")
        # A prompt of ``max_prompt_characters`` is at most four UTF-8 bytes per character.
        if 4 * concept.max_prompt_characters > self.api.max_request_bytes:
            raise ValueError("concept max_prompt_characters exceeds the API request bound")
        if concept.max_prompt_characters > self.embedding.max_input_characters:
            raise ValueError("concept max_prompt_characters exceeds one embedding input")

    def _validate_concept_pool(self) -> None:
        """The pool route and the scope that opens it exist together, inside the API bounds."""

        pool = self.concept_pool
        principals = self.auto_bundle.principals
        holders = [pid for pid, item in principals.items() if "concepts:pool" in item.scopes]
        if pool is None:
            if holders:
                raise ValueError(
                    "a service principal holds concepts:pool but knowledge.concept_pool is null"
                )
            return
        if not (self.auto_bundle.enabled and holders):
            raise ValueError(
                "knowledge.concept_pool needs the enabled auto_bundle service and a "
                "principal holding concepts:pool"
            )
        if any("auto_bundles:create" not in principals[pid].scopes for pid in holders):
            # A pool result is only ever used through the request-v3 freeze of the same principal.
            raise ValueError("a principal holding concepts:pool must hold auto_bundles:create")
        if pool.pool_seconds >= self.api.request_timeout_seconds:
            raise ValueError(
                "concept pool_seconds must be below the knowledge API request deadline"
            )
        if pool.max_concurrent_requests > self.api.max_concurrent_requests:
            raise ValueError("concept pool admission exceeds the knowledge API concurrency")
        # A prompt of ``max_prompt_characters`` is at most four UTF-8 bytes per character.
        if 4 * pool.max_prompt_characters > self.api.max_request_bytes:
            raise ValueError("concept pool max_prompt_characters exceeds the API request bound")
        if pool.max_prompt_characters > self.embedding.max_input_characters:
            raise ValueError("concept pool max_prompt_characters exceeds one embedding input")
        if pool.restored_prompt_scoring == "max_of_original_and_restored":
            restored_limit = min(MAX_WIRE_TEXT_CHARACTERS, self.embedding.max_input_characters)
            if (
                self.embedding.max_batch_inputs < 2
                or self.embedding.max_total_characters < pool.max_prompt_characters + restored_limit
            ):
                raise ValueError(
                    "concept pool original and restored text must fit one embedding batch"
                )
        if pool.max_prompt_characters > self.index.max_query_characters:
            raise ValueError("concept pool max_prompt_characters exceeds the index query bound")
        retrieval = self.concept_retrieval
        if (
            retrieval is not None
            and pool.model_pool_profile is not None
            and pool.model_pool_profile != retrieval.model_pool_profile
        ):
            # One process owns one model pool and one GPU lease for both routes.
            raise ValueError("concept_pool and concept_retrieval must share one model pool profile")

    def _validate_auto_bundle_limits(self) -> None:
        """Keep every auto-bundle bound satisfiable by the components it drives (R3-A2).

        A disabled route drives nothing, so only its own field bounds apply; the cross-checks
        run when the route is enabled and must then hold before any listener starts.
        """

        auto = self.auto_bundle
        if not auto.enabled:
            return
        if auto.per_keyword_max_references > self.index.candidate_limit:
            raise ValueError("auto-bundle per-keyword k exceeds the index candidate limit")
        if auto.max_keywords > self.embedding.max_batch_inputs:
            raise ValueError("auto-bundle keyword limit exceeds one embedding batch")
        if self.index.max_query_characters > KNOWLEDGE_AUTO_BUNDLE_MAX_QUERY_CHARACTERS:
            raise ValueError("knowledge index query bound exceeds the auto-bundle contract cap")
        if auto.max_keywords * self.index.max_query_characters > (
            self.embedding.max_total_characters
        ):
            raise ValueError("auto-bundle keyword queries exceed the embedding character budget")
        if auto.blobs.max_blob_bytes > self.api.max_response_bytes:
            raise ValueError("auto-bundle blob limit exceeds the API response boundary")
        if auto.enabled and not (
            self.enabled
            and self.api.enable_index
            and self.api.enable_retrieval
            and self.api.enable_bundles
        ):
            raise ValueError(
                "an enabled auto-bundle route requires the knowledge index, retrieval and "
                "bundle service"
            )

    def _validate_embedding_image_limits(self) -> None:
        """Keep in-process embedding image bounds inside the knowledge import limits."""

        embedding = self.embedding
        if "image" not in embedding.modalities:
            return
        assert embedding.max_image_bytes is not None
        assert embedding.max_image_pixels is not None
        limits = self.import_limits
        if embedding.max_image_bytes > limits.max_asset_bytes:
            raise ValueError("embedding max_image_bytes exceeds the knowledge asset limit")
        if embedding.max_image_pixels > limits.max_image_pixels:
            raise ValueError("embedding max_image_pixels exceeds the knowledge image limit")
        if not set(embedding.allowed_image_media_types).issubset(limits.allowed_media_types):
            raise ValueError("embedding image media types exceed the knowledge import types")


class PolicySettings(FrozenConfigModel):
    allow_cloud: StrictBool
    allow_pose_change: StrictBool
    allow_layout_change: StrictBool
    allow_global_edit: StrictBool
    # R3-POLICY-CHOICES (decision 321(3)): a request may ask for the verified part of a job
    # that cannot meet every requirement, delivered labelled partial and never as a pass.
    # Required explicitly (decision 315): today's committed value is false; opening it needs
    # the automatic review mode (checked on the runtime settings), whose disposition record
    # carries the label.
    allow_partial_result: StrictBool
    placement_approval: Literal["review_required", "approved_scope"]
    preservation_mode: Literal["pixel_exact", "semantic"]
    require_same_size: StrictBool
    # Safety-bound (section 10, pixel integrity): stated so a profile that asks for either is
    # refused by refuse_pixel_integrity_bypass, never silently ignored.
    reference_asset_paste: StrictBool
    generated_region_reinsert: StrictBool
    # R-259: the deployment ceiling of edit permissions, a list of {kind, scope}. Required
    # explicitly (decision 315, no source default): an edit whose change kind is not listed is
    # refused (change_kind_above_ceiling). The three flags above stay real fields and must agree
    # with it: allow_pose_change iff a pose entry, allow_layout_change iff a layout entry and
    # allow_global_edit iff an entry at whole-image scope.
    change_kind_ceiling: GrantList

    @model_validator(mode="before")
    @classmethod
    def require_explicit_preservation_permissions(cls, value: object) -> object:
        if isinstance(value, dict):
            for key in (
                "preservation_mode",
                "allow_global_edit",
                "allow_partial_result",
                "change_kind_ceiling",
            ):
                if key not in value:
                    raise ValueError(f"policy.{key} is required explicitly")
        return value

    @model_validator(mode="after")
    def validate_change_kind_ceiling(self) -> PolicySettings:
        validate_grants(self.change_kind_ceiling)
        pose, layout, whole = flags_from_pairs(grant_pairs(self.change_kind_ceiling))
        if (
            pose != self.allow_pose_change
            or layout != self.allow_layout_change
            or whole != self.allow_global_edit
        ):
            raise ValueError(
                "policy.change_kind_ceiling disagrees with allow_pose_change, "
                "allow_layout_change or allow_global_edit"
            )
        return self

    @model_validator(mode="after")
    def refuse_pixel_integrity_bypass(self) -> PolicySettings:
        if self.reference_asset_paste or self.generated_region_reinsert:
            raise ValueError("reference pasting and generated-region reinsertion are never allowed")
        return self


class ExecutionSettings(FrozenConfigModel):
    # R-255, decision 315: the profile declares every setting, residency and warm pool
    # included. Safety-bound (section 8): work is always dispatched through the dynamic
    # queue, the GPU count is len(gpu_ids), and durable correction always retains artifacts.
    gpu_ids: tuple[StrictInt, ...]
    max_gpu_workers: StrictInt = Field(ge=0)
    max_concurrent_requests: StrictInt = Field(ge=1)
    # Decision 282c: the maximum number of same-editor edit rounds per candidate route
    # (edit, verify, re-edit only the failed part); editor fallback is a separate list.
    max_edit_rounds: StrictInt = Field(ge=1)
    # Optional VLM calls one request may spend (decision 457): a count, 0 for none, or an
    # explicit ``None`` for unlimited; the calls are still counted. A missing key is refused.
    max_extra_vlm_calls: CallLimitOrZero
    # R3 POLICY (320): the ``ResourceManager`` keeps a drained resource loaded for
    # ``idle_grace_seconds`` only under an approved ``warm_pool`` block. Every committed
    # profile declares the safe unload-when-idle state; a missing key is refused (315).
    resource_residency: Literal["unload_when_idle", "warm_pool"]
    idle_grace_seconds: StrictInt | StrictFloat
    allow_warm_pool: StrictBool
    warm_pool: WarmPoolSettings | None
    # Host-lease sharing of the execution GPUs (320(2)); required to share them.
    gpu_sharing: GpuSharingSettings | None

    @model_validator(mode="before")
    @classmethod
    def require_explicit_profile(cls, value: object) -> object:
        if not isinstance(value, Mapping):
            return value
        missing = set(cls.model_fields).difference(value)
        if missing:
            raise _undeclared_settings("execution profile", missing)
        return value

    @model_validator(mode="after")
    def validate_warm_pool(self) -> ExecutionSettings:
        warm = _validate_warm_residency(
            label="execution",
            residency=self.resource_residency,
            idle_grace_seconds=self.idle_grace_seconds,
            allow_warm_pool=self.allow_warm_pool,
            warm_pool=self.warm_pool,
        )
        pool = self.warm_pool
        sharing = self.gpu_sharing
        if sharing is not None and (not warm or sharing.mode != "host_lease" or not self.gpu_ids):
            raise ValueError("execution gpu_sharing is host_lease for a warm pool on GPUs only")
        if not warm or pool is None:
            return self
        if pool.vram_budget_bytes is not None and not self.gpu_ids:
            raise ValueError("execution warm pool vram_budget_bytes requires gpu_ids")
        shared = sharing is not None
        if sharing is not None and sharing.host_service_set is None:
            # Without a declared peer set the pool could never prove a peer writes markers.
            raise ValueError("execution warm pool on a shared GPU requires a host_service_set")
        if shared and pool.shared_gpu_residency != "allow":
            raise ValueError(
                "warm_pool_shared_gpu_refused: a warm pool on a shared GPU (host_lease) "
                "requires shared_gpu_residency allow"
            )
        if not shared and pool.shared_gpu_residency == "allow":
            raise ValueError("warm pool shared_gpu_residency allow requires gpu_sharing host_lease")
        if sharing is not None and sharing.lease_timeout_seconds is not None:
            assert pool.contention_poll_seconds is not None
            if pool.contention_poll_seconds >= sharing.lease_timeout_seconds:
                raise ValueError(
                    "warm pool contention poll must be shorter than the GPU lease timeout"
                )
        return self

    @model_validator(mode="after")
    def workers_match_ids(self) -> ExecutionSettings:
        if len(set(self.gpu_ids)) != len(self.gpu_ids):
            raise ValueError("gpu_ids must be unique")
        if self.max_gpu_workers != len(self.gpu_ids):
            raise ValueError("execution requires one worker budget for every selected GPU")
        return self


def _standalone_execution_placeholder() -> ExecutionSettings:
    """The value of a standalone service profile, whose contract forbids an execution section.

    Protocol-bound: no standalone service reads it, and ``restrict_standalone_sections``
    refuses a full or correction profile that omits the section.
    """

    return ExecutionSettings(
        gpu_ids=(0,),
        max_gpu_workers=1,
        max_concurrent_requests=1,
        max_edit_rounds=1,
        max_extra_vlm_calls=1,
        resource_residency="unload_when_idle",
        idle_grace_seconds=0,
        allow_warm_pool=False,
        warm_pool=None,
        gpu_sharing=None,
    )


class CorrectionServiceSettings(FrozenConfigModel):
    # Independent housekeeping override, including when references is absent.
    # Explicit null selects the configured references cadence; startup refuses
    # retained data without an ongoing cleanup cadence.
    auto_reference_retention_interval_seconds: StrictFloat | None = Field(
        gt=0.0, allow_inf_nan=False
    )
    enabled: StrictBool
    service_id: str = Field(min_length=1, max_length=128)
    bind_host: str = Field(min_length=1)
    port: StrictInt = Field(ge=1, le=65_535)
    allow_remote_bind: StrictBool
    inbound_api_key_file: str | None
    tls: ServiceTlsSettings
    # No source count cap (decision 315): the origin list is the deployment's own set and each
    # entry is validated (``_validate_explicit_origins``: unique, canonical, no wildcard).
    allowed_origins: tuple[str, ...]
    trusted_gateway_required: StrictBool
    development_actor_id: str | None = Field(default=None, min_length=1, max_length=128)
    # The single job owner a valid inbound key authenticates (R2 WP12-A1).
    gateway_actor_id: str | None = Field(min_length=1, max_length=128)
    server_backlog: StrictInt = Field(ge=16)
    keep_alive_timeout_seconds: StrictInt = Field(ge=1)
    graceful_shutdown_seconds: StrictFloat = Field(gt=0.0, allow_inf_nan=False)
    access_log_enabled: StrictBool
    proxy_headers_enabled: StrictBool
    server_header_enabled: StrictBool
    max_metadata_bytes: StrictInt = Field(ge=1)
    max_placement_proposal_bytes: StrictInt = Field(ge=1)
    max_stopped_placement_evidence_bytes: StrictInt = Field(ge=1)
    # Characters allowed in the prompt and, separately, in the enhanced prompt of one correction
    # request (decision 731): a user budget, enforced at ``CorrectionRuntime.submit``. The request
    # record carries no ceiling of its own; the byte bounds below stay the body limits.
    max_prompt_characters: StrictInt = Field(ge=1)
    max_image_bytes: StrictInt = Field(ge=1)
    max_request_bytes: StrictInt = Field(ge=1)
    max_response_bytes: StrictInt = Field(ge=1)
    max_image_pixels: StrictInt = Field(ge=1)
    max_parts: StrictInt = Field(ge=1)
    request_timeout_seconds: StrictFloat = Field(gt=0.0, allow_inf_nan=False)
    max_concurrent_jobs: StrictInt = Field(ge=2)
    max_queue_jobs: StrictInt = Field(ge=0)
    job_timeout_seconds: StrictFloat = Field(gt=0.0, allow_inf_nan=False)
    planning_timeout_seconds: StrictFloat = Field(gt=0.0, allow_inf_nan=False)
    reference_timeout_seconds: StrictFloat = Field(gt=0.0, allow_inf_nan=False)
    support_timeout_seconds: StrictFloat = Field(gt=0.0, allow_inf_nan=False)
    # Operational retrieval budget inside the versioned SAM candidate collection.
    sam_max_candidates: StrictInt = Field(ge=1, le=SAM_QUERY_MAX_CANDIDATES)
    candidate_timeout_seconds: StrictFloat = Field(gt=0.0, allow_inf_nan=False)
    cleanup_timeout_seconds: StrictFloat = Field(gt=0.0, allow_inf_nan=False)

    @field_validator("service_id")
    @classmethod
    def validate_service_id(cls, value: str) -> str:
        if not is_managed_service_id(value):
            raise ValueError("correction service ID is invalid")
        return value

    @model_validator(mode="after")
    def validate_boundary(self) -> CorrectionServiceSettings:
        deadlines = (
            self.request_timeout_seconds,
            self.job_timeout_seconds,
            self.planning_timeout_seconds,
            self.reference_timeout_seconds,
            self.support_timeout_seconds,
            self.candidate_timeout_seconds,
            self.cleanup_timeout_seconds,
            self.graceful_shutdown_seconds,
        )
        if any(not math.isfinite(value) for value in deadlines):
            raise ValueError("correction service deadlines must be finite")
        validate_service_listener(
            label="correction API",
            bind_host=self.bind_host,
            allow_remote_bind=self.allow_remote_bind,
            tls=self.tls,
            inbound_api_key_file=self.inbound_api_key_file,
            proxy_headers_enabled=self.proxy_headers_enabled,
        )
        _validate_gateway_identity(
            label="correction API",
            trusted_gateway_required=self.trusted_gateway_required,
            development_actor_id=self.development_actor_id,
            gateway_actor_id=self.gateway_actor_id,
            inbound_api_key_file=self.inbound_api_key_file,
            tls=self.tls,
        )
        if self.trusted_gateway_required and self.development_actor_id is not None:
            raise ValueError("trusted gateway mode cannot mint a development actor")
        if self.development_actor_id is not None and self.bind_host not in {
            "127.0.0.1",
            "::1",
        }:
            raise ValueError("development actor requires loopback correction bind")
        _validate_explicit_origins(
            self.allowed_origins,
            boundary_name="correction API",
            require_loopback=self.development_actor_id is not None,
        )
        if self.max_request_bytes < self.max_metadata_bytes + self.max_image_bytes:
            raise ValueError("correction request limit cannot hold metadata and one image")
        if self.max_placement_proposal_bytes > self.max_metadata_bytes:
            raise ValueError("placement proposal bytes exceed the metadata byte limit")
        if self.max_stopped_placement_evidence_bytes > self.max_metadata_bytes:
            raise ValueError("stopped placement evidence bytes exceed the metadata byte limit")
        # Two prompts of the budget at four UTF-8 bytes per character must fit one metadata part.
        if 8 * self.max_prompt_characters > self.max_metadata_bytes:
            raise ValueError("correction max_prompt_characters exceeds the metadata byte bound")
        if any(
            value >= self.job_timeout_seconds
            for value in (
                self.planning_timeout_seconds,
                self.reference_timeout_seconds,
                self.support_timeout_seconds,
                self.candidate_timeout_seconds,
                self.cleanup_timeout_seconds,
                self.request_timeout_seconds,
            )
        ):
            raise ValueError("correction stage deadlines must be smaller than the job deadline")
        if self.cleanup_timeout_seconds >= self.request_timeout_seconds:
            raise ValueError("correction cleanup must be smaller than the request deadline")
        if self.graceful_shutdown_seconds < self.cleanup_timeout_seconds:
            raise ValueError("correction server shutdown must cover cleanup")
        return self


class CorrectionStoreSettings(SqliteSettings):
    database_path: str
    artifact_root: str
    busy_timeout_ms: StrictInt = Field(gt=0)
    handoff_max_attempts: StrictInt = Field(ge=1)
    handoff_retry_backoff_seconds: StrictFloat = Field(gt=0.0, allow_inf_nan=False)
    max_transaction_records: StrictInt = Field(gt=0)
    # Artifact-bound: the SQLite INTEGER storage limit of a count parameter.
    max_recovery_jobs: StrictInt = Field(gt=0, le=SQLITE_COUNT_LIMIT_MAX)
    retention_seconds: StrictInt = Field(ge=0)
    # Safety-bound, not a profile key: on restart an interrupted job is never re-dispatched;
    # CorrectionJobStore.recover_interrupted settles it fail-closed.

    @field_validator("max_transaction_records")
    @classmethod
    def _transaction_records_cover_a_deliverable(cls, value: int) -> int:
        # Safety-bound integrity minimum, not a deployment choice: a job's state change, its
        # event and its image deliverable commit in one transaction (three records), so a
        # smaller bound could never conclude a job that has an image.
        if value < 3:
            raise ValueError(
                "max_transaction_records must be at least 3: a state change, its event and "
                "its deliverable record are written in one transaction"
            )
        return value


AddPlacementMode = Literal["boxes", "editor_placed"]


class EditorPlacedSettings(FrozenConfigModel):
    """Decisions 289a, 291a: an instruction editor places the added object with no box or mask.

    ``unverified`` always ends COMPLETED_UNVERIFIED: no mask means nothing
    certifies that the rest of the image is unchanged. ``visual`` passes only when every
    mandatory requirement is satisfied and a strict, digest-bound VLM exterior verdict reads
    ``no_change``; any other reply is unverifiable. ``timeout_seconds`` bounds that one
    exterior call and is required: it is a deadline choice of the deployment.
    """

    # R-255: declared by the profile (digest-bound), never a source default.
    pass_policy: Literal["unverified", "visual"]
    # Also capped by ``correction.service.candidate_timeout_seconds`` at profile load.
    timeout_seconds: StrictFloat = Field(gt=0.0, allow_inf_nan=False)


class PostEditVerifier(FrozenConfigModel):
    """Decision 502: one verifier (provider and model) that may attest an automatic placement."""

    provider_id: str
    # Same identity grammar as ``VerificationSettings.model_id`` (the registry's lowercase form).
    model_id: str = Field(pattern=r"^[a-z0-9][a-z0-9.-]{2,63}$")

    @field_validator("provider_id", mode="before")
    @classmethod
    def require_known_provider(cls, value: object) -> str:
        provider = role_provider_id(
            value, field="automatic_add.post_edit_verification.verifiers.provider_id"
        )
        # Decision 976: local, claude, and gemini have verifier adapters; refuse unknown ids.
        if configured_verifier_rule(provider) is None:
            raise ValueError(
                f"post_edit_verification names provider {provider}, which has no verifier "
                "adapter in this build"
            )
        return provider


class PostEditVerificationSettings(FrozenConfigModel):
    """Decision 502 (R-261): when an automatic placement may end as a pass.

    ``unverified`` keeps every automatic placement ``completed_unverified`` (even with an
    attested count). ``independent`` lets it pass only when the final image was verified by a
    listed verifier that is not the placement model, bound to the placer's stored identity
    (``placement_verification``); the count still needs the qualified route (decisions 309,
    316). ``verifiers`` is the profile's list of who may attest; an empty list means nobody and
    is only valid under ``unverified``. Declared by every profile (R-255).
    """

    pass_policy: Literal["unverified", "independent"]
    verifiers: tuple[PostEditVerifier, ...]
    # Requirement kinds whose placer-marked ``not_applicable`` row the independent verifier may
    # itself judge ``not_applicable`` (a non-visual clause such as a mood). Empty keeps every
    # such row required ``satisfied``. Declared by every profile (R-255).
    not_applicable_kinds: tuple[str, ...]

    @field_validator("not_applicable_kinds")
    @classmethod
    def validate_not_applicable_kinds(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        from image_correction.audit_plan import RequirementKind

        known = {item.value for item in RequirementKind}
        if len(set(value)) != len(value) or any(item not in known for item in value):
            raise ValueError("not_applicable_kinds must be unique requirement kinds")
        # Safety-bound: a negative clause is never exempted (F1) and a count is attested only
        # by the qualified count route (decisions 309, 316), whatever a profile lists.
        if {"negative", "count"} & set(value):
            raise ValueError("not_applicable_kinds cannot list negative or count")
        # Decision 930 class sweep: an entity or relation always names something visible.
        if {"entity", "relation"} & set(value):
            raise ValueError("not_applicable_kinds cannot list entity or relation")
        return value

    @model_validator(mode="after")
    def validate_list(self) -> PostEditVerificationSettings:
        identities = [(item.provider_id, item.model_id) for item in self.verifiers]
        if len(identities) != len(set(identities)):
            raise ValueError("post_edit_verification verifiers must be unique")
        if (self.pass_policy == "independent") != bool(self.verifiers):
            raise ValueError(
                "post_edit_verification lists verifiers exactly when pass_policy is independent"
            )
        return self


class AutomaticAddSettings(FrozenConfigModel):
    """R-193..R-195: automatic ADD placement without a human attestation.

    Every value is declared explicitly. The area bounds can only narrow the
    ``placement_planning`` limits (cross-checked at profile load); the aspect range is
    measured in pixels of the EXIF-normalized source. There is no limit on how many objects
    a request asks for (decision 278): a count is read up to the parser bound 999, and only
    feasibility (these area and aspect bounds, non-overlap, the protected regions, the
    planning deadline) or a named protocol bound can refuse it. It places more than 64 objects
    of one kind by successive placement calls (D4) and every object kind of the plan, kinds
    batched per call by ``placement_planning.max_placement_context_bytes``.
    """

    enabled: StrictBool
    # Footprint area of one selected box, as a fraction of the image area.
    min_area_fraction: StrictFloat = Field(gt=0.0, lt=1.0)
    max_area_fraction: StrictFloat = Field(gt=0.0, le=1.0)
    # Width over height of one selected box in source pixels.
    # No source ceiling on the lower aspect bound (decision 315): ``bounds_are_ordered`` requires
    # it not to exceed ``max_aspect``, so a landscape-only range is expressible.
    min_aspect: StrictFloat = Field(gt=0.0, allow_inf_nan=False)
    max_aspect: StrictFloat = Field(ge=1.0, allow_inf_nan=False)
    # R-195: read "a second mug" (2nd..999th) as a final total n and add exactly one object
    # when n - 1 are visible; false keeps it terminal.
    ordinal_requests: StrictBool
    # Decision 282b: how a plan that adds several object kinds is edited. ``one_pass`` sends
    # every kind in one editor call; ``sequential`` runs one route-owned pass per kind
    # (``correction.references.multipass``) and then one whole-request verification.
    multi_kind_mode: Literal["one_pass", "sequential"]
    review_page_enabled: StrictBool
    # A bare file name below the job's run output directory.
    review_page_name: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}\.html$")
    # Decision 287a: ``primary_only`` places with the first ordered route alone and skips the
    # rest of the chain as ``fallback_not_applicable_to_placement``; ``replan`` re-plans after
    # a failed route, with fresh VLM boxes bound to the next route of the chain, within the
    # job deadline. Declared by every profile and part of its digest (R-255).
    placement_fallback: Literal["primary_only", "replan"]
    # Decision 289a: ``boxes`` places every added object in a VLM box (the frozen path);
    # ``editor_placed`` lets a mask-free instruction editor place it and needs the
    # ``editor_placed`` block. In ``editor_placed`` mode the box keys above (area, aspect,
    # ``ordinal_requests``, review page) and ``placement_planning`` are not read by the
    # automatic ADD. Declared by every profile and part of its digest (R-255).
    placement_mode: AddPlacementMode
    # Decision 299c: the per-editor default. A placement job runs the first ordered route
    # alone, so that route's entry here, else ``placement_mode``, is the placement mode of
    # the profile (``CorrectionSettings.editor_placed_mode``). FLUX.2 and Qwen-Image-2.1
    # name ``editor_placed``; SDXL and Gemini keep ``boxes``. An entry states a preference,
    # never a capability: a route that sends a mask or is not qualified still refuses an
    # editor-placed plan by name (G34 ``editor_placed_route_mask_bound``).
    placement_mode_by_route: dict[str, AddPlacementMode]
    # Null exactly when no mode names ``editor_placed``.
    editor_placed: EditorPlacedSettings | None
    # Decision 502: the independent post-edit verification an automatic ``boxes`` placement
    # needs to pass. Not read in ``editor_placed`` mode (that mode has its own pass policy).
    post_edit_verification: PostEditVerificationSettings

    @field_validator("placement_mode_by_route")
    @classmethod
    def validate_route_ids(cls, value: dict[str, AddPlacementMode]) -> dict[str, AddPlacementMode]:
        if any(re.fullmatch(r"[a-z0-9][a-z0-9._-]{0,127}", route) is None for route in value):
            raise ValueError("automatic ADD placement_mode_by_route route ID is invalid")
        return value

    @model_validator(mode="before")
    @classmethod
    def require_explicit_profile(cls, value: object) -> object:
        if isinstance(value, Mapping) and set(cls.model_fields).difference(value):
            raise ValueError("automatic ADD profile must declare every setting explicitly")
        return value

    @model_validator(mode="after")
    def bounds_are_ordered(self) -> AutomaticAddSettings:
        if self.min_area_fraction >= self.max_area_fraction:
            raise ValueError("automatic ADD minimum area must be below the maximum")
        if self.min_aspect > self.max_aspect:
            raise ValueError("automatic ADD minimum aspect must not exceed the maximum")
        if (self.editor_placed is None) == self.declares_editor_placed:
            raise ValueError(
                "automatic ADD editor_placed settings are required exactly for "
                "placement_mode editor_placed (the profile mode or a placement_mode_by_route "
                "entry)"
            )
        if self.placement_mode == "editor_placed":
            # A route entry is inert while its route is not first; ``enabled``, the
            # fallback and the multi-kind mode are then checked against the resolved
            # primary route (``RuntimeSettings._validate_editor_placed``).
            if not self.enabled:
                raise ValueError("automatic ADD placement_mode editor_placed requires enabled")
            if self.placement_fallback == "replan":
                # Pre-mortem 7.2: a re-plan binds fresh boxes; there are none to bind.
                raise ValueError("automatic ADD placement_fallback replan requires boxes")
            if self.multi_kind_mode == "sequential":
                # Pre-mortem 7.3: a mask-free later pass may redraw an earlier kind.
                raise ValueError("automatic ADD editor_placed requires multi_kind_mode one_pass")
        return self

    @property
    def declares_editor_placed(self) -> bool:
        """Whether the profile mode or any route entry names ``editor_placed``."""

        return self.placement_mode == "editor_placed" or (
            "editor_placed" in self.placement_mode_by_route.values()
        )

    def editor_placed_for(self, service_id: str) -> bool:
        """Whether an ADD placed through this primary route is placed by the editor."""

        mode = self.placement_mode_by_route.get(service_id, self.placement_mode)
        return self.enabled and mode == "editor_placed"


class AutomaticCountRemovalSettings(FrozenConfigModel):
    """Decision 295 F2 (R-073, R-195): REMOVE-k of a typed exact counted surplus.

    When enabled, the observation-first audit may offer ``remove_count`` and the automatic
    authorizer asks the configured VLM to pick exactly k of the frozen SAM instances
    (``support_preview.max_plural_candidates`` bounds them). Every value is explicit.
    """

    enabled: StrictBool
    # One selection call; also capped by the remaining job deadline.
    request_timeout_seconds: StrictFloat = Field(gt=0.0, allow_inf_nan=False)
    # A 0/1 switch, not a count: ``QwenClient.request_validated`` makes exactly one repair request
    # after a repairable structural failure (one ``_request`` call, no loop), so a larger value
    # would be ignored and its worst-case call weight (``1 + repairs``) would be wrong.
    # Protocol-bound (R3-CEILING-SWEEP Q3); ``count_removal.MAX_SCHEMA_REPAIRS`` repeats it.
    max_schema_repairs: StrictInt = Field(ge=0, le=1)
    tie_break_policy: CountRemovalTieBreakPolicy

    @model_validator(mode="before")
    @classmethod
    def require_explicit_profile(cls, value: object) -> object:
        if isinstance(value, Mapping) and set(cls.model_fields).difference(value):
            raise ValueError(
                "automatic count removal profile must declare every setting explicitly"
            )
        return value


# Protocol-bound parser limit: the labelled cases one count-verifier set may hold.
MAX_COUNT_QUALIFICATION_CASES: Final = 10_000


class CountVerifierQualificationSettings(FrozenConfigModel):
    """R-073 qualification of the configured count-verifier route (R3-COUNT-VERIFIER-QUAL).

    ``set_sha256`` pins the user-registered labelled count set before any run (all zeros:
    not registered, so the runner refuses). Pass rule (decisions 308b, 309), run-wide over
    all tested totals: at least ``min_cases`` distinct labelled CANDIDATE images (one per
    case), at most ``max_false_attestations`` false attestations over all the probes (N,
    N-1, N+1), an absolute count with no rounding, no failed call, at least one negative
    probe and ``min_attested_positive_rate``: the share of the probes whose total equals the
    true count that the route attested, run-wide. The rate is above zero, so a run that
    attests nothing (every reading unverifiable) can never pass. The per-kind breakdown and
    the one-sided Clopper-Pearson bound at ``confidence``
    are reported beside it, not gated. ``use: attest`` (R-256) also needs ``report_path``
    and ``report_sha256``, which load verifies (``count_qualification.verified_route``).
    """

    set_sha256: Sha256Digest
    min_cases: StrictInt = Field(ge=1)
    max_false_attestations: StrictInt = Field(ge=0)
    # No upper bound in source (decision 315): a value above 1 only makes every run fail.
    min_attested_positive_rate: StrictFloat = Field(gt=0.0, allow_inf_nan=False)
    confidence: StrictFloat = Field(gt=0.0, lt=1.0, allow_inf_nan=False)
    # Required nullable profile value; only the identity projection omits null.
    # POSIX project-relative under runs/ (no backslash, drive, dot segment or hidden name),
    # so one profile resolves alike on Windows and Linux.
    report_path: StrictStr | None = Field(
        pattern=r"^runs(?:/[A-Za-z0-9_-][A-Za-z0-9._-]*)+$",
    )
    report_sha256: Sha256Digest | None = Field(default=None, exclude_if=lambda value: value is None)

    @model_validator(mode="after")
    def validate_report_binding(self) -> CountVerifierQualificationSettings:
        if (self.report_path is None) != (self.report_sha256 is None):
            raise ValueError(
                "count_verification.qualification report_path and report_sha256 go together"
            )
        return self


# R3-COUNT-ROUTES (decisions 313, 316, 317, R-256): the count verifier is a configured route.
GenerationCountRouteKind = Literal["vlm", "claude", "sam", "gemini", "agreement", "none", "openai"]
CountRouteKind = GenerationCountRouteKind
CountCounterKind = Literal["vlm", "claude", "sam", "gemini"]
CandidateCountKind = Literal[CountCounterKind, "openai"]
COUNT_COUNTER_KINDS: Final[tuple[CountCounterKind, ...]] = ("vlm", "claude", "sam", "gemini")
# Protocol-bound: the counters an agreement route pairs (decision 555, part 1A leaves ``gemini``
# out: an agreement of a metered cloud counter is a separate qualification, not built here).
AgreementMemberKind = Literal["vlm", "claude", "sam"]
CountEnforcement = Literal["qualified_route", "verifier_status"]
# Protocol-bound: ``SamQuery.max_candidates`` accepts at most 128 and a count query asks for
# ``max_count + 1`` candidates (cap+1 sentinel), so ``max_count`` is at most 127.
SAM_COUNT_MAX: Final = SAM_QUERY_MAX_CANDIDATES - 1
# Protocol-bound: the routes whose candidate reading production jobs can make (every route
# but ``none``, which never attests).
COUNT_ATTEST_READER_ROUTES: Final[frozenset[str]] = frozenset(
    {"vlm", "claude", "sam", "gemini", "openai", "agreement"}
)
# Protocol-bound: a count call compares the SOURCE and the CANDIDATE image.
COUNT_CALL_MIN_IMAGES: Final = 2
# Protocol-bound: a reference audit call compares the source with at least one reference image.
JUDGE_CALL_MIN_IMAGES: Final = 2
LEGACY_COUNT_REVIEW_KEYS: Final = (
    "automatic_count_pass",
    "count_verifier_qualification",
    "relative_count_method",
)


class CountRouteEnforcementSettings(FrozenConfigModel):
    """Decision 317(1): whether generation and editor-placed ADD need the qualified route.

    ``qualified_route`` (every committed profile) passes a COUNT row only through the
    configured route's attestation. ``verifier_status`` keeps the verifier's own status for
    that path (an experiment option); every pass through it records
    ``count_basis: verifier_status_unqualified``. Correction F4 has no such option (R-073).
    """

    generation: CountEnforcement
    editor_placed_add: CountEnforcement


class RelativeCountSettings(FrozenConfigModel):
    """Decisions 304, 317(3): how a relative COUNT or a T2 removal is verified.

    ``cross_check`` (method B) passes only when ``source_counter``, a counter other than the
    route (and its agreement members), reads the same SOURCE count M >= 1 as the route;
    ``unverified`` (method A) always ends unverified and names no counter.
    """

    method: Literal["cross_check", "unverified"]
    source_counter: CountCounterKind | None = Field(
        default=None, exclude_if=lambda value: value is None
    )

    @model_validator(mode="after")
    def validate_counter(self) -> RelativeCountSettings:
        if (self.method == "cross_check") != (self.source_counter is not None):
            raise ValueError("relative_count source_counter belongs exactly to method cross_check")
        return self


class ClaudeCountRouteSettings(FrozenConfigModel):
    """Decision 316(3): Claude as a primary, labelled, ledger-budgeted count reader."""

    # The configured Claude client model; it must be ``claude.model_id`` and priced.
    model_id: StrictStr = Field(pattern=r"^claude-[a-z0-9.-]{3,64}$")
    # Paid count attempts of one job (each call reserves 1 + claude.sdk_max_retries,
    # decision 321(2)); also bounded by the escalation ledger's per-job cap. ``null`` is no
    # per-role cap (decisions 315, 457): the calls are still counted by the ledger.
    max_calls_per_job: CallLimit
    timeout_seconds: StrictFloat = Field(gt=0.0, allow_inf_nan=False)


class GeminiCountRouteSettings(FrozenConfigModel):
    """Decision 555 (part 1A): Gemini as a primary, ledger-budgeted count reader.

    The model, the key and the window are ``gemini_vlm``'s (stage ``count``); this block holds the
    choices that are the count route's alone. A Gemini call is one attempt (the client sends no
    retry), so a count call weighs one in every cap.
    """

    # Seconds one count call may wait (the job's deadline can shorten it).
    timeout_seconds: StrictFloat = Field(gt=0.0, allow_inf_nan=False)
    # Count calls one job may make: the stage's own per-job cap in the ledger reservation, beside
    # the window's per-job cap. ``null`` is no per-stage cap (every call is still counted).
    max_calls_per_job: CallLimit


class SamCountRouteSettings(FrozenConfigModel):
    """SAM 3 instance counts: method B's SOURCE counter, and the ``sam`` route's reader with
    its English-concept call (decision 316(5), ``sam_count_route``).

    A count query asks for ``max_count + 1`` candidates; more than ``max_count`` detections
    is ``over_limit`` (no reading), so a truncated answer never counts.
    """

    max_count: StrictInt = Field(ge=1, le=SAM_COUNT_MAX)
    timeout_seconds: StrictFloat = Field(gt=0.0, allow_inf_nan=False)
    # The claim languages (primary subtags) whose ENTITY text is its own SAM concept, with no
    # conversion call: a claim wholly in these is sent verbatim. SAM 3 takes English only, so a
    # profile names the English tag. Required and never defaulted: the profile states which
    # languages SAM may read (the route identity binds it).
    verbatim_languages: tuple[LanguageTag, ...] = Field(min_length=1)
    # The VLM English-concept call of one ENTITY text (``SAM_CONCEPT_EN_V02``). Required for
    # every SAM use (route ``sam``, an agreement member or method B's SOURCE counter, G2j): SAM
    # takes English only, so a claim not read as English is converted before it is asked.
    concept_timeout_seconds: StrictFloat | None = Field(
        default=None, gt=0.0, allow_inf_nan=False, exclude_if=lambda value: value is None
    )
    # Decision 555 (1B): the provider of the English-concept call (``local`` converts with
    # ``count_verification.local_vlm``, ``claude`` books the arm role ``sam_concept``,
    # ``gemini`` the stage ``sam_concept``) and the calls one job may make to it (``null`` is
    # unlimited, decision 457; an explicit ``null`` is kept in the dump). Both are declared
    # exactly with ``concept_timeout_seconds``; neither is read by a block that makes no
    # concept call.
    concept_provider_id: str | None = Field(
        default=None, min_length=1, max_length=64, exclude_if=lambda value: value is None
    )
    concept_max_calls_per_job: CallLimit = None

    @model_validator(mode="before")
    @classmethod
    def refuse_retired_copy_guard(cls, value: object) -> object:
        if isinstance(value, Mapping) and "concept_copy_max_distance" in value:
            raise ValueError("concept_copy_max_distance is retired; the VLM reads concept identity")
        return value

    @field_validator("verbatim_languages")
    @classmethod
    def primary_subtags_distinct(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if any("-" in tag for tag in value) or len(set(value)) != len(value):
            raise ValueError(
                "count_verification.sam.verbatim_languages must list distinct primary language "
                "subtags (no region or script part)"
            )
        return tuple(sorted(value))

    @field_validator("concept_provider_id", mode="before")
    @classmethod
    def require_current_concept_provider_id(cls, value: object) -> object:
        if value is None:
            return None
        return role_provider_id(value, field="count_verification.sam.concept_provider_id")

    @model_validator(mode="after")
    def validate_concept(self) -> SamCountRouteSettings:
        if (self.concept_provider_id is None) != (self.concept_timeout_seconds is None) or (
            self.concept_provider_id is None
        ) == ("concept_max_calls_per_job" in self.model_fields_set):
            raise ValueError(
                "count_verification.sam.concept_provider_id and concept_max_calls_per_job belong "
                "exactly with concept_timeout_seconds (the English-concept call)"
            )
        return self

    @model_serializer(mode="wrap")
    def omit_absent_concept_limit(self, handler: SerializerFunctionWrapHandler) -> Any:
        # A block that makes no concept call has no limit to state; an explicit ``null`` of a
        # block that does stays in the dump (unlimited is a stated value).
        data = handler(self)
        if isinstance(data, dict) and self.concept_provider_id is None:
            data.pop("concept_max_calls_per_job", None)
        return data


class AgreementCountRouteSettings(FrozenConfigModel):
    """Two independent counters must both read the application's total."""

    members: tuple[AgreementMemberKind, AgreementMemberKind]

    @field_validator("members")
    @classmethod
    def distinct_members(
        cls, value: tuple[AgreementMemberKind, AgreementMemberKind]
    ) -> tuple[AgreementMemberKind, AgreementMemberKind]:
        if value[0] == value[1]:
            raise ValueError("agreement members must be two distinct counters")
        return value


class CountLocalVlmSettings(FrozenConfigModel):
    """Decision 659: the local VLM that makes the count block's own calls.

    It converts a SAM English concept (``sam.concept_provider_id: local``) and reads a ``vlm``
    SOURCE counter. It is declared here, never derived from ``verification``: the post-edit
    verdict may be a cloud verifier while counting and translating stay on the local VLM. Every
    field is required. ``model_id`` is checked against the vision connection exactly like a local
    ``verification.model_id``; ``timeout_seconds`` is the client's outer deadline for these calls
    (a call's own deadline, ``sam.concept_timeout_seconds`` or the job's remaining time, only
    shortens it).
    """

    # Registry id (``vlm_provider_ids.PROVIDER_IDS``); only the local deployment is a local VLM.
    provider_id: str
    # Same lowercase identity grammar as ``VerificationSettings.model_id`` (protocol-bound).
    model_id: str = Field(pattern=r"^[a-z0-9][a-z0-9.-]{2,63}$")
    timeout_seconds: StrictFloat = Field(gt=0.0, allow_inf_nan=False)

    @field_validator("provider_id", mode="before")
    @classmethod
    def require_local_provider_id(cls, value: object) -> str:
        provider = role_provider_id(value, field="count_verification.local_vlm.provider_id")
        if provider != PROVIDER_LOCAL:
            raise ValueError(
                "count_verification.local_vlm.provider_id must be local: only the local "
                "deployment is a local VLM"
            )
        return provider


class GenerationQualificationSettings(CountVerifierQualificationSettings):
    """Generation pins are explicit in both measuring and consuming profiles."""

    report_sha256: Sha256Digest | None
    max_image_pixels: StrictInt = Field(ge=1)
    max_image_bytes: StrictInt = Field(ge=1)


class GenerationCountSettings(FrozenConfigModel):
    route: GenerationCountRouteKind
    use: Literal["attest", "qualify_only"]
    qualification: GenerationQualificationSettings

    @model_validator(mode="after")
    def check_binding(self) -> Self:
        if (self.use == "attest") != (self.qualification.report_path is not None):
            raise ValueError("generation attest alone requires a bound generation report")
        return self


class CountVerificationSettings(FrozenConfigModel):
    """R-256: the one count-verifier block of generation and correction (R3-COUNT-ROUTES).

    ``route: none`` skips count checks (316(2)): no route call and no qualification; every
    COUNT requirement ends ``completed_unverified``. Any other route needs ``use`` and the
    ``qualification`` block: ``qualify_only`` declares the route for the qualification runner
    only (jobs make no route call and end unverified); ``attest`` binds a passing report of
    exactly this route (R-073), verified at load (``count_qualification.verified_route``).
    The sub-blocks are present exactly for the counters the route or the relative source
    counter uses.
    """

    generation: GenerationCountSettings | None
    route: CountRouteKind
    use: Literal["attest", "qualify_only"] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    qualification: CountVerifierQualificationSettings | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    enforcement: CountRouteEnforcementSettings
    relative_count: RelativeCountSettings
    claude: ClaudeCountRouteSettings | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    sam: SamCountRouteSettings | None = Field(default=None, exclude_if=lambda value: value is None)
    gemini: GeminiCountRouteSettings | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    agreement: AgreementCountRouteSettings | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    # Decision 659: present exactly when this block makes a local VLM call of its own
    # (``uses_local_vlm``); an explicit ``null`` is how an overlay drops it.
    local_vlm: CountLocalVlmSettings | None = Field(
        default=None, exclude_if=lambda value: value is None
    )

    def uses_local_vlm(self) -> bool:
        """A local SAM concept translation or a ``vlm`` SOURCE counter makes a local call.

        A ``vlm`` ROUTE reads inside the verdict call and makes no call of its own.
        """

        sam = self.sam
        translates = (
            sam is not None
            and sam.concept_provider_id is not None
            and sam.concept_provider_id == PROVIDER_LOCAL
        )
        return translates or self.source_counter() == "vlm"

    def counters(self) -> tuple[CandidateCountKind, ...]:
        """The counters that read the candidate count (empty for ``none``)."""

        if self.route == "none":
            return ()
        if self.route == "agreement":
            return () if self.agreement is None else self.agreement.members
        return (self.route,)

    def source_counter(self) -> CountCounterKind | None:
        """Method B's independent SOURCE counter, or ``None`` (method A or ``none``)."""

        if self.route == "none":
            return None
        return self.relative_count.source_counter

    @model_validator(mode="after")
    def validate_route(self) -> CountVerificationSettings:
        if self.route == "none":
            if self.use is not None or self.qualification is not None:
                raise ValueError("count route none takes no use or qualification")
            if self.relative_count.method != "unverified":
                raise ValueError("count route none runs no count check: relative method unverified")
        else:
            if self.use is None or self.qualification is None:
                raise ValueError(f"count route {self.route} requires use and qualification")
            bound = self.qualification.report_path is not None
            if (self.use == "attest") != bound:
                raise ValueError(
                    "count route use attest requires the qualification report binding "
                    "(report_path, report_sha256), and only it"
                )
        if (self.route == "agreement") != (self.agreement is not None):
            raise ValueError("the agreement block belongs exactly to route agreement")
        counters = self.counters()
        source = self.source_counter()
        if source is not None and source in counters:
            raise ValueError(
                "relative_count source_counter must differ from the route and its agreement "
                "members (decision 317(3))"
            )
        needed = {*counters, *(() if source is None else (source,))}
        for kind in ("claude", "sam", "gemini"):
            if (kind in needed) != (getattr(self, kind) is not None):
                raise ValueError(
                    f"the {kind} block belongs exactly to a route, agreement member or "
                    f"source counter {kind}"
                )
        # G2j: every SAM use names its English concept (the route, an agreement member and method
        # B's source counter), so a source count asks SAM English, never the claim's own words.
        if self.sam is not None and self.sam.concept_timeout_seconds is None:
            raise ValueError(
                "count_verification.sam.concept_timeout_seconds belongs to every sam use: a "
                "route, an agreement member or the source counter (the English-concept call, "
                "decision 316(5))"
            )
        # Decision 659: the local VLM of the block's own calls is declared exactly when used.
        if self.uses_local_vlm() != (self.local_vlm is not None):
            raise ValueError(
                "count_verification.local_vlm belongs exactly to a local sam concept provider "
                "or a vlm source counter (set it null when neither is used)"
            )
        return self


# Protocol-bound: the largest seed the editor wire carries (``EditRequest.seed``) and the
# stored placement record accepts (``AutomaticPlacementRecord.editor_seed``,
# ``OperatorReviewDecisionFile.editor_seed``): a non-negative signed 64-bit integer. It is not
# the VLM sampler's int32 seed (``MAX_SEED``); a unit test keeps the three equal.
EDITOR_SEED_WIRE_MAX: Final = 0x7FFF_FFFF_FFFF_FFFF


class StructureCalibrationRecord(FrozenConfigModel):
    """The calibration run that qualified the structural-check thresholds (R-028)."""

    run_id: RegistryId
    report_sha256: Sha256Digest


class CorrectionReviewSettings(FrozenConfigModel):
    mode: Literal["always_review", "policy_selectable", "automatic"]
    # Frozen before the human sees an F4 proposal; null explicitly delegates seed
    # selection to the chosen editor. Shipped correction profiles declare it.
    placement_editor_seed: StrictInt | None = Field(default=None, ge=0, le=EDITOR_SEED_WIRE_MAX)
    # R3-AUTO-MODE: both keys exist only in automatic mode and must then be explicit.
    # ``refuse`` keeps the runtime from attesting protected-evidence completeness for a
    # plan (PM rule 2); ``deployment_attests_no_masks`` is the deployment owner's own
    # declaration that no protected masks exist, equal to what a reviewer attests today.
    automatic_protected_evidence: Literal["refuse", "deployment_attests_no_masks"] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    # ``structure_verified`` lets a global edit auto-pass only when the structural check
    # passes with a trusted verifier; ``completed_unverified_only`` never auto-passes it
    # (PM rule 5: no calibrated structural metric set is qualified yet).
    automatic_global_pass: Literal["completed_unverified_only", "structure_verified"] | None = (
        Field(default=None, exclude_if=lambda value: value is None)
    )
    # RC-6 (negplan): ``refuse`` keeps G29 refusing every non-host RegionSelection.ALL region
    # (today's behaviour); ``allow_all_within_limits`` admits automatic ALL selections bounded
    # by ``support_preview.max_plural_candidates`` and existing operation/envelope gates.
    # Required when ``mode == "automatic"``, no source default, forbidden outside automatic mode.
    automatic_plural_approval: Literal["refuse", "allow_all_within_limits"] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    # R-028 (decision 512): ``structure_verified`` is refused unless the profile names the
    # calibration that qualified its thresholds (the run id and the sha256 of the calibration
    # report); any other value must not carry one. Omitted from dumps while absent.
    structure_calibration: StructureCalibrationRecord | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    # The final-count policy (decision 295 F4), the qualification (R-073) and the relative
    # method (decision 304) live in the top-level ``count_verification`` block (R-256).
    # R3-POLICY-CHOICES (decisions 315, 319(3)): how an optional check that the verifier
    # could not read, or that failed, weighs on the final status. ``block`` (today) sends
    # the result to review; ``advisory`` lets it pass as a distinct, labelled advisory
    # pass. Mandatory failures, untrusted or disagreeing verifiers and every other review
    # reason are never affected. Required in every profile.
    optional_check_policy: Literal["block", "advisory"]
    optional_violation_policy: Literal["block", "advisory"]
    # R-193..R-195: null keeps the automatic ADD terminal (G02) unchanged.
    automatic_add: AutomaticAddSettings | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    # Decision 295 F2: null keeps every count region terminal (G29) unchanged.
    automatic_count_removal: AutomaticCountRemovalSettings | None = Field(
        default=None, exclude_if=lambda value: value is None
    )

    @model_validator(mode="before")
    @classmethod
    def refuse_legacy_count_keys(cls, value: object) -> object:
        # Moved, never mapped silently (R3-COUNT-ROUTES migration).
        if isinstance(value, Mapping):
            present = [key for key in LEGACY_COUNT_REVIEW_KEYS if key in value]
            if present:
                raise ValueError(
                    f"correction.review {', '.join(present)} moved to the top-level "
                    "count_verification block (route, use, qualification, relative_count)"
                )
        return value

    @model_validator(mode="after")
    def validate_automatic_keys(self) -> CorrectionReviewSettings:
        if self.optional_violation_policy == "advisory" and self.optional_check_policy == "block":
            raise ValueError(
                "optional_policy_inconsistent: optional_violation_policy advisory requires "
                "optional_check_policy advisory"
            )
        if self.automatic_add is not None and self.mode != "automatic":
            raise ValueError("automatic_add review settings require review mode automatic")
        if self.automatic_count_removal is not None and self.mode != "automatic":
            raise ValueError(
                "automatic_count_removal review settings require review mode automatic"
            )
        automatic_keys = (
            self.automatic_protected_evidence,
            self.automatic_global_pass,
            self.automatic_plural_approval,
        )
        if self.mode == "automatic":
            if any(value is None for value in automatic_keys):
                raise ValueError(
                    "automatic review requires automatic_protected_evidence, "
                    "automatic_global_pass and automatic_plural_approval"
                )
        elif any(value is not None for value in automatic_keys):
            raise ValueError("automatic_* review settings require review mode automatic")
        if (self.automatic_global_pass == "structure_verified") != (
            self.structure_calibration is not None
        ):
            raise ValueError(
                "structure_calibration is required by, and only valid with, "
                "automatic_global_pass structure_verified"
            )
        return self


class CorrectionCandidatePolicySettings(FrozenConfigModel):
    """Primary editor order plus the separate editor fallback list (decision 282c).

    The route chain is ``ordered_service_ids`` then ``fallback_service_ids``; a later
    route runs only after every earlier route ended without a completed result. Edit
    rounds (``execution.max_edit_rounds``) re-edit with the same route and never count
    routes. Tracked profiles state ``fallback_service_ids`` explicitly, even when empty.
    A placement job (F4 child or automatic ADD) runs only the first ordered route its
    record binds; a configured chain beyond it is skipped as
    ``fallback_not_applicable_to_placement`` in the job timeline and disposition.
    """

    mode: Literal["single", "ordered", "capability_aware"]
    # No source count ceiling (decision 315): the deployment's route topology is the limit; each
    # id keeps its pattern and the lists keep uniqueness (``validate_service_ids``).
    ordered_service_ids: tuple[str, ...] = Field(min_length=1)
    # Explicit empty lists disable fallback and remain in the settings identity.
    fallback_service_ids: tuple[str, ...]

    @field_validator("ordered_service_ids", "fallback_service_ids")
    @classmethod
    def validate_service_ids(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if len(value) != len(set(value)):
            raise ValueError("candidate editor service IDs must be unique")
        if any(re.fullmatch(r"[a-z0-9][a-z0-9._-]{0,127}", item) is None for item in value):
            raise ValueError("candidate editor service ID is invalid")
        return value

    @model_validator(mode="after")
    def validate_mode(self) -> CorrectionCandidatePolicySettings:
        if self.mode == "single" and (
            len(self.ordered_service_ids) != 1 or self.fallback_service_ids
        ):
            raise ValueError("single candidate policy requires exactly one service")
        if set(self.ordered_service_ids).intersection(self.fallback_service_ids):
            raise ValueError("editor fallback list repeats an ordered editor service")
        return self

    @property
    def route_chain(self) -> tuple[str, ...]:
        """Every route a correction job may try, primary order first."""

        return (*self.ordered_service_ids, *self.fallback_service_ids)


class PreservationMetricCalibrationSettings(FrozenConfigModel):
    """Hash-bound calibration evidence that a route's ``gate`` mode must present at load."""

    manifest_path: StrictStr = Field(min_length=1)
    manifest_sha256: Sha256Digest
    # The manifest binds the pre-registration digest; load re-hashes this file against it.
    pre_registration_path: StrictStr = Field(min_length=1)
    max_miss_rate_upper_bound: StrictFloat = Field(gt=0.0, lt=1.0, allow_inf_nan=False)
    confidence: StrictFloat = Field(gt=0.0, lt=1.0, allow_inf_nan=False)


class PreservationMetricSettings(FrozenConfigModel):
    """Exterior-preservation metric (R-060): parameters and, for ``gate``, its calibration."""

    parameters: PreservationMetricParameters
    calibration: PreservationMetricCalibrationSettings | None = None


class CorrectionTechnicalVerificationSettings(FrozenConfigModel):
    max_candidate_bytes: StrictInt = Field(ge=1)
    max_image_pixels: StrictInt = Field(ge=1)
    outside_support_mode: Literal["off", "report", "gate"]
    max_outside_support_change_ratio: StrictFloat = Field(ge=0.0, le=1.0)
    max_protected_change_ratio: StrictFloat = Field(ge=0.0, le=1.0)
    pixel_change_threshold: StrictInt = Field(ge=0, le=255)
    fixed_canvas_width: StrictInt | None = Field(ge=1)
    fixed_canvas_height: StrictInt | None = Field(ge=1)
    preservation_metric: PreservationMetricSettings | None

    @model_validator(mode="after")
    def validate_geometry(self) -> CorrectionTechnicalVerificationSettings:
        metric = self.preservation_metric
        if self.outside_support_mode == "gate" and (metric is None or metric.calibration is None):
            raise ValueError(
                "outside_support_mode: gate requires calibration; configure "
                "preservation_metric with a hash-bound calibration manifest"
            )
        if metric is not None:
            if self.outside_support_mode == "off":
                raise ValueError("preservation_metric requires outside_support_mode report or gate")
            if self.outside_support_mode == "report" and metric.calibration is not None:
                raise ValueError("outside_support_mode report is uncalibrated; drop calibration")
        if not math.isfinite(
            self.max_outside_support_change_ratio + self.max_protected_change_ratio
        ):
            raise ValueError("technical verification ratios must be finite")
        if (self.fixed_canvas_width is None) != (self.fixed_canvas_height is None):
            raise ValueError("fixed technical canvas dimensions must be paired")
        if (
            self.fixed_canvas_width is not None
            and self.fixed_canvas_height is not None
            and self.fixed_canvas_width * self.fixed_canvas_height > self.max_image_pixels
        ):
            raise ValueError("fixed technical canvas exceeds the pixel budget")
        return self


class CorrectionPreservationSettings(FrozenConfigModel):
    """Explicit per-route preservation strategy (R2 WP11, PX-01).

    ``native_only`` uses the raw candidate as the final image. ``deterministic_composite``
    keeps the raw candidate and writes a separate lossless PNG that takes candidate
    pixels only inside the reviewed support mask. Every key is required so that a
    profile cannot omit a composite setting; they are null for ``native_only``.

    ``max_feather_pixel_passes`` bounds the CPU work of the inner seam band: the route's
    ``inner_feather_px + 2 * mask_dilation_px`` times its technical ``max_image_pixels``
    must not exceed it. One
    pass costs about 17 ns per pixel on the development host (N035); the composite also
    stops at cancellation or the candidate deadline inside the loop. Each request is
    checked again on its own pixels before the editor call and in the composite
    (``composite_feather_budget_exceeded``, refused, never a narrower band).

    ``candidate_color_metadata`` declares the colour metadata of the route's raw
    candidates (R2 WP12-A0 P3-A; PM decision pending user review). ``untagged`` means
    the editor writes no iCCP, gAMA, cHRM or sRGB, so a source that carries an ICC
    profile, gAMA or cHRM is refused before the editor call with an advanceable pre-call
    code. A source whose only colour metadata is an sRGB chunk is compatible with an
    untagged candidate, which is then recorded as read as sRGB (R2 WP12-A2 decision 25).
    ``undeclared`` keeps only the post-call comparison.

    ``mask_dilation_px`` (R2 WP12-A2 decision 30) grows the reviewed support mask by that
    many chessboard pixels for both the editor mask or guide and the composite, so the
    band becomes edit-permitted only on this route; the band is recorded separately.
    ``max_resolution`` (decision 35) bounds the longest side sent to the editor: a larger
    source is downscaled (configured filter, aspect kept, sides rounded down to the route's size
    multiple, masks nearest-neighbour), and the candidate is resized back with the
    route's ``restore_resample`` and composited inside the mask only. ``mask_dilation_px``
    is required since G9a (decision 315; 0 means no growth); ``max_resolution`` is also
    required, with explicit null meaning no transform.
    ``mask_dilation_scope`` (decision 973) selects whether ``mask_dilation_px`` applies to
    ``all`` edits or ``remove_only`` (pure ``REMOVE`` edits without forbidden region kinds,
    ``COUNT`` selections, active layout/relation envelopes, or ``object_fit``; other edits run
    with effective dilation 0); a selective scope requires ``deterministic_composite``.
    Decision 1004 adds a non-empty, duplicate-free list of edit operation kinds (for example
    ``[remove, replace, attribute]``): the plan is dilated only when every edit's operation is
    listed, under the same region, count, envelope and ``object_fit`` exclusions as
    ``remove_only`` (``remove_only`` is the list ``[remove]``). A selective scope with a
    nonzero ``mask_dilation_px`` needs ``mask_dilation_px >= inner_feather_px``: a narrower band
    leaves the seam ramp on the old object edge and keeps its colour in the composite.
    ``restore_resample`` is required (R-255). A non-default value requires
    ``deterministic_composite``.
    """

    strategy: Literal["native_only", "deterministic_composite"]
    inner_feather_px: StrictInt | None = Field(ge=0)
    png_compress_level: StrictInt | None = Field(ge=0, le=MAX_PNG_COMPRESS_LEVEL)
    max_feather_pixel_passes: StrictInt | None = Field(ge=0)
    candidate_color_metadata: Literal["untagged", "undeclared"] | None
    # R3-EXPLICIT-CONFIG (decision 314): the Pillow filter that restores a downscaled
    # candidate to the source size; required key, null for ``native_only``.
    restore_resample: Literal["bilinear", "bicubic", "lanczos"] | None
    source_resample: Literal["bilinear", "bicubic", "lanczos"] | None
    mask_dilation_px: StrictInt = Field(ge=0)
    mask_dilation_scope: Literal["all", "remove_only"] | tuple[MaskDilationOperation, ...]
    max_resolution: StrictInt | None = Field(ge=1)

    @field_validator("mask_dilation_scope")
    @classmethod
    def validate_mask_dilation_scope(cls, value: str | tuple[str, ...]) -> str | tuple[str, ...]:
        if isinstance(value, tuple) and (not value or len(set(value)) != len(value)):
            raise ValueError("mask_dilation_scope operation list must be non-empty and unique")
        return value

    @model_validator(mode="after")
    def validate_strategy_settings(self) -> CorrectionPreservationSettings:
        composite_values = (
            self.inner_feather_px,
            self.png_compress_level,
            self.max_feather_pixel_passes,
            self.candidate_color_metadata,
            self.restore_resample,
            self.source_resample,
        )
        if self.strategy == "native_only" and any(item is not None for item in composite_values):
            raise ValueError("native_only preservation must set composite settings to null")
        if self.strategy == "native_only" and (
            self.mask_dilation_px or self.max_resolution is not None
        ):
            raise ValueError(
                "mask_dilation_px and max_resolution require deterministic_composite, which "
                "restores source pixels outside the mask"
            )
        if self.strategy == "native_only" and self.mask_dilation_scope != "all":
            raise ValueError(
                "a selective mask_dilation_scope (remove_only or an operation list) requires "
                "deterministic_composite"
            )
        if self.strategy == "deterministic_composite" and any(
            item is None for item in composite_values
        ):
            raise ValueError(
                "deterministic_composite requires inner_feather_px, compression, the feather "
                "pass bound, candidate_color_metadata, restore_resample and source_resample"
            )
        if self.inner_feather_px is not None and dilation_inside_feather(
            self.mask_dilation_scope, self.mask_dilation_px, self.inner_feather_px
        ):
            raise ValueError(DILATION_BELOW_FEATHER_MESSAGE)
        return self


class CorrectionCloudBudgetSettings(FrozenConfigModel):
    # Configurable (decisions 314, 322): required profile values with no source cap (decision
    # 315). Every committed profile sets 1. The separately billed planner and cloud editor routes
    # consume one reserved logical call each, so the runtime and routes refuse a larger
    # count with CloudLogicalCallCapabilityError (capability-bound, not a policy ceiling).
    # Spend is bounded by the per-role ledger limits; counted retries are per role
    # (``transport_retries`` of the Gemini editor, planner and diagnostic blocks).
    max_planner_logical_calls: StrictInt = Field(ge=1)
    max_editor_logical_calls: StrictInt = Field(ge=1)
    # Safety-bound, not a profile key: an ambiguous outcome (timeout, lost connection) is never
    # retried, because a retry could pay twice (candidate_settings_from_runtime passes false).

    @model_validator(mode="before")
    @classmethod
    def refuse_retired_transport_attempts(cls, value: object) -> object:
        if isinstance(value, Mapping) and "max_safe_transport_attempts" in value:
            raise ValueError(
                "cloud_budget.max_safe_transport_attempts is retired; state transport_retries "
                "on editor.gemini, requirement_planner.gemini_planner or vlm_diagnostic"
            )
        return value


class SupportPreviewSettings(FrozenConfigModel):
    """Explicit budgets for frozen SAM previews and interaction support."""

    envelope_dilation_px: StrictInt = Field(ge=0)
    max_envelope_fraction: StrictFloat = Field(gt=0.0, le=1.0)
    max_plural_candidates: StrictInt = Field(ge=1, le=SAM_QUERY_MAX_CANDIDATES)
    preview_max_side: StrictInt = Field(ge=1)
    expected_external_sam_provenance: SamProvenance | None
    # N055 / user decision 148: reviewed relation support beyond both participant masks.
    # Required, no source default. ``disabled`` refuses every relation approval;
    # ``reviewed_hull`` only makes the v4 operator approval gate reachable.
    relation_envelope_mode: Literal["disabled", "reviewed_hull"]
    # R3-COUNT-SAME-TARGET: two instances selected by different counted removals are one
    # physical instance when their intersection covers at least this fraction of the
    # smaller mask; such a pair of removals refuses (``count_removal_shared_instance``).
    # Required, no source default; the profiles document 0.5 (provisional, not yet
    # calibrated on live SAM masks).
    same_instance_min_overlap: StrictFloat = Field(gt=0.0, le=1.0, allow_inf_nan=False)
    # R3-EXPLICIT-CONFIG (decision 314; was a source constant, user decision 148): the
    # largest per-group, aggregate and final support fraction a reviewed relation envelope
    # may use. Required, no source default; the profiles state 0.4, the decision 148 value.
    relation_envelope_fraction_ceiling: StrictFloat = Field(gt=0.0, le=1.0, allow_inf_nan=False)
    # Allowed normalized box-size expansion per edge around a VLM ROI selector box to
    # tolerate minor detector framing overhang and pixel quantization before rejecting a
    # candidate mask as out of scope. Required, no source default.
    source_selector_box_margin_fraction: StrictFloat = Field(ge=0.0, le=1.0, allow_inf_nan=False)
    # Minimum fraction of a candidate mask's pixels that must fall inside the unpadded
    # VLM ROI selector box so minor boundary spillover passes while external masks fail
    # closed. Required, no source default.
    source_selector_min_mask_inside_fraction: StrictFloat = Field(
        gt=0.0, le=1.0, allow_inf_nan=False
    )

    @model_validator(mode="after")
    def relation_cap_within_ceiling(self) -> SupportPreviewSettings:
        # Decision 148 (PM decision pending user review, C07 attempt 2): with relation
        # support enabled the configured cap may only be lowered, never raised past the
        # approved ceiling, because the same value bounds the group and final support.
        if (
            self.relation_envelope_mode == "reviewed_hull"
            and self.max_envelope_fraction > self.relation_envelope_fraction_ceiling
        ):
            raise ValueError(
                "max_envelope_fraction exceeds the relation envelope ceiling "
                f"{self.relation_envelope_fraction_ceiling}"
            )
        return self


class ObjectFitSettings(FrozenConfigModel):
    """Object-fit margin for object-replacement edits (R3-OBJECT-FIT, decisions 473, 474).

    Required in every profile, no source default. ``enabled: false`` is today's behaviour and
    carries null values; ``enabled: true`` is the administrator's labelled permission to give a
    replaced object's support a centred margin (its bounding box scaled by ``factor``), clipped
    to the frame, the user mask, every protected mask and every other region's support. The
    margin is extra editable support and is reported as such. ``per_side_cap_px`` (null = no
    cap) bounds how far one side may grow; ``keep_aspect`` shrinks the scale uniformly instead
    of clipping a side alone. No source ceiling: ``factor`` is a deployment choice (decision 315).
    """

    enabled: StrictBool
    factor: StrictFloat | None = Field(gt=1.0, allow_inf_nan=False)
    per_side_cap_px: StrictInt | None = Field(ge=1)
    keep_aspect: StrictBool | None

    @model_validator(mode="after")
    def validate_enabled_shape(self) -> ObjectFitSettings:
        if self.enabled:
            if self.factor is None or self.keep_aspect is None:
                raise ValueError("object_fit enabled requires factor and keep_aspect")
        elif (
            self.factor is not None
            or self.per_side_cap_px is not None
            or self.keep_aspect is not None
        ):
            raise ValueError(
                "object_fit disabled must set factor, per_side_cap_px and keep_aspect to null"
            )
        return self


def validate_knowledge_client_url(
    base_url: str, *, allow_remote_endpoint: bool, label: str = "knowledge client"
) -> str:
    """Validate and normalize the knowledge-v1 client origin (R3-A3, ATK-PRO-01/06).

    The value is an origin only (scheme, host and explicit port); the versioned route
    prefix is a protocol constant added by the client. A loopback IP literal may use
    plain HTTP. Every other host needs HTTPS and the explicit remote approval. A file,
    UNC or other non-HTTP scheme is refused, so no shared-filesystem path can stand in
    for the protocol.
    """

    if not isinstance(base_url, str) or not base_url:
        raise ValueError(f"{label} base_url is required")
    if any(ord(character) < 33 or ord(character) == 127 for character in base_url):
        raise ValueError(f"{label} base_url contains a control or space character")
    parsed = urlsplit(base_url)
    scheme = parsed.scheme.lower()
    if scheme not in {"http", "https"}:
        raise ValueError(f"{label} base_url must use HTTP or HTTPS")
    if parsed.username is not None or parsed.password is not None:
        raise ValueError(f"{label} base_url must not contain credentials")
    if parsed.query or parsed.fragment or parsed.path not in {"", "/"}:
        raise ValueError(f"{label} base_url must be an origin without path or query")
    try:
        port = parsed.port
    except ValueError as error:
        raise ValueError(f"{label} base_url port is invalid") from error
    if parsed.hostname is None or port is None:
        raise ValueError(f"{label} base_url must include an explicit host and port")
    if port == 0:
        # Port 0 is not a connectable destination (R3-A3 review 2 F5).
        raise ValueError(f"{label} base_url port must be between 1 and 65535")
    try:
        address: ipaddress.IPv4Address | ipaddress.IPv6Address | None = ipaddress.ip_address(
            parsed.hostname
        )
    except ValueError:
        address = None
    from image_correction.qwen_client import endpoint_is_loopback

    loopback = endpoint_is_loopback(base_url)
    if not loopback and not allow_remote_endpoint:
        raise ValueError(f"a non-loopback {label} endpoint requires explicit approval")
    if not loopback and scheme != "https":
        raise ValueError(f"a non-loopback {label} endpoint must use HTTPS")
    if address is not None:
        literal = canonical_ip_host(address)
        host = f"[{literal}]" if address.version == 6 else literal
    else:
        host = parsed.hostname.casefold()
    # Reuse the outbound consumer's parser; profile widths are not deployment ceilings.
    from httpx import URL, InvalidURL

    try:
        URL(base_url)
    except InvalidURL as error:
        raise ValueError(f"{label} base_url is invalid for the HTTP client: {error}") from error
    return f"{scheme}://{host}:{port}"


class CorrectionReferenceKnowledgeSettings(FrozenConfigModel):
    """Outbound client of the knowledge-v1 automatic-bundle routes (R3-A3).

    Correction reaches the knowledge service only through the versioned HTTP contract,
    authenticated as the scoped ``correction_retrieval`` principal whose key is a direct
    ``.secrets`` child. Every byte bound is enforced while streaming, before the body
    is buffered. ``max_attempts`` counts transport attempts of one idempotent call
    (create is idempotent on the job, ledger and destination; reads are safe), and
    ``total_deadline_seconds`` bounds the whole retrieval including blob downloads.
    """

    # Names the consumer in error messages; the generation client subclasses this model.
    _label: ClassVar[str] = "correction knowledge client"

    base_url: str = Field(min_length=1)
    allow_remote_endpoint: StrictBool
    api_key_file: str = Field(min_length=1)
    tls_ca_bundle_file: str | None
    connect_timeout_seconds: StrictFloat = Field(gt=0.0, allow_inf_nan=False)
    read_timeout_seconds: StrictFloat = Field(gt=0.0, allow_inf_nan=False)
    total_deadline_seconds: StrictFloat = Field(gt=0.0, allow_inf_nan=False)
    max_attempts: StrictInt = Field(ge=1)
    retry_backoff_seconds: StrictFloat = Field(ge=0.0, allow_inf_nan=False)
    cancel_poll_interval_seconds: StrictFloat = Field(gt=0, allow_inf_nan=False)
    max_bundle_bytes: StrictInt = Field(ge=1_024)
    max_blob_bytes: StrictInt = Field(ge=1)
    max_total_blob_bytes: StrictInt = Field(ge=1)
    allowed_media_types: tuple[str, ...] = Field(
        min_length=1, max_length=len(KNOWLEDGE_AUTO_BUNDLE_MEDIA_TYPES)
    )

    @model_validator(mode="before")
    @classmethod
    def require_explicit_profile(cls, value: object) -> object:
        if not isinstance(value, Mapping):
            return value
        if set(cls.model_fields) - set(value):
            raise ValueError(f"{cls._label} must declare every setting explicitly")
        return value

    @field_validator("api_key_file")
    @classmethod
    def require_secret_child(cls, value: str) -> str:
        _require_direct_secret_child(value, f"{cls._label} API key file")
        return value

    @field_validator("allowed_media_types")
    @classmethod
    def validate_media_types(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if len(value) != len(set(value)):
            raise ValueError(f"{cls._label} media types must be unique")
        if set(value).difference(KNOWLEDGE_AUTO_BUNDLE_MEDIA_TYPES):
            raise ValueError(f"{cls._label} media type has no raster check")
        return value

    @model_validator(mode="after")
    def validate_client(self) -> Self:
        label = self._label
        normalized = validate_knowledge_client_url(
            self.base_url, allow_remote_endpoint=self.allow_remote_endpoint
        )
        if normalized != self.base_url:
            raise ValueError(f"{label} base_url must be in canonical form")
        validate_ca_bundle_setting(self.tls_ca_bundle_file, base_url=self.base_url, label=label)
        values = (
            self.connect_timeout_seconds,
            self.read_timeout_seconds,
            self.total_deadline_seconds,
            self.retry_backoff_seconds,
        )
        if any(not math.isfinite(value) for value in values):
            raise ValueError(f"{label} timeouts must be finite")
        if self.total_deadline_seconds <= self.retry_backoff_seconds * (self.max_attempts - 1):
            raise ValueError(f"{label} deadline cannot cover its retries")
        if self.max_total_blob_bytes < self.max_blob_bytes:
            raise ValueError(f"{label} total blob budget is below one blob")
        return self


class CorrectionReferenceMultipassSettings(FrozenConfigModel):
    """Required object-pass policy, with no operational source defaults."""

    enabled: StrictBool
    # Protocol-bound inventory bound, matching the maximum reference inventory.
    max_passes: StrictInt = Field(ge=1)
    object_overflow_policy: Literal["refuse", "subset_non_mandatory"]
    pass_timeout_seconds: StrictFloat = Field(gt=0, allow_inf_nan=False)


class CorrectionNegationJudgementSettings(FrozenConfigModel):
    """Who proves a correction keyword's clause negation-free (T4; N086 proposal 4).

    ``ledger`` (the documented default, decisions 576, 577) takes polarity from the planner's
    checked item of the requirement (``polarity_authority``; it needs
    ``requirement_planner.language_fields.mode: required``, else every keyword is
    ``negation_scope_unproven``); no word is read. ``vlm`` asks the VLM stage that serves the
    reference audit, once per job and in any language, whether each pending keyword is negated
    in the ORIGINAL request; ``timeout_seconds`` bounds that one call. Only ``vlm`` takes a
    timeout, so no setting is silently ignored.

    ``second_reader`` (decision 712) is the edit path's form of the generation rule: a keyword
    needs the planner's checked item (as under ``ledger``) AND the affirmation of the profile's
    ``language_fields.reviewed_second_reader``, which brings its own provider, model and timeout
    (so ``timeout_seconds`` is null here). The load refuses it unless that reader is a ``judge``,
    the planner authority is listed and no other judge, frozen reuse, split budget or merged step
    could decide a keyword.
    """

    mode: Literal["ledger", "vlm", "second_reader"]
    timeout_seconds: StrictInt | None = Field(ge=1)

    @model_validator(mode="before")
    @classmethod
    def require_explicit_profile(cls, value: object) -> object:
        if isinstance(value, Mapping) and set(cls.model_fields) - set(value):
            raise ValueError("correction negation judgement must declare every setting")
        return value

    @model_validator(mode="after")
    def validate_mode(self) -> Self:
        if (self.mode == "vlm") != (self.timeout_seconds is not None):
            raise ValueError("only negation judgement mode vlm takes timeout_seconds")
        return self


class CorrectionReferenceSettings(FrozenConfigModel):
    """Automatic reference retrieval in correction (R3-A3, decisions 155-157).

    ``off`` makes no knowledge call and leaves every request, prompt, evidence and
    result byte unchanged; its block is then omitted from configuration dumps, so the
    configuration digest of every existing profile stays the same (PM decision pending
    user review). ``auto`` retrieves one frozen multi-keyword bundle per job.

    ``total_reference_limit`` joins the policy and the route's qualified
    ``max_reference_images`` in the per-route cap. ``per_keyword_max_references`` bounds
    how many references one keyword may fill. ``max_audit_reference_images`` and
    ``max_identity_reference_images`` bound the references one Qwen audit or identity
    call may carry beside its source or candidate image; ``max_keywords`` bounds one
    bundle request.

    ``use_lease_ttl_seconds`` bounds one consumer dispatch, further capped by the
    current bundle and execution authorization expiry. ``expiry_safety_margin_seconds``
    is subtracted from that deadline. Both are explicit profile values and use the
    same registry clock; neither extends rights or changes off-mode serialization.

    Plan synthesis (R3-A3 attempt 2, T1): ``synthesize_mismatch_edits`` lets a keyword
    that the reference audit finds present but wrong, with no planned edit, get one
    system-composed ``mismatch_edit_operation`` edit before the review bundle is frozen.
    ``synthesize_absent_add`` publishes a placement proposal for an absent keyword through
    the existing Qwen path. It requires placement planning, a semantic guard and
    ``review_required`` placement approval; only an F4-attested child executes the ADD.
    That child uses automatic references through parent-bound authority rechecked at
    dispatch (decision 190c). The flag stays ``false`` in every tracked profile until the
    A5 on/off evaluation (decision 162b). With a flag off the keyword stays text-only
    and caps the job.

    ``negation_judgement`` (R3-ADD-OPTIONS option 4) selects the clause proof and is a required
    key in every block (G9b); the configuration digest of a profile with a reference block now
    includes it (re-pinned by the PM). ``vlm`` needs mode ``auto``.
    """

    mode: Literal["off", "auto"]
    trigger: Literal["on_vlm_mismatch", "always"]
    total_reference_limit: StrictInt = Field(ge=0)
    per_keyword_max_references: StrictInt = Field(ge=1)
    max_keywords: StrictInt = Field(ge=1)
    max_audit_reference_images: StrictInt = Field(ge=0)
    max_identity_reference_images: StrictInt = Field(ge=0)
    synthesize_mismatch_edits: StrictBool
    mismatch_edit_operation: Literal["replace", "attribute"]
    synthesize_absent_add: StrictBool
    retention_sweep_interval_seconds: StrictFloat = Field(gt=0, allow_inf_nan=False)
    expiry_safety_margin_seconds: StrictFloat = Field(ge=0, allow_inf_nan=False)
    use_lease_ttl_seconds: StrictFloat = Field(gt=0, allow_inf_nan=False)
    knowledge: CorrectionReferenceKnowledgeSettings | None
    multipass: CorrectionReferenceMultipassSettings
    # Decision 555 (1A): the provider of the auto-reference planning judges (the reference audit and
    # the negation judgement). Every block names it, ``off`` included, and a dump keeps it so a dump
    # loads again; the evidence of a ``local`` judge carries no receipt, so its bytes are unchanged.
    judge_provider_id: StrictStr
    # Decision 555 (1A) fix round 1: the per-job call limit of the Gemini reference_judge stage
    # (audit and negation calls), passed to the ledger as the stage role cap. An integer of at
    # least one, or an explicit null (unlimited; the window, day, stage and USD caps still
    # hold). Required in every block; read only when judge_provider_id is gemini.
    judge_max_calls_per_job: CallLimit
    # Required key with no default (G9b, decision 315); always dumped, so a dump loads again.
    negation_judgement: CorrectionNegationJudgementSettings
    frozen_reuse_unproven_negation: Literal["refuse", "allow"]
    catalogue: CorrectionReferenceCatalogueSettings | None

    @field_validator("judge_provider_id", mode="before")
    @classmethod
    def require_current_judge_provider_id(cls, value: object) -> str:
        return role_provider_id(value, field="correction.references.judge_provider_id")

    @model_validator(mode="before")
    @classmethod
    def require_explicit_profile(cls, value: object) -> object:
        if not isinstance(value, Mapping):
            return value
        if set(cls.model_fields) - set(value):
            raise ValueError("correction references must declare every setting explicitly")
        return value

    @model_validator(mode="after")
    def validate_mode(self) -> CorrectionReferenceSettings:
        if self.use_lease_ttl_seconds <= self.expiry_safety_margin_seconds:
            raise ValueError("reference lease TTL must exceed the expiry safety margin")
        if self.mode == "off":
            if self.knowledge is not None:
                raise ValueError("references mode off cannot claim a knowledge client")
            if self.negation_judgement.mode != "ledger":
                raise ValueError("negation judgement mode vlm needs references mode auto")
            if self.judge_provider_id != PROVIDER_LOCAL:
                raise ValueError("a cloud reference judge needs references mode auto")
            return self
        if self.knowledge is None:
            raise ValueError("references mode auto requires the knowledge client block")
        # Attempt 2 (T2): every matched keyword is audited in both triggers, because the
        # audit is also the prompt-consistency check of its reference.
        if self.max_audit_reference_images < 1:
            raise ValueError("references mode auto needs at least one audit reference")
        if self.max_identity_reference_images < 1:
            raise ValueError("references mode auto needs at least one identity reference")
        if self.catalogue is not None:
            if self.judge_provider_id != PROVIDER_LOCAL:
                raise ValueError("correction reference catalogue requires a local reference audit")
            self.catalogue.selection.require_stage_capacity(self.max_keywords)
        return self


def _omit_off_references(value: CorrectionReferenceSettings | None) -> bool:
    """Omit an absent or ``off`` reference block from dumps (configuration digest)."""

    return value is None or (
        value.mode == "off" and not value.multipass.enabled and value.catalogue is None
    )


# Protocol-bound: a batched chain exists only above the per-request maximum, so it has at
# least two passes; a profile must fit that shortest chain.
SHORTEST_EDIT_BATCH_CHAIN_PASSES = 2


class CorrectionBestEffortEditSettings(FrozenConfigModel):
    """Whether an automatic job may return its source when its routes require a mask.

    Decisions 375, 376, 378 and 384: a job that cannot be planned or supported delivers an
    image whenever one can be made, labelled ``unverified`` (never ``passed``). ``enabled``
    is the deployment's choice; every tracked profile declares it and a missing or
    non-boolean value is refused. ``candidate_settings_from_runtime`` maps it to the
    coordinator's source-only delivery (R3-ALWAYS-IMAGE E8).
    """

    enabled: StrictBool


class CorrectionPlanningDispatchSettings(FrozenConfigModel):
    """Whether an automatic edit stopped in planning may reach the editor once (decision 1048).

    ``after_open_questions`` (path A): a trusted plan stopped only by the audit's open questions
    is sent as planned. ``unplanned_with_user_scope`` (path B): an ``edit-v1`` job with no usable
    plan is sent once, scoped by the user's mask or a request-level global grant. Either result is
    unverified (gate G40), never passed. Both are deployment choices: every tracked profile that
    declares ``best_effort_edit`` declares them, there is no source default, and a missing or
    non-boolean value is refused. ``true`` needs ``correction.review.mode: automatic``
    (``CorrectionSettings``). ``candidate_settings_from_runtime`` maps both to the coordinator.

    Decision 1052 extends path B to an edit of the generation API, one choice per key, each
    declared and validated the same way. ``unplanned_from_generation`` admits that leg with the
    user's references and the request's own ``edit_scope``. ``implied_whole_image_scope`` also
    admits a request that names no scope, recorded as ``implied``. ``after_unplanned_violation``
    also admits a violation the plan lacks. ``deliver_unplanned_edit`` delivers such an edit
    instead of the unedited source when both carry the same label. The last three need the first,
    and the first needs ``unplanned_with_user_scope``.

    Decisions 1065 and 1066 extend path B by one behaviour per key, declared and validated the same
    way. ``after_unobserved_target`` admits a stop where the audit could not observe a required
    row. ``carry_unsent_inputs`` admits a request that holds an ``enhanced_prompt`` or
    ``user_selections``: the editor still gets only the typed instruction, and the record names
    what was not sent. Both need ``unplanned_with_user_scope``.
    ``after_unusable_planner_reply`` sends a generation-API edit whose planner replied, but
    unusably, so it needs ``unplanned_from_generation``. A planner that did not answer (outage,
    deadline, rate limit) keeps its own stop, except in a fresh call made after an unusable reply
    (decision 1076). A safety-blocked fresh call, or one that failed on this machine, stops the
    edit with this key on or off.
    """

    after_open_questions: StrictBool
    unplanned_with_user_scope: StrictBool
    unplanned_from_generation: StrictBool
    implied_whole_image_scope: StrictBool
    after_unplanned_violation: StrictBool
    deliver_unplanned_edit: StrictBool
    after_unobserved_target: StrictBool
    carry_unsent_inputs: StrictBool
    after_unusable_planner_reply: StrictBool

    @model_validator(mode="after")
    def validate_extension_keys(self) -> CorrectionPlanningDispatchSettings:
        for name, value, needs, present in (
            (
                "after_unobserved_target",
                self.after_unobserved_target,
                "unplanned_with_user_scope",
                self.unplanned_with_user_scope,
            ),
            (
                "carry_unsent_inputs",
                self.carry_unsent_inputs,
                "unplanned_with_user_scope",
                self.unplanned_with_user_scope,
            ),
            (
                "after_unusable_planner_reply",
                self.after_unusable_planner_reply,
                "unplanned_from_generation",
                self.unplanned_from_generation,
            ),
        ):
            if value and not present:
                raise ValueError(f"correction.planning_dispatch.{name} requires {needs}")
        return self

    @model_validator(mode="after")
    def validate_generation_keys(self) -> CorrectionPlanningDispatchSettings:
        if self.unplanned_from_generation and not self.unplanned_with_user_scope:
            raise ValueError(
                "correction.planning_dispatch.unplanned_from_generation requires "
                "unplanned_with_user_scope"
            )
        for name, value in (
            ("implied_whole_image_scope", self.implied_whole_image_scope),
            ("after_unplanned_violation", self.after_unplanned_violation),
            ("deliver_unplanned_edit", self.deliver_unplanned_edit),
        ):
            if value and not self.unplanned_from_generation:
                raise ValueError(
                    f"correction.planning_dispatch.{name} requires unplanned_from_generation"
                )
        return self

    @property
    def any_enabled(self) -> bool:
        return self.after_open_questions or self.unplanned_with_user_scope


# Protocol-bound: the prompt projections whose compiler has a direct form, one that can open with
# the user's own sentence. Every other projection refuses a request that carries a sentence.
DIRECT_EDITOR_TEXT_PROJECTIONS: Final = frozenset(
    {"flux_reference_compact_v2", "qwen_image_indexed_v1"}
)


class CorrectionEditorTextSettings(FrozenConfigModel):
    """How the text sent to an editor is written (decision 1064).

    ``form: checklist`` sends the plan's rows. ``form: direct`` sends the user's own sentence
    first, byte for byte, for an Images Edit job whose whole plan one call performs and for an
    edit dispatched without a plan; every other call keeps the checklist.
    ``exclude_changed_from_keep: true`` leaves a requirement the edit changes, and any repeated
    line, out of the keep list. Both are deployment choices with no source default. ``direct``
    needs the exclusion (its fallback is the checklist) and an ordered route with a direct form.
    """

    form: Literal["checklist", "direct"]
    exclude_changed_from_keep: StrictBool

    @model_validator(mode="after")
    def validate_direct_form(self) -> CorrectionEditorTextSettings:
        if self.form == "direct" and not self.exclude_changed_from_keep:
            raise ValueError(
                "correction.editor_text.form direct requires exclude_changed_from_keep"
            )
        return self


class CorrectionClarificationSettings(FrozenConfigModel):
    """Whether a planner question is carried next to the result (R-260, R-070).

    Automatic mode never stops to ask a person. With ``enabled`` the planner's optional
    ``clarification`` is honoured: a usable reading continues on the best interpretation (the
    result is delivered ``unverified`` with the question as an advisory field), and a prompt
    with no usable reading ends ``failed`` as ``request_ambiguous`` with the question as the
    result. A question longer than ``max_question_characters`` is ignored, never cut. Both
    values are deployment choices: every tracked profile declares them, there is no source
    default and no source ceiling, and a missing, non-boolean or non-positive value is refused.
    """

    enabled: StrictBool
    max_question_characters: StrictInt = Field(ge=1)


class CorrectionEditBatchingSettings(FrozenConfigModel):
    """Bounded plan edits per editor request (decision 301d, R-252).

    One plan edit is one edit (an ADD of N objects counts once). ``batched`` sends at most
    the route's ``max_edits_per_request_by_route`` edits in one editor request; a larger
    plan runs as chained passes, the fewest passes with balanced sizes (6 -> 3 + 3), and
    coupled edits (same object, region or dependency) share a pass. Pass k edits the
    output of pass k-1 inside its own support only; every pass verifies its own edits,
    then one whole verification compares the final with the ORIGINAL source. Edit rounds
    re-edit only the failed edits of their pass. ``one_pass`` refuses a plan above the
    maximum (``edit_batch_size_exceeded``); ``sequential`` runs one pass per coupled
    group. The pass count has no product cap (R-248): ``pass_timeout_seconds`` bounds
    each pass and each whole-verification window, and the runtime refuses a chain the
    candidate deadline cannot hold (``edit_batch_deadline_exceeded``, with the needed and
    available seconds as evidence). No window is reserved for edit rounds: a round runs
    only while every remaining window still fits, else the chain stops as
    ``multipass_deadline_budget_unavailable`` (on the dev timings, usually the case). An
    absent block keeps one request per plan (no per-request bound); every tracked profile
    declares it.
    """

    mode: Literal["batched", "one_pass", "sequential"]
    # Each route's own maximum is a profile value: no wire field limits the edit count
    # (R3-CEILING-SWEEP Q2); the route set is the deployment's own list, with no source count cap.
    max_edits_per_request_by_route: dict[str, Annotated[StrictInt, Field(ge=1)]] = Field(
        min_length=1
    )
    pass_timeout_seconds: StrictFloat = Field(gt=0, allow_inf_nan=False)

    @model_validator(mode="before")
    @classmethod
    def require_explicit_profile(cls, value: object) -> object:
        if isinstance(value, Mapping) and set(cls.model_fields) - set(value):
            raise ValueError("correction edit batching must declare every setting")
        return value

    @field_validator("max_edits_per_request_by_route")
    @classmethod
    def validate_route_ids(cls, value: dict[str, int]) -> dict[str, int]:
        if any(re.fullmatch(r"[a-z0-9][a-z0-9._-]{0,127}", route) is None for route in value):
            raise ValueError("edit batching max_edits_per_request_by_route route ID is invalid")
        return value

    def max_edits_for(self, service_id: str) -> int:
        """The route's own maximum; a route without an entry is never given a default."""

        if service_id not in self.max_edits_per_request_by_route:
            raise ValueError("edit batching has no maximum for this editor route")
        return self.max_edits_per_request_by_route[service_id]


class GenerationRetrievalKnowledgeSettings(CorrectionReferenceKnowledgeSettings):
    """Outbound client of the knowledge-v1 automatic-bundle routes for generation.

    Same bounds and transport rules as the correction client, authenticated as the
    ``generation_retrieval`` principal whose key is a different direct ``.secrets`` child.
    A bundle created with this key is invisible to the correction key and the reverse.
    """

    _label: ClassVar[str] = "generation knowledge client"


class GenerationReferenceSecondLookSettings(FrozenConfigModel):
    """The second look at requirement rows bound to a reference (decision 945, R-261).

    ``on`` asks the reference verifier's provider (``reference_verification.provider_id``, its
    role and window, so ``verification.attesting_providers`` must list it) one more question
    about each requirement row the first verifier called met and that is bound to a reference:
    does the generated candidate show what the sent reference image(s) show for that row. A
    ``not_met`` answer overrides the first ``met``; an unreadable, unknown, refused or
    over-budget answer leaves the row unverifiable, and nothing here ever turns a row into a
    pass. ``max_rows_per_call`` rows share one call (1: one call per row), ``max_calls_per_job``
    is the job's budget for these calls (``null`` is unlimited, decision 457; the cloud windows'
    own caps still hold, and the reference verification's own limit is added to it in every
    ceiling check), and ``timeout_seconds`` bounds the whole stage per job (counted in
    ``deadlines.job_seconds``). ``max_reason_characters`` is the reply-length budget of the
    chosen model (the reply schema's ``maxLength`` and the parser's bound);
    ``max_image_pixels`` / ``max_image_bytes`` bound the candidate and each reference shown.
    ``template_id`` selects the code-owned system text (a test pins it to the registry in
    ``generation_reference_second_look``, which this module never imports).
    """

    mode: Literal["off", "on"]
    template_id: Literal["generation_reference_second_look_v01"]
    max_rows_per_call: StrictInt = Field(ge=1)
    max_calls_per_job: CallLimit
    timeout_seconds: StrictInt = Field(ge=1)
    max_reason_characters: StrictInt = Field(ge=1)
    max_image_pixels: StrictInt = Field(ge=1)
    max_image_bytes: StrictInt = Field(ge=1)

    @model_validator(mode="before")
    @classmethod
    def require_explicit_profile(cls, value: object) -> object:
        if isinstance(value, Mapping) and set(cls.model_fields) - set(value):
            raise ValueError("generation reference second look must declare every setting")
        return value


class GenerationReferenceVerificationSettings(FrozenConfigModel):
    """VLM verification of retrieved generation references (R3-REF-VERIFY, R-250).

    ``on`` asks the configured VLM, once per job after retrieval and before the first
    generator call, whether each reference fits the ORIGINAL request; a conflicting or
    off-concept reference is dropped (never a cap, R-225) and a verification that cannot
    complete sends no reference and caps the job (fail closed). ``off`` keeps the bundle
    as retrieved. ``vlm_stage`` names the configured VLM stage whose connection, request
    parameters and lease serve the call; ``timeout_seconds`` bounds the whole stage and
    counts against ``deadlines.job_seconds``. ``max_references_per_call`` bounds the images
    of one call (the runtime check fits it into the stage's per-slot context);
    ``max_image_pixels`` and ``max_image_bytes`` bound each reference shown, and a
    reference above them makes the verification unavailable (it is never resampled).
    ``template_id`` selects the code-owned system text (R3-REFVERIFY-V02); it is recorded with its
    digest in the evidence, and ``v01`` stays selectable for replays.

    ``provider_id`` picks the VLM provider of this stage from the provider vocabulary, independent
    of ``verification.provider_id`` (decisions 454, 457): ``local`` leases ``vlm_stage``'s role,
    ``claude`` books the calls in the primary Haiku arm window under the arm role
    ``reference_verify_primary``, ``gemini`` in the profile's ``gemini_vlm`` window under the stage
    ``reference_verify``, ``openai`` in the ``openai_vlm`` window under the role
    ``reference_verifier`` (``RuntimeSettings.validate_reference_verification_provider``).
    ``max_refills_per_concept`` (decision 477) is how many times a reference the verifier dropped
    may be replaced by the next approved asset of the same concept; each refill is one more
    verification call, and ``0`` keeps every dropped reference dropped (decision 286b).
    """

    mode: Literal["off", "on"]
    vlm_stage: Literal["verification", "audit"]
    provider_id: str = Field(min_length=1, max_length=64, pattern=r"^[a-z][a-z0-9-]*$")
    max_refills_per_concept: StrictInt = Field(ge=0)
    # Decision 555 (1B): verification calls one job may make (the first call and every refill
    # call), whatever the provider; a job that would exceed it asks nothing more and stays
    # unverified. ``null`` is unlimited (decision 457); the cloud windows' own caps still hold.
    max_calls_per_job: CallLimit
    # Artifact-bound ids of the code-owned templates (a test pins them to the registry in
    # ``generation_reference_verification``, which this module never imports).
    template_id: Literal["generation_reference_verify_v01", "generation_reference_verify_v02"]
    timeout_seconds: StrictInt = Field(ge=1)
    # Bounded by ``total_reference_limit``'s own ceiling.
    max_references_per_call: StrictInt = Field(ge=1)
    # Protocol-bound ceilings: the inline attachment's 32768-pixel sides and the vision
    # block's own ``max_image_bytes`` ceiling (the runtime check binds the actual value).
    max_image_pixels: StrictInt = Field(ge=1)
    max_image_bytes: StrictInt = Field(ge=1)
    # The byte cap of the redacted reply excerpt kept with the closed code of a refused reply
    # (decisions 449, 452; 0: code and digests only); a deployment choice about evidence size.
    reply_excerpt_bytes: StrictInt = Field(ge=0)
    # Decision 945: the candidate-versus-reference second look; it rides this block's provider.
    second_look: GenerationReferenceSecondLookSettings

    @model_validator(mode="before")
    @classmethod
    def require_explicit_profile(cls, value: object) -> object:
        if isinstance(value, Mapping) and set(cls.model_fields) - set(value):
            raise ValueError("generation reference verification must declare every setting")
        return value

    @model_validator(mode="after")
    def second_look_rides_the_check(self) -> Self:
        """Decision 945: the second look uses this block's provider, role and window, so it needs
        the check itself on."""

        if self.second_look.mode == "on" and self.mode != "on":
            raise ValueError("reference_verification.second_look on requires the check on")
        return self

    @property
    def calls_per_job(self) -> int | None:
        """The calls one job may book under this provider's role: the verification's own limit
        plus the second look's when it is on (``None``: either is unlimited)."""

        second = self.second_look
        if second.mode != "on":
            return self.max_calls_per_job
        if self.max_calls_per_job is None or second.max_calls_per_job is None:
            return None
        return self.max_calls_per_job + second.max_calls_per_job

    @field_validator("provider_id", mode="before")
    @classmethod
    def require_current_provider_id(cls, value: object) -> str:
        return profile_provider_id(
            value, field="generation_pipeline.retrieval.reference_verification.provider_id"
        )


class GenerationConceptSelectionSettings(FrozenConfigModel):
    """The experimental route-A stage of generation retrieval (R3-ROUTE-A-W2, decisions 439-442).

    Declared (not null) only in the labelled experimental overlay: for a requested keyword the
    stage asks the knowledge service's ``concept-pool-v1`` route for a small concept pool, asks
    the configured Claude arm model to classify the keyword against each pooled concept
    (``prompt_id`` with its pinned ``prompt_sha256``; the parser derives the pick from
    ``pick_relations``) and freezes the pick on the auto-bundle request (v3 ``concept_id``).
    Every value is a profile value: a missing field is refused, and nothing here is clamped in
    source. Batch splitting can retry an invalid group as fresh single selections through the
    same role. The existing job cap includes those requests.

    ``label`` names the evidence class written to the job record and the report and must equal the
    class of ``provider_id`` (``experimental_claude_route_a`` for ``claude``,
    ``experimental_local_route_a`` for ``local``, ``experimental_gemini_route_a`` for ``gemini``);
    the arm is a labelled arm and is never Qwen 2B evidence. For ``claude``, ``model_id``,
    ``arm_role`` and ``window_key`` bind the escalation model, stage role and authorizing
    decision of the granting primary arm or named primary window
    (``RuntimeSettings.validate_concept_selection``); for ``gemini`` they must equal the profile's
    ``gemini_vlm`` model, the stage ``concept_select`` and its ``window.authorizing_decision``
    (``RuntimeSettings._validate_gemini_selection``). ``max_calls_per_job`` bounds the route-A calls
    of one job (the ledger enforces it again as a role cap). ``max_pool_candidates`` is the
    largest pool the stage accepts; ``stage_seconds`` bounds the whole stage per job,
    ``call_timeout_seconds`` one Claude call and ``pool_timeout_seconds`` the pool of one keyword:
    a ``catalogue_unusable`` answer is asked again every ``pool_retry_interval_seconds`` inside it
    (an interval that leaves no time for a second request is refused). While the service says that
    its catalogue is still being built, the job asks at the same interval for up to
    ``catalogue_wait_seconds``, one budget shared by all its keywords and counted in
    ``stage_seconds``; it must be longer than ``pool_timeout_seconds``, because the service may hold
    the first request that long before it says so.

    Decision 446: the stage fetches every keyword's pool first (``pool_concurrency`` at a time),
    ranks the keywords by ``order_policy`` and spends ``max_calls_per_job`` from the top;
    ``context_mode`` ``keyword_sentence`` sends the keyword's own sentence (at most
    ``context_max_characters``) and needs a prompt that defines it; ``missing_context`` says what a
    keyword whose sentence cannot be proven does (``keyword_only`` calls without it, ``skip`` makes
    no call and spends no cap). Run 439's values are ``planner_order``, ``none``, ``keyword_only``.
    ``reply_excerpt_bytes`` caps the redacted reply excerpt kept with the closed failure code of a
    ``reply_invalid`` keyword.
    """

    # Protocol-bound prefix: the evidence label always says "experimental" (never a Qwen label);
    # ``validate_selection`` pins it to the evidence class of ``provider_id``.
    label: str = Field(min_length=14, max_length=64, pattern=r"^experimental_[a-z0-9_]+$")
    # Decision 450: the provider is a profile value (``concept_selection_schema.PROVIDERS``).
    # ``claude`` is the metered arm (``model_id`` a ``claude-*`` id, ``arm_role`` and
    # ``window_key`` set, ``vlm_stage`` null); ``local`` serves the calls through the profile's
    # ``vlm`` role ``vlm_stage`` (``model_id`` is that role's model; no arm, window or role). A
    # retired spelling (``claude-api``, ``vlm-role``) is refused with ``vlm_provider_legacy_id``.
    provider_id: str = Field(min_length=1, max_length=64, pattern=r"^[a-z][a-z0-9-]*$")
    model_id: str = Field(pattern=r"^[a-z0-9][a-z0-9._/-]{2,255}$")
    arm_role: str | None = Field(pattern=r"^[a-z][a-z0-9_]{0,63}$")
    window_key: str | None = Field(pattern=r"^[0-9]{1,6}$")
    vlm_stage: str | None = Field(pattern=r"^[a-z][a-z0-9_]{0,63}$")
    prompt_id: str = Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
    prompt_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    pick_relations: tuple[str, ...] = Field(max_length=2)
    # ``null`` is no per-job cap (decisions 315, 457): at most one call per keyword is made
    # (the stage has no repair call), and the ledger still counts every call.
    max_calls_per_job: CallLimit
    # A reply-length budget of the chosen model, no source ceiling (decision 315): it becomes the
    # reply schema's ``maxLength`` and the parser's bound, like the merged-VLM reason budget.
    max_reason_characters: StrictInt = Field(ge=1)
    max_pool_candidates: StrictInt = Field(ge=1, le=MAX_WIRE_POOL_CONCEPTS)
    call_timeout_seconds: StrictFloat = Field(gt=0.0, allow_inf_nan=False)
    pool_timeout_seconds: StrictFloat = Field(gt=0.0, allow_inf_nan=False)
    pool_retry_interval_seconds: StrictFloat = Field(gt=0.0, allow_inf_nan=False)
    catalogue_wait_seconds: StrictFloat = Field(gt=0.0, allow_inf_nan=False)
    # No source ceiling (decision 315): the upper bound is the job deadline, which must hold the
    # sum of every stage deadline (``GenerationPipelineSettings.concept_selection_fits_in_job``).
    stage_seconds: StrictInt = Field(ge=1)
    # No source ceiling (decision 315): the reader only needs a positive byte bound, so the
    # profile value is the limit (the 1 KiB floor keeps a reply envelope readable).
    max_pool_response_bytes: StrictInt = Field(ge=1_024)
    # Decision 446. ``order_policy``: ``planner_order`` spends the cap in the planner's keyword
    # order, ``score_desc`` in descending order of each pool's top retrieval score (ties in planner
    # order); every pool is fetched first either way. ``context_mode``: ``keyword_sentence`` sends
    # the planner segment the keyword came from (at most ``context_max_characters`` characters),
    # ``none`` sends no sentence. ``missing_context``: a keyword whose sentence is unavailable is
    # skipped without a call (``skip``) or called with the keyword alone (``keyword_only``).
    # ``pool_concurrency`` bounds the parallel pool requests. The vocabularies are what the stage
    # implements; the chosen value is the profile's, and a missing field is refused.
    order_policy: StrictStr
    context_mode: StrictStr
    context_max_characters: StrictInt = Field(ge=1)
    missing_context: StrictStr
    pool_concurrency: StrictInt = Field(ge=1)
    # The byte cap of the redacted reply excerpt a ``reply_invalid`` row keeps (0: code and digest
    # only); a deployment choice about evidence size, never a source constant.
    reply_excerpt_bytes: StrictInt = Field(ge=0)
    batch: SelectionBatchPolicy | None

    @model_validator(mode="before")
    @classmethod
    def require_explicit_profile(cls, value: object) -> object:
        if isinstance(value, Mapping) and (missing := set(cls.model_fields) - set(value)):
            _require_pending_store_keys(missing, {"batch"})
            raise _undeclared_settings("generation concept_selection", missing)
        return value

    def require_stage_capacity(self, max_keywords: int) -> None:
        pool_rounds = -(-max_keywords // self.pool_concurrency)
        calls = max_keywords if self.max_calls_per_job is None else self.max_calls_per_job
        if (
            self.max_calls_per_job is None
            and self.batch is not None
            and self.batch.on_invalid_reply == "split_to_single"
        ):
            calls += max_keywords
        # No request starts for a waiting keyword after the catalogue wait, so every keyword needs
        # at most one more pool request then.
        if self.stage_seconds < (
            self.catalogue_wait_seconds
            + pool_rounds * self.pool_timeout_seconds
            + calls * self.call_timeout_seconds
        ):
            raise ValueError(
                "concept_selection.stage_seconds cannot hold catalogue_wait_seconds, max_keywords "
                "pool requests and max_calls_per_job calls"
            )

    @field_validator("provider_id", mode="before")
    @classmethod
    def require_current_provider_id(cls, value: object) -> str:
        return profile_provider_id(value, field="generation concept_selection.provider_id")

    @model_validator(mode="after")
    def validate_selection(self) -> Self:
        from image_correction.concept_selection_prompts import (
            SelectionPromptError,
            resolve_selection_prompt,
        )
        from image_correction.concept_selection_schema import (
            BATCH_PROVIDERS,
            CONTEXT_MODES,
            CONTEXT_NONE,
            GEMINI_CONCEPT_STAGES,
            LOCAL_VLM_STAGES,
            MISSING_CONTEXT_POLICIES,
            ORDER_POLICIES,
            PROVIDERS,
            evidence_class_of,
        )

        if self.pool_retry_interval_seconds >= self.pool_timeout_seconds:
            raise ValueError(
                "generation concept_selection.pool_retry_interval_seconds must be below "
                "pool_timeout_seconds"
            )
        if self.catalogue_wait_seconds <= self.pool_timeout_seconds:
            raise ValueError(
                "generation concept_selection.catalogue_wait_seconds must be greater than "
                "pool_timeout_seconds"
            )
        if self.provider_id not in PROVIDERS:
            raise ValueError(f"generation concept_selection.provider_id must be one of {PROVIDERS}")
        if self.batch is not None and self.provider_id not in BATCH_PROVIDERS:
            raise ValueError("the configured selection adapter does not support batches")
        # The label is the evidence class of the provider, so a local block can never carry the
        # metered arm's label (or the reverse) into a job record or a report.
        evidence_class = evidence_class_of(self.provider_id)
        if self.label != evidence_class:
            raise ValueError(
                f"generation concept_selection.label must be {evidence_class} for provider "
                f"{self.provider_id}"
            )
        if self.provider_id == PROVIDER_CLAUDE:
            if (
                not re.fullmatch(r"claude-[a-z0-9.-]{3,64}", self.model_id)
                or self.arm_role is None
                or self.window_key is None
                or self.vlm_stage is not None
            ):
                raise ValueError(
                    "generation concept_selection with provider claude needs a claude-* "
                    "model_id, arm_role and window_key, and vlm_stage null"
                )
        elif self.provider_id == PROVIDER_LOCAL and (
            self.arm_role is not None
            or self.window_key is not None
            or self.vlm_stage is None
            or self.vlm_stage not in LOCAL_VLM_STAGES
        ):
            raise ValueError(
                "generation concept_selection with provider local needs vlm_stage "
                f"(one of {LOCAL_VLM_STAGES}) and arm_role and window_key null"
            )
        elif self.provider_id == PROVIDER_OPENAI and (
            self.arm_role != "concept_select"
            or self.window_key is None
            or self.vlm_stage is not None
        ):
            raise ValueError(
                "OpenAI concept_select requires arm_role, window_key and vlm_stage null"
            )
        elif self.provider_id == PROVIDER_GEMINI and (
            self.arm_role not in GEMINI_CONCEPT_STAGES
            or self.window_key is None
            or self.vlm_stage is not None
        ):
            # RuntimeSettings binds the selected role to its flow and the profile's window.
            raise ValueError(
                "generation concept_selection with provider gemini needs arm_role "
                f"in {GEMINI_CONCEPT_STAGES}, a window_key and vlm_stage null"
            )
        try:
            prompt, _ = resolve_selection_prompt(
                self.prompt_id,
                self.prompt_sha256,
                self.pick_relations,
                batch=self.batch is not None,
            )
        except SelectionPromptError as error:
            raise ValueError(f"generation concept_selection: {error}") from None
        for name, allowed in (
            ("order_policy", ORDER_POLICIES),
            ("context_mode", CONTEXT_MODES),
            ("missing_context", MISSING_CONTEXT_POLICIES),
        ):
            if getattr(self, name) not in allowed:
                raise ValueError(f"generation concept_selection.{name} must be one of {allowed}")
        if self.context_mode != CONTEXT_NONE and not prompt.context:
            raise ValueError(
                "generation concept_selection sends a sentence only to a prompt that defines it"
            )
        return self


class GenerationUntrustedJudgeSettings(FrozenConfigModel):
    """The negation judge of the untrusted-ledger retrieval (decisions 531, 532).

    One VLM call per job asks, for each prompt segment, whether the request wants what the
    segment names (``affirmed``), excludes it (``negated``) or leaves it open (``unknown``). The
    call goes through the profile's reference-verifier VLM (``reference_verification.provider_id``
    decides local or metered Claude); ``timeout_seconds`` bounds it inside the retrieval stage
    (``deadlines.retrieval_seconds``). ``unknown_policy`` says what an ``unknown`` verdict or a
    failed call does: ``exclude`` retrieves nothing for the segment, ``retrieve_unverified``
    keeps the segment (the job is capped ``negation_scope_unproven`` either way); a ``negated``
    verdict always excludes.
    """

    timeout_seconds: StrictInt = Field(ge=1)
    unknown_policy: Literal["exclude", "retrieve_unverified"]

    @model_validator(mode="before")
    @classmethod
    def require_explicit_profile(cls, value: object) -> object:
        if isinstance(value, Mapping) and set(cls.model_fields) - set(value):
            raise ValueError("generation untrusted negation_judge must declare every setting")
        return value


class GenerationUntrustedRetrievalSettings(FrozenConfigModel):
    """Approved-reference retrieval while the planner ledger is untrusted (decisions 531, 532).

    ``on`` retrieves with the hybrid retriever from the raw prompt when the ledger is not COMPLETE
    and TRUSTED: ``windows`` cut the prompt into its clause segments (the ``word_windows_v1``
    plan, with its own ``max_windows`` limit; a prompt over it retrieves nothing), each segment
    is one keyword (at most ``max_keywords``) and ``negation_judge`` must affirm it (no word list
    reads a negation: every segment is exposed to the judge). The job stays ``unverified``: the
    ledger cap remains, acceptance never passes it, no enhancement and no route-A pick run.
    ``off`` keeps the skip. Inert while ``generation_pipeline.retrieval.mode`` is ``off``.
    """

    mode: Literal["off", "on"]
    max_keywords: StrictInt = Field(ge=1)
    windows: ConceptWindowSettings
    negation_judge: GenerationUntrustedJudgeSettings

    @model_validator(mode="before")
    @classmethod
    def require_explicit_profile(cls, value: object) -> object:
        if isinstance(value, Mapping) and set(cls.model_fields) - set(value):
            raise ValueError("generation untrusted_ledger must declare every setting")
        return value


class CorrectionReferenceCatalogueSettings(FrozenConfigModel):
    """Explicit authority and alternate budget for catalogue-bound edit retrieval."""

    selection: GenerationConceptSelectionSettings
    reserve_per_keyword: StrictInt = Field(ge=0)


class GenerationRetrievalSettings(FrozenConfigModel):
    """Automatic reference retrieval for generation (GEN-RETRIEVAL, R-219, R-225, R-227).

    ``off`` makes no knowledge call. The whole ``generation_pipeline`` block, including this
    section, is part of the configuration digest whenever a profile declares it (the
    generator registry is material). ``auto`` retrieves one frozen bundle per job.

    ``max_keywords`` (k) bounds the keywords sent; ``per_keyword_max_references`` (m) bounds
    the images one keyword may keep; ``total_reference_limit`` bounds all images sent (the
    generator's own limit is applied by the orchestrator). Over the cap the lowest scoring
    keywords are dropped, never the last image of a kept keyword.

    ``keyword_source`` ``original`` reads keywords only from the ledger of the original
    prompt. ``original_plus_caller_enhanced`` appends keywords of a caller-supplied
    enhanced prompt after every original keyword; it needs ``enhanced_keyword_budget_calls``
    (planner invocations allowed for that prompt, one retry included), while ``original``
    requires zero so no setting is silently ignored. ``pre_check`` is recorded in the
    frozen bundle for the orchestrator, which owns the audit it selects.

    Keywords are open-vocabulary (R3-VOCAB-WIDEN): ``max_keyword_characters`` bounds the
    query length (at most the knowledge contract cap). The surface gate validates wire
    shape only. Polarity, image references, quantities and identity are model fields;
    numeric names, compatibility characters and mixed scripts receive no semantic veto.
    With ``entity_span_rows``, a trusted reader can also judge the original ENTITY span in its
    existing batch. The setting is inert when retrieval is off.
    """

    mode: Literal["off", "auto"]
    max_keywords: StrictInt = Field(ge=1)
    per_keyword_max_references: StrictInt = Field(ge=1)
    total_reference_limit: StrictInt = Field(ge=1)
    keyword_source: Literal["original", "original_plus_caller_enhanced"]
    enhanced_keyword_budget_calls: StrictInt = Field(ge=0)
    pre_check: Literal["off", "reference_audit_text"]
    max_keyword_characters: StrictInt = Field(ge=1, le=KNOWLEDGE_AUTO_BUNDLE_MAX_QUERY_CHARACTERS)
    entity_span_rows: StrictBool
    knowledge: GenerationRetrievalKnowledgeSettings | None
    # R3-REF-VERIFY: applies whenever retrieval runs (``mode`` auto).
    reference_verification: GenerationReferenceVerificationSettings
    # An untrusted planner ledger still requires explicit model quotes before retrieval.
    untrusted_ledger: GenerationUntrustedRetrievalSettings
    # R3-ROUTE-A-W2: the experimental route-A stage (null: no stage), omitted from dumps while
    # null, so the digest of every profile that keeps it null is unchanged and a dumped profile
    # still validates. Every tracked profile declares it.
    concept_selection: GenerationConceptSelectionSettings | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    catalogue_required: StrictBool

    @property
    def refill_reserve_per_keyword(self) -> int:
        """Request reserve capacity only when the verifier can make a replacement call."""

        verifier = self.reference_verification
        if verifier.mode == "off" or verifier.max_calls_per_job == 1:
            return 0
        return verifier.max_refills_per_concept

    @model_validator(mode="before")
    @classmethod
    def require_explicit_profile(cls, value: object) -> object:
        if not isinstance(value, Mapping):
            return value
        if set(cls.model_fields) - {"concept_selection"} - set(value):
            raise ValueError("generation retrieval must declare every setting explicitly")
        if "keyword_scripts" in value:
            raise ValueError("keyword_scripts is retired; the configured VLM reads intent")
        return value

    @model_validator(mode="after")
    def validate_retrieval(self) -> Self:
        if self.per_keyword_max_references > self.total_reference_limit:
            raise ValueError("generation retrieval per-keyword limit exceeds the total limit")
        if self.untrusted_ledger.max_keywords > self.max_keywords:
            # The service refuses a request over its keyword limit and retrieval refuses a set
            # over ``max_keywords``: the untrusted path never builds one.
            raise ValueError(
                "generation untrusted_ledger max_keywords exceeds retrieval max_keywords"
            )
        enhanced = self.keyword_source == "original_plus_caller_enhanced"
        if enhanced and self.enhanced_keyword_budget_calls < 1:
            raise ValueError("enhanced keywords need at least one planner call in the budget")
        if not enhanced and self.enhanced_keyword_budget_calls != 0:
            raise ValueError("keyword_source original requires a zero enhanced keyword budget")
        if self.mode == "off":
            if self.knowledge is not None:
                raise ValueError("generation retrieval mode off cannot claim a knowledge client")
            if self.concept_selection is not None and not self.catalogue_required:
                raise ValueError("generation retrieval mode off cannot claim concept_selection")
        elif self.knowledge is None:
            raise ValueError("generation retrieval mode auto requires the knowledge client block")
        selection = self.concept_selection
        if self.catalogue_required and selection is None:
            raise ValueError("catalogue-bound generation retrieval requires concept_selection")
        if self.catalogue_required and self.reference_verification.mode == "off":
            raise ValueError("catalogue-bound generation retrieval requires reference_verification")
        if selection is not None:
            selection.require_stage_capacity(self.max_keywords)
        return self


class GenerationDinoClientSettings(FrozenConfigModel):
    """Outbound client of the DINO embedding service (``dino-v1``) for the identity metric.

    The metric calls only the versioned ``POST /v1/embeddings`` route with the receiver's
    service key, a direct ``.secrets`` child. A loopback IP literal may use plain HTTP;
    every other host needs HTTPS and the explicit remote approval. ``model`` is the served
    model name the service checks. ``endpoints`` are the replicas of the service (``base_url``
    is an input alias for one URL); ``dispatch.max_endpoint_attempts`` counts all attempts of
    one idempotent call across them and ``total_deadline_seconds`` bounds all of them.
    """

    endpoints: tuple[EndpointEntry, ...] = Field(min_length=1)
    dispatch: DispatchSettings
    allow_remote_endpoint: StrictBool
    api_key_file: str = Field(min_length=1)
    tls_ca_bundle_file: str | None
    model: str = Field(min_length=1, max_length=256)
    connect_timeout_seconds: StrictFloat = Field(gt=0.0, allow_inf_nan=False)
    read_timeout_seconds: StrictFloat = Field(gt=0.0, allow_inf_nan=False)
    total_deadline_seconds: StrictFloat = Field(gt=0.0, allow_inf_nan=False)
    retry_backoff_seconds: StrictFloat = Field(ge=0.0, allow_inf_nan=False)
    max_response_bytes: StrictInt = Field(ge=1_024)

    _label: ClassVar[str] = "generation DINO client"

    @model_validator(mode="before")
    @classmethod
    def require_explicit_profile(cls, value: object) -> object:
        value = refuse_removed_max_attempts(value, label=cls._label)
        value = endpoint_alias_input(value, label=cls._label)
        if not isinstance(value, Mapping):
            return value
        if set(cls.model_fields) - set(value):
            raise ValueError(f"{cls._label} must declare every setting explicitly")
        return value

    @property
    def base_url(self) -> str:
        """The one URL of a single-endpoint client; several are read from ``endpoints``."""
        url = single_endpoint_url(self.endpoints, label=self._label)
        assert url is not None
        return url

    @field_validator("api_key_file")
    @classmethod
    def require_secret_child(cls, value: str) -> str:
        _require_direct_secret_child(value, f"{cls._label} API key file")
        return value

    @model_validator(mode="after")
    def validate_client(self) -> Self:
        label = self._label
        for url in endpoint_urls(self.endpoints):
            normalized = validate_knowledge_client_url(
                url, allow_remote_endpoint=self.allow_remote_endpoint, label=label
            )
            if normalized != url:
                raise ValueError(f"{label} endpoint URL must be in canonical form")
            validate_ca_bundle_setting(self.tls_ca_bundle_file, base_url=url, label=label)
        check_dispatch_block(
            self.endpoints,
            self.dispatch,
            label=label,
            retry_class="pure_compute",
            max_endpoints=None,
            transport_retries=None,
            canonical=canonical_service_endpoint,
        )
        values = (
            self.connect_timeout_seconds,
            self.read_timeout_seconds,
            self.total_deadline_seconds,
            self.retry_backoff_seconds,
        )
        if any(not math.isfinite(value) for value in values):
            raise ValueError(f"{label} timeouts must be finite")
        if self.total_deadline_seconds <= self.retry_backoff_seconds * (
            self.dispatch.max_endpoint_attempts - 1
        ):
            raise ValueError(f"{label} deadline cannot cover its retries")
        return self


class TextReaderSettings(GenerationDinoClientSettings):
    """One OCR reader of the text check: an outbound client of an ``ocr-v1`` service.

    Same endpoint, dispatch, key and timeout rules as the DINO client (an OCR read is a
    deterministic pure-compute call). ``model`` is the served model name the OCR service checks;
    ``reader_id`` names the reader the service must report (``surya``, ``paddleocr_vl``, ``vlm``
    today; cloud readers arrive with VLMN S6), and a service that reports another reader is
    treated as an unavailable reader. No reader id is pinned in source (decisions 457, 458).
    """

    # Protocol-bound: the identifier grammar of the OCR ``reader`` field.
    reader_id: str = Field(pattern=r"^[a-z][a-z0-9_]{1,63}$")

    _label: ClassVar[str] = "text reader client"


class TextVerificationSettings(FrozenConfigModel):
    """Text checking of rendered text (decisions 346, 347, 348; R-262 case 6).

    Absent from a profile means text checking is not configured: a request that asks for
    ``lenient`` or ``strict`` is refused and none is checked. ``default_mode`` is the mode a job
    gets when its request names none (``off`` reports the text "not checked", decision 348).
    ``min_agreeing_readers`` is the quorum of complete readers that must match, never above the
    number of configured readers; a profile without readers is ``off`` with a null quorum.

    ``max_expected_texts`` and ``max_expected_text_characters`` bound the expected-text plan of
    one job (T-E2d): more texts, or a longer text, is a plan problem (``text_expectation_limit``,
    the job's text result is ``unverified``), never a truncation. The planner and the request
    field share them; the plan reads them as arguments (``text_expectations``).
    """

    default_mode: Literal["lenient", "strict", "off"]
    min_agreeing_readers: StrictInt | None = Field(ge=1)
    readers: tuple[TextReaderSettings, ...]
    max_expected_texts: StrictInt = Field(ge=1)
    max_expected_text_characters: StrictInt = Field(ge=1)

    @model_validator(mode="before")
    @classmethod
    def require_explicit_profile(cls, value: object) -> object:
        if isinstance(value, Mapping) and set(cls.model_fields) - set(value):
            raise ValueError("text_verification must declare every setting explicitly")
        return value

    @model_validator(mode="after")
    def validate_readers(self) -> Self:
        if not self.readers:
            if self.default_mode != "off" or self.min_agreeing_readers is not None:
                raise ValueError(
                    "text_verification without readers must set default_mode off and "
                    "min_agreeing_readers null"
                )
            return self
        if self.min_agreeing_readers is None:
            raise ValueError("text_verification with readers requires min_agreeing_readers")
        if self.min_agreeing_readers > len(self.readers):
            raise ValueError(
                "text_verification.min_agreeing_readers exceeds the number of configured readers"
            )
        ids = [reader.reader_id for reader in self.readers]
        if len(set(ids)) != len(ids):
            raise ValueError("text_verification reader_id values must be distinct")
        urls = [url for reader in self.readers for url in endpoint_urls(reader.endpoints)]
        if len(set(urls)) != len(urls):
            raise ValueError("text_verification readers must not share an endpoint")
        return self


class GenerationIdentityJudgeSettings(FrozenConfigModel):
    """The model that judges generated-candidate reference identity (decision 950, R-261).

    ``provider_id`` picks the VLM provider of the identity judgement, independent of every other
    stage (decisions 454, 457): ``local`` leases the stage client ``vlm_stage`` (``audit`` is
    the judge every earlier profile ran; ``model_id`` stays ``null``, the stage names its model);
    ``claude`` books each call under the arm/named role ``reference_verify_primary`` and
    ``gemini`` in the ``gemini_vlm`` window stage ``reference_verify``, so both share the
    reference verifier's role caps and window (``max_calls_per_job`` is added to the
    reference verification's in every ceiling check). OpenAI uses its own generation-only
    role. A cloud provider needs ``model_id`` equal
    to the model its window serves, ``vlm_stage`` null, and a listing in
    ``verification.attesting_providers`` (decision 537). ``max_calls_per_job`` bounds the
    identity calls of one job over all candidates (``null`` is unlimited, decision 457; the
    cloud windows' own caps still hold) and a call beyond it is ``unknown``, never a match.
    ``timeout_seconds`` bounds one call (also bounded by the job deadline).
    """

    provider_id: str = Field(min_length=1, max_length=64, pattern=r"^[a-z][a-z0-9-]*$")
    model_id: str | None = Field(pattern=r"^[a-z0-9][a-z0-9._/-]{2,255}$")
    vlm_stage: Literal["verification", "audit"] | None
    max_calls_per_job: CallLimit
    timeout_seconds: StrictInt = Field(ge=1)

    @model_validator(mode="before")
    @classmethod
    def require_explicit_profile(cls, value: object) -> object:
        if isinstance(value, Mapping) and set(cls.model_fields) - set(value):
            raise ValueError("generation identity judge must declare every setting")
        return value

    @field_validator("provider_id", mode="before")
    @classmethod
    def require_current_provider_id(cls, value: object) -> str:
        return profile_provider_id(
            value, field="generation_pipeline.acceptance.identity_judge.provider_id"
        )

    @model_validator(mode="after")
    def validate_route(self) -> Self:
        if self.provider_id == PROVIDER_LOCAL:
            if self.vlm_stage is None or self.model_id is not None:
                raise ValueError(
                    "identity_judge provider local needs vlm_stage and no model_id "
                    "(the stage names its model)"
                )
        elif self.vlm_stage is not None or self.model_id is None:
            raise ValueError(
                "identity_judge provider "
                f"{self.provider_id} needs model_id and no vlm_stage (the window names the model)"
            )
        return self


class GenerationCandidateLeakCheckSettings(FrozenConfigModel):
    """Post-generation candidate watermark and reference-text leak check (Audit 953 C3)."""

    mode: Literal["off", "ocr"]
    min_span_bytes: StrictInt | None = Field(ge=1)
    check_reference_image_text: StrictBool
    check_reference_descriptions: StrictBool
    watermark_check: Literal["off", "vlm_prompt"]
    timeout_seconds: StrictFloat | None = Field(gt=0.0, allow_inf_nan=False)

    @model_validator(mode="before")
    @classmethod
    def require_explicit_profile(cls, value: object) -> object:
        if not isinstance(value, Mapping):
            return value
        if set(cls.model_fields) - set(value):
            raise ValueError(
                "generation candidate_leak_check must declare every setting explicitly"
            )
        return value

    @model_validator(mode="after")
    def validate_candidate_leak_check(self) -> Self:
        if self.mode == "off":
            if (
                self.min_span_bytes is not None
                or self.timeout_seconds is not None
                or self.check_reference_image_text
                or self.check_reference_descriptions
            ):
                raise ValueError(
                    "generation candidate_leak_check mode off requires null bounds and false "
                    "reference leak flags"
                )
            return self
        if self.min_span_bytes is None or self.timeout_seconds is None:
            raise ValueError(
                "generation candidate_leak_check mode ocr requires min_span_bytes and "
                "timeout_seconds"
            )
        if not (self.check_reference_image_text or self.check_reference_descriptions):
            raise ValueError(
                "generation candidate_leak_check mode ocr requires check_reference_image_text or "
                "check_reference_descriptions"
            )
        return self


class GenerationAcceptanceSettings(FrozenConfigModel):
    """Candidate selection and acceptance (GEN-SELECT-ACCEPT, R-221, R-222, R-218).

    ``identity_metric`` is the automatic DINO candidate-to-reference cosine. ``off``
    computes nothing and refuses a configured client (it would be ignored). ``report``
    records the mean cosine per candidate and uses it only to break ranking ties after
    every verdict criterion; it never changes a verdict. With ``dino`` null, ``report``
    records ``not_configured`` for every candidate. ``gate`` is refused: it needs a
    calibrated threshold artifact that no release defines yet (N078 section 11), so no
    uncalibrated number can ever gate a pass.

    ``selection`` is the profile's mode: ``automatic`` takes the top-ranked candidate and
    refuses a manual choice; ``manual`` waits for a choice by ``candidate_index`` for at
    most ``selection_deadline_seconds`` and then takes the top-ranked candidate with
    ``selection_status: deadline_default`` (decision 237 (b)). Neither changes a verdict.
    No request can override the mode (``generation_acceptance.resolve_selection``).

    ``identity_without_reference`` (P4, decision 355): ``cap`` ends a job whose trusted
    ledger holds an in-scope IDENTITY requirement with no approved reference sent for it
    ``completed_unverified`` (cap ``identity_unreferenced``); ``uncapped`` records nothing.
    ``quoted_identity_exempt`` exempts an IDENTITY whose prompt text is wholly quoted (a
    quoted name is text to render, not a look to match); it needs ``cap``.
    """

    identity_metric: Literal["off", "report", "gate"]
    # Generation only. The ledger's typed predicate target selects the clause grammar.
    predicate_negatives: Literal["legacy", "predicate"]
    selection: Literal["automatic", "manual"]
    selection_deadline_seconds: StrictInt = Field(ge=1)
    dino: GenerationDinoClientSettings | None
    # GEN-PIPELINE: bound the references and extra calls of one identity judgement.
    max_identity_references_per_call: StrictInt = Field(ge=1)
    max_identity_extra_calls: StrictInt = Field(ge=0)
    # Decision 950: the provider-neutral model route of the identity judgement (required).
    identity_judge: GenerationIdentityJudgeSettings
    identity_without_reference: Literal["cap", "uncapped"]
    quoted_identity_exempt: StrictBool
    candidate_leak_check: GenerationCandidateLeakCheckSettings

    @model_validator(mode="before")
    @classmethod
    def require_explicit_profile(cls, value: object) -> object:
        if not isinstance(value, Mapping):
            return value
        if set(cls.model_fields) - set(value):
            raise ValueError("generation acceptance must declare every setting explicitly")
        return value

    @model_validator(mode="after")
    def validate_acceptance(self) -> Self:
        if self.identity_metric == "gate":
            raise ValueError(
                "identity_metric gate requires a calibrated threshold artifact, "
                "which no release defines yet"
            )
        if self.identity_metric == "off" and self.dino is not None:
            raise ValueError("a DINO client is ignored while identity_metric is off")
        if self.identity_without_reference == "uncapped" and self.quoted_identity_exempt:
            raise ValueError("quoted_identity_exempt is ignored while identities are uncapped")
        return self


# Protocol-bound refusal codes of the mark inventory (decisions 837 Q132, 840).
MARK_INVENTORY_AUTHORITY_CODE: Final = "source_marks_inventory_authority_required"
MARK_INVENTORY_CLOUD_CODE: Final = "mark_inventory_cloud_budget_pending"
_MARK_INVENTORY_ENABLED_KEYS: Final = (
    "provider_id",
    "model_id",
    "timeout_seconds",
    "max_calls_per_job",
    "max_marks",
    "authority",
    "max_response_bytes",
)


class MarkInventorySettings(FrozenConfigModel):
    """Decision 840: the separate, opt-in VLM capability that attests non-text source marks.

    Off (``enabled: false``, every committed profile) it holds nothing else and makes no call.
    Enabled it names the VLM (``provider_id``; ``local`` with a per-role ``model_id``, decision
    837), the outer deadline of one call, the calls one job may make (``null`` is no per-role cap
    but every call is still counted, decision 457), the source-inventory bound and the grant:
    ``block_only`` may only lower a result; ``attest`` may also attest that the non-text marks are
    kept, and then the provider must also be in ``verification.attesting_providers`` (537,
    checked in ``RuntimeSettings``). A cloud provider is refused until the user sets per-role
    budgets (decision 837 Q132). Every enabled value is required; none has a source default.
    """

    enabled: StrictBool
    provider_id: str | None = Field(default=None, exclude_if=lambda value: value is None)
    # Same lowercase identity grammar as ``VerificationSettings.model_id`` (protocol-bound).
    model_id: str | None = Field(
        default=None, pattern=r"^[a-z0-9][a-z0-9.-]{2,63}$", exclude_if=lambda value: value is None
    )
    timeout_seconds: StrictFloat | None = Field(
        default=None, gt=0.0, allow_inf_nan=False, exclude_if=lambda value: value is None
    )
    max_calls_per_job: CallLimit = None
    max_marks: StrictInt | None = Field(default=None, ge=1, exclude_if=lambda value: value is None)
    authority: Literal["block_only", "attest"] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    max_response_bytes: StrictInt | None = Field(
        default=None, ge=1, exclude_if=lambda value: value is None
    )

    @field_validator("provider_id", mode="before")
    @classmethod
    def require_local_provider(cls, value: object) -> object:
        if value is None:
            return None
        provider = role_provider_id(
            value, field="correction.source_marks.mark_inventory.provider_id"
        )
        if provider != PROVIDER_LOCAL:
            raise ValueError(
                f"{MARK_INVENTORY_CLOUD_CODE}: correction.source_marks.mark_inventory.provider_id "
                f"{provider} is a new paid cloud role; it waits for the user's per-role budget "
                "(decision 837 Q132)"
            )
        return provider

    @model_validator(mode="after")
    def validate_enabled_keys(self) -> Self:
        stated = [key for key in _MARK_INVENTORY_ENABLED_KEYS if key in self.model_fields_set]
        if self.enabled:
            missing = [key for key in _MARK_INVENTORY_ENABLED_KEYS if key not in stated]
            absent = [
                key
                for key in _MARK_INVENTORY_ENABLED_KEYS
                if key != "max_calls_per_job" and getattr(self, key) is None
            ]
            if missing or absent:
                raise ValueError(
                    "correction.source_marks.mark_inventory enabled must state "
                    f"{', '.join(sorted({*missing, *absent}))}"
                )
        elif stated:
            raise ValueError(
                "correction.source_marks.mark_inventory disabled takes no other key "
                f"(ignored: {', '.join(stated)})"
            )
        return self

    @model_serializer(mode="wrap")
    def keep_stated_call_limit(self, handler: SerializerFunctionWrapHandler) -> Any:
        # An explicit ``null`` cap of an enabled block is a stated value and stays in the dump;
        # a disabled block has no cap to state.
        data = handler(self)
        if isinstance(data, dict) and not self.enabled:
            data.pop("max_calls_per_job", None)
        return data


class SourceMarkSettings(FrozenConfigModel):
    """R-262 rollout state for source-mark evidence (decision 840).

    ``shadow`` logs text and, with an enabled ``mark_inventory``, non-text mark evidence and
    changes no verdict. ``enforce`` feeds both halves to the result gate; it loads only with an
    enabled ``mark_inventory`` (else ``source_marks_inventory_authority_required``) and a text
    reader quorum (``RuntimeSettings``). ``max_marks`` bounds the text inventory in both modes.
    """

    mode: Literal["off", "shadow", "enforce"]
    max_marks: StrictInt | None = Field(default=None, ge=1, exclude_if=lambda value: value is None)
    mark_inventory: MarkInventorySettings

    @model_validator(mode="before")
    @classmethod
    def require_mark_inventory(cls, value: object) -> object:
        if isinstance(value, Mapping) and "mode" in value and "mark_inventory" not in value:
            raise ValueError("correction.source_marks.mark_inventory must be declared explicitly")
        return value

    @model_validator(mode="after")
    def require_mark_authority(self) -> Self:
        if (self.mode != "off") != (self.max_marks is not None):
            raise ValueError(
                "source_marks shadow requires max_marks only in shadow or enforce mode"
            )
        if self.mode == "enforce" and not self.mark_inventory.enabled:
            raise ValueError(MARK_INVENTORY_AUTHORITY_CODE)
        if self.mode == "off" and self.mark_inventory.enabled:
            raise ValueError("source_marks mark_inventory is ignored while mode is off")
        return self


class CorrectionSettings(FrozenConfigModel):
    service: CorrectionServiceSettings
    store: CorrectionStoreSettings
    review: CorrectionReviewSettings
    candidate_policy: CorrectionCandidatePolicySettings
    technical_verification: dict[str, CorrectionTechnicalVerificationSettings]
    preservation: dict[str, CorrectionPreservationSettings]
    cloud_budget: CorrectionCloudBudgetSettings
    support_preview: SupportPreviewSettings
    source_marks: SourceMarkSettings
    # R3-OBJECT-FIT (decisions 473, 474): required, never defaulted; every tracked profile
    # states ``enabled: false`` (today's behaviour). A missing block is refused.
    object_fit: ObjectFitSettings
    # R3-ALWAYS-IMAGE (decision 315): required, never defaulted; a missing block is refused.
    best_effort_edit: CorrectionBestEffortEditSettings
    # Decision 1048: the planning-incomplete edit dispatch; required, never defaulted, a missing
    # block is refused. Both ``false`` is inert and left out of the runtime identity payload.
    planning_dispatch: CorrectionPlanningDispatchSettings
    # Decision 1064: the editor text; required, never defaulted, a missing block is refused.
    # Today's values are inert and left out of the runtime identity payload.
    editor_text: CorrectionEditorTextSettings
    # R-260 (R-070): the planner question; required, never defaulted, a missing block is refused.
    clarification: CorrectionClarificationSettings
    # R-028 (decision 512): the pixel structure thresholds a global edit must meet next to the VLM
    # inventory (edge agreement, largest changed component). Required, never defaulted, no
    # source ceiling; a missing block is refused. They stay uncalibrated until the laptop round
    # 504 edits qualify them, so tracked profiles keep ``automatic_global_pass:
    # completed_unverified_only``.
    global_structure: GlobalStructureParameters
    # R3-ALWAYS-IMAGE B4b (decisions 315, 378; example E6): how many times the planning gate asks
    # for a plan inside the user's mask when every edit lies outside it. A deployment choice with
    # no source ceiling and no default; 0 turns the re-plan off. Required, never defaulted.
    region_replan_max_attempts: StrictInt = Field(ge=0)
    # Decision 589: the structural key names (case-folded) that declare a requirement kind in tag,
    # JSON and XML prompts, mapped to a ``RequirementKind`` value. Required, never defaulted: a
    # missing or empty map is refused, and the loader binds it for prompt segmentation. It is
    # left out of ``runtime_settings_identity_payload`` so no committed identity digest moves.
    declared_kind_keys: dict[str, str] = Field(min_length=1)
    # R3-A3: optional for ignored local profiles written before it; absent means off.
    # Every tracked profile declares it (test_auto_reference_config).
    # G9b: the profile dump is complete (an ``off`` block is dumped); the identity digest omits an
    # inert block in ``runtime_settings_identity_payload``, so no digest moves.
    references: CorrectionReferenceSettings | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    # Decision 301d: optional for profiles written before it; absent keeps one request per
    # plan and is left out of dumps (every existing digest stays the same). Every tracked
    # profile declares it (test_edit_batching_config).
    edit_batching: CorrectionEditBatchingSettings | None = Field(
        default=None, exclude_if=lambda value: value is None
    )

    @property
    def editor_placed_mode(self) -> bool:
        """Decisions 289a, 299c: whether an automatic ADD is placed by the editor.

        The one place that answers it: a placement job runs the first ordered route alone,
        so that route's entry (else the profile mode) decides for the whole job.
        """

        automatic_add = self.review.automatic_add
        return automatic_add is not None and automatic_add.editor_placed_for(
            self.candidate_policy.ordered_service_ids[0]
        )

    @model_validator(mode="after")
    def validate_multipass_deadlines(self) -> CorrectionSettings:
        if self.references is not None and self.references.multipass.enabled:
            multipass = self.references.multipass
            # Reserve one pass-sized final verification window and owned cleanup.
            required = (
                self.service.support_timeout_seconds
                + 2 * multipass.max_passes * multipass.pass_timeout_seconds
                + self.service.cleanup_timeout_seconds
            )
            if required > self.service.candidate_timeout_seconds:
                raise ValueError(
                    "multipass passes and final verification cannot fit candidate deadline"
                )
        return self

    @model_validator(mode="after")
    def validate_edit_batching(self) -> CorrectionSettings:
        batching = self.edit_batching
        if batching is None:
            return self
        # Exactly the verified routes, as for ``preservation``: every editor a chain may
        # order (the runtime keeps the chain inside them) has its own maximum, never a
        # default, and no entry names an unknown route.
        if set(batching.max_edits_per_request_by_route) != set(self.technical_verification):
            raise ValueError(
                "edit batching max_edits_per_request_by_route must name exactly the verified routes"
            )
        # The shortest chain (every pass plus one whole-verification window per pass, as
        # for multipass) must fit; a longer chain is checked against its real deadline.
        required = (
            self.service.support_timeout_seconds
            + 2 * SHORTEST_EDIT_BATCH_CHAIN_PASSES * batching.pass_timeout_seconds
            + self.service.cleanup_timeout_seconds
        )
        if required > self.service.candidate_timeout_seconds:
            raise ValueError(
                "edit batching shortest chain and final verification cannot fit candidate deadline"
            )
        automatic_add = self.review.automatic_add
        if automatic_add is not None and (automatic_add.multi_kind_mode == "sequential") != (
            batching.mode == "sequential"
        ):
            raise ValueError(
                "automatic ADD multi_kind_mode sequential must match edit batching mode sequential"
            )
        return self

    @model_validator(mode="after")
    def validate_planning_dispatch_mode(self) -> CorrectionSettings:
        # Decision 1048: the dispatch replaces an automatic job's G01 stop; a human-review profile
        # keeps its review exit, so a key that could never act is refused rather than ignored.
        dispatch = self.planning_dispatch
        enabled = dispatch.after_open_questions or dispatch.unplanned_with_user_scope
        if enabled and self.review.mode != "automatic":
            raise ValueError(
                "correction.planning_dispatch requires correction.review.mode automatic"
            )
        return self

    @model_validator(mode="before")
    @classmethod
    def require_explicit_profile(cls, value: object) -> object:
        if not isinstance(value, Mapping):
            return value
        missing = set(cls.model_fields).difference(value) - {"references", "edit_batching"}
        if "source_marks" in missing:
            raise ValueError("correction.source_marks must be declared explicitly")
        if missing:
            raise ValueError("correction profile must declare every setting explicitly")
        return value

    @field_validator("declared_kind_keys")
    @classmethod
    def validate_declared_kind_keys(cls, value: dict[str, str]) -> dict[str, str]:
        from image_correction.audit_plan import RequirementKind

        kinds = {kind.value for kind in RequirementKind}
        for name, kind in value.items():
            if not name or name != name.strip().casefold():
                raise ValueError("declared_kind_keys names must be non-empty and case-folded")
            if kind not in kinds:
                raise ValueError("declared_kind_keys values must be requirement kinds")
        return value

    @field_validator("technical_verification")
    @classmethod
    def validate_technical_service_ids(
        cls,
        value: dict[str, CorrectionTechnicalVerificationSettings],
    ) -> dict[str, CorrectionTechnicalVerificationSettings]:
        if not value:
            raise ValueError("correction requires technical verification profiles")
        if any(re.fullmatch(r"[a-z0-9][a-z0-9._-]{0,127}", item) is None for item in value):
            raise ValueError("technical verification service ID is invalid")
        return value

    @model_validator(mode="after")
    def validate_preservation_routes(self) -> CorrectionSettings:
        # One explicit strategy per verified route; a missing entry never means native_only.
        if set(self.preservation) != set(self.technical_verification):
            raise ValueError("correction preservation must name exactly the verified routes")
        for route, preservation in self.preservation.items():
            if preservation.strategy != "deterministic_composite":
                continue
            assert preservation.inner_feather_px is not None
            assert preservation.max_feather_pixel_passes is not None
            # The dilation runs twice: for the editor mask and in the composite's check.
            passes = preservation.inner_feather_px + 2 * preservation.mask_dilation_px
            work = passes * self.technical_verification[route].max_image_pixels
            if work > preservation.max_feather_pixel_passes:
                raise ValueError(
                    "composite (inner_feather_px + 2 * mask_dilation_px) times "
                    "max_image_pixels exceeds max_feather_pixel_passes"
                )
        # R-025 (decisions 156 and 203a) replaced the decision-114 refusal: an ordered
        # chain may mix strategies. Admission is an allowlist decided per route, never
        # per chain: the Literal strategy type, the per-route strategy rules above and
        # the exact-route-set check admit a route on its own entry (a chain order never
        # makes an entry valid or invalid), and RuntimeSettings requires every ordered
        # route to have an entry. The runtime binds each candidate's own strategy and
        # hashes (candidate_coordinator.py), so advancing to the next route changes
        # how the final image is produced only visibly, by that route's strategy.
        return self


ServiceProfileKind = Literal[
    "sam3", "editor", "vlm", "knowledge", "embedding", "correction", "dino", "ocr"
]
SERVICE_PROFILE_KINDS: tuple[ServiceProfileKind, ...] = (
    "sam3",
    "editor",
    "vlm",
    "knowledge",
    "embedding",
    "correction",
    "dino",
    "ocr",
)
# Top-level keys every standalone profile may declare: identity plus common paths and
# model-setup policy and the replica bound. The project has no separate logging section.
STANDALONE_COMMON_SECTIONS = frozenset(
    {
        "schema_version",
        "profile",
        "service_profile",
        "scaling",
        "signals",
        "paths",
        "model_setup",
        "loopback_test_security",
        "verification",
    }
)
# The only service sections each standalone profile may (and must) declare. The
# embedding service has its own section (decision 364); knowledge reaches it through the
# external client binding. Correction knows every downstream only through its external
# endpoint bindings in these sections.
STANDALONE_SECTIONS: Mapping[str, frozenset[str]] = MappingProxyType(
    {
        "sam3": frozenset({"segmentation"}),
        "editor": frozenset({"editor"}),
        "vlm": frozenset({"vision"}),
        "knowledge": frozenset({"knowledge"}),
        "embedding": frozenset({"embedding"}),
        "dino": frozenset({"dino"}),
        "ocr": frozenset({"ocr"}),
        "correction": frozenset(
            {
                "correction",
                "count_verification",
                "requirement_planner",
                "vision",
                "segmentation",
                "editor",
                "policy",
                "execution",
            }
        ),
    }
)
# Sections a standalone profile may declare but need not; absence keeps the feature off.
STANDALONE_OPTIONAL_SECTIONS: Mapping[str, frozenset[str]] = MappingProxyType(
    {
        "correction": frozenset(
            {
                "placement_planning",
                "placement_semantic_guard",
                "merged_vlm",
                "glossary",
                "claude",
                "gemini",
                "vlm_backends",
                "vlm_role_backends",
                "generation_pipeline",
                "text_verification",
                "qualification",
            }
        ),
        # The editor service hosts the Gemini editor, whose model must be approved.
        "editor": frozenset({"gemini", "qualification"}),
        "knowledge": frozenset({"claude", "policy"}),
    }
)


# Protocol-bound: the default port of each outbound URL scheme.
_DEFAULT_SCHEME_PORTS = {"http": 80, "https": 443}


def _normalized_project_path(value: str) -> str:
    """Compare two configured project-relative paths without touching the disk."""

    return PurePosixPath(value.replace("\\", "/")).as_posix().casefold()


def _outbound_listener(base_url: str) -> tuple[str, str, int]:
    """The ``(scheme, host, port)`` identity of one outbound endpoint."""

    parsed = urlsplit(base_url)
    scheme = parsed.scheme.lower()
    try:
        port = parsed.port
    except ValueError:
        raise ValueError("outbound endpoint port is invalid") from None
    return (
        scheme,
        (parsed.hostname or "").lower(),
        port if port is not None else _DEFAULT_SCHEME_PORTS.get(scheme, 0),
    )


class LoopbackTestSecuritySettings(FrozenConfigModel):
    """Explicit B3-only mapping of logical service credentials to an owned run root."""

    mode: Literal["temporary_credentials_v1"]
    credential_project_root: str

    @field_validator("credential_project_root")
    @classmethod
    def require_unique_tmp_child(cls, value: str) -> str:
        # Safety-bound: one canonical spelling prevents aliases and Windows path forms.
        if (
            not isinstance(value, str)
            or re.fullmatch(r"\.tmp/[a-z0-9][a-z0-9._-]{0,127}", value) is None
            or PureWindowsPath(value).drive
            or value.endswith(".")
        ):
            raise ValueError("temporary credential root must name one canonical .tmp child")
        return value


def _require_loopback_test_endpoint(
    base_url: str, *, key_file: str | None, ca_file: str | None
) -> None:
    parsed = urlsplit(base_url)
    if parsed.hostname not in LOOPBACK_BIND_HOSTS or parsed.scheme != "https":
        raise ValueError("loopback test service destinations require a loopback IP and HTTPS")
    if key_file is None or ca_file is None:
        raise ValueError("loopback test service destinations require a key and CA bundle")


def _resolve_loopback_credential_root(paths: ProjectPaths, configured: str) -> Path:
    LoopbackTestSecuritySettings.require_unique_tmp_child(configured)
    canonical_tmp = paths.root / ".tmp"
    root = paths.root / configured
    if canonical_tmp.is_symlink() or root.is_symlink():
        raise ConfigurationError("temporary credential root cannot be a link")
    try:
        resolved_tmp = canonical_tmp.resolve(strict=True)
        resolved_root = root.resolve(strict=True)
    except OSError:
        raise ConfigurationError("temporary credential root is unavailable") from None
    if (
        resolved_tmp != canonical_tmp
        or resolved_root != root
        or not resolved_tmp.is_dir()
        or not resolved_root.is_dir()
        or resolved_root.parent != resolved_tmp
        or resolved_root == paths.root / ".secrets"
    ):
        raise ConfigurationError("temporary credential root is invalid")
    return resolved_root


def _loopback_outbound_destinations(settings: RuntimeSettings) -> list[object]:
    """Inventory every cross-service outbound binding in a test profile."""

    destinations: list[object] = []
    destinations.extend(settings.enabled_generation_clients())
    if settings.vision is not None and settings.vision.deployment_mode == "external":
        destinations.append(settings.vision)
    if settings.vlm is not None:
        for item in settings.vlm.connections.values():
            connection = VisionSettings.model_validate(item)
            if connection.deployment_mode == "external":
                destinations.append(connection)
    if settings.segmentation is not None and settings.segmentation.deployment_mode == "external":
        destinations.append(settings.segmentation)
    for local in (settings.editor.local, *settings.editor.local_services.values()):
        if local is not None and local.deployment_mode == "external":
            destinations.append(local)
    if settings.service_profile == "correction":
        destinations.extend(route for route in settings.editor.services.values() if route.enabled)
    if settings.editor.openai_images is not None:
        destinations.append(settings.editor.openai_images)
    destinations.extend(settings.editor.openai_images_routes.values())
    if (
        settings.knowledge is not None
        and settings.knowledge.embedding.provider == "openai_embeddings"
    ):
        destinations.append(settings.knowledge.embedding)
    return destinations


class PlacementPlanningSettings(FrozenConfigModel):
    """Bounded Qwen placement of an object that a requirement adds (user decision 123).

    ``max_placements_per_audit`` is a profile value (R3-POLICY-CHOICES, decisions 315, 319(1)).
    It governs human F4 only: the automatic planner has no kind count (decisions 278, 282b).
    The profile rule ``one_kind_per_f4_attestation`` refuses any other value by name, not as a
    clamp. How many instances of one object a request adds has no setting (decision 278); only
    feasibility and named protocol bounds refuse a count. Every setting must be declared
    explicitly.
    """

    enabled: StrictBool
    # Object kinds one human F4 audit may place; one Qwen call (plus repair). No source ceiling
    # (decision 315); ``one_kind_per_f4_attestation`` refuses any value but 1 by name. The
    # automatic planner places every object kind of the plan regardless (decisions 278, 282b)
    # within the planning deadline.
    max_placements_per_audit: StrictInt = Field(ge=1)
    # D6: UTF-8 bytes of keep and must-not-appear context (prompt lists and their schema
    # sections) one placement call may carry; more refuses as
    # ``placement_context_limit_exceeded``. Size it inside the VLM context window per slot.
    max_placement_context_bytes: StrictInt = Field(ge=256)
    # Footprint area of one added instance, as a fraction of the image area.
    min_box_area_fraction: StrictFloat = Field(gt=0.0, lt=1.0)
    max_box_area_fraction: StrictFloat = Field(gt=0.0, le=1.0)
    # Largest fraction of a non-protected object that a new footprint may cover.
    max_occlusion_fraction: StrictFloat = Field(ge=0.0, le=1.0)
    # Configured minimum contact; its mathematical domain is (0, 1].
    min_host_contact_fraction: StrictFloat = Field(gt=0.0, le=1.0)
    # Fraction of a box's height from its bottom edge checked for "on" host contact; (0, 1].
    host_contact_base_fraction: StrictFloat = Field(gt=0.0, le=1.0, allow_inf_nan=False)
    # R3-EXPLICIT-CONFIG (decision 314; was ``observation_audit.HOST_MATCH_MIN_IOU``,
    # decision 126): smallest IoU between a kept object's reported box and the anchor box
    # for that object to count as the host of an "on" or "in" relation (both boxes come
    # from the same reply on the same integer grid). Required; profiles state 0.9.
    host_match_min_iou: StrictFloat = Field(gt=0.0, le=1.0, allow_inf_nan=False)
    # Largest gap, as a fraction of the image side, that still counts as "next to".
    max_adjacency_gap_fraction: StrictFloat = Field(ge=0.0, le=1.0)
    # Largest area ratio between a new instance and the mean visible instance.
    max_instance_scale_ratio: StrictFloat = Field(ge=1.0, allow_inf_nan=False)
    # Schema repairs per placement call (a 0/1 switch); the request policy may lower it further.
    # Protocol-bound (R3-CEILING-SWEEP Q3): the client makes one repair request, never a loop
    # (``QwenClient.request_validated``), so a larger value would be ignored.
    max_schema_repairs: StrictInt = Field(ge=0, le=1)
    # Cap for each placement call and its repair, never above the vision timeout.
    request_timeout_seconds: StrictFloat = Field(gt=0.0, allow_inf_nan=False)

    @model_validator(mode="before")
    @classmethod
    def require_explicit_profile(cls, value: object) -> object:
        if not isinstance(value, Mapping):
            return value
        missing = set(cls.model_fields).difference(value)
        if missing:
            raise ValueError("placement planning profile must declare every setting explicitly")
        return value

    @model_validator(mode="after")
    def one_kind_per_f4_attestation(self) -> PlacementPlanningSettings:
        # Protocol-bound: one F4 reply is attested as one total of one object kind.
        if self.max_placements_per_audit != 1:
            raise ValueError(
                f"max_placements_per_audit {self.max_placements_per_audit} is not implemented: "
                "human F4 attests one object kind, one reply and one total; several object "
                "kinds are added by automatic_add"
            )
        return self

    @model_validator(mode="after")
    def area_bounds_are_ordered(self) -> PlacementPlanningSettings:
        if self.min_box_area_fraction >= self.max_box_area_fraction:
            raise ValueError("placement minimum box area must be below the maximum")
        return self


class PlacementSemanticGuardSettings(FrozenConfigModel):
    """Placement qualification language tags; semantic conflicts come from model fields."""

    supported_languages: tuple[LanguageTag, ...] = Field(min_length=1)

    @model_validator(mode="before")
    @classmethod
    def require_explicit_profile(cls, value: object) -> object:
        if isinstance(value, Mapping):
            if {"veto_hypernyms", "veto_synonyms"}.intersection(value):
                raise ValueError(
                    "placement synonym/hypernym veto settings were removed; "
                    "use structured model conflict evidence"
                )
            if "supported_languages" not in value:
                raise ValueError("placement semantic guard must declare supported_languages")
        return value

    @field_validator("supported_languages", mode="before")
    @classmethod
    def accept_json_arrays(cls, value: object) -> object:
        return tuple(value) if isinstance(value, list) else value

    @model_validator(mode="after")
    def validate_languages(self) -> PlacementSemanticGuardSettings:
        if len(set(self.supported_languages)) != len(self.supported_languages):
            raise ValueError("supported languages must be unique")
        return self


class VerificationSettings(FrozenConfigModel):
    """The one configured visual verifier (decisions 190b, 191, 196, 198).

    Fail-closed allowlist invariant: the verifier is exactly the provider named here,
    and ``RuntimeSettings.validate_verification_selection`` accepts only a (provider,
    model, cloud policy, Claude role) combination that agrees. Nothing is inherited from
    ``vision.*`` or ``claude.*`` and no provider falls back to the other at run time;
    moving from Qwen to Claude Haiku is a committed edit of this block.
    """

    # Decision 456/457: one of the registry ids (``vlm_provider_ids.PROVIDER_IDS``). ``local`` is
    # the OpenAI-compatible local deployment, ``claude`` the labelled Haiku arm; a retired spelling
    # (``qwen``, ``claude-api``) is refused with ``vlm_provider_legacy_id``. Whether this build can
    # run a verifier for the provider is checked in ``validate_verification_selection``.
    provider_id: str
    # Provider-specific model identity, never a wire alias; cross-checked at load. The
    # {2,63} length bound is protocol-bound (the lowercase identity grammar of the registry).
    model_id: str = Field(pattern=r"^[a-z0-9][a-z0-9.-]{2,63}$")
    protocol: Literal["observation_first_v1", "full_payload_v06"]
    # Outer wall-clock bound of one verifier call; same bound as ``VisualVerifierSettings``.
    timeout_seconds: StrictFloat = Field(gt=0.0, allow_inf_nan=False)
    independence_scope: Literal["trust_all", "model", "provider"]
    # Decision 457: which known providers may attest as the verifier (an admin choice; a wrong
    # model is the admin's wrong choice, decision 456 Q2). Required: an absent key is refused, and
    # an empty list means nobody attests. A COUNT row still attests only through a bound
    # qualification report whatever this list says.
    attesting_providers: tuple[str, ...]
    max_response_bytes: StrictInt = Field(ge=1)
    max_prompt_bytes: StrictInt = Field(ge=1)
    max_images: StrictInt = Field(ge=2)
    # Edf1008: required, no source ceiling. Further attempts of one verifier call after a failure
    # no layer classified (``transport_error``); a refusal, window, timeout or classified provider
    # error is never retried. A ledger-booked call owns its id once, so a retry that follows a
    # reservation is refused, not paid twice.
    transport_error_retries: StrictInt = Field(ge=0)
    # b1fix B: required; the copy of a reply the strict validator refused (off when committed).
    output_failure_capture: VerifierOutputFailureCaptureSettings

    @field_validator("provider_id", mode="before")
    @classmethod
    def require_current_provider_id(cls, value: object) -> str:
        return profile_provider_id(value, field="verification.provider_id")

    @field_validator("attesting_providers", mode="before")
    @classmethod
    def require_current_attesting_providers(cls, value: object) -> tuple[str, ...]:
        return attesting_provider_ids(value, field="verification.attesting_providers")


# Protocol-bound refusal texts (stable, searchable codes before the colon).
GENERATION_CLAUDE_VERIFIER_CODE = "generation_claude_verifier"
CLAUDE_VERIFIER_BESIDE_ARM_CODE = "claude_verifier_beside_primary_arm"
# Protocol-bound: the cloud verifier providers whose loader validation exists in this build (a row
# of ``VERIFIER_PROVIDER_RULES`` without a validator below would be accepted unchecked).
_CLOUD_VERIFIER_ADAPTERS = frozenset({PROVIDER_CLAUDE, PROVIDER_GEMINI})


class GenerationEnhancementSettings(FrozenConfigModel):
    """Optional prompt enhancement of the generation pipeline (R-006, R-184, R-226, R-231).

    The mode is chosen here and never by a request. ``off`` enhances nothing and refuses a
    caller prompt; ``caller_supplied`` uses only the caller's prompt; ``vlm`` lets the
    configured enhancer role write it from the original prompt and the references; and
    ``caller_or_vlm`` prefers the caller's prompt and otherwise behaves as ``vlm``.
    ``ledger_check`` ``additive`` admits non-mandatory details and is valid only here, in
    the generation block; ``strict`` keeps R-187 exactly. The call budgets and deadlines
    of the enhancer role stay in ``vlm.enhancement``.

    The decision-547 ``claude_ledger_recheck`` switch is retired (decision 1011): an untrusted
    candidate ledger is never re-authored by a second model, so the key is refused.
    """

    mode: Literal["off", "caller_supplied", "vlm", "caller_or_vlm"]
    # Verify a caller prompt with one ledger call (needs a mode that admits one).
    verify_caller_supplied: StrictBool
    ledger_check: Literal["strict", "additive"]
    # Decision 1071: what a well-formed ledger of this prompt that is not trusted means for the
    # rewrite. ``skip``: the enhancer is not called. ``same_intent_check``: it is called, and its
    # rewrite is used only on the ``same`` verdict of ``vlm.enhancement.same_intent``, which reads
    # the original and the rewrite and no ledger; the job stays capped.
    untrusted_ledger: Literal["skip", "same_intent_check"]
    with_references: Literal["enhance", "original"]
    # One approved template ID per generator family (``GENERATION_ENHANCER_PROMPT_IDS``).
    prompt_ids: dict[str, StrictStr]
    # How many allocated references the enhancer role sees; 0 shows it none. The upper
    # bound is a parser sanity bound; the context fit is checked against the role.
    max_reference_images: StrictInt = Field(ge=0)
    # Decision 760 (optional, ``false`` in every committed profile; the VLM and its rewrite prompt
    # are the main defence): read the text of each reference the rewrite sees with the configured
    # ``text_verification`` readers and refuse a rewrite that copies a span of it. The span length
    # is the profile's own density bound (UTF-8 bytes of the letters/digits/marks form), ``null``
    # exactly when the check is off.
    reference_text_check: StrictBool
    reference_text_min_span_bytes: StrictInt | None = Field(ge=1)

    @model_validator(mode="before")
    @classmethod
    def require_explicit_profile(cls, value: object) -> object:
        if not isinstance(value, Mapping):
            return value
        if "claude_ledger_recheck" in value:
            raise ValueError(
                "vlm_backend_fallback_refused: generation_pipeline.enhancement."
                "claude_ledger_recheck is retired (decision 1011): a second model never "
                "re-authors an untrusted ledger"
            )
        if set(cls.model_fields) - set(value):
            raise ValueError("generation enhancement must declare every setting explicitly")
        if type(value["mode"]) is not str:
            raise ValueError(
                "generation_pipeline.enhancement.mode must be a string (quote off in YAML; "
                "an unquoted off is the boolean false)"
            )
        return value

    @model_validator(mode="after")
    def validate_enhancement(self) -> GenerationEnhancementSettings:
        if set(self.prompt_ids) != set(GENERATION_ENHANCER_PROMPT_IDS):
            raise ValueError("generation enhancement prompt_ids must name every generator family")
        for family, prompt_id in self.prompt_ids.items():
            if prompt_id not in GENERATION_ENHANCER_PROMPT_IDS[family]:
                raise ValueError(
                    f"generation enhancement prompt ID for {family} is not an approved template"
                )
        if self.verify_caller_supplied and self.mode not in {"caller_supplied", "caller_or_vlm"}:
            raise ValueError(
                "generation enhancement verify_caller_supplied needs a mode that admits a "
                "caller prompt"
            )
        if self.untrusted_ledger == "same_intent_check" and self.mode not in {
            "vlm",
            "caller_or_vlm",
        }:
            # Refused rather than silently ignored: no other mode writes a rewrite to check.
            raise ValueError(
                "generation enhancement untrusted_ledger same_intent_check needs a rewrite mode"
            )
        if self.reference_text_check != (self.reference_text_min_span_bytes is not None):
            raise ValueError(
                "generation enhancement reference_text_min_span_bytes must be set when "
                "reference_text_check is true and null when it is false"
            )
        if self.reference_text_check and (
            self.mode not in {"vlm", "caller_or_vlm"} or self.max_reference_images < 1
        ):
            # Refused rather than silently ignored: no reference could reach a rewrite.
            raise ValueError(
                "generation enhancement reference_text_check needs a rewrite mode and "
                "max_reference_images of at least 1"
            )
        return self


class GenerationDeadlineSettings(FrozenConfigModel):
    """Wall-clock bounds of one generation job (GEN-PIPELINE, R-165, R-219).

    ``job_seconds`` bounds the whole job from the first stage to the terminal state; each
    stage seconds value bounds one stage, and a stage call is bounded by the smaller of its
    stage time and what remains of the job. The stage times must fit inside the job time.
    The wait of a manual selection is outside the job (``acceptance.selection_deadline_
    seconds`` bounds it) and holds no resource.
    """

    job_seconds: StrictInt = Field(ge=1)
    planning_seconds: StrictInt = Field(ge=1)
    retrieval_seconds: StrictInt = Field(ge=1)
    enhancement_seconds: StrictInt = Field(ge=1)
    generation_seconds: StrictInt = Field(ge=1)
    verification_seconds: StrictInt = Field(ge=1)

    @model_validator(mode="before")
    @classmethod
    def require_explicit_profile(cls, value: object) -> object:
        if isinstance(value, Mapping) and set(cls.model_fields).difference(value):
            raise ValueError("generation deadlines must declare every setting explicitly")
        return value

    @model_validator(mode="after")
    def stages_fit_in_job(self) -> Self:
        stages = (
            self.planning_seconds
            + self.retrieval_seconds
            + self.enhancement_seconds
            + self.generation_seconds
            + self.verification_seconds
        )
        if stages > self.job_seconds:
            raise ValueError(
                "generation stage deadlines cannot exceed generation_pipeline job_seconds"
            )
        return self


class GenerationStoreSettings(SqliteSettings):
    """Durable generation job store (GEN-PIPELINE, PM-4).

    ``database_path`` and ``artifact_root`` stay inside the project (contained after
    resolving links). ``idempotency_ttl_seconds`` is how long a key replays its job;
    ``retention_seconds`` is how long a terminal job keeps its candidate and reference
    bytes before they are purged; it is at least 1 so the caller can always read the result
    it was just given. Reference bytes are also purged at their frozen bundle's expiry,
    whichever comes first. ``interruption_policy`` is what a restart does with a job a
    previous process left running (decision 245): ``fail`` ends it ``failed`` with
    ``interrupted``; ``resume`` continues it from its last durable stage with every binding
    re-checked (decision 246) and counts each restart against ``max_resumes_per_job``, after
    which the job ends ``failed`` with ``max_resumes_exceeded``. A job in its correction
    stage always ends ``failed`` with ``correction_interrupted`` (decision 253). A job that
    only waits for a manual selection (nothing is running) keeps waiting under either policy
    and its selection deadline still applies.
    """

    database_path: str
    artifact_root: str
    busy_timeout_ms: StrictInt = Field(gt=0)
    idempotency_ttl_seconds: StrictInt = Field(ge=1)
    retention_seconds: StrictInt = Field(ge=1)
    # Artifact-bound: the SQLite INTEGER storage limit of a count parameter.
    max_recovery_jobs: StrictInt = Field(gt=0, le=SQLITE_COUNT_LIMIT_MAX)
    interruption_policy: Literal["fail", "resume"]
    # Restarts one job may be resumed by (decision 246 d); the next one ends it failed. No source
    # ceiling (decision 315): a crash loop spends (1 + value) x the per-job Claude cap.
    max_resumes_per_job: StrictInt = Field(ge=0)
    # Configurable deployment ceiling (decision 629), explicitly 10 in committed profiles.
    max_resumes_bound: StrictInt = Field(ge=0)

    @model_validator(mode="after")
    def resume_count_within_profile_bound(self) -> GenerationStoreSettings:
        if self.max_resumes_per_job > self.max_resumes_bound:
            raise ValueError("max_resumes_per_job exceeds the configured max_resumes_bound")
        return self

    @model_validator(mode="before")
    @classmethod
    def require_explicit_profile(cls, value: object) -> object:
        if isinstance(value, Mapping) and set(cls.model_fields).difference(value):
            raise ValueError("generation store must declare every setting explicitly")
        return value


# Protocol-bound: the job-level share of the generation record's serialized byte limit.
VERDICT_ROWS_BYTES_CEILING: Final = 1_048_576


class GenerationAdmissionSettings(FrozenConfigModel):
    """Concurrent admission of generation jobs and the busy-generator retry bound.

    Jobs overlap up to ``max_concurrent_jobs`` (at least two, so independent work is not
    serialized by policy); GPU stages still serialize behind the host lease. Above
    ``max_concurrent_jobs + max_queue_jobs`` a new job is refused with a 429.
    ``max_concurrent_heavy_stages`` bounds how many jobs run a model stage (planner, enhancer,
    generator, verifier) at once: 1 keeps one heavy model resident on the 8 GB profile. A generator
    that answers ``overloaded`` is retried ``generator_busy_retries`` times inside the
    stage deadline, then the job fails; it is never sent to another generator.
    ``max_prompt_characters`` bounds each caller-supplied prompt at admission, so a request
    can never grow a job record past the store's bound.
    """

    max_concurrent_jobs: StrictInt = Field(ge=2)
    max_queue_jobs: StrictInt = Field(ge=0)
    max_concurrent_heavy_stages: StrictInt = Field(ge=1)
    generator_busy_retries: StrictInt = Field(ge=0)
    generator_busy_backoff_seconds: StrictFloat = Field(gt=0.0, allow_inf_nan=False)
    # Characters allowed in the prompt and, separately, in the enhanced prompt of one
    # request; a longer text is refused with a 413 before a job exists. A profile that hands
    # jobs to the correction service keeps this at or below
    # ``correction.service.max_prompt_characters`` (``RuntimeSettings`` refuses it otherwise).
    max_prompt_characters: StrictInt = Field(ge=1)
    # The cloud permission of a request that does not state one (decision 296d). True only in
    # the 8 GB profiles, whose enabled cloud roles then run without a per-job opt-in; a request
    # may still set ``allow_cloud`` false. A hosted generator always needs an explicit true.
    default_allow_cloud: StrictBool
    # R-267 (decision 567): the rewritten prompt text of a job stays in service memory, never on
    # disk, after the job ends. At most ``prompt_text_hold_entries`` jobs and
    # ``prompt_text_hold_bytes`` UTF-8 bytes in total are kept (the oldest is dropped first; a
    # text larger than the byte bound is not kept), each for ``prompt_text_hold_seconds`` after the
    # job's terminal state. A zero in any of the three keeps nothing after the job ends. A live
    # job's text is bounded by the job limits above.
    prompt_text_hold_entries: StrictInt = Field(ge=0)
    prompt_text_hold_bytes: StrictInt = Field(ge=0)
    prompt_text_hold_seconds: StrictFloat = Field(ge=0.0, allow_inf_nan=False)
    verdict_reason_characters: StrictInt = Field(ge=1)
    verdict_rows_bytes: StrictInt = Field(ge=1)

    @field_validator("verdict_rows_bytes")
    @classmethod
    def verdict_rows_fit_the_job_record(cls, value: int) -> int:
        # Store-integrity ceiling. The store also checks actual remaining record bytes.
        if value > VERDICT_ROWS_BYTES_CEILING:
            raise ValueError("verdict_rows_bytes exceeds the job-level record budget")
        return value

    @model_validator(mode="before")
    @classmethod
    def require_explicit_profile(cls, value: object) -> object:
        if isinstance(value, Mapping) and set(cls.model_fields).difference(value):
            raise ValueError("generation admission must declare every setting explicitly")
        return value


class GenerationRosterStyleSettings(FrozenConfigModel):
    """How each generator family's prompt names its reference images (N078 3.2 item 5).

    The code compiles the roster (image 1..N); a family accepts only the tag conventions
    its model documents: FLUX.2 ``image N`` or a captioned ``IMAGE N OF T``, Qwen-Image-2.1
    ``<imageN>`` or ``Picture N`` (N058). Gemini receives its (rights-checked) references as
    ordered image blocks before the text, so it names them ``image N`` or a captioned
    ``IMAGE N OF T`` line.
    """

    flux2: Literal["image_n", "caption"]
    qwen_image: Literal["qwen_angle", "picture_n"]
    gemini: Literal["image_n", "caption"]

    @model_validator(mode="before")
    @classmethod
    def require_explicit_profile(cls, value: object) -> object:
        if isinstance(value, Mapping) and set(cls.model_fields).difference(value):
            raise ValueError("generation roster style must declare every family explicitly")
        return value


class GenerationLikenessSettings(FrozenConfigModel):
    """Optional named-person policy executed from the configured model's identity reading.

    Enabled blocks intended named-person depiction, while exclusions remain exclusions.
    Missing model evidence is reviewable; name lists cannot replace intent reading.
    """

    block_named_persons: StrictBool

    @model_validator(mode="before")
    @classmethod
    def require_explicit_profile(cls, value: object) -> object:
        if isinstance(value, Mapping) and set(cls.model_fields).difference(value):
            raise ValueError("generation likeness must declare every field explicitly")
        if isinstance(value, Mapping) and "named_person_names" in value:
            raise ValueError("named_person_names is retired; the configured VLM reads identity")
        return value


# Safety-bound (PM ruling): decompression-bomb limit on a reference decoded once before downscaling.
_REFERENCE_DECODE_PIXELS_LIMIT = 67_108_864


class GenerationReferenceSendSettings(FrozenConfigModel):
    """How a retrieved reference is brought to a self-hosted generator's reference bound.

    The same Lanczos downscale the correction path uses (``reference_downscale``, decisions
    55 and 59): a reference above ``max_pixels``, or whose sides are not multiples of
    ``size_multiple``, is resized down (never cropped, never upscaled) before it is sent,
    and the original and the sent size and SHA-256 are recorded. ``max_pixels`` must not
    exceed the generator listener's own ``source_max_pixels`` (a test checks every committed
    profile); a FLUX.2 generator also holds it to the correction cap's range, ``[size_multiple**2,
    FLUX_REFERENCE_MAX_PIXELS]``. ``max_decode_pixels`` bounds the decode of one original
    and ``max_aspect_error`` the relative width/height error the rounding may introduce.
    ``size_policy`` is the one-size rule for generators whose pipeline forces every reference
    to the first one's size: ``keep_first_size`` keeps the references, in send order, whose
    sent size equals the first sent one and drops the others (``reference_size_mismatch``);
    ``per_reference`` (the regular FLUX generation pipeline encodes each reference at its own
    size, decision 447) downscales each reference on its own and drops none for its size.

    ``reference_long_side`` (decision 349, one value for knowledge-base and user-uploaded
    references) is the user's chosen long side in pixels: a FLUX.2 reference is brought down
    to it (ratio kept, never enlarged) and, when it still exceeds ``max_pixels``, on to that
    hardware bound. Absent (``None``) the job is refused for a reference above ``max_pixels``
    (``reference_too_large_for_hardware``) instead of shrinking it on its own; a reference
    that fits is only rounded to ``size_multiple``. Explicit null is required and retained
    in dumps so loading a serialized profile cannot select an implicit transform.
    """

    # No family constant here (decision 315): the cap is model-dependent, so the pipeline checks it
    # against each generator that receives references (``reference_send_fits_generators``).
    max_pixels: StrictInt = Field(ge=1)
    size_multiple: StrictInt = Field(ge=1)
    max_decode_pixels: StrictInt = Field(ge=1, le=_REFERENCE_DECODE_PIXELS_LIMIT)
    max_aspect_error: StrictFloat = Field(gt=0.0, lt=1.0, allow_inf_nan=False)
    size_policy: Literal["keep_first_size", "per_reference"]
    reference_long_side: StrictInt | None = Field(ge=1)

    @model_validator(mode="before")
    @classmethod
    def require_explicit_profile(cls, value: object) -> object:
        if isinstance(value, Mapping) and set(cls.model_fields).difference(value):
            raise ValueError("generation reference_send must declare every setting explicitly")
        return value

    @model_validator(mode="after")
    def validate_range(self) -> Self:
        if not self.size_multiple**2 <= self.max_pixels <= self.max_decode_pixels:
            raise ValueError(
                "generation reference_send needs size_multiple**2 <= max_pixels <= "
                "max_decode_pixels"
            )
        if self.reference_long_side is not None and self.reference_long_side < self.size_multiple:
            raise ValueError("generation reference_send reference_long_side is below size_multiple")
        return self


_CLAMP_ASPECT = re.compile(r"([1-9][0-9]{0,3}):([1-9][0-9]{0,3})", re.ASCII)


def parse_clamp_aspect(value: str) -> tuple[int, int]:
    """Read a ``W:H`` aspect in lowest terms (the grammar of ``output_geometry`` ratios)."""

    found = _CLAMP_ASPECT.fullmatch(value)
    if found is None:
        raise ValueError("aspect must be W:H with four-digit terms")
    width, height = int(found.group(1)), int(found.group(2))
    if math.gcd(width, height) != 1:
        raise ValueError("aspect must be in lowest terms")
    return width, height


class GenerationAspectClampSettings(FrozenConfigModel):
    """The user's optional aspect clamp (decision 470 1c): off by default, every key required.

    Enabled, a first-reference aspect outside ``[min, max]`` (``W:H`` in lowest terms) is moved
    to the nearer bound before the size is fitted, and the job records both aspects. It is a
    product choice, separate from the backend's own side and pixel limits.
    """

    enabled: StrictBool
    min: StrictStr
    max: StrictStr

    @model_validator(mode="before")
    @classmethod
    def require_explicit_profile(cls, value: object) -> object:
        if isinstance(value, Mapping) and set(cls.model_fields).difference(value):
            raise ValueError("generation output_size aspect_clamp must declare every setting")
        return value

    @model_validator(mode="after")
    def validate_range(self) -> Self:
        low, high = parse_clamp_aspect(self.min), parse_clamp_aspect(self.max)
        if low[0] * high[1] > high[0] * low[1]:
            raise ValueError("generation output_size aspect_clamp min is above max")
        return self

    def bounds(self) -> tuple[tuple[int, int], tuple[int, int]]:
        return parse_clamp_aspect(self.min), parse_clamp_aspect(self.max)


class GenerationOutputSizeSettings(FrozenConfigModel):
    """How a generation job without a requested size takes its output size (decisions 467, 470).

    ``first_reference`` gives the job the aspect of the first reference the generator receives,
    at ``pixel_budget`` (a hard ceiling in pixels, also bounded by the generator's own
    ``request.max_pixels`` and, while its batch is measured, the measured size), rounded to the
    generator's grid inside its side bounds; ``max_aspect_error`` is the relative width/height
    error the grid rounding may add. ``fixed`` keeps the generator's ``output_geometry``
    default for every job. An explicit request size or aspect ratio wins over both.
    """

    policy: Literal["first_reference", "fixed"]
    pixel_budget: StrictInt = Field(ge=1)
    max_aspect_error: StrictFloat = Field(gt=0.0, lt=1.0, allow_inf_nan=False)
    aspect_clamp: GenerationAspectClampSettings

    @model_validator(mode="before")
    @classmethod
    def require_explicit_profile(cls, value: object) -> object:
        if isinstance(value, Mapping) and set(cls.model_fields).difference(value):
            raise ValueError("generation output_size must declare every setting explicitly")
        return value


class GenerationCorrectionPermissions(FrozenConfigModel):
    """Permissions the generation-to-editing handoff may put into its correction request.

    Decision 319(6): each is a profile choice (every committed profile states ``false``, the
    flow starts closed) bounded by the deployment ``policy.allow_*`` of the same name, which
    is checked on the runtime settings. A true value only lets the handoff ask; the audit
    gates, placement approval and the verifier still decide every pass.
    """

    pose_change: StrictBool
    layout_change: StrictBool
    global_edit: StrictBool
    # Lets the handoff ask for the verified part of a correction that cannot meet every
    # requirement; it is delivered labelled partial and never as a pass.
    partial_result: StrictBool
    # R-259: the change kinds the handoff may put into its correction request, bounded by the
    # deployment ``policy.change_kind_ceiling``. The three flags above must agree with it.
    change_kind_ceiling: GrantList

    @model_validator(mode="before")
    @classmethod
    def require_explicit_profile(cls, value: object) -> object:
        if isinstance(value, Mapping) and set(cls.model_fields).difference(value):
            raise ValueError("generation correction permissions must declare every key")
        return value

    @model_validator(mode="after")
    def validate_permissions(self) -> Self:
        if self.pose_change and not self.layout_change:
            raise ValueError("generation correction pose_change requires layout_change")
        if not self.change_kind_ceiling:
            # An empty list would reach the request as "no explicit kinds" (the flag-implied
            # set), which is wider than the empty list it was written as.
            raise ValueError("generation correction change_kind_ceiling must list a kind")
        validate_grants(self.change_kind_ceiling)
        pose, layout, whole = flags_from_pairs(grant_pairs(self.change_kind_ceiling))
        if pose != self.pose_change or layout != self.layout_change or whole != self.global_edit:
            raise ValueError(
                "generation correction change_kind_ceiling disagrees with pose_change, "
                "layout_change or global_edit"
            )
        return self


class GenerationCountRepairSettings(FrozenConfigModel):
    """Decision 930: after generation, an attested wrong object count is repaired by the
    configured correction editor and re-verified by the correction's own verification.

    ``trigger`` ``count_only`` fires when every unsatisfied check of the selected candidate is
    an attested typed count reading (surplus or deficit) on a trusted report with no cap;
    ``count_any`` fires when at least one such count is wrong, other misses joining the same
    edit. An unattested count never fires. ``max_rounds`` caps the correction's edit rounds of
    a count repair (at most ``max_edit_rounds``). ``enabled`` false keeps the generic path.
    """

    enabled: StrictBool
    max_rounds: StrictInt = Field(ge=1)
    trigger: Literal["count_only", "count_any"]

    @model_validator(mode="before")
    @classmethod
    def require_explicit_profile(cls, value: object) -> object:
        if isinstance(value, Mapping) and set(cls.model_fields).difference(value):
            raise ValueError("generation correction count_repair must declare every setting")
        return value


class GenerationAttestedRemovalSettings(FrozenConfigModel):
    """Corfix (decision 943): how the correction removes an object the generation verifier
    attested present although the prompt excludes it (an ordinary prompt negative).

    ``sam_mask`` plans one object removal over every instance of the excluded entity: SAM 3
    masks plus a masked edit (``RegionSelection.ALL``), allowed only below a
    ``permissions.change_kind_ceiling`` that lists ``object_remove``. ``prompt_only`` plans ONE
    mask-free whole-image instruction edit of the candidate (the editor's global edit, no SAM,
    no mask), built from the ledger's entity text. It needs the ``global_edit`` permission, an
    ``object_remove`` entry in ``permissions.change_kind_ceiling`` and a mask-free Images Edit
    route in the correction chain (checked on the runtime settings); a profile that lacks one is
    refused at load, never silently served by the mask route. Decision 943: both routes exist so
    the live A/B can pick the committed value. Override example for the A/B (``.local`` overlay):
    ``generation_pipeline.correction.attested_removal.route: prompt_only`` together with
    ``permissions.global_edit: true`` and a ceiling that lists a whole-image kind.
    """

    route: Literal["prompt_only", "sam_mask"]

    @model_validator(mode="before")
    @classmethod
    def require_explicit_profile(cls, value: object) -> object:
        if isinstance(value, Mapping) and set(cls.model_fields).difference(value):
            raise ValueError("generation correction attested_removal must declare every setting")
        return value


class GenerationCorrectionSettings(FrozenConfigModel):
    """Optional generate-then-correct stage (GEN-CORRECT, R-008, R-165).

    ``mode`` ``off`` runs generation alone (the user first runs generation alone, Q-3);
    ``after_generation`` runs one correction job on the selected candidate after selection,
    reusing the generation job's ledger and frozen bundle (no second plan, no second
    retrieval). ``correct_when`` ``not_passed`` corrects only a candidate whose verdict is
    not a pass, except when the verdict is ``completed_unverified`` and every limit on it is
    one a correction cannot lift (record reason ``correction_skipped_capped``, decision 410),
    or when the verdict is ``needs_review`` or ``completed_unverified`` with no violated row
    and no count-repair facts or unverified text scope (record reason
    ``correction_skipped_nothing_violated`` with ``violated_count`` and
    ``unverifiable_count``; no pass is claimed);
    ``always`` corrects every selected candidate. The generation-only result is
    always kept beside the correction result. ``timeout_seconds`` bounds the whole stage
    (it starts after selection and is independent of the generation stage deadlines).
    The policy fields feed the correction request; ``permissions`` states which widening
    permissions (pose, layout, global edit, partial results) the handoff may ask for.
    """

    mode: Literal["off", "after_generation"]
    correct_when: Literal["not_passed", "always"]
    timeout_seconds: StrictInt = Field(ge=1)
    provider_profile_id: str | None = Field(
        pattern=r"^[A-Za-z0-9][A-Za-z0-9._:-]*$", min_length=1, max_length=128
    )
    preservation_mode: Literal["semantic", "pixel_exact"]
    # Same-editor edit rounds the correction request asks for (decision 282c, at least 1).
    max_edit_rounds: StrictInt = Field(ge=1)
    max_reference_images: StrictInt = Field(ge=0)
    # Optional VLM calls the handoff asks of the correction job (decision 476: 3); an explicit
    # ``null`` asks for unlimited (still counted), which the correction deployment must allow.
    max_extra_vlm_calls: CallLimitOrZero
    permissions: GenerationCorrectionPermissions
    # Decision 930: the edit-based repair of an attested wrong count (required).
    count_repair: GenerationCountRepairSettings
    # Corfix (decision 943): the removal route of an attested-violated prompt negative (required).
    attested_removal: GenerationAttestedRemovalSettings

    @model_validator(mode="before")
    @classmethod
    def require_explicit_profile(cls, value: object) -> object:
        if isinstance(value, Mapping) and set(cls.model_fields).difference(value):
            raise ValueError("generation correction must declare every setting explicitly")
        return value

    @model_validator(mode="after")
    def validate_correction(self) -> Self:
        if self.mode == "after_generation" and self.provider_profile_id is None:
            raise ValueError("generation correction after_generation needs provider_profile_id")
        if self.attested_removal.route == "prompt_only":
            if not self.permissions.global_edit:
                raise ValueError(
                    "generation correction attested_removal.route prompt_only needs "
                    "permissions.global_edit (the backend's global edit capability)"
                )
            if (ChangeKind.OBJECT_REMOVE, ChangeScope.TARGET) not in grant_pairs(
                self.permissions.change_kind_ceiling
            ):
                # The route widens the scope, never the kind: object_remove must be granted.
                raise ValueError(
                    "generation correction attested_removal.route prompt_only needs "
                    "permissions.change_kind_ceiling to list object_remove"
                )
            if self.mode != "after_generation":
                raise ValueError(
                    "generation correction attested_removal.route prompt_only needs "
                    "mode after_generation"
                )
        repair = self.count_repair
        if repair.enabled and self.mode != "after_generation":
            raise ValueError("generation correction count_repair needs mode after_generation")
        if repair.max_rounds > self.max_edit_rounds:
            raise ValueError(
                "generation correction count_repair.max_rounds exceeds max_edit_rounds"
            )
        return self


_CORRECTION_OUTPUT_SEGMENT: Final = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")


def generation_correction_output_root(artifact_root: str) -> str:
    """The POSIX run directory below which a generate-then-correct job nests its correction
    output (``<root>/<generation job id>/correction``): the generation store's own artifact
    root, which must itself sit below ``runs`` because the correction request contract only
    accepts run directories there. Raises ``ValueError`` otherwise."""

    parts = [item for item in PurePosixPath(artifact_root.replace("\\", "/")).parts if item != "."]
    if (
        not parts
        or parts[0] != "runs"
        or len(parts) < 2
        or any(_CORRECTION_OUTPUT_SEGMENT.fullmatch(item) is None for item in parts)
    ):
        raise ValueError(
            "generation_pipeline.store.artifact_root must be a safe directory below runs "
            "when generation_pipeline.correction is after_generation"
        )
    return "/".join(parts)


class GenerationCountReseedSettings(FrozenConfigModel):
    """Extra generate-and-verify rounds for a count-only shortfall (decision 295 F3, R-249).

    With ``enabled`` true, a self-hosted job in which no candidate passed, but some
    candidate missed a pass only on typed count readings (a surplus or a deficit), runs up
    to ``max_rounds`` more rounds. Each round generates ``candidates_per_round`` new
    candidates and verifies only them, and the verdicts are ranked together. Every pass
    rule is unchanged. ``seed_policy`` ``next_candidate`` continues the request's
    consecutive seeds; ``new_seed`` draws a fresh in-range seed per round (at most
    ``max_seed_draws`` draws) and records it.
    A round starts only if its worst case (``generation_seconds + verification_seconds``)
    still fits inside ``deadline_share`` of ``job_seconds`` and inside the time the job has
    left. Absent or disabled, generation runs exactly one round. The extra rounds are
    outside the R-249 normal-path latency target and are reported in the job record.
    """

    enabled: StrictBool
    # The material values live in the profile (R3-DAY-CEILING G2). The round count is a cost
    # choice with no source ceiling (decision 315): the loop already ends on the job's candidate
    # limit, ``deadline_share`` and the job deadline, so a large value only means "until one of
    # those stops it". A round that produces nothing still counts, which is why the candidate
    # limit alone is not its bound.
    max_rounds: StrictInt = Field(ge=1)
    # Protocol-bound: the candidate index space of one job is ``MAX_CANDIDATES_PER_JOB`` (4 index
    # digits of the ``.../candidates/{index}`` route, also the request parser's bound for ``n``)
    # and the pipeline clamps a round to what is left of it, so a larger round could never run.
    # The number of rounds and the seed draws stay profile values with no source ceiling.
    candidates_per_round: StrictInt = Field(ge=1, le=MAX_CANDIDATES_PER_JOB)
    # Protocol-bound (mathematical domain): a share of ``job_seconds``; above 1 no round could
    # fit the job deadline, which the start rule already checks.
    deadline_share: StrictFloat = Field(gt=0.0, le=1.0, allow_inf_nan=False)
    seed_policy: Literal["next_candidate", "new_seed"]
    # Random draws a ``new_seed`` round makes for a start disjoint from the planned seeds
    # before it stops ``seed_range_exhausted``. A draw costs no model call. A retry-style choice
    # with no source ceiling (decision 315); the integer is finite, so the loop ends. Failure
    # mode: ``_reseed_first_seed`` is a synchronous loop (no await point) that returns on the
    # first free start, so the full count runs only when every draw collides, and then it blocks
    # the event loop of the serving process for that many draws; size it for the draws accepted.
    max_seed_draws: StrictInt = Field(ge=1)

    @model_validator(mode="before")
    @classmethod
    def require_explicit_profile(cls, value: object) -> object:
        if isinstance(value, Mapping) and set(cls.model_fields).difference(value):
            raise ValueError("generation count_reseed must declare every setting explicitly")
        return value


class GenerationRequestImagesSettings(FrozenConfigModel):
    """How a request's ``input_image`` and a reference used as the canvas are brought to the
    edit flow (decisions 346, 352; R3 batch E1).

    ``edit_source_long_side`` is the user's edit-source size: ``None`` keeps the source bytes
    untouched, a value resizes the long side to that many pixels with the ratio kept (down or
    up; a transform that is recorded with both hashes). ``reference_as_canvas`` ``on`` lets a
    retrieved reference whose frozen role is in ``canvas_roles`` stand in as the edit source
    when the request names no image (labelled ``reference_used_as_canvas``); ``off`` never
    does. The block is optional; absent it reads ``edit_source_long_side: None``,
    ``reference_as_canvas: off``, and it is omitted from dumps so the settings hash of a
    profile that does not declare it stays put.
    """

    edit_source_long_side: StrictInt | None = Field(ge=1)
    reference_as_canvas: Literal["off", "on"]
    canvas_roles: tuple[ReferenceRole, ...]

    @model_validator(mode="before")
    @classmethod
    def require_explicit_profile(cls, value: object) -> object:
        if isinstance(value, Mapping) and set(cls.model_fields).difference(value):
            raise ValueError("generation request_images must declare every setting explicitly")
        return value

    @model_validator(mode="after")
    def validate_canvas(self) -> Self:
        if len(set(self.canvas_roles)) != len(self.canvas_roles):
            raise ValueError("generation request_images canvas_roles must be unique")
        if self.reference_as_canvas == "on" and not self.canvas_roles:
            raise ValueError("generation request_images reference_as_canvas on needs canvas_roles")
        return self


class GenerationPlaceIdentitySettings(FrozenConfigModel):
    """The place label of decision 351.

    ``label``: a sent reference whose frozen role is in ``reference_roles`` (or whose
    knowledge concept kind is in ``place_kinds`` or ``landmark_kinds``) is a place reference.
    Only complete, entity-bound model fields affirming its named place identity remove
    ``place_identity_unverified``. Missing readings cap the job; a reference's kind alone
    cannot prove user intent. ``off`` records nothing.
    The block is optional (absent reads ``off``) and omitted from dumps while absent;
    ``place_kinds`` and ``landmark_kinds`` are optional and omitted while empty.
    """

    mode: Literal["off", "label"]
    reference_roles: tuple[ReferenceRole, ...]
    place_kinds: tuple[ConceptKind, ...] = Field(default=(), exclude_if=lambda value: not value)
    landmark_kinds: tuple[ConceptKind, ...] = Field(default=(), exclude_if=lambda value: not value)

    @model_validator(mode="before")
    @classmethod
    def require_explicit_profile(cls, value: object) -> object:
        if isinstance(value, Mapping) and (
            set(cls.model_fields).difference(value) - {"place_kinds", "landmark_kinds"}
        ):
            raise ValueError("generation place_identity must declare every setting explicitly")
        if isinstance(value, Mapping) and "landmark_names" in value:
            raise ValueError("landmark_names is retired; the configured VLM reads place identity")
        return value

    @model_validator(mode="after")
    def validate_lists(self) -> Self:
        if len(set(self.reference_roles)) != len(self.reference_roles):
            raise ValueError("generation place_identity reference_roles must be unique")
        if self.mode == "label" and not (self.reference_roles or self.place_kinds):
            raise ValueError("generation place_identity label needs reference_roles or place_kinds")
        for kinds in (self.place_kinds, self.landmark_kinds):
            if len(set(kinds)) != len(kinds):
                raise ValueError("generation place_identity kinds must be unique")
        return self


class ModelMemoryConfirmerSettings(FrozenConfigModel):
    """One confirmer of the model-memory pass: a provider family and a model id (decision 514).

    ``local`` leases ``vlm_stage``'s role of the profile's VLM and needs it; ``claude`` books its
    calls in the primary Haiku arm window under the arm role ``model_memory_confirm`` and has no
    stage (``null``); ``gemini`` (decision 555, 1B) books its calls in the ``gemini_vlm`` window
    under the stage ``model_memory`` and has no stage either. Any other provider has no
    image-capable adapter and is refused by name. ``model_id`` is ASCII, exact and equals the
    served model: a reply from another model is no confirmation.
    """

    provider_id: str = Field(min_length=1, max_length=64, pattern=r"^[a-z][a-z0-9-]*$")
    model_id: str
    vlm_stage: Literal["verification", "audit"] | None
    timeout_seconds: StrictInt = Field(ge=1)

    @model_validator(mode="before")
    @classmethod
    def require_explicit_profile(cls, value: object) -> object:
        if isinstance(value, Mapping) and set(cls.model_fields).difference(value):
            raise ValueError("a model_memory_pass confirmer must declare every setting explicitly")
        return value

    @field_validator("provider_id", mode="before")
    @classmethod
    def require_current_provider_id(cls, value: object) -> str:
        current = role_provider_id(
            value, field="generation_pipeline.model_memory_pass.confirmers.provider_id"
        )
        refusal = model_memory_provider_refusal(current)
        if refusal is not None:
            raise ValueError(refusal)
        return current

    @field_validator("model_id", mode="before")
    @classmethod
    def require_ascii_model_id(cls, value: object) -> str:
        if type(value) is not str or MODEL_MEMORY_MODEL_ID.fullmatch(value) is None:
            raise ValueError("a model_memory_pass confirmer model_id must be exact ASCII text")
        return value

    @model_validator(mode="after")
    def validate_stage(self) -> Self:
        if (self.provider_id == PROVIDER_LOCAL) != (self.vlm_stage is not None):
            raise ValueError(
                "a local model_memory_pass confirmer names a vlm_stage; "
                "a claude or gemini one has null"
            )
        return self


# Protocol-bound closed label of a prompt text the job record names instead of storing, because
# its UTF-8 size is above ``prompt_text_record.max_bytes`` (generation prompt texts and the
# same-intent rejected rewrite share it).
PROMPT_TEXT_TOO_LARGE: Final = "too_large"


class GenerationPromptTextRecordSettings(FrozenConfigModel):
    """Opt-in copy of the generator and enhanced prompt texts in the job record (b1fix A4).

    Decision 567 (user) keeps the rewritten prompt text in service memory only, so every
    committed profile carries ``enabled: false``; an evaluation profile turns it on to show
    whether a count or a name survived enhancement. When on, each text is stored next to its
    digest only if its UTF-8 size is at most ``max_bytes`` (otherwise the record names the
    omission), and a reader re-checks the digest. It never changes the generation itself.
    """

    enabled: StrictBool
    max_bytes: StrictInt = Field(ge=1)

    @model_validator(mode="before")
    @classmethod
    def require_explicit_profile(cls, value: object) -> object:
        if isinstance(value, Mapping) and set(cls.model_fields).difference(value):
            raise ValueError("prompt_text_record must declare every setting explicitly")
        return value


class GenerationModelMemoryPassSettings(FrozenConfigModel):
    """The optional model-memory pass (decisions 347, 352, 514): labelled.

    ``on`` waives the single cap ``identity_unreferenced`` (a specific-entity keyword with no
    approved record) only when EVERY configured confirmer answers ``recognised`` for each such
    keyword on each candidate, and labels the job "verified by model memory, no reference". Any
    dissent, ``unsure``, unparseable reply, failure, refusal, timeout or call cap leaves the job
    ``completed_unverified``. ``min_confirmers`` is the minimum LENGTH of ``confirmers`` (at least
    two, safety-bound by decision 347); it is never a quorum. ``require_distinct_providers`` true
    refuses two confirmers of one provider family at load (committed profiles: false, decision
    514). ``max_calls_per_job`` bounds the confirmer calls of one job (``null``: unlimited,
    decision 457); a job that would exceed it asks nothing. ``stage_seconds`` bounds the whole
    stage; ``max_image_pixels`` and ``max_image_bytes`` bound each candidate shown (a larger one
    is never resampled: the pass is unavailable). The block is required in every profile (committed:
    ``off``); an absent block is refused. Two names for one cloud model, or a local gateway that
    fronts a cloud model, cannot be detected from the profile and are not claimed to be.
    """

    mode: Literal["off", "on"]
    confirmers: tuple[ModelMemoryConfirmerSettings, ...]
    min_confirmers: StrictInt | None
    require_distinct_providers: StrictBool
    max_calls_per_job: CallLimit
    stage_seconds: StrictInt = Field(ge=1)
    max_image_pixels: StrictInt = Field(ge=1)
    max_image_bytes: StrictInt = Field(ge=1)

    @model_validator(mode="before")
    @classmethod
    def require_explicit_profile(cls, value: object) -> object:
        if isinstance(value, Mapping) and set(cls.model_fields).difference(value):
            raise ValueError("generation model_memory_pass must declare every setting explicitly")
        return value

    @model_validator(mode="after")
    def validate_confirmers(self) -> Self:
        count = len(self.confirmers)
        if self.mode == "on" or count or self.min_confirmers is not None:
            if self.min_confirmers is None or not 2 <= self.min_confirmers <= count:
                raise ValueError(
                    "model_memory_pass min_confirmers is the minimum length of confirmers: "
                    "2 <= min_confirmers <= len(confirmers)"
                )
            refusal = model_memory_independence_refusal(
                [(item.provider_id, item.model_id) for item in self.confirmers],
                require_distinct_providers=self.require_distinct_providers,
            )
            if refusal is not None:
                raise ValueError(refusal)
        return self


class GenerationVariantSelectionSettings(FrozenConfigModel):
    """Which variant of a keyword's references is sent (decision 357).

    ``on``: among a keyword's approved references that carry a variant tag, the variant the
    prompt names wins, else the variant with the most approved references; a variant the
    prompt negates is excluded. ``tie_rule`` decides equal counts: ``highest_ranked`` takes
    the variant of the best-ranked reference, ``drop_keyword`` sends none for the keyword and
    caps the job (``variant_ambiguous``). ``off`` keeps the allocator's rank order. The block
    is optional (absent reads ``off``) and omitted from dumps while absent.
    """

    mode: Literal["off", "on"]
    tie_rule: Literal["highest_ranked", "drop_keyword"]

    @model_validator(mode="before")
    @classmethod
    def require_explicit_profile(cls, value: object) -> object:
        if isinstance(value, Mapping) and set(cls.model_fields).difference(value):
            raise ValueError("generation variant_selection must declare every setting explicitly")
        return value


class GenerationPipelineSettings(GeneratorRegistrySettings):
    """The ``generation_pipeline`` block: GEN-CONFIG owns the generator registry and
    product ``n``; GEN-RETRIEVAL owns ``retrieval``; ENHANCE-WIRING owns ``enhancement``;
    GEN-SELECT-ACCEPT owns ``acceptance``; GEN-PIPELINE owns ``deadlines``, ``store``,
    ``admission`` and ``roster_style`` (GEN_PIPELINE_TASK_SPLIT)."""

    retrieval: GenerationRetrievalSettings
    part_instruction: object
    enhancement: GenerationEnhancementSettings
    acceptance: GenerationAcceptanceSettings
    deadlines: GenerationDeadlineSettings
    store: GenerationStoreSettings
    admission: GenerationAdmissionSettings
    roster_style: GenerationRosterStyleSettings
    # Decision 1040: admit one original-prompt dispatch after an authenticated payload rejection.
    dispatch_original_on_planner_schema_rejection: StrictBool
    # Decision 1050 A1: the same single dispatch after a bound local-planner payload rejection.
    dispatch_original_on_local_planner_schema_rejection: StrictBool
    # Decision 1050 A3: the same single dispatch after a reply-less local planner failure or a
    # planning-stage overrun of a local planner.
    dispatch_original_on_planner_unavailable: StrictBool
    # Decision 342: the optional named-person block (required; committed false).
    likeness: GenerationLikenessSettings
    # R3-GEN-REF-DOWNSCALE: how a reference reaches a self-hosted generator (required).
    reference_send: GenerationReferenceSendSettings
    # R3-GEN-SIZE-REF (decisions 467, 470): the output size of a job that names none (required).
    output_size: GenerationOutputSizeSettings
    # GEN-CORRECT: absent means correction off (generation alone); omitted from dumps while
    # absent so the settings hash of an undeclared profile stays put.
    correction: GenerationCorrectionSettings | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    # Decision 295 F3: absent means one round (no reseed); omitted from dumps while absent so
    # the settings hash of an undeclared profile stays put.
    count_reseed: GenerationCountReseedSettings | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    # R3 batch E1 (decisions 346, 351, 352, 357): optional blocks, absent reads "off"/"no
    # transform"; omitted from dumps while absent so an undeclared profile's hash stays put.
    request_images: GenerationRequestImagesSettings | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    place_identity: GenerationPlaceIdentitySettings | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    variant_selection: GenerationVariantSelectionSettings | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    # T-E2f (decisions 315, 347, 352, 514): the optional model-memory pass, required in every
    # profile (committed `mode: off`); an absent block is refused, never read as off.
    model_memory_pass: GenerationModelMemoryPassSettings
    # b1fix A4: the opt-in copy of the prompt texts sent to the generator in the job record;
    # required, ``enabled: false`` committed (decision 567 keeps the text in memory only).
    prompt_text_record: GenerationPromptTextRecordSettings
    # Decision 788: an explicit generation-only verifier in a named Claude evaluation window.
    # Omission never enables this paid route or alters the existing verifier selection.
    named_claude_verification: VerificationSettings | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    # Decision 823: a named verification window may explicitly limit its requested n.
    # Omission keeps the full backend-feasible forecast and preserves existing profile digests.
    named_claude_verification_max_n: StrictInt | None = Field(
        default=None, ge=1, exclude_if=lambda value: value is None
    )

    @model_validator(mode="before")
    @classmethod
    def require_explicit_profile(cls, value: object) -> object:
        if not isinstance(value, Mapping):
            return value
        optional = {
            "correction",
            "count_reseed",
            "request_images",
            "place_identity",
            "variant_selection",
            "named_claude_verification",
            "named_claude_verification_max_n",
        }
        missing = set(cls.model_fields) - set(value) - optional
        _require_pending_store_keys(missing, {"part_instruction"})
        if missing:
            raise ValueError("generation pipeline must declare every section explicitly")
        return value

    @model_validator(mode="after")
    def validate_part_instruction(self) -> Self:
        if self.part_instruction is not None:
            raise _PendingStoreSettingError(
                "generation_pipeline.part_instruction is not implemented yet"
            )
        return self

    @model_validator(mode="after")
    def validate_model_memory_pass_candidates(self) -> Self:
        memory = self.model_memory_pass
        reseed = self.count_reseed
        if memory.mode == "on" and reseed is not None and reseed.enabled:
            # A reseed round adds candidates after the confirmers answered; each pass is bound to
            # the candidate set it was asked about, so the two cannot run together.
            raise ValueError(
                "generation model_memory_pass on cannot run with count_reseed enabled: reseeded "
                "candidates would be unconfirmed"
            )
        return self

    @model_validator(mode="after")
    def validate_named_verification_max_n(self) -> Self:
        ceiling = self.named_claude_verification_max_n
        if ceiling is None:
            return self
        if self.named_claude_verification is None:
            raise ValueError("named_claude_verification_max_n requires named_claude_verification")
        super().resolve_count(ceiling)
        # Decision 929: a count prompt's n is admitted too, so the ceiling bounds the larger one.
        if self.n.upper_bound() > ceiling:
            raise ValueError(
                "named_claude_verification_max_n must admit n.default and n.when_count_requirement"
            )
        return self

    def resolve_count(self, n: object = None) -> int:
        count = super().resolve_count(n)
        ceiling = self.named_claude_verification_max_n
        if ceiling is not None and count > ceiling:
            raise GenerationError(
                "named_generation_n_limit",
                param="n",
                detail=limit_detail("n", count, ceiling, what="named Claude verification limit"),
            )
        return count

    def reference_role_calls(self, provider_id: str) -> int | None:
        """The calls one job may book under the reference-verifier role of ``provider_id``
        (``reference_verify_primary`` / the Gemini stage ``reference_verify``): the reference
        verification's own limit (second look included) while that provider serves it, plus the
        identity judge's while that provider serves it through the same role (decision 950).
        OpenAI identity has its own role. ``None`` when a part is unlimited."""

        total = 0
        check = self.retrieval.reference_verification
        identity = self.acceptance.identity_judge
        for used, calls in (
            (check.mode == "on" and check.provider_id == provider_id, check.calls_per_job),
            (
                provider_id != PROVIDER_OPENAI and identity.provider_id == provider_id,
                identity.max_calls_per_job,
            ),
        ):
            if used:
                if calls is None:
                    return None
                total += calls
        return total

    def verification_candidates(self, n: int) -> int:
        reseed = self.count_reseed
        if reseed is not None and reseed.enabled:
            n += reseed.max_rounds * reseed.candidates_per_round
        return min(n, MAX_CANDIDATES_PER_JOB)

    def max_verification_candidates(self, openai_image_calls: int | None = None) -> int:
        largest = 0
        for generator in self.generators.values():
            if not generator.enabled:
                continue
            if isinstance(generator, GeminiGeneratorSettings):
                # The hosted generator produces one candidate per call.
                limit = generator.max_calls_per_job
                n = MAX_CANDIDATES_PER_JOB if limit is None else limit
            elif isinstance(generator, OpenAIImageGeneratorSettings):
                # One candidate per call. Its call limit belongs to ``openai_image``.
                n = openai_image_calls or MAX_CANDIDATES_PER_JOB
            else:
                client, batch = generator.client, generator.batch
                assert client is not None and batch is not None
                request = client.request
                n = min(
                    MAX_CANDIDATES_PER_JOB, request.max_seed - max(0, request.seed_minimum()) + 1
                )
                if batch.seconds_per_call is not None:
                    # Use the submission check at its exact floating-point boundary.
                    lower, upper = 0, n
                    while lower < upper:
                        candidate = (lower + upper + 1) // 2
                        calls = -(-candidate // request.max_n)
                        try:
                            check_deadline_feasible(
                                generator, candidate, calls, self.deadlines.generation_seconds
                            )
                        except DeadlineInfeasibleError:
                            upper = candidate - 1
                        else:
                            lower = candidate
                    n = lower
            largest = max(largest, min(n, MAX_CANDIDATES_PER_JOB))
        ceiling = self.named_claude_verification_max_n
        if ceiling is not None:
            largest = min(largest, ceiling)
        return self.verification_candidates(largest) if largest else 0

    @model_validator(mode="after")
    def validate_canvas_needs_correction(self) -> Self:
        images = self.request_images
        if images is None or images.reference_as_canvas != "on":
            return self
        if self.correction is None or self.correction.mode != "after_generation":
            # The canvas is edited by the correction stage; without it nothing would change it.
            raise ValueError(
                "generation request_images reference_as_canvas on needs correction.mode "
                "after_generation"
            )
        return self

    @model_validator(mode="after")
    def validate_count_reseed(self) -> Self:
        reseed = self.count_reseed
        if reseed is None or not reseed.enabled:
            return self
        if self.store.interruption_policy == "resume":
            # A resumed job re-checks its stored seeds against the request's planned seeds
            # (decision 246); reseeded seeds are outside that plan.
            raise ValueError("generation count_reseed cannot run with interruption_policy resume")
        deadlines = self.deadlines
        round_seconds = deadlines.generation_seconds + self.verification_stage_seconds
        # Exact arithmetic: ``float * int`` raises OverflowError for an int beyond the float range.
        if round_seconds > Fraction(reseed.deadline_share) * deadlines.job_seconds:
            raise ValueError(
                "generation count_reseed deadline_share cannot fit one round of "
                "generation_seconds + verification_seconds (and second_look.timeout_seconds "
                "while it is on)"
            )
        return self

    @model_validator(mode="after")
    def reference_send_decode_fits_clients(self) -> Self:
        """An original the send plan decodes must also decode in the client and in acceptance.

        Acceptance decodes the ORIGINAL bytes of a sent reference up to the client's
        ``max_reference_pixels``; a plan bound above it would send an original between the two
        and fail the job after generation."""

        bound = self.reference_send.max_decode_pixels
        for generator_id, generator in self.generators.items():
            client = generator.client if isinstance(generator, GeneratorSettings) else None
            block = None if client is None else client.reference_generation
            if block is not None and block.enabled and bound > block.max_reference_pixels:
                raise ValueError(
                    "generation reference_send max_decode_pixels exceeds generator "
                    f"{generator_id!r} reference_generation.max_reference_pixels"
                )
        return self

    @model_validator(mode="after")
    def reference_send_fits_generators(self) -> Self:
        """The sent-reference cap must fit a FLUX.2 generator that receives references.

        ``reference_send.max_pixels`` has no family constant of its own: a FLUX.2 Klein generator
        targets the pinned pipeline's reference area (``FLUX_REFERENCE_MAX_PIXELS``, artifact-
        bound). Every client's own ``reference_generation.max_reference_pixels`` already bounds
        it, because the cap is at most ``max_decode_pixels`` and that is checked against the
        client (``reference_send_decode_fits_clients``). A generator that cannot receive
        references has nothing to bound."""

        cap = self.reference_send.max_pixels
        for generator_id, generator in self.generators.items():
            client = generator.client if isinstance(generator, GeneratorSettings) else None
            block = None if client is None else client.reference_generation
            if client is None or block is None or not block.enabled:
                continue
            is_flux = isinstance(client.request, FluxGenerationSettings)
            if is_flux and cap > FLUX_REFERENCE_MAX_PIXELS:
                raise ValueError(
                    "generation reference_send max_pixels exceeds the FLUX.2 reference area "
                    f"({FLUX_REFERENCE_MAX_PIXELS}) of generator {generator_id!r}"
                )
        return self

    @model_validator(mode="after")
    def output_size_fits_generators(self) -> Self:
        """The budget must fit every enabled generator, or a job would be refused at run time."""

        budget = self.output_size.pixel_budget
        for generator_id, generator in self.generators.items():
            if not generator.enabled:
                continue
            if isinstance(generator, GeneratorSettings):
                client = generator.client
                if client is None:
                    continue
                request = client.request
                limit = request.max_pixels
                batch = generator.batch
                if batch is not None and batch.status == "measured":
                    measured_width, measured_height = (int(v) for v in request.size.split("x"))
                    limit = min(limit, measured_width * measured_height)
                if budget > limit:
                    raise ValueError(
                        f"generation output_size pixel_budget exceeds generator {generator_id!r} "
                        "request.max_pixels or its measured request.size"
                    )
                if budget < request.min_side**2:
                    raise ValueError(
                        f"generation output_size pixel_budget is below generator {generator_id!r} "
                        "request.min_side squared"
                    )
            elif (
                isinstance(generator, GeminiGeneratorSettings)
                and not generator.allowed_aspect_ratios
            ):
                # An OpenAI entry always lists its ratios in ``output_geometry``.
                raise ValueError(
                    f"generation output_size needs generator {generator_id!r} allowed_aspect_ratios"
                )
        return self

    @model_validator(mode="after")
    def validate_correction_output_location(self) -> Self:
        if self.correction is not None and self.correction.mode == "after_generation":
            generation_correction_output_root(self.store.artifact_root)
        return self

    @property
    def verification_stage_seconds(self) -> float:
        """The wall of one verification stage (decision 945): the verification deadline plus the
        second look's timeout while it is on, since the second look runs inside that stage."""

        second = self.retrieval.reference_verification.second_look
        extra = second.timeout_seconds if second.mode == "on" else 0
        return self.deadlines.verification_seconds + extra

    @model_validator(mode="after")
    def reference_verification_fits_in_job(self) -> Self:
        verification = self.retrieval.reference_verification
        if verification.mode == "off":
            return self
        deadlines = self.deadlines
        stages = (
            deadlines.planning_seconds
            + deadlines.retrieval_seconds
            + verification.timeout_seconds
            + deadlines.enhancement_seconds
            + deadlines.generation_seconds
            + deadlines.verification_seconds
            + (
                verification.second_look.timeout_seconds
                if verification.second_look.mode == "on"
                else 0
            )
        )
        if stages > deadlines.job_seconds:
            raise ValueError(
                "generation stage deadlines with reference_verification.timeout_seconds "
                "(and second_look.timeout_seconds while it is on) "
                "cannot exceed generation_pipeline job_seconds"
            )
        return self

    @model_validator(mode="after")
    def untrusted_judge_fits_retrieval_stage(self) -> Self:
        """Decision 531: the negation judge runs inside the retrieval stage, so its call limit
        must fit that stage's deadline (it adds no stage of its own to the job)."""

        untrusted = self.retrieval.untrusted_ledger
        if untrusted.mode == "on" and untrusted.negation_judge.timeout_seconds >= (
            self.deadlines.retrieval_seconds
        ):
            raise ValueError(
                "generation untrusted_ledger.negation_judge.timeout_seconds must stay below "
                "deadlines.retrieval_seconds"
            )
        return self

    @model_validator(mode="after")
    def concept_selection_fits_in_job(self) -> Self:
        """R3-ROUTE-A-W2: the route-A stage runs before retrieval and counts against the job."""

        selection = self.retrieval.concept_selection
        if selection is None:
            return self
        deadlines = self.deadlines
        verification = self.retrieval.reference_verification
        stages = (
            deadlines.planning_seconds
            + selection.stage_seconds
            + deadlines.retrieval_seconds
            + (0 if verification.mode == "off" else verification.timeout_seconds)
            + (
                verification.second_look.timeout_seconds
                if verification.second_look.mode == "on"
                else 0
            )
            + deadlines.enhancement_seconds
            + deadlines.generation_seconds
            + deadlines.verification_seconds
        )
        if stages > deadlines.job_seconds:
            raise ValueError(
                "generation stage deadlines with concept_selection.stage_seconds cannot exceed "
                "generation_pipeline job_seconds"
            )
        return self


class ScalingSettings(FrozenConfigModel):
    """How many processes may serve this profile (decision 371, S4).

    A deployment orchestrator reads ``max_replicas``; the profile refuses a value above one
    when the process keeps a local store (:meth:`RuntimeSettings.replication`).

    ``drain_deadline_seconds`` (S2) bounds how long a stopping listener lets admitted work
    finish before it cancels, closes and proves the release. ``load_runtime_settings`` requires
    it in every YAML profile; ``None`` exists only in memory (test factories) and such a
    profile cannot serve (:meth:`SignalContext.from_runtime` refuses it). It must cover the
    longest request or job-step timeout the profile serves (:meth:`RuntimeSettings.drain_floor`)
    and has no upper bound (decision 315); it must stay below the orchestrator's stop timeout,
    which no profile can see.

    ``workload_class``, ``min_replicas`` and ``idle_period_seconds`` (S6, decisions 371, 418) are
    the scale-to-zero choice, and every one is the user's: ``latency_gated`` keeps at least one
    process running because a request must not wait for a process start; ``batch`` may set
    ``min_replicas: 0``, which needs a positive ``idle_period_seconds`` (a zero period would stop
    the process between two requests). ``min_replicas`` counts running service processes (the
    listener fronts), never resident model weights: weights still load on demand and unload when
    the owned queue drains, so a model-level cold start can follow every idle period, and a warm
    model needs its own user-approved warm-pool profile. For an attached VLM the backend server is
    resident and external; ``min_replicas`` counts the gateway process only.
    ``idle_period_seconds`` is unmeasured and has no effect while ``min_replicas == max_replicas``.
    ``load_runtime_settings`` requires all three in every YAML profile; ``None`` exists only in
    memory (test factories), all three together. No value has a ceiling (decision 315).
    """

    max_replicas: StrictInt = Field(ge=1)
    drain_deadline_seconds: StrictInt | None = Field(default=None, ge=0)
    workload_class: Literal["latency_gated", "batch"] | None = None
    min_replicas: StrictInt | None = Field(default=None, ge=0)
    idle_period_seconds: StrictInt | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def validate_scale_to_zero_choice(self) -> Self:
        declared = (self.workload_class, self.min_replicas, self.idle_period_seconds)
        if all(value is None for value in declared):
            return self
        keys = "scaling.workload_class, scaling.min_replicas and scaling.idle_period_seconds"
        if any(value is None for value in declared):
            raise ValueError(f"{keys} must be declared together")
        assert self.min_replicas is not None and self.idle_period_seconds is not None
        if self.workload_class == "latency_gated" and self.min_replicas < 1:
            raise ValueError(
                f"a latency_gated profile needs scaling.min_replicas >= 1 ({keys}); "
                "scale-to-zero is a batch choice"
            )
        if self.min_replicas > self.max_replicas:
            raise ValueError("scaling.min_replicas cannot exceed scaling.max_replicas")
        if self.min_replicas == 0 and self.idle_period_seconds < 1:
            raise ValueError("scaling.min_replicas 0 needs scaling.idle_period_seconds >= 1")
        return self


class SignalsSettings(FrozenConfigModel):
    """What this process tells an orchestrator or load balancer (``service-signals/1``, S1).

    ``retry_after_seconds`` is the ``Retry-After`` advice on a busy or not-ready refusal and
    the matching field of the capacity block; it has no source ceiling (decision 315).
    ``metrics_enabled`` serves the keyed ``GET /metrics``. ``ready_public`` makes ``GET /ready``
    a public, body-less ``{"ready"}`` for a load balancer that cannot send the service key
    (decision 373); only a standalone service profile may set it.
    """

    retry_after_seconds: StrictInt = Field(ge=0)
    metrics_enabled: StrictBool
    ready_public: StrictBool


class ConceptRetrievalClientSettings(FrozenConfigModel):
    """Explicit client settings for the model-quote concept retrieval API.

    Requests carry already-read model quotes; this client never precedes merged intent reading.
    The route uses a scoped service key (a direct ``.secrets`` child). ``retrieval_seconds`` is
    the whole deadline of one retrieval call, including the connection; a call that fails,
    times out or returns anything the contract refuses yields no concepts. That result grants
    no reference authority and never triggers a model or provider fallback.
    """

    base_url: str = Field(min_length=1, max_length=2_048)
    allow_remote_endpoint: StrictBool
    api_key_file: str = Field(min_length=1, max_length=4_096)
    tls_ca_bundle_file: str | None
    connect_timeout_seconds: StrictFloat = Field(gt=0.0, allow_inf_nan=False)
    retrieval_seconds: StrictFloat = Field(gt=0.0, allow_inf_nan=False)
    max_response_bytes: StrictInt = Field(ge=1_024)

    @model_validator(mode="before")
    @classmethod
    def require_explicit_profile(cls, value: object) -> object:
        if not isinstance(value, Mapping):
            return value
        if set(cls.model_fields) - set(value):
            raise ValueError("concept retrieval client must declare every setting explicitly")
        return value

    @field_validator("api_key_file")
    @classmethod
    def require_secret_child(cls, value: str) -> str:
        _require_direct_secret_child(value, "concept retrieval client API key file")
        return value

    @model_validator(mode="after")
    def validate_client(self) -> Self:
        label = "concept retrieval client"
        normalized = validate_knowledge_client_url(
            self.base_url, allow_remote_endpoint=self.allow_remote_endpoint
        )
        if normalized != self.base_url:
            raise ValueError(f"{label} base_url must be in canonical form")
        validate_ca_bundle_setting(self.tls_ca_bundle_file, base_url=self.base_url, label=label)
        if self.connect_timeout_seconds > self.retrieval_seconds:
            raise ValueError(f"{label} connect timeout exceeds the retrieval deadline")
        return self


class MergedVlmSettings(FrozenConfigModel):
    """The configured merged intent call, before reference retrieval (decisions 628-631).

    One call returns intent, the edit plan, the rewritten prompt and judgements for any
    explicitly supplied catalogue (``merged_vlm_contract``). ``off`` keeps the separate planner,
    enhancer and negation judge. ``local_attempts`` bounded local calls run first, except under
    the primary Haiku arm of decision 412 (``claude.escalation.roles.merged_vlm_primary``), which
    makes no local call: there ``local_attempts`` and ``local_timeout_seconds`` are null (set,
    they would be ignored) and ``RuntimeSettings.validate_merged_vlm`` requires exactly that.
    Every deadline and limit is a profile value, never a source constant. ``candidate_check`` says
    whether a rewrite that the structured ledger cannot cover costs further VLM calls: for
    generation one ledger-extraction call (the enhancer), for the edit rewrite the candidate-ledger
    extraction plus the per-requirement equivalence judgement (``merged_vlm_equivalence``), both
    capped together by ``edit_check_timeout_seconds`` (the check starts only when that cap plus
    the planner cleanup reserve fits in what is left of the gate's planning deadline, else the
    rewrite is withdrawn and the plan's own text stands). The stage deadline is derived
    from ``local_attempts``, ``local_timeout_seconds`` and ``escalation_timeout_seconds``
    (:meth:`stage_seconds`) and the cross-field rules of ``RuntimeSettings.validate_merged_vlm``.
    The retired pre-intent ``concepts`` client block is refused, including an explicit null.
    """

    mode: Literal["off", "on"]
    # Artifact-bound, like the planner's: the ledger's attempt-kind vocabulary (normal, repair,
    # re-evaluation, fallback; unique per provider and kind, ``requirement_ledger.py:458``)
    # leaves one normal and one re-evaluation attempt for a local call, so a third could not be
    # recorded without mislabelling evidence. The stage labels every attempt after the first
    # ``reevaluation`` (``merged_vlm_service.py``).
    local_attempts: StrictInt | None = Field(ge=1, le=PLANNER_LOCAL_MAX_ATTEMPTS)
    local_timeout_seconds: StrictFloat | None = Field(gt=0.0, allow_inf_nan=False)
    escalation_timeout_seconds: StrictFloat = Field(gt=0.0, allow_inf_nan=False)
    max_concepts_per_call: StrictInt = Field(ge=1)
    description_max_characters: StrictInt = Field(ge=1)
    max_reason_characters: StrictInt = Field(ge=1)
    # R-261: the shortest span (UTF-8 bytes of the folded letters) of a shown concept description
    # that a generation prompt may not repeat (``merged_reference_leak``).
    reference_leak_min_span_bytes: StrictInt = Field(ge=1)
    candidate_check: Literal["structured_only", "structured_then_vlm"]
    # R3-MERGED-VLM M3c: the cap on the whole edit rewrite check (candidate-ledger extraction and
    # equivalence judgement, one deadline for both calls). Read only under ``structured_then_vlm``;
    # a timeout refuses the rewrite and costs nothing else. Unmeasured until the GPU round.
    edit_check_timeout_seconds: StrictFloat = Field(gt=0.0, allow_inf_nan=False)
    # The byte cap of the redacted reply excerpt the equivalence check keeps with the closed code
    # of a refused reply (decisions 449, 452; 0: code only). Required even while the check is off.
    reply_excerpt_bytes: StrictInt = Field(ge=0)

    @model_validator(mode="before")
    @classmethod
    def require_explicit_profile(cls, value: object) -> object:
        if not isinstance(value, Mapping):
            return value
        if "concepts" in value:
            raise ValueError(
                "merged_vlm.concepts is retired: model intent must precede reference retrieval"
            )
        if set(cls.model_fields) - set(value):
            raise ValueError("merged_vlm must declare every setting explicitly")
        if type(value["mode"]) is not str:
            raise ValueError(
                "merged_vlm.mode must be a string (quote off in YAML; an unquoted off is the "
                "boolean false)"
            )
        return value

    @model_validator(mode="after")
    def validate_local_budget(self) -> Self:
        if (self.local_attempts is None) != (self.local_timeout_seconds is None):
            raise ValueError(
                "merged_vlm.local_attempts and local_timeout_seconds are both set or both null"
            )
        return self

    @property
    def local_calls(self) -> bool:
        """Whether the merged call has local attempts (false only under the primary arm)."""

        return self.local_attempts is not None

    def stage_seconds(self, cleanup_timeout_seconds: float) -> float:
        """The derived stage budget: every local attempt, the escalation share, the cleanup reserve.

        No profile key of its own; the one place the sum is defined, so the profile validator and
        the service never disagree.
        """

        local = (
            0.0
            if self.local_attempts is None or self.local_timeout_seconds is None
            else self.local_attempts * self.local_timeout_seconds
        )
        return local + self.escalation_timeout_seconds + cleanup_timeout_seconds

    def edit_stage_seconds(self, cleanup_timeout_seconds: float) -> float:
        """The edit planning budget: the merged stage plus the rewrite check when it is enabled.

        The check's cap is a work budget; like the merged call it carries its own cleanup reserve.
        """

        stage = self.stage_seconds(cleanup_timeout_seconds)
        if self.candidate_check == "structured_then_vlm":
            return stage + self.edit_check_timeout_seconds + cleanup_timeout_seconds
        return stage


_GEMINI_EDIT_REWRITE_CHECK_CALLS = 2  # Protocol-bound: extraction and equivalence.


def _planner_identity(settings: Any) -> tuple[str, str] | None:
    """The ``(provider, model)`` the bound planner backend writes into a ledger, else ``None``.

    The merged path's author is its merged backend. Other profiles use their planner backend.
    The compatibility fields identify the same family/model when a legacy test or profile
    is being validated before the bindings are checked.
    """

    planner = settings.requirement_planner
    if planner is None:
        return None
    backend = bound_backend(settings, planner_writer_role(settings))
    if backend is not None:
        return backend.provider, backend.model_id
    provider = planner.planner_provider_id
    if provider == PROVIDER_LOCAL and settings.vlm is not None:
        try:
            return (PROVIDER_LOCAL, settings.vlm.descriptor("planner").model_id)
        except ValueError:
            return None
    if provider == PROVIDER_CLAUDE and settings.claude is not None:
        return (PROVIDER_CLAUDE, settings.claude.model_id)
    if provider == PROVIDER_GEMINI and planner.gemini_planner is not None:
        return (PROVIDER_GEMINI, planner.gemini_planner.model)
    return None


class GlossarySettings(FrozenConfigModel):
    """Optional admin-configured UTF-8 CSV glossary (decision 980)."""

    path: StrictStr = Field(min_length=1)
    source_column: StrictStr | None
    target_column: StrictStr | None
    # Protocol-bound rendering modes implemented by ``CompiledGlossary.render``.
    render_mode: Literal["replace", "annotate"]
    split_parenthetical_aliases: StrictBool
    diacritic_fold_min_words: StrictInt = Field(ge=1)
    apply_to_concept_selection: StrictBool

    @model_validator(mode="before")
    @classmethod
    def require_explicit_profile(cls, value: object) -> object:
        if isinstance(value, Mapping) and set(cls.model_fields) - set(value):
            raise ValueError("glossary must declare every setting explicitly")
        return value

    @field_validator("path")
    @classmethod
    def validate_path_not_blank(cls, value: str) -> str:
        if not value.strip() or value != value.strip():
            raise ValueError("glossary.path must be non-empty without surrounding whitespace")
        return value

    @model_validator(mode="after")
    def validate_columns(self) -> Self:
        if (self.source_column is None) != (self.target_column is None):
            raise ValueError(
                "glossary.source_column and target_column must both be null or both be strings"
            )
        if self.source_column is not None and self.target_column is not None:
            if (
                not self.source_column.strip()
                or self.source_column != self.source_column.strip()
                or not self.target_column.strip()
                or self.target_column != self.target_column.strip()
            ):
                raise ValueError(
                    "glossary.source_column and target_column must be non-empty without "
                    "surrounding whitespace"
                )
            if self.source_column == self.target_column:
                raise ValueError("glossary.source_column and target_column must differ")
        return self


class RuntimeSettings(FrozenConfigModel):
    schema_version: Literal["0.5"] = "0.5"
    profile: str = Field(min_length=1)
    # R2 WP12-A1: null for a full single-host profile, or one standalone service kind.
    # ``load_runtime_settings`` requires every YAML profile to declare it.
    service_profile: ServiceProfileKind | None
    loopback_test_security: LoopbackTestSecuritySettings | None = None
    paths: PathSettings
    # Null when the profile acquires no model artifact (bootstrap commands refuse it).
    model_setup: ModelSetupSettings | None = None
    qualification: QualificationCriteria | None = None
    vision: VisionSettings | None = None
    vlm: VlmSelectionSettings | None = Field(default=None, exclude_if=lambda value: value is None)
    # Decision 1011: named VLM/LLM backends and one backend per role. Both are omitted while
    # absent (the legacy shape keeps every profile digest) and are declared together.
    vlm_backends: dict[BackendName, VlmBackendDefinition] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    vlm_role_backends: VlmRoleBackendsSettings | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    verification: VerificationSettings
    named_edit_verification: NamedEditSettings | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    segmentation: SegmentationSettings | None = None
    editor: EditorSettings = EditorSettings()
    # R3 GEN-CONFIG: the generator registry, default generator and product ``n`` replace the
    # old root ``generation`` block (refused with a migration message). Absent means no
    # generation pipeline; omitted from dumps while absent so undeclared profile hashes
    # stay put.
    generation_pipeline: GenerationPipelineSettings | None = Field(
        default=None, exclude_if=lambda v: v is None
    )
    requirement_planner: RequirementPlannerSettings | None = None
    # R3-MERGED-VLM: the merged VLM step; a full or correction profile declares it (null or an
    # explicit block). Omitted from dumps while absent so undeclared profile hashes stay put.
    merged_vlm: MergedVlmSettings | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    claude: ClaudeSettings | None = Field(default=None, exclude_if=lambda value: value is None)
    # Required whenever the profile declares any Gemini model (editor, planner,
    # diagnostic or generator); absent otherwise, so the dump of such profiles is unchanged.
    gemini: GeminiSettings | None = Field(default=None, exclude_if=lambda value: value is None)
    # R3-VLMN-R3 (decisions 456, 475): the metered Gemini VLM provider. Absent means off (no
    # committed profile declares it) and the field is omitted from dumps while absent, so every
    # profile hash stays put.
    gemini_vlm: GeminiVlmSettings | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    openai_vlm: OpenAIVlmSettings | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    openai_image: OpenAIImageSettings | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    # C2: absent means disabled, so an added object routes to review with
    # ``placement_not_configured``. Omitted from dumps while absent, which keeps the
    # settings hash of every profile that does not declare it unchanged.
    placement_planning: PlacementPlanningSettings | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    # R3: absent means attested placement is off (every F4 attestation is refused), and
    # the field is omitted from dumps while absent so undeclared profile hashes stay put.
    placement_semantic_guard: PlacementSemanticGuardSettings | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    knowledge: KnowledgeSettings | None = None
    dino: DinoSettings | None = Field(default=None, exclude_if=lambda value: value is None)
    # R-255: the standalone embedding service section (R3-SERVICE-RESOURCES B1); omitted from
    # dumps while absent so undeclared profile hashes stay put.
    embedding: EmbeddingServiceSettings | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    ocr: OcrSettings | None = Field(default=None, exclude_if=lambda value: value is None)
    # R3-FEATURES E2 (decisions 346-348): the OCR readers of the text check. Absent means text
    # checking is not configured; omitted from dumps while absent so undeclared profile hashes
    # stay put.
    text_verification: TextVerificationSettings | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    policy: PolicySettings = PolicySettings(
        allow_cloud=False,
        allow_pose_change=False,
        allow_layout_change=False,
        placement_approval="review_required",
        require_same_size=True,
        reference_asset_paste=False,
        generated_region_reinsert=False,
        preservation_mode="semantic",
        allow_global_edit=False,
        allow_partial_result=False,
        change_kind_ceiling=(),
    )
    # R-255: a full or correction profile declares it (``restrict_standalone_sections``); a
    # standalone service profile forbids the section and carries the inert placeholder.
    execution: ExecutionSettings = Field(default_factory=_standalone_execution_placeholder)
    correction: CorrectionSettings | None = None
    # R-256 (R3-COUNT-ROUTES): the count verifier route of generation and correction; every
    # profile with either declares it (no hidden default).
    count_verification: CountVerificationSettings | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    # R2 WP9: evaluation-only Gemini diagnostic arm. ``load_runtime_settings``
    # requires every YAML profile to declare it (null or an explicit block).
    vlm_diagnostic: VlmDiagnosticSettings | None = None
    # Decision 980: optional admin-configured CSV glossary; omitted from runtime identity
    # payloads while null so existing runtime identity digests remain unchanged.
    glossary: GlossarySettings | None = None
    # S4 (decision 371): required key with no source default (G9b, decision 315); every tracked
    # profile declares it.
    scaling: ScalingSettings
    # S1 (decision 371/373): required key with no source default (G9b); every tracked profile
    # declares it.
    signals: SignalsSettings

    @model_validator(mode="before")
    @classmethod
    def require_served_correction_policy(cls, value: object) -> object:
        # Standalone roles forbid correction work; their inert object is never a policy choice.
        if (
            isinstance(value, Mapping)
            and value.get("service_profile") in {None, "correction"}
            and "policy" not in value
        ):
            raise ValueError("policy is required explicitly for a correction-capable profile")
        return value

    @model_validator(mode="after")
    def validate_public_readiness_scope(self) -> RuntimeSettings:
        # A full single-host profile hosts several roles behind one key; only a standalone
        # service profile (one listener, written for its balancer) may open `/ready`.
        if self.signals.ready_public and self.service_profile is None:
            raise ValueError(
                "signals.ready_public is accepted only in a standalone service profile"
            )
        return self

    @model_validator(mode="before")
    @classmethod
    def refuse_legacy_generation_block(cls, value: object) -> object:
        if isinstance(value, Mapping) and "generation" in value:
            raise ValueError(LEGACY_GENERATION_MESSAGE)
        return value

    @model_validator(mode="before")
    @classmethod
    def resolve_pinned_run_overlays(cls, value: object) -> object:
        """Decision 456: the byte-frozen 412/429/439 overlays still write ``claude-api``.

        That one spelling, on the verifier and route-A provider fields, resolves to ``claude``
        only inside a pinned arm window; everywhere else the field validators refuse a retired
        id with ``vlm_provider_legacy_id`` (see ``vlm_provider_ids.resolve_pinned_window_ids``).
        """

        return resolve_pinned_window_ids(value) if isinstance(value, Mapping) else value

    @model_validator(mode="before")
    @classmethod
    def compile_vlm_role_backends(cls, value: object) -> object:
        """Decision 1011: fill the legacy role leaves a backend binding determines (T2)."""

        return compile_role_leaves(value) if isinstance(value, Mapping) else value

    def replication(self) -> Replication:
        """The local stores this profile's process keeps; replicable only without any.

        Declared from the components the profile's process owns, erring towards a store:
        correction and generation keep their job and idempotency tables, the knowledge
        service its store, and the correction process the project-local Claude and Gemini
        budget ledgers of its routes. A full profile (``service_profile: null``) can serve
        every kind, so it carries every store it configures. Other kinds only read these
        blocks as clients.
        """

        stores: list[StoreInterface] = []
        full = self.service_profile is None
        correction = full or self.service_profile == "correction"
        if correction or self.generation_pipeline is not None:
            stores += ["JobStore", "IdempotencyStore"]
        if self.service_profile == "knowledge" or (
            full and self.knowledge is not None and self.knowledge.enabled
        ):
            stores.append("KnowledgeStore")
        if correction and (
            (self.claude is not None and self.claude.enabled)
            or self.editor.gemini is not None
            or self.requirement_planner is not None
            or self.enabled_gemini_generators()
        ):
            stores.append("BudgetLedger")
        return Replication(replicable=not stores, local_stores=tuple(stores))

    @model_validator(mode="after")
    def validate_replicas_against_local_stores(self) -> RuntimeSettings:
        check_replicas(self.replication(), self.scaling.max_replicas)
        return self

    def drain_floor(self) -> tuple[str, float] | None:
        """The longest request or job-step timeout of a listener this profile serves.

        A drain shorter than it would cancel work that is still running inside its own
        deadline (S2, PM decision on Q3). Only served sections count: a managed-local VLM
        gateway, SAM 3 or editor, the standalone embedding, DINO and OCR services, an enabled
        knowledge API and the correction service (its request and per-step timeouts; the whole
        job deadline is not a step: a job still running at the drain deadline is cancelled in
        process and settled fail-closed, never ``passed``). SAM 3 and the editors serve the
        caller's end-to-end budget (``end_to_end_deadline_seconds``: a cold worker start plus
        inference), so that, not the inference deadline alone, is their floor; the VLM gateway's
        ``request_timeout_seconds`` already covers replica startup plus inference. Client-only
        sections (external endpoints) are timed by their callers, not by this drain.
        """

        candidates: list[tuple[str, float]] = []
        vision = self.vision
        if vision is not None and vision.deployment_mode != "external" and vision.service:
            candidates.append(
                ("vision.service.request_timeout_seconds", vision.service.request_timeout_seconds)
            )
        segmentation = self.segmentation
        if segmentation is not None and segmentation.deployment_mode == "managed_local":
            candidates.append(
                (
                    "segmentation.end_to_end_deadline_seconds",
                    segmentation.end_to_end_deadline_seconds,
                )
            )
        editors = {"editor.local": self.editor.local} | {
            f"editor.local_services.{name}": local
            for name, local in self.editor.local_services.items()
        }
        for key, local in editors.items():
            if local is not None and local.deployment_mode == "managed_local" and local.service:
                candidates.append(
                    (f"{key}.end_to_end_deadline_seconds", local.end_to_end_deadline_seconds)
                )
        embedding = self.embedding
        if embedding is not None and embedding.api.request_timeout_seconds is not None:
            candidates.append(
                ("embedding.api.request_timeout_seconds", embedding.api.request_timeout_seconds)
            )
        if self.dino is not None:
            candidates.append(("dino.request_timeout_seconds", self.dino.request_timeout_seconds))
        if self.ocr is not None:
            candidates.append(("ocr.request_timeout_seconds", self.ocr.request_timeout_seconds))
        knowledge = self.knowledge
        if knowledge is not None and knowledge.enabled:
            candidates.append(
                ("knowledge.api.request_timeout_seconds", knowledge.api.request_timeout_seconds)
            )
        if self.correction is not None:
            service = self.correction.service
            for name in (
                "request_timeout_seconds",
                "planning_timeout_seconds",
                "reference_timeout_seconds",
                "support_timeout_seconds",
                "candidate_timeout_seconds",
            ):
                candidates.append((f"correction.service.{name}", getattr(service, name)))
        if not candidates:
            return None
        # The first key wins a tie, so the refusal names a stable key.
        return max(candidates, key=lambda item: item[1])

    @model_validator(mode="after")
    def validate_drain_deadline_covers_served_timeouts(self) -> RuntimeSettings:
        deadline = self.scaling.drain_deadline_seconds
        floor = self.drain_floor()
        if deadline is not None and floor is not None and deadline < floor[1]:
            key, seconds = floor
            raise ValueError(
                f"scaling.drain_deadline_seconds ({deadline}) is shorter than {key} "
                f"({seconds:g}); a drain would cancel work inside its own deadline"
            )
        return self

    def enabled_generation_clients(self) -> list[GenerationClientSettings]:
        """Every registered generator that is enabled, in registry order."""

        pipeline = self.generation_pipeline
        if pipeline is None:
            return []
        return [
            generator.client
            for generator in pipeline.generators.values()
            if isinstance(generator, GeneratorSettings)
            and generator.client is not None
            and generator.enabled
        ]

    def enabled_gemini_generators(self) -> dict[str, GeminiGeneratorSettings]:
        """Every enabled cloud Gemini generator by registry id, in registry order."""

        pipeline = self.generation_pipeline
        if pipeline is None:
            return {}
        return {
            name: generator
            for name, generator in pipeline.generators.items()
            if isinstance(generator, GeminiGeneratorSettings) and generator.enabled
        }

    @model_validator(mode="after")
    def validate_generation_prompt_within_correction_budget(self) -> RuntimeSettings:
        """A prompt generation admits must also pass the correction request it is handed to."""

        pipeline = self.generation_pipeline
        if pipeline is None or pipeline.correction is None or self.correction is None:
            return self
        if pipeline.admission.max_prompt_characters > self.correction.service.max_prompt_characters:
            raise ValueError(
                "generation admission max_prompt_characters exceeds the correction "
                "service max_prompt_characters"
            )
        return self

    @model_validator(mode="after")
    def validate_generation_permissions_within_deployment(self) -> RuntimeSettings:
        """The handoff may never ask for more than the deployment policy permits (G1)."""

        pipeline = self.generation_pipeline
        correction = None if pipeline is None else pipeline.correction
        if correction is None:
            return self
        permissions = correction.permissions
        for name, wanted, allowed in (
            ("pose_change", permissions.pose_change, self.policy.allow_pose_change),
            ("layout_change", permissions.layout_change, self.policy.allow_layout_change),
            ("global_edit", permissions.global_edit, self.policy.allow_global_edit),
            ("partial_result", permissions.partial_result, self.policy.allow_partial_result),
        ):
            if wanted and not allowed:
                raise ValueError(
                    f"generation_pipeline.correction.permissions.{name} exceeds policy.allow_{name}"
                )
        if not grant_pairs(permissions.change_kind_ceiling) <= grant_pairs(
            self.policy.change_kind_ceiling
        ):
            raise ValueError(
                "generation_pipeline.correction.permissions.change_kind_ceiling "
                "exceeds policy.change_kind_ceiling"
            )
        return self

    @model_validator(mode="after")
    def validate_generation_dispatch_can_act(self) -> RuntimeSettings:
        """Decision 1052: a generation-leg dispatch that could never run is refused at load."""

        if (
            self.correction is None
            or not self.correction.planning_dispatch.unplanned_from_generation
        ):
            return self
        pipeline = self.generation_pipeline
        if (
            pipeline is None
            or pipeline.correction is None
            or pipeline.correction.mode != "after_generation"
        ):
            raise ValueError(
                "correction.planning_dispatch.unplanned_from_generation requires "
                "generation_pipeline.correction.mode after_generation"
            )
        # The generation API carries no mask, so its only scope is the whole image.
        if not self.policy.allow_global_edit:
            raise ValueError(
                "correction.planning_dispatch.unplanned_from_generation requires "
                "policy.allow_global_edit"
            )
        # Without a usable planner reply nothing reads the likeness intent, so such a job stops.
        if (
            self.correction.planning_dispatch.after_unusable_planner_reply
            and pipeline.likeness.block_named_persons
        ):
            raise ValueError(
                "correction.planning_dispatch.after_unusable_planner_reply requires "
                "generation_pipeline.likeness.block_named_persons false"
            )
        return self

    @model_validator(mode="after")
    def validate_direct_editor_text_can_act(self) -> RuntimeSettings:
        """Decision 1064: a direct form that no ordered route could send is refused at load."""

        if self.correction is None or self.correction.editor_text.form != "direct":
            return self
        if not any(
            self.route_has_direct_editor_text(route_id)
            for route_id in self.correction.candidate_policy.route_chain
        ):
            raise ValueError(
                "correction.editor_text.form direct needs a Gemini route, or an Images Edit "
                "route whose prompt_projection has a direct form, in correction.candidate_policy"
            )
        return self

    @model_validator(mode="after")
    def validate_partial_result_needs_automatic_review(self) -> RuntimeSettings:
        """A partial result is labelled in the automatic disposition record (decision 321(3))."""

        if self.policy.allow_partial_result and (
            self.correction is None or self.correction.review.mode != "automatic"
        ):
            raise ValueError(
                "policy.allow_partial_result requires correction.review.mode automatic"
            )
        return self

    @model_validator(mode="after")
    def validate_generation_correction_boundary(self) -> RuntimeSettings:
        """Generate-then-correct submits to this host's correction service, so it needs the
        correction block."""

        pipeline = self.generation_pipeline
        correction = None if pipeline is None else pipeline.correction
        if correction is None or correction.mode == "off":
            return self
        if self.correction is None:
            raise ValueError("generation_pipeline.correction after_generation needs correction")
        return self

    @model_validator(mode="after")
    def validate_gemini_generator_boundary(self) -> RuntimeSettings:
        """An enabled Gemini generator is cloud work: it needs the cloud policy and its own
        durable call ledger, and a loopback test profile can never enable it."""

        enabled = self.enabled_gemini_generators()
        if not enabled:
            return self
        if not self.policy.allow_cloud:
            raise ValueError("an enabled Gemini generator requires policy.allow_cloud")
        if self.loopback_test_security is not None:
            raise ValueError("a Gemini generator excludes loopback test security")
        ledgers = [_normalized_project_path(item.call_ledger_path) for item in enabled.values()]
        if len(set(ledgers)) != len(ledgers):
            raise ValueError("each Gemini generator needs its own call ledger")
        others: list[str] = []
        if self.requirement_planner is not None:
            others.append(self.requirement_planner.gemini_call_ledger_path)
        if self.vlm_diagnostic is not None:
            others.append(self.vlm_diagnostic.call_ledger_path)
        if self.claude is not None:
            others.append(self.claude.ledger.path)
        if set(ledgers) & {_normalized_project_path(path) for path in others}:
            raise ValueError("a Gemini generator needs its own call ledger")
        return self

    @model_validator(mode="after")
    def validate_gemini_model_identities(self) -> RuntimeSettings:
        """Every Gemini model must be approved AND reviewed AND of the right kind (M1)."""

        uses: list[tuple[str, str, GeminiModelKind]] = []
        gemini_editor = self.editor.gemini
        if gemini_editor is not None:
            uses.append(("editor.gemini.model", gemini_editor.model, GeminiModelKind.IMAGE))
        if self.requirement_planner is not None and self.requirement_planner.gemini_planner:
            uses.append(
                (
                    "requirement_planner.gemini_planner.model",
                    self.requirement_planner.gemini_planner.model,
                    GeminiModelKind.TEXT,
                )
            )
        if self.vlm_diagnostic is not None:
            uses.append(("vlm_diagnostic.model", self.vlm_diagnostic.model, GeminiModelKind.TEXT))
        if self.generation_pipeline is not None:
            for name, generator in self.generation_pipeline.generators.items():
                if isinstance(generator, GeminiGeneratorSettings):
                    uses.append(
                        (
                            f"generation_pipeline.generators.{name}.model",
                            generator.model,
                            GeminiModelKind.IMAGE,
                        )
                    )
        if not uses:
            return self
        if self.gemini is None:
            raise ValueError("gemini.approved_models is required when a Gemini model is declared")
        for what, model_id, kind in uses:
            reviewed = require_reviewed_gemini_model(
                model_id, approved=self.gemini.approved_models, kind=kind, what=what
            )
            if gemini_editor is not None and what == "editor.gemini.model":
                require_output_resolution(reviewed, gemini_editor.output_resolution, what)
        return self

    @model_validator(mode="after")
    def validate_gemini_vlm_boundary(self) -> RuntimeSettings:
        """The Gemini VLM provider is cloud work: the model is approved, reviewed as a text model
        and priced, images fit the reviewed capacity, the cloud policy is on, and the ledger is its
        own (decisions 456, 475)."""

        block = self.gemini_vlm
        if block is None:
            return self
        if self.gemini is None:
            raise ValueError("gemini.approved_models is required when gemini_vlm is declared")
        reviewed = require_reviewed_gemini_model(
            block.model,
            approved=self.gemini.approved_models,
            kind=GeminiModelKind.TEXT,
            what="gemini_vlm.model",
        )
        images = block.images
        if images is not None and images.max_images_per_call > reviewed.max_input_images:
            raise ValueError(
                "gemini_vlm.images.max_images_per_call exceeds the reviewed image capacity of "
                "the model"
            )
        if not block.enabled:
            return self
        if not self.policy.allow_cloud:
            raise ValueError("an enabled gemini_vlm requires policy.allow_cloud")
        if self.loopback_test_security is not None:
            raise ValueError("gemini_vlm excludes loopback test security")
        own = _normalized_project_path(block.ledger.path)
        others: list[str] = [
            generator.call_ledger_path for generator in self.enabled_gemini_generators().values()
        ]
        if self.requirement_planner is not None:
            others.append(self.requirement_planner.gemini_call_ledger_path)
        if self.vlm_diagnostic is not None:
            others.append(self.vlm_diagnostic.call_ledger_path)
        if self.claude is not None:
            others.append(self.claude.ledger.path)
        if own in {_normalized_project_path(path) for path in others}:
            raise ValueError("gemini_vlm needs its own durable call ledger")
        self._validate_gemini_edit_stages(block)
        return self

    def _validate_gemini_edit_stages(self, block: GeminiVlmSettings) -> None:
        """Decision 526: the edit stages of an enabled ``gemini_vlm`` window are never inert.

        A listed stage grants its role in the window, so the profile must really use it: the
        planner stage is the merged step's one cloud route (no local call, no Claude route beside
        it) and the verifier stage is the profile's verifier. Both carry images, belong to a
        correction profile and exclude a generation pipeline (the Gemini stages register edit
        jobs only).
        """

        planner_stage = "edit_planner" in block.stages
        verifier_stage = "edit_verifier" in block.stages
        if verifier_stage != (self.verification.provider_id == PROVIDER_GEMINI):
            raise ValueError(
                "gemini_vlm.stages lists edit_verifier exactly when verification.provider_id "
                "is gemini (a granted role must be used, a used role must be granted)"
            )
        # Decision 555: the audit and count stages are edit-job stages too (images, a correction
        # profile, no generation pipeline); their ties to ``audit_provider_id`` and to the count
        # route are ``validate_audit_provider`` and ``_validate_gemini_count``.
        if not (
            planner_stage
            or verifier_stage
            or GEMINI_AUDIT_STAGE in block.stages
            or GEMINI_COUNT_STAGE in block.stages
        ):
            return
        pipeline = self.generation_pipeline
        if self.correction is None or (
            pipeline is not None
            and pipeline.enabled
            and self.generation_verification.provider_id == PROVIDER_GEMINI
        ):
            raise ValueError(
                "gemini_vlm edit stages need a correction profile and exclude an enabled "
                "generation_pipeline"
            )
        if block.images is None:
            raise ValueError("gemini_vlm edit stages carry images: send_images must be on")
        if not planner_stage:
            return
        merged = self.merged_vlm
        planner = self.requirement_planner
        claude = self.claude
        if merged is None or merged.mode != "on":
            raise ValueError("gemini_vlm stage edit_planner requires merged_vlm.mode on")
        if merged.local_attempts is not None or merged.local_timeout_seconds is not None:
            raise ValueError(
                "gemini_vlm stage edit_planner makes no local VLM call: merged_vlm.local_attempts "
                "and local_timeout_seconds must be null"
            )
        if merged.candidate_check == "structured_then_vlm":
            plan_and_check, total = self._gemini_edit_rewrite_demand(block)
            for field, cap, demand in (
                ("max_calls_per_job", block.max_calls_per_job, total),
                ("max_calls_per_day", block.max_calls_per_day, total),
                ("max_calls_per_key_per_day", block.max_calls_per_key_per_day, total),
                ("window.max_window_calls", block.window.max_window_calls, total),
                (
                    "stage_limits.edit_planner",
                    block.stage_limit(GEMINI_EDIT_PLANNER_STAGE),
                    plan_and_check,
                ),
            ):
                if not fits_within(demand, cap):
                    raise ValueError(
                        f"gemini_vlm.{field} cannot hold planning, the rewrite check and "
                        f"enabled audit and verifier calls: needs {demand}, allows {cap}"
                    )
        if claude is not None and claude.escalation.allows("merged_vlm_primary"):
            raise ValueError(
                "gemini_vlm stage edit_planner excludes the Claude merged_vlm routes "
                "(one cloud route answers the merged call)"
            )
        if planner is None or not planner.enabled or planner.planner_provider_id != PROVIDER_LOCAL:
            raise ValueError(
                "gemini_vlm stage edit_planner needs the enabled requirement planner bound to a "
                "local backend (the merged cloud step replaces the planner call)"
            )

    def _gemini_edit_audit_calls(self, block: GeminiVlmSettings) -> int:
        planner = self.requirement_planner
        if planner is None or GEMINI_AUDIT_STAGE not in block.stages:
            return 0
        return self._audit_scheduled_calls(planner)

    @staticmethod
    def _audit_call_minimum(planner: RequirementPlannerSettings) -> int:
        # Protocol-bound: observation-first reads then proposes edits. Full-plan takes one call.
        return 2 if planner.audit_protocol == "observation_first_v1" else 1

    def _audit_scheduled_calls(self, planner: RequirementPlannerSettings) -> int:
        """Budget one audit, including one eligible placement batch."""
        base = self._audit_call_minimum(planner)
        places_boxes = planner.audit_protocol == "observation_first_v1" and self.audit_places_boxes
        return base + int(places_boxes)

    @property
    def audit_places_boxes(self) -> bool:
        """Whether the audit asks where an added object goes, which is a call of its own.

        The rule by which ``requirement_runtime`` gives the audit its placement limits: planning
        is on, a semantic guard can attest a proposal, and the editor does not place the object.
        """

        placement = self.placement_planning
        editor_placed = self.correction is not None and self.correction.editor_placed_mode
        return (
            placement is not None
            and placement.enabled
            and self.placement_semantic_guard is not None
            and not editor_placed
        )

    def _openai_audit_calls(self, planner: RequirementPlannerSettings) -> int:
        """The calls one admitted OpenAI audit needs."""
        return self._audit_scheduled_calls(planner)

    def _gemini_edit_rewrite_demand(self, block: GeminiVlmSettings) -> tuple[int, int]:
        """Planner-stage and shared-window demand for one audited rewrite."""
        assert block.edit_planner is not None
        plan_and_check = 1 + block.edit_planner.repair_attempts + _GEMINI_EDIT_REWRITE_CHECK_CALLS
        audit = self._gemini_edit_audit_calls(block)
        verifier = int(GEMINI_EDIT_VERIFIER_STAGE in block.stages)
        return plan_and_check, plan_and_check + audit + verifier

    def gemini_edit_check_followups(self) -> dict[str, int | None]:
        """Per-job allowances for same-window work that a rewrite check must leave room for."""

        block = self.gemini_vlm
        assert block is not None
        followups: dict[str, int | None] = {}
        if GEMINI_EDIT_VERIFIER_STAGE in block.stages:
            followups[GEMINI_EDIT_VERIFIER_STAGE] = 1  # One visual verification per edit.
        count = self.count_verification
        if count is not None:
            sam = count.sam
            if sam is not None and sam.concept_provider_id == PROVIDER_GEMINI:
                followups[GEMINI_SAM_CONCEPT_STAGE] = sam.concept_max_calls_per_job
            if count.gemini is not None and GEMINI_COUNT_STAGE in block.stages:
                followups[GEMINI_COUNT_STAGE] = count.gemini.max_calls_per_job
        return followups

    def _validate_gemini_edit_manifest(
        self, block: GeminiVlmSettings, manifest: GeminiJobManifest
    ) -> None:
        merged = self.merged_vlm
        ceiling = block.window.max_window_calls
        if (
            block.edit_planner is None
            or merged is None
            or merged.candidate_check != "structured_then_vlm"
            or ceiling is None
        ):
            return

        followups = self.gemini_edit_check_followups()
        audit_calls = self._gemini_edit_audit_calls(block)
        if audit_calls:
            followups[GEMINI_AUDIT_STAGE] = audit_calls
        job_cap = block.max_calls_per_job
        # Stages outside the merged edit schedule may spend up to the shared job cap. The
        # manifest carries no request details that would justify assuming fewer of those calls.
        extra_modes = {
            mode
            for stage in block.stages
            if stage != GEMINI_EDIT_PLANNER_STAGE and stage not in followups
            for mode in GEMINI_VLM_STAGE_MODE_SETS[stage]
        }
        whole_job = ceiling if job_cap is None else job_cap
        plan_max = 1 + block.edit_planner.repair_attempts
        downstream = sum(whole_job if cap is None else cap for cap in followups.values())
        edit_calls = plan_max + downstream
        if self.verification.independence_scope == "trust_all" and verifier_may_attest(
            PROVIDER_GEMINI, self.verification.attesting_providers
        ):
            for attempt_count in range(1, plan_max + 1):
                # A successful first plan can fit the optional two-call check even when a
                # repaired plan has to leave that room for mandatory same-window work.
                checked = attempt_count + downstream + _GEMINI_EDIT_REWRITE_CHECK_CALLS
                if fits_within(checked, job_cap):
                    edit_calls = max(edit_calls, checked)
        if audit_calls:
            _, combined_demand = self._gemini_edit_rewrite_demand(block)
            edit_calls = max(edit_calls, combined_demand)
        if job_cap is not None:
            edit_calls = min(edit_calls, job_cap)
        demand = sum(
            whole_job if mode in extra_modes else edit_calls if mode == "edit" else 1
            for mode, _ in manifest.jobs
        )
        if demand > ceiling:
            raise ConfigurationError(
                f"gemini_vlm edit rewrite manifest needs {demand} calls, window allows {ceiling}"
            )

    @model_validator(mode="after")
    def validate_concept_selection(self) -> RuntimeSettings:
        """Bind Claude Route A to the profile's named grant or primary VLM arm."""

        pipeline = self.generation_pipeline
        selection = None if pipeline is None else pipeline.retrieval.concept_selection
        if selection is not None:
            self._require_selection_batch_role(selection, "concept_select")
        claude = self.claude
        named = None if claude is None else claude.escalation.named_primary_roles
        if (
            named is not None
            and named.grants(CLAUDE_CONCEPT_SELECT_ROLE)
            and (selection is None or selection.provider_id != CLAUDE_PROVIDER_ID)
        ):
            raise ValueError(
                "named concept_select_primary requires Claude generation concept_selection"
            )
        if selection is not None and selection.provider_id == PROVIDER_OPENAI:
            block = self.openai_vlm
            if block is None or not self.vlm_backends or self.vlm_role_backends is None:
                raise ValueError("OpenAI concept_select needs openai_vlm and named role bindings")
            if not self.policy.allow_cloud or self.loopback_test_security is not None:
                raise ValueError(
                    "openai_vlm requires policy.allow_cloud and excludes loopback test"
                )
            assert pipeline is not None
            standalone_catalogue = (
                block.planner is not None and pipeline.retrieval.catalogue_required
            )
            if not standalone_catalogue and (
                self.merged_vlm is None or self.merged_vlm.mode != "on"
            ):
                raise ValueError("OpenAI concept_select requires merged_vlm.mode on")
            if (
                selection.model_id != block.model
                or selection.window_key != block.window.authorizing_decision
            ):
                raise ValueError("OpenAI concept_select model or window mismatch")
            if (
                selection.max_calls_per_job is None
                or block.window.role_limits.get("concept_select") != selection.max_calls_per_job
            ):
                raise ValueError("OpenAI role limits must agree with the active selector")
            backend = self.vlm_backends.get(self.vlm_role_backends.concept_select or "")
            if backend is None or backend.capabilities.max_images != 0:
                raise ValueError("OpenAI selector needs an explicit text-only backend")
            check_selection_schema(selection)
            return self
        if selection is None:
            return self
        if selection.provider_id == PROVIDER_GEMINI:
            return self._validate_gemini_selection(selection)
        if selection.provider_id != CLAUDE_PROVIDER_ID:
            assert pipeline is not None
            return self._validate_vlm_role_selection(
                selection, require_merged=not pipeline.retrieval.catalogue_required
            )
        if (
            claude is None
            or not claude.enabled
            or not claude.escalation.allows(CLAUDE_CONCEPT_SELECT_ROLE)
        ):
            raise ValueError(
                "generation concept_selection needs claude.enabled and concept_select_primary "
                "granted by the primary Haiku VLM arm or named primary window"
            )
        if self.policy.allow_cloud is not True:
            raise ValueError("generation concept_selection requires policy.allow_cloud")
        assert pipeline is not None
        if (named is None or not pipeline.retrieval.catalogue_required) and (
            self.merged_vlm is None or self.merged_vlm.mode != "on"
        ):
            raise ValueError(
                "generation concept_selection requires merged_vlm.mode on (its excluded verdict "
                "vetoes a pick)"
            )
        arm = claude.escalation.primary_vlm_arm
        decision = arm.authorizing_decision if named is None else named.authorizing_decision
        if (
            selection.model_id != claude.escalation.model_id
            or selection.arm_role != CLAUDE_CONCEPT_SELECT_ROLE
            or selection.window_key != decision
        ):
            authority = (
                "the Claude arm's provider, escalation model, stage role and authorizing_decision"
                if named is None
                else "the named window's escalation model, stage role and authorizing_decision"
            )
            raise ValueError(
                "generation concept_selection provider_id, model_id, arm_role and window_key "
                f"must equal {authority}"
            )
        if claude.sdk_max_retries != 0:
            raise ValueError(
                "generation concept_selection books calls in the arm window, which counts calls "
                "and not SDK attempts: claude.sdk_max_retries must be 0"
            )
        if named is not None:
            cap = named.concept_select_max_calls_per_job
            limits = claude.ledger.named_escalation_role_limits
            if (
                pipeline.retrieval.mode != "auto"
                or cap is None
                or cap != selection.max_calls_per_job
                or limits is None
                or not fits_within(cap, limits.concept_select_primary)
            ):
                raise ValueError(
                    "named Claude concept_selection needs active retrieval and its configured "
                    "per-job cap must match the named grant and fit the "
                    "concept_select_primary ceiling"
                )
            # The reference role books the check, its second look and the identity judge (950).
            ref_calls = pipeline.reference_role_calls(CLAUDE_PROVIDER_ID)
            budget = claude.escalation.budget
            if ref_calls is None or not all(
                fits_within(cap + ref_calls, ceiling)
                for ceiling in (
                    claude.ledger.max_successful_calls,
                    budget.max_calls_per_job,
                    budget.max_calls_per_day,
                    budget.max_calls_per_key_per_day,
                )
            ):
                raise ValueError(
                    "named Claude caps cannot hold concept selection and reference checks"
                )
            return self
        merged_calls = 1 + (arm.repair_attempts or 0)
        selection_calls = (
            None
            if selection.max_calls_per_job is None
            else merged_calls + selection.max_calls_per_job
        )
        if not fits_within(selection_calls, claude.escalation.budget.max_calls_per_job):
            raise ValueError(
                "claude.escalation.budget.max_calls_per_job cannot hold the merged call, its "
                "repair and generation concept_selection.max_calls_per_job"
            )
        return self

    @model_validator(mode="after")
    def validate_reference_verification_provider(self) -> RuntimeSettings:
        """R3-REFVERIFY-B: the reference verifier's provider is its own profile value.

        A provider without a verifier adapter in this build is refused by name. ``gemini``
        (decision 555, 1B) books the ``gemini_vlm`` stage ``reference_verify``: the window must
        list it (exactly when used), allow images and hold the role's per-job limit. ``claude``
        books every call in the primary Haiku arm window, or in the decision-755 named window with
        a finite per-job limit, under ``reference_verify_primary``, so it
        needs the Claude profile, the cloud policy, the arm window granting that role and an SDK
        without retries (the window counts calls, not attempts). ``openai`` needs its role in the
        ``openai_vlm`` window (``_require_openai_reference_window``). ``local`` needs none of that
        and reads no cloud block. Every provider's verdict is an attestation (decision 537), so it
        must be listed in ``verification.attesting_providers``.
        """

        pipeline = self.generation_pipeline
        block = None if pipeline is None else pipeline.retrieval.reference_verification
        identity = self._identity_judge_in_use()
        gemini_used = (
            block is not None and block.mode == "on" and block.provider_id == PROVIDER_GEMINI
        ) or (identity is not None and identity.provider_id == PROVIDER_GEMINI)
        self._require_gemini_stage_listed_exactly(
            GEMINI_REFERENCE_VERIFY_STAGE,
            used=gemini_used,
            subject="the reference verifier or the identity judge",
        )
        if block is None or block.mode != "on":
            return self
        assert pipeline is not None
        if verifier_provider_rule(block.provider_id) is None:
            raise ValueError(
                f"{UNKNOWN_ID_CODE}: generation_pipeline.retrieval.reference_verification."
                f"provider_id {block.provider_id} has no verifier adapter in this build"
            )
        if block.provider_id == PROVIDER_GEMINI:
            # Decision 555 (1B): the verdict admits or drops references, so it is an attestation
            # (decision 537) and the provider must be listed, as for ``claude``.
            self._require_gemini_window(
                GEMINI_REFERENCE_VERIFY_STAGE,
                subject="a gemini reference verifier",
                images=max(
                    block.max_references_per_call,
                    0
                    if block.second_look.mode == "off" or pipeline is None
                    else 1 + pipeline.retrieval.total_reference_limit,
                ),
                job_cap=pipeline.reference_role_calls(PROVIDER_GEMINI),
            )
            self._require_reference_provider_listed(block.provider_id)
            return self
        if block.provider_id == PROVIDER_OPENAI:
            self._require_openai_reference_window(pipeline)
        if block.provider_id != CLAUDE_PROVIDER_ID:
            self._require_reference_provider_listed(block.provider_id)
            return self
        claude = self.claude
        if (
            claude is None
            or not claude.enabled
            or not claude.escalation.allows(CLAUDE_REFERENCE_VERIFY_ROLE)
        ):
            raise ValueError(
                "reference_verification.provider_id claude needs claude.enabled and the primary "
                "Haiku VLM arm window or claude.escalation.named_primary_roles granting "
                "reference_verify_primary"
            )
        named = claude.escalation.named_primary_roles
        if named is not None and named.grants(CLAUDE_REFERENCE_VERIFY_ROLE):
            # Decision 755 (scenario 24): the named route books against a per-job cap of the
            # profile; the arm's unlimited reference limit has no meaning there.
            role_calls = pipeline.reference_role_calls(CLAUDE_PROVIDER_ID)
            if role_calls is None:
                raise ValueError(
                    "reference_verification.provider_id claude in a named window needs a finite "
                    "reference_verification.max_calls_per_job (and second_look.max_calls_per_job "
                    "while the second look is on, and acceptance.identity_judge.max_calls_per_job "
                    "while the identity judge is claude)"
                )
            limits = claude.ledger.named_escalation_role_limits
            if limits is None or not admits(
                role_calls * claude.attempts_per_call,
                limits.reference_verify_primary,
            ):
                raise ValueError(
                    "reference_verify_primary ceiling cannot hold "
                    "reference_verification.max_calls_per_job plus the second look's "
                    "and the identity judge's"
                )
        if self.policy.allow_cloud is not True:
            raise ValueError(
                "reference_verification.provider_id claude requires policy.allow_cloud"
            )
        if claude.sdk_max_retries != 0:
            raise ValueError(
                "reference_verification.provider_id claude books calls in the arm window, which "
                "counts calls and not SDK attempts: claude.sdk_max_retries must be 0"
            )
        # The arm ledger keeps its own per-job cap. An unlimited reference limit stays valid beside
        # a finite arm budget (the byte-frozen 439 stack), and the ledger then cuts the job at its
        # cap; a FINITE limit the arm cannot hold would be cut silently, so it is refused (fail
        # closed; decision 565, user: Option A).
        arm_role_calls = pipeline.reference_role_calls(CLAUDE_PROVIDER_ID)
        if arm_role_calls is not None and not fits_within(
            arm_role_calls, claude.escalation.budget.max_calls_per_job
        ):
            raise ValueError(
                "claude.escalation.budget.max_calls_per_job cannot hold "
                "reference_verification.max_calls_per_job plus the second look's "
                "and the identity judge's"
            )
        self._require_reference_provider_listed(block.provider_id)
        return self

    def _require_openai_reference_window(self, pipeline: GenerationPipelineSettings) -> None:
        """Decision 1151: the reference check, its refills and the second look on ``openai``.

        They share the role ``reference_verifier`` of the one OpenAI window. Its limit must hold
        every call the profile allows, and the reviewed image capability must hold every picture
        a call can carry, so no profile states a limit the ledger or the transport would cut.
        """

        check = pipeline.retrieval.reference_verification
        openai = self.openai_vlm
        backend = bound_backend(self, "reference_verifier")
        vision = None if openai is None else openai.capability.vision
        if (
            openai is None
            or vision is None
            or backend is None
            or backend.provider != PROVIDER_OPENAI
            or backend.model_id != openai.model
            or not openai.credential_required
            or not openai.base_url.startswith("https://")
            or self.policy.allow_cloud is not True
            or self.loopback_test_security is not None
        ):
            raise ValueError(
                "reference_verification.provider_id openai requires its named vision binding, "
                "an HTTPS credential and policy.allow_cloud"
            )
        calls = pipeline.reference_role_calls(PROVIDER_OPENAI)
        if calls is None or calls > openai.window.role_limits.get("reference_verifier", 0):
            raise ValueError(
                "openai_vlm.window.role_limits.reference_verifier cannot hold "
                "reference_verification.max_calls_per_job plus the second look's"
            )
        demands: list[
            tuple[
                str,
                GenerationReferenceVerificationSettings | GenerationReferenceSecondLookSettings,
                int,
            ]
        ] = [("reference_verification", check, check.max_references_per_call)]
        if check.second_look.mode == "on":
            demands.append(
                ("second_look", check.second_look, 1 + pipeline.retrieval.total_reference_limit)
            )
        for name, bounds, images in demands:
            if images > min(vision.max_images, backend.capabilities.max_images):
                raise ValueError(f"OpenAI {name} needs room for {images} image(s) per call")
            if (
                bounds.max_image_bytes > vision.max_image_bytes
                or images * bounds.max_image_bytes > vision.max_total_bytes
                or bounds.max_image_pixels > vision.max_patches * vision.patch_edge_pixels**2
            ):
                raise ValueError(f"OpenAI {name} image bounds exceed the reviewed vision limits")

    def _identity_judge_in_use(self) -> GenerationIdentityJudgeSettings | None:
        """The identity route of a pipeline that runs acceptance, else ``None``."""

        pipeline = self.generation_pipeline
        if pipeline is None or not pipeline.enabled:
            return None
        return pipeline.acceptance.identity_judge

    @model_validator(mode="after")
    def validate_identity_judge_provider(self) -> RuntimeSettings:
        """Decision 950: the identity judge's provider is its own profile value.

        A provider without a verifier adapter in this build is refused by name. ``local`` reads no
        cloud block. A cloud provider needs the cloud policy and a listing in
        ``verification.attesting_providers`` (decision 537:
        its verdict gates a pass); ``claude`` also the Claude profile granting
        ``reference_verify_primary``, an SDK without retries, its escalation model as
        ``model_id`` and a role ceiling that holds the job's summed calls; ``gemini`` the
        ``gemini_vlm`` window that lists ``reference_verify`` with room for the candidate and every
        identity reference, its model as ``model_id`` and limits that hold the summed calls.
        OpenAI uses only its independent vision grant and allowance.
        """

        identity = self._identity_judge_in_use()
        pipeline = self.generation_pipeline
        if identity is None or pipeline is None:
            return self
        provider = identity.provider_id
        if verifier_provider_rule(provider) is None:
            raise ValueError(
                f"{UNKNOWN_ID_CODE}: generation_pipeline.acceptance.identity_judge."
                f"provider_id {provider} has no verifier adapter in this build"
            )
        if provider == PROVIDER_LOCAL:
            return self
        subject = f"generation_pipeline.acceptance.identity_judge provider {provider}"
        if not verifier_may_attest(provider, self.verification.attesting_providers):
            raise ValueError(f"{subject} must be listed in verification.attesting_providers")
        if provider == PROVIDER_OPENAI:
            self._require_openai_identity_window(pipeline, identity)
            return self
        role_calls = pipeline.reference_role_calls(provider)
        if provider == PROVIDER_GEMINI:
            window = self._require_gemini_window(
                GEMINI_REFERENCE_VERIFY_STAGE,
                subject=subject,
                images=1 + pipeline.acceptance.max_identity_references_per_call,
                job_cap=role_calls,
            )
            if identity.model_id != window.model:
                raise ValueError(f"{subject} model_id must equal gemini_vlm.model")
            return self
        if provider != CLAUDE_PROVIDER_ID:
            raise ValueError(f"{subject} has no adapter in this build")
        claude = self.claude
        if (
            claude is None
            or not claude.enabled
            or not claude.escalation.allows(CLAUDE_REFERENCE_VERIFY_ROLE)
        ):
            raise ValueError(
                f"{subject} needs claude.enabled and the primary Haiku VLM arm window or "
                "claude.escalation.named_primary_roles granting reference_verify_primary"
            )
        if identity.model_id != claude.escalation.model_id:
            raise ValueError(f"{subject} model_id must equal claude.escalation.model_id")
        if self.policy.allow_cloud is not True:
            raise ValueError(f"{subject} requires policy.allow_cloud")
        if claude.sdk_max_retries != 0:
            raise ValueError(
                f"{subject} books calls in the arm window, which counts calls and not SDK "
                "attempts: claude.sdk_max_retries must be 0"
            )
        named = claude.escalation.named_primary_roles
        if named is not None and named.grants(CLAUDE_REFERENCE_VERIFY_ROLE):
            limits = claude.ledger.named_escalation_role_limits
            if (
                role_calls is None
                or limits is None
                or not admits(
                    role_calls * claude.attempts_per_call, limits.reference_verify_primary
                )
            ):
                raise ValueError(
                    f"{subject} in a named window needs a finite max_calls_per_job and a "
                    "reference_verify_primary ceiling that holds it plus the reference "
                    "verification's"
                )
        elif role_calls is not None and not fits_within(
            role_calls, claude.escalation.budget.max_calls_per_job
        ):
            raise ValueError(
                "claude.escalation.budget.max_calls_per_job cannot hold the identity judge's "
                "calls plus the reference verification's"
            )
        return self

    def _require_openai_identity_window(
        self, pipeline: GenerationPipelineSettings, identity: GenerationIdentityJudgeSettings
    ) -> None:
        from .openai_vlm_settings import IDENTITY_STAGE

        block = self.openai_vlm
        backend = bound_backend(self, IDENTITY_STAGE)
        vision = None if block is None else block.capability.vision
        if (
            block is None
            or vision is None
            or backend is None
            or backend.provider != PROVIDER_OPENAI
            or backend.model_id != block.model
            or identity.model_id != block.model
            or not block.credential_required
            or not block.base_url.startswith("https://")
            or self.policy.allow_cloud is not True
            or self.loopback_test_security is not None
        ):
            raise ValueError(
                "OpenAI identity_judge requires its named vision binding and model, "
                "an HTTPS credential and policy.allow_cloud"
            )
        calls = identity.max_calls_per_job
        role_limit = block.window.role_limits.get(IDENTITY_STAGE)
        if calls is None or role_limit is None or calls > role_limit:
            raise ValueError("OpenAI identity_judge requires a finite cap within its role limit")
        if calls * (1 + block.max_retries) > block.window.max_calls_per_job:
            raise ValueError("OpenAI identity_judge attempts exceed the parent job allowance")
        images = 1 + pipeline.acceptance.max_identity_references_per_call
        if images > min(vision.max_images, backend.capabilities.max_images):
            raise ValueError(f"OpenAI identity_judge needs room for {images} images per call")

    def _require_reference_provider_listed(self, provider_id: str) -> None:
        """Decision 537: a reference verifier's verdict admits or drops references, so its provider
        must be listed in ``verification.attesting_providers``, whatever the provider (local
        included). Checked for a pipeline that runs it."""

        pipeline = self.generation_pipeline
        if (
            pipeline is not None
            and pipeline.enabled
            and not verifier_may_attest(provider_id, self.verification.attesting_providers)
        ):
            raise ValueError(
                "generation_pipeline.retrieval.reference_verification.provider_id "
                f"{provider_id} must be listed in verification.attesting_providers"
            )

    def _require_gemini_stage_listed_exactly(self, stage: str, *, used: bool, subject: str) -> None:
        """Decision 555 (1B): a Gemini stage is granted exactly when a role uses it (a granted
        stage nobody uses would only widen the window's allowlist; a used one must be granted)."""

        block = self.gemini_vlm
        listed = block is not None and stage in block.stages
        if listed != used:
            raise ValueError(f"gemini_vlm.stages lists {stage} exactly when {subject} is gemini")

    def _require_gemini_window(
        self, stage: str, *, subject: str, images: int, job_cap: int | None
    ) -> GeminiVlmSettings:
        """The enabled ``gemini_vlm`` window a Gemini role books its calls in (decision 555, 1B).

        The window must list the stage, the cloud policy must allow the call, an image-bearing role
        (``images`` the most images one call carries, 0 for a text-only role) needs
        ``send_images`` and room for them, and the role's per-job limit must fit the
        window's per-job, stage and window limits (``null`` fits only an unlimited one): the
        profile never states a limit the ledger would silently cut.
        """

        block = self.gemini_vlm
        if block is None or not block.enabled or stage not in block.stages:
            raise ValueError(f"{subject} needs an enabled gemini_vlm that lists the stage {stage}")
        if self.policy.allow_cloud is not True:
            raise ValueError(f"{subject} requires policy.allow_cloud")
        if images and (
            not block.send_images
            or block.images is None
            or block.images.max_images_per_call < images
        ):
            raise ValueError(
                f"{subject} needs gemini_vlm.send_images and room for {images} image(s) per call"
            )
        if (
            not fits_within(job_cap, block.max_calls_per_job)
            or not fits_within(job_cap, block.stage_limits[stage])
            or not fits_within(job_cap, block.window.max_window_calls)
        ):
            raise ValueError(
                f"gemini_vlm limits cannot hold the per-job limit of {subject} (stage {stage})"
            )
        return block

    @model_validator(mode="after")
    def validate_model_memory_confirmers(self) -> RuntimeSettings:
        """T-E2f (decision 514): the providers a model-memory pass confirms with must be usable.

        ``local`` needs the profile's VLM block. ``claude`` books every call in the primary Haiku
        arm window under ``model_memory_confirm``, so it needs the Claude profile, the cloud
        policy, the window granting that role, an SDK without retries (the window counts calls,
        not attempts) and the escalation model as its ``model_id``. ``gemini`` (decision 555, 1B)
        books its calls in the ``gemini_vlm`` window under the stage ``model_memory``: the window
        must grant the stage, the model id must be the window's model, the cloud policy and image
        transport must be on and, because a confirmation lifts a cap toward a pass (an
        attestation, decision 537), ``gemini`` must be listed in
        ``verification.attesting_providers``; the same rule holds for ``claude``.
        """

        pipeline = self.generation_pipeline
        block = None if pipeline is None else pipeline.model_memory_pass
        gemini_used = (
            block is not None
            and block.mode == "on"
            and any(item.provider_id == PROVIDER_GEMINI for item in block.confirmers)
        )
        self._require_gemini_stage_listed_exactly(
            GEMINI_MODEL_MEMORY_STAGE, used=gemini_used, subject="a model_memory_pass confirmer"
        )
        if block is None or block.mode != "on":
            return self
        for index, confirmer in enumerate(block.confirmers):
            if confirmer.provider_id == PROVIDER_LOCAL:
                if self.vlm is None:
                    raise ValueError("a local model_memory_pass confirmer needs the vlm block")
                # The prompt stage does not identify the transport: the ordered role binding
                # selects the specific model and connection for each independent confirmer.
                backend = bound_backend(self, "model_memory", member_index=index)
                if backend is not None and backend.provider == PROVIDER_LOCAL:
                    from .vlm_selection import backend_descriptor

                    assert confirmer.vlm_stage is not None
                    descriptor = backend_descriptor(
                        self, confirmer.vlm_stage, "model_memory", member_index=index
                    )
                    if descriptor.model_id != confirmer.model_id:
                        raise ValueError(
                            "model_memory_pass confirmer model_id differs from its backend"
                        )
                continue
            if confirmer.provider_id == PROVIDER_GEMINI:
                # At most one Gemini confirmer exists (its model id is the window's, and the
                # independence rule refuses a repeated model id), so its share of the pass's
                # per-job limit is one cell's call per confirmer.
                share = (
                    None
                    if block.max_calls_per_job is None
                    else block.max_calls_per_job // len(block.confirmers)
                )
                if share is not None and share < 1:
                    raise ValueError(
                        "model_memory_pass.max_calls_per_job cannot hold one call per confirmer"
                    )
                window = self._require_gemini_window(
                    GEMINI_MODEL_MEMORY_STAGE,
                    subject="a gemini model_memory_pass confirmer",
                    images=1,
                    job_cap=share,
                )
                if confirmer.model_id != window.model:
                    raise ValueError(
                        "a gemini model_memory_pass confirmer model_id must equal gemini_vlm.model"
                    )
                if not verifier_may_attest(PROVIDER_GEMINI, self.verification.attesting_providers):
                    raise ValueError(
                        "a gemini model_memory_pass confirmer needs gemini listed in "
                        "verification.attesting_providers"
                    )
                continue
            if confirmer.provider_id != PROVIDER_CLAUDE:
                raise ValueError("unsupported model_memory_pass confirmer provider")
            if not verifier_may_attest(PROVIDER_CLAUDE, self.verification.attesting_providers):
                raise ValueError(
                    "a claude model_memory_pass confirmer needs claude listed in "
                    "verification.attesting_providers"
                )
            claude = self.claude
            if (
                claude is None
                or not claude.enabled
                or not claude.escalation.allows(CLAUDE_MODEL_MEMORY_ROLE)
            ):
                raise ValueError(
                    "a claude model_memory_pass confirmer needs claude.enabled and the primary "
                    "Haiku VLM arm window granting model_memory_confirm"
                )
            if self.policy.allow_cloud is not True:
                raise ValueError("a claude model_memory_pass confirmer requires policy.allow_cloud")
            if claude.sdk_max_retries != 0:
                raise ValueError(
                    "a claude model_memory_pass confirmer books calls in the arm window, which "
                    "counts calls and not SDK attempts: claude.sdk_max_retries must be 0"
                )
            if confirmer.model_id != claude.escalation.model_id:
                raise ValueError(
                    "a claude model_memory_pass confirmer model_id must equal "
                    "claude.escalation.model_id"
                )
        return self

    def _validate_gemini_selection(
        self,
        selection: GenerationConceptSelectionSettings,
        *,
        edit_role: str | None = None,
    ) -> RuntimeSettings:
        """Decisions 454/456: a ``gemini`` route A is served by the profile's own ``gemini_vlm``.

        Its calls book into that block's window and ledger, so the block must be enabled for this
        stage and every identity value of the route-A block must equal the block's (no value is
        read from two places); the per-job cap cannot exceed the block's.
        """

        from image_correction.concept_selection_schema import GEMINI_CONCEPT_STAGE

        flow = "generation" if edit_role is None else "correction"
        stage = GEMINI_CONCEPT_STAGE if edit_role is None else edit_role
        block = self.gemini_vlm
        if selection.arm_role != stage:
            raise ValueError(f"{flow} concept_selection arm_role must be {stage}")
        if block is None or not block.enabled or stage not in block.stages:
            raise ValueError(
                f"{flow} concept_selection with provider gemini needs an enabled gemini_vlm "
                f"that lists the stage {stage}"
            )
        if self.policy.allow_cloud is not True:
            raise ValueError(f"{flow} concept_selection requires policy.allow_cloud")
        if edit_role is None and (self.merged_vlm is None or self.merged_vlm.mode != "on"):
            raise ValueError(
                "generation concept_selection requires merged_vlm.mode on (its excluded verdict "
                "vetoes a pick)"
            )
        if (
            selection.model_id != block.model
            or selection.window_key != block.window.authorizing_decision
        ):
            raise ValueError(
                f"{flow} concept_selection model_id and window_key must equal gemini_vlm.model "
                "and gemini_vlm.window.authorizing_decision"
            )
        if not fits_within(selection.max_calls_per_job, block.max_calls_per_job):
            raise ValueError(
                f"gemini_vlm.max_calls_per_job cannot hold {flow} "
                "concept_selection.max_calls_per_job"
            )
        return self

    def _require_selection_batch_role(
        self, selection: GenerationConceptSelectionSettings, role: str
    ) -> None:
        if selection.batch is None:
            return
        backend = bound_backend(self, role)
        if (
            backend is None
            or backend.provider != selection.provider_id
            or backend.model_id != selection.model_id
        ):
            raise ValueError(f"batch selection needs a matching named {role} backend")

    def _validate_vlm_role_selection(
        self,
        selection: GenerationConceptSelectionSettings,
        *,
        flow: str = "generation",
        require_merged: bool = True,
    ) -> RuntimeSettings:
        """Decision 450: a ``local`` route A needs the profile's own VLM role and its model.

        The calls go to the role's endpoint, so no Claude block, cloud policy or window is needed
        or read; the record's ``model_id`` must be the model the role is configured with, so the
        evidence never names a model the profile does not run.
        """

        if require_merged and (self.merged_vlm is None or self.merged_vlm.mode != "on"):
            raise ValueError(
                "generation concept_selection requires merged_vlm.mode on (its excluded verdict "
                "vetoes a pick)"
            )
        if self.vlm is None or selection.vlm_stage is None:
            raise ValueError(f"{flow} concept_selection with provider local needs vlm")
        try:
            from .vlm_selection import backend_descriptor

            role = "edit_concept_select" if flow == "correction" else "concept_select"
            backend = bound_backend(self, role)
            descriptor = (
                backend_descriptor(self, selection.vlm_stage, role)
                if backend is not None and backend.provider == PROVIDER_LOCAL
                else self.vlm.descriptor(selection.vlm_stage)
            )
        except Exception:
            raise ValueError(
                f"{flow} concept_selection.vlm_stage {selection.vlm_stage} is not a "
                "configured vlm role"
            ) from None
        if descriptor.model_id != selection.model_id:
            raise ValueError(
                f"{flow} concept_selection.model_id must equal the model of its vlm role"
            )
        return self

    @field_validator("claude", mode="wrap")
    @classmethod
    def validate_claude_shared_budget(
        cls, value: object, handler: ValidatorFunctionWrapHandler, info: ValidationInfo
    ) -> ClaudeSettings | None:
        # The named edit field is validated before Claude. It opts into carrying the shared
        # generation ceilings, with the local grant checked separately at runtime resolution.
        if value is not None and isinstance(
            info.data.get("named_edit_verification"), NamedEditSettings
        ):
            return ClaudeSettings.model_validate(value, context=CLAUDE_NAMED_EDIT_PROFILE_CONTEXT)
        return cast(ClaudeSettings | None, handler(value))

    @model_validator(mode="after")
    def validate_claude_boundary(self) -> RuntimeSettings:
        claude = self.claude
        if claude is None:
            return self
        if claude.enabled and (
            not self.policy.allow_cloud or self.loopback_test_security is not None
        ):
            raise ValueError(
                "Claude requires policy.allow_cloud and excludes loopback test security"
            )
        planner = self.requirement_planner
        if claude.roles.allows("planner") and planner is None:
            raise ValueError("Claude planner role requires requirement_planner")
        if claude.roles.audit.enabled and (
            planner is None or planner.audit_provider_id != PROVIDER_CLAUDE
        ):
            # Decision 555: the audit role is the audit stage's provider, never a second route.
            raise ValueError(
                "claude.roles.audit.enabled requires requirement_planner.audit_provider_id claude"
            )
        escalation = claude.escalation
        if escalation.primary_vlm_arm.standalone and (
            planner is None
            or planner.planner_provider_id != PROVIDER_CLAUDE
            or planner.wire_revision != "v16"
            or planner.count_verdict.route != "reader"
            or planner.language_fields.reviewed_second_reader.mode != "judge"
            or planner.language_fields.reviewed_second_reader.provider_id != PROVIDER_CLAUDE
            or planner.language_fields.image_reader.mode != "off"
            or planner.language_fields.model_text_reader.mode != "off"
            or (self.merged_vlm is not None and self.merged_vlm.mode == "on")
            or self.generation_pipeline is None
            or not self.generation_pipeline.enabled
        ):
            raise ValueError("standalone Claude arm requires the v16 generation planner and reader")
        if escalation.allows("merged_vlm_primary"):
            # Decision 412: the primary Haiku arm answers the merged call, which exists only with
            # the merged step on; it needs the cloud policy and has no Claude or Gemini planner
            # beside it (they would answer the same call twice).
            if self.merged_vlm is None or self.merged_vlm.mode != "on":
                raise ValueError(
                    "claude.escalation.roles.merged_vlm_primary requires merged_vlm.mode on "
                    "(the role would otherwise be silently ignored)"
                )
            if self.policy.allow_cloud is not True:
                raise ValueError("the primary Haiku VLM arm requires policy.allow_cloud")
            if planner is None or planner.planner_provider_id != PROVIDER_LOCAL:
                raise ValueError(
                    "the primary Haiku VLM arm needs a local edit_planner backend (a cloud "
                    "planner backend would answer the same call twice)"
                )
            if self.merged_vlm.candidate_check == "structured_then_vlm":
                self._validate_merged_claude_capacity(claude, primary=True)
        gemini_paths = []
        if planner is not None:
            gemini_paths.append(planner.gemini_call_ledger_path)
        if self.vlm_diagnostic is not None:
            gemini_paths.append(self.vlm_diagnostic.call_ledger_path)
        if any(
            _normalized_project_path(claude.ledger.path) == _normalized_project_path(path)
            for path in gemini_paths
        ):
            raise ValueError("Claude requires its own durable call ledger")
        return self

    def _validate_merged_claude_capacity(self, claude: ClaudeSettings, *, primary: bool) -> None:
        escalation = claude.escalation
        arm = escalation.primary_vlm_arm
        repair = arm.repair_attempts or 0
        named = claude.ledger.named_escalation_role_limits
        budget = escalation.budget
        # Wire sequence: edit extracts and judges; generation extracts only.
        for mode, checks in (("edit", 2), ("generate", 1)):
            partitions, count = self.merged_claude_followup_roles(mode)
            followup = None if partitions is None else sum(partitions.values())
            own_calls = 1 + repair + checks
            calls = None if followup is None else own_calls + followup
            attempts = (
                None if calls is None or count is None else calls * claude.attempts_per_call + count
            )
            if (
                (primary and not fits_within(calls, arm.max_window_calls))
                or (
                    not primary
                    and named is not None
                    and (
                        own_calls * claude.attempts_per_call > named.merged_vlm
                        or not fits_within(attempts, claude.ledger.max_successful_calls)
                        or partitions is None
                        or any(
                            calls > 0
                            and (
                                (limit := named.ceiling(role)) is None
                                or calls * claude.attempts_per_call > limit
                            )
                            for role, calls in partitions.items()
                        )
                    )
                )
                or any(
                    not fits_within(attempts, cap)
                    for cap in (
                        budget.max_calls_per_job,
                        budget.max_calls_per_day,
                        budget.max_calls_per_key_per_day,
                    )
                )
            ):
                label = "the primary Haiku VLM arm" if primary else "Claude merged_vlm fallback"
                raise ValueError(
                    f"{label} limits cannot hold planning, the rewrite check "
                    "and configured follow-up calls"
                )

    def _validate_gemini_verifier(self, selection: VerificationSettings) -> None:
        """Decision 526: a ``gemini`` verifier books ``edit_verifier`` in the ``gemini_vlm`` window.

        It needs the enabled window listing that stage (the loader of the block checks the rest of
        the cloud boundary), the window's model as its own, an outer deadline that does not cut the
        Gemini call short and a correction profile; it covers edits only, so an enabled generation
        pipeline (which would need a generation verifier route) is refused.
        """

        block = self.gemini_vlm
        pipeline = self.generation_pipeline
        if block is None or not block.enabled or "edit_verifier" not in block.stages:
            raise ValueError(
                "verification.provider_id gemini requires an enabled gemini_vlm whose stages "
                "list edit_verifier"
            )
        if self.correction is None or (pipeline is not None and pipeline.enabled):
            raise ValueError(
                "verification.provider_id gemini verifies edits: it needs a correction profile "
                "and no enabled generation_pipeline"
            )
        if selection.model_id != block.model:
            raise ValueError("verification.model_id must equal gemini_vlm.model for gemini")
        if selection.timeout_seconds < block.timeout_seconds:
            raise ValueError(
                "verification.timeout_seconds cannot be below gemini_vlm.timeout_seconds"
            )

    @staticmethod
    def _validate_attesting_providers(selection: VerificationSettings) -> None:
        """Decision 457: the profile may list only providers this build can verify with.

        The vocabulary check already ran in the field (current ids only, no duplicates); a listed
        provider without a verifier adapter could never verify, so naming it is refused instead of
        being silently inert. ``gemini`` has one since decision 526 (stage ``edit_verifier``).
        """

        for provider in selection.attesting_providers:
            if verifier_provider_rule(provider) is None:
                raise ValueError(
                    f"{UNKNOWN_ATTESTER_CODE}: verification.attesting_providers lists {provider}, "
                    "which has no verifier adapter in this build"
                )

    def _require_local_vlm_identity(
        self,
        *,
        subject: str,
        model_id: str,
        timeout_seconds: float,
        connection_name: str = "vision",
    ) -> None:
        """One local-VLM identity check, shared by ``verification`` and ``count_verification``.

        ``subject`` names the block in every refusal. The id must be a registered VLM identity, or
        the exact id the connection's ``served_model`` block pins (never inferred from a filename
        or alias). The complete source profile is validated before any role transport is derived.
        """

        primary = self.vision
        if connection_name != "vision":
            if self.vlm is None or connection_name not in self.vlm.connections:
                raise ValueError(f"{subject} names an unknown local VLM connection")
            primary = VisionSettings.model_validate(self.vlm.connections[connection_name])
        expectation = None if primary is None else primary.served_model
        if expectation is not None:
            if not served_text_matches(expectation.served_model_id, model_id):
                raise ValueError(
                    f"{IDENTITY_MISMATCH_CODE}: {subject}.model_id must equal "
                    "vision.served_model.served_model_id exactly"
                )
        elif model_id not in APPROVED_VLM_GGUF_IDENTITIES:
            raise ValueError(
                f"{subject}.provider_id local requires {subject}.model_id to be an "
                f"approved VLM id: {sorted(APPROVED_VLM_GGUF_IDENTITIES)}"
            )
        vision = primary
        if vision is None:
            return
        # The local role's deadline must fit the selected connection's gateway deadline.
        if timeout_seconds > vision.request_timeout_seconds:
            raise ValueError(
                f"{subject}.timeout_seconds cannot exceed vision.request_timeout_seconds"
            )
        # The wire alias only names the transport model; the canonical identity must equal what
        # the descriptors bound to this connection resolve to.
        bound = (
            []
            if self.vlm is None
            else [
                descriptor.model_id
                for descriptor in self.vlm.providers.values()
                if descriptor.connection == connection_name
            ]
        )
        if any(model != model_id for model in bound):
            raise ValueError(
                f"{subject}.model_id differs from the model_id of a vlm descriptor "
                "bound to the vision connection"
            )
        # Id strings prove nothing about the served weights: the connection must carry the
        # registered artifact of the id, and every bound descriptor must pass the same support
        # check the role stages run. The descriptors of a safetensors runtime (vLLM, SGLang) are
        # structural only: no registry entry qualifies them, every role call refuses them, and the
        # connection itself is pinned to the 2B repository revision. A settings object derived for
        # one role call swaps in that role's connection (``role_settings``); the local VLM binds
        # the primary connection, which the validated source profile already checked in full. A
        # ``served_model`` block replaces the registry identity: the descriptors are then checked
        # against the declared expectation (any weight format).
        if expectation is None:
            require_vision_registry_identity(vision, model_id)
        if self.vlm is not None and (
            vision.required_weight_format == "gguf" or expectation is not None
        ):
            for descriptor in self.vlm.providers.values():
                if descriptor.connection == connection_name:
                    descriptor.require_supported(vision)
        if vision.model_alias != model_id and not bound:
            raise ValueError(
                f"vision.model_alias differs from {subject}.model_id and does not "
                "resolve to it through the vlm descriptors of the vision connection"
            )

    @model_validator(mode="after")
    def validate_verification_selection(self) -> RuntimeSettings:
        """Refuse a verifier selection whose provider, model, policy or role disagree."""

        selection = self.verification
        if (
            self.vision is not None
            and self.vision.model_alias == QWEN4_LMF691_MODEL_ID
            and (
                self.service_profile is not None
                or self.loopback_test_security is not None
                or self.policy.allow_cloud
                or self.policy.change_kind_ceiling
                or self.correction is not None
                or (self.generation_pipeline is not None and self.generation_pipeline.enabled)
                or self.count_verification is not None
                or selection.attesting_providers
                or self.named_edit_verification is not None
                or self.named_generation_verification is not None
                or (self.merged_vlm is not None and self.merged_vlm.mode == "on")
                or self.requirement_planner is None
                or self.requirement_planner.language_fields.authority
            )
        ):
            raise ValueError("the Qwen4 LMF691 arm requires a local measurement-only profile")
        claude = self.claude
        claude_role = claude is not None and claude.roles.verification.enabled
        self._validate_attesting_providers(selection)
        if selection.provider_id == PROVIDER_OPENAI:
            role: Literal["edit_verifier", "generation_verifier"] = (
                "generation_verifier" if self.correction is None else "edit_verifier"
            )
            if role == "edit_verifier" and self.named_edit_verification is not None:
                raise ValueError("named edit verification cannot bind the ordinary OpenAI verifier")
            self._validate_openai_picture_verifier(selection, role)
            return self
        if selection.provider_id == PROVIDER_LOCAL:
            if claude_role and self.named_generation_verification is None:
                raise ValueError(
                    "verification.provider_id local refuses claude.roles.verification.enabled; "
                    "select claude to switch the verifier"
                )
            role = (
                "generation_verifier"
                if self.correction is None and self.named_generation_verification is None
                else "edit_verifier"
            )
            backend = bound_backend(self, role)
            self._require_local_vlm_identity(
                subject="verification",
                model_id=selection.model_id,
                timeout_seconds=selection.timeout_seconds,
                connection_name=(backend.connection or "vision")
                if backend is not None
                else "vision",
            )
            return self
        rule = configured_verifier_rule(selection.provider_id)
        if rule is None or not rule.cloud or selection.provider_id not in _CLOUD_VERIFIER_ADAPTERS:
            # Allowlist (R3-VLM-NEUTRAL R0/R1): only the providers the rule table lists can verify,
            # and each cloud one has its own validation below. Never the Claude rules by
            # elimination.
            raise ValueError(
                "verification.provider_id has no verifier adapter in this build "
                f"({', '.join(sorted(VERIFIER_PROVIDER_RULES))} only): {selection.provider_id}"
            )
        if not self.policy.allow_cloud:
            raise ValueError(
                f"verification.provider_id {selection.provider_id} requires policy.allow_cloud"
            )
        if selection.provider_id == PROVIDER_GEMINI:
            self._validate_gemini_verifier(selection)
            # Decisions 457, 526: an unlisted verifier would only spend calls whose edit verdict
            # can never be trusted. After the window checks, so their older messages win.
            require_listed_verifier(selection.provider_id, selection.attesting_providers)
            return self
        # Verification inside the primary arm's window (decision 412) needs no evaluation role:
        # generation books it as ``verification_primary`` through its arm verifier, and an edit
        # books the same role through the edit verifier binding (decisions 526, 527) when the
        # profile itself grants it (a legacy window never does). The correction verifier on the
        # evaluation budget (``claude.roles.verification``) is the only other route.
        pipeline = self.generation_pipeline
        arm_verifier = (
            pipeline is not None
            and pipeline.enabled
            and claude is not None
            and claude.escalation.allows("verification_primary")
        )
        edit_arm_verifier = (
            claude is not None
            and not (pipeline is not None and pipeline.enabled)
            and self.correction is not None
            and claude.escalation.allows("verification_primary")
            and claude.escalation.primary_vlm_arm.grants_explicitly("verification_primary")
        )
        if (
            claude is None
            or not claude.enabled
            or not (claude_role or arm_verifier or edit_arm_verifier)
        ):
            raise ValueError(
                "verification.provider_id claude requires claude.enabled and "
                "claude.roles.verification.enabled (or an enabled generation_pipeline with "
                "the primary VLM arm, or a correction profile whose arm window grants "
                "verification_primary in its own granted_roles)"
            )
        if claude_role and claude.escalation.primary_vlm_arm.declared:
            # The correction verifier (``claude.roles.verification``) is not counted in the arm
            # window, so one profile could spend outside the decision's grant through it while
            # the arm verifies inside it. One Claude verification route per profile: the
            # evaluation role stays refused whenever an arm window is declared.
            raise ValueError(
                f"{CLAUDE_VERIFIER_BESIDE_ARM_CODE}: a profile that declares the primary VLM "
                "arm cannot also enable claude.roles.verification beside "
                "verification.provider_id claude (correction would verify outside the arm "
                "window)"
            )
        if selection.model_id != claude.model_id:
            raise ValueError("verification.model_id must equal claude.model_id for claude")
        # The outer verifier deadline may not cut the Claude client's own deadline short.
        if selection.timeout_seconds < claude.request_timeout_seconds:
            raise ValueError(
                "verification.timeout_seconds cannot be below claude.request_timeout_seconds"
            )
        return self

    def _validate_openai_picture_verifier(
        self,
        selection: VerificationSettings,
        role: Literal["edit_verifier", "generation_verifier"],
    ) -> None:
        from .openai_vlm_settings import ROLE_CONTRACTS

        if selection.protocol != "observation_first_v1":
            raise ValueError(f"OpenAI {role} requires observation_first_v1")
        require_listed_verifier(PROVIDER_OPENAI, selection.attesting_providers)
        backend = bound_backend(self, role)
        block = self.openai_vlm
        vision = None if block is None else block.capability.vision
        image_count = ROLE_CONTRACTS[role].minimum_images
        if (
            self.policy.allow_cloud is not True
            or self.loopback_test_security is not None
            or block is None
            or vision is None
            or backend is None
            or backend.provider != PROVIDER_OPENAI
            or backend.model_id != selection.model_id
            or selection.model_id != block.model
            or not backend.capabilities.image_input
            or backend.capabilities.max_images < image_count
            or vision.max_images < image_count
            or selection.max_images < image_count
        ):
            raise ValueError(f"OpenAI {role} needs a matching vision backend and cloud policy")
        pipeline = self.generation_pipeline
        if role == "generation_verifier":
            if pipeline is None or not pipeline.enabled:
                raise ValueError("OpenAI generation_verifier needs enabled generation")
            needed = pipeline.verification_candidates(pipeline.n.upper_bound())
        else:
            assert self.correction is not None
            needed = self.execution.max_edit_rounds
            if (
                pipeline is not None
                and pipeline.enabled
                and pipeline.correction is not None
                and pipeline.correction.mode != "off"
            ):
                needed = max(needed, pipeline.correction.max_edit_rounds)
        if block.window.role_limits.get(role, 0) < needed or role not in block.window.role_limits:
            raise ValueError(f"OpenAI {role} allowance cannot hold the configured candidates")

    @property
    def named_generation_verification(self) -> VerificationSettings | None:
        pipeline = self.generation_pipeline
        return None if pipeline is None else pipeline.named_claude_verification

    @property
    def generation_verification(self) -> VerificationSettings:
        named = self.named_generation_verification
        if named is not None:
            return named
        backend = bound_backend(self, "generation_verifier")
        selection = self.verification
        if (
            self.correction is None
            or backend is None
            or (backend.provider, backend.model_id)
            == (
                selection.provider_id,
                selection.model_id,
            )
        ):
            return selection
        return VerificationSettings.model_validate(
            selection.model_dump(mode="python")
            | {"provider_id": backend.provider, "model_id": backend.model_id}
        )

    @model_validator(mode="after")
    def validate_managed_generation_binding(self) -> RuntimeSettings:
        # Every enabled registered generator is bound on its own; a disabled slot is skipped.
        for client in self.enabled_generation_clients():
            if client.runtime == "managed_weellm":
                self._validate_managed_generation_client(client)
        return self

    def _validate_managed_generation_client(self, client: GenerationClientSettings) -> None:
        from .flux2_editor import FLUX2_MODEL_ID, FLUX2_PROVIDER_ID, FLUX2_RUNTIME_REVISION
        from .qwen21_editor import (
            QWEN21_MODEL_ID,
            QWEN21_PROVIDER_ID,
            QWEN21_RUNTIME_REVISION,
        )

        listeners = [
            local
            for local in (self.editor.local, *self.editor.local_services.values())
            if local is not None
            and local.backend in WEELLM_EDITOR_BACKENDS
            and local.deployment_mode == "managed_local"
            and local.images_generations is not None
        ]
        if self.editor.local is not None and not listeners:
            raise ValueError("managed generation requires a managed Qwen or FLUX image listener")
        if not listeners:
            expected_identity = (
                {
                    "model": FLUX2_MODEL_ID,
                    "provider_id": FLUX2_PROVIDER_ID,
                    "model_revision": FLUX2_KLEIN_REVISION,
                    "runtime_revision": FLUX2_RUNTIME_REVISION,
                }
                if isinstance(client.request, FluxGenerationSettings)
                else {
                    "model": QWEN21_MODEL_ID,
                    "provider_id": QWEN21_PROVIDER_ID,
                    "model_revision": QWEN21_REVISION,
                    "runtime_revision": QWEN21_RUNTIME_REVISION,
                }
            )
            if client.identity != expected_identity:
                raise ValueError("managed generation identity differs from the selected policy")
        if listeners:
            matches = [local for local in listeners if local.base_url == client.base_url]
            if not matches:
                raise ValueError(
                    "managed generation client must bind one listener and its exact policy"
                )
            # Profiles may name the primary listener again under local_services.
            for listener in matches:
                expected_identity = (
                    {
                        "model": FLUX2_MODEL_ID,
                        "provider_id": FLUX2_PROVIDER_ID,
                        "model_revision": FLUX2_KLEIN_REVISION,
                        "runtime_revision": FLUX2_RUNTIME_REVISION,
                    }
                    if listener.backend == "flux2_klein_native_mask"
                    else {
                        "model": QWEN21_MODEL_ID,
                        "provider_id": QWEN21_PROVIDER_ID,
                        "model_revision": QWEN21_REVISION,
                        "runtime_revision": QWEN21_RUNTIME_REVISION,
                    }
                )
                if (
                    listener.backend == "flux2_klein_native_mask"
                    and listener.safetensors_package is not None
                ):
                    from .editor_safetensors import (
                        SAFETENSORS_PROVIDER_ID,
                        SAFETENSORS_RUNTIME_REVISION,
                        package_model_id,
                    )

                    expected_identity = {
                        "model": package_model_id(listener.backend, listener.safetensors_package),
                        "provider_id": SAFETENSORS_PROVIDER_ID,
                        "model_revision": FLUX2_KLEIN_REVISION,
                        "runtime_revision": SAFETENSORS_RUNTIME_REVISION,
                    }
                if client.identity != expected_identity:
                    raise ValueError("managed generation identity differs from the shared model")
                listener_policy = listener.images_generations
                assert listener_policy is not None
                if listener_policy.policy_digest() != client.request.policy_digest():
                    raise ValueError(
                        "managed generation client must bind one listener and its exact policy"
                    )

    @model_validator(mode="after")
    def validate_loopback_test_security(self) -> RuntimeSettings:
        if self.loopback_test_security is None:
            return self
        if self.service_profile not in SERVICE_PROFILE_KINDS:
            raise ValueError("loopback test security requires a standalone service profile")
        if (
            self.policy.allow_cloud
            or (self.editor.gemini is not None and self.editor.gemini.enabled)
            or (self.vlm_diagnostic is not None and self.vlm_diagnostic.enabled)
        ):
            raise ValueError("loopback test security excludes cloud providers and diagnostics")
        if (
            self.requirement_planner is not None
            and self.requirement_planner.planner_provider_id == PROVIDER_GEMINI
        ):
            raise ValueError("loopback test security excludes a Gemini planner backend")
        if any(route.backend == "gemini" for route in self.editor.services.values()):
            raise ValueError("loopback test security excludes Gemini editor routes")
        if self.model_setup is not None and (
            self.model_setup.download_missing
            or self.model_setup.allow_network
            or self.model_setup.hf_token_file is not None
        ):
            raise ValueError("loopback test security excludes model acquisition and HF tokens")

        listeners: list[object] = []
        if self.vision is not None and self.vision.service is not None:
            listeners.append(self.vision.service)
        if self.segmentation is not None and self.segmentation.service is not None:
            listeners.append(self.segmentation.service)
        for local in (self.editor.local, *self.editor.local_services.values()):
            if local is not None and local.service is not None:
                listeners.append(local.service)
        if self.knowledge is not None and self.service_profile == "knowledge":
            listeners.append(self.knowledge.api)
        if self.embedding is not None and self.service_profile == "embedding":
            listeners.append(self.embedding.api)
        if self.correction is not None:
            listeners.append(self.correction.service)
        if self.dino is not None:
            listeners.append(self.dino.api)
        if self.ocr is not None:
            listeners.append(self.ocr.api)
        for listener in listeners:
            if not getattr(listener, "enabled", True):
                continue
            if (
                getattr(listener, "bind_host", None) not in LOOPBACK_BIND_HOSTS
                or getattr(listener, "allow_remote_bind", None) is not False
                or getattr(listener, "proxy_headers_enabled", None) is not False
                or getattr(getattr(listener, "tls", None), "mode", None) != "service"
                or getattr(listener, "inbound_api_key_file", None) is None
            ):
                raise ValueError("loopback test listeners require loopback IP, service TLS and key")

        private_parts = (
            *(
                part.casefold()
                for part in PurePosixPath(self.loopback_test_security.credential_project_root).parts
            ),
            ".secrets",
        )
        for destination in _loopback_outbound_destinations(self):
            # A destination with an ``endpoints`` list is checked entry by entry.
            urls = (
                endpoint_urls(destination.endpoints)
                if hasattr(destination, "endpoints")
                else tuple(
                    url for url in (getattr(destination, "base_url", None),) if url is not None
                )
            )
            ca_file = getattr(destination, "tls_ca_bundle_file", None)
            for base_url in urls:
                _require_loopback_test_endpoint(
                    base_url,
                    key_file=getattr(destination, "service_api_key_file", None),
                    ca_file=ca_file,
                )
            if urls and ca_file is not None:
                ca_parts = tuple(
                    part.casefold() for part in PurePosixPath(ca_file.replace("\\", "/")).parts
                )
                if ca_parts[: len(private_parts)] == private_parts:
                    raise ValueError(
                        "loopback test CA bundle cannot be private credential material"
                    )
        return self

    @model_validator(mode="after")
    def validate_count_removal(self) -> RuntimeSettings:
        count = None if self.correction is None else self.correction.review.automatic_count_removal
        if count is None or not count.enabled:
            return self
        planner = self.requirement_planner
        if planner is None or planner.audit_protocol != "observation_first_v1":
            # F2 offers ``remove_count`` and selects instances only in the observation-first audit.
            raise ValueError("automatic_count_removal requires the observation_first_v1 audit")
        return self

    @model_validator(mode="after")
    def validate_audit_provider(self) -> RuntimeSettings:
        """Decision 555: the audit stage runs on exactly the provider the profile names.

        ``requirement_planner.audit_provider_id`` is the one key; the Claude ``audit`` role and the
        Gemini ``audit`` stage must be on exactly when it names that provider (a granted role must
        be used, a used role must be granted). A cloud audit needs its block enabled, the cloud
        policy, and room for at least one audit of the configured protocol.
        """

        planner = self.requirement_planner
        claude = self.claude
        block = self.gemini_vlm
        claude_role = claude is not None and claude.roles.audit.enabled
        gemini_stage = block is not None and GEMINI_AUDIT_STAGE in block.stages
        if planner is None:
            if claude_role or gemini_stage:
                raise ValueError("an audit provider role requires requirement_planner")
            return self
        provider = planner.audit_provider_id
        if claude_role != (provider == PROVIDER_CLAUDE):
            raise ValueError(
                "claude.roles.audit.enabled exactly when requirement_planner.audit_provider_id "
                "is claude"
            )
        if gemini_stage != (provider == PROVIDER_GEMINI):
            raise ValueError(
                "gemini_vlm.stages lists audit exactly when requirement_planner.audit_provider_id "
                "is gemini"
            )
        if provider == PROVIDER_LOCAL:
            return self
        if self.policy.allow_cloud is not True:
            raise ValueError(f"a {provider} audit requires policy.allow_cloud")
        if provider == PROVIDER_OPENAI:
            openai = self.openai_vlm
            backend = bound_backend(self, "audit")
            if (
                openai is None
                or backend is None
                or backend.provider != provider
                or backend.model_id != openai.model
                or not openai.credential_required
                or not openai.base_url.startswith("https://")
                or self.loopback_test_security is not None
                or not planner.enabled
                or planner.audit_protocol != "observation_first_v1"
                or openai.capability.vision is None
                or backend.capabilities.max_images < 1
            ):
                raise ValueError(
                    "OpenAI audit requires its cloud window, role binding and image capability"
                )
            needed = self._openai_audit_calls(planner)
            if openai.window.role_limits.get("audit", 0) < needed:
                raise ValueError(
                    "openai_vlm.window.role_limits.audit cannot hold one audit of the configured "
                    f"protocol and placement mode ({needed} calls)"
                )
            return self
        minimum = self._audit_scheduled_calls(planner)
        if provider == PROVIDER_CLAUDE:
            assert claude is not None
            if not claude.enabled or not planner.enabled:
                raise ValueError("a claude audit requires claude.enabled and the planner")
            # Named edits admit only registered slots. Their exact weighted capacity is
            # checked when the pinned manifest is resolved.
            needed_attempts = (
                minimum * claude.attempts_per_call
                if self.named_edit_verification is None
                else self._audit_call_minimum(planner)
            )
            if not fits_within(needed_attempts, claude.ledger.role_limits.audit):
                raise ValueError(
                    "claude.ledger.role_limits.audit cannot hold one audit of the configured "
                    f"protocol ({needed_attempts} attempts required)"
                )
            return self
        assert block is not None
        if not block.enabled or block.images is None or self.correction is None:
            raise ValueError(
                "a gemini audit requires an enabled gemini_vlm with images and a correction profile"
            )
        verifier_calls = 1 if "edit_verifier" in block.stages else 0
        planner_calls = 0 if block.edit_planner is None else 1 + block.edit_planner.repair_attempts
        needed_per_job = minimum + verifier_calls + planner_calls
        if not fits_within(minimum, block.stage_limits[GEMINI_AUDIT_STAGE]) or not fits_within(
            needed_per_job, block.max_calls_per_job
        ):
            raise ValueError(
                "gemini_vlm audit limits cannot hold one audit of the configured protocol "
                f"({minimum} calls) beside the other edit stages of the job"
            )
        # The window caps every stage together: it must hold at least one audit of the protocol.
        if not fits_within(minimum, block.window.max_window_calls):
            raise ValueError(
                "gemini_vlm.window.max_window_calls cannot hold one audit of the configured "
                f"protocol ({minimum} calls)"
            )
        return self

    @model_validator(mode="after")
    def validate_reference_admission(self) -> RuntimeSettings:
        """C11 e1 (R-261, S25): refuse automatic references that can never admit a keyword.

        Under ``language_fields.mode: required`` a trusted generation keyword needs a listed
        authority identity and the second reader's ``affirmed``
        (``generation_keywords.admitted``), so generation retrieval ``auto`` with an empty
        ``authority`` or ``reviewed_second_reader.mode`` not ``judge`` sends no reference for any
        prompt. A correction keyword under ``negation_judgement.mode: ledger`` needs a listed
        identity (``polarity_authority.checked_item_ok``); under ``vlm`` the judge decides. With
        ``language_fields.mode: off`` the ledger carries no field record, so no requirement's
        polarity binds (``polarity_authority.requirement_polarity_scope`` is ``None``) and the
        trusted second reader is never asked: neither path admits a keyword. The only correction
        admission left is the labelled frozen-bundle reuse (``frozen_reuse_unproven_negation:
        allow``, decision 683). One rule refuses every such shape (silent zero-reference jobs).
        """

        planner = self.requirement_planner
        if planner is None:
            return self
        fields = planner.language_fields
        required = fields.mode == "required"
        # C11 fix D: ``polarity_authority`` grants authority only to the ledger producer's exact
        # ``(provider, model)``, so an entry naming no configured planner identity admits nothing
        # (every requirement is ``identity_unlisted``). Listing is checked, never just non-empty.
        identities = self._configured_planner_identities()
        # C11 producer check (decision 700): authority counts per job only when every planner
        # attempt of the job's ledger is the one listed identity (``segment_authority``). The
        # bound planner backend (decision 1011) is the only producer of a job's ledger, so an
        # identity that is not that backend (a declared arm or a non-member) can never be the
        # only producer of any job: it is refused here instead of loading as a silent
        # zero-reference profile.
        primary = _planner_identity(self)
        for item in fields.authority:
            entry = (item.provider_id, item.model)
            if entry != primary:
                members = ", ".join(f"{provider}/{model}" for provider, model in sorted(identities))
                raise ValueError(
                    "requirement_planner.language_fields.authority lists "
                    f"{entry[0]}/{entry[1]}, which is not the planner backend's producer "
                    f"(planner backend: {'/'.join(primary) if primary else 'not derivable'}; "
                    f"configured producers: {members or 'none'}); a job's ledger is written by "
                    "the planner backend, so any other listed identity is never the only "
                    "producer and would admit nothing"
                )
        listed = any((item.provider_id, item.model) in identities for item in fields.authority)
        pipeline = self.generation_pipeline
        if (
            pipeline is not None
            and pipeline.retrieval.mode == "auto"
            and not (required and listed and fields.reviewed_second_reader.mode == "judge")
        ):
            raise ValueError(
                "generation_pipeline.retrieval.mode auto can never admit a keyword unless "
                "requirement_planner.language_fields.mode is required, language_fields."
                "authority lists a configured planner identity and reviewed_second_reader.mode "
                "is judge"
            )
        references = None if self.correction is None else self.correction.references
        if (
            references is not None
            and references.mode == "auto"
            and references.frozen_reuse_unproven_negation == "refuse"
            and not (required and (references.negation_judgement.mode == "vlm" or listed))
        ):
            raise ValueError(
                "correction.references.mode auto with frozen_reuse_unproven_negation refuse can "
                "never admit a keyword unless requirement_planner.language_fields.mode is "
                "required and negation_judgement.mode is vlm or language_fields.authority "
                "lists a configured planner identity"
            )
        if (
            references is not None
            and references.mode == "auto"
            and references.negation_judgement.mode == "ledger"
            and fields.authority
        ):
            # Decisions 697, 706: under ``ledger`` a keyword is admitted on the planner's checked
            # item alone (``polarity_authority``: the reader is assumed to affirm); that role
            # admitted an excluded entity in the 691 measurement, so no listed authority may
            # reach the edit path until the ``vlm`` judge or a reader decides it.
            raise ValueError(
                "correction.references.mode auto with negation_judgement.mode ledger admits a "
                "keyword on the planner's checked item alone, so language_fields.authority must "
                "be empty there (edit C11 stays blocking; use negation_judgement.mode vlm or "
                "second_reader)"
            )
        if (
            references is not None
            and references.mode == "auto"
            and references.negation_judgement.mode == "second_reader"
        ):
            self._validate_edit_second_reader(references, required=required, listed=listed)
        return self

    def _validate_edit_second_reader(
        self, references: CorrectionReferenceSettings, *, required: bool, listed: bool
    ) -> None:
        """Decision 712: the edit second reader admits only what generation admits.

        A keyword needs the planner's checked item and the reviewed second reader's ``affirmed``,
        so the planner must be ``required`` with a listed authority and the reader must be a
        ``judge`` (the stricter generation form, never the ``ledger`` or ``vlm`` one). Nothing
        else may decide: no Gemini judge (two judges), no merged step (it replaces the judge),
        no frozen reuse of an unaffirmed keyword, and no split budget (a sub-span has no checked
        planner item). Each refusal names its setting; none is clamped.
        """

        planner = self.requirement_planner
        assert planner is not None
        fields = planner.language_fields
        if not (required and listed and fields.reviewed_second_reader.mode == "judge"):
            raise ValueError(
                "correction.references.negation_judgement.mode second_reader needs "
                "requirement_planner.language_fields.mode required, an authority entry that "
                "lists a configured planner identity and reviewed_second_reader.mode judge"
            )
        if fields.reviewed_second_reader.max_calls_per_job != 1:
            # The edit stage makes exactly one reader call per job (a split re-judge is refused),
            # so any other value would be accepted and silently ignored (decision 315).
            raise ValueError(
                "correction.references.negation_judgement.mode second_reader makes one reader "
                "call per edit job: requirement_planner.language_fields.reviewed_second_reader."
                "max_calls_per_job must be 1 (a split re-judge is refused here)"
            )
        if references.judge_provider_id != PROVIDER_LOCAL:
            raise ValueError(
                "correction.references.negation_judgement.mode second_reader is refused beside "
                "a cloud reference judge (judge_provider_id): two judges never both decide"
            )
        if references.frozen_reuse_unproven_negation != "refuse":
            raise ValueError(
                "correction.references.negation_judgement.mode second_reader needs "
                "frozen_reuse_unproven_negation refuse (a keyword the reader did not affirm is "
                "never requested)"
            )
        if self.merged_vlm is not None and self.merged_vlm.mode == "on":
            raise ValueError(
                "merged_vlm.mode on replaces the negation judge: it is refused beside "
                "correction.references.negation_judgement.mode second_reader"
            )
        if (fields.mixed_span_repair_max_calls or 0) > 0:
            raise ValueError(
                "language_fields.mixed_span_repair_max_calls must be 0 with "
                "correction.references.negation_judgement.mode second_reader (a sub-span is not "
                "a checked planner item and its re-judge would be a second paid call)"
            )

    def _configured_planner_identities(self) -> frozenset[tuple[str, str]]:
        """Every ``(provider, model)`` a configured planner writes into a ledger's sources.

        The planner backend (decision 1011): ``local`` is the local planner descriptor's model,
        ``claude`` is ``claude.model_id``, ``gemini`` is the Gemini planner model; a declared
        Haiku primary VLM arm (decision 412) plans as ``claude.model_id``. An identity that
        cannot be derived is left out, so nothing can match it (fail closed).
        """

        planner = self.requirement_planner
        if planner is None:
            return frozenset()
        claude = self.claude
        found: set[tuple[str, str]] = set()
        member = _planner_identity(self)
        if member is not None:
            found.add(member)
        arm = None if claude is None else claude.escalation.primary_vlm_arm
        if claude is not None and arm is not None and arm.declared:
            found.add((PROVIDER_CLAUDE, claude.model_id))
        return frozenset(found)

    @model_validator(mode="after")
    def validate_mixed_span_repair_route(self) -> RuntimeSettings:
        """C11 fix E: a split budget above 0 needs the re-judge of a path that reads it.

        Generation (``retrieval.mode: auto``) re-judges with the second reader, so it needs
        ``reviewed_second_reader.mode: judge`` with ``max_calls_per_job`` of at least 2 (the
        first reading and the re-judge). The edit path (``correction.references.mode: auto``)
        re-judges with ``references.negation_judgement``, so it needs ``mode: vlm`` and never
        reads the second reader's cap. A budget no configured path reads is an ignored setting
        (decision 315) and is refused too.
        """

        planner = self.requirement_planner
        fields = None if planner is None else planner.language_fields
        if fields is None or (fields.mixed_span_repair_max_calls or 0) == 0:
            return self
        pipeline = self.generation_pipeline
        references = None if self.correction is None else self.correction.references
        generation = pipeline is not None and pipeline.retrieval.mode == "auto"
        edit = references is not None and references.mode == "auto"
        reader = fields.reviewed_second_reader
        if generation and (reader.mode != "judge" or (reader.max_calls_per_job or 0) < 2):
            raise ValueError(
                "language_fields.mixed_span_repair_max_calls above 0 with generation_pipeline."
                "retrieval.mode auto needs reviewed_second_reader.mode judge with "
                "max_calls_per_job of at least 2"
            )
        if edit and references is not None and references.negation_judgement.mode != "vlm":
            raise ValueError(
                "language_fields.mixed_span_repair_max_calls above 0 with correction.references."
                "mode auto needs references.negation_judgement.mode vlm (the edit re-judge)"
            )
        if not (generation or edit):
            raise ValueError(
                "language_fields.mixed_span_repair_max_calls above 0 needs generation_pipeline."
                "retrieval.mode auto or correction.references.mode auto (no path reads it)"
            )
        return self

    def _validate_openai_readers(self, fields: LanguageFieldsSettings) -> int:
        if fields.image_reader.provider_id == PROVIDER_OPENAI:
            raise ValueError("image_reader has no OpenAI adapter")
        reviewed = fields.reviewed_second_reader
        model_text = fields.model_text_reader
        demands: dict[
            OpenAIRole, tuple[ReviewedSecondReaderSettings | ImageReaderSettings, int, int]
        ]
        demands = {
            REVIEWED_READER_STAGE: (reviewed, reviewed.max_calls_per_job or 0, 0),
            MODEL_TEXT_READER_STAGE: (
                model_text,
                model_text.max_calls,
                model_text.max_unbound_rereads,
            ),
        }
        block = self.openai_vlm
        rereads = 0
        for role, (reader, primary, reread) in demands.items():
            if reader.provider_id != PROVIDER_OPENAI:
                continue
            backend = bound_backend(self, role)
            if (
                reader.mode != "judge"
                or reader.role != role
                or block is None
                or not block.credential_required
                or not block.base_url.startswith("https://")
                or backend is None
                or backend.provider != PROVIDER_OPENAI
                or self.policy.allow_cloud is not True
                or self.loopback_test_security is not None
                or self.named_edit_verification is not None
            ):
                raise ValueError("OpenAI reader needs an explicit role, binding and cloud grant")
            # Generation and its linked edit can each consume the full stage allowance.
            if block.window.role_limits.get(role) != 2 * (primary + reread):
                raise ValueError("OpenAI reader role cap must match the two linked legs")
            rereads += 2 * reread
        return rereads

    @model_validator(mode="after")
    def validate_cloud_readers(self) -> RuntimeSettings:
        """Decision 589: a cloud reader runs on its provider's own ``reader`` role or stage.

        ``claude.roles.reader`` is on exactly when an enabled reader of ``language_fields`` names
        ``claude`` and ``gemini_vlm.stages`` lists ``reader`` exactly when one names ``gemini``
        (a granted window must be used, a used reader must have its window); neither depends on
        the audit provider. A cloud reader needs the cloud policy and its window must hold one
        request's calls (the reviewed fork asks once, the image reader up to ``max_calls``).
        """

        planner = self.requirement_planner
        fields = None if planner is None else planner.language_fields
        single_shot_calls = 0 if fields is None else self._validate_openai_readers(fields)
        if self.openai_vlm is not None:
            block = self.openai_vlm
            logical_calls = sum(block.window.role_limits.values())
            # The linked legs share one parent cap. Unbound rereads send once.
            attempts = logical_calls + (logical_calls - single_shot_calls) * block.max_retries
            if attempts > block.window.max_calls_per_job:
                raise ValueError(
                    "OpenAI job cap must cover combined role allowances and retries "
                    "(linked planning and selection, linked reader attempts, audit and enhancement)"
                )
        if planner is not None and planner.count_verdict.route == "reader":
            count_reader = planner.language_fields.reviewed_second_reader
            if (
                planner.wire_revision != "v16"
                or (self.merged_vlm is not None and self.merged_vlm.mode == "on")
                or count_reader.mode != "judge"
                or count_reader.provider_id != PROVIDER_CLAUDE
                or self.claude is None
                or not self.claude.roles.reader.enabled
            ):
                raise ValueError(
                    "planner_count_reader_unavailable: count_verdict.route reader requires "
                    "standalone v16 and an enabled Claude reviewed_second_reader"
                )
        calls: dict[str, int] = {}
        if fields is not None:
            for reader, per_request in (
                (fields.reviewed_second_reader, 1),
                (fields.image_reader, fields.image_reader.max_total_calls),
                (fields.model_text_reader, fields.model_text_reader.max_total_calls),
            ):
                if reader.mode == "judge":
                    calls[reader.provider_id] = calls.get(reader.provider_id, 0) + per_request
        knowledge = self.knowledge
        store_uses_claude = False
        if knowledge is not None:
            store_reader = knowledge.index.transfer_reader
            verification_model = knowledge.index.verification_reader_model_id
            if verification_model is not None and (
                self.service_profile != "knowledge"
                or not knowledge.enabled
                or not knowledge.api.enable_index
                or "policy" not in self.model_fields_set
                or self.policy.allow_cloud
                or store_reader.mode != "judge"
                or store_reader.provider_id != PROVIDER_LOCAL
            ):
                raise ValueError(
                    "knowledge.index.verification_reader_model_id requires an enabled standalone "
                    "knowledge index, policy.allow_cloud=false and a local judge transfer_reader"
                )
            if (
                self.service_profile == "knowledge"
                and store_reader.mode == "judge"
                and store_reader.provider_id == PROVIDER_LOCAL
                and verification_model is None
            ):
                raise ValueError(
                    "knowledge.index.verification_reader_model_id is required for a standalone "
                    "local judge transfer_reader"
                )
            if store_reader.mode == "judge":
                store_uses_claude = store_reader.provider_id == PROVIDER_CLAUDE
                # A store build and a correction job are separate budget scopes, not one job.
                calls[store_reader.provider_id] = max(
                    calls.get(store_reader.provider_id, 0), store_reader.max_calls
                )
            if fields is not None and fields.model_text_reader.mode == "judge":
                if fields.model_text_reader.provider_id == PROVIDER_OPENAI:
                    matches = store_reader.mode == "off"
                else:
                    assert planner is not None
                    matches = store_reader == StoreTransferReaderSettings.from_consumer(
                        fields.model_text_reader, max_envelope_bytes=planner.max_response_bytes
                    )
                if not matches:
                    raise ValueError(
                        "knowledge.index.transfer_reader must match "
                        "the active consumer reader policy"
                    )
        claude = self.claude
        named_reader_window = claude is not None and claude.ledger.reader_window is not None
        if store_uses_claude != named_reader_window:
            raise ValueError(
                "a Claude store transfer reader requires an explicit claude.ledger.reader_window"
            )
        if store_uses_claude and (
            (fields is not None and fields.model_text_reader.mode != "judge")
            or (fields is None and self.service_profile != "knowledge")
        ):
            raise ValueError(
                "a Claude store transfer consumer requires its model_text_reader judge"
            )
        claude_role = claude is not None and claude.roles.reader.enabled
        if claude_role != (PROVIDER_CLAUDE in calls):
            raise ValueError(
                "claude.roles.reader.enabled exactly when a language_fields reader names claude"
            )
        self._require_gemini_stage_listed_exactly(
            GEMINI_READER_STAGE,
            used=PROVIDER_GEMINI in calls,
            subject="a language_fields reader",
        )
        if claude_role:
            assert claude is not None
            if self.policy.allow_cloud is not True:
                raise ValueError("a claude language_fields reader requires policy.allow_cloud")
            needed = calls[PROVIDER_CLAUDE] * claude.attempts_per_call
            # An enabled role already implies ``claude.enabled`` (ClaudeSettings refuses otherwise).
            reader_ceiling = (
                claude.escalation.budget.max_calls_per_job
                if claude.escalation.primary_vlm_arm.standalone
                else claude.ledger.role_limits.reader
            )
            if not fits_within(needed, reader_ceiling):
                raise ValueError(
                    "claude.ledger.role_limits.reader cannot hold one request of the claude "
                    f"language_fields readers ({needed} calls with sdk_max_retries)"
                )
        if PROVIDER_GEMINI in calls:
            self._require_gemini_window(
                GEMINI_READER_STAGE,
                subject="a gemini language_fields reader",
                images=0,
                job_cap=calls[PROVIDER_GEMINI],
            )
        return self

    @model_validator(mode="after")
    def validate_enhancement_provider(self) -> RuntimeSettings:
        """Decision 555 (1A): the prompt enhancer runs on exactly the provider the profile names.

        ``vlm.enhancement.provider_id`` is the one key; the Gemini ``prompt_enhancement`` stage is
        listed exactly when it names ``gemini``. The Gemini rewrite can carry reference images
        within the window's limits. Ledger extraction uses text only. Gemini enhancement needs
        cloud permission, a mode that calls the model, and capacity for both calls. It is mutually
        exclusive with Claude rewrite escalation and Claude ledger recheck.
        """

        selection = self.vlm
        block = self.gemini_vlm
        gemini_stage = block is not None and GEMINI_ENHANCEMENT_STAGE in block.stages
        if selection is None:
            if gemini_stage:
                raise ValueError("a gemini prompt_enhancement stage requires the vlm selection")
            return self
        provider = selection.enhancement.provider_id
        if gemini_stage != (provider == PROVIDER_GEMINI):
            raise ValueError(
                "gemini_vlm.stages lists prompt_enhancement exactly when "
                "vlm.enhancement.provider_id is gemini"
            )
        pipeline = self.generation_pipeline
        rewrites = selection.enhancement.mode == "vlm" or (
            pipeline is not None and pipeline.enhancement.mode in {"vlm", "caller_or_vlm"}
        )
        check = selection.enhancement.same_intent
        if check.enabled:
            if not rewrites:
                raise ValueError("vlm.enhancement.same_intent needs an enabled rewrite mode")
            if not verifier_may_attest(provider, self.verification.attesting_providers):
                raise ValueError(
                    "vlm.enhancement.same_intent provider must be in "
                    "verification.attesting_providers"
                )
            if (
                pipeline is not None
                and pipeline.enhancement.mode in {"vlm", "caller_or_vlm"}
                and self.merged_vlm is not None
                and self.merged_vlm.mode == "on"
            ):
                raise ValueError("vlm.enhancement.same_intent needs the direct enhancer route")
        needed = ENHANCER_REWRITE_CALLS + (
            check.max_calls_per_job if check.enabled else ENHANCER_LEDGER_CALLS
        )
        if (
            provider != PROVIDER_CLAUDE
            and rewrites
            and selection.enhancement.rewrite_max_output_tokens is None
        ):
            # Decision 755 (D4): the rewrite bound is a required profile value on every route.
            raise ValueError(
                "vlm.enhancement.rewrite_max_output_tokens is required when the "
                f"{provider} enhancer rewrites a prompt"
            )
        if provider == PROVIDER_CLAUDE:
            self._validate_claude_primary_rewrite()
            return self
        if provider == PROVIDER_OPENAI:
            openai = self.openai_vlm
            role = selection.enhancement
            backend = bound_backend(self, "prompt_enhancement")
            generation = None if pipeline is None else pipeline.enhancement
            references = (
                generation.max_reference_images
                if generation is not None and generation.mode in {"vlm", "caller_or_vlm"}
                else 0
            )
            if (
                openai is None
                or backend is None
                or backend.provider != provider
                or backend.model_id != openai.model
                or not openai.credential_required
                or not openai.base_url.startswith("https://")
                or self.loopback_test_security is not None
                or self.policy.allow_cloud is not True
                or not rewrites
                or self.requirement_planner is None
                or not self.requirement_planner.enabled
                or check.enabled
                or role.verify_caller_supplied
                or (
                    generation is not None
                    and (generation.verify_caller_supplied or generation.untrusted_ledger != "skip")
                )
                or (self.merged_vlm is not None and self.merged_vlm.mode == "on")
                or role.rewrite_max_output_tokens is None
                or role.max_output_tokens > openai.max_output_tokens
                or openai.window.role_limits.get("prompt_enhancement", 0) < needed
                or backend.capabilities.max_images < references
                or (references and openai.capability.vision is None)
            ):
                raise ValueError(
                    "OpenAI enhancement requires its named direct trusted-ledger window"
                )
            return self
        if provider != PROVIDER_GEMINI:
            return self
        assert block is not None
        if not block.enabled or self.policy.allow_cloud is not True:
            raise ValueError(
                "a gemini prompt enhancement requires an enabled gemini_vlm and policy.allow_cloud"
            )
        role = selection.enhancement
        modes = [role.mode == "vlm" or role.verify_caller_supplied]
        if pipeline is not None:
            enhancement = pipeline.enhancement
            modes.append(
                enhancement.mode in {"vlm", "caller_or_vlm"} or enhancement.verify_caller_supplied
            )
            if enhancement.max_reference_images != 0:
                # Decision 755 (C7): the rewrite carries the references; the window must send
                # images and have room for every one a call can carry (no silent text-only call).
                self._require_gemini_window(
                    GEMINI_ENHANCEMENT_STAGE,
                    subject="a gemini prompt enhancement with reference images",
                    images=enhancement.max_reference_images,
                    job_cap=needed,
                )
        if not any(modes):
            raise ValueError(
                "a gemini prompt enhancement needs an enhancement mode that calls the model"
            )
        bound = role.rewrite_max_output_tokens
        if bound is not None and bound > block.max_output_tokens:
            raise ValueError(
                "vlm.enhancement.rewrite_max_output_tokens exceeds gemini_vlm.max_output_tokens"
            )
        if check.enabled:
            if check.max_output_tokens > block.max_output_tokens:
                raise ValueError("same-intent output cap exceeds gemini_vlm.max_output_tokens")
            if not fits_within(needed, block.max_calls_per_day):
                raise ValueError(
                    "gemini_vlm day capacity cannot hold the same-intent rewrite check"
                )
        if (
            not fits_within(needed, block.stage_limits[GEMINI_ENHANCEMENT_STAGE])
            or not fits_within(needed, block.max_calls_per_job)
            or not fits_within(needed, block.window.max_window_calls)
        ):
            raise ValueError(
                "gemini_vlm limits cannot hold one prompt enhancement "
                f"({needed} calls including the configured check)"
            )
        return self

    def _validate_claude_primary_rewrite(self) -> None:
        """Decision 755 (C3): the named-window Claude rewrite is the enhancer's one author.

        It needs the cloud policy, an enabled Claude profile whose named grant lists the rewrite
        role, and a generation enhancement that calls the model; the decision-236 rewrite
        escalation and the Claude ledger recheck are refused beside it (no second author, no
        recheck, no local fallback).
        """

        claude = self.claude
        grant = None if claude is None else claude.escalation.named_primary_roles
        if (
            claude is None
            or not claude.enabled
            or self.policy.allow_cloud is not True
            or grant is None
            or not grant.grants(CLAUDE_PRIMARY_REWRITE_ROLE)
        ):
            raise ValueError(
                "vlm.enhancement.provider_id claude requires policy.allow_cloud, an enabled "
                "claude profile and claude.escalation.named_primary_roles granting "
                "prompt_enhancement_primary"
            )
        pipeline = self.generation_pipeline
        if pipeline is None or not (
            pipeline.enhancement.mode in {"vlm", "caller_or_vlm"}
            or pipeline.enhancement.verify_caller_supplied
        ):
            raise ValueError(
                "a claude primary rewrite needs a generation enhancement mode that calls the model"
            )
        assert self.vlm is not None and grant.rewrite_max_calls_per_job is not None
        check = self.vlm.enhancement.same_intent
        if not check.enabled:
            raise ValueError("a claude primary rewrite requires vlm.enhancement.same_intent")
        if check.max_output_tokens > claude.max_output_tokens:
            raise ValueError("same-intent output cap exceeds claude.max_output_tokens")
        rewrite_calls = (
            grant.rewrite_max_calls_per_job + check.max_calls_per_job
        ) * claude.attempts_per_call
        reference = pipeline.retrieval.reference_verification
        followups = (
            reference.max_calls_per_job
            if reference.mode == "on" and reference.provider_id == PROVIDER_CLAUDE
            else 0
        )
        if followups is None:
            raise ValueError("named Claude reference verification requires a finite job cap")
        total = rewrite_calls + followups + (grant.concept_select_max_calls_per_job or 0)
        limits = claude.ledger.named_escalation_role_limits
        budget = claude.escalation.budget
        if (
            limits is None
            or not fits_within(rewrite_calls, limits.ceiling(CLAUDE_PRIMARY_REWRITE_ROLE))
            or not all(
                fits_within(total, cap)
                for cap in (
                    claude.ledger.max_successful_calls,
                    budget.max_calls_per_job,
                    budget.max_calls_per_day,
                    budget.max_calls_per_key_per_day,
                )
            )
        ):
            raise ValueError(
                "claude named window capacity cannot hold rewrite and same-intent check "
                "with configured retrieval follow-ups"
            )

    @model_validator(mode="after")
    def validate_judge_provider(self) -> RuntimeSettings:
        """Decision 555 (1A): the auto-reference judges run on the provider the profile names.

        ``correction.references.judge_provider_id`` is the one key for the audit and negation
        planning judges. The Gemini ``reference_judge`` stage is listed exactly when it names
        ``gemini``. A cloud judge sends the source and the retrieved reference images to a third
        party, so it needs the cloud policy and image transport, and the limits must hold one
        audit and (in negation mode ``vlm``) the negation call. Generation retrieval freezes
        ``local`` bundles only, so a cloud judge is refused beside it (the references' rights
        would not clear a third party).
        """

        correction = self.correction
        references = None if correction is None else correction.references
        block = self.gemini_vlm
        gemini_stage = block is not None and GEMINI_REFERENCE_JUDGE_STAGE in block.stages
        if references is None:
            if gemini_stage:
                raise ValueError("a gemini reference_judge stage requires correction.references")
            return self
        provider = references.judge_provider_id
        if gemini_stage != (provider == PROVIDER_GEMINI):
            raise ValueError(
                "gemini_vlm.stages lists reference_judge exactly when "
                "correction.references.judge_provider_id is gemini"
            )
        if provider == PROVIDER_LOCAL:
            return self
        if provider != PROVIDER_GEMINI:
            raise ValueError(
                f"correction.references.judge_provider_id {provider} is not available yet"
            )
        assert block is not None
        if (
            not block.enabled
            or block.images is None
            or self.policy.allow_cloud is not True
            or references.mode != "auto"
        ):
            raise ValueError(
                "a gemini reference judge requires references mode auto, an enabled gemini_vlm "
                "with images and policy.allow_cloud"
            )
        if not block.send_images or block.images.max_images_per_call < JUDGE_CALL_MIN_IMAGES:
            raise ValueError(
                "a gemini reference judge needs gemini_vlm.send_images and room for the source "
                "and one reference image in one call"
            )
        pipeline = self.generation_pipeline
        if pipeline is not None and pipeline.retrieval.mode != "off":
            raise ValueError(
                "a cloud reference judge is refused beside generation retrieval "
                "(generation bundles are frozen for a local destination only)"
            )
        # Protocol-bound: one audit call and, in negation mode vlm, the one negation call. More
        # keyword groups spend the request's extra-call allowance. The identity judgement is not a
        # planning judge: it runs on the route's own visual verifier.
        needed = 1 + (1 if references.negation_judgement.mode == "vlm" else 0)
        if (
            not fits_within(needed, block.stage_limits[GEMINI_REFERENCE_JUDGE_STAGE])
            or not fits_within(needed, block.max_calls_per_job)
            or not fits_within(needed, block.window.max_window_calls)
            or not fits_within(needed, references.judge_max_calls_per_job)
        ):
            raise ValueError(
                "gemini_vlm limits and correction.references.judge_max_calls_per_job cannot "
                "hold one reference judgement "
                f"({needed} calls: one audit and the configured negation judgement)"
            )
        return self

    @model_validator(mode="after")
    def validate_placement_planning(self) -> RuntimeSettings:
        placement = self.placement_planning
        automatic_add = None if self.correction is None else self.correction.review.automatic_add
        if automatic_add is not None and self.correction is not None:
            unknown = set(automatic_add.placement_mode_by_route).difference(self.editor.services)
            if unknown:
                raise ValueError(
                    "automatic ADD placement_mode_by_route names an unknown editor route: "
                    f"{sorted(unknown)}"
                )
            block = automatic_add.editor_placed
            if (
                block is not None
                and block.timeout_seconds > self.correction.service.candidate_timeout_seconds
            ):
                # Checked whenever the block exists: a mapped route that is not primary
                # today becomes primary by reordering, and must not carry an unusable deadline.
                raise ValueError(
                    "automatic ADD editor_placed timeout cannot exceed the candidate timeout"
                )
            self._validate_post_edit_verifiers(automatic_add.post_edit_verification)
        editor_placed_mode = self.correction is not None and self.correction.editor_placed_mode
        if automatic_add is not None and editor_placed_mode:
            self._validate_editor_placed(automatic_add)
        elif automatic_add is not None and automatic_add.enabled:
            if placement is None or not placement.enabled:
                raise ValueError("automatic ADD placement requires enabled placement planning")
            if (
                automatic_add.min_area_fraction < placement.min_box_area_fraction
                or automatic_add.max_area_fraction > placement.max_box_area_fraction
            ):
                raise ValueError(
                    "automatic ADD area bounds must stay inside the placement_planning bounds"
                )
            if (
                automatic_add.placement_fallback == "replan"
                and self.correction is not None
                and len(self.correction.candidate_policy.route_chain) < 2
            ):
                # Pre-mortem 6.2C: a re-plan needs a route to re-plan for.
                raise ValueError(
                    "automatic ADD placement_fallback replan requires a fallback route"
                )
            references = None if self.correction is None else self.correction.references
            batching = None if self.correction is None else self.correction.edit_batching
            # A plan with more kinds than ``multipass.max_passes`` (sized by the candidate
            # deadline) refuses at run time as ``multipass_pass_limit_exceeded``. With
            # ``correction.edit_batching`` (decision 301d) its sequential mode owns the
            # passes and their budget instead.
            if (
                automatic_add.multi_kind_mode == "sequential"
                and batching is None
                and (references is None or not references.multipass.enabled)
            ):
                raise ValueError(
                    "automatic ADD sequential multi-kind mode requires enabled "
                    "correction.references.multipass"
                )
        # A declared placement_semantic_guard stays inert while placement is off: no
        # proposal exists for it to qualify, so disabling placement keeps the guard block.
        if placement is None or not placement.enabled:
            return self
        planner = self.requirement_planner
        if planner is None or planner.audit_protocol != "observation_first_v1":
            raise ValueError("placement planning requires the observation-first Qwen audit")
        audit_backend = bound_backend(self, "audit")
        placement_vision = (
            self.local_verifier_vision("audit")
            if audit_backend is not None and audit_backend.provider == PROVIDER_LOCAL
            else self.vision
        )
        if (
            placement_vision is not None
            and placement.request_timeout_seconds > placement_vision.request_timeout_seconds
        ):
            raise ValueError("placement call timeout cannot exceed the vision request timeout")
        correction = self.correction
        if correction is not None:
            # One placement call and its repairs at the full per-call timeout must fit the
            # correction planning stage strictly: the runtime admits a call only while
            # ``elapsed + worst case`` stays within the stage budget (``audit_service``
            # ``_place_missing_objects``), so a worst case equal to the stage deadline is never
            # admitted once any time has passed. Human F4 spends one call per kind
            # (``max_placements_per_audit``); an automatic plan may spend more, each admitted
            # only while it fits this stage deadline (Q4) and otherwise refused as
            # ``placement_deadline_exceeded``.
            worst_case = (
                placement.max_placements_per_audit
                * (1 + placement.max_schema_repairs)
                * placement.request_timeout_seconds
            )
            if worst_case >= correction.service.planning_timeout_seconds:
                raise ValueError(
                    "placement worst-case call time must stay below the correction planning "
                    "stage deadline"
                )
        return self

    def _validate_post_edit_verifiers(self, block: PostEditVerificationSettings) -> None:
        """Decision 502: a listed verifier is never the placement (planner role) model.

        The merged author or audit placement backend makes the placement call, so a list entry
        equal to its model could never attest; naming it is refused at load. A profile without
        a configured placement backend cannot place and skips the check.

        Under a declared primary VLM arm the merged call is the placement call and it goes to the
        arm's model (``claude.model_id``), not to the local planner role the arm switches off, so
        the arm model is the placer a listed verifier must differ from (decisions 502, 526). The
        four byte-pinned legacy windows (412, 429, 439, 451) keep the shipped stacks that list
        the Haiku verifier beside their frozen overlays: at run time the placement judgement
        refuses a verifier that is a placing model, so that pairing never attests.
        """

        if not block.verifiers:
            return
        claude = self.claude
        arm = None if claude is None else claude.escalation.primary_vlm_arm
        legacy = arm is not None and arm.declared and arm.legacy_window
        writer_role = planner_writer_role(self)
        backend = bound_backend(self, "merged_vlm" if writer_role == "merged_vlm" else "audit")
        if backend is not None and not legacy:
            planner_model = backend.model_id
        elif claude is not None and arm is not None and arm.declared and not legacy:
            planner_model = claude.model_id
        elif self.vlm is None:
            return
        else:
            try:
                planner_model = self.vlm.descriptor("planner").model_id
            except ValueError:
                return
        placing = normalized_model_id(planner_model)
        for entry in block.verifiers:
            # NFKC, case and spacing variants of the planner id name the same model.
            if normalized_model_id(entry.model_id) == placing:
                raise ValueError(
                    "automatic ADD post_edit_verification lists the placement (planner) model "
                    f"{planner_model}: a verifier must differ from the model that placed"
                )

    def _validate_editor_placed(self, automatic_add: AutomaticAddSettings) -> None:
        """Refuse the combinations an editor-placed ADD cannot honour (pre-mortem 7.1-7.3).

        Mask-bound routes are refused at run time by their qualified capability
        (``editor_placed_route_mask_bound``); a deterministic composite needs a support
        mask this mode never has, so a chain route that declares one is refused here.
        """

        correction = self.correction
        assert correction is not None and automatic_add.editor_placed is not None
        planner = self.requirement_planner
        if planner is None or planner.audit_protocol != "observation_first_v1":
            raise ValueError(
                "automatic ADD editor_placed requires the observation-first Qwen audit"
            )
        if automatic_add.placement_fallback == "replan":
            raise ValueError("automatic ADD placement_fallback replan requires boxes")
        if automatic_add.multi_kind_mode == "sequential":
            raise ValueError("automatic ADD editor_placed requires multi_kind_mode one_pass")
        for route in correction.candidate_policy.route_chain:
            preservation = correction.preservation.get(route)
            if preservation is not None and preservation.strategy == "deterministic_composite":
                raise ValueError(
                    "automatic ADD editor_placed cannot use a deterministic_composite route"
                )

    @model_validator(mode="before")
    @classmethod
    def restrict_standalone_sections(cls, value: object) -> object:
        if not isinstance(value, Mapping):
            return value
        kind = value.get("service_profile")
        if kind is None and "execution" not in value:
            raise ValueError("a full single-host profile must declare execution explicitly")
        if not isinstance(kind, str) or kind not in STANDALONE_SECTIONS:
            return value
        sections = STANDALONE_SECTIONS[kind]
        allowed_selection = frozenset({"vlm"}) if "vision" in sections else frozenset()
        # A section counts as declared unless it is null or exactly its unset default,
        # so a dumped standalone profile validates again without carrying other roles.
        unrelated = {
            key
            for key in set(value).difference(
                STANDALONE_COMMON_SECTIONS
                | allowed_selection
                | sections
                | STANDALONE_OPTIONAL_SECTIONS.get(kind, frozenset())
            )
            if not cls._is_unset_section(key, value[key])
        }
        if unrelated:
            raise ValueError(
                f"{kind} service profile declares unrelated sections: {sorted(unrelated)}"
            )
        missing = sections.difference(value)
        if missing:
            raise ValueError(f"{kind} service profile lacks sections: {sorted(missing)}")
        return value

    @classmethod
    def _is_unset_section(cls, key: str, section: object) -> bool:
        if section is None:
            return True
        field = cls.model_fields.get(key)
        default = field.get_default(call_default_factory=True) if field is not None else None
        if isinstance(default, BaseModel):
            # A JSON dump turns tuples into lists, so the JSON form of the default counts too.
            return (
                section == default
                or section == default.model_dump(mode="python")
                or section == default.model_dump(mode="json")
            )
        return False

    def require_vision(self) -> VisionSettings:
        """Return an explicitly configured Qwen profile or fail before service use."""

        if self.vision is None:
            raise ConfigurationError("Qwen vision profile is not configured")
        return self.vision

    def local_verifier_vision(self, role: str) -> VisionSettings:
        """The connection of the selected local verifier, counter or translator backend."""
        backend = bound_backend(self, role)
        connection = None if backend is None else backend.connection
        if connection in (None, "vision"):
            return self.require_vision()
        if self.vlm is None or connection not in self.vlm.connections:
            raise ConfigurationError("the local verifier backend connection is not configured")
        return VisionSettings.model_validate(self.vlm.connections[connection])

    def require_segmentation(self) -> SegmentationSettings:
        """Return the configured SAM 3 binding or fail before service use."""

        if self.segmentation is None:
            raise ConfigurationError("segmentation is not configured in this profile")
        return self.segmentation

    def require_model_setup(self) -> ModelSetupSettings:
        """Return the explicit artifact-acquisition policy or fail before bootstrap."""

        if self.model_setup is None:
            raise ConfigurationError("model_setup is not configured in this profile")
        return self.model_setup

    @model_validator(mode="after")
    def require_configured_qwen_profile(self) -> RuntimeSettings:
        if self.vision is not None and self.vlm is None:
            raise ValueError("vision requires explicit vlm role descriptors; migrate the profile")
        if self.vlm is not None:
            if self.vision is None:
                raise ValueError("VLM selection requires an explicit vision profile")
            for connection in self.vlm.connections.values():
                VisionSettings.model_validate(connection)
            for descriptor in self.vlm.providers.values():
                descriptor.require_hash_table_declared(
                    self.vision
                    if descriptor.connection == "vision"
                    else VisionSettings.model_validate(self.vlm.connections[descriptor.connection])
                )
            enhancement = self.vlm.enhancement
            if (
                enhancement.mode == "vlm" or enhancement.verify_caller_supplied
            ) and self.requirement_planner is None:
                raise ValueError(
                    "vlm.enhancement ledger verification requires the requirement_planner profile"
                )
            if (
                self.requirement_planner is not None
                and self.requirement_planner.provider != self.vlm.roles.planner
            ):
                raise ValueError("requirement planner provider must match vlm.roles.planner")
        if self.requirement_planner is not None and self.vision is None:
            raise ValueError("configured Qwen planner requires an explicit vision profile")
        self._validate_generation_enhancement()
        self._validate_generation_reference_verification()
        self._validate_generation_pipeline_enabled()
        return self

    @model_validator(mode="after")
    def validate_source_marks(self) -> RuntimeSettings:
        """Decision 840: enforce has both halves, and an enabled inventory is a real VLM role.

        ``enforce`` needs a text reader quorum (the text half) beside the enabled inventory. An
        enabled inventory is the local VLM on its selected connection with its own identity check
        (decision 837), its deadline fits one candidate window, and ``attest`` additionally needs
        its provider in ``verification.attesting_providers`` (decision 537): both grants, fail
        closed.
        """

        correction = self.correction
        if correction is None:
            return self
        marks = correction.source_marks
        if marks.mode == "enforce":
            text = self.text_verification
            if text is None or not text.readers or text.min_agreeing_readers is None:
                raise ValueError(
                    "source_marks enforce needs text_verification readers with "
                    "min_agreeing_readers (the text half of the mark inventory)"
                )
        inventory = marks.mark_inventory
        if not inventory.enabled:
            return self
        subject = "correction.source_marks.mark_inventory"
        if self.vision is None:
            raise ValueError(f"{subject} needs the vision profile (its local VLM connection)")
        assert inventory.model_id is not None and inventory.timeout_seconds is not None
        backend = bound_backend(self, "mark_inventory")
        self._require_local_vlm_identity(
            subject=subject,
            model_id=inventory.model_id,
            timeout_seconds=inventory.timeout_seconds,
            connection_name="vision" if backend is None else backend.connection or "vision",
        )
        if inventory.timeout_seconds > correction.service.candidate_timeout_seconds:
            raise ValueError(
                f"{subject}.timeout_seconds cannot exceed "
                "correction.service.candidate_timeout_seconds"
            )
        if (
            inventory.authority == "attest"
            and inventory.provider_id not in self.verification.attesting_providers
        ):
            raise ValueError(
                f"{subject}.authority attest needs provider {inventory.provider_id} in "
                "verification.attesting_providers (decision 537)"
            )
        return self

    # Defined after require_configured_qwen_profile so a missing vision profile is
    # reported by its general check first; this one names only count-route gaps.
    @model_validator(mode="after")
    def validate_openai_count_route(self) -> RuntimeSettings:
        """The OpenAI count allowance belongs only to the independent edit counter."""
        block = self.count_verification
        selected = block is not None and block.route == "openai"
        window = self.openai_vlm
        granted = window is not None and "count" in window.window.role_limits
        if selected != granted:
            raise ValueError(
                "OpenAI count grant belongs exactly to count_verification.route openai"
            )
        if not selected:
            return self
        backend = bound_backend(self, "count")
        if (
            self.correction is None
            or window is None
            or window.capability.vision is None
            or window.capability.vision.max_images < COUNT_CALL_MIN_IMAGES
            or backend is None
            or backend.provider != PROVIDER_OPENAI
            or backend.model_id != window.model
            or self.policy.allow_cloud is not True
            or not window.credential_required
            or not window.base_url.startswith("https://")
            or self.loopback_test_security is not None
            or not verifier_may_attest(PROVIDER_OPENAI, self.verification.attesting_providers)
        ):
            raise ValueError("OpenAI count needs its listed edit vision backend and HTTPS grant")
        return self

    @model_validator(mode="after")
    def validate_count_verification(self) -> RuntimeSettings:
        """R-256: the count route block is explicit and its counters are configured.

        A ``vlm`` counter needs a vision profile and, under ``use: attest``, the local
        observation-first verifier (``verification`` with ``local``, observation_first_v1; a
        Claude verifier is route ``claude``); a ``claude`` counter is the enabled Claude
        client's own, priced model; a ``sam`` counter needs segmentation and the vision
        profile of its English-concept call (decision 316(5)). The local VLM of the block's own
        calls (concept translation, a ``vlm`` source counter) is ``count_verification.local_vlm``
        and never ``verification`` (decision 659), so the verdict may be a cloud verifier.
        """

        block = self.count_verification
        if (
            self.claude is not None
            and self.claude.escalation.named_sam_concept is not None
            and (
                block is None
                or block.route not in {"sam", "agreement"}
                or block.sam is None
                or block.sam.concept_provider_id != PROVIDER_CLAUDE
            )
        ):
            raise ValueError("the named SAM grant requires a Claude SAM concept route")
        if block is None:
            if self.generation_pipeline is not None or self.correction is not None:
                raise ValueError(
                    "count_verification is required with generation_pipeline or correction "
                    "(route vlm | claude | sam | gemini | openai | agreement | none)"
                )
            if self.gemini_vlm is not None and GEMINI_COUNT_STAGE in self.gemini_vlm.stages:
                raise ValueError("gemini_vlm.stages lists count but there is no count_verification")
            self._require_gemini_stage_listed_exactly(
                GEMINI_SAM_CONCEPT_STAGE, used=False, subject="the sam concept provider"
            )
            return self
        if block.generation is not None:
            from .generation_count_reader import validate_selection

            validate_selection(self)
        candidate_counters = block.counters()
        counters: set[CandidateCountKind] = set(candidate_counters)
        source = block.source_counter()
        if source is not None:
            counters.add(source)
        if ("vlm" in counters or "sam" in counters) and self.vision is None:
            raise ValueError("a vlm or sam count counter needs the vision profile")
        # Only an attesting vlm counter must be the observation-first verifier here; a
        # qualify_only profile may run another verifier (the runner's route_identity
        # refuses to qualify it, and nothing attests without a bound report).
        count_verifier_role = count_candidate_verifier_role(self)
        count_verifier = (
            self.generation_verification
            if count_verifier_role == "generation_verifier"
            else self.verification
        )
        if (
            "vlm" in candidate_counters
            and block.use == "attest"
            and (
                count_verifier.provider_id != PROVIDER_LOCAL
                or count_verifier.protocol != "observation_first_v1"
            )
        ):
            raise ValueError(
                "a vlm count counter is the local observation_first_v1 verifier "
                "(a Claude verifier is count route claude)"
            )
        if (
            "vlm" in candidate_counters
            and block.use == "attest"
            and count_verifier_role == "edit_verifier"
            and self.generation_pipeline is not None
            and self.generation_pipeline.enabled
            and self.generation_verification.provider_id == PROVIDER_LOCAL
        ):
            generation = self.generation_verification
            if (
                generation.model_id != self.verification.model_id
                or generation.protocol != self.verification.protocol
                or self.local_verifier_vision("generation_verifier")
                != self.local_verifier_vision("edit_verifier")
            ):
                raise ValueError(
                    "the generation VLM count attestation must use the qualified "
                    "verifier connection"
                )
        local_vlm = block.local_vlm
        if local_vlm is not None:
            local_roles = []
            if source == "vlm":
                local_roles.append("count_source")
            if block.sam is not None and block.sam.concept_provider_id == PROVIDER_LOCAL:
                local_roles.append("sam_concept")
            for role in local_roles:
                member = local_count_member(self, role)
                assert member.model is not None and member.connection is not None
                self._require_local_vlm_identity(
                    subject="count_verification.local_vlm",
                    model_id=member.model,
                    timeout_seconds=local_vlm.timeout_seconds,
                    connection_name=member.connection,
                )
        if "sam" in counters and self.segmentation is None:
            raise ValueError("a sam count counter needs the segmentation block")
        if "sam" in block.counters():
            # The thresholds are part of the qualified identity (design section 2), so a
            # reading route takes them from the profile, never from a source default.
            segmentation = self.require_segmentation()
            if not {"instance_threshold", "mask_threshold"} <= segmentation.model_fields_set:
                raise ValueError(
                    "a sam count route needs segmentation.instance_threshold and "
                    "mask_threshold stated in the profile"
                )
        if "sam" in counters:
            # G2j: the source counter converts its English concept like the route does.
            self._validate_sam_concept_provider(block)
        else:
            self._require_gemini_stage_listed_exactly(
                GEMINI_SAM_CONCEPT_STAGE, used=False, subject="the sam concept provider"
            )
        claude = self.claude
        count_role = claude is not None and claude.escalation.roles.count.enabled
        if block.claude is not None:
            if claude is None or not claude.enabled:
                raise ValueError("a claude count counter needs the enabled claude block")
            # Equal to the enabled client model, so ClaudeSettings has already checked it is
            # approved and priced, and validate_claude_boundary that policy.allow_cloud is on.
            if block.claude.model_id != claude.model_id:
                raise ValueError("count_verification.claude.model_id must be claude.model_id")
            escalation = claude.escalation
            if not (escalation.enabled and count_role):
                raise ValueError(
                    "a claude count counter needs claude.escalation enabled with "
                    "roles.count (the labelled primary_count_route budget)"
                )
            if not fits_within(block.claude.max_calls_per_job, escalation.budget.max_calls_per_job):
                raise ValueError(
                    "count_verification.claude.max_calls_per_job exceeds the Claude ledger's "
                    "per-job cap"
                )
            # Decision 321(2): the ledger reserves 1 + sdk_max_retries attempts per call.
            if not admits(claude.attempts_per_call, block.claude.max_calls_per_job):
                raise ValueError(
                    "count_verification.claude.max_calls_per_job cannot hold one call with "
                    "claude.sdk_max_retries"
                )
            # Decisions 316, 537: its reading may attest a COUNT row only for a provider the
            # profile lists, so an unlisted counter would only spend calls.
            if not verifier_may_attest(PROVIDER_CLAUDE, self.verification.attesting_providers):
                raise ValueError(
                    "a claude count counter needs claude listed in verification.attesting_providers"
                )
        elif count_role:
            raise ValueError(
                "claude.escalation.roles.count is on but no count route, agreement member or "
                "source counter is claude"
            )
        self._validate_gemini_count(block)
        return self

    def _validate_sam_concept_provider(self, block: CountVerificationSettings) -> None:
        """Decision 555 (1B): the provider of the sam route's English-concept call.

        ``local`` converts with ``count_verification.local_vlm`` (decisions 316(5), 659), never
        with the verifier, which may be a cloud provider. ``claude`` books the arm role
        ``sam_concept`` and ``gemini`` the stage ``sam_concept``; both send the ENTITY text (never
        an image) to a third party, so both need the cloud policy and a per-job limit the window
        can hold. A translation is not a verdict, so a ``qualify_only`` run needs no
        ``attesting_providers`` entry. A route that attests a count (``use: attest``) is bound
        to a qualification report that names its translator (``verified_route`` compares the
        cloud translator identity field by field at load) and, decision 564, lists the provider in
        ``verification.attesting_providers``. The Gemini stage is granted exactly when used.
        """

        sam = block.sam
        assert sam is not None
        provider = sam.concept_provider_id
        gemini_used = provider == PROVIDER_GEMINI
        self._require_gemini_stage_listed_exactly(
            GEMINI_SAM_CONCEPT_STAGE, used=gemini_used, subject="the sam concept provider"
        )
        if provider == PROVIDER_LOCAL:
            if block.local_vlm is None:
                raise ValueError(
                    "a local sam concept provider converts its English concept with "
                    "count_verification.local_vlm, which is required"
                )
            return
        if provider not in {PROVIDER_CLAUDE, PROVIDER_GEMINI}:
            raise ValueError(f"{UNKNOWN_ID_CODE}: count_verification.sam.concept_provider_id")
        if block.use == "attest" and not verifier_may_attest(
            provider, self.verification.attesting_providers
        ):
            # Decisions 537, 564: a count that attests through a cloud translator needs that
            # provider listed; the report that binds the translator is checked by load.
            raise ValueError(
                f"a {provider} sam concept provider under use: attest needs {provider} listed "
                "in verification.attesting_providers"
            )
        if self.policy.allow_cloud is not True:
            raise ValueError("a cloud sam concept provider requires policy.allow_cloud")
        cap = sam.concept_max_calls_per_job
        if provider == PROVIDER_GEMINI:
            self._require_gemini_window(
                GEMINI_SAM_CONCEPT_STAGE,
                subject="a gemini sam concept provider",
                images=0,
                job_cap=cap,
            )
            return
        claude = self.claude
        if (
            claude is None
            or not claude.enabled
            or not claude.escalation.allows(CLAUDE_SAM_CONCEPT_ROLE)
        ):
            raise ValueError(
                "a claude sam concept provider needs claude.enabled and the primary Haiku VLM "
                "arm window granting sam_concept or a named SAM grant"
            )
        if claude.escalation.named_sam_concept is not None:
            limits = claude.ledger.named_escalation_role_limits
            budget = claude.escalation.budget
            needed = None if cap is None else cap * claude.attempts_per_call
            if (
                limits is None
                or needed is None
                or not fits_within(needed, limits.sam_concept)
                or not fits_within(needed, budget.max_calls_per_job)
                or not fits_within(needed, budget.max_calls_per_day)
            ):
                raise ValueError(
                    "the named Claude SAM role and escalation caps must hold the finite "
                    "count_verification.sam.concept_max_calls_per_job with SDK retries"
                )
            return
        if claude.sdk_max_retries != 0:
            raise ValueError(
                "a claude sam concept provider books calls in the arm window, which counts calls "
                "and not SDK attempts: claude.sdk_max_retries must be 0"
            )
        if not fits_within(cap, claude.escalation.budget.max_calls_per_job):
            raise ValueError(
                "claude.escalation.budget.max_calls_per_job cannot hold "
                "count_verification.sam.concept_max_calls_per_job"
            )

    def _validate_gemini_count(self, block: CountVerificationSettings) -> None:
        """Decision 555 (part 1A): a Gemini counter runs inside the ``gemini_vlm`` window.

        The stage ``count`` is listed exactly when a route or source counter is ``gemini`` (a
        granted role must be used, a used role must be granted). The counter needs the enabled
        window with images for at least the SOURCE and CANDIDATE pair it compares, the cloud
        policy, a correction profile (the stage admits edit jobs only) and ``gemini`` in
        ``verification.attesting_providers`` (decision 537: an unlisted counter would only spend
        calls). Its per-job and stage limits must hold at least one call.
        """

        counters = {*block.counters()}
        source = block.source_counter()
        if source is not None:
            counters.add(source)
        gemini = self.gemini_vlm
        listed = gemini is not None and GEMINI_COUNT_STAGE in gemini.stages
        if listed != ("gemini" in counters):
            raise ValueError(
                "gemini_vlm.stages lists count exactly when the count route or the relative "
                "source counter is gemini"
            )
        if block.gemini is None:
            return
        if gemini is None or not gemini.enabled or gemini.images is None:
            raise ValueError("a gemini count counter needs an enabled gemini_vlm with images")
        if not gemini.send_images or gemini.images.max_images_per_call < COUNT_CALL_MIN_IMAGES:
            raise ValueError(
                "a gemini count counter needs gemini_vlm.send_images and room for the SOURCE "
                "and CANDIDATE images of one call"
            )
        if self.policy.allow_cloud is not True:
            raise ValueError("a gemini count counter requires policy.allow_cloud")
        if self.correction is None:
            raise ValueError("a gemini count counter needs a correction profile")
        if not verifier_may_attest(PROVIDER_GEMINI, self.verification.attesting_providers):
            raise ValueError(
                "a gemini count counter needs gemini listed in verification.attesting_providers"
            )
        cap = block.gemini.max_calls_per_job
        # One count call weighs one attempt (the client sends no retry).
        if (
            not admits(1, cap)
            or not fits_within(cap, gemini.max_calls_per_job)
            or not fits_within(1, gemini.stage_limits[GEMINI_COUNT_STAGE])
            or not fits_within(1, gemini.window.max_window_calls)
        ):
            raise ValueError(
                "count_verification.gemini.max_calls_per_job and the gemini_vlm per-job, stage "
                "and window limits cannot hold one count call"
            )

    def _validate_generation_reference_verification(self) -> None:
        """The reference verification call must fit its VLM stage (R3-REF-VERIFY).

        The images of one call, beside the stage's output budget, must fit one slot's
        context, and the image byte bounds must fit the connection's own bounds, so a
        configured value is never silently clipped by the client at the first job.
        """

        pipeline = self.generation_pipeline
        if pipeline is None or pipeline.retrieval.reference_verification.mode == "off":
            return
        verification = pipeline.retrieval.reference_verification
        if self.vision is None:
            if pipeline.retrieval.mode == "off":
                return
            raise ValueError(
                "generation_pipeline.retrieval.reference_verification requires the vision profile"
            )
        vision = self.vision
        if self.vlm is not None:
            backend = bound_backend(self, "reference_verifier")
            connection = (
                backend.connection
                if backend is not None and backend.provider == PROVIDER_LOCAL
                else "vision"
                if verification.vlm_stage == "verification"
                else self.vlm.descriptor(verification.vlm_stage).connection
            )
            assert connection is not None
            if connection != "vision":
                if connection not in self.vlm.connections:
                    raise ValueError(
                        "vlm_backend_family_mismatch: reference verifier connection is "
                        "not configured"
                    )
                vision = VisionSettings.model_validate(self.vlm.connections[connection])
        if verification.max_image_bytes > vision.max_image_bytes or (
            verification.max_references_per_call * verification.max_image_bytes
            > vision.max_total_image_bytes
        ):
            raise ValueError(
                "generation_pipeline.retrieval.reference_verification image bytes exceed the "
                "VLM connection's image bounds"
            )
        # Decision 945: a second-look call shows the candidate and, at most, every reference.
        second = verification.second_look
        local_second = second.mode == "on" and verification.provider_id == PROVIDER_LOCAL
        second_images = 1 + pipeline.retrieval.total_reference_limit
        if local_second and (
            second.max_image_bytes > vision.max_image_bytes
            or second_images * second.max_image_bytes > vision.max_total_image_bytes
        ):
            raise ValueError(
                "generation_pipeline.retrieval.reference_verification.second_look image bytes "
                "exceed the VLM connection's image bounds"
            )
        if (
            vision.context_size is None
            or vision.server_parallel_slots is None
            or vision.image_max_tokens is None
        ):
            return
        slot_context = vision.context_size // vision.server_parallel_slots
        output_tokens = vision.request_parameters(verification.vlm_stage).max_output_tokens
        needed = verification.max_references_per_call * vision.image_max_tokens + output_tokens
        if needed >= slot_context:
            raise ValueError(
                "generation_pipeline.retrieval.reference_verification.max_references_per_call "
                "does not fit the VLM stage's per-slot context"
            )
        if local_second and second_images * vision.image_max_tokens + output_tokens >= slot_context:
            raise ValueError(
                "generation_pipeline.retrieval.reference_verification.second_look does not fit "
                "the VLM stage's per-slot context (the candidate and every reference)"
            )

    def merged_claude_verifier_calls(self) -> tuple[int, int]:
        """Bounded default-flow follow-ups in the primary arm's window."""
        claude = self.claude
        if claude is None:
            return 0, 0
        pipeline = self.generation_pipeline
        if pipeline is not None and pipeline.enabled:
            # Decision 929: a count prompt may raise an unset n, so demand uses the bound.
            generation = self.generation_verification
            return 0, (
                pipeline.n.upper_bound()
                if generation.provider_id == PROVIDER_CLAUDE
                and self.named_generation_verification is None
                else 0
            )
        arm = claude.escalation.primary_vlm_arm
        return int(
            self.verification.provider_id == PROVIDER_CLAUDE
            and arm.grants_explicitly("verification_primary")
        ), 0

    def merged_claude_check_followups(
        self,
        mode: str,
        candidates: int | None = None,
        booked: Callable[[ClaudeCallRole], int] | None = None,
    ) -> tuple[int | None, int | None]:
        """Return arm calls and additional paid count attempts. Null means unbounded."""
        roles, count = self.merged_claude_followup_roles(mode, candidates, booked)
        return (None if roles is None else sum(roles.values())), count

    def merged_claude_followup_roles(
        self,
        mode: str,
        candidates: int | None = None,
        booked: Callable[[ClaudeCallRole], int] | None = None,
    ) -> tuple[dict[ClaudeCallRole, int] | None, int | None]:
        """Logical follow-up calls by escalation role, plus separately weighted count attempts."""
        edit_verifier, generation_verifier = self.merged_claude_verifier_calls()
        roles: dict[ClaudeCallRole, int] = {}
        if mode == "edit" and edit_verifier:
            roles["verification_primary"] = edit_verifier
        pipeline = self.generation_pipeline
        if mode == "generate" and pipeline is not None and pipeline.enabled:
            n = pipeline.n.upper_bound() if candidates is None else candidates
            if generation_verifier:
                roles["verification_primary"] = pipeline.verification_candidates(n)
            retrieval = pipeline.retrieval
            if retrieval.mode == "auto":
                reference = retrieval.reference_verification
                identity = pipeline.acceptance
                reference_claude = (
                    reference.mode == "on" and reference.provider_id == CLAUDE_PROVIDER_ID
                )
                identity_claude = identity.identity_judge.provider_id == CLAUDE_PROVIDER_ID
                if reference_claude or identity_claude:
                    demand = 0
                    if reference_claude:
                        group = reference.max_references_per_call
                        cap = reference.calls_per_job
                        demand += (
                            (retrieval.total_reference_limit + group - 1) // group
                            + reference.max_refills_per_concept
                            * ((retrieval.max_keywords + group - 1) // group)
                            + (
                                0
                                if reference.second_look.mode == "off"
                                else n * retrieval.total_reference_limit
                            )
                            if cap is None
                            else cap
                        )
                    if identity_claude:
                        # Decision 950: an unlimited identity judge asks, per candidate, every
                        # reference group its per-candidate call bound allows.
                        identity_cap = identity.identity_judge.max_calls_per_job
                        per_call = identity.max_identity_references_per_call
                        groups = (retrieval.total_reference_limit + per_call - 1) // per_call
                        demand += (
                            n * min(groups, 1 + identity.max_identity_extra_calls)
                            if identity_cap is None
                            else identity_cap
                        )
                    spent = 0 if booked is None else booked(CLAUDE_REFERENCE_VERIFY_ROLE)
                    roles[CLAUDE_REFERENCE_VERIFY_ROLE] = max(0, demand - spent)
                selection = retrieval.concept_selection
                if selection is not None and selection.provider_id == CLAUDE_PROVIDER_ID:
                    cap = selection.max_calls_per_job
                    demand = retrieval.max_keywords if cap is None else cap
                    spent = 0 if booked is None else booked(CLAUDE_CONCEPT_SELECT_ROLE)
                    roles[CLAUDE_CONCEPT_SELECT_ROLE] = max(0, demand - spent)
            memory = pipeline.model_memory_pass
            if memory.mode == "on":
                confirmers = sum(
                    item.provider_id == CLAUDE_PROVIDER_ID for item in memory.confirmers
                )
                cells = n * retrieval.max_keywords
                if memory.max_calls_per_job is not None:
                    cells = min(cells, memory.max_calls_per_job // len(memory.confirmers))
                if confirmers:
                    roles[CLAUDE_MODEL_MEMORY_ROLE] = confirmers * cells

        count = self.count_verification
        if count is None or count.use != "attest":
            return roles, 0
        counters = count.counters()
        source = count.source_counter() if mode == "edit" else None
        count_attempts: int | None = 0
        if count.claude is not None and (
            CLAUDE_PROVIDER_ID in counters or source == CLAUDE_PROVIDER_ID
        ):
            count_attempts = count.claude.max_calls_per_job
        sam = count.sam
        if (
            sam is not None
            and mode == "edit"
            and sam.concept_provider_id == CLAUDE_PROVIDER_ID
            and ("sam" in counters or source == "sam")
        ):
            cap = sam.concept_max_calls_per_job
            if cap is None:
                return None, count_attempts
            roles[CLAUDE_SAM_CONCEPT_ROLE] = cap
        return roles, count_attempts

    def _validate_generation_claude_verifier(self) -> None:
        """R3-GEN-VERIFIER-SELECT: a ``claude`` generation verifier is the primary arm's call.

        Fail-closed allowlist: every gate below must hold, else the profile is refused at load
        instead of failing (or spending) at the first job. The route is the primary Haiku arm of
        decision 412 (its window counts every call), never a fallback of the Qwen verifier.
        """

        selection = self.generation_verification
        claude = self.claude
        # policy.allow_cloud and claude.enabled are refused earlier, for every Claude provider, by
        # ``validate_verification_selection`` and the Claude block; this narrows the type only.
        if claude is None or not claude.enabled or not self.policy.allow_cloud:
            raise ValueError(f"{GENERATION_CLAUDE_VERIFIER_CODE}: needs claude.enabled")
        if selection.timeout_seconds < claude.request_timeout_seconds:
            raise ValueError(
                f"{GENERATION_CLAUDE_VERIFIER_CODE}: verifier timeout cannot be below "
                "claude.request_timeout_seconds"
            )
        escalation = claude.escalation
        if not escalation.allows("verification_primary"):
            raise ValueError(
                f"{GENERATION_CLAUDE_VERIFIER_CODE}: needs the primary Haiku VLM arm "
                "(claude.escalation.roles.merged_vlm_primary and primary_vlm_arm)"
            )
        # The Qwen-first verification escalation (a second cloud route) is refused for a
        # ``claude`` verifier by the existing "requires the local verifier" rule.
        if selection.protocol != "observation_first_v1":
            raise ValueError(
                f"{GENERATION_CLAUDE_VERIFIER_CODE}: generation verification is "
                "observation_first_v1 only"
            )
        if selection.model_id != escalation.model_id:
            raise ValueError(
                f"{GENERATION_CLAUDE_VERIFIER_CODE}: verification.model_id must equal "
                "claude.escalation.model_id"
            )
        arm = escalation.primary_vlm_arm
        assert arm.repair_attempts is not None
        # The job's planning call, its repair and at least one verification call are all ledger
        # calls of the one job.
        planning_calls = (
            claude.roles.planner_primary.calls_per_job
            if arm.standalone
            else 1 + arm.repair_attempts
        )
        if self.merged_vlm is not None and self.merged_vlm.candidate_check == "structured_then_vlm":
            _, verifications = self.merged_claude_verifier_calls()
            needed_calls = (planning_calls + 1 + verifications) * claude.attempts_per_call
        else:
            needed_calls = (planning_calls + 1) * claude.attempts_per_call
        if not admits(needed_calls, escalation.budget.max_calls_per_job):
            raise ValueError(
                f"{GENERATION_CLAUDE_VERIFIER_CODE}: claude.escalation.budget.max_calls_per_job "
                "cannot hold the arm planning call, its repair and one verification call"
            )
        count = self.count_verification
        if count is not None and count.enforcement.generation != "qualified_route":
            # Decision 309: a Claude verifier never decides a COUNT row on its own status.
            raise ValueError(
                f"{GENERATION_CLAUDE_VERIFIER_CODE}: count_verification.enforcement.generation "
                "must be qualified_route (a Claude verifier never attests a count alone)"
            )

    def _validate_generation_pipeline_enabled(self) -> None:
        """An enabled pipeline needs the planner, a verifier and a hosting profile.

        Generation verifies with ``VisualVerifier.verify_generation_live``. The verifier is the
        profile's ``verification.provider_id``: ``local`` (the default) or ``claude``,
        which is accepted only as the primary arm's verification
        (``_validate_generation_claude_verifier``). The decision 248 Claude verification
        escalation is retired (decision 1011): a Claude verifier is the bound ``edit_verifier`` /
        ``generation_verifier`` backend, never a fallback. A standalone profile other than the
        correction service cannot host the pipeline.
        """

        pipeline = self.generation_pipeline
        if self.named_generation_verification is not None:
            self._validate_named_generation_verification()
        if pipeline is None or not pipeline.enabled:
            return
        if self.requirement_planner is None:
            raise ValueError("an enabled generation_pipeline requires the requirement_planner")
        if (
            self.named_generation_verification is None
            and self.generation_verification.provider_id == PROVIDER_CLAUDE
        ):
            self._validate_generation_claude_verifier()
        elif self.generation_verification.provider_id == PROVIDER_LOCAL:
            selection = self.generation_verification
            backend = bound_backend(self, "generation_verifier")
            if selection != self.verification or (
                backend is not None and backend.connection != "vision"
            ):
                self._require_local_vlm_identity(
                    subject="generation_verifier",
                    model_id=selection.model_id,
                    timeout_seconds=selection.timeout_seconds,
                    connection_name=(backend.connection or "vision")
                    if backend is not None
                    else "vision",
                )
        elif self.generation_verification.provider_id == PROVIDER_OPENAI:
            self._validate_openai_picture_verifier(
                self.generation_verification, "generation_verifier"
            )
        elif self.named_generation_verification is None:
            raise ValueError("generation_verifier provider has no generation verifier adapter")
        if self.service_profile not in (None, "correction"):
            raise ValueError("generation_pipeline can only be hosted by the correction service")

    def _validate_named_generation_verification(self) -> None:
        from .generation_verifier_route import named_verifier_refusal

        refusal = named_verifier_refusal(self, allow_cloud=True, registered=True, bound=True)
        if refusal is not None:
            raise ValueError(f"{GENERATION_CLAUDE_VERIFIER_CODE}: {refusal}")
        pipeline = self.generation_pipeline
        claude = self.claude
        assert pipeline is not None and claude is not None
        candidates = self.named_generation_call_demand(max_candidates=True)[
            "evaluation", "verification"
        ]
        if not admits(
            candidates * claude.attempts_per_call, claude.ledger.role_limits.verification
        ):
            raise ValueError(
                f"{GENERATION_CLAUDE_VERIFIER_CODE}: verification ceiling cannot hold "
                "one legal generation job and its configured reseeds"
            )

    def named_generation_call_demand(
        self, *, candidates: int | None = None, max_candidates: bool = False
    ) -> dict[tuple[str, str], int]:
        """Logical calls from one generation job on the named Claude route."""
        claude, pipeline, planner = self.claude, self.generation_pipeline, self.requirement_planner
        if claude is None or pipeline is None or not pipeline.enabled or planner is None:
            return {}
        roles = claude.roles
        language = planner.language_fields
        readers = (
            (language.reviewed_second_reader, language.reviewed_second_reader.max_calls_per_job),
            (language.image_reader, language.image_reader.max_total_calls),
            (language.model_text_reader, language.model_text_reader.max_total_calls),
        )
        demand: dict[tuple[str, str], int] = {}
        primary = roles.planner_primary
        if primary.enabled:
            demand["evaluation", "planner"] = primary.calls_per_job
        if roles.reader.enabled:
            demand["evaluation", "reader"] = sum(
                limit or 0
                for reader, limit in readers
                if reader.mode == "judge" and reader.provider_id == PROVIDER_CLAUDE
            )
        if self.named_generation_verification is not None:
            demand["evaluation", "verification"] = (
                pipeline.max_verification_candidates(
                    None
                    if self.openai_image is None
                    else self.openai_image.window.max_calls_per_job
                )
                if max_candidates
                # Decision 929: an unset n is priced at its count-conditional bound.
                else pipeline.verification_candidates(pipeline.resolve_count_bound(candidates))
            )
        grant = claude.escalation.named_primary_roles
        if grant is not None and grant.grants(CLAUDE_PRIMARY_REWRITE_ROLE):
            assert self.vlm is not None and grant.rewrite_max_calls_per_job is not None
            check = self.vlm.enhancement.same_intent
            demand["escalation", CLAUDE_PRIMARY_REWRITE_ROLE] = grant.rewrite_max_calls_per_job + (
                check.max_calls_per_job if check.enabled else 0
            )
        if pipeline.retrieval.mode == "auto":
            selection = pipeline.retrieval.concept_selection
            if (
                grant is not None
                and grant.concept_select_max_calls_per_job is not None
                and selection is not None
                and selection.provider_id == CLAUDE_PROVIDER_ID
            ):
                demand["escalation", CLAUDE_CONCEPT_SELECT_ROLE] = (
                    grant.concept_select_max_calls_per_job
                )
            reference = pipeline.retrieval.reference_verification
            if (
                reference.mode == "on" and reference.provider_id == CLAUDE_PROVIDER_ID
            ) or pipeline.acceptance.identity_judge.provider_id == CLAUDE_PROVIDER_ID:
                role_calls = pipeline.reference_role_calls(CLAUDE_PROVIDER_ID)
                assert role_calls is not None
                demand["escalation", CLAUDE_REFERENCE_VERIFY_ROLE] = role_calls
        return demand

    def _validate_generation_enhancement(self) -> None:
        pipeline = self.generation_pipeline
        if pipeline is None:
            return
        enhancement = pipeline.enhancement
        if enhancement.reference_text_check and (
            self.text_verification is None or not self.text_verification.readers
        ):
            # Decision 760: the check reads reference text with the configured OCR readers only.
            raise ValueError(
                "generation_pipeline.enhancement.reference_text_check needs "
                "text_verification readers"
            )
        if enhancement.untrusted_ledger == "same_intent_check" and (
            self.vlm is None or not self.vlm.enhancement.same_intent.enabled
        ):
            # Decision 1071: the verdict is the only check such a rewrite has.
            raise ValueError(
                "generation_pipeline.enhancement.untrusted_ledger same_intent_check needs "
                "vlm.enhancement.same_intent enabled"
            )
        if enhancement.mode == "off":
            return
        selection = self.vlm
        if selection is None or self.vision is None:
            raise ValueError("generation_pipeline.enhancement requires the vlm selection")
        # Every mode but caller_supplied without verification runs the ledger check.
        if (
            enhancement.mode in {"vlm", "caller_or_vlm"} or enhancement.verify_caller_supplied
        ) and self.requirement_planner is None:
            raise ValueError(
                "generation_pipeline.enhancement ledger verification requires the "
                "requirement_planner profile"
            )
        if enhancement.max_reference_images == 0:
            return
        backend = bound_backend(self, "prompt_enhancement")
        connection = (
            backend.connection
            if backend is not None and backend.provider == PROVIDER_LOCAL
            else selection.descriptor("prompt_enhancer").connection
        )
        assert connection is not None
        if connection != "vision" and connection not in selection.connections:
            raise ValueError(
                "vlm_backend_family_mismatch: prompt enhancement connection is not configured"
            )
        vision = (
            self.vision
            if connection == "vision"
            else VisionSettings.model_validate(selection.connections[connection])
        )
        if (
            vision.context_size is None
            or vision.server_parallel_slots is None
            or vision.image_max_tokens is None
        ):
            return
        # Each reference costs up to ``image_max_tokens`` of the slot's context, beside the
        # rewrite budget and the prompt itself.
        needed = enhancement.max_reference_images * vision.image_max_tokens + (
            selection.enhancement.rewrite_max_output_tokens
            or selection.enhancement.max_output_tokens
        )
        if needed >= vision.context_size // vision.server_parallel_slots:
            raise ValueError(
                "generation_pipeline.enhancement.max_reference_images does not fit the "
                "enhancer role's per-slot context"
            )

    @model_validator(mode="after")
    def validate_generation_candidate_leak_check(self) -> RuntimeSettings:
        pipeline = self.generation_pipeline
        if pipeline is None:
            return self
        check = pipeline.acceptance.candidate_leak_check
        if check.mode == "ocr" and (
            self.text_verification is None or not self.text_verification.readers
        ):
            raise ValueError(
                "generation_pipeline.acceptance.candidate_leak_check.mode ocr needs "
                "text_verification with at least one configured reader"
            )
        return self

    @model_validator(mode="after")
    def validate_standalone_roles(self) -> RuntimeSettings:
        kind = self.service_profile
        if kind != "vlm" and self.vision is not None and self.vision.deployment_mode == "attached":
            # Protocol-bound: an attached backend is reached only through the VLM gateway; no
            # in-process client exists for it, so a pipeline never owns one.
            raise ValueError("an attached vision backend belongs to a VLM service profile")
        if kind == "dino":
            if self.dino is None:
                raise ValueError("DINO service requires its explicit settings")
        elif kind == "ocr":
            if self.ocr is None:
                raise ValueError("OCR service requires its explicit settings")
        elif kind == "sam3":
            if self.require_segmentation().deployment_mode != "managed_local":
                raise ValueError("a SAM 3 service profile must own a managed segmentation")
        elif kind == "editor":
            locals_ = [self.editor.local, *self.editor.local_services.values()]
            if not any(
                local is not None and local.deployment_mode == "managed_local" for local in locals_
            ):
                raise ValueError("an editor service profile must own a managed local editor")
        elif kind == "vlm":
            vision = self.require_vision()
            if vision.deployment_mode == "external" or vision.service is None:
                raise ValueError("a VLM service profile must own a managed or attached gateway")
        elif kind == "embedding":
            if self.embedding is None:
                raise ValueError("an embedding service profile requires its embedding section")
        elif kind == "knowledge":
            if self.knowledge is None or not self.knowledge.enabled:
                raise ValueError("a knowledge service profile requires enabled knowledge")
        elif kind == "correction":
            vision = self.require_vision()
            segmentation = self.require_segmentation()
            locals_ = [self.editor.local, *self.editor.local_services.values()]
            if (
                vision.deployment_mode != "external"
                or segmentation.deployment_mode != "external"
                or any(
                    local is not None and local.deployment_mode != "external" for local in locals_
                )
            ):
                raise ValueError(
                    "a correction service profile reaches every downstream only through "
                    "external endpoint bindings"
                )
        if kind is None and any(
            sharing is not None and sharing.mode == "dedicated"
            for sharing in self._gpu_sharing_settings()
        ):
            # A host service set names standalone profiles; a full single-host
            # profile shares its GPUs through host leases (PM decision pending user review).
            raise ValueError("dedicated GPU sharing requires a standalone service profile")
        return self

    @model_validator(mode="after")
    def validate_execution_warm_pool_consumer(self) -> RuntimeSettings:
        """The execution warm pool keeps managed Qwen replicas loaded; it has no other consumer.

        A pool without a managed local VLM, a footprint, or with a second host lease on the
        same GPUs would validate and then have no effect (or deadlock), so each is refused.
        """

        execution = self.execution
        vision = self.vision
        footprint = None if vision is None else vision.warm_footprint
        lifecycle = (
            None if vision is None or vision.resources is None else vision.resources.lifecycle
        )
        # One truth for VLM residency (B3, Q5): the managed VLM is warm exactly while the
        # execution warm pool keeps its replicas, for the pool's idle grace.
        if lifecycle is not None and (lifecycle.unload == "warm") != execution.allow_warm_pool:
            raise ValueError(
                "vision.resources.lifecycle.unload is warm exactly when execution.allow_warm_pool"
            )
        if (
            lifecycle is not None
            and lifecycle.idle_timeout_seconds is not None
            and lifecycle.idle_timeout_seconds != float(execution.idle_grace_seconds)
        ):
            raise ValueError(
                "vision.resources.lifecycle.idle_timeout_seconds must equal "
                "execution.idle_grace_seconds"
            )
        if not execution.allow_warm_pool:
            if footprint is not None:
                raise ValueError("vision.warm_footprint requires execution.allow_warm_pool")
            return self
        pool = execution.warm_pool
        assert pool is not None
        if vision is None or vision.deployment_mode != "managed_local":
            raise ValueError(
                "execution warm pool keeps managed Qwen replicas resident and needs "
                "a managed_local vision profile"
            )
        if footprint is None:
            raise ValueError("execution warm pool requires vision.warm_footprint")
        if execution.gpu_sharing != vision.gpu_sharing:
            # The pool holds one host lease for the replicas it keeps loaded, so the VLM's own
            # per-start lease is replaced by it: both blocks must describe the same lease.
            raise ValueError(
                "execution warm pool holds the host lease of its managed VLM; "
                "execution.gpu_sharing must equal vision.gpu_sharing"
            )
        if (footprint.vram_bytes is None) != (pool.vram_budget_bytes is None):
            raise ValueError(
                "vision.warm_footprint vram_bytes and the pool vram_budget_bytes must be "
                "both set or both null"
            )
        if (
            footprint.ram_bytes > pool.ram_budget_bytes
            or footprint.cpu_threads > pool.cpu_threads_budget
            or (
                footprint.vram_bytes is not None
                and pool.vram_budget_bytes is not None
                and footprint.vram_bytes > pool.vram_budget_bytes
            )
        ):
            raise ValueError("vision.warm_footprint exceeds the execution warm pool budgets")
        return self

    def served_embedding_binding(self) -> KnowledgeEmbeddingSettings | None:
        """The embedding binding this profile serves: its own section, else the knowledge one."""

        if self.embedding is not None:
            return self.embedding.engine
        return None if self.knowledge is None else self.knowledge.embedding

    def _gpu_sharing_settings(self) -> tuple[GpuSharingSettings | None, ...]:
        values: list[GpuSharingSettings | None] = []
        if self.vision is not None:
            values.append(self.vision.gpu_sharing)
        if self.segmentation is not None:
            values.append(self.segmentation.gpu_sharing)
        if self.editor.local is not None:
            values.append(self.editor.local.gpu_sharing)
        values.extend(local.gpu_sharing for local in self.editor.local_services.values())
        if self.knowledge is not None:
            values.append(self.knowledge.embedding.gpu_sharing)
        if self.embedding is not None:
            values.append(self.embedding.engine.gpu_sharing)
        return tuple(values)

    @model_validator(mode="after")
    def require_cloud_policy_for_third_party_images(self) -> RuntimeSettings:
        # Like the Gemini rule, this holds for every profile, with or without correction.
        if self.policy.allow_cloud:
            return self
        if any(
            route.enabled
            and (images := self.editor.openai_images_for_route(route_id)) is not None
            and images.data_boundary == "third_party"
            for route_id, route in self.editor.services.items()
        ):
            raise ValueError(
                "enabled third-party OpenAI Images route requires cloud policy approval"
            )
        return self

    def route_has_direct_editor_text(self, route_id: str) -> bool:
        """Whether a route's prompt compiler can open with the user's own sentence."""

        route = self.editor.services.get(route_id)
        if route is None:
            return False
        if route.protocol in {"gemini_interactions", "openai_image_api"}:
            return True
        images = self.editor.openai_images_for_route(route_id)
        return images is not None and images.prompt_projection in DIRECT_EDITOR_TEXT_PROJECTIONS

    def route_serves_editor_placed_only(self, route_id: str) -> bool:
        """Whether a route may serve only an editor-placed ADD job (decision 300).

        Every capacity-one Images Edit binding qualifies, not only the one the ordering
        exception admits, so the per-job refusal can never be narrower than the ban.
        The coordinator, the operator mint and the route executor read this one fact.
        """

        images = self.editor.openai_images_for_route(route_id)
        return images is not None and images.max_concurrent_requests == 1

    def capacity_one_ordering_allowed(self, route_id: str) -> bool:
        """Whether the correction chain may order this capacity-one route (decision 299c).

        The one answer for the composition validator and the route executor, so the
        configuration and the client-side admission cannot disagree.
        """

        correction = self.correction
        images = self.editor.openai_images_for_route(route_id)
        if correction is None or images is None:
            return False
        automatic_add = correction.review.automatic_add
        listener = self.editor.managed_listener_for(images)
        return capacity_one_route_orderable(
            route_id=route_id,
            route_chain=correction.candidate_policy.route_chain,
            placement_fallback=(
                "primary_only" if automatic_add is None else automatic_add.placement_fallback
            ),
            editor_placed=correction.editor_placed_mode,
            # A disabled or qualification-only projection is not served to production
            # callers, so the route stays unorderable until the listener says qualified.
            global_projection=binds_flux_global_projection(images, listener)
            and listener is not None
            and listener.flux_global_edit is not None
            and listener.flux_global_edit.mode == "qualified",
            global_removal=self.global_removal_route_selected(),
        )

    def global_removal_route_selected(self) -> bool:
        """Whether the generate-then-correct profile removes an attested negative whole-image
        (route ``prompt_only``, decision 943)."""

        pipeline = self.generation_pipeline
        correction = None if pipeline is None else pipeline.correction
        return (
            correction is not None
            and correction.mode == "after_generation"
            and correction.attested_removal.route == "prompt_only"
        )

    def route_serves_global_removal(self, route_id: str) -> bool:
        """Whether a configured route can run the mask-free whole-image removal (decision 943).

        An Images Edit binding that sends no mask (``mask_encoding none``); a capacity-one one
        (the managed FLUX global projection) only once its listener declares the projection
        ``qualified``, the same evidence rule the editor-placed ordering uses. An OpenAI image
        route serves it when its profile sends no mask.
        """

        route = self.editor.services.get(route_id)
        if route is not None and route.protocol == "openai_image_api":
            return route.openai_image_mask_transport == "none"
        images = self.editor.openai_images_for_route(route_id)
        if images is None or images.mask_encoding != "none":
            return False
        if images.max_concurrent_requests != 1:
            return True
        listener = self.editor.managed_listener_for(images)
        return (
            binds_flux_global_projection(images, listener)
            and listener is not None
            and listener.flux_global_edit is not None
            and listener.flux_global_edit.mode == "qualified"
        )

    @model_validator(mode="after")
    def validate_generation_global_removal_route(self) -> RuntimeSettings:
        """Route ``prompt_only`` needs a configured editor that can run a mask-free whole-image
        edit; otherwise the profile is refused (never served by the mask route, decision 943)."""

        if not self.global_removal_route_selected():
            return self
        if self.correction is None:
            return self  # validate_generation_correction_boundary names this refusal
        if not any(
            self.route_serves_global_removal(route_id)
            for route_id in self.correction.candidate_policy.route_chain
        ):
            raise ValueError(
                "generation_pipeline.correction.attested_removal.route prompt_only needs a "
                "mask-free Images Edit route (a qualified global edit projection when "
                "capacity one) in correction.candidate_policy"
            )
        return self

    @model_validator(mode="after")
    def validate_openai_image_selection(self) -> RuntimeSettings:
        """A profile that selects the OpenAI image service must be able to run it as selected."""

        block = self.openai_image
        pipeline = self.generation_pipeline
        generators = [
            generator
            for generator in (() if pipeline is None else pipeline.generators.values())
            if isinstance(generator, OpenAIImageGeneratorSettings) and generator.enabled
        ]
        routes = {
            route_id: route
            for route_id, route in self.editor.services.items()
            if route.protocol == "openai_image_api" and route.enabled
        }
        if not generators and not routes:
            return self
        if block is None or block.mode == "disabled":
            raise ValueError("an enabled OpenAI image selection requires an enabled openai_image")
        if not self.policy.allow_cloud:
            raise ValueError("an enabled OpenAI image selection requires policy.allow_cloud")
        for generator in generators:
            if "generation" not in block.model.operations:
                raise ValueError("openai_image.model_id does not admit generation")
            geometry = generator.output_geometry
            for size in geometry.aspect_sizes.values():
                block.check_output(*parse_openai_image_size(size))
            if geometry.default_size() != block.size:
                raise ValueError(
                    "the default size of an OpenAI generator must be openai_image.size"
                )
            assert pipeline is not None
            if (
                pipeline.generators.get(pipeline.default_generator) is generator
                and pipeline.n.upper_bound() > block.window.max_calls_per_job
            ):
                raise ValueError(
                    "generation_pipeline.n exceeds openai_image.window.max_calls_per_job"
                )
        for route_id, route in routes.items():
            needed = {
                "none": {"global_edit"},
                "soft_alpha_mask": {"mask_edit"},
            }[route.openai_image_mask_transport or "none"]
            if block.max_reference_images > 0 and route.openai_image_mask_transport == "none":
                needed.add("reference_edit")
            if route.model_id != block.model_id:
                raise ValueError("OpenAI image route model identity changed")
            if not needed <= set(block.model.operations):
                raise ValueError("openai_image.model_id does not admit the edits of its route")
            if block.image_transfer_policy != "per_job_opt_in":
                raise ValueError(
                    "an OpenAI image route requires image_transfer_policy per_job_opt_in"
                )
            if route.production_eligible and block.mode != "qualified":
                raise ValueError(
                    "a production OpenAI image route requires openai_image.mode qualified"
                )
            if (
                self.correction is not None
                and route_id in self.correction.candidate_policy.route_chain
                and len(self.correction.candidate_policy.route_chain) != 1
            ):
                raise ValueError("an OpenAI image route cannot fall back to or from another editor")
        return self

    @model_validator(mode="after")
    def validate_correction_composition(self) -> RuntimeSettings:
        correction = self.correction
        if correction is None:
            return self
        if not correction.service.enabled:
            raise ValueError("configured correction runtime must enable its service")
        ordered = correction.candidate_policy.route_chain
        missing = set(ordered).difference(self.editor.services)
        if missing:
            raise ValueError("candidate policy references an unknown editor service")
        if any(not self.editor.services[service_id].enabled for service_id in ordered):
            raise ValueError("candidate policy references a disabled editor service")
        if set(ordered).difference(correction.technical_verification):
            raise ValueError("candidate policy lacks technical verification settings")
        if any(
            (images := self.editor.openai_images_for_route(service_id)) is not None
            and images.max_concurrent_requests == 1
            and not self.capacity_one_ordering_allowed(service_id)
            for service_id in ordered
        ):
            # Decision 56: concurrent correction jobs would receive 429 from a
            # capacity-one endpoint instead of overlapping, so it is never ordered,
            # except the editor-placed global-projection primary of decisions 299c and
            # 300, which only editor-placed ADD jobs may run (per job, at dispatch).
            raise ValueError("candidate policy cannot order a capacity-one Images Edit route")
        for route_id, preservation in correction.preservation.items():
            images = self.editor.openai_images_for_route(route_id)
            if (
                images is not None
                and images.reference_max_pixels is not None
                and preservation.max_resolution is not None
            ):
                # WP12-B2b QA P3-5: the reference cap runs on the request as sent, so a
                # composite downscale would record its intermediate as the "original" and
                # resample the references twice (bicubic, then LANCZOS).
                raise ValueError(
                    "a route cannot combine reference_max_pixels with composite max_resolution"
                )
        if self.service_profile == "correction" and any(
            self.editor.services[service_id].protocol == "project_editor_v1"
            for service_id in ordered
        ):
            # R2 WP12-A2 QA P2-3 (user decision 9): a standalone correction service
            # reaches every editor only through an Images Edit route. Full profiles
            # keep loading for editor-serve, qualification and the recorded R1/WP10
            # reproductions; their correction composition refuses the same routes
            # before any store opens (PM decision pending user review).
            raise ValueError("standalone correction orders editors only through Images Edit routes")
        if self.execution.max_concurrent_requests < correction.service.max_concurrent_jobs:
            raise ValueError("execution concurrency cannot undercut correction admission")
        if self.requirement_planner is None:
            raise ValueError("correction runtime requires configured requirement planning")
        if (
            correction.service.planning_timeout_seconds
            < self.requirement_planner.request_timeout_seconds
        ):
            raise ValueError("correction planning stage cannot undercut planner deadline")
        shared_openai_routes = 0
        for route_id, route in self.editor.services.items():
            if not route.enabled:
                continue
            if route.protocol == "gemini_interactions":
                if self.editor.gemini is None or not self.editor.gemini.enabled:
                    raise ValueError("enabled Gemini route requires its configured adapter")
                if route.model_id != self.editor.gemini.model:
                    raise ValueError("Gemini route model identity changed")
                if not self.policy.allow_cloud:
                    raise ValueError("enabled Gemini route requires cloud policy approval")
            elif route.protocol == "openai_images_edit":
                images = self.editor.openai_images_for_route(route_id)
                if images is None:
                    raise ValueError("enabled OpenAI Images route requires its adapter")
                if route_id not in self.editor.openai_images_routes:
                    shared_openai_routes += 1
                if route.model_id != images.model:
                    raise ValueError("OpenAI Images route model identity changed")
        if shared_openai_routes > 1:
            # The shared ``editor.openai_images`` binding serves at most one route; more
            # routes each declare their own ``editor.openai_images_routes`` entry.
            raise ValueError("OpenAI Images routes cannot share one endpoint binding")
        from image_correction.qwen_client import validate_base_url

        route_endpoints: set[str] = set()
        # R2 WP12-A2: correction reaches a managed editor through its Images Edit route,
        # so its project route is no longer ordered; editor-serve and the qualification
        # tools still select it, and its local binding is validated all the same.
        project_routes = (
            *ordered,
            *(
                service_id
                for service_id, route in self.editor.services.items()
                if route.enabled
                and route.protocol == "project_editor_v1"
                and route.backend != "external"
                and service_id not in ordered
            ),
        )
        for service_id in project_routes:
            route = self.editor.services[service_id]
            if route.protocol != "project_editor_v1":
                continue
            local = self.editor.local_for_route(service_id)
            if local is None:
                raise ValueError("project editor route lacks its exact local settings binding")
            if (
                route.base_url != local.base_url
                or route.allow_remote_endpoint != local.allow_remote_endpoint
                or route.service_api_key_file != local.service_api_key_file
            ):
                raise ValueError("project editor route endpoint or credential differs from binding")
            if local.deployment_mode == "external":
                if route.backend != "external" or local.external_protocol != route.protocol:
                    raise ValueError("external project editor route identity differs from binding")
            elif (
                route.backend != local.backend
                or (route.backend == "sdxl_inpainting" and route.model_id != SDXL_INPAINT_MODEL_ID)
                or (
                    route.backend in WEELLM_EDITOR_BACKENDS
                    and route.model_id != local.model_package_id
                )
            ):
                raise ValueError(
                    "managed project editor route backend or model differs from binding"
                )
            if (
                route.backend in WEELLM_EDITOR_BACKENDS
                and route.reference_evaluation_enabled != local.reference_evaluation_enabled
            ):
                raise ValueError("WeeLLM route reference setting differs from its local binding")
            if route.base_url is None:
                raise ValueError("project editor route endpoint is missing")
            endpoint = validate_base_url(
                route.base_url,
                allow_remote_endpoint=route.allow_remote_endpoint,
            )
            if endpoint in route_endpoints:
                raise ValueError("project editor routes cannot share one endpoint")
            route_endpoints.add(endpoint)
        service = correction.service
        segmentation = self.segmentation
        if segmentation is None:
            raise ValueError("correction runtime requires a configured segmentation binding")
        if service.support_timeout_seconds < segmentation.end_to_end_deadline_seconds:
            raise ValueError(
                "correction support stage must cover SAM worker startup plus its request deadline"
            )
        editor_budgets = [
            local.end_to_end_deadline_seconds
            for service_id in ordered
            if self.editor.services[service_id].protocol == "project_editor_v1"
            and (local := self.editor.local_for_route(service_id)) is not None
        ]
        # An Images Edit route has no project-owned worker startup; its bound is the
        # configured provider-transport timeout.
        editor_budgets.extend(
            images.request_timeout_seconds
            for service_id in ordered
            if (images := self.editor.openai_images_for_route(service_id)) is not None
        )
        editor_budgets.extend(
            self.openai_image.deadline_seconds
            for service_id in ordered
            if self.editor.services[service_id].protocol == "openai_image_api"
            and self.openai_image is not None
        )
        # Decision 282c: one candidate stage runs up to max_edit_rounds same-editor rounds.
        if editor_budgets and service.candidate_timeout_seconds < (
            service.support_timeout_seconds
            + self.execution.max_edit_rounds * max(editor_budgets)
            + service.cleanup_timeout_seconds
        ):
            raise ValueError(
                "correction candidate stage must cover support, every edit round's editor "
                "worker startup plus request deadline, and cleanup"
            )
        # R2 WP5 carry-over (a): the chained routes (ordered, then fallback) run one after
        # another inside one job, so the job budget covers planning plus one candidate
        # stage per route.
        if service.job_timeout_seconds < (
            service.planning_timeout_seconds + len(ordered) * service.candidate_timeout_seconds
        ):
            raise ValueError(
                "correction job budget must cover planning plus every ordered candidate stage"
            )
        if correction.review.mode == "automatic" and any(
            not self.editor.services[service_id].production_eligible for service_id in ordered
        ):
            raise ValueError("automatic review cannot use non-production editor routes")
        occupied_ports: set[int] = set()
        for base_url in (
            *(endpoint_urls(self.vision.endpoints) if self.vision is not None else ()),
            *endpoint_urls(segmentation.endpoints),
            *((self.editor.local.base_url,) if self.editor.local is not None else ()),
            *(local.base_url for local in self.editor.local_services.values()),
        ):
            parsed = urlsplit(base_url)
            if parsed.hostname in {"127.0.0.1", "::1"} and parsed.port is not None:
                occupied_ports.add(parsed.port)
        if self.knowledge is not None:
            occupied_ports.add(self.knowledge.api.port)
        if self.embedding is not None:
            assert self.embedding.api.port is not None
            occupied_ports.add(self.embedding.api.port)
        if correction.service.port in occupied_ports:
            raise ValueError("correction service port collides with another configured service")
        return self

    @model_validator(mode="after")
    def validate_outbound_service_key_files(self) -> RuntimeSettings:
        """Every key file in the profile has exactly one owner.

        Outbound ``service_api_key_file`` bindings to the same ``(scheme, host, port)``
        listener may share a key file (an editor route and its local binding, for
        example); bindings to different listeners never do, so one leaked or rotated
        key never spans services (WP12-A1 QA round 2). The profile's own inbound
        ``inbound_api_key_file`` values (one owner per listener section, and per
        ``service_id`` for managed editors) and ``editor.gemini.api_key_file`` join the
        same check, so no key is both a listener's inbound key and a client or provider
        key (QA round 3). Key paths are compared after separator and case
        normalization, which fails closed on case-insensitive hosts. PM decision
        pending user review. The text comparison cannot see a link, junction or hard link, so
        ``resolve_runtime_settings`` repeats it on real paths and file identity
        (``refuse_aliased_key_files``).
        """

        owners: dict[str, tuple[object, ...]] = {}
        for key_file, owner in self.key_file_bindings():
            if key_file is None:
                continue
            key = PurePosixPath(key_file.replace("\\", "/").removeprefix("./")).as_posix()
            if owners.setdefault(key.casefold(), owner) != owner:
                raise ValueError(
                    "a key file must not be shared by bindings to different service "
                    "listeners or credential roles"
                )
        return self

    def key_file_bindings(self) -> list[tuple[str | None, tuple[object, ...]]]:
        """Every key file the profile names, with the credential role that owns it."""

        bindings: list[tuple[str | None, str | None]] = []
        if self.vision is not None:
            bindings.extend(
                (url, self.vision.service_api_key_file)
                for url in endpoint_urls(self.vision.endpoints)
            )
        connections = (
            {
                name: VisionSettings.model_validate(item)
                for name, item in self.vlm.connections.items()
            }
            if self.vlm is not None
            else {}
        )
        bindings.extend(
            (url, connection.service_api_key_file)
            for connection in connections.values()
            for url in endpoint_urls(connection.endpoints)
        )
        if self.segmentation is not None:
            bindings.extend(
                (url, self.segmentation.service_api_key_file)
                for url in endpoint_urls(self.segmentation.endpoints)
            )
        locals_ = [self.editor.local, *self.editor.local_services.values()]
        bindings.extend(
            (local.base_url, local.service_api_key_file) for local in locals_ if local is not None
        )
        bindings.extend(
            (route.base_url, route.service_api_key_file) for route in self.editor.services.values()
        )
        bindings.extend(
            (images.base_url, images.service_api_key_file)
            for images in self.editor.openai_images_bindings()
        )
        if self.knowledge is not None:
            embedding = self.knowledge.embedding
            bindings.extend(
                (url, embedding.service_api_key_file) for url in endpoint_urls(embedding.endpoints)
            )
        owned: list[tuple[str | None, tuple[object, ...]]] = [
            (key_file, ("outbound", *_outbound_listener(base_url)))
            for base_url, key_file in bindings
            if key_file is not None and base_url is not None
        ]
        managed = [
            (self.segmentation, "sam3"),
            *((local, "editor") for local in locals_),
        ]
        for section, kind in managed:
            service = getattr(section, "service", None)
            if service is not None:
                owned.append((service.inbound_api_key_file, ("inbound", kind, service.service_id)))
        if self.vision is not None and self.vision.service is not None:
            owned.append((self.vision.service.inbound_api_key_file, ("inbound", "vlm")))
        for name, connection in connections.items():
            if connection.service is not None:
                owned.append((connection.service.inbound_api_key_file, ("inbound", "vlm", name)))
        if self.knowledge is not None:
            owned.append((self.knowledge.api.inbound_api_key_file, ("inbound", "knowledge")))
            # R3-A2: each scoped auto-bundle principal's key is its own credential role.
            for principal_id, principal in self.knowledge.auto_bundle.principals.items():
                owned.append(
                    (
                        principal.api_key_file,
                        ("inbound", "knowledge-service-principal", principal_id),
                    )
                )
        if self.embedding is not None:
            owned.append((self.embedding.api.inbound_api_key_file, ("inbound", "embedding")))
        if self.correction is not None:
            owned.append((self.correction.service.inbound_api_key_file, ("inbound", "correction")))
            references = self.correction.references
            client = None if references is None else references.knowledge
            if client is not None:
                # R3-A3: the client sends the scoped principal's key. In a combined
                # profile that targets its own knowledge listener this is that same
                # credential role; otherwise it is an outbound binding that still names
                # its principal, so two principals never share a key file through one
                # (or two) separate knowledge listeners (GEN-RETRIEVAL F2).
                owned.append(
                    (
                        client.api_key_file,
                        self._knowledge_client_role(
                            client.base_url, KNOWLEDGE_SERVICE_PRINCIPAL_IDS[0]
                        ),
                    )
                )
        pipeline = self.generation_pipeline
        generation_client = None if pipeline is None else pipeline.retrieval.knowledge
        if generation_client is not None:
            # GEN-RETRIEVAL: the generation client sends the generation principal's key.
            owned.append(
                (
                    generation_client.api_key_file,
                    self._knowledge_client_role(
                        generation_client.base_url, KNOWLEDGE_SERVICE_PRINCIPAL_IDS[1]
                    ),
                )
            )
        dino_client = None if pipeline is None else pipeline.acceptance.dino
        if dino_client is not None:
            # GEN-SELECT-ACCEPT: the DINO identity client sends the DINO receiver's key.
            owned.extend(
                (dino_client.api_key_file, ("outbound", *_outbound_listener(url)))
                for url in endpoint_urls(dino_client.endpoints)
            )
        if self.text_verification is not None:
            # Each OCR reader sends the key of the listener it targets (decision 347).
            owned.extend(
                (reader.api_key_file, ("outbound", *_outbound_listener(url)))
                for reader in self.text_verification.readers
                for url in endpoint_urls(reader.endpoints)
            )
        if self.editor.gemini is not None:
            owned.append((self.editor.gemini.api_key_file, ("provider", "gemini")))
        for generator in self.enabled_gemini_generators().values():
            # The generator uses the same Gemini provider credential role.
            owned.append((generator.api_key_file, ("provider", "gemini")))
        if self.vlm_diagnostic is not None:
            # The diagnostic uses the same Gemini provider credential role (R2 WP9).
            owned.append((self.vlm_diagnostic.api_key_file, ("provider", "gemini")))
        if self.claude is not None:
            owned.append((self.claude.api_key_file, ("provider", "claude")))
        if self.gemini_vlm is not None:
            # Its own credential role: never the legacy Gemini key (decision 456).
            owned.append((self.gemini_vlm.api_key_file, ("provider", "gemini_vlm")))
        if self.openai_vlm is not None and self.openai_vlm.api_key_file is not None:
            owned.append((self.openai_vlm.api_key_file, ("provider", "openai_vlm")))
        return owned

    def _knowledge_client_role(self, base_url: str, principal_id: str) -> tuple[object, ...]:
        """Credential role of the key a knowledge client sends for ``principal_id``."""

        if self._targets_own_knowledge_listener(base_url):
            return ("inbound", "knowledge-service-principal", principal_id)
        return ("outbound", *_outbound_listener(base_url), principal_id)

    def _targets_own_knowledge_listener(self, base_url: str) -> bool:
        """Whether ``base_url`` names this profile's own knowledge listener (combined profile)."""

        if self.knowledge is None:
            return False
        listener = _outbound_listener(base_url)
        own_api = self.knowledge.api
        return (listener[1].strip("[]").casefold(), listener[2]) == (
            own_api.bind_host.casefold(),
            own_api.port,
        )

    @model_validator(mode="after")
    def validate_generation_retrieval(self) -> RuntimeSettings:
        """A combined profile's generation retrieval must fit its own knowledge service.

        When the generation client targets the knowledge listener of the same profile, the
        service must serve the generation principal with a key, and k and m must fit the
        service bounds. A remote service is checked by the service itself at run time.
        """

        pipeline = self.generation_pipeline
        client = None if pipeline is None else pipeline.retrieval.knowledge
        if (
            pipeline is None
            or client is None
            or not self._targets_own_knowledge_listener(client.base_url)
        ):
            return self
        assert self.knowledge is not None
        auto = self.knowledge.auto_bundle
        principal = auto.principals.get(KNOWLEDGE_SERVICE_PRINCIPAL_IDS[1])
        if not auto.enabled or principal is None or principal.api_key_file is None:
            raise ValueError(
                "generation retrieval targets this profile's knowledge service, which needs an "
                "enabled auto-bundle route with a generation_retrieval principal key"
            )
        retrieval = pipeline.retrieval
        if (
            retrieval.max_keywords > auto.max_keywords
            or retrieval.per_keyword_max_references + retrieval.refill_reserve_per_keyword
            > auto.per_keyword_max_references
        ):
            raise ValueError("generation retrieval limits exceed the knowledge auto-bundle limits")
        # Same-profile link of the blob bound and media types, mirroring the correction check
        # (decision 740): the client bound and media set stay within what the service serves.
        if client.max_blob_bytes > auto.blobs.max_blob_bytes:
            raise ValueError("generation blob bound exceeds the knowledge blob bound")
        if set(client.allowed_media_types).difference(auto.blobs.allowed_media_types):
            raise ValueError("generation media types exceed what the knowledge service serves")
        if retrieval.catalogue_required and retrieval.concept_selection is not None:
            self._require_reference_catalogue(
                KNOWLEDGE_SERVICE_PRINCIPAL_IDS[1],
                retrieval.concept_selection,
            )
        if retrieval.concept_selection is not None:
            self._require_pool_deadline_order("generation", retrieval.concept_selection)
        return self

    def _require_pool_deadline_order(
        self, flow: str, selection: GenerationConceptSelectionSettings
    ) -> None:
        """One concept-pool hop inside this profile: the caller must outlast the service.

        A caller that leaves first turns every slow pool into its own ``knowledge_timeout`` and
        never reads the service's answer or named refusal. Only the order is a rule; how far apart
        the two values are is the profile's choice. In the same way its wait for the catalogue must
        hold one whole build attempt, or a job sent right after a start can lose its references.
        """

        assert self.knowledge is not None
        pool = self.knowledge.concept_pool
        if pool is not None and selection.pool_timeout_seconds <= pool.pool_seconds:
            raise ValueError(
                f"{flow} concept_selection.pool_timeout_seconds "
                f"({selection.pool_timeout_seconds}) must be greater than "
                f"knowledge.concept_pool.pool_seconds ({pool.pool_seconds})"
            )
        if pool is not None and selection.catalogue_wait_seconds < pool.catalogue_build_seconds:
            raise ValueError(
                f"{flow} concept_selection.catalogue_wait_seconds "
                f"({selection.catalogue_wait_seconds}) must be at least "
                f"knowledge.concept_pool.catalogue_build_seconds ({pool.catalogue_build_seconds})"
            )

    def _require_reference_catalogue(
        self,
        principal_id: str,
        selection: GenerationConceptSelectionSettings,
    ) -> None:
        assert self.knowledge is not None
        service = self.knowledge
        pool = service.concept_pool
        principal = service.auto_bundle.principals.get(principal_id)
        if (
            not service.auto_bundle.enabled
            or pool is None
            or principal is None
            or principal.api_key_file is None
            or "concepts:pool" not in principal.scopes
        ):
            raise ValueError("catalogue-bound references require the knowledge concept-pool scope")
        if pool.k > selection.max_pool_candidates:
            raise ValueError("knowledge concept pool k exceeds the reference selector bound")

    @model_validator(mode="after")
    def validate_generation_enhancement_budget(self) -> RuntimeSettings:
        """The enhancement budget is static and must fit the pipeline stage deadline.

        When a generation profile lets the VLM write or check a prompt, the enhancer's own
        deadline ``vlm.enhancement.timeout_seconds`` must cover the managed server startup
        (GPU-lease wait and model load share ``vision.startup_timeout_seconds``), every call
        and the declared ``deadline_margin_seconds``; and that deadline plus the teardown
        reserve (and one Claude window when escalation covers prompt enhancement) must fit
        ``deadlines.enhancement_seconds``. Nothing grows at run time; telemetry records the
        measured values. PM decision pending user review.
        """

        pipeline = self.generation_pipeline
        if pipeline is None or self.vlm is None:
            return self
        enhancement = pipeline.enhancement
        if (
            enhancement.mode not in {"vlm", "caller_or_vlm"}
            and not enhancement.verify_caller_supplied
        ):
            return self
        settings = self.vlm.enhancement
        margin = settings.deadline_margin_seconds
        if margin is None:
            raise ValueError(
                "vlm.enhancement.deadline_margin_seconds is required when "
                "generation_pipeline.enhancement uses the VLM"
            )
        backend = bound_backend(self, "prompt_enhancement")
        connection = (
            backend.connection
            if backend is not None and backend.provider == PROVIDER_LOCAL
            else self.vlm.descriptor("prompt_enhancer").connection
        )
        assert connection is not None
        if connection != "vision" and connection not in self.vlm.connections:
            raise ValueError(
                "vlm_backend_family_mismatch: prompt enhancement connection is not configured"
            )
        vision = (
            self.vision
            if connection == "vision"
            else VisionSettings.model_validate(self.vlm.connections[connection])
        )
        startup = 0.0
        if (
            vision is not None
            and settings.provider_id != PROVIDER_OPENAI
            and vision.deployment_mode == "managed_local"
            and vision.startup_timeout_seconds is not None
        ):
            startup = vision.startup_timeout_seconds
        required = startup + settings.call_window_seconds + margin
        if settings.timeout_seconds < required:
            raise ValueError(
                "vlm.enhancement.timeout_seconds must cover the managed startup timeout, "
                "every call and deadline_margin_seconds "
                f"(needs at least {required:g} seconds)"
            )
        planner = self.requirement_planner
        cleanup = 0.0 if planner is None else planner.cleanup_timeout_seconds
        total = settings.timeout_seconds + cleanup
        if total > pipeline.deadlines.enhancement_seconds:
            raise ValueError(
                "vlm.enhancement.timeout_seconds plus the cleanup reserve must fit "
                f"generation_pipeline.deadlines.enhancement_seconds (needs {total:g} seconds)"
            )
        return self

    @model_validator(mode="after")
    def validate_merged_vlm(self) -> RuntimeSettings:
        """R3-MERGED-VLM: ``mode: on`` replaces three separate steps and must fit their deadlines.

        The merged call replaces the planner call, the enhancer rewrite and the keyword negation
        judge, so two judges never both decide (``negation_judgement.mode: vlm`` is refused) and
        the local planner is the only chain member (any other member would be ignored). The
        derived stage budget (every local attempt, the escalation share and the planner cleanup
        reserve; no key of its own) must fit the planning deadline of each pipeline that runs it.
        """

        merged = self.merged_vlm
        if (
            merged is not None
            and merged.mode == "on"
            and self.requirement_planner is not None
            and self.requirement_planner.wire_revision == "v16"
        ):
            raise ValueError("planner_wire_revision_unsupported: merged VLM requires v15")
        claude_block = self.claude
        gemini_block = self.gemini_vlm
        # The cloud-first routes of the merged step make no local call: the Haiku arm (decision
        # 412) and the Gemini edit planner (decision 526); the edit-stage validator keeps them
        # exclusive.
        primary_arm = (
            claude_block is not None and claude_block.escalation.allows("merged_vlm_primary")
        ) or (
            gemini_block is not None
            and gemini_block.enabled
            and "edit_planner" in gemini_block.stages
        )
        if merged is None or merged.mode != "on":
            if merged is not None and merged.local_attempts is None:
                raise ValueError(
                    "merged_vlm.local_attempts and local_timeout_seconds are null only under the "
                    "primary Haiku VLM arm of a profile whose merged step is on"
                )
            return self
        if (merged.local_attempts is None) != primary_arm:
            raise ValueError(
                "merged_vlm.local_attempts and local_timeout_seconds are null exactly when "
                "claude.escalation.roles.merged_vlm_primary or the gemini_vlm stage edit_planner "
                "is on (a setting that is set there would be ignored, and one that is null "
                "elsewhere leaves no local call)"
            )
        correction = self.correction
        references = None if correction is None else correction.references
        if references is not None and references.negation_judgement.mode in {
            "vlm",
            "second_reader",
        }:
            raise ValueError(
                "merged_vlm.mode on replaces the negation judge: "
                "correction.references.negation_judgement.mode must not be vlm or second_reader"
            )
        planner = self.requirement_planner
        if planner is None or not planner.enabled:
            raise ValueError("merged_vlm.mode on needs the enabled requirement planner profile")
        if planner.planner_provider_id != PROVIDER_LOCAL:
            raise ValueError(
                "merged_vlm.mode on replaces the planner call: the edit_planner backend must be "
                "local (a cloud merged step is the merged_vlm role's own backend, not a "
                "planner backend)"
            )
        stage = merged.stage_seconds(planner.cleanup_timeout_seconds)
        pipeline = self.generation_pipeline
        if pipeline is not None and stage > pipeline.deadlines.planning_seconds:
            raise ValueError(
                "the merged_vlm stage budget (local "
                "attempts, escalation share and the planner cleanup reserve) must fit "
                f"generation_pipeline.deadlines.planning_seconds (needs {stage:g} seconds)"
            )
        if (
            pipeline is not None
            and pipeline.enabled
            and merged.candidate_check == "structured_then_vlm"
            and self.vlm is not None
            and self.vlm.enhancement.timeout_seconds + planner.cleanup_timeout_seconds
            > pipeline.deadlines.enhancement_seconds
        ):
            raise ValueError(
                "the merged candidate check timeout and cleanup must fit "
                "generation_pipeline.deadlines.enhancement_seconds"
            )
        edit_total = merged.edit_stage_seconds(planner.cleanup_timeout_seconds)
        if correction is not None and edit_total > correction.service.planning_timeout_seconds:
            raise ValueError(
                "the merged_vlm stage budget (local "
                "attempts, escalation share, the planner cleanup reserve and, under "
                "structured_then_vlm, edit_check_timeout_seconds plus one more cleanup reserve) "
                "must fit correction.service.planning_timeout_seconds "
                f"(needs {edit_total:g} seconds)"
            )
        return self

    @model_validator(mode="after")
    def validate_vlm_diagnostic(self) -> RuntimeSettings:
        """Keep the paid diagnostic arm out of every production composition.

        An enabled block needs the explicit cloud policy and a vision profile (the
        Qwen arms), and is refused next to a correction service or in a standalone
        service profile, so no deployed service can reach it. ``load_runtime_settings``
        additionally requires an ignored evaluation profile file. PM decision
        pending user review.
        """

        diagnostic = self.vlm_diagnostic
        if diagnostic is None:
            return self
        planner = self.requirement_planner
        if planner is not None and _normalized_project_path(
            planner.gemini_call_ledger_path
        ) == _normalized_project_path(diagnostic.call_ledger_path):
            raise ValueError("the VLM diagnostic needs its own Gemini call ledger")
        if not diagnostic.enabled:
            return self
        if not self.policy.allow_cloud:
            raise ValueError("an enabled VLM diagnostic requires policy.allow_cloud")
        if self.vision is None:
            raise ValueError("an enabled VLM diagnostic requires the Qwen vision profile")
        if self.correction is not None:
            raise ValueError("an enabled VLM diagnostic is refused next to a correction service")
        if self.service_profile is not None:
            raise ValueError("an enabled VLM diagnostic is refused in a service profile")
        return self

    @model_validator(mode="after")
    def validate_failure_capture_directories_are_apart(self) -> RuntimeSettings:
        """Decision 555 (1A): a failure capture shares no directory with an owned store.

        Both capture directories (the planner's and the audit's, enabled or not, because an
        overlay can enable a disabled block) must be apart from every evidence directory, store
        artifact root and call-ledger directory this profile names: equal or nested is refused
        with both key names. This is the lexical check; the write sites compare resolved paths.
        """

        planner = self.requirement_planner
        captures: list[tuple[str, str]] = [
            (
                "verification.output_failure_capture.directory",
                self.verification.output_failure_capture.directory,
            )
        ]
        pipeline = self.generation_pipeline
        if pipeline is not None and pipeline.named_claude_verification is not None:
            captures.append(
                (
                    "generation_pipeline.named_claude_verification.output_failure_capture"
                    ".directory",
                    pipeline.named_claude_verification.output_failure_capture.directory,
                )
            )
        if planner is not None:
            captures.extend(
                (
                    (
                        "requirement_planner.schema_failure_capture.directory",
                        planner.schema_failure_capture.directory,
                    ),
                    (
                        "requirement_planner.audit_failure_capture.directory",
                        planner.audit_failure_capture.directory,
                    ),
                    (
                        "requirement_planner.count_reader_failure_capture.directory",
                        planner.count_reader_failure_capture.directory,
                    ),
                )
            )
        neighbours = self.capture_neighbours()
        for key, directory in captures:
            other = neighbours.lexical_overlap(directory)
            if other is not None:
                raise ValueError(f"{key} must not overlap {other}")
        # b1fix B: a verifier capture shares no directory with a planner or audit capture (other
        # record schemas); verifier captures may share one directory (same schema, digest names).
        verifier = [item for item in captures if not item[0].startswith("requirement_planner.")]
        planner_side = [item for item in captures if item[0].startswith("requirement_planner.")]
        for key, directory in verifier:
            for other_key, other_directory in planner_side:
                if parts_overlap(_directory_parts(directory), _directory_parts(other_directory)):
                    raise ValueError(f"{key} and {other_key} must not be equal or nested")
        return self

    def capture_neighbours(self) -> CaptureNeighbours:
        """The directories and file paths a failure capture must stay apart from."""

        directories: list[tuple[str, str]] = []
        files: list[tuple[str, str]] = []
        claude = self.claude
        if claude is not None:
            directories.append(("claude.evidence_directory", claude.evidence_directory))
            directories.append(
                (
                    "claude.escalation.disagreement_directory",
                    claude.escalation.disagreement_directory,
                )
            )
            files.append(("claude.ledger.path", claude.ledger.path))
        if self.gemini_vlm is not None:
            files.append(("gemini_vlm.ledger.path", self.gemini_vlm.ledger.path))
        if self.openai_vlm is not None:
            files.append(("openai_vlm.ledger.path", self.openai_vlm.ledger.path))
        if self.openai_image is not None:
            directories.append(("openai_image.artifact_dir", self.openai_image.artifact_dir))
            files.append(("openai_image.ledger.path", self.openai_image.ledger.path))
        if self.vlm_diagnostic is not None:
            diagnostic = self.vlm_diagnostic
            directories.append(("vlm_diagnostic.evidence_directory", diagnostic.evidence_directory))
            files.append(("vlm_diagnostic.call_ledger_path", diagnostic.call_ledger_path))
        if self.requirement_planner is not None:
            files.append(
                (
                    "requirement_planner.gemini_call_ledger_path",
                    self.requirement_planner.gemini_call_ledger_path,
                )
            )
        if self.correction is not None:
            store = self.correction.store
            directories.append(("correction.store.artifact_root", store.artifact_root))
            files.append(("correction.store.database_path", store.database_path))
        pipeline = self.generation_pipeline
        if pipeline is not None:
            directories.append(
                ("generation_pipeline.store.artifact_root", pipeline.store.artifact_root)
            )
            files.append(("generation_pipeline.store.database_path", pipeline.store.database_path))
            for name, generator in pipeline.generators.items():
                if isinstance(generator, GeminiGeneratorSettings):
                    files.append(
                        (
                            f"generation_pipeline.generators.{name}.call_ledger_path",
                            generator.call_ledger_path,
                        )
                    )
        if self.vision is not None:
            directories.append(
                (
                    "vision.reasoning_evidence.output_directory",
                    self.vision.reasoning_evidence.output_directory,
                )
            )
        return CaptureNeighbours(tuple(directories), tuple(files))

    @model_validator(mode="after")
    def validate_correction_references(self) -> RuntimeSettings:
        """Keep automatic reference retrieval satisfiable by the components it drives.

        R3-A3: ``auto`` needs the Qwen planner and vision profile. On a managed-local
        Qwen the source (or candidate) plus the configured reference images must fit
        one server slot beside the largest stage output budget. Where the same profile
        declares the knowledge service, the client's per-keyword k, blob bound and media
        types must not exceed what that service serves.
        """

        correction = self.correction
        references = None if correction is None else correction.references
        if references is None or references.mode == "off":
            return self
        if self.vision is None or self.requirement_planner is None:
            raise ValueError("automatic references require the Qwen planner and vision profile")
        if not self.requirement_planner.enabled:
            raise ValueError("automatic references require an enabled requirement planner")
        if references.synthesize_absent_add and (
            self.placement_planning is None
            or not self.placement_planning.enabled
            or self.requirement_planner.audit_protocol != "observation_first_v1"
        ):
            # ADD synthesis reuses the observation-first Qwen placement path (T1).
            raise ValueError("absent-object ADD synthesis requires enabled placement planning")
        vision = self.vision
        if (
            vision.deployment_mode == "managed_local"
            and vision.context_size is not None
            and vision.server_parallel_slots is not None
            and vision.image_max_tokens is not None
        ):
            largest_output = max(
                vision.request_parameters(stage).max_output_tokens for stage in VLM_STAGE_ROLES
            )
            images = 1 + max(
                references.max_audit_reference_images, references.max_identity_reference_images
            )
            if (
                largest_output + images * vision.image_max_tokens
                >= vision.context_size // vision.server_parallel_slots
            ):
                raise ValueError(
                    "Qwen reference audit images and output must fit below per-slot context"
                )
        knowledge = self.knowledge
        client = references.knowledge
        if client is None:
            raise ValueError("references mode auto requires the knowledge client block")
        if knowledge is not None and knowledge.auto_bundle.enabled:
            auto = knowledge.auto_bundle
            reserve = (
                0 if references.catalogue is None else references.catalogue.reserve_per_keyword
            )
            if references.per_keyword_max_references + reserve > auto.per_keyword_max_references:
                raise ValueError("correction per-keyword references exceed the knowledge k")
            if client.max_blob_bytes > auto.blobs.max_blob_bytes:
                raise ValueError("correction blob bound exceeds the knowledge blob bound")
            if set(client.allowed_media_types).difference(auto.blobs.allowed_media_types):
                raise ValueError("correction media types exceed what the knowledge service serves")
            if references.max_keywords > auto.max_keywords:
                raise ValueError("correction keyword bound exceeds the knowledge keyword bound")
        if references.catalogue is not None:
            from image_correction.vlm_providers import provider_entry

            selection = references.catalogue.selection
            self._require_selection_batch_role(selection, "edit_concept_select")
            entry = provider_entry(selection.provider_id)
            if entry.factory is None:
                raise ValueError("correction catalogue selector provider has no adapter")
            if entry.cloud:
                if entry.edit_catalogue_role is None:
                    raise ValueError("correction catalogue selector provider has no edit role")
                self._validate_gemini_selection(selection, edit_role=entry.edit_catalogue_role)
            else:
                self._validate_vlm_role_selection(
                    selection,
                    flow="correction",
                    require_merged=False,
                )
            if self._targets_own_knowledge_listener(client.base_url):
                self._require_reference_catalogue(KNOWLEDGE_SERVICE_PRINCIPAL_IDS[0], selection)
                self._require_pool_deadline_order("correction", selection)
            self._require_planning_holds_catalogue(references.catalogue)
        return self

    def _require_planning_holds_catalogue(
        self, catalogue: CorrectionReferenceCatalogueSettings
    ) -> None:
        """The edit planning limit holds the catalogue stage and every other step of the gate.

        The whole gate runs under ``correction.service.planning_timeout_seconds``; when that ends
        first, the job loses its plan (``planning_outcome_ambiguous``) instead of only its
        references. ``selection.stage_seconds`` already holds the catalogue wait.
        """

        assert self.correction is not None
        stage = float(catalogue.selection.stage_seconds)
        needed = stage + self._edit_planning_seconds_beside(catalogue)
        limit = self.correction.service.planning_timeout_seconds
        if limit < needed:
            raise ValueError(
                f"correction.service.planning_timeout_seconds ({limit:g}) must hold "
                f"correction.references.catalogue.selection.stage_seconds ({stage:g}) and the "
                f"other steps of edit planning ({needed - stage:g}): needs at least {needed:g} "
                "seconds, or a job that waits for the concept catalogue loses its whole plan"
            )

    def _edit_planning_seconds_beside(
        self, catalogue: CorrectionReferenceCatalogueSettings
    ) -> float:
        """The configured time limits of every edit planning step except the catalogue stage.

        Each step counts at its own profile limit; how often it can run follows from the code
        path. Two things have no profile value and are not counted: automatic placement calls
        beyond ``max_placements_per_audit`` (the audit admits them against the planning limit) and
        the number of managed VLM starts.
        """

        correction, planner = self.correction, self.requirement_planner
        assert correction is not None and planner is not None
        references = correction.references
        assert references is not None and references.knowledge is not None
        merged = self.merged_vlm
        seconds = (
            merged.edit_stage_seconds(planner.cleanup_timeout_seconds)
            if merged is not None and merged.mode == "on"
            else planner.request_timeout_seconds
        )
        fields = planner.language_fields
        for reader in (fields.image_reader, fields.model_text_reader):
            if reader.mode == "judge":
                seconds += reader.max_total_calls * reader.timeout_seconds
        second_reader = fields.reviewed_second_reader
        negation = references.negation_judgement
        if second_reader.mode == "judge" and (
            planner.count_verdict.route == "reader" or negation.mode == "second_reader"
        ):
            # One call: the reference stage reuses the reading the audit already asked for.
            seconds += second_reader.timeout_seconds
        if negation.timeout_seconds is not None:
            splits = fields.mixed_span_repair_max_calls or 0
            seconds += (2 if splits else 1) * negation.timeout_seconds
            seconds += splits * (fields.mixed_span_repair_timeout_seconds or 0.0)
        # Protocol-bound: the verdict call and the edit call, or the full plan and its one repair.
        seconds += 2 * self._audit_request_seconds()
        placement = self.placement_planning
        if placement is not None and placement.enabled:
            # The audit's placement, and the reference stage's own when it may add an object.
            seconds += (2 if references.synthesize_absent_add else 1) * (
                placement.max_placements_per_audit
                * (1 + placement.max_schema_repairs)
                * placement.request_timeout_seconds
            )
        seconds += references.knowledge.total_deadline_seconds
        # Only picked keywords are audited: their primary references in batches, then one batch
        # round per reserve reference.
        picks = references.max_keywords
        if catalogue.selection.max_calls_per_job is not None:
            picks = min(picks, catalogue.selection.max_calls_per_job)
        batch = references.max_audit_reference_images
        audits = -(-picks * references.per_keyword_max_references // batch)
        audits += catalogue.reserve_per_keyword * -(-picks // batch)
        judge = self.local_verifier_vision("reference_judge")
        return seconds + audits * judge.request_timeout_seconds

    def _audit_request_seconds(self) -> float:
        """The time limit of one edit audit call on the provider that serves the audit."""

        backend = bound_backend(self, "audit")
        provider = PROVIDER_LOCAL if backend is None else backend.provider
        if provider == PROVIDER_CLAUDE and self.claude is not None:
            # The SDK applies the limit to each of its attempts.
            return self.claude.attempts_per_call * self.claude.request_timeout_seconds
        if provider == PROVIDER_GEMINI and self.gemini_vlm is not None:
            return self.gemini_vlm.timeout_seconds
        return self.local_verifier_vision("audit").request_timeout_seconds

    @model_validator(mode="after")
    def validate_auto_bundle_outlives_job_deadlines(self) -> RuntimeSettings:
        """An auto-reference bundle must outlive every job deadline that feeds a horizon.

        Generation allocation and correction auto-reference execution drop the whole set when
        ``bundle.expires_at <= horizon`` (``dropped_bundle_ttl_insufficient`` when the age
        limit caused it, ``dropped_rights_expiring`` when an entry's rights did). A bundle is
        frozen inside the job (``frozen_at`` is not before the job start) and expires at the
        earliest of ``frozen_at + max_age_seconds`` and the rights expiry of its entries, which
        the service only selects when they last ``min_rights_validity_seconds`` past the
        freeze. Every horizon is at most the job start plus the protected deadline, so both
        lifetimes must reach that deadline plus ``deadline_margin_seconds`` (the margin also
        covers the dispatch-time ``expiry_safety_margin_seconds`` of correction references).
        The protected deadline is the generation job deadline, the correction job deadline, and
        for generate-then-correct (the correction reuses the generation bundle and its attempts
        run up to the correction job deadline after the generation job ends) their sum. The
        runtime check itself is unchanged. A profile without the sibling section, or a
        standalone knowledge service, has no local deadline to compare; the runtime check
        reports ``dropped_bundle_ttl_insufficient`` there.
        """

        knowledge = self.knowledge
        if knowledge is None or not knowledge.auto_bundle.enabled:
            return self
        auto = knowledge.auto_bundle
        margin = auto.deadline_margin_seconds
        deadlines: list[tuple[str, float]] = []
        pipeline = self.generation_pipeline
        if pipeline is not None:
            generation = float(pipeline.deadlines.job_seconds)
            after = (
                pipeline.correction is not None and pipeline.correction.mode == "after_generation"
            )
            if after and self.correction is not None:
                deadlines.append(
                    (
                        "generation_pipeline.deadlines.job_seconds + "
                        "correction.service.job_timeout_seconds",
                        generation + self.correction.service.job_timeout_seconds,
                    )
                )
            else:
                deadlines.append(("generation_pipeline.deadlines.job_seconds", generation))
        if self.correction is not None:
            deadlines.append(
                (
                    "correction.service.job_timeout_seconds",
                    self.correction.service.job_timeout_seconds,
                )
            )
            references = self.correction.references
            if (
                references is not None
                and references.mode == "auto"
                and margin < references.expiry_safety_margin_seconds
            ):
                raise ValueError(
                    f"knowledge.auto_bundle.deadline_margin_seconds ({margin}) must be at "
                    "least correction.references.expiry_safety_margin_seconds "
                    f"({references.expiry_safety_margin_seconds:g}): a dispatch is refused "
                    "inside that margin before the bundle expires"
                )
        if not deadlines:
            return self
        key, deadline = max(deadlines, key=lambda item: item[1])
        required = deadline + margin
        for field, value, effect in (
            (
                "max_age_seconds",
                auto.max_age_seconds,
                "the bundle would expire before the job horizon and every matched reference "
                "set would be dropped as dropped_bundle_ttl_insufficient",
            ),
            (
                "min_rights_validity_seconds",
                auto.min_rights_validity_seconds,
                "a selected reference could lose its rights before the job horizon and the "
                "matched reference set would be dropped as dropped_rights_expiring",
            ),
        ):
            if value < required:
                raise ValueError(
                    f"knowledge.auto_bundle.{field} ({value}) must be at least {key} "
                    f"({deadline:g}) + knowledge.auto_bundle.deadline_margin_seconds "
                    f"({margin}) = {required:g}: {effect}"
                )
        return self

    @model_validator(mode="after")
    def validate_managed_gpu_sections_fit_the_host(self) -> RuntimeSettings:
        """A single-host profile's managed GPU sections stay inside ``execution.gpu_ids``.

        Managed sections of one profile share the host's GPUs through host leases
        (``docs/gpu-execution.md``), so a section naming a GPU the host topology does not
        select would start on hardware the dispatcher never plans for, or fail on a smaller
        host (R-132). A standalone service profile runs on its own host and is exempt; the
        managed VLM is bound to the exact list by ``validate_managed_qwen_topology``.
        """

        if self.service_profile is not None:
            return self
        host = set(self.execution.gpu_ids)
        sections: list[tuple[str, tuple[int, ...]]] = []
        segmentation = self.segmentation
        if (
            segmentation is not None
            and segmentation.deployment_mode == "managed_local"
            and segmentation.gpu_ids is not None
        ):
            sections.append(("segmentation", segmentation.gpu_ids))
        for name, local in (
            ("editor.local", self.editor.local),
            *self.editor.local_services.items(),
        ):
            if local is not None and local.deployment_mode == "managed_local" and local.gpu_ids:
                sections.append((name, local.gpu_ids))
        if self.knowledge is not None and self.knowledge.embedding.provider == "managed_local":
            sections.append(("knowledge.embedding", self.knowledge.embedding.cuda_device_indices()))
        if self.embedding is not None:
            sections.append(("embedding.engine", self.embedding.engine.cuda_device_indices()))
        for name, ids in sections:
            if not host.issuperset(ids):
                raise ValueError(
                    f"{name} selects GPUs {sorted(set(ids) - host)} outside execution.gpu_ids"
                )
        return self

    @model_validator(mode="after")
    def validate_image_service_endpoints_are_distinct(self) -> RuntimeSettings:
        """One image service endpoint serves one model across generators and editor routes.

        A generator and an editor route of the same model may share a service (Images
        Generations and Images Edit of one server); a different model behind the same
        canonical host, port and path is a copy-paste hazard that would send one model's
        requests to another's server (R3-H200-PROFILE). A disabled generator is not bound
        to its listener, so it claims nothing until it is enabled.
        """

        from image_correction.generation_registry import GeneratorSettings

        owners: dict[tuple[str | None, int, str], tuple[str, str]] = {}

        def claim(owner: str, base_url: str, model: str) -> None:
            endpoint = canonical_service_endpoint(base_url)
            first_owner, first_model = owners.setdefault(endpoint, (owner, served_model_key(model)))
            if first_model != served_model_key(model):
                raise ValueError(
                    f"{owner} and {first_owner} share one image service endpoint but "
                    "name different models"
                )

        for route_id, route in self.editor.services.items():
            images = self.editor.openai_images_for_route(route_id)
            if route.enabled and route.protocol == "openai_images_edit" and images is not None:
                claim(f"editor route {route_id}", images.base_url, images.model)
        if self.generation_pipeline is not None:
            for generator_id, generator in self.generation_pipeline.generators.items():
                if (
                    isinstance(generator, GeneratorSettings)
                    and generator.client is not None
                    and generator.enabled
                ):
                    claim(
                        f"generator {generator_id}",
                        generator.client.base_url,
                        generator.client.identity["model"],
                    )
        return self

    @model_validator(mode="after")
    def validate_planner_backend(self) -> RuntimeSettings:
        """The one planner backend, its Claude grant and its attempts (decisions 319(4), 1011)."""

        planner = self.requirement_planner
        if planner is None:
            return self
        if self.vlm_backends is None or self.vlm_role_backends is None:
            raise ValueError(
                f"{CODE_ROLE_MISSING}: requirement_planner needs vlm_backends and "
                "vlm_role_backends with the edit_planner and audit roles bound (decision 1011)"
            )
        provider = planner.planner_provider_id
        openai = self.openai_vlm
        if provider == PROVIDER_OPENAI:
            if (
                openai is None
                or openai.planner is None
                or not planner.enabled
                or not self.policy.allow_cloud
                or self.loopback_test_security is not None
                or not openai.credential_required
                or not openai.base_url.startswith("https://")
            ):
                raise ValueError("OpenAI planning requires its enabled planner and cloud grant")
            backend = bound_backend(self, PLANNER_STAGE)
            if backend is None or backend.provider != provider or backend.model_id != openai.model:
                raise ValueError("OpenAI planner binding needs the reviewed model")
            if planner.edit_fold_check.mode != "off":
                raise ValueError("OpenAI planning does not implement the edit order cross-check")
            if planner.include_source_image and openai.capability.vision is None:
                raise ValueError("OpenAI planner SOURCE requires reviewed image capability")
        claude = getattr(self, "claude", None)
        roles = claude.roles if claude is not None and claude.enabled else None
        primary_claude = roles is not None and roles.planner_primary.enabled
        if primary_claude != (provider == PROVIDER_CLAUDE):
            raise ValueError(
                "claude.roles.planner_primary.enabled must be on exactly when the edit_planner "
                f"backend is a claude one (planner backend provider: {provider})"
            )
        if provider in {PROVIDER_GEMINI, PROVIDER_CLAUDE} and not self.policy.allow_cloud:
            raise ValueError("a cloud planner backend requires policy.allow_cloud")
        if provider == PROVIDER_LOCAL:
            assert planner.local_attempts is not None
            attempts = planner.local_attempts
        elif provider == PROVIDER_GEMINI:
            assert planner.gemini_planner is not None
            attempts = 1 + planner.gemini_planner.repair_attempts
        elif provider == PROVIDER_OPENAI:
            assert openai is not None and openai.planner is not None
            attempts = openai.planner.calls_per_leg
        else:
            assert roles is not None
            attempts = roles.planner_primary.calls_per_job
        if attempts > planner.max_attempts:
            raise ValueError(
                f"requirement_planner.max_attempts {planner.max_attempts} is below the "
                f"{attempts} attempts the planner backend can make"
            )
        if provider == PROVIDER_GEMINI and self.correction is not None:
            assert planner.gemini_planner is not None
            gemini_calls = 1 + planner.gemini_planner.repair_attempts
            if self.correction.cloud_budget.max_planner_logical_calls < gemini_calls:
                raise ValueError(
                    "correction.cloud_budget.max_planner_logical_calls is below the "
                    f"{gemini_calls} Gemini planner calls one job can make"
                )
        return self

    @model_validator(mode="after")
    def validate_managed_qwen_topology(self) -> RuntimeSettings:
        planner = self.requirement_planner
        gemini_planner = planner is not None and planner.planner_provider_id == PROVIDER_GEMINI
        if gemini_planner and not self.policy.allow_cloud:
            raise ValueError("a Gemini planner backend requires policy.allow_cloud")
        if gemini_planner and (self.editor.gemini is None or not self.editor.gemini.enabled):
            raise ValueError("a Gemini planner backend requires the shared Gemini credential")
        vision = self.vision
        if vision is None or vision.deployment_mode != "managed_local":
            return self
        if planner is not None:
            assert vision.shutdown_timeout_seconds is not None
            if planner.cleanup_timeout_seconds <= vision.shutdown_timeout_seconds * 2:
                raise ValueError(
                    "planner cleanup timeout must exceed both managed Qwen stop phases"
                )
        devices = vision.server_gpu_devices or ()
        # A standalone VLM profile carries no execution section (R2 WP12-A1).
        if vision.placement == "cuda" and self.service_profile != "vlm":
            assert vision.resources is not None
            # ``resources.gpu_ids`` is ascending while the host list keeps its order, so the
            # replica devices must be the same set (B3; pre-B3 the device list mirrored it).
            if tuple(vision.resources.gpu_ids) != tuple(sorted(self.execution.gpu_ids)):
                raise ValueError("managed Qwen devices must match execution GPU IDs")
        parsed = urlsplit(vision.base_url)
        assert parsed.port is not None
        replica_count = max(1, len(devices)) if vision.server_strategy == "replicated" else 1
        last_port = parsed.port + replica_count - 1
        if last_port > 65_535:
            raise ValueError("Qwen replica port range exceeds the loopback port limit")
        occupied_ports: set[int] = set()
        service_locations: list[tuple[str, str]] = []
        if self.segmentation is not None:
            service_locations.extend(
                (self.segmentation.deployment_mode, url)
                for url in endpoint_urls(self.segmentation.endpoints)
            )
        if self.editor.local is not None:
            service_locations.append(
                (self.editor.local.deployment_mode, self.editor.local.base_url)
            )
        service_locations.extend(
            (local.deployment_mode, local.base_url) for local in self.editor.local_services.values()
        )
        for deployment_mode, base_url in service_locations:
            other = urlsplit(base_url)
            if (
                deployment_mode == "managed_local"
                and other.hostname == "127.0.0.1"
                and other.port is not None
            ):
                occupied_ports.add(other.port)
        if any(port in occupied_ports for port in range(parsed.port, last_port + 1)):
            raise ValueError("Qwen replica port range collides with another managed service")
        if vision.service is not None and vision.service.port in occupied_ports:
            raise ValueError("vision gateway port collides with another managed service")
        return self

    @model_validator(mode="after")
    def validate_vlm_role_backends(self) -> RuntimeSettings:
        """Decision 1011 (T2): every used role names one backend that agrees with the profile."""

        bind_settings(self)
        block = self.openai_vlm
        if block is not None and block.require_metadata is not True:
            role = min(OPENAI_ATTESTING_ROLES.intersection(block.window.role_limits), default=None)
            if role is not None:
                raise ValueError(f"OpenAI {role} requires openai_vlm.require_metadata=true")
        return self

    def vlm_backend_sharing(self) -> tuple[dict[str, Any], ...]:
        """The run-record list of backends that serve two or more used roles (empty: none)."""

        return tuple(record.as_json() for record in bind_settings(self))


@dataclass(frozen=True, slots=True)
class ResolvedRuntimeSettings:
    """Configuration plus normalized project-local paths, but never secret values."""

    settings: RuntimeSettings
    project_paths: ProjectPaths
    managed_paths: Mapping[str, Path]
    credential_paths: Mapping[str, Path]
    component_paths: Mapping[str, Path]
    # The resolved YAML file this configuration came from, when it was loaded from one;
    # host service sets name their members by it (R2 WP12-A1).
    config_path: Path | None = None
    service_credential_root: Path | None = None
    vlm_source_config_json: str | None = None
    ocr_claude_owner: ResolvedOcrClaudeOwner | None = None
    glossary: CompiledGlossary | None = None


@dataclass(frozen=True, slots=True)
class ResolvedOcrClaudeOwner:
    profile: Path
    settings: ClaudeSettings
    capabilities: ClaudeModelCapabilities


def placement_host_contact_fraction(settings: RuntimeSettings) -> float | None:
    """The configured host contact that support assembly applies to a SAM host mask.

    None when placement planning is absent or disabled: a hosted placement then routes
    to review in support assembly.
    """

    placement = settings.placement_planning
    if placement is None or not placement.enabled:
        return None
    return placement.min_host_contact_fraction


def placement_host_contact_base_fraction(settings: RuntimeSettings) -> float | None:
    """Configured bottom base-strip fraction for ``on`` host-contact checks, else None."""

    placement = settings.placement_planning
    if placement is None or not placement.enabled:
        return None
    return placement.host_contact_base_fraction


# Protocol-bound: the named preflight code of decision 653 (also the run record's refusal code).
REFERENCES_TRANSFER_READER_OFF = "references_transfer_reader_off"


def references_without_store_reader(settings: RuntimeSettings) -> bool:
    """Whether an automatic reference path runs with no judge reader to certify store receipts.

    Every validated store entry carries prohibited transfer phrases, and only a ``judge``
    consumer reader yields the expected receipt policy, so with the reader ``off`` (or no
    planner) every automatic reference is dropped as ``dropped_unsafe_transfer_text``. Such a
    profile cannot keep an approved reference and is refused before any job runs (decision 653).
    The predicate reads the profile only: generation retrieval and correction references are the
    automatic paths, with no bundle-server or per-family special case."""

    pipeline = settings.generation_pipeline
    correction = settings.correction
    automatic = (pipeline is not None and pipeline.retrieval.mode == "auto") or (
        correction is not None
        and correction.references is not None
        and correction.references.mode == "auto"
    )
    if not automatic:
        return False
    planner = settings.requirement_planner
    return planner is None or planner.language_fields.model_text_reader.mode != "judge"


def correction_store_identity_payload(settings: CorrectionSettings) -> dict[str, Any]:
    """Project inert retry policy out of identity only; profile dumps stay complete."""
    payload = settings.store.model_dump(mode="json")
    if _omit_off_references(settings.references):
        payload.pop("handoff_max_attempts")
        payload.pop("handoff_retry_backoff_seconds")
    return payload


def runtime_settings_identity_payload(settings: RuntimeSettings) -> dict[str, Any]:
    """Runtime evidence projection, distinct from reconstructable profile data."""
    payload = settings.model_dump(mode="json")
    if settings.vlm_backends is not None and settings.vlm_role_backends is not None:
        # Decision 1011 Q5. Aliases label jobs. Evidence binds the full definitions
        # and each role's selection, including connection, capabilities and member order.
        definitions = payload["vlm_backends"]
        ordered = sorted(definitions.values(), key=lambda item: json.dumps(item, sort_keys=True))

        def position(name: str) -> int | None:
            # Identical aliases share the first position, independent of declaration order.
            # The unresolved case is defensive for settings constructed without validation.
            return ordered.index(definitions[name]) if name in definitions else None

        payload["vlm_backends"] = ordered
        payload["vlm_role_backends"] = {
            role: [position(name) for name in value] if isinstance(value, list) else position(value)
            for role, value in payload["vlm_role_backends"].items()
        }
    if settings.glossary is None:
        # Decision 980: a disabled glossary keeps pre-change runtime identity digests.
        payload.pop("glossary", None)
    if settings.knowledge is not None:
        knowledge = payload["knowledge"]
        # Decision 1196: required disabled store settings are only omitted from identity.
        for name in ("image_vectors", "reference_selection"):
            if knowledge[name] is None:
                knowledge.pop(name)
        if settings.knowledge.api.curator_context is None:
            # A disabled Curator context preserves the pre-AUD-005 runtime identity.
            knowledge["api"].pop("curator_context")
    if (
        settings.knowledge is not None
        and settings.knowledge.concept_pool is not None
        and settings.knowledge.concept_pool.restorer_priming_timeout_seconds is None
    ):
        # KNOWPRIME: priming that is off keeps the identity a pool profile had before the key.
        payload["knowledge"]["concept_pool"].pop("restorer_priming_timeout_seconds")
    vision_profiles = [payload["vision"]]
    if settings.vlm is not None:
        vision_profiles.extend(payload["vlm"]["connections"].values())
    for vision in vision_profiles:
        if vision is not None and vision.get("sampling_temperature_max") == (
            LEGACY_VISION_SAMPLING_TEMPERATURE_MAX
        ):
            vision.pop("sampling_temperature_max")
    if settings.editor is not None:
        editor = payload["editor"]
        for local in (editor["local"], *editor["local_services"].values()):
            if local is not None and local["max_negative_prompt_characters"] == (
                LEGACY_SDXL_NEGATIVE_PROMPT_MAX_CHARACTERS
            ):
                local.pop("max_negative_prompt_characters")
    if settings.vlm is not None and not settings.vlm.enhancement.same_intent.enabled:
        # A disabled comparison keeps the pre-787 identity of an existing profile.
        payload["vlm"]["enhancement"].pop("same_intent")
    if settings.vlm is not None and settings.vlm.enhancement.rewrite_check_order == "reader_first":
        # The order every profile had before the key keeps its identity; the other one changes it.
        payload["vlm"]["enhancement"].pop("rewrite_check_order")
    if (
        settings.claude is not None
        and settings.claude.roles.planner_primary.max_fresh_attempts_after_safety_block == 0
    ):
        # Decision 1083: no re-ask makes the calls a profile made before the key.
        payload["claude"]["roles"]["planner_primary"].pop("max_fresh_attempts_after_safety_block")
    if (
        settings.placement_planning is not None
        and settings.placement_planning.host_contact_base_fraction == 1.0
    ):
        # Full-box base contact preserves pre-change profile identity digests.
        payload["placement_planning"].pop("host_contact_base_fraction", None)
    count = settings.count_verification
    if count is not None and count.generation is None:
        payload["count_verification"].pop("generation", None)
    if (
        count is not None
        and count.qualification is not None
        and count.qualification.report_path is None
    ):
        # An explicit null retains the identity of the former threshold-only block.
        payload["count_verification"]["qualification"].pop("report_path", None)
    if settings.correction is not None:
        payload["correction"]["store"] = correction_store_identity_payload(settings.correction)
        # A prompt-syntax table (decision 589), not run configuration: keeps pre-change digests.
        payload["correction"].pop("declared_kind_keys")
        service = settings.correction.service
        legacy_placement_bytes = min(
            service.max_metadata_bytes, LEGACY_PLACEMENT_PROPOSAL_MAX_BYTES
        )
        if service.max_placement_proposal_bytes == legacy_placement_bytes:
            payload["correction"]["service"].pop("max_placement_proposal_bytes")
        if service.max_stopped_placement_evidence_bytes == legacy_placement_bytes:
            payload["correction"]["service"].pop("max_stopped_placement_evidence_bytes")
        if settings.correction.source_marks.mode == "off":
            payload["correction"].pop("source_marks", None)
        elif not settings.correction.source_marks.mark_inventory.enabled:
            # Decision 840: a disabled inventory is inert, so a shadow identity stays unchanged.
            payload["correction"]["source_marks"].pop("mark_inventory", None)
        references = settings.correction.references
        if references is not None and not references.multipass.enabled:
            block = payload["correction"].get("references")
            if block is not None:
                block.pop("multipass", None)
        # An ``off`` block and a ``ledger`` negation block are inert: omitted from the identity so
        # every digest of a profile written before they were dumped stays put (G9b moved the
        # omission here from the model, which now dumps its profile completely).
        if _omit_off_references(references):
            payload["correction"].pop("references", None)
        elif references is not None:
            block = payload["correction"]["references"]
            if references.catalogue is None:
                block.pop("catalogue", None)
            elif references.catalogue.selection.batch is None:
                block["catalogue"]["selection"].pop("batch")
            if references.negation_judgement.mode == "ledger":
                block.pop("negation_judgement", None)
            # Decision 683: explicitly refusing preserves the original reuse behavior.
            if references.frozen_reuse_unproven_negation == "refuse":
                block.pop("frozen_reuse_unproven_negation", None)
        # A disabled object-fit block is inert (nulls only): omit it so OFF digests stay put.
        if not settings.correction.object_fit.enabled:
            payload["correction"].pop("object_fit", None)
        # Decision 1048: both dispatch keys off is today's behaviour; omitted so no digest moves.
        if not settings.correction.planning_dispatch.any_enabled:
            payload["correction"].pop("planning_dispatch", None)
        elif not settings.correction.planning_dispatch.unplanned_from_generation:
            # Decision 1052: with the generation key off its three dependants are off too (load
            # refuses otherwise), so a profile with only the older keys keeps its digest.
            for name in (
                "unplanned_from_generation",
                "implied_whole_image_scope",
                "after_unplanned_violation",
                "deliver_unplanned_edit",
            ):
                payload["correction"]["planning_dispatch"].pop(name, None)
        # Decisions 1065 and 1066: each extension key is inert while off, so it is left out then
        # and a profile with only the older keys keeps its digest.
        dispatch_payload = payload["correction"].get("planning_dispatch", {})
        for name in (
            "after_unobserved_target",
            "carry_unsent_inputs",
            "after_unusable_planner_reply",
        ):
            if dispatch_payload.get(name) is False:
                dispatch_payload.pop(name)
        # Decision 1064: ``direct`` requires the exclusion, so ``false`` alone is today's text.
        if not settings.correction.editor_text.exclude_changed_from_keep:
            payload["correction"].pop("editor_text", None)
        # Decision 973: ``all`` keeps the pre-973 mask dilation scope and identity.
        for preservation_payload in payload["correction"]["preservation"].values():
            if preservation_payload.get("mask_dilation_scope") == "all":
                preservation_payload.pop("mask_dilation_scope", None)
    if settings.generation_pipeline is not None:
        generation = payload["generation_pipeline"]
        if settings.generation_pipeline.part_instruction is None:
            generation.pop("part_instruction")
        concept_selection = generation["retrieval"].get("concept_selection")
        if concept_selection is not None and concept_selection["batch"] is None:
            concept_selection.pop("batch")
        # Legacy sends the pre-selector grammar and retains its qualification identity.
        if settings.generation_pipeline.acceptance.predicate_negatives == "legacy":
            payload["generation_pipeline"]["acceptance"].pop("predicate_negatives")
        retrieval = settings.generation_pipeline.retrieval
        if not retrieval.catalogue_required:
            payload["generation_pipeline"]["retrieval"].pop("catalogue_required", None)
        leak_check = settings.generation_pipeline.acceptance.candidate_leak_check
        if leak_check.mode == "off" and leak_check.watermark_check == "off":
            # An inert off/off candidate leak check preserves pre-C3 identity digests.
            payload["generation_pipeline"]["acceptance"].pop("candidate_leak_check", None)
        if settings.generation_pipeline.enhancement.untrusted_ledger == "skip":
            # Decision 1071: ``skip`` is the behaviour before the key existed, so no digest moves.
            payload["generation_pipeline"]["enhancement"].pop("untrusted_ledger", None)
    # T-LANG-MODEL-FIRST: ``language_fields.mode: off`` is the wire-v7 protocol and prompt V22 byte
    # for byte, so its inert block is omitted and every pre-existing identity digest stays put;
    # ``required`` is part of the identity (a different prompt, schema and authority list).
    planner = settings.requirement_planner
    if planner is not None and planner.language_fields.mode == "off":
        payload["requirement_planner"].pop("language_fields", None)
    # Decision 589: a profile with no Claude reader window (``role_limits.reader`` 0) is the
    # profile it was before the role existed, so the role's three rows are omitted and every
    # pre-existing identity digest stays put; an enabled reader is part of the identity.
    claude = settings.claude
    if claude is not None and not claude.roles.reader.enabled:
        block = payload["claude"]
        block["roles"].pop("reader", None)
        block["ledger"]["role_limits"].pop("reader", None)
        block["role_inference"].pop("reader", None)
        modes = block.get("role_response_format_modes")
        if isinstance(modes, dict):
            modes.pop("reader", None)
            if not modes:
                block.pop("role_response_format_modes", None)
    return payload


def runtime_settings_profile_payload(
    settings: RuntimeSettings, *, mode: Literal["json", "python"] = "json"
) -> dict[str, object]:
    """Serialize settings as a profile mapping that ``load_runtime_settings`` accepts.

    General dumps omit inert reference and null placement blocks for compatibility.
    Restore those declarations for a lossless profile round trip; identity projections
    are separate. Keep omitted stage-override fields omitted, as their validators require.
    """

    if not isinstance(settings, RuntimeSettings):
        raise ConfigurationError("runtime settings are invalid")
    raw = settings.model_dump(mode=mode)
    if settings.correction is not None and settings.correction.references is not None:
        raw["correction"]["references"] = settings.correction.references.model_dump(mode=mode)
    if settings.vision is not None:
        raw["vision"]["stage_overrides"] = settings.vision.stage_overrides.model_dump(
            mode=mode, exclude_unset=True
        )
    if settings.placement_planning is None and settings.service_profile in {None, "correction"}:
        raw["placement_planning"] = None
    if settings.merged_vlm is None and settings.service_profile in {None, "correction"}:
        raw["merged_vlm"] = None
    if settings.glossary is None and settings.service_profile in {None, "correction"}:
        raw["glossary"] = None
    return raw


def _revalidate_runtime_settings(settings: RuntimeSettings) -> RuntimeSettings:
    """Recheck even constructed nested values before deriving credential authority."""

    if not isinstance(settings, RuntimeSettings):
        raise ConfigurationError("service credential profile is invalid")
    # Stage override validators require omitted fields to stay omitted. Pydantic's
    # full dump expands their optional fields to null, unlike the source profile.
    return RuntimeSettings.model_validate(runtime_settings_profile_payload(settings, mode="python"))


def project_service_secret_loader(resolved: ResolvedRuntimeSettings) -> SecretLoader:
    """Select the strict loader for service keys after revalidating mode and root identity."""

    if not isinstance(resolved, ResolvedRuntimeSettings):
        raise ConfigurationError("service credential context is missing")
    try:
        paths = ProjectPaths(resolved.project_paths.root)
        mode = resolved.settings.loopback_test_security
        if resolved.vlm_source_config_json is not None:
            from .vlm_selection import validated_role_source

            source, _ = validated_role_source(resolved)
            mode = source.loopback_test_security
        elif mode is not None:
            mode = _revalidate_runtime_settings(resolved.settings).loopback_test_security
        expected = (
            None
            if mode is None
            else _resolve_loopback_credential_root(paths, mode.credential_project_root)
        )
    except (AttributeError, TypeError, ValueError, OSError):
        raise ConfigurationError("service credential context is invalid") from None
    if expected != resolved.service_credential_root:
        raise ConfigurationError("service credential context does not match its profile")
    return SecretLoader(paths if expected is None else ProjectPaths(expected))


def outbound_ca_forbidden_secret_root(resolved: object) -> Path | None:
    """Return the run credential root a public CA bundle must stay outside.

    A test-mode profile only gets its root from the typed, revalidated context, so a
    duck-typed object can never leave the temporary private directory unchecked. Normal
    mode keeps the optional lookup that lets test doubles omit the attribute.
    """

    settings = getattr(resolved, "settings", None)
    if getattr(settings, "loopback_test_security", None) is None:
        return getattr(resolved, "service_credential_root", None)
    if not isinstance(resolved, ResolvedRuntimeSettings):
        raise ConfigurationError("service credential context is missing")
    project_service_secret_loader(resolved)
    return resolved.service_credential_root


@dataclass(frozen=True, slots=True, repr=False)
class RuntimeServiceSecretLoader:
    """Recheck the selected service credential root at each lazy read."""

    resolved: ResolvedRuntimeSettings

    def load(self, configured_path: str | Path) -> LoadedSecret:
        return project_service_secret_loader(self.resolved).load(configured_path)

    def __repr__(self) -> str:
        return "RuntimeServiceSecretLoader(<redacted>)"


def loopback_test_security_identity(
    resolved: ResolvedRuntimeSettings,
) -> dict[str, str] | None:
    """Return a validated test-only evidence identity without changing normal hashes."""

    mode = getattr(resolved.settings, "loopback_test_security", None)
    if mode is None:
        return None
    project_service_secret_loader(resolved)
    assert resolved.service_credential_root is not None
    return {
        "mode": mode.mode,
        "credential_project_root": str(resolved.service_credential_root),
    }


_MANAGED_PATHS: dict[str, tuple[str, frozenset[str]]] = {
    "cache_root": ("cache_root", frozenset({".cache"})),
    "temp_root": ("temp_root", frozenset({".tmp"})),
    "output_root": ("output_root", frozenset({"runs"})),
}


def _resolve_direct_secret(project_paths: ProjectPaths, configured_path: str) -> Path:
    relative = Path(configured_path)
    if relative.is_absolute() or len(relative.parts) != 2 or relative.parts[0] != ".secrets":
        raise ConfigurationError("credential path must be a direct child of .secrets")
    return project_paths.resolve(relative, approved_directories={".secrets"})


def _require_enhancement_generation_support(
    settings: RuntimeSettings, project_paths: ProjectPaths
) -> None:
    """Refuse an enhancement mode that a managed WeeLLM listener is not qualified for."""

    selection = settings.vlm
    if selection is None or selection.enhancement.mode == "off":
        return
    message = (
        f"vlm.enhancement.mode {selection.enhancement.mode} requires the managed WeeLLM "
        "generation qualification evidence to list enhanced_prompt"
    )
    # Each enabled managed generator carries its own qualification evidence.
    for generation in settings.enabled_generation_clients():
        if generation.runtime != "managed_weellm":
            continue
        request = generation.request
        if request.mode != "qualified" or request.evidence_path is None:
            raise ConfigurationError(message)
        try:
            path = project_paths.resolve(
                request.evidence_path, approved_directories={"runs"}, require_exists=True
            )
            with path.open("rb") as handle:
                data = handle.read((1 << 20) + 1)
            if len(data) > 1 << 20 or hashlib.sha256(data).hexdigest() != request.evidence_sha256:
                raise ValueError
            report = strict_generation_json(data)
            fields = report["supported_fields"]
        except (OSError, ProjectPathError, ValueError, KeyError, TypeError):
            raise ConfigurationError(message) from None
        if not isinstance(fields, list) or "enhanced_prompt" not in fields:
            raise ConfigurationError(message)


def _verify_preservation_metrics(settings: RuntimeSettings, project_paths: ProjectPaths) -> None:
    """Fail at load unless every configured metric can run and every ``gate`` is calibrated."""

    correction = settings.correction
    if correction is None:
        return
    for route, profile in correction.technical_verification.items():
        metric = profile.preservation_metric
        if metric is None:
            continue
        if importlib.util.find_spec("numpy") is None:
            raise ConfigurationError(
                f"correction.technical_verification.{route}.preservation_metric "
                "requires numpy, which is not installed"
            )
        calibration = metric.calibration
        if profile.outside_support_mode != "gate" or calibration is None:
            continue
        label = f"correction.technical_verification.{route}.preservation_metric.calibration"
        try:
            path = project_paths.resolve(
                calibration.manifest_path,
                approved_directories={"configs", "runs"},
                require_exists=True,
            )
            manifest = load_manifest(path, expected_sha256=calibration.manifest_sha256)
            verify_pre_registration(
                project_paths.resolve(
                    calibration.pre_registration_path,
                    approved_directories={"docs", "configs", "runs"},
                    require_exists=True,
                ),
                expected_sha256=manifest.pre_registration_sha256,
            )
            validate_gate_precondition(
                manifest,
                route_id=route,
                parameters=metric.parameters,
                max_miss_rate_upper_bound=calibration.max_miss_rate_upper_bound,
                confidence=calibration.confidence,
            )
        except (ProjectPathError, CalibrationError) as error:
            raise ConfigurationError(f"{label}: gate requires calibration; {error}") from error


def _verify_attestation_listings(settings: RuntimeSettings) -> None:
    """Decisions 537, 564: re-check at resolve time every ``attesting_providers`` listing.

    The validators below refuse a verifier whose provider the profile does not list, but
    ``model_copy`` and ``model_construct`` skip validators (production uses both), so a settings
    object built that way could attest through an unlisted provider. This repeats each of those
    listing rules from the object itself, one place for the whole class (the validators stay):
    the reference verifier, both model-memory confirmers (decision 1011 retired the Claude
    verification escalation with the other fallbacks), the Claude and Gemini count counters, a
    cloud SAM translator under ``use: attest`` and the Gemini edit verifier. The ``local``
    model-memory confirmer needs no listing.
    """

    listed = settings.verification.attesting_providers

    def require(provider: str, subject: str) -> None:
        if not verifier_may_attest(provider, listed):
            raise ConfigurationError(
                f"{subject} needs {provider} listed in verification.attesting_providers"
            )

    pipeline = settings.generation_pipeline
    if pipeline is not None:
        reference = pipeline.retrieval.reference_verification
        if pipeline.enabled and reference is not None and reference.mode == "on":
            require(
                reference.provider_id,
                "generation_pipeline.retrieval.reference_verification.provider_id",
            )
        if pipeline.enabled and pipeline.acceptance.identity_judge.provider_id != PROVIDER_LOCAL:
            # Decision 950: a cloud identity verdict gates a pass; ``local`` is the judge every
            # earlier profile ran and needs no listing.
            require(
                pipeline.acceptance.identity_judge.provider_id,
                "generation_pipeline.acceptance.identity_judge.provider_id",
            )
        memory = pipeline.model_memory_pass
        if memory is not None and memory.mode == "on":
            for confirmer in memory.confirmers:
                if confirmer.provider_id != PROVIDER_LOCAL:
                    require(
                        PROVIDER_GEMINI
                        if confirmer.provider_id == PROVIDER_GEMINI
                        else PROVIDER_CLAUDE,
                        "a model_memory_pass confirmer",
                    )
    if settings.verification.provider_id in (PROVIDER_GEMINI, PROVIDER_OPENAI):
        require(settings.verification.provider_id, "verification.provider_id")
    if pipeline is not None and pipeline.enabled:
        generation = settings.generation_verification
        if generation.provider_id == PROVIDER_OPENAI and not verifier_may_attest(
            PROVIDER_OPENAI, generation.attesting_providers
        ):
            raise ConfigurationError(
                "generation_verifier needs openai listed in its effective attesting_providers"
            )
    count = settings.count_verification
    if count is None:
        return
    if count.claude is not None:
        require(PROVIDER_CLAUDE, "a claude count counter")
    if count.gemini is not None:
        require(PROVIDER_GEMINI, "a gemini count counter")
    concept = None if count.sam is None else count.sam.concept_provider_id
    if count.use == "attest" and concept in {PROVIDER_CLAUDE, PROVIDER_GEMINI}:
        require(concept, f"a {concept} sam concept provider under use: attest")


def _verify_count_qualification(settings: RuntimeSettings, project_paths: ProjectPaths) -> None:
    """Fail at load unless ``use: attest`` presents a bound, passing report (R-073, R-256).

    Checked here as well as in the validator: ``model_copy`` and ``model_construct`` bypass
    validators, so the gate never trusts the literal alone.
    """

    block = settings.count_verification
    if block is not None and block.generation is not None and block.generation.use == "attest":
        from .generation_count_reader import verified_generation_route

        try:
            verified_generation_route(settings, project_paths)
        except ValueError as error:
            raise ConfigurationError(f"count_verification.generation: {error}") from error
    if block is None or block.use != "attest":
        return
    label = "count_verification"
    qualification = block.qualification
    if qualification is None or qualification.report_path is None:
        raise ConfigurationError(f"{label}: use attest requires a bound qualification report")
    if block.route not in COUNT_ATTEST_READER_ROUTES:
        # Never a profile that loads as attesting while no job can read its route.
        raise ConfigurationError(
            f"{label}: count route {block.route} has no production reader; use qualify_only"
        )
    from image_correction.count_qualification import CountQualificationError, verified_route

    try:
        verified_route(settings, project_paths)
    except CountQualificationError as error:
        raise ConfigurationError(f"{label}: {error}") from error


def refuse_aliased_key_files(settings: RuntimeSettings, project_root: Path) -> None:
    """Refuse one key file reached through two credential roles by any path or link.

    The text comparison of ``validate_outbound_service_key_files`` misses a symlink, a junction
    or a hard link to the same credential. This compares the resolved real path (case folded where
    the platform is case-insensitive) and, when both files exist, the file identity
    (``os.path.samefile``: device and index). It only calls ``stat``; no credential is read.
    """

    entries: list[tuple[str, tuple[object, ...], str]] = []
    for key_file, owner in settings.key_file_bindings():
        if key_file is None:
            continue
        joined = os.path.join(project_root, key_file.replace("\\", "/"))
        entries.append((joined, owner, os.path.normcase(os.path.realpath(joined))))
    for index, (first, first_owner, first_real) in enumerate(entries):
        for second, second_owner, second_real in entries[index + 1 :]:
            if first_owner == second_owner:
                continue
            try:
                same_file = first_real == second_real or os.path.samefile(first, second)
            except OSError:
                same_file = False  # a missing file has no identity; its real path already differs
            if same_file:
                raise ConfigurationError(
                    "a key file must not be reached by two credential roles through a link, "
                    "junction, hard link or alternate path"
                )


def _resolve_embedding_snapshot_path(
    project_paths: ProjectPaths, binding: KnowledgeEmbeddingSettings
) -> Path:
    assert binding.snapshot_path is not None
    if binding.family == MISTRAL_EMBEDDING_FAMILY:
        from .mistral_multimodal_embedding_artifacts import resolve_mistral_snapshot_path

        return resolve_mistral_snapshot_path(project_paths.root, binding.snapshot_path)
    return project_paths.resolve(binding.snapshot_path, approved_directories={"models"})


def resolve_runtime_settings(
    settings: RuntimeSettings,
    project_root: str | Path,
    *,
    role_vision: VisionSettings | None = None,
) -> ResolvedRuntimeSettings:
    """Resolve every managed location against one explicit project root.

    An already validated role connection can replace the transport for path and credential
    resolution. Source-wide evidence and qualification always use the original profile.
    """

    project_paths = ProjectPaths(Path(project_root))
    if settings.named_edit_verification is not None:
        from image_correction.named_edit_manifest import validate_edit_capacity
        from image_correction.named_edit_verification import validate_named_edit_profile

        try:
            validate_named_edit_profile(settings)
            validate_edit_capacity(project_paths, settings)
        except (OSError, ValueError) as error:
            raise ConfigurationError("named edit registration refused") from error
    refuse_aliased_key_files(settings, project_paths.root)
    _verify_preservation_metrics(settings, project_paths)
    _verify_attestation_listings(settings)
    _verify_count_qualification(settings, project_paths)
    _require_enhancement_generation_support(settings, project_paths)
    if settings.vlm is not None:

        def resolve_connection_paths(value: object) -> None:
            if isinstance(value, dict):
                for name, item in value.items():
                    if isinstance(item, str) and name.endswith(("_path", "_file", "_directory")):
                        project_paths.resolve(
                            item, approved_directories=APPROVED_PROJECT_DIRECTORIES | {"configs"}
                        )
                    elif isinstance(item, dict):
                        resolve_connection_paths(item)

        for connection in settings.vlm.connections.values():
            resolve_connection_paths(
                VisionSettings.model_validate(connection).model_dump(mode="json")
            )
    if settings.dino is not None:
        # Resolve links/junctions as part of configuration loading, before any worker.
        for name, directories in (
            ("snapshot_path", {"models"}),
            ("cache_path", {".cache"}),
            ("temp_path", {".tmp"}),
            ("fp16_evidence_path", {"runs"}),
        ):
            value = getattr(settings.dino, name)
            if value is not None:
                path = project_paths.resolve(value, approved_directories=directories)
                if name == "snapshot_path" and not path.is_relative_to(
                    project_paths.root / "models" / "n4"
                ):
                    raise ConfigurationError("DINO snapshot must resolve inside models/n4")
    if settings.ocr is not None:
        # Same rule as DINO: links and junctions resolve at load time, before any worker.
        for name, directories in (
            ("weights_path", {"models"}),
            ("cache_path", {".cache"}),
            ("temp_path", {".tmp"}),
        ):
            value = getattr(settings.ocr, name)
            # The VLM reader holds no weights, cache or temp tree (its fields are null).
            if value is None:
                continue
            path = project_paths.resolve(value, approved_directories=directories)
            if name == "weights_path" and not path.is_relative_to(
                project_paths.root / "models" / "ocr"
            ):
                raise ConfigurationError("OCR weights must resolve inside models/ocr")
        # The reader venv is a project-root sibling of .venv, outside the artifact directories.
        if settings.ocr.venv_path is not None:
            from .ocr_settings import check_resolved_venv  # ocr_settings imports this module

            try:
                check_resolved_venv(
                    project_paths.root,
                    project_paths.resolve(settings.ocr.venv_path, approved_directories=None),
                )
            except ValueError as error:
                raise ConfigurationError(str(error)) from None
    # Reparse durable field values: model_construct and model_copy(update=...) bypass
    # Pydantic validators and cannot grant the temporary credential mode.
    if settings.loopback_test_security is not None:
        settings = _revalidate_runtime_settings(settings)
    test_security = settings.loopback_test_security
    credential_root = (
        None
        if test_security is None
        else _resolve_loopback_credential_root(project_paths, test_security.credential_project_root)
    )
    if credential_root is not None:
        for destination in _loopback_outbound_destinations(settings):
            ca_file = getattr(destination, "tls_ca_bundle_file", None)
            if ca_file is not None:
                try:
                    validate_ca_bundle_location(
                        project_paths, ca_file, forbidden_secret_root=credential_root
                    )
                except OutboundTlsError:
                    raise ConfigurationError(
                        "loopback test CA bundle location is invalid"
                    ) from None
    role_source_config_json = None
    if role_vision is not None:
        # Source-wide checks above include every connection, credential owner and report. The
        # selected transport must be one of those validated connections. Do not re-run profile
        # validators with the primary vision swapped: other roles still use the source primary.
        allowed = [settings.require_vision()]
        if settings.vlm is not None:
            allowed.extend(
                VisionSettings.model_validate(connection)
                for connection in settings.vlm.connections.values()
            )
        if role_vision not in allowed:
            raise ConfigurationError("role vision is not a configured source connection")
        role_source_config_json = json.dumps(runtime_settings_profile_payload(settings))
        settings = settings.model_copy(update={"vision": role_vision})
    service_paths = project_paths if credential_root is None else ProjectPaths(credential_root)
    managed: dict[str, Path] = {}
    for result_name, (field_name, approved) in _MANAGED_PATHS.items():
        configured = getattr(settings.paths, field_name)
        managed[result_name] = project_paths.resolve(configured, approved_directories=approved)

    credentials: dict[str, Path] = {}
    if settings.model_setup is not None and settings.model_setup.hf_token_file is not None:
        credentials["huggingface"] = _resolve_direct_secret(
            project_paths, settings.model_setup.hf_token_file
        )
    if settings.editor.gemini is not None:
        credentials["gemini"] = _resolve_direct_secret(
            project_paths,
            settings.editor.gemini.api_key_file,
        )
    components: dict[str, Path] = {}
    if settings.knowledge is not None:
        components.update(
            knowledge_database=project_paths.resolve(
                settings.knowledge.store.database_path,
                approved_directories={"data"},
            ),
            knowledge_blob_root=project_paths.resolve(
                settings.knowledge.store.blob_root,
                approved_directories={"data"},
            ),
            knowledge_index=project_paths.resolve(
                settings.knowledge.index.snapshot_path,
                approved_directories={"data"},
            ),
        )
        if settings.knowledge.concept_retrieval is not None:
            components["knowledge_concept_catalogue"] = project_paths.resolve(
                settings.knowledge.concept_retrieval.catalogue_directory,
                approved_directories={"data"},
            )
        embedding = settings.knowledge.embedding
        if embedding.provider == "managed_local":
            assert embedding.snapshot_path is not None
            assert embedding.cache_path is not None
            assert embedding.temp_path is not None
            components.update(
                knowledge_embedding_snapshot=_resolve_embedding_snapshot_path(
                    project_paths, embedding
                ),
                knowledge_embedding_cache=project_paths.resolve(
                    embedding.cache_path,
                    approved_directories={".cache"},
                ),
                knowledge_embedding_temp=project_paths.resolve(
                    embedding.temp_path,
                    approved_directories={".tmp"},
                ),
            )
        else:
            assert embedding.capability_evidence_path is not None
            components["knowledge_embedding_capability_evidence"] = project_paths.resolve(
                embedding.capability_evidence_path,
                approved_directories={"configs", "runs"},
            )
    if settings.embedding is not None:
        service_engine = settings.embedding.engine
        assert service_engine.snapshot_path is not None
        assert service_engine.cache_path is not None
        assert service_engine.temp_path is not None
        components.update(
            embedding_snapshot=_resolve_embedding_snapshot_path(project_paths, service_engine),
            embedding_cache=project_paths.resolve(
                service_engine.cache_path, approved_directories={".cache"}
            ),
            embedding_temp=project_paths.resolve(
                service_engine.temp_path, approved_directories={".tmp"}
            ),
        )
    if settings.claude is not None:
        credentials["claude"] = _resolve_direct_secret(project_paths, settings.claude.api_key_file)
        components.update(resolve_claude_storage(project_paths, settings.claude))
        if settings.claude.enabled:
            load_capabilities(project_paths, settings.claude)
    if settings.gemini_vlm is not None:
        # Resolved (never read) even while disabled, so a bad path fails at load.
        credentials["gemini_vlm"] = _resolve_direct_secret(
            project_paths, settings.gemini_vlm.api_key_file
        )
        components["gemini_vlm_ledger"] = project_paths.resolve(
            settings.gemini_vlm.ledger.path, approved_directories={".tmp", "runs"}
        )
        components["gemini_vlm_job_manifest"] = project_paths.resolve(
            settings.gemini_vlm.window.job_manifest_path,
            approved_directories={"configs"},
            require_exists=settings.gemini_vlm.enabled,
        )
        if settings.gemini_vlm.enabled:
            # The pinned digest, decision and call-limit table are checked at load.
            manifest = load_gemini_job_manifest(project_paths, settings.gemini_vlm)
            settings._validate_gemini_edit_manifest(settings.gemini_vlm, manifest)
    if settings.openai_vlm is not None:
        block = settings.openai_vlm
        if block.api_key_file is not None:
            credentials["openai_vlm"] = _resolve_direct_secret(project_paths, block.api_key_file)
        components["openai_vlm_ledger"] = project_paths.resolve(
            block.ledger.path, approved_directories={".tmp", "runs"}
        )
        components["openai_vlm_job_manifest"] = project_paths.resolve(
            block.window.job_manifest_path, approved_directories={"configs"}, require_exists=True
        )
        audit_planner = settings.requirement_planner
        if audit_planner is not None and audit_planner.audit_provider_id == PROVIDER_OPENAI:
            grants = block.registered(
                project_paths, audit_calls=settings._openai_audit_calls(audit_planner)
            )
        else:
            grants = block.registered(project_paths)
        if block.edit_verifier is not None:
            backend = bound_backend(settings, "edit_verifier")
            if backend is None or any(
                len(grant.receipts("edit_verifier"))
                > min(settings.verification.max_images, backend.capabilities.max_images)
                for grant in grants.values()
            ):
                raise ConfigurationError(
                    "OpenAI edit verifier grant exceeds the selected verifier or backend capacity"
                )
        if block.planner is not None:
            planner = settings.requirement_planner
            assert planner is not None
            if any(
                grant.mode == "edit"
                and PLANNER_STAGE in grant.roles
                and bool(grant.receipts(PLANNER_STAGE)) != planner.include_source_image
                for grant in grants.values()
            ):
                raise ConfigurationError(
                    "OpenAI planner SOURCE grants must match the planner profile"
                )
    if settings.openai_image is not None:
        image_block = settings.openai_image
        components["openai_image_ledger"] = project_paths.resolve(
            image_block.ledger.path, approved_directories={".tmp", "runs"}
        )
        components["openai_image_artifacts"] = project_paths.resolve(
            image_block.artifact_dir, approved_directories={"runs"}
        )
        if image_block.mode != "disabled":
            # The pinned manifest and the live record are read before any job can be accepted.
            image_block.resolve_grants(project_paths)
            image_block.read_qualification(project_paths)
    if settings.requirement_planner is not None:
        components["gemini_call_ledger"] = project_paths.resolve(
            settings.requirement_planner.gemini_call_ledger_path,
            approved_directories={".tmp", "runs"},
        )
    if settings.generation_pipeline is not None:
        for name, generator in settings.generation_pipeline.generators.items():
            if isinstance(generator, GeminiGeneratorSettings):
                # Resolved (never read) even while disabled, so a bad path fails at load.
                credentials[f"generation_gemini_{name}"] = _resolve_direct_secret(
                    project_paths, generator.api_key_file
                )
                components[f"generation_gemini_{name}_call_ledger"] = project_paths.resolve(
                    generator.call_ledger_path, approved_directories={".tmp", "runs"}
                )
            elif isinstance(generator, GeneratorSettings) and generator.prompt_budget is not None:
                # Containment is checked at load even while the directory is absent; the
                # counter verifies its files when it is built (R-245).
                components[f"generation_prompt_tokenizer_{name}"] = project_paths.resolve(
                    generator.prompt_budget.tokenizer_path, approved_directories={"models"}
                )
    if settings.vlm_diagnostic is not None:
        # Resolved (never read) even while disabled, so a bad path fails at load.
        credentials["vlm_diagnostic_gemini"] = _resolve_direct_secret(
            project_paths, settings.vlm_diagnostic.api_key_file
        )
        components["vlm_diagnostic_call_ledger"] = project_paths.resolve(
            settings.vlm_diagnostic.call_ledger_path,
            approved_directories={".tmp", "runs"},
        )
        components["vlm_diagnostic_evidence"] = project_paths.resolve(
            settings.vlm_diagnostic.evidence_directory,
            approved_directories={"runs"},
        )
        if components["vlm_diagnostic_call_ledger"] == components.get("gemini_call_ledger"):
            raise ConfigurationError("the VLM diagnostic needs its own Gemini call ledger")
    if settings.correction is not None:
        components.update(
            correction_database=project_paths.resolve(
                settings.correction.store.database_path,
                approved_directories={"data", "runs"},
            ),
            correction_artifact_root=project_paths.resolve(
                settings.correction.store.artifact_root,
                approved_directories={"runs"},
            ),
        )
    if settings.generation_pipeline is not None:
        generation_store = settings.generation_pipeline.store
        components.update(
            generation_database=project_paths.resolve(
                generation_store.database_path,
                approved_directories={"data", "runs"},
            ),
            generation_artifact_root=project_paths.resolve(
                generation_store.artifact_root,
                approved_directories={"runs"},
            ),
        )
        if components["generation_database"] == components["generation_artifact_root"]:
            raise ConfigurationError("the generation database and artifact root must differ")
    segmentation = settings.segmentation
    optional_model_paths = {
        "segmentation_snapshot": (
            segmentation.model_snapshot_path if segmentation is not None else None
        ),
    }
    if settings.vision is not None:
        optional_model_paths.update(
            vision_artifact_manifest=settings.vision.artifact_manifest_path,
            vision_gguf=settings.vision.gguf_model_path,
            vision_mmproj=settings.vision.mmproj_path,
        )
    if settings.editor.local is not None:
        optional_model_paths.update(
            editor_snapshot=settings.editor.local.model_snapshot_path,
            editor_transformer_gguf=settings.editor.local.transformer_gguf_path,
            editor_text_encoder_gguf=settings.editor.local.text_encoder_gguf_path,
        )
    for name, configured in optional_model_paths.items():
        if configured is not None:
            components[name] = project_paths.resolve(
                configured,
                approved_directories={"models"},
            )
    if settings.vision is not None:
        components["vision_reasoning_evidence"] = project_paths.resolve(
            settings.vision.reasoning_evidence.output_directory,
            approved_directories={"runs"},
        )
    if settings.vision is not None and settings.vision.runtime_executable_path is not None:
        components["vision_runtime_executable"] = project_paths.resolve(
            settings.vision.runtime_executable_path,
            approved_directories={"build", "models"},
        )
    if settings.vision is not None and settings.vision.runtime_artifact_manifest_path is not None:
        components["vision_runtime_manifest"] = project_paths.resolve(
            settings.vision.runtime_artifact_manifest_path,
            approved_directories={"configs", "models"},
        )
    if segmentation is not None and segmentation.artifact_manifest_path is not None:
        components["segmentation_artifact_manifest"] = project_paths.resolve(
            segmentation.artifact_manifest_path,
            approved_directories={"configs"},
        )
    if segmentation is not None and segmentation.service is not None:
        for name, configured in (
            (
                "segmentation_capability_evidence",
                segmentation.service.capability_evidence_path,
            ),
            (
                "segmentation_concurrency_evidence",
                segmentation.service.concurrency_evidence_path,
            ),
        ):
            if configured is not None:
                components[name] = project_paths.resolve(
                    configured,
                    approved_directories={"runs"},
                )
    if (
        settings.editor.local is not None
        and settings.editor.local.artifact_manifest_path is not None
    ):
        components["editor_artifact_manifest"] = project_paths.resolve(
            settings.editor.local.artifact_manifest_path,
            approved_directories={"configs"},
        )
    if settings.editor.local is not None:
        for name, configured in (
            (
                "editor_transformer_artifact_manifest",
                settings.editor.local.transformer_artifact_manifest_path,
            ),
            (
                "editor_text_encoder_artifact_manifest",
                settings.editor.local.text_encoder_artifact_manifest_path,
            ),
        ):
            if configured is not None:
                components[name] = project_paths.resolve(
                    configured,
                    approved_directories={"configs"},
                )
        if settings.editor.local.service is not None:
            for name, configured in (
                (
                    "editor_capability_evidence",
                    settings.editor.local.service.capability_evidence_path,
                ),
                (
                    "editor_concurrency_evidence",
                    settings.editor.local.service.concurrency_evidence_path,
                ),
            ):
                if configured is not None:
                    components[name] = project_paths.resolve(
                        configured,
                        approved_directories={"runs"},
                    )
    for service_id, local in settings.editor.local_services.items():
        for name, configured, directory in (
            ("snapshot", local.model_snapshot_path, "models"),
            ("transformer_gguf", local.transformer_gguf_path, "models"),
            ("text_encoder_gguf", local.text_encoder_gguf_path, "models"),
            ("artifact_manifest", local.artifact_manifest_path, "configs"),
            ("transformer_manifest", local.transformer_artifact_manifest_path, "configs"),
            ("text_encoder_manifest", local.text_encoder_artifact_manifest_path, "configs"),
            (
                "capability_evidence",
                local.service.capability_evidence_path if local.service else None,
                "runs",
            ),
            (
                "concurrency_evidence",
                local.service.concurrency_evidence_path if local.service else None,
                "runs",
            ),
        ):
            if configured is not None:
                components[f"editor_route:{service_id}:{name}"] = project_paths.resolve(
                    configured, approved_directories={directory}
                )
    if settings.editor.openai_images is not None:
        components["openai_images_capability_evidence"] = project_paths.resolve(
            settings.editor.openai_images.capability_evidence_path,
            approved_directories={"configs", "runs"},
        )
        if settings.editor.openai_images.prompt_tokenizer_path is not None:
            components["openai_images_prompt_tokenizer"] = project_paths.resolve(
                settings.editor.openai_images.prompt_tokenizer_path,
                approved_directories={"models"},
            )
    for route_id, images in settings.editor.openai_images_routes.items():
        if images.prompt_tokenizer_path is not None:
            # Decision 64: the approved tokenizer stays under models/ like its snapshot.
            components[f"openai_images_route:{route_id}:prompt_tokenizer"] = project_paths.resolve(
                images.prompt_tokenizer_path, approved_directories={"models"}
            )
        components[f"openai_images_route:{route_id}:capability_evidence"] = project_paths.resolve(
            images.capability_evidence_path,
            approved_directories={"configs", "runs"},
        )
    for service_id, service in settings.editor.services.items():
        if service.http_qualification is not None:
            http_output = project_paths.resolve(
                service.http_qualification.output_directory,
                approved_directories={"runs"},
            )
            if not http_output.is_relative_to(managed["output_root"]):
                raise ConfigurationError("HTTP qualification output must be under output_root")
            components[f"editor_route:{service_id}:http_output"] = http_output
        if service.http_evidence_path is not None:
            components[f"editor_route:{service_id}:http_evidence"] = project_paths.resolve(
                service.http_evidence_path,
                approved_directories={"runs"},
            )
        if service.capability_evidence_path is not None:
            components[f"editor_route:{service_id}:external_evidence"] = project_paths.resolve(
                service.capability_evidence_path,
                approved_directories={"runs"},
            )
        if service.service_api_key_file is not None:
            credentials[f"editor_route:{service_id}"] = _resolve_direct_secret(
                service_paths,
                service.service_api_key_file,
            )
        if service.gemini_concurrency_evidence_path is not None:
            components[f"editor_route:{service_id}:gemini_concurrency_evidence"] = (
                project_paths.resolve(
                    service.gemini_concurrency_evidence_path,
                    approved_directories={"runs"},
                )
            )
        if service.gemini_reference_evidence_path is not None:
            components[f"editor_route:{service_id}:gemini_reference_evidence"] = (
                project_paths.resolve(
                    service.gemini_reference_evidence_path,
                    approved_directories={"runs"},
                )
            )
    if settings.vision is not None and settings.vision.service_api_key_file is not None:
        credentials["qwen_service"] = _resolve_direct_secret(
            service_paths,
            settings.vision.service_api_key_file,
        )
    if segmentation is not None and segmentation.service_api_key_file is not None:
        credentials["sam3_service"] = _resolve_direct_secret(
            service_paths,
            segmentation.service_api_key_file,
        )
    if settings.editor.local is not None and settings.editor.local.service_api_key_file is not None:
        credentials["editor_service"] = _resolve_direct_secret(
            service_paths,
            settings.editor.local.service_api_key_file,
        )
    if (
        settings.editor.openai_images is not None
        and settings.editor.openai_images.service_api_key_file is not None
    ):
        credentials["openai_images_service"] = _resolve_direct_secret(
            service_paths,
            settings.editor.openai_images.service_api_key_file,
        )
    for route_id, images in settings.editor.openai_images_routes.items():
        if images.service_api_key_file is not None:
            credentials[f"openai_images_route:{route_id}"] = _resolve_direct_secret(
                service_paths,
                images.service_api_key_file,
            )
    dino_client = (
        None
        if settings.generation_pipeline is None
        else settings.generation_pipeline.acceptance.dino
    )
    if dino_client is not None:
        credentials["generation_dino_service"] = _resolve_direct_secret(
            service_paths, dino_client.api_key_file
        )
    if settings.text_verification is not None:
        for reader in settings.text_verification.readers:
            credentials[f"text_reader:{reader.reader_id}"] = _resolve_direct_secret(
                service_paths, reader.api_key_file
            )
    if (
        settings.knowledge is not None
        and settings.knowledge.embedding.provider == "openai_embeddings"
    ):
        assert settings.knowledge.embedding.service_api_key_file is not None
        credentials["knowledge_embedding_service"] = _resolve_direct_secret(
            service_paths,
            settings.knowledge.embedding.service_api_key_file,
        )
    glossary: CompiledGlossary | None = None
    if settings.glossary is not None:
        try:
            glossary_path, glossary = load_configured_glossary(settings.glossary, project_paths)
        except GlossaryError as error:
            raise ConfigurationError("glossary CSV could not be loaded") from error
        components["glossary"] = glossary_path
    return ResolvedRuntimeSettings(
        settings=settings,
        project_paths=project_paths,
        managed_paths=MappingProxyType(managed.copy()),
        credential_paths=MappingProxyType(credentials.copy()),
        component_paths=MappingProxyType(components.copy()),
        service_credential_root=credential_root,
        glossary=glossary,
        vlm_source_config_json=role_source_config_json,
    )


def load_runtime_settings(
    config_path: str | Path,
    project_root: str | Path,
    *,
    encoded: bytes | None = None,
) -> ResolvedRuntimeSettings:
    """Load one project-local YAML file without reading either configured credential."""

    try:
        project_paths = ProjectPaths(Path(project_root))
        resolved_config = project_paths.resolve(
            config_path,
            approved_directories={"configs"},
            require_exists=True,
        )
        if encoded is None:
            with resolved_config.open("rb") as handle:
                encoded = handle.read(MAX_CONFIG_BYTES + 1)
        if len(encoded) > MAX_CONFIG_BYTES:
            raise ConfigurationError("configuration exceeds the size limit")
        raw = load_profile_yaml(encoded.decode("utf-8"))
    except (OSError, ProjectPathError, UnicodeError, yaml.YAMLError) as error:
        raise ConfigurationError("configuration could not be loaded") from error
    if not isinstance(raw, dict):
        raise ConfigurationError("configuration root must be a mapping")
    for section, old, new in (
        ("requirement_planner", "qwen_provider", "provider and vlm.roles.planner"),
        ("vlm_diagnostic", "stage_providers", "stage_routes"),
    ):
        if isinstance(raw.get(section), dict) and old in raw[section]:
            raise ConfigurationError(f"legacy {section}.{old} is refused; migrate to {new}")
    if "generation" in raw:
        raise ConfigurationError(LEGACY_GENERATION_MESSAGE)
    vlm_raw = raw.get("vlm")
    if isinstance(vlm_raw, dict):
        roles_raw = vlm_raw.get("roles")
        if isinstance(roles_raw, dict) and "verifier" in roles_raw:
            raise ConfigurationError(LEGACY_VERIFIER_ROLE_MESSAGE)
        enhancement_raw = vlm_raw.get("enhancement")
        if isinstance(enhancement_raw, dict) and "enabled" in enhancement_raw:
            raise ConfigurationError(
                "legacy vlm.enhancement.enabled is refused; migrate to mode "
                "(off, caller_supplied or vlm)"
            )
    if isinstance(raw.get("vision"), dict) and "vlm" not in raw:
        raise ConfigurationError(
            "vision requires explicit vlm role descriptors; migrate the profile"
        )
    # Correction permissions and preservation may never be selected by omission.
    if "policy" in raw or raw.get("service_profile") in {None, "correction"}:
        policy_profile = raw.get("policy")
        for key in (
            "preservation_mode",
            "allow_global_edit",
            "allow_partial_result",
            "change_kind_ceiling",
        ):
            if not isinstance(policy_profile, dict) or key not in policy_profile:
                raise ConfigurationError(
                    f"policy.{key} is required explicitly in every policy profile"
                )
    correction_profile = raw.get("correction")
    if isinstance(correction_profile, dict):
        technical = correction_profile.get("technical_verification")
        if isinstance(technical, dict):
            for route, profile in technical.items():
                for key in ("outside_support_mode", "max_outside_support_change_ratio"):
                    if not isinstance(profile, dict) or key not in profile:
                        raise ConfigurationError(
                            f"correction.technical_verification.{route}.{key} "
                            "is required explicitly"
                        )
                metric_block = profile.get("preservation_metric")
                if profile["outside_support_mode"] == "gate" and not (
                    isinstance(metric_block, dict)
                    and isinstance(metric_block.get("calibration"), dict)
                ):
                    raise ConfigurationError(
                        f"correction.technical_verification.{route}.outside_support_mode: "
                        "gate requires calibration; configure preservation_metric.calibration "
                        "with a hash-bound manifest"
                    )
    # R2 WP12-A1: every YAML profile states whether it is a full single-host profile
    # (null) or one standalone service, and a full profile states its SAM 3 binding.
    # Omission would otherwise silently select the full-profile composition.
    if "service_profile" not in raw:
        raise ConfigurationError("configuration must declare service_profile explicitly")
    segmentation_profile = raw.get("segmentation")
    service_profile = raw.get("service_profile")
    if service_profile is None and not isinstance(segmentation_profile, dict):
        raise ConfigurationError(
            "a full single-host profile must declare segmentation explicitly as a mapping"
        )
    if service_profile in {"sam3", "correction"} and not isinstance(segmentation_profile, dict):
        raise ConfigurationError(
            "service profile must declare segmentation explicitly as a mapping"
        )
    if isinstance(segmentation_profile, dict):
        missing_sam_admission = {
            key for key in SAM3_ADMISSION_BATCHING_FIELDS if segmentation_profile.get(key) is None
        }
        if missing_sam_admission:
            missing_key = sorted(missing_sam_admission)[0]
            raise ConfigurationError(f"segmentation must declare {missing_key} explicitly")
    # R2 WP9: the paid diagnostic arm is declared in every profile, and an enabled
    # block is accepted only from an ignored evaluation profile file, so no tracked
    # development or production profile can switch it on.
    if "vlm_diagnostic" not in raw:
        raise ConfigurationError("configuration must declare vlm_diagnostic explicitly")
    # S4 (decision 371): the replica bound is a deployment choice, never selected by omission.
    scaling_profile = raw.get("scaling")
    if not isinstance(scaling_profile, dict) or "max_replicas" not in scaling_profile:
        raise ConfigurationError("configuration must declare scaling.max_replicas explicitly")
    # S2 (decision 371): how long a stop lets owned work finish is a deployment choice; a null
    # value would leave the listener without a drain, so it is refused like an omission.
    if scaling_profile.get("drain_deadline_seconds") is None:
        raise ConfigurationError(
            "configuration must declare scaling.drain_deadline_seconds explicitly"
        )
    # S6 (decisions 371, 418): scale-to-zero is a user choice, never selected by omission or by a
    # service name; a null is refused like an omission.
    scale_keys = ("workload_class", "min_replicas", "idle_period_seconds")
    if any(scaling_profile.get(key) is None for key in scale_keys):
        raise ConfigurationError(
            "configuration must declare scaling.workload_class, scaling.min_replicas and "
            "scaling.idle_period_seconds explicitly"
        )
    # S1 (decisions 371, 373): the signal behaviour is a deployment choice, never selected by
    # omission.
    signals_profile = raw.get("signals")
    if not isinstance(signals_profile, dict) or not {
        "retry_after_seconds",
        "metrics_enabled",
        "ready_public",
    } <= set(signals_profile):
        raise ConfigurationError(
            "configuration must declare signals.retry_after_seconds, signals.metrics_enabled "
            "and signals.ready_public explicitly"
        )
    # C2: every correction profile states whether added-object placement is configured;
    # an explicit null disables it and such additions route to review.
    if raw.get("service_profile") in {None, "correction"} and "placement_planning" not in raw:
        raise ConfigurationError(
            "configuration must declare placement_planning explicitly "
            "(placement_planning: null disables it)"
        )
    # R3-MERGED-VLM: the merged step is declared in every profile that can host the call, so
    # omission never selects a behaviour (merged_vlm: null keeps the separate path).
    if raw.get("service_profile") in {None, "correction"} and "merged_vlm" not in raw:
        raise ConfigurationError(
            "configuration must declare merged_vlm explicitly (merged_vlm: null disables it)"
        )
    diagnostic_profile = raw.get("vlm_diagnostic")
    if "named_edit_verification" in raw and (
        raw["named_edit_verification"] is None
        or resolved_config.relative_to(project_paths.root).parent.as_posix()
        != _VLM_DIAGNOSTIC_PROFILE_DIRECTORY
        or not resolved_config.name.endswith(".local.yaml")
    ):
        raise ConfigurationError("named edit requires an explicit evaluation local profile")
    if isinstance(diagnostic_profile, dict) and diagnostic_profile.get("enabled") is True:
        relative_config = resolved_config.relative_to(project_paths.root)
        if (
            relative_config.parent.as_posix() != _VLM_DIAGNOSTIC_PROFILE_DIRECTORY
            or not relative_config.name.endswith(".local.yaml")
        ):
            raise ConfigurationError(
                "an enabled VLM diagnostic is accepted only from an ignored "
                "configs/evaluation/*.local.yaml profile"
            )
    vision_profile = raw.get("vision")
    planner_profile = raw.get("requirement_planner")
    if (
        isinstance(planner_profile, dict)
        and planner_profile.get("enabled") is True
        and planner_profile.get("provider") is not None
        and not isinstance(vision_profile, dict)
    ):
        raise ConfigurationError(
            "enabled configured-vision planner requires an explicit vision profile"
        )
    if isinstance(vision_profile, dict):
        if vision_profile.get("model_alias") == QWEN4_LMF691_MODEL_ID and (
            resolved_config.relative_to(project_paths.root).parent.as_posix()
            != _VLM_DIAGNOSTIC_PROFILE_DIRECTORY
            or not resolved_config.name.endswith(".local.yaml")
        ):
            raise ConfigurationError("the Qwen4 measurement requires an evaluation local profile")
        required_inference_fields = {
            "runtime",
            "structured_output",
            "server_reasoning",
            "server_reasoning_budget_tokens",
            "thinking",
            "thinking_budget_tokens",
            "sampling_temperature",
            "sampling_top_p",
            "sampling_top_k",
            "sampling_min_p",
            "sampling_presence_penalty",
            "sampling_frequency_penalty",
            "sampling_repetition_penalty",
            "sampling_seed",
            "sampling_stop",
            "stage_overrides",
            "reasoning_evidence",
            "max_output_tokens",
        }
        if required_inference_fields.difference(vision_profile):
            raise ConfigurationError("vision profile must declare inference settings explicitly")
    # Decision 980: full/correction profiles must explicitly declare glossary (null disables it).
    if raw.get("service_profile") in {None, "correction"} and "glossary" not in raw:
        raise ConfigurationError(
            "configuration must declare glossary explicitly (glossary: null disables it)"
        )
    try:
        settings = RuntimeSettings.model_validate(raw)
        resolved = resolve_runtime_settings(settings, project_paths.root)
    except (ValueError, TypeError, OverflowError) as error:
        # OverflowError: an int beyond the float range met a custom ``float()`` or float
        # comparison in a validator; it is a refused value like any other.
        if isinstance(error, ValidationError):
            for issue in error.errors(include_input=False):
                detail = issue.get("ctx", {}).get("error")
                if isinstance(detail, (_OcrThreadCountError, _PendingStoreSettingError)):
                    raise ConfigurationError(str(detail)) from error
        raise ConfigurationError("configuration did not pass validation") from error
    if settings.correction is not None:
        # Lazy: ``prompt_segments`` imports ``audit_plan``, which imports this module.
        from image_correction.prompt_segments import bind_profile_declared_kind_keys

        bind_profile_declared_kind_keys(settings.correction)
    # Decision 1011: sharing a backend between roles is allowed; log it once per process start.
    warn_shared_backends(bind_settings(settings))
    return replace(resolved, config_path=resolved_config)


def load_service_settings(
    config_path: str | Path,
    project_root: str | Path,
    kind: ServiceProfileKind,
    *,
    encoded: bytes | None = None,
) -> ResolvedRuntimeSettings:
    """Load a profile for one serve command and require that it is that service's profile.

    A full single-host profile (``service_profile: null``) remains accepted as the
    ``managed_local`` development mode; a standalone profile of another kind is rejected.
    """

    resolved = load_runtime_settings(config_path, project_root, encoded=encoded)
    declared = resolved.settings.service_profile
    if declared is not None and declared != kind:
        raise ConfigurationError(f"profile is a {declared} service profile, not {kind}")
    return resolved
