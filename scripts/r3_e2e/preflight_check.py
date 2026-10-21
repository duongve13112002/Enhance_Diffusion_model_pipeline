"""One-job input gate: read one finished job's records and fail before a full run is spent.

The gate reads `job.json` and `terminal.json` of one job directory, the arm files above it
(`vlm-arm.json`, `environment.json`), the loaded runtime profile and, only when a reference was
dropped, a scratch copy of the knowledge store. It prints a JSON verdict and exits 1 on FAIL
(2 when the gate itself cannot run). Every FAIL names a reason code; a missing or unreadable
field is a FAIL, never a PASS. The job directory, the profile and the live store are never
written; the live store is never opened (its database bytes are copied to a scratch directory
below `<repo>/.tmp/`, because `KnowledgeStore` writes when it opens).

Checks (R-261, R-225, decisions 420, 430, 236):

- references: a reference the store holds as usable (active, approved, user-approved assertion,
  editor-input rights granted) was dropped and the generator request carried none.
- prompt: the generator prompt equals the original without an allowlisted reason.
- verifier: the recorded verifier route differs from the profile, or it recorded no call.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
import tempfile
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final, Literal

import yaml
from pydantic import Field, StrictBool, StrictInt, StrictStr

from image_correction.config import load_runtime_settings
from image_correction.generation_references import reference_trim_problem
from image_correction.knowledge_contracts import (
    AssertionPayload,
    AssetPayload,
    KnowledgeLifecycleState,
    ReviewState,
    RightsPolicyPayload,
)
from image_correction.knowledge_store import (
    KnowledgeStore,
    KnowledgeStoreError,
    KnowledgeStoreLimits,
)
from image_correction.references import AssertionStatus, RightsAction, RightsDecision

if TYPE_CHECKING or __package__:
    from .tool_config import StrictModel, ToolError, project_path, read_bounded, strict_json
else:
    from tool_config import StrictModel, ToolError, project_path, read_bounded, strict_json

# Protocol-bound: the check names and the verdict labels printed in the JSON verdict.
CHECKS: Final = ("references", "prompt", "verifier")
# Protocol-bound: process exit codes (0 pass, 1 fail, 2 the gate could not run).
EXIT_PASS: Final = 0
EXIT_FAIL: Final = 1
EXIT_UNUSABLE: Final = 2
# Protocol-bound: record file names written by the window runner (`run_generation_e2e.py`).
JOB_FILE: Final = "job.json"
TERMINAL_FILE: Final = "terminal.json"
# Protocol-bound: stage name the generation pipeline writes into `record.timeline`.
VERIFICATION_STAGE: Final = "verification"
# Protocol-bound: arm-file role name and the `enhancement_status` token of an accepted rewrite
# (`prompt_enhancement.py`).
VERIFICATION_ROLE: Final = "verification"
ACCEPTED_STATUS: Final = "accepted"
# Protocol-bound: the Claude verifier provider id (`VerificationSettings.provider_id`).
CLAUDE_VERIFIER: Final = "claude-api"
# Protocol-bound: scratch files of the knowledge store copy (SQLite database plus its WAL).
STORE_DATABASE: Final = "knowledge.sqlite3"
STORE_BLOBS: Final = "blobs"
WAL_SUFFIX: Final = "-wal"
# Safety-bound: the only place the gate may write, below the repository's ignored `.tmp/`.
SCRATCH_AREA: Final = Path(".tmp")


class PreflightConfig(StrictModel):
    """Deployment choices of the gate; every field is required (a missing one is refused)."""

    # `lineage.reason` values that may leave the generator prompt equal to the original.
    allowed_prompt_reasons: tuple[StrictStr, ...]
    # False skips the prompt check (enhancement deliberately off in the profile).
    require_enhancement: StrictBool
    # Checks declared not applicable on edit records; any other check still runs and
    # fails closed on a missing field.
    edit_not_applicable_checks: tuple[Literal["references", "prompt"], ...]
    arm_file_name: StrictStr = Field(pattern=r"^[A-Za-z0-9._-]+$")
    environment_file_name: StrictStr = Field(pattern=r"^[A-Za-z0-9._-]+$")
    # Parent levels searched above the job directory for the arm files.
    arm_file_search_depth: StrictInt = Field(ge=0)
    max_record_bytes: StrictInt = Field(ge=1)
    # Relative to the repository root, and must stay below `.tmp/`.
    scratch_dir: StrictStr


@dataclass(frozen=True, slots=True)
class Finding:
    check: str
    code: str
    detail: dict[str, Any] = field(default_factory=dict)

    def as_json(self) -> dict[str, Any]:
        return {"check": self.check, "code": self.code, "detail": self.detail}


class _CheckError(Exception):
    """Raised inside a check to stop it with one reason code."""

    def __init__(self, code: str, **detail: Any) -> None:
        super().__init__(code)
        self.code = code
        self.detail = detail


@dataclass(frozen=True, slots=True)
class ProfileView:
    """What the gate needs from the loaded runtime profile."""

    sha256: str
    verifier_provider: str
    verifier_model: str


@dataclass(frozen=True, slots=True)
class AssetFacts:
    """What the store says about one reference asset."""

    usable: bool
    problems: tuple[str, ...]
    rights_expires_at: str | None


AssetLookup = Callable[[Sequence[str]], Mapping[str, AssetFacts]]


def _need(source: object, *path: str) -> Any:
    """Read a nested mapping value; a missing key or a non-mapping parent fails closed."""

    current: Any = source
    walked: list[str] = []
    for key in path:
        walked.append(key)
        if not isinstance(current, Mapping) or key not in current:
            raise _CheckError("field_missing", field=".".join(walked))
        current = current[key]
    return current


def _need_type(source: object, kind: type | tuple[type, ...], *path: str) -> Any:
    value = _need(source, *path)
    if isinstance(value, bool) and kind is not bool:
        raise _CheckError("field_invalid", field=".".join(path))
    if not isinstance(value, kind):
        raise _CheckError("field_invalid", field=".".join(path))
    return value


def load_config(path: Path) -> PreflightConfig:
    try:
        data = yaml.safe_load(read_bounded(path, 1 << 20).decode("utf-8"))
    except (OSError, UnicodeError, yaml.YAMLError, ToolError) as error:
        raise ToolError("preflight_config_unreadable") from error
    if not isinstance(data, dict):
        raise ToolError("preflight_config_invalid")
    try:
        return PreflightConfig.model_validate(data)
    except ValueError as error:
        raise ToolError("preflight_config_invalid") from error


def _read_json(path: Path, limit: int) -> dict[str, Any]:
    try:
        data = strict_json(read_bounded(path, limit))
    except (OSError, ValueError) as error:  # ToolError is a ValueError
        raise _CheckError("record_unreadable", file=path.name) from error
    if not isinstance(data, dict):
        raise _CheckError("record_unreadable", file=path.name)
    return data


def _find_arm_file(job_dir: Path, name: str, depth: int) -> Path | None:
    directory = job_dir
    for _ in range(depth + 1):
        candidate = directory / name
        if candidate.is_file():
            return candidate
        if directory.parent == directory:
            return None
        directory = directory.parent
    return None


def check_references(
    job: Mapping[str, Any],
    terminal: Mapping[str, Any],
    lookup: AssetLookup,
) -> dict[str, Any]:
    record = _need_type(job, dict, "record")
    retrieval = _need_type(record, dict, "retrieval")
    if retrieval.get("status") == "skipped":
        merged = record.get("merged_vlm")
        raise _CheckError(
            "retrieval_skipped",
            reason=retrieval.get("reason"),
            merged_vlm_failure=merged.get("failure") if isinstance(merged, Mapping) else None,
        )
    problem = reference_trim_problem(retrieval)
    if problem is not None or "bundle_sha256" not in retrieval:
        raise _CheckError("reference_trim_invalid", problem=problem or "bundle_missing")
    trim = _need_type(retrieval, dict, "reference_trim")
    sent = list(_need_type(trim, list, "sent"))
    dropped = list(_need_type(trim, list, "dropped"))
    carried = _need_type(retrieval, int, "references")
    if carried != len(sent):
        raise _CheckError("field_inconsistent", references=carried, trim_sent=len(sent))
    if "reference_trim" in terminal and terminal["reference_trim"] != trim:
        raise _CheckError("terminal_job_mismatch", field="reference_trim")
    merged = record.get("merged_vlm")
    matched = 0
    if merged is not None:
        matched = _need_type(merged, int, "retrieval", "sent")
    drops = [dict(item) for item in dropped]
    detail: dict[str, Any] = {
        "status": _need_type(retrieval, str, "status"),
        "references_sent": len(sent),
        "retrieval_sent": matched,
        "dropped": drops,
    }
    if sent:
        return detail
    if not drops:
        if matched > 0:
            raise _CheckError("references_unexplained", **detail)
        detail["note"] = "no concept matched; nothing dropped"
        return detail
    try:
        facts = lookup(sorted({item["reference_asset_id"] for item in drops}))
    except (KnowledgeStoreError, OSError, ValueError) as error:
        raise _CheckError("store_unreadable", error=type(error).__name__, **detail) from error
    for item in drops:
        found = facts.get(item["reference_asset_id"])
        item["store"] = (
            {"usable": False, "problems": ["asset_not_looked_up"], "rights_expires_at": None}
            if found is None
            else {
                "usable": found.usable,
                "problems": list(found.problems),
                "rights_expires_at": found.rights_expires_at,
            }
        )
    if any(item["store"]["usable"] for item in drops):
        raise _CheckError("references_missing", **detail)
    return detail


def check_prompt(job: Mapping[str, Any], config: PreflightConfig) -> dict[str, Any]:
    if not config.require_enhancement:
        return {"note": "enhancement not required by the preflight config"}
    record = _need_type(job, dict, "record")
    prompt = _need_type(record, dict, "prompt")
    generator = _need_type(prompt, str, "generator_prompt_sha256")
    original = _need_type(record, str, "original_prompt_sha256")
    lineage = _need_type(prompt, dict, "lineage")
    if "skipped" in lineage:
        raise _CheckError("prompt_enhancement_skipped", reason=lineage["skipped"])
    if not (
        original
        == _need_type(record, str, "request", "prompt_sha256")
        == _need_type(lineage, str, "original_prompt_sha256")
    ):
        raise _CheckError("prompt_binding_mismatch", field="original_prompt_sha256")
    status = _need_type(lineage, str, "enhancement_status")
    reason = _need_type(lineage, str, "reason")
    enhanced = prompt.get("enhanced_prompt_sha256")
    detail = {
        "enhancement_status": status,
        "reason": reason,
        "origin": lineage.get("origin"),
        "identical_to_original": generator == original,
    }
    if generator == original:
        if status == ACCEPTED_STATUS and reason in config.allowed_prompt_reasons:
            return detail
        raise _CheckError("prompt_unenhanced", **detail)
    if status != ACCEPTED_STATUS or enhanced != generator:
        raise _CheckError("prompt_binding_mismatch", field="enhanced_prompt_sha256", **detail)
    return detail


def check_verifier(
    job: Mapping[str, Any],
    terminal: Mapping[str, Any],
    job_dir: Path,
    config: PreflightConfig,
    profile: ProfileView,
) -> dict[str, Any]:
    arm_file = _find_arm_file(job_dir, config.arm_file_name, config.arm_file_search_depth)
    env_file = _find_arm_file(job_dir, config.environment_file_name, config.arm_file_search_depth)
    if arm_file is None or env_file is None:
        raise _CheckError("verifier_identity_unrecorded", missing=config.arm_file_name)
    arm = _read_json(arm_file, config.max_record_bytes)
    environment = _read_json(env_file, config.max_record_bytes)
    run_profile = _need_type(environment, str, "config_file_sha256")
    if run_profile != profile.sha256:
        raise _CheckError("profile_not_the_run_profile", run=run_profile, given=profile.sha256)
    roles = [
        role
        for role in _need_type(arm, list, "roles")
        if isinstance(role, Mapping) and role.get("role") == VERIFICATION_ROLE
    ]
    if len(roles) != 1:
        raise _CheckError("verifier_identity_unrecorded", roles_found=len(roles))
    recorded = {
        "provider": _need_type(roles[0], str, "provider"),
        "model": _need_type(roles[0], str, "model"),
    }
    configured = {"provider": profile.verifier_provider, "model": profile.verifier_model}
    detail: dict[str, Any] = {"recorded": recorded, "configured": configured}
    if recorded != configured:
        raise _CheckError("verifier_route_mismatch", **detail)
    produced = None
    record = job.get("record")
    if isinstance(record, Mapping) and "generation" in record:
        produced = _need_type(record, int, "generation", "produced")
    if produced == 0:
        detail["note"] = "no candidate produced; nothing to verify"
        return detail
    timeline = _need_type(job, list, "record", "timeline")
    stages = [
        item
        for item in timeline
        if isinstance(item, Mapping) and item.get("stage") == VERIFICATION_STAGE
    ]
    if not stages:
        raise _CheckError("verifier_not_called", reason="no_verification_stage", **detail)
    for stage in stages:
        started = _need_type(stage, (int, float), "started_at")
        finished = _need_type(stage, (int, float), "finished_at")
        if finished <= started:
            raise _CheckError("verifier_not_called", reason="empty_verification_stage", **detail)
    if profile.verifier_provider == CLAUDE_VERIFIER:
        escalation = _need_type(terminal, dict, "claude_job_escalation")
        if escalation.get("status") != "ok":
            raise _CheckError("verifier_not_called", reason="claude_not_configured", **detail)
        if _need_type(escalation, int, "counts", "job_consumed_or_held") < 1:
            raise _CheckError("verifier_not_called", reason="claude_zero_calls", **detail)
    return detail


def detect_kind(job: Mapping[str, Any], terminal: Mapping[str, Any]) -> str:
    record = job.get("record")
    if terminal.get("deliverable_kind") == "generation" or (
        isinstance(record, Mapping) and "generator_route" in record
    ):
        return "generation"
    return "edit"


def evaluate(
    job_dir: Path,
    *,
    config: PreflightConfig,
    profile: ProfileView,
    lookup: AssetLookup,
    kind: str = "auto",
) -> dict[str, Any]:
    """Run the three checks on one job directory and return the verdict document."""

    findings: list[Finding] = []
    checks: dict[str, Any] = {}
    try:
        job = _read_json(job_dir / JOB_FILE, config.max_record_bytes)
        terminal = _read_json(job_dir / TERMINAL_FILE, config.max_record_bytes)
    except _CheckError as failure:
        finding = Finding("record", failure.code, failure.detail)
        return _verdict(job_dir, "unknown", {}, [finding])
    resolved_kind = detect_kind(job, terminal) if kind == "auto" else kind
    runners: dict[str, Callable[[], dict[str, Any]]] = {
        "references": lambda: check_references(job, terminal, lookup),
        "prompt": lambda: check_prompt(job, config),
        "verifier": lambda: check_verifier(job, terminal, job_dir, config, profile),
    }
    for name in CHECKS:
        if resolved_kind == "edit" and name in config.edit_not_applicable_checks:
            checks[name] = {"status": "not_applicable", "detail": {"kind": "edit"}}
            continue
        try:
            checks[name] = {"status": "pass", "detail": runners[name]()}
        except _CheckError as failure:
            finding = Finding(name, failure.code, failure.detail)
            findings.append(finding)
            checks[name] = {"status": "fail", "code": failure.code, "detail": failure.detail}
    return _verdict(job_dir, resolved_kind, checks, findings)


def _verdict(
    job_dir: Path, kind: str, checks: Mapping[str, Any], findings: Sequence[Finding]
) -> dict[str, Any]:
    return {
        "verdict": "FAIL" if findings else "PASS",
        "job_dir": str(job_dir),
        "kind": kind,
        "checks": dict(checks),
        "failures": [item.as_json() for item in findings],
    }


def asset_facts(store: KnowledgeStore, asset_id: str) -> AssetFacts:
    """Whether the store holds the asset as usable generator input, with every problem named."""

    problems: list[str] = []
    expires: str | None = None
    record = store.get_current(asset_id)
    if record is None or not isinstance(record.payload, AssetPayload):
        return AssetFacts(False, ("asset_not_found",), None)
    asset = record.payload.asset
    if (
        record.lifecycle_state is not KnowledgeLifecycleState.ACTIVE
        or asset.lifecycle_state.value != "active"
    ):
        problems.append("asset_not_active")
    if record.review.state is not ReviewState.APPROVED:
        problems.append("asset_not_approved")
    approved = False
    for assertion_id in asset.assertion_ids:
        stored = store.get_current(assertion_id)
        if stored is not None and isinstance(stored.payload, AssertionPayload):
            claim = stored.payload.assertion
            if (
                claim.status is AssertionStatus.USER_APPROVED
                and not claim.withdrawn
                and stored.lifecycle_state is KnowledgeLifecycleState.ACTIVE
            ):
                approved = True
    if not approved:
        problems.append("asset_not_user_approved")
    rights = store.get_current(asset.rights_policy_id)
    if rights is None or not isinstance(rights.payload, RightsPolicyPayload):
        problems.append("rights_policy_missing")
    else:
        policy = rights.payload.rights_policy
        if policy.decision_for(RightsAction.USE_AS_EDITOR_INPUT) is not RightsDecision.GRANTED:
            problems.append("editor_use_not_granted")
        if policy.expires_at is not None:
            expires = policy.expires_at.isoformat()
    return AssetFacts(not problems, tuple(problems), expires)


@contextmanager
def scratch_store(
    source_database: Path, scratch_root: Path, limits: KnowledgeStoreLimits
) -> Iterator[KnowledgeStore]:
    """A KnowledgeStore on a byte copy of the live database; the copy is removed on exit.

    Copying reads the source files only; the live store is never opened. The WAL file is copied
    with the database so records committed but not yet checkpointed are visible."""

    scratch_root.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(dir=scratch_root))
    try:
        target = work / STORE_DATABASE
        shutil.copyfile(source_database, target)
        wal = source_database.with_name(source_database.name + WAL_SUFFIX)
        if wal.is_file():
            shutil.copyfile(wal, target.with_name(target.name + WAL_SUFFIX))
        yield KnowledgeStore(work, target, work / STORE_BLOBS, limits)
    finally:
        shutil.rmtree(work, ignore_errors=True)


def load_profile(root: Path, profile: str) -> tuple[ProfileView, Any]:
    path = project_path(root, profile, area=Path("configs"))
    try:
        resolved = load_runtime_settings(path, root)
    except Exception as error:  # any load failure makes the gate unusable
        raise ToolError("profile_unreadable") from error
    verification = resolved.settings.verification
    digest = hashlib.sha256(read_bounded(path, 1 << 24)).hexdigest()
    view = ProfileView(digest, verification.provider_id, verification.model_id)
    return view, resolved


def store_lookup(resolved: Any, scratch_root: Path) -> AssetLookup:
    """Lookup bound to the profile's store; the scratch copy is made only when called."""

    knowledge = resolved.settings.knowledge
    if knowledge is None or not knowledge.enabled:
        raise ToolError("knowledge_not_enabled")
    settings = knowledge.store
    limits = KnowledgeStoreLimits(
        sqlite_policy=settings.sqlite_policy,
        busy_timeout_ms=settings.busy_timeout_ms,
        max_records_per_transaction=settings.max_records_per_transaction,
        max_read_records=settings.max_read_records,
        max_read_connections=settings.max_read_connections,
        max_write_connections=settings.max_write_connections,
    )
    database = Path(resolved.component_paths["knowledge_database"])

    def lookup(asset_ids: Sequence[str]) -> Mapping[str, AssetFacts]:
        with scratch_store(database, scratch_root, limits) as store:
            return {asset_id: asset_facts(store, asset_id) for asset_id in asset_ids}

    return lookup


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0] if __doc__ else None)
    parser.add_argument("job_dir", type=Path, help="one finished job directory")
    parser.add_argument("--profile", required=True, help="runtime profile, relative to --root")
    parser.add_argument("--config", required=True, type=Path, help="preflight YAML")
    parser.add_argument("--root", type=Path, default=None, help="project root of the profile")
    parser.add_argument("--kind", choices=("auto", "generation", "edit"), default="auto")
    args = parser.parse_args(argv)
    tool_root = Path(__file__).resolve().parents[2]
    root = (args.root or tool_root).resolve()
    try:
        config = load_config(args.config)
        scratch_root = project_path(tool_root, config.scratch_dir, area=SCRATCH_AREA)
        profile, resolved = load_profile(root, args.profile)
        lookup = store_lookup(resolved, scratch_root)
        verdict = evaluate(
            args.job_dir,
            config=config,
            profile=profile,
            lookup=lookup,
            kind=args.kind,
        )
    except ToolError as error:
        document = {"verdict": "FAIL", "failures": [{"check": "gate", "code": str(error)}]}
        sys.stdout.write(json.dumps(document, indent=2, sort_keys=True) + "\n")
        return EXIT_UNUSABLE
    sys.stdout.write(json.dumps(verdict, indent=2, sort_keys=True) + "\n")
    return EXIT_PASS if verdict["verdict"] == "PASS" else EXIT_FAIL


if __name__ == "__main__":
    raise SystemExit(main())
