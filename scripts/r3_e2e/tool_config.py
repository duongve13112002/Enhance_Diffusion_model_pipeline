"""Validated evaluation configuration; material defaults live in the example YAML."""

from __future__ import annotations

import hashlib
import re
import stat
from pathlib import Path, PureWindowsPath
from typing import Any, Literal, Self

import yaml
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictFloat,
    StrictInt,
    StrictStr,
    model_validator,
)

from image_correction.auto_reference_safety import transfer_text_is_safe
from image_correction.json_depth import MAX_STORED_JSON_DEPTH, loads_bounded
from image_correction.references import (
    EDITOR_INPUT_ROLES,
    STANDARD_PROHIBITED_TRANSFERS,
    AssertionStatus,
    ReferenceRole,
)

# Safety-bound official API identities; arbitrary endpoints would permit SSRF.
COMMONS_API = "https://commons.wikimedia.org/w/api.php"
OPENVERSE_API = "https://api.openverse.org/v1/images/"
PRIVATE_AREA = Path("data/private/r3-e2e")
# Protocol-bound: the contracts.RegistryId pattern the knowledge records require for ids.
REGISTRY_ID = r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$"
# Protocol-bound anonymous limits of the two search APIs (sources in the a4 task record).
# Commons: ApiQueryImageInfo::TRANSFORM_LIMIT bounds the thumbnails one call renders (the
# search limit itself allows 500). Openverse: restricted_features.MAX_PAGE_SIZE.anonymous and
# MAX_RESULT_COUNT.anonymous (= 12 pages of 20); a request above either is refused.
COMMONS_MAX_PAGE_SIZE = 50
OPENVERSE_ANONYMOUS_MAX_PAGE_SIZE = 20
OPENVERSE_ANONYMOUS_MAX_DEPTH = 240
# Protocol-bound signed 64-bit backend seed envelope and parser budget.
SEED_MAX = (1 << 63) - 1
CONFIG_BYTES = 1 << 20
LICENSE_ID_PATTERN = r"(?:CC0-[0-9]+(?:\.[0-9]+)+|CC-[A-Z0-9]+(?:-[A-Z0-9]+)*-[0-9]+(?:\.[0-9]+)+)"


class ToolError(ValueError):
    """Fixed category refusal, without upstream response or credential payloads."""


def license_identity(tag: str, deed: str, port: str | None = None) -> str:
    """Validate a CC identifier/deed wire pair without interpreting permission prose."""
    if re.fullmatch(LICENSE_ID_PATTERN, tag) is None:
        raise ToolError("invalid_license_identity")
    family, version = tag.rsplit("-", 1)
    base = (
        f"/publicdomain/zero/{version}"
        if family == "CC0"
        else f"/licenses/{family[3:].lower()}/{version}"
    )
    if port is not None:
        if not port.isascii() or not port.islower() or not port.isalpha():
            raise ToolError("invalid_license_identity")
        base += "/" + port
    prefix = next(
        (
            value
            for value in (
                "https://creativecommons.org",
                "http://creativecommons.org",
                "//creativecommons.org",
            )
            if deed.startswith(value + "/")
        ),
        None,
    )
    if (
        prefix is None
        or re.fullmatch(
            re.escape(base) + r"(?:/|/deed\.[a-z]{2,3}(?:[-_][A-Za-z0-9]{2,8}){0,2}|/legalcode)?",
            deed[len(prefix) :],
        )
        is None
    ):
        raise ToolError("license_url_mismatch")
    return tag


def reserved_component(value: str) -> bool:
    """Windows device namespace is forbidden on every supported platform."""
    return bool(
        re.fullmatch(
            r"CON|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³]", value.split(".")[0].rstrip(" ").upper()
        )
    )


def project_path(root: Path, value: str | Path, *, area: Path | None = None) -> Path:
    """Reject traversal, links/reparse points, device paths and secret paths."""
    root = root.absolute()
    text = str(value)
    parts = text.replace("\\", "/").split("/")
    if not text.strip() or any(p.casefold() in {"..", ".secrets"} for p in parts):
        raise ToolError("unsafe_path")
    if text.startswith(("\\\\", "//")) or "\x00" in text:
        raise ToolError("unsafe_path")
    supplied = Path(value)
    if PureWindowsPath(text).drive and not supplied.is_absolute():
        raise ToolError("unsafe_path")
    candidate = supplied if supplied.is_absolute() else root / supplied
    for component in (*reversed(candidate.parents), candidate):
        # Windows trailing dots/spaces and NTFS streams must not bypass identity checks.
        if (
            component.name.endswith((".", " "))
            or ":" in component.name
            or reserved_component(component.name)
        ):
            raise ToolError("unsafe_path")
        try:
            info = component.lstat()
        except FileNotFoundError:
            continue
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & getattr(
            stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0
        ):
            raise ToolError("linked_path")
    if not root.is_dir():
        raise ToolError("missing_root")
    path = candidate.resolve()
    if not path.is_relative_to(root.resolve()) or path == root.resolve():
        raise ToolError("outside_project")
    if area is not None and not path.is_relative_to(root.resolve() / area):
        raise ToolError("outside_private_area")
    return path


class StrictModel(BaseModel):
    model_config = ConfigDict(
        extra="forbid", frozen=True, hide_input_in_errors=True, allow_inf_nan=False
    )


class CollectorConfig(StrictModel):
    commons_endpoint: StrictStr
    openverse_endpoint: StrictStr
    user_agent: StrictStr
    # Counts and byte budgets below are profile values without a source ceiling (decision 315);
    # the consistency validator ties them to each other, and the page sizes follow the API.
    per_concept_limit: StrictInt = Field(ge=1)
    total_limit: StrictInt = Field(ge=1)
    minimum_total: StrictInt = Field(ge=1)
    max_pages_per_query: StrictInt = Field(ge=1)
    # Commons gsrlimit (results per search page).
    page_size: StrictInt = Field(ge=1, le=COMMONS_MAX_PAGE_SIZE)
    # Openverse page_size: the collector is anonymous, so the anonymous limit is the ceiling.
    openverse_page_size: StrictInt = Field(ge=1, le=OPENVERSE_ANONYMOUS_MAX_PAGE_SIZE)
    max_total_bytes: StrictInt = Field(ge=1)  # The user-approved storage budget, per profile.
    # Part of max_total_bytes that image admission never uses: the end-of-run report (and review
    # records) must still fit when the images fill the cap. Declared in every profile.
    report_reserve_bytes: StrictInt = Field(ge=1)
    max_bytes: StrictInt = Field(ge=1)
    max_pixels: StrictInt = Field(ge=1)
    max_api_bytes: StrictInt = Field(ge=1)
    # Long side requested from the source API (Commons iiurlwidth/iiurlheight). Commons may
    # round a request up to a pregenerated size (T360589), so the accepted delivered long
    # side has its own ceiling. Both are user storage/quality choices, declared in every profile.
    rendition_long_side: StrictInt = Field(ge=1)
    rendition_max_long_side: StrictInt = Field(ge=1)
    accepted_licenses: list[StrictStr] = Field(min_length=1)
    request_timeout: StrictFloat = Field(gt=0)
    retries: StrictInt = Field(ge=0)
    backoff_seconds: StrictFloat = Field(gt=0)
    max_backoff_seconds: StrictFloat = Field(gt=0)
    requests_per_second: StrictFloat = Field(gt=0)  # The client rate this profile chooses.
    max_consecutive_throttles: StrictInt = Field(ge=1)
    output_directory: StrictStr
    # Directory of --metadata-only reports: each run writes one new file inside it (N-6).
    report_directory: StrictStr
    network_enabled: StrictBool

    @model_validator(mode="after")
    def consistency(self) -> Self:
        if self.commons_endpoint != COMMONS_API or self.openverse_endpoint != OPENVERSE_API:
            raise ToolError("unofficial_endpoint")
        if not re.fullmatch(
            r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+ \((?:https://[^\s()]+|[^\s()@]+@[^\s()@]+)\)",
            self.user_agent,
        ):
            raise ToolError("invalid_user_agent")
        if self.minimum_total > self.total_limit or self.per_concept_limit > self.total_limit:
            raise ToolError("invalid_limits")
        if self.report_reserve_bytes >= self.max_total_bytes:
            raise ToolError("invalid_report_reserve")
        if self.backoff_seconds > self.max_backoff_seconds:
            raise ToolError("invalid_backoff")
        if self.rendition_max_long_side < self.rendition_long_side:
            raise ToolError("invalid_rendition_bounds")
        if len(set(self.accepted_licenses)) != len(self.accepted_licenses) or any(
            re.fullmatch(LICENSE_ID_PATTERN, value) is None for value in self.accepted_licenses
        ):
            raise ToolError("invalid_license_allowlist")
        return self


class GeneratorConfig(StrictModel):
    model_profile: StrictStr
    seeds: list[StrictInt] = Field(min_length=1)
    steps: StrictInt = Field(ge=1)
    guidance: StrictFloat = Field(ge=0)
    width: StrictInt = Field(ge=1)
    height: StrictInt = Field(ge=1)
    device: Literal["cpu", "cuda"]
    output_directory: StrictStr

    @model_validator(mode="after")
    def seed_bounds(self) -> Self:
        if any(not 0 <= seed <= SEED_MAX for seed in self.seeds) or len(set(self.seeds)) != len(
            self.seeds
        ):
            raise ToolError("invalid_seeds")
        return self


class ReviewConfig(StrictModel):
    model_profile: StrictStr
    batch_size: StrictInt = Field(ge=1)
    sample_size: StrictInt = Field(ge=1)
    sample_seed: StrictInt = Field(ge=0, le=SEED_MAX)
    selection_file: StrictStr
    # Call budgets are profile values (decision 315): this review's own call cap, and the widest
    # ledger the Claude profile may carry for it (the run is refused when the profile exceeds
    # either ledger ceiling, so a wider profile cannot spend past the budget approved here).
    max_claude_calls: StrictInt = Field(ge=0)
    max_ledger_successful_calls: StrictInt = Field(ge=1)
    max_ledger_api_errors: StrictInt = Field(ge=0)
    # The reviewer identity is a profile value (decision 315); the run is refused unless the
    # Claude profile's own ``model_id`` is exactly this one (``review_references``).
    model_id: StrictStr = Field(pattern=REGISTRY_ID)
    quarantine_directory: StrictStr
    approved_directory: StrictStr
    records_file: StrictStr


class PromptSetConfig(StrictModel):
    file: StrictStr
    sha256: StrictStr = Field(pattern=r"^[0-9a-f]{64}$")
    expected_count: StrictInt = Field(ge=1)


class HardCaseConfig(StrictModel):
    classes: list[StrictStr] = Field(min_length=1)
    minimum_requirements: StrictInt = Field(ge=1)
    references_per_prompt: StrictInt = Field(ge=1)

    @model_validator(mode="after")
    def valid_classes(self) -> Self:
        if (
            any(not x.strip() for x in self.classes)
            or len(set(self.classes)) != len(self.classes)
            or not set(self.classes)
            <= {
                "attribute",
                "count",
                "event_action",
                "global_context",
                "missing_object",
                "negation",
                "reference_concept",
                "spatial_relation",
                "text_on_object",
            }
        ):
            raise ToolError("invalid_hard_case_classes")
        return self


class AddReviewConfig(StrictModel):
    false_pass_target_rate: StrictFloat = Field(ge=0, le=1, allow_inf_nan=False)
    manifest_file: StrictStr
    page_directory: StrictStr
    binding_directory: StrictStr
    export_file: StrictStr
    report_file: StrictStr


class AgentReviewConfig(StrictModel):
    """Inputs of a reference review done by Claude Code CLI agents, not by the provider API."""

    # Holds verdicts-batch-N.json and batch-N.json for N in 1..batch_count (fixed file names).
    directory: StrictStr
    reviewer_label: StrictStr = Field(min_length=1)
    batch_count: StrictInt = Field(ge=1)
    user_decisions_file: StrictStr
    user_decision_id: StrictStr = Field(min_length=1)
    # Leading hex of the images the PM spot-checked as correct (recorded as provenance).
    pm_spot_check_prefixes: list[StrictStr] = Field(min_length=1)
    report_file: StrictStr

    @model_validator(mode="after")
    def valid_prefixes(self) -> Self:
        if len(set(self.pm_spot_check_prefixes)) != len(self.pm_spot_check_prefixes) or any(
            not re.fullmatch(r"[0-9a-f]{8,64}", prefix) for prefix in self.pm_spot_check_prefixes
        ):
            raise ToolError("invalid_spot_check_prefixes")
        if self.reviewer_label != self.reviewer_label.strip():
            raise ToolError("invalid_reviewer_label")
        return self


class KnowledgeExportConfig(StrictModel):
    """Maps approved references onto the knowledge-v1 import contract; nothing is implied."""

    # Runtime profile whose knowledge.import_limits bound the package (the validator's limits).
    knowledge_profile: StrictStr
    jsonl_file: StrictStr
    assets_file: StrictStr
    report_file: StrictStr
    # Only these licence ids may be exported; a record outside the list is refused.
    accepted_licenses: list[StrictStr] = Field(min_length=1)
    # Publisher id to the publisher name recorded in the knowledge store.
    publishers: dict[StrictStr, StrictStr] = Field(min_length=1)
    # Source host (lowercase, from the manifest source URL) to a publisher id: the publisher is
    # the real source, not the discovery API that listed it (Openverse lists Commons files).
    publisher_hosts: dict[StrictStr, StrictStr] = Field(min_length=1)
    authority_tier: StrictStr = Field(min_length=1, max_length=128)
    curator_id: StrictStr = Field(pattern=REGISTRY_ID)
    reviewer_id: StrictStr = Field(pattern=REGISTRY_ID)
    # Reviewer id of a record the user decided (decision 238a); never the agent id.
    user_reviewer_id: StrictStr = Field(pattern=REGISTRY_ID)
    reference_role: StrictStr
    # How the knowledge store labels the depiction claim; unverified is never indexable.
    assertion_status: StrictStr
    allowed_transfer_properties: list[StrictStr] = Field(min_length=1)

    @model_validator(mode="after")
    def valid_mapping(self) -> Self:
        if len(set(self.accepted_licenses)) != len(self.accepted_licenses) or any(
            not item or item != item.strip() for item in self.accepted_licenses
        ):
            raise ToolError("invalid_accepted_licenses")
        if any(
            not re.fullmatch(REGISTRY_ID, api) or not name.strip() or len(name) > 1_024
            for api, name in self.publishers.items()
        ):
            raise ToolError("invalid_publishers")
        if any(
            host != host.strip().lower() or not re.fullmatch(r"[a-z0-9.-]+", host)
            for host in self.publisher_hosts
        ) or not set(self.publisher_hosts.values()) <= set(self.publishers):
            raise ToolError("invalid_publisher_hosts")
        if self.user_reviewer_id == self.reviewer_id:
            raise ToolError("user_reviewer_id_equals_agent")
        try:
            role = ReferenceRole(self.reference_role)
        except ValueError as error:
            raise ToolError("invalid_reference_role") from error
        # The role must reach the editor, or the USE_AS_EDITOR_INPUT grant would be unused.
        if role not in EDITOR_INPUT_ROLES:
            raise ToolError("reference_role_not_editor_input")
        try:
            status = AssertionStatus(self.assertion_status)
        except ValueError as error:
            raise ToolError("invalid_assertion_status") from error
        if status is AssertionStatus.UNVERIFIED:
            raise ToolError("invalid_assertion_status")
        transfers = self.allowed_transfer_properties
        if (
            len(set(transfers)) != len(transfers)
            or any(not transfer_text_is_safe(item) or len(item) > 128 for item in transfers)
            or set(transfers) & STANDARD_PROHIBITED_TRANSFERS
        ):
            raise ToolError("invalid_allowed_transfer_properties")
        return self


class EvaluationConfig(StrictModel):
    confidence_alpha: StrictFloat = Field(gt=0, lt=1, allow_inf_nan=False)
    collector: CollectorConfig
    generator: GeneratorConfig
    review: ReviewConfig
    prompt_set: PromptSetConfig
    hard_cases: HardCaseConfig
    add_review: AddReviewConfig
    # Opt-in: promotion from an agent review is refused while this block is absent.
    agent_review: AgentReviewConfig | None = None
    # Opt-in: the knowledge export is refused while this block is absent.
    knowledge_export: KnowledgeExportConfig | None = None

    def validate_paths(self, root: Path) -> None:
        project_path(root, self.prompt_set.file)
        selection = project_path(root, self.review.selection_file, area=PRIVATE_AREA)
        add_manifest = project_path(root, self.add_review.manifest_file, area=PRIVATE_AREA)
        add_page = project_path(root, self.add_review.page_directory, area=PRIVATE_AREA)
        add_binding = project_path(root, self.add_review.binding_directory, area=PRIVATE_AREA)
        add_export = project_path(root, self.add_review.export_file, area=PRIVATE_AREA)
        add_report = project_path(root, self.add_review.report_file, area=PRIVATE_AREA)
        destinations = [selection, add_manifest, add_page, add_binding, add_export, add_report]
        if len(set(destinations)) != len(destinations) or any(
            a.is_relative_to(b) or b.is_relative_to(a)
            for i, a in enumerate(destinations)
            for b in destinations[i + 1 :]
        ):
            raise ToolError("overlapping_evaluation_paths")
        refs = project_path(root, self.collector.output_directory, area=PRIVATE_AREA / "references")
        generated = project_path(
            root, self.generator.output_directory, area=PRIVATE_AREA / "generated"
        )
        if refs == generated or refs.is_relative_to(generated) or generated.is_relative_to(refs):
            raise ToolError("overlapping_outputs")
        profile = project_path(root, self.generator.model_profile, area=Path("configs"))
        if profile.suffix not in {".yaml", ".yml"}:
            raise ToolError("invalid_profile")
        quarantine = project_path(
            root, self.review.quarantine_directory, area=PRIVATE_AREA / "references"
        )
        approved = project_path(
            root, self.review.approved_directory, area=PRIVATE_AREA / "references"
        )
        records = project_path(root, self.review.records_file, area=PRIVATE_AREA)
        if any(
            records.is_relative_to(directory) for directory in (quarantine, approved, generated)
        ):
            raise ToolError("review_records_overlap_outputs")
        if (
            any(
                path.is_relative_to(directory)
                for path in destinations
                for directory in (quarantine, approved, generated)
            )
            or records in destinations
            or any(records.is_relative_to(p) for p in destinations)
        ):
            raise ToolError("evaluation_paths_overlap_outputs")
        project_path(root, self.review.model_profile, area=Path("configs"))
        if self.agent_review is not None:
            project_path(root, self.agent_review.directory)
            project_path(root, self.agent_review.user_decisions_file)
            report = project_path(root, self.agent_review.report_file, area=PRIVATE_AREA)
            if any(
                report.is_relative_to(directory) or directory.is_relative_to(report)
                for directory in (quarantine, approved, generated, records)
            ):
                raise ToolError("agent_review_report_overlaps_outputs")
        if self.knowledge_export is not None:
            export = self.knowledge_export
            project_path(root, export.knowledge_profile, area=Path("configs"))
            outputs = [
                project_path(root, name, area=PRIVATE_AREA)
                for name in (export.jsonl_file, export.assets_file, export.report_file)
            ]
            if len(set(outputs)) != 3 or any(
                path.is_relative_to(directory) or directory.is_relative_to(path)
                for path in outputs
                for directory in (quarantine, approved, generated, records, *destinations)
            ):
                raise ToolError("knowledge_export_overlaps_outputs")
        reports = project_path(root, self.collector.report_directory, area=PRIVATE_AREA)
        if any(
            reports.is_relative_to(other) or other.is_relative_to(reports)
            for other in (quarantine, approved, generated, records, *destinations)
        ):
            raise ToolError("report_directory_overlaps_outputs")
        if (
            refs != quarantine
            or approved == quarantine
            or approved.is_relative_to(quarantine)
            or quarantine.is_relative_to(approved)
        ):
            raise ToolError("invalid_quarantine_layout")


def read_bounded(path: Path, limit: int) -> bytes:
    with path.open("rb") as handle:
        data = handle.read(limit + 1)
    if len(data) > limit:
        raise ToolError("input_too_large")
    return data


def _yaml_repeats_a_key(node: yaml.Node) -> bool:
    """Whether a YAML mapping repeats a key (the loader keeps the last) or has a complex key."""

    if isinstance(node, yaml.MappingNode):
        keys = [
            (key.tag, key.value) if isinstance(key, yaml.ScalarNode) else None
            for key, _ in node.value
        ]
        if None in keys or len(keys) != len(set(keys)):
            return True
        return any(_yaml_repeats_a_key(value) for _, value in node.value)
    if isinstance(node, yaml.SequenceNode):
        return any(_yaml_repeats_a_key(item) for item in node.value)
    return False


def load_strict_yaml_mapping(path: Path, limit: int, *, code: str) -> dict[str, Any]:
    """A bounded YAML mapping without a repeated key; every failure is the one ``code``."""

    try:
        text = read_bounded(path, limit).decode("utf-8")
        tree = yaml.compose(text, Loader=yaml.SafeLoader)
        if tree is not None and _yaml_repeats_a_key(tree):
            raise ToolError(code)
        data = yaml.safe_load(text)
    except (OSError, UnicodeError, yaml.YAMLError, ToolError) as error:
        raise ToolError(code) from error
    if not isinstance(data, dict):
        raise ToolError(code)
    return data


def strict_json(payload: bytes | str) -> Any:
    """Refuse duplicate rights/binding keys, non-finite values and excess nesting."""

    def unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, value in pairs:
            if key in result:
                raise ToolError("duplicate_json_key")
            result[key] = value
        return result

    def invalid_constant(value: str) -> Any:
        raise ToolError("nonfinite_json")

    text = payload.decode("utf-8-sig") if isinstance(payload, bytes) else payload
    return loads_bounded(
        text,
        max_depth=MAX_STORED_JSON_DEPTH,
        object_pairs_hook=unique,
        parse_constant=invalid_constant,
    )


def load_config(root: Path, filename: str) -> EvaluationConfig:
    path = project_path(root, filename, area=Path("configs"))

    # Refuse duplicate YAML keys rather than accepting a hidden last-value override.
    class UniqueLoader(yaml.SafeLoader):  # type: ignore[misc]  # Installed PyYAML lacks stubs.
        pass

    def mapping(loader: Any, node: Any) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key_node, value_node in node.value:
            key = loader.construct_object(key_node)
            if not isinstance(key, str) or key in result:
                raise ToolError("duplicate_or_invalid_config_key")
            result[key] = loader.construct_object(value_node, deep=True)
        return result

    UniqueLoader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, mapping)
    config = EvaluationConfig.model_validate(
        yaml.load(read_bounded(path, CONFIG_BYTES), Loader=UniqueLoader)
    )
    config.validate_paths(root)
    return config


def load_prompts(root: Path, filename: str) -> list[dict[str, Any]]:
    return parse_prompts(read_bounded(project_path(root, filename), CONFIG_BYTES))


def parse_prompts(data: bytes) -> list[dict[str, Any]]:
    rows = strict_json(data)
    if not isinstance(rows, list) or not rows:
        raise ToolError("invalid_prompts")
    seen: set[str] = set()
    for row in rows:
        if (
            not isinstance(row, dict)
            or not isinstance(row.get("id"), str)
            or not re.fullmatch(r"[A-Za-z0-9_-]+", row["id"])
            or row["id"] in seen
        ):
            raise ToolError("invalid_prompt_id")
        if (
            not isinstance(row.get("prompt"), str)
            or not row["prompt"].strip()
            or type(row.get("needs_reference")) is not bool
        ):
            raise ToolError("invalid_prompt")
        queries = row.get("reference_queries")
        if (
            not isinstance(queries, list)
            or any(not isinstance(q, str) or not q.strip() for q in queries)
            or (row["needs_reference"] and not queries)
        ):
            raise ToolError("invalid_reference_queries")
        seen.add(row["id"])
        prompt_annotations(row)
    return rows


def prompt_annotations(row: dict[str, Any]) -> tuple[list[str], list[str]]:
    """Require explicit hard-case evidence; absence must not remove a selection reason."""
    for key in ("classes", "checkable_requirements"):
        values = row.get(key)
        if not isinstance(values, list) or any(
            not isinstance(value, str) or not value.strip() for value in values
        ):
            raise ToolError("invalid_prompt_annotations")
    return row["classes"], row["checkable_requirements"]


def configured_prompts(
    root: Path, config: PromptSetConfig, filename: str | None = None
) -> list[dict[str, Any]]:
    path = project_path(root, config.file)
    if filename is not None and project_path(root, filename) != path:
        raise ToolError("prompt_file_mismatch")
    data = read_bounded(path, CONFIG_BYTES)
    if hashlib.sha256(data).hexdigest() != config.sha256:
        raise ToolError("prompt_hash_mismatch")
    rows = parse_prompts(data)
    if len(rows) != config.expected_count:
        raise ToolError("prompt_count_mismatch")
    return rows


def hard_case_selection(
    config: HardCaseConfig, prompts: list[dict[str, Any]], assets: dict[str, Any], seed: int
) -> dict[str, Any]:
    """Explicit class OR requirement-count rule; seeded hash-ranked references."""
    selected = {}
    for row in prompts:
        classes, requirements = prompt_annotations(row)
        reasons = sorted(set(classes) & set(config.classes))
        if len(requirements) >= config.minimum_requirements:
            reasons.append("requirement_count")
        if reasons:
            candidates = [h for h, m in assets.items() if row["id"] in m.prompt_ids_requested]
            candidates.sort(
                key=lambda h: hashlib.sha256(f"{seed}:{row['id']}:{h}".encode()).hexdigest()
            )
            selected[row["id"]] = {
                "reasons": reasons,
                "reference_sha256s": candidates[: config.references_per_prompt],
            }
    return {"rule": config.model_dump(), "seed": seed, "prompts": selected}
