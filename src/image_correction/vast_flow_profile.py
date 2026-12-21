"""Committed flow profiles of the Vast rental (R3 batch F; decisions 455, 489, 490, 492; R-261).

``configs/vast/flow-profiles.json`` (schema ``vast-flow-profiles/1``) is the one data-driven spec
of what each flow runs: the documents it needs (runtime profile, service profiles, client
configuration, GPU preflight profile), the overlays and ``set`` values that build them, the
listeners it starts, the same-rental evidence reports it binds, the 455 stage table, the 290-family
experiment arms and the transfer list. A rental renders them after the ``profile`` step:

* the base is the already-rendered Vast runtime profile (``vast_host.render_vast_profile``), so a
  committed 2,650-line copy per flow is never needed and cannot drift from ``configs/dev.yaml``;
* overlays under ``configs/overlays/`` are deep-merged (mappings merge, lists are replaced), then
  every ``set`` value (YAML text, so a mapping can replace the example's mapping) is applied to an
  existing key;
* every output is written under ``configs/evaluation/`` or ``configs/preflight/`` as an ignored
  ``*.local.yaml`` and **loaded by the real loader** before the render reports it; a refusal removes
  the file and names the document;
* evidence digests (``*_evidence_path`` / ``*_evidence_sha256``) are bound from the same rental's
  qualification reports under ``--run-dir``; a flow whose report is missing is ``not_run`` with
  ``missing_input`` and no profile is written for it;
* every ``on`` row of the stage table is checked against the rendered documents, so a stage that
  the profile does not really switch on fails the render instead of passing silently;
* ``--fold-check`` (off by default; decisions 569, 570) merges ``FOLD_CHECK_OVERLAY`` into every
  rendered flow or arm runtime profile, which sets ``requirement_planner.edit_fold_check`` to
  ``cross_check``. It is for after the local checker passed its gate
  (docs/note/R3-vast-round-plan.md section 10a) and renders only with ``--fold-check-record``, the
  ``results.json`` of a complete probe-4 run on the local checker whose own gate reads ``PASS``
  (``require_passing_fold_gate``); no document of the spec lists the overlay.

Nothing here starts a service, reads a credential or touches a GPU.
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import ipaddress
import json
import os
import re
import sys
import tarfile
import tempfile
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final
from urllib.parse import urlsplit

# Python 3.10-safe and stdlib-only, so the host's python3 can import it before the venv exists;
# ``image_correction.json_depth`` uses 3.12 syntax and must not be imported here.
from .vast_host import (
    MAX_JSON_DEPTH,
    VastHostError,
    _nesting_exceeds,
    foreign_credential_findings,
    load_host_profile,
    resolve_in_root,
)

SPEC_SCHEMA: Final = "vast-flow-profiles/1"
TRANSFER_SCHEMA: Final = "vast-transfer/1"
COMPARISON_SCHEMA: Final = "method-comparison-spec/1"
DEFAULT_SPEC: Final = "configs/vast/flow-profiles.json"
TRANSFER_ARCHIVE: Final = "transfer.tar"
TRANSFER_MANIFEST: Final = "MANIFEST.json"
# Safety-bound: a transfer lands under data/, or under runs/ for registered plans the PM froze
# there; the rental's own evidence (runs/vast) and the archive (runs/vast-transfer) stay out.
TRANSFER_PREFIXES: Final = ("data", "runs")
RENTAL_RUN_DIRECTORIES: Final = ("vast", "vast-transfer")
# Protocol-bound: the spec and the transfer manifest are small JSON documents.
MAX_SPEC_BYTES: Final = 1_048_576
# Safety-bound: the run plans and the transfer manifest this tool reads are tens of kilobytes; a
# file this large is not one of them, and the read stops before the parse.
MAX_JSON_FILE_BYTES: Final = 4_194_304
# A stage is on, off with a reason, or waits for a named features batch (E1-E3, PM-confirmed).
STAGE_STATES: Final = (
    "on",
    "off",
    "pending feature batch (E1)",
    "pending feature batch (E2)",
    "pending feature batch (E3)",
)
DOCUMENT_KINDS: Final = ("runtime", "service", "client", "preflight")
FLOW_CONFIG_REFERENCE: Final = "@flow"
# Protocol-bound placeholder for a result in the selected rental's evidence directory.
RUN_OUTPUT_PREFIX: Final = "{run_dir}/"
# T-FOLD-ADOPT (decisions 569, 570): merged into the flow runtime profiles only on an explicit
# --fold-check; artifact-bound overlay path, not a document of the spec.
FOLD_CHECK_OVERLAY: Final = "configs/overlays/vast-fold-check-cross-check.yaml"
# Artifact-bound identity of the pre-registered probe whose pass lets --fold-check render
# (tests/fixtures/fold_risks_checker_probe_4.json; decision 570).
FOLD_GATE_PROBE_ID: Final = "FOLD-RISKS-CHECKER-PROBE-4"
FOLD_GATE_PROBE_SHA256: Final = "e826c665a74e2e443a45bb00e00a73b7b2afd9670f91abe1d685baaa0f6bf579"
_GENERATED_DIRECTORIES: Final = ("configs/evaluation", "configs/preflight")
_SAFE_RELATIVE: Final = re.compile(r"^[A-Za-z0-9.][A-Za-z0-9._/-]*$")
_KEY_FILE_KEYS: Final = ("api_key_file", "service_api_key_file", "inbound_api_key_file")
_HEADER: Final = (
    "# Generated by image_correction.vast_flow_profile from configs/vast/flow-profiles.json "
    "(R3 batch F).\n# Machine-local and ignored by Git: never edit it, render it again.\n"
)


class FlowProfileError(ValueError):
    """The spec, an overlay, a document or the rental's evidence is unusable."""


# ---------------------------------------------------------------------------------------
# Spec model
# ---------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class DocumentSpec:
    doc_id: str
    kind: str
    base: str
    service_kind: str | None
    overlays: tuple[str, ...]
    sets: Mapping[str, str]
    output: str


@dataclass(frozen=True, slots=True)
class EvidenceRow:
    row_id: str
    path_key: str
    # None: no step of the kit produces this report; the row stays as the profile has it and
    # the render lists it as unbound.
    report: str | None


@dataclass(frozen=True, slots=True)
class ServiceSpec:
    service_id: str
    port: int
    health_path: str
    serve: str
    service_name: str | None
    config: str


@dataclass(frozen=True, slots=True)
class PlanVariant:
    """Run settings applied to a registered plan without editing it (decision 486).

    The registered plan stays as it is (pinned by ``FlowSpec.plan_sha256``); the render writes
    ``output`` with the same cases, so the case list is pinned by ``cases_sha256``.
    """

    output: str
    output_root: str
    cases_sha256: str
    case_n: int | None
    inter_job_cooldown_seconds: float
    label: str


@dataclass(frozen=True, slots=True)
class UnmeasuredValue:
    """A profile value nobody has measured yet; the rental measures it (PM ruling)."""

    path: tuple[str, ...]
    value: Any
    measured_by: str


@dataclass(frozen=True, slots=True)
class FlowSpec:
    flow_id: str
    title: str
    plan: str
    plan_sha256: str | None
    plan_variant: PlanVariant | None
    output_path: str | None
    run_id: str
    latency_target_seconds: float
    config_doc: str
    preflight_doc: str
    client_doc: str | None
    service_docs: tuple[str, ...]
    services: tuple[str, ...]
    evidence: tuple[str, ...]
    # The GPU members that share the card while this flow runs (``FlowProfileSpec.gpu_roster``).
    gpu_members: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class ArmSpec:
    arm_id: str
    flow: str
    group: str
    decisions: str
    role: str
    overlay: str
    cases: int
    state: str
    services: tuple[str, ...] | None
    evidence: tuple[str, ...] | None
    # A baseline whose overlay leaves the flow's runtime profile unchanged is the same
    # configuration as a main flow run: it is not run again, the comparison reads the main run
    # of this flow for the same case ids (R3 batch F4, decision 495). ``None`` = the arm runs.
    reuse_flow_run: str | None


@dataclass(frozen=True, slots=True)
class StageCheck:
    document: str
    path: str
    equals: Any


@dataclass(frozen=True, slots=True)
class StageRow:
    stage: str
    state: str
    reason: str
    checks: tuple[StageCheck, ...]


@dataclass(frozen=True, slots=True)
class TransferEntry:
    path: str
    kind: str
    required: bool
    why: str


@dataclass(frozen=True, slots=True)
class ReferenceFile:
    path: str
    sha256: str
    why: str


@dataclass(frozen=True, slots=True)
class VlmMember:
    member_id: str
    host_profile: str
    host_file: str
    output: str
    vram_budget_bytes: int
    ram_budget_bytes: int
    share: str
    lease_timeout_seconds: float
    gateway_request_timeout_seconds: float
    drain_deadline_seconds: int


@dataclass(frozen=True, slots=True)
class GpuRosterMember:
    """One GPU member of the rented card and how it holds it (PERF-002).

    ``form`` ``resources``: ``source`` points at a profile ``resources`` block and the declared
    ``share`` must equal that block's; ``bytes``: ``source`` points at a byte budget and ``idle``
    and ``reserve_bytes`` state what the profile has no block for. ``source_doc`` is a document id
    of the spec, ``@flow`` (the flow's runtime document) or ``None`` with ``source_file`` set.
    """

    member_id: str
    share: str
    handoff: str | None
    host_kinds: tuple[str, ...]
    form: str
    source_doc: str | None
    source_file: str | None
    path: str
    idle: str | None
    reserve_bytes: int | None


@dataclass(frozen=True, slots=True)
class GpuRoster:
    host_file: str
    gpu: int
    members: Mapping[str, GpuRosterMember]


@dataclass(frozen=True, slots=True)
class FlowProfileSpec:
    gpu_roster: GpuRoster
    documents: Mapping[str, DocumentSpec]
    services: Mapping[str, ServiceSpec]
    evidence: Mapping[str, tuple[EvidenceRow, ...]]
    flows: Mapping[str, FlowSpec]
    arms: Mapping[str, ArmSpec]
    comparison: Mapping[str, Any]
    stages: tuple[StageRow, ...]
    transfer: tuple[TransferEntry, ...]
    reference_files: tuple[ReferenceFile, ...]
    vlm_members: Mapping[str, VlmMember]
    generated_key_files: tuple[str, ...]
    arm_plan_directory: str
    unmeasured_values: tuple[UnmeasuredValue, ...]


def _closed(value: object, label: str, keys: set[str]) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise FlowProfileError(f"{label} must be a mapping")
    found = set(value)
    if found != keys:
        raise FlowProfileError(
            f"{label} keys differ: missing {sorted(keys - found)}, unknown {sorted(found - keys)}"
        )
    return value


def _text(value: object, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise FlowProfileError(f"{label} must be a non-empty string")
    return value


def _strings(value: object, label: str) -> tuple[str, ...]:
    if not isinstance(value, list) or not all(isinstance(i, str) and i for i in value):
        raise FlowProfileError(f"{label} must be a list of non-empty strings")
    if len(set(value)) != len(value):
        raise FlowProfileError(f"{label} repeats an entry")
    return tuple(value)


def _positive_int(value: object, label: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise FlowProfileError(f"{label} must be a positive integer")
    return value


def require_percentile(value: object, label: str = "percentile") -> int:
    """The one percentile domain, an integer in ``1..100``.

    The same domain as ``method_comparison.ComparisonSpec`` and ``nearest_rank`` (this module stays
    stdlib-only, so it cannot be imported there; ``test_4e_b1_fix`` pins all three to one
    accepted set), so a profile cannot name a percentile the report reader refuses.
    ``FlowProfileError`` is a ``ValueError``.
    """

    if type(value) is not int or not 0 < value <= 100:
        raise FlowProfileError(f"{label} must be an integer in (0, 100]")
    return value


def _positive_number(value: object, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not value > 0:
        raise FlowProfileError(f"{label} must be a positive number")
    return float(value)


def relative_path(value: object, label: str, *, prefixes: Sequence[str] = ()) -> str:
    """A plain project-relative POSIX path, optionally under one of ``prefixes``."""

    text = _text(value, label)
    # Split the raw text: PurePosixPath would fold "a/./b", "./a" and "a/" into a clean path.
    if not _SAFE_RELATIVE.fullmatch(text) or any(
        part in {"", ".", ".."} for part in text.split("/")
    ):
        raise FlowProfileError(f"{label} must be a plain project-relative path")
    if prefixes and not any(text.startswith(prefix.rstrip("/") + "/") for prefix in prefixes):
        raise FlowProfileError(f"{label} must be under one of {list(prefixes)}")
    return text


def _generated(value: object, label: str) -> str:
    text = relative_path(value, label, prefixes=_GENERATED_DIRECTORIES)
    if not text.endswith(".local.yaml") or text.count("/") != 2:
        raise FlowProfileError(f"{label} must be a direct child *.local.yaml")
    return text


def _sets(value: object, label: str) -> dict[str, str]:
    if not isinstance(value, dict):
        raise FlowProfileError(f"{label} must be a mapping of dotted paths to YAML text")
    for key, item in value.items():
        if not isinstance(key, str) or not re.fullmatch(r"[A-Za-z0-9_.-]+", key):
            raise FlowProfileError(f"{label} has a bad dotted path")
        if not isinstance(item, str):
            raise FlowProfileError(f"{label}.{key} must be YAML text")
    return dict(value)


def _parse_documents(raw: object) -> dict[str, DocumentSpec]:
    if not isinstance(raw, dict):
        raise FlowProfileError("documents must be a mapping")
    documents: dict[str, DocumentSpec] = {}
    for doc_id, item in raw.items():
        label = f"documents.{doc_id}"
        body = _closed(item, label, {"kind", "base", "service_kind", "overlays", "set", "output"})
        kind = body["kind"]
        if kind not in DOCUMENT_KINDS:
            raise FlowProfileError(f"{label}.kind must be one of {DOCUMENT_KINDS}")
        base = body["base"]
        if base != "rendered":
            base = relative_path(base, f"{label}.base", prefixes=("configs",))
        service_kind = body["service_kind"]
        if (kind == "service") != (service_kind is not None):
            raise FlowProfileError(f"{label}.service_kind is required for, and only for, a service")
        documents[doc_id] = DocumentSpec(
            doc_id=doc_id,
            kind=kind,
            base=base,
            service_kind=service_kind,
            overlays=tuple(
                relative_path(name, f"{label}.overlays", prefixes=("configs/overlays",))
                for name in _strings(body["overlays"], f"{label}.overlays")
            ),
            sets=_sets(body["set"], f"{label}.set"),
            output=_generated(body["output"], f"{label}.output"),
        )
    return documents


def _parse_services(raw: object) -> dict[str, ServiceSpec]:
    if not isinstance(raw, dict):
        raise FlowProfileError("services must be a mapping")
    services: dict[str, ServiceSpec] = {}
    for service_id, item in raw.items():
        label = f"services.{service_id}"
        body = _closed(item, label, {"port", "health_path", "serve", "service_name", "config"})
        port = body["port"]
        if isinstance(port, bool) or not isinstance(port, int) or not 1024 <= port <= 65535:
            raise FlowProfileError(f"{label}.port must be an unprivileged port")
        if body["service_name"] is not None:
            _text(body["service_name"], f"{label}.service_name")
        health = _text(body["health_path"], f"{label}.health_path")
        if not health.startswith("/"):
            raise FlowProfileError(f"{label}.health_path must start with /")
        services[service_id] = ServiceSpec(
            service_id,
            port,
            health,
            _text(body["serve"], f"{label}.serve"),
            body["service_name"],
            _text(body["config"], f"{label}.config"),
        )
    if len({service.port for service in services.values()}) != len(services):
        raise FlowProfileError("two services share a port")
    return services


def _parse_evidence(raw: object) -> dict[str, tuple[EvidenceRow, ...]]:
    if not isinstance(raw, dict):
        raise FlowProfileError("evidence must be a mapping")
    parsed: dict[str, tuple[EvidenceRow, ...]] = {}
    for listener, rows in raw.items():
        if not isinstance(rows, list):
            raise FlowProfileError(f"evidence.{listener} must be a list")
        built: list[EvidenceRow] = []
        for index, row in enumerate(rows):
            body = _closed(row, f"evidence.{listener}[{index}]", {"id", "path_key", "report"})
            path_key = _text(body["path_key"], "path_key")
            if not path_key.endswith("evidence_path"):
                raise FlowProfileError("evidence path_key must end with evidence_path")
            report = body["report"]
            built.append(
                EvidenceRow(
                    _text(body["id"], "id"),
                    path_key,
                    None if report is None else relative_path(report, "report"),
                )
            )
        if len({row.row_id for row in built}) != len(built):
            raise FlowProfileError(f"evidence.{listener} repeats a row id")
        parsed[listener] = tuple(built)
    return parsed


def _parse_variant(raw: object, label: str, plan_digest: str | None) -> PlanVariant | None:
    if raw is None:
        return None
    body = _closed(
        raw,
        label,
        {
            "output",
            "output_root",
            "cases_sha256",
            "case_n",
            "inter_job_cooldown_seconds",
            "label",
        },
    )
    if plan_digest is None:
        # A variant of an unpinned plan would silently follow whatever bytes the plan has.
        raise FlowProfileError(f"{label} needs a plan pinned by plan_sha256")
    cases_digest = body["cases_sha256"]
    if not (isinstance(cases_digest, str) and re.fullmatch(r"[0-9a-f]{64}", cases_digest)):
        raise FlowProfileError(f"{label}.cases_sha256 must be 64 lowercase hex digits")
    case_n = body["case_n"]
    return PlanVariant(
        output=_variant_output(body["output"], f"{label}.output"),
        output_root=relative_path(body["output_root"], f"{label}.output_root", prefixes=("runs",)),
        cases_sha256=cases_digest,
        case_n=None if case_n is None else _positive_int(case_n, f"{label}.case_n"),
        inter_job_cooldown_seconds=_non_negative_number(
            body["inter_job_cooldown_seconds"], f"{label}.inter_job_cooldown_seconds"
        ),
        label=_text(body["label"], f"{label}.label"),
    )


def _variant_output(value: object, label: str) -> str:
    path = relative_path(value, label, prefixes=("configs/evaluation",))
    if not path.endswith(".local.json"):
        # Generated plans must match the ignore pattern, so they never reach Git.
        raise FlowProfileError(f"{label} must be a generated *.local.json file")
    return path


def _non_negative_number(value: object, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value < 0:
        raise FlowProfileError(f"{label} must be a non-negative number")
    return float(value)


def _parse_flows(raw: object) -> dict[str, FlowSpec]:
    if not isinstance(raw, dict):
        raise FlowProfileError("flows must be a mapping")
    flows: dict[str, FlowSpec] = {}
    for flow_id, item in raw.items():
        label = f"flows.{flow_id}"
        body = _closed(
            item,
            label,
            {
                "title",
                "plan",
                "plan_sha256",
                "plan_variant",
                "output_path",
                "run_id",
                "latency_target_seconds",
                "config",
                "preflight",
                "client",
                "service_documents",
                "services",
                "evidence",
                "gpu_members",
            },
        )
        digest = body["plan_sha256"]
        if digest is not None and not (
            isinstance(digest, str) and re.fullmatch(r"[0-9a-f]{64}", digest)
        ):
            raise FlowProfileError(f"{label}.plan_sha256 must be null or 64 lowercase hex digits")
        output = body["output_path"]
        if isinstance(output, str) and output.startswith(RUN_OUTPUT_PREFIX):
            output = RUN_OUTPUT_PREFIX + relative_path(
                output[len(RUN_OUTPUT_PREFIX) :], f"{label}.output_path"
            )
        elif output is not None:
            output = relative_path(output, f"{label}.output_path", prefixes=("runs",))
        flows[flow_id] = FlowSpec(
            flow_id=flow_id,
            title=_text(body["title"], f"{label}.title"),
            plan=relative_path(body["plan"], f"{label}.plan", prefixes=("configs", "data", "runs")),
            plan_sha256=digest,
            plan_variant=_parse_variant(body["plan_variant"], f"{label}.plan_variant", digest),
            output_path=output,
            run_id=relative_path(body["run_id"], f"{label}.run_id"),
            latency_target_seconds=_positive_number(
                body["latency_target_seconds"], f"{label}.latency_target_seconds"
            ),
            config_doc=_text(body["config"], f"{label}.config"),
            preflight_doc=_text(body["preflight"], f"{label}.preflight"),
            client_doc=None if body["client"] is None else _text(body["client"], f"{label}.client"),
            service_docs=_strings(body["service_documents"], f"{label}.service_documents"),
            services=_strings(body["services"], f"{label}.services"),
            evidence=_strings(body["evidence"], f"{label}.evidence"),
            gpu_members=_strings(body["gpu_members"], f"{label}.gpu_members"),
        )
    return flows


# Protocol-bound vocabulary of the roster rows (``resource_admission`` shares and idle residency).
_ROSTER_SHARES: Final = ("time_shared", "budgeted")
_ROSTER_IDLE: Final = ("none", "context", "model")
_ROSTER_HANDOFFS: Final = ("host_lease", "service_lease")


def _parse_gpu_roster(raw: object) -> GpuRoster:
    body = _closed(raw, "gpu_roster", {"host_file", "gpu", "members"})
    gpu = body["gpu"]
    if type(gpu) is not int or gpu < 0:
        raise FlowProfileError("gpu_roster.gpu must be a non-negative integer")
    members_raw = body["members"]
    if not isinstance(members_raw, dict) or not members_raw:
        raise FlowProfileError("gpu_roster.members must be a non-empty mapping")
    members: dict[str, GpuRosterMember] = {}
    for member_id, item in members_raw.items():
        label = f"gpu_roster.members.{member_id}"
        row = _closed(
            item,
            label,
            {"share", "handoff", "host_kinds", "form", "source", "idle", "reserve_bytes"},
        )
        source = _closed(row["source"], f"{label}.source", {"doc", "file", "path"})
        if (source["doc"] is None) == (source["file"] is None):
            raise FlowProfileError(f"{label}.source needs exactly one of doc and file")
        share = row["share"]
        if share not in _ROSTER_SHARES:
            raise FlowProfileError(f"{label}.share must be one of {_ROSTER_SHARES}")
        handoff = row["handoff"]
        if (share == "time_shared") != (handoff in _ROSTER_HANDOFFS):
            raise FlowProfileError(
                f"{label}.handoff must be one of {_ROSTER_HANDOFFS} for a time_shared member "
                "and null for a budgeted one"
            )
        host_kinds = _strings(row["host_kinds"], f"{label}.host_kinds")
        if bool(host_kinds) != (handoff == "host_lease"):
            raise FlowProfileError(f"{label}.host_kinds are required for, and only for, host_lease")
        form = row["form"]
        idle, reserve = row["idle"], row["reserve_bytes"]
        if form == "resources":
            if idle is not None or reserve is not None:
                raise FlowProfileError(f"{label}: a resources form takes its figures from the file")
        elif form == "bytes":
            if idle not in _ROSTER_IDLE or type(reserve) is not int or reserve < 0:
                raise FlowProfileError(
                    f"{label}: a bytes form needs idle {_ROSTER_IDLE} and a reserve_bytes integer"
                )
        else:
            raise FlowProfileError(f"{label}.form must be resources or bytes")
        members[member_id] = GpuRosterMember(
            member_id=member_id,
            share=share,
            handoff=handoff,
            host_kinds=host_kinds,
            form=form,
            source_doc=None if source["doc"] is None else _text(source["doc"], f"{label}.doc"),
            source_file=None
            if source["file"] is None
            else relative_path(source["file"], f"{label}.file", prefixes=("configs",)),
            path=_text(source["path"], f"{label}.path"),
            idle=idle,
            reserve_bytes=reserve,
        )
    return GpuRoster(
        host_file=relative_path(body["host_file"], "gpu_roster.host_file", prefixes=("configs",)),
        gpu=gpu,
        members=members,
    )


def _parse_arms(raw: object) -> dict[str, ArmSpec]:
    if not isinstance(raw, dict):
        raise FlowProfileError("arms must be a mapping")
    arms: dict[str, ArmSpec] = {}
    for arm_id, item in raw.items():
        label = f"arms.{arm_id}"
        body = _closed(
            item,
            label,
            {
                "flow",
                "group",
                "decisions",
                "role",
                "overlay",
                "cases",
                "state",
                "services",
                "evidence",
                "reuse_flow_run",
            },
        )
        if body["role"] not in {"baseline", "variant", "standalone"}:
            raise FlowProfileError(f"{label}.role must be baseline, variant or standalone")
        if body["state"] not in {"warm", "cold"}:
            raise FlowProfileError(f"{label}.state must be warm or cold")
        if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", arm_id):
            raise FlowProfileError(f"{label} id must be lower-case words joined by hyphens")
        arms[arm_id] = ArmSpec(
            arm_id=arm_id,
            flow=_text(body["flow"], f"{label}.flow"),
            group=_text(body["group"], f"{label}.group"),
            decisions=_text(body["decisions"], f"{label}.decisions"),
            role=body["role"],
            overlay=relative_path(
                body["overlay"], f"{label}.overlay", prefixes=("configs/overlays",)
            ),
            cases=_positive_int(body["cases"], f"{label}.cases"),
            state=body["state"],
            services=None
            if body["services"] is None
            else _strings(body["services"], f"{label}.services"),
            evidence=None
            if body["evidence"] is None
            else _strings(body["evidence"], f"{label}.evidence"),
            reuse_flow_run=None
            if body["reuse_flow_run"] is None
            else _text(body["reuse_flow_run"], f"{label}.reuse_flow_run"),
        )
    return arms


def _parse_stages(raw: object) -> tuple[StageRow, ...]:
    if not isinstance(raw, list):
        raise FlowProfileError("stages must be a list")
    rows: list[StageRow] = []
    for index, item in enumerate(raw):
        label = f"stages[{index}]"
        body = _closed(item, label, {"stage", "state", "reason", "checks"})
        state = body["state"]
        if state not in STAGE_STATES:
            raise FlowProfileError(f"{label}.state must be one of {STAGE_STATES}")
        reason = body["reason"]
        if state == "on":
            if reason is not None:
                raise FlowProfileError(f"{label} is on and takes no reason")
            if not isinstance(body["checks"], list) or not body["checks"]:
                raise FlowProfileError(
                    f"{label} is on and needs a check against a rendered document"
                )
        else:
            _text(reason, f"{label}.reason")
            if body["checks"]:
                raise FlowProfileError(f"{label} is {state} and takes no check")
        checks = tuple(
            StageCheck(
                _text(check["document"], f"{label}.document"),
                _text(check["path"], f"{label}.path"),
                check["equals"],
            )
            for check in (
                _closed(c, f"{label}.checks", {"document", "path", "equals"})
                for c in body["checks"]
            )
        )
        rows.append(StageRow(_text(body["stage"], f"{label}.stage"), state, reason or "", checks))
    return tuple(rows)


def _parse_transfer(raw: object) -> tuple[TransferEntry, ...]:
    if not isinstance(raw, list) or not raw:
        raise FlowProfileError("transfer must be a non-empty list")
    entries: list[TransferEntry] = []
    for index, item in enumerate(raw):
        body = _closed(item, f"transfer[{index}]", {"path", "kind", "required", "why"})
        if body["kind"] not in {"file", "dir"}:
            raise FlowProfileError("transfer kind must be file or dir")
        if not isinstance(body["required"], bool):
            raise FlowProfileError("transfer required must be true or false")
        path = relative_path(body["path"], "transfer.path", prefixes=TRANSFER_PREFIXES)
        parts = path.split("/")
        if parts[0] == "runs" and parts[1] in RENTAL_RUN_DIRECTORIES:
            # The rental's own evidence and the archive directory are never a transfer target.
            raise FlowProfileError("transfer path must not be the run directory of the rental")
        entries.append(
            TransferEntry(
                path,
                body["kind"],
                body["required"],
                _text(body["why"], "transfer.why"),
            )
        )
    if len({entry.path for entry in entries}) != len(entries):
        raise FlowProfileError("transfer repeats a path")
    return tuple(entries)


def _parse_references(raw: object) -> tuple[ReferenceFile, ...]:
    if not isinstance(raw, list):
        raise FlowProfileError("reference_files must be a list")
    rows: list[ReferenceFile] = []
    for index, item in enumerate(raw):
        label = f"reference_files[{index}]"
        body = _closed(item, label, {"path", "sha256", "why"})
        digest = body["sha256"]
        if not (isinstance(digest, str) and re.fullmatch(r"[0-9a-f]{64}", digest)):
            raise FlowProfileError(f"{label}.sha256 must be 64 lowercase hex digits")
        rows.append(
            ReferenceFile(
                relative_path(
                    body["path"], f"{label}.path", prefixes=("configs", "evaluation-data")
                ),
                digest,
                _text(body["why"], f"{label}.why"),
            )
        )
    if len({row.path for row in rows}) != len(rows):
        raise FlowProfileError("reference_files repeats a path")
    return tuple(rows)


def check_references(root: Path, spec: FlowProfileSpec) -> list[dict[str, str]]:
    """Compare each committed reference file with its pinned digest (listing only, no refusal)."""

    rows: list[dict[str, str]] = []
    for reference in spec.reference_files:
        path = root / reference.path
        if not path.is_file():
            status = "missing"
        elif sha256_file(path) != reference.sha256:
            status = "mismatch"
        else:
            status = "ok"
        rows.append({"path": reference.path, "sha256": reference.sha256, "status": status})
    return rows


def _parse_unmeasured(raw: object, top: Mapping[str, Any]) -> tuple[UnmeasuredValue, ...]:
    if not isinstance(raw, list):
        raise FlowProfileError("unmeasured_values must be a list")
    rows: list[UnmeasuredValue] = []
    for index, item in enumerate(raw):
        label = f"unmeasured_values[{index}]"
        body = _closed(item, label, {"path", "measured_by"})
        path = _strings(body["path"], f"{label}.path")
        node: Any = top
        for key in path:
            if not isinstance(node, dict) or key not in node:
                raise FlowProfileError(f"{label}.path does not resolve in the spec")
            node = node[key]
        if isinstance(node, (dict, list)) or node is None:
            raise FlowProfileError(f"{label}.path must name one scalar value")
        rows.append(UnmeasuredValue(path, node, _text(body["measured_by"], f"{label}.measured_by")))
    if len({row.path for row in rows}) != len(rows):
        raise FlowProfileError("unmeasured_values repeats a path")
    return tuple(rows)


def unmeasured_report(spec: FlowProfileSpec) -> list[dict[str, Any]]:
    """The values the rental has to measure, with the figure the profile uses until then."""

    return [
        {
            "path": ".".join(row.path),
            "value": row.value,
            "status": "unmeasured, measured on the rental",
            "measured_by": row.measured_by,
        }
        for row in spec.unmeasured_values
    ]


def _parse_members(raw: object) -> dict[str, VlmMember]:
    if not isinstance(raw, dict):
        raise FlowProfileError("vlm_members must be a mapping")
    members: dict[str, VlmMember] = {}
    for member_id, item in raw.items():
        label = f"vlm_members.{member_id}"
        body = _closed(
            item,
            label,
            {
                "host_profile",
                "host_file",
                "output",
                "vram_budget_bytes",
                "ram_budget_bytes",
                "share",
                "lease_timeout_seconds",
                "gateway_request_timeout_seconds",
                "drain_deadline_seconds",
            },
        )
        members[member_id] = VlmMember(
            member_id,
            relative_path(
                body["host_profile"], f"{label}.host_profile", prefixes=("configs/vast",)
            ),
            relative_path(body["host_file"], f"{label}.host_file", prefixes=("configs/hosts",)),
            relative_path(body["output"], f"{label}.output", prefixes=("configs/services",)),
            _positive_int(body["vram_budget_bytes"], f"{label}.vram_budget_bytes"),
            _positive_int(body["ram_budget_bytes"], f"{label}.ram_budget_bytes"),
            _text(body["share"], f"{label}.share"),
            _positive_number(body["lease_timeout_seconds"], f"{label}.lease_timeout_seconds"),
            _positive_number(
                body["gateway_request_timeout_seconds"], f"{label}.gateway_request_timeout_seconds"
            ),
            _positive_int(body["drain_deadline_seconds"], f"{label}.drain_deadline_seconds"),
        )
    return members


def parse_spec(raw: object) -> FlowProfileSpec:
    """Validate the spec; every key is required and no unknown key is accepted."""

    top = _closed(
        raw,
        "spec",
        {
            "schema",
            "notes",
            "gpu_roster",
            "documents",
            "services",
            "evidence",
            "flows",
            "arms",
            "comparison",
            "stages",
            "transfer",
            "reference_files",
            "vlm_members",
            "generated_key_files",
            "arm_plan_directory",
            "unmeasured_values",
        },
    )
    if top["schema"] != SPEC_SCHEMA:
        raise FlowProfileError(f"spec schema must be {SPEC_SCHEMA}")
    _text(top["notes"], "notes")
    comparison = _closed(
        top["comparison"], "comparison", {"target_percentile", "small_n_threshold"}
    )
    require_percentile(comparison["target_percentile"], "comparison.target_percentile")
    _positive_int(comparison["small_n_threshold"], "comparison.small_n_threshold")
    spec = FlowProfileSpec(
        gpu_roster=_parse_gpu_roster(top["gpu_roster"]),
        documents=_parse_documents(top["documents"]),
        services=_parse_services(top["services"]),
        evidence=_parse_evidence(top["evidence"]),
        flows=_parse_flows(top["flows"]),
        arms=_parse_arms(top["arms"]),
        comparison=comparison,
        stages=_parse_stages(top["stages"]),
        transfer=_parse_transfer(top["transfer"]),
        reference_files=_parse_references(top["reference_files"]),
        vlm_members=_parse_members(top["vlm_members"]),
        generated_key_files=tuple(
            relative_path(name, "generated_key_files", prefixes=(".secrets",))
            for name in _strings(top["generated_key_files"], "generated_key_files")
        ),
        arm_plan_directory=relative_path(
            top["arm_plan_directory"], "arm_plan_directory", prefixes=(".tmp", "data", "runs")
        ),
        unmeasured_values=_parse_unmeasured(top["unmeasured_values"], top),
    )
    _cross_check(spec)
    return spec


def _cross_check(spec: FlowProfileSpec) -> None:
    outputs = [doc.output for doc in spec.documents.values()]
    if len(set(outputs)) != len(outputs):
        raise FlowProfileError("two documents share an output file")
    for flow in spec.flows.values():
        if flow.plan_variant is not None and flow.output_path is not None:
            raise FlowProfileError(f"flow {flow.flow_id} sets both plan_variant and output_path")
        for name, kind in (
            (flow.config_doc, "runtime"),
            (flow.preflight_doc, "preflight"),
            *(((flow.client_doc, "client"),) if flow.client_doc else ()),
            *((name, "service") for name in flow.service_docs),
        ):
            document = spec.documents.get(name)
            if document is None or document.kind != kind:
                raise FlowProfileError(f"flow {flow.flow_id} needs {name} as a {kind} document")
        _known(spec.services, flow.services, f"flow {flow.flow_id} service")
        _known(spec.evidence, flow.evidence, f"flow {flow.flow_id} evidence")
        _known(spec.gpu_roster.members, flow.gpu_members, f"flow {flow.flow_id} GPU member")
        if len(set(flow.gpu_members)) != len(flow.gpu_members):
            raise FlowProfileError(f"flow {flow.flow_id} lists a GPU member twice")
    for member in spec.gpu_roster.members.values():
        if (
            member.source_doc is not None
            and member.source_doc != FLOW_CONFIG_REFERENCE
            and member.source_doc not in spec.documents
        ):
            raise FlowProfileError(
                f"GPU member {member.member_id} reads the unknown document {member.source_doc}"
            )
    for service in spec.services.values():
        if service.config != FLOW_CONFIG_REFERENCE and service.config not in spec.documents:
            relative_path(
                service.config, f"service {service.service_id} config", prefixes=("configs",)
            )
    for arm in spec.arms.values():
        if arm.flow not in spec.flows:
            raise FlowProfileError(f"arm {arm.arm_id} names an unknown flow {arm.flow}")
        if arm.services is not None:
            _known(spec.services, arm.services, f"arm {arm.arm_id} service")
        if arm.evidence is not None:
            _known(spec.evidence, arm.evidence, f"arm {arm.arm_id} evidence")
        if arm.reuse_flow_run is not None:
            flow = spec.flows[arm.flow]
            if arm.reuse_flow_run != arm.flow:
                raise FlowProfileError(f"arm {arm.arm_id} may reuse only a run of flow {arm.flow}")
            if arm.role != "baseline":
                raise FlowProfileError(f"arm {arm.arm_id} reuses a main run but is not a baseline")
            if flow.plan_variant is not None or flow.output_path is not None:
                raise FlowProfileError(
                    f"arm {arm.arm_id} reuses flow {flow.flow_id}, which has no plain run directory"
                )
            if arm.services is not None or arm.evidence is not None:
                raise FlowProfileError(
                    f"arm {arm.arm_id} reuses a main run and starts no listener of its own"
                )
    for group in {arm.group for arm in spec.arms.values()}:
        members = [arm for arm in spec.arms.values() if arm.group == group]
        # A standalone arm is a group of one: a backend measured against the flow target with no
        # method to compare it with (decision 507: the Qwen-Image and SDXL arms).
        if any(arm.role == "standalone" for arm in members):
            if len(members) != 1:
                raise FlowProfileError(f"arm group {group} has a standalone arm and other arms")
        elif not any(arm.role == "baseline" for arm in members) or len(members) < 2:
            raise FlowProfileError(f"arm group {group} needs a baseline and at least one variant")
        if len({(arm.flow, arm.cases) for arm in members}) != 1:
            raise FlowProfileError(f"arm group {group} mixes flows or case counts")
    for row in spec.stages:
        for check in row.checks:
            if check.document not in spec.documents:
                raise FlowProfileError(
                    f"stage {row.stage} checks an unknown document {check.document}"
                )
    if not any(row.state == "on" for row in spec.stages):
        raise FlowProfileError("the stage table has no on row")


def _known(table: Mapping[str, object], names: Sequence[str], label: str) -> None:
    for name in names:
        if name not in table:
            raise FlowProfileError(f"{label} {name} is not defined")


def load_spec(root: Path, path: str = DEFAULT_SPEC) -> FlowProfileSpec:
    target = root / relative_path(path, "spec path", prefixes=("configs",))
    try:
        data = target.read_bytes()
    except OSError as error:
        raise FlowProfileError("the flow profile spec is unreadable") from error
    if len(data) > MAX_SPEC_BYTES:
        raise FlowProfileError("the flow profile spec is too large")
    try:
        return parse_spec(_loads_bounded(data.decode("utf-8"), object_pairs_hook=_no_duplicates))
    except (UnicodeError, json.JSONDecodeError, _JsonDepthError) as error:
        raise FlowProfileError("the flow profile spec is not UTF-8 JSON") from error


class _JsonDepthError(ValueError):
    """The JSON text nests containers deeper than ``MAX_JSON_DEPTH``."""


def _loads_bounded(text: str, **kwargs: Any) -> Any:
    """``json.loads`` after the stdlib nesting scan of ``vast_host`` (root counts as depth 1)."""

    if _nesting_exceeds(text, MAX_JSON_DEPTH):
        raise _JsonDepthError("JSON nesting is too deep")
    return json.loads(text, **kwargs)


def _read_json_file(path: Path) -> Any:
    """One size-capped, depth-bounded JSON file; a refusal is an ``OSError`` or ``ValueError``."""

    with path.open("rb") as handle:
        data = handle.read(MAX_JSON_FILE_BYTES + 1)
    if len(data) > MAX_JSON_FILE_BYTES:
        raise ValueError(f"{path.name} is larger than {MAX_JSON_FILE_BYTES} bytes")
    return _loads_bounded(data.decode("utf-8"))


def require_passing_fold_gate(root: Path, record: object) -> dict[str, Any]:
    """The probe record that lets ``--fold-check`` render, refused unless it shows a pass.

    Reads the ``results.json`` of a finished ``fold_risks_probe.py --route local`` run (review
    B-F6): probe 4 by its pinned sha256, on the local checker, every item run, the gate written
    by the probe itself ``PASS``. A missing, unreadable, other-probe, incomplete or failing record
    refuses the render, so the switch cannot be flipped on a number read by eye.
    """

    if record is None:
        raise FlowProfileError("--fold-check needs --fold-check-record (the passing probe record)")
    relative = relative_path(record, "fold check record", prefixes=("runs",))
    try:
        data = _read_json_file(root / relative)
    except (OSError, ValueError) as error:
        raise FlowProfileError(f"fold check record {relative} is unreadable") from error
    gate = data.get("gate") if isinstance(data, dict) else None
    if not (
        isinstance(data, dict)
        and isinstance(gate, dict)
        and data.get("probe_id") == FOLD_GATE_PROBE_ID
        and data.get("probe_sha256") == FOLD_GATE_PROBE_SHA256
        and data.get("route") == "local"
        and data.get("stopped") is None
        and gate.get("status") == "PASS"
        and gate.get("complete_run") is True
    ):
        raise FlowProfileError(
            f"fold check record {relative} is not a complete, passing {FOLD_GATE_PROBE_ID} "
            "run on the local checker"
        )
    return data


def _no_duplicates(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    keys = [key for key, _ in pairs]
    if len(set(keys)) != len(keys):
        raise FlowProfileError("the flow profile spec repeats a key")
    return dict(pairs)


# ---------------------------------------------------------------------------------------
# Document building
# ---------------------------------------------------------------------------------------


def _read_yaml(root: Path, relative: str) -> dict[str, Any]:
    import yaml

    try:
        return _loads((root / relative).read_text(encoding="utf-8"))
    except (OSError, UnicodeError, yaml.YAMLError) as error:
        raise FlowProfileError(f"{relative} is unreadable as a profile") from error


def _loads(text: str) -> dict[str, Any]:
    from .config import load_profile_yaml

    loaded = load_profile_yaml(text)
    if not isinstance(loaded, dict):
        raise FlowProfileError("a profile must be a mapping")
    return loaded


def merge_overlay(base: dict[str, Any], overlay: Mapping[str, Any]) -> None:
    """Deep-merge ``overlay`` into ``base``; mappings merge, every other value is replaced."""

    for key, value in overlay.items():
        if isinstance(value, dict) and isinstance(base.get(key), dict):
            merge_overlay(base[key], value)
        else:
            base[key] = copy.deepcopy(value)


def lookup(document: Mapping[str, Any], dotted: str) -> Any:
    node: Any = document
    for part in dotted.split("."):
        if not isinstance(node, dict) or part not in node:
            raise FlowProfileError(f"path {dotted} does not exist in the document")
        node = node[part]
    return node


def set_path(document: dict[str, Any], dotted: str, text: str) -> None:
    """Replace the value at an existing dotted path by the YAML value ``text``."""

    import yaml

    from .config import load_profile_yaml

    parent_path, _, leaf = dotted.rpartition(".")
    parent = lookup(document, parent_path) if parent_path else document
    if not isinstance(parent, dict) or leaf not in parent:
        raise FlowProfileError(f"set path {dotted} does not exist")
    try:
        parent[leaf] = load_profile_yaml(text)
    except yaml.YAMLError as error:
        raise FlowProfileError(f"set value of {dotted} is not YAML") from error


def dump_document(document: Mapping[str, Any]) -> str:
    import yaml

    dumped: str = yaml.safe_dump(document, sort_keys=False, width=120, allow_unicode=True)
    return _HEADER + dumped


def build_document(
    root: Path,
    doc: DocumentSpec,
    *,
    base_config: str,
    extra_overlays: Sequence[str] = (),
    extra_sets: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """The merged document before evidence binding; ``base_config`` is the rendered profile."""

    built = _read_yaml(root, base_config if doc.base == "rendered" else doc.base)
    for overlay in (*doc.overlays, *extra_overlays):
        merge_overlay(built, _read_yaml(root, overlay))
    for dotted, text in {**doc.sets, **(extra_sets or {})}.items():
        set_path(built, dotted, text)
    return built


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def sha_key(path_key: str) -> str:
    return path_key[: -len("path")] + "sha256"


def bind_qwen_http_output(
    document: dict[str, Any],
    rows: Sequence[EvidenceRow],
    run_dir: str,
    *,
    route_id: str,
) -> str:
    """Set the selected Qwen route's hashed output setting to its current rental."""

    route_path = f"editor.services.{route_id}"
    path_key = f"{route_path}.http_evidence_path"
    matches = [row for row in rows if row.row_id == "qwen-http" or row.path_key == path_key]
    if (
        len(matches) != 1
        or matches[0].row_id != "qwen-http"
        or matches[0].path_key != path_key
        or matches[0].report is None
    ):
        raise FlowProfileError(f"no unique same-rental report is declared for {path_key}")
    report = relative_path(matches[0].report, "Qwen HTTP report")
    parts = report.split("/")
    # The core validator reads relative candidates from the named, published report directory.
    if len(parts) != 2 or parts[-1] != "qwen21-http-qualification.json":
        raise FlowProfileError("Qwen HTTP report must be the protocol file in a rental child")
    rental = relative_path(run_dir, "Qwen rental", prefixes=("runs/vast",))
    if len(rental.split("/")) != 3:
        raise FlowProfileError("Qwen rental must be a direct directory under runs/vast")
    configured = f"./{rental}/{parts[0]}"
    key = (*route_path.split("."), "http_qualification", "output_directory")
    lookup(document, ".".join(key))
    node = document
    for part in key[:-1]:
        child = dict(node[part])
        node[part] = child
        node = child
    node[key[-1]] = configured
    return configured


def bind_evidence(
    document: dict[str, Any], rows: Sequence[EvidenceRow], root: Path, run_dir: str
) -> tuple[list[str], list[str]]:
    """Bind each row's report of this rental; returns (missing row ids, unbound row ids)."""

    missing: list[str] = []
    unbound: list[str] = []
    for row in rows:
        lookup(document, row.path_key)
        lookup(document, sha_key(row.path_key))
        if row.report is None:
            unbound.append(row.row_id)
            continue
        report = root / run_dir / row.report
        if not report.is_file():
            missing.append(row.row_id)
            continue
        if row.row_id == "qwen-http":
            # Render runs in the project environment. Use the same bounded artifact reader as
            # the producer, so links into earlier rentals cannot stand in for this report.
            from .managed_service_server import MAX_CAPABILITY_EVIDENCE_BYTES
            from .safe_artifact_io import read_bounded_project_file

            try:
                raw = read_bounded_project_file(
                    report,
                    project_root=root,
                    max_bytes=MAX_CAPABILITY_EVIDENCE_BYTES,
                    require_single_link=True,
                )
            except (OSError, ValueError) as error:
                raise FlowProfileError("Qwen HTTP same-rental report is invalid") from error
            if not raw:
                raise FlowProfileError("Qwen HTTP same-rental report is empty")
            digest = hashlib.sha256(raw).hexdigest()
        else:
            digest = sha256_file(report)
        for key, value in (
            (row.path_key, f"./{run_dir}/{row.report}"),
            (sha_key(row.path_key), digest),
        ):
            parent_path, _, leaf = key.rpartition(".")
            lookup(document, parent_path)[leaf] = value
    return missing, unbound


def _refuse_hosted_cloud(allow_cloud: object) -> None:
    """Decision 262: a rented host holds no cloud credential, so a hosted runtime or knowledge
    document that asks for the cloud policy is refused at render, not at launch."""

    if allow_cloud is not False:
        raise ValueError(
            "a hosted Vast document requires policy.allow_cloud=false; "
            "provider credentials belong to the local orchestrator (decision 262)"
        )


def _validate(root: Path, doc: DocumentSpec, output: str) -> Any:
    """Load the written file with the real loader of its kind."""

    from .config import load_runtime_settings, load_service_settings
    from .paths import ProjectPaths

    if doc.kind == "runtime":
        loaded = load_runtime_settings(output, root)
        _refuse_hosted_cloud(loaded.settings.policy.allow_cloud)
        return loaded
    elif doc.kind == "service":
        assert doc.service_kind is not None
        loaded = load_service_settings(output, root, doc.service_kind)  # type: ignore[arg-type]
        if doc.service_kind == "knowledge":
            _refuse_hosted_cloud(loaded.settings.policy.allow_cloud)
        return loaded
    elif doc.kind == "client":
        from .generation_http_client import load_generation_http_client_settings

        load_generation_http_client_settings(ProjectPaths(root), output)
    else:
        from .gpu_preflight_profile import load_preflight_profile

        load_preflight_profile(ProjectPaths(root), output)
    return None


def write_document(root: Path, doc: DocumentSpec, built: Mapping[str, Any], output: str) -> None:
    """Write, then load; a refusal removes the file and raises with the document id."""

    target = root / output
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("w", encoding="utf-8", newline="\n") as handle:
        handle.write(dump_document(built))
    try:
        _validate(root, doc, output)
    except Exception as error:
        target.unlink(missing_ok=True)
        raise FlowProfileError(
            f"document {doc.doc_id} was refused by its loader: {error}"
        ) from error


def _publish_shared_service(root: Path, doc: DocumentSpec, built: Mapping[str, Any]) -> None:
    """Keep the last validated service profile visible until its replacement is ready."""

    root = root.resolve()
    output = _generated(doc.output, "shared service output")
    target = root / output
    try:
        if resolve_in_root(root, output) != target:
            raise VastHostError("path redirects the shared service output")
    except VastHostError as error:
        raise FlowProfileError(f"document {doc.doc_id} output path is invalid: {error}") from error

    target.parent.mkdir(parents=True, exist_ok=True)
    staged: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            newline="\n",
            dir=target.parent,
            prefix=".vast-service-",
            suffix=".local.yaml",
            delete=False,
        ) as handle:
            staged = Path(handle.name)
            handle.write(dump_document(built))
        try:
            _validate(root, doc, staged.relative_to(root).as_posix())
        except Exception as error:
            raise FlowProfileError(
                f"document {doc.doc_id} was refused by its loader: {error}"
            ) from error
        staged.replace(target)
    finally:
        if staged is not None:
            staged.unlink(missing_ok=True)


# ---------------------------------------------------------------------------------------
# Stage table
# ---------------------------------------------------------------------------------------


def check_stages(
    spec: FlowProfileSpec,
    built: Mapping[str, Mapping[str, Any]],
    *,
    selected_documents: frozenset[str] | None = None,
) -> list[dict[str, Any]]:
    """Check all obligations in the declared flow scope; missing inputs never pass.

    The default scope is the complete spec, not whichever documents happened to build.
    A renderer may supply its profile-declared document set for an explicit flow subset.
    """

    report: list[dict[str, Any]] = []
    failures: list[str] = []
    for row in spec.stages:
        entry: dict[str, Any] = {"stage": row.stage, "state": row.state}
        if row.reason:
            entry["reason"] = row.reason
        checks = row.checks
        if selected_documents is not None:
            checks = tuple(check for check in checks if check.document in selected_documents)
            entry["outside_selected_flow"] = sorted(
                {check.document for check in row.checks if check.document not in selected_documents}
            )
            if row.checks and not checks:
                entry.update(state="not_selected", declared_state=row.state)
                report.append(entry)
                continue
        checked = 0
        for check in checks:
            document = built.get(check.document)
            if document is None:
                failures.append(f"{row.stage}: required document {check.document} is absent")
                continue
            checked += 1
            try:
                actual = lookup(document, check.path)
            except FlowProfileError:
                failures.append(f"{row.stage}: {check.document}.{check.path} is absent")
                continue
            if actual != check.equals:
                failures.append(
                    f"{row.stage}: {check.document}.{check.path} is {actual!r}, "
                    f"not {check.equals!r}"
                )
        if row.state == "on":
            entry["checked"] = checked
            if checked == 0:
                failures.append(f"{row.stage}: active stage has no checked obligations")
        report.append(entry)
    if not any(entry.get("state") == "on" and entry.get("checked", 0) > 0 for entry in report):
        failures.append("no active stage obligations were checked in the selected flow scope")
    if failures:
        raise FlowProfileError(
            "stage table disagrees with the rendered documents: " + "; ".join(failures)
        )
    return report


def _resolve_roster_profile(root: Path, path: str) -> Path:
    try:
        return resolve_in_root(root, path)
    except (OSError, RuntimeError, VastHostError) as error:
        raise FlowProfileError(f"GPU roster profile path {path} is invalid") from error


def _profile_output(spec: FlowProfileSpec, reference: str, runtime_output: str) -> str:
    if reference == FLOW_CONFIG_REFERENCE:
        return runtime_output
    if reference in spec.documents:
        return spec.documents[reference].output
    return reference


def _runtime_output(spec: FlowProfileSpec, flow: FlowSpec, arm_id: str | None) -> str:
    return (
        arm_output(f"vast-arm-{arm_id}", "config")
        if arm_id is not None
        else spec.documents[flow.config_doc].output
    )


def _selected_service_ids(flow: FlowSpec, arm: ArmSpec | None) -> tuple[str, ...]:
    if arm is not None:
        if arm.flow != flow.flow_id:
            raise FlowProfileError(f"arm {arm.arm_id} does not belong to flow {flow.flow_id}")
        if arm.services is not None:
            return arm.services
    return flow.services


def _editor_listener(document: Mapping[str, Any], service_name: str | None) -> tuple[str, Any]:
    if service_name is None:
        raise ValueError("editor service identity is required")
    services = document["editor"]["local_services"]
    matches = [
        (key, local["service"])
        for key, local in services.items()
        if local.get("service") is not None and local["service"]["service_id"] == service_name
    ]
    if len(matches) != 1:
        raise ValueError("editor service identity is absent or ambiguous")
    return matches[0]


def _listener_gpu_members(
    rows: Sequence[Mapping[str, Any]],
    resource_members: Mapping[tuple[Path, str], Sequence[str]],
    resolve: Callable[[str], Path],
    document_at: Callable[[Path], Mapping[str, Any]],
) -> tuple[str, ...]:
    """Bind each selected editor or DINO listener to its effective resource source."""

    members: list[str] = []
    for row in rows:
        if row["serve"] not in {"editor-serve", "dino-serve"}:
            continue
        service_id = row["service_id"]
        profile = resolve(row["config"])
        if row["serve"] == "editor-serve":
            try:
                key, _ = _editor_listener(document_at(profile), row["service_name"])
            except (AttributeError, KeyError, TypeError, ValueError) as error:
                raise FlowProfileError(f"GPU listener {service_id}: {error}") from error
            path = f"editor.local_services.{key}.resources"
        else:
            path = "dino.resources"
        matches = resource_members.get((profile, path), ())
        if len(matches) != 1 or matches[0] in members:
            raise FlowProfileError(
                f"GPU listener {service_id} needs a unique roster resource source"
            )
        members.append(matches[0])
    return tuple(members)


def _admit_flow_roster(
    root: Path,
    spec: FlowProfileSpec,
    flow_id: str,
    arm_id: str | None,
    rows: Sequence[Mapping[str, Any]],
    *,
    staged_runtime: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Admit the flow's GPU members against the card (PERF-002) and report the admitted figures.

    Each byte figure is read from its configured source. A roster over the card or a member
    contradicting its configured resources or host handoff raises ``FlowProfileError``.
    """

    from .vast_gpu_roster import GpuRosterError, admit_roster

    root = root.resolve()
    paths: dict[str, Path] = {}
    documents: dict[Path, Mapping[str, Any]] = {}

    def resolve(path: str) -> Path:
        if path not in paths:
            paths[path] = _resolve_roster_profile(root, path)
        return paths[path]

    def document_at(path: Path) -> Mapping[str, Any]:
        if path not in documents:
            documents[path] = _read_yaml(root, path.relative_to(root).as_posix())
        return documents[path]

    flow = spec.flows[flow_id]
    runtime_output = _runtime_output(spec, flow, arm_id)
    runtime = resolve(runtime_output)
    if staged_runtime is not None:
        documents[runtime] = staged_runtime

    sources: dict[str, tuple[Path, str]] = {}
    resource_members: dict[tuple[Path, str], list[str]] = {}
    for member_id, member in spec.gpu_roster.members.items():
        if member.source_doc is not None:
            output = _profile_output(spec, member.source_doc, runtime_output)
        else:
            assert member.source_file is not None
            output = member.source_file
        source = (resolve(output), member.path)
        sources[member_id] = source
        if member.form == "resources":
            resource_members.setdefault(source, []).append(member_id)

    listeners = _listener_gpu_members(rows, resource_members, resolve, document_at)
    member_ids = tuple(dict.fromkeys((*flow.gpu_members, *listeners)))
    if len({sources[member_id] for member_id in member_ids}) != len(member_ids):
        raise FlowProfileError(f"flow {flow_id} lists the same GPU resource source more than once")
    values: dict[str, object] = {}
    for member_id in member_ids:
        profile, path = sources[member_id]
        try:
            values[member_id] = lookup(document_at(profile), path)
        except FlowProfileError as error:
            raise FlowProfileError(f"GPU member {member_id}: {error}") from error
    try:
        return admit_roster(root, spec.gpu_roster, flow_id, member_ids, values)
    except GpuRosterError as error:
        raise FlowProfileError(str(error)) from error


def check_gpu_roster(
    ctx: RenderContext,
    flow_id: str,
    flow_document: Mapping[str, Any],
    *,
    arm: ArmSpec | None = None,
) -> dict[str, Any]:
    """Admit a flow's pending runtime against its actual launch dependencies."""

    spec = ctx.spec
    _require_unique_output_owners(ctx.root, spec)
    arm_id = arm.arm_id if arm is not None else None
    rows = flow_service_table(spec, flow_id, arm_id)
    return _admit_flow_roster(ctx.root, spec, flow_id, arm_id, rows, staged_runtime=flow_document)


# ---------------------------------------------------------------------------------------
# Rendering
# ---------------------------------------------------------------------------------------


@dataclass(slots=True)
class RenderContext:
    root: Path
    spec: FlowProfileSpec
    base_config: str
    run_dir: str
    built: dict[str, dict[str, Any]]
    # Off unless the caller passes --fold-check (the local checker passed its gate).
    fold_check: bool = False


def _plan_output_root(root: Path, plan: str) -> str:
    try:
        raw = _read_json_file(root / plan)
        output_root = raw["output_root"]
    except (OSError, UnicodeError, ValueError, KeyError, TypeError) as error:
        raise FlowProfileError(f"plan {plan} is unreadable or has no output_root") from error
    return relative_path(output_root, "plan output_root", prefixes=("runs",))


def cases_digest(cases: object) -> str:
    """SHA-256 of the canonical JSON of a plan's case list (pins the cases, not the settings)."""

    canonical = json.dumps(cases, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def derive_plan_variant(registered: Path, variant: PlanVariant) -> dict[str, Any] | None:
    """The registered plan with the variant's run settings, or ``None`` when its cases changed."""

    try:
        raw = _read_json_file(registered)
        cases = raw["cases"]
        registered_set = raw["registered_set"]
    except (OSError, UnicodeError, ValueError, KeyError, TypeError) as error:
        raise FlowProfileError(f"plan {registered.name} is unreadable or has no cases") from error
    if not isinstance(cases, list) or cases_digest(cases) != variant.cases_sha256:
        return None
    derived = copy.deepcopy(raw)
    derived["output_root"] = variant.output_root
    derived["inter_job_cooldown_seconds"] = variant.inter_job_cooldown_seconds
    derived["registered_set"] = (
        f"{registered_set} | {variant.label}: same cases (sha256 {variant.cases_sha256}), "
        f"output_root {variant.output_root}, inter-job cooldown "
        f"{variant.inter_job_cooldown_seconds:g} s"
        + ("" if variant.case_n is None else f", n {variant.case_n}")
    )
    if variant.case_n is not None:
        for case in derived["cases"]:
            if not isinstance(case, dict) or "n" not in case:
                raise FlowProfileError("a case of the registered plan has no n to set")
            case["n"] = variant.case_n
    return derived  # type: ignore[no-any-return]


def _build_flow_runtime(
    ctx: RenderContext, flow: FlowSpec, arm: ArmSpec | None = None
) -> dict[str, Any]:
    return build_document(
        ctx.root,
        ctx.spec.documents[flow.config_doc],
        base_config=ctx.base_config,
        extra_overlays=(
            *((arm.overlay,) if arm else ()),
            *((FOLD_CHECK_OVERLAY,) if ctx.fold_check else ()),
        ),
    )


def _project_store_reader(raw: Mapping[str, Any]) -> Any:
    """Compile the same reader leaves as the runtime loader, without requiring run evidence."""
    from .config import ImageReaderSettings, StoreTransferReaderSettings
    from .model_text_reader import ModelTextReader
    from .reader_judges import ReaderIdentity
    from .vlm_backends import VlmBackendDefinition, VlmRoleBackendsSettings, compile_role_leaves
    from .vlm_provider_ids import PROVIDER_LOCAL

    try:
        consumer = compile_role_leaves(raw)
        _refuse_hosted_cloud(lookup(consumer, "policy.allow_cloud"))
        planner = consumer.get("requirement_planner")
        if planner is None:
            return None
        fields = planner["language_fields"]
        reader = ImageReaderSettings.model_validate(fields["model_text_reader"])
        if reader.mode == "off":
            return None
        bindings = VlmRoleBackendsSettings.model_validate(consumer["vlm_role_backends"])
        backend = VlmBackendDefinition.model_validate(
            consumer["vlm_backends"][bindings.model_text_reader]
        )
        if backend.provider != reader.provider_id:
            raise ValueError("the consumer reader provider conflicts with its named VLM backend")
        if fields["mode"] != "required" or reader.provider_id != PROVIDER_LOCAL:
            raise ValueError("knowledge store policy requires an active local consumer reader")
        store_reader = StoreTransferReaderSettings.from_consumer(
            reader, max_envelope_bytes=planner["max_response_bytes"]
        )
        return ModelTextReader(
            reader,
            ReaderIdentity(backend.provider, backend.model_id),
            None,
            store_reader.max_envelope_bytes,
        ).store_policy(allow_cloud=False)
    except (KeyError, TypeError, ValueError) as error:
        raise FlowProfileError(f"consumer store reader binding refused: {error}") from error


def _bind_knowledge_reader(
    document: dict[str, Any], consumers: Sequence[Mapping[str, Any]]
) -> None:
    """Bind a generated knowledge document to each of its actual selected consumers."""
    from .config import StoreTransferReaderSettings

    try:
        index = document["knowledge"]["index"]
        store_reader = StoreTransferReaderSettings.model_validate(index["transfer_reader"])
        model_id = index.get("verification_reader_model_id")
        for consumer in consumers:
            policy = _project_store_reader(consumer)
            if policy is None and store_reader.mode == "off":
                continue
            _refuse_hosted_cloud(lookup(document, "policy.allow_cloud"))
            if (
                policy is None
                or policy.model_dump(include=set(StoreTransferReaderSettings.model_fields))
                != store_reader.model_dump()
            ):
                raise ValueError("knowledge store policy differs from its local consumer")
            if model_id is not None and model_id != policy.reader_model_id:
                raise ValueError("the selected consumers require different store reader identities")
            model_id = policy.reader_model_id
        if store_reader.mode == "judge":
            if model_id is None:
                raise ValueError("no selected consumer declares a store reader")
            index["verification_reader_model_id"] = model_id
    except (KeyError, TypeError, ValueError) as error:
        raise FlowProfileError(f"knowledge store reader binding refused: {error}") from error


def _require_hosted_flow_cloud_policy(root: Path, path: str, label: str) -> None:
    policy = _read_yaml(root, path).get("policy")
    if not isinstance(policy, dict) or policy.get("allow_cloud") is not False:
        raise FlowProfileError(
            f"{label}: a hosted Vast flow requires policy.allow_cloud=false; "
            "provider credentials belong to the local orchestrator"
        )


def _load_hosted_knowledge_listener(
    root: Path, path: str, label: str
) -> tuple[Any, dict[str, Any]]:
    """Load the selected listener's reader policy and address from the same configuration."""
    from .config import load_service_settings
    from .requirement_runtime import configured_store_transfer_policy

    try:
        resolve_in_root(root, path)
    except VastHostError as error:
        raise FlowProfileError(f"{label}: hosted profile path is invalid") from error
    _require_hosted_flow_cloud_policy(root, path, label)
    try:
        resolved = load_service_settings(path, root, "knowledge")
        _refuse_hosted_cloud(resolved.settings.policy.allow_cloud)
        knowledge = resolved.settings.knowledge
        if knowledge is None or not knowledge.enabled:
            raise ValueError("the selected knowledge service is disabled")
        return configured_store_transfer_policy(resolved, index=True), knowledge.api.model_dump()
    except ValueError as error:
        raise FlowProfileError(f"{label}: hosted configuration refused: {error}") from error


def _require_matching_knowledge_reader(actual: Any, expected: Any, path: str) -> None:
    if actual != expected:
        raise FlowProfileError(f"{path}: knowledge store reader policy differs from its consumer")


def _active_knowledge_endpoints(
    consumer: Mapping[str, Any],
) -> dict[str, tuple[str, str, int]]:
    from .config import _outbound_listener, validate_knowledge_client_url

    correction = consumer.get("correction") or {}
    generation = consumer.get("generation_pipeline") or {}
    references = correction.get("references") or {}
    retrieval = (generation.get("retrieval") or {}) if generation.get("enabled") is True else {}
    endpoints: dict[str, tuple[str, str, int]] = {}
    for label, route in (
        ("correction.references.knowledge", references),
        ("generation_pipeline.retrieval.knowledge", retrieval),
    ):
        if route.get("mode") != "auto":
            continue
        try:
            client = route["knowledge"]
            url = validate_knowledge_client_url(
                client["base_url"], allow_remote_endpoint=client["allow_remote_endpoint"] is True
            )
            if url != client["base_url"]:
                raise ValueError("knowledge client base_url must be in canonical form")
            endpoints[label] = _outbound_listener(url)
        except (KeyError, TypeError, ValueError) as error:
            raise FlowProfileError(f"{label}: invalid knowledge client endpoint") from error
    return endpoints


def _knowledge_endpoint_matches(
    endpoint: tuple[str, str, int], port: int, api: Mapping[str, Any]
) -> bool:
    scheme, host, client_port = endpoint
    if client_port != port or scheme != ("https" if api["tls"]["mode"] == "service" else "http"):
        return False
    listener = ipaddress.ip_address(api["bind_host"])
    try:
        destination = ipaddress.ip_address(host)
    except ValueError:
        # A DNS name cannot prove it reaches the configured literal bind.
        return False
    return listener == destination or (
        listener.is_unspecified
        and destination.is_loopback
        and destination.version == listener.version
    )


def _routed_knowledge_paths(
    endpoints: Mapping[str, tuple[str, str, int]],
    listeners: Mapping[str, tuple[int, Mapping[str, Any]]],
) -> set[str]:
    """Choose the actual listener for each active client. Select-only use keeps its listeners."""
    if not endpoints or not listeners:
        return set(listeners)
    selected = set()
    for label, endpoint in endpoints.items():
        matches = [
            path
            for path, (port, api) in listeners.items()
            if _knowledge_endpoint_matches(endpoint, port, api)
        ]
        if len(matches) != 1:
            raise FlowProfileError(
                f"{label}.base_url must target exactly one selected knowledge listener"
            )
        selected.add(matches[0])
    return selected


def _knowledge_listener_apis(
    ctx: RenderContext,
    flow: FlowSpec,
    consumer: Mapping[str, Any],
    drafts: Mapping[str, dict[str, Any]],
    arm_id: str | None = None,
) -> tuple[dict[str, tuple[int, Mapping[str, Any]]], dict[str, Any]]:
    """Take the address and any existing policy from the same selected profile."""
    from .config import KnowledgeApiSettings

    runtime_path = _runtime_output(ctx.spec, flow, arm_id)
    listeners: dict[str, tuple[int, Mapping[str, Any]]] = {}
    existing: dict[str, Any] = {}
    for row in flow_service_table(ctx.spec, flow.flow_id, arm_id):
        if row["serve"] != "knowledge-serve":
            continue
        path, port = row["config"], row["port"]
        try:
            profile: Mapping[str, Any] | None
            if path == runtime_path:
                profile = consumer
            elif path in drafts:
                profile = drafts[path]
            else:
                profile = None
            if profile is None:
                existing[path], api = _load_hosted_knowledge_listener(ctx.root, path, path)
            else:
                knowledge = profile["knowledge"]
                if knowledge["enabled"] is not True:
                    raise ValueError("the selected knowledge service is disabled")
                api = KnowledgeApiSettings.model_validate(knowledge["api"]).model_dump()
            if api["port"] != port or path in listeners:
                raise ValueError("the selected knowledge profile must bind its own listener port")
            listeners[path] = port, api
        except (KeyError, TypeError, ValueError, VastHostError) as error:
            raise FlowProfileError(
                f"{path}: invalid selected knowledge listener: {error}"
            ) from error
    return listeners, existing


def _selected_knowledge_profiles(
    spec: FlowProfileSpec, flow: FlowSpec, arm: ArmSpec | None = None
) -> dict[str, DocumentSpec | None]:
    """Map selected knowledge config paths to generated service documents, when owned by render."""
    arm_id = None if arm is None else arm.arm_id
    runtime_path = _runtime_output(spec, flow, arm_id)
    profiles: dict[str, DocumentSpec | None] = {}
    for row in flow_service_table(spec, flow.flow_id, arm_id):
        path = row["config"]
        if row["serve"] != "knowledge-serve" or path == runtime_path:
            continue
        document = spec.documents.get(spec.services[row["service_id"]].config)
        owned = document if document is not None and document.service_kind == "knowledge" else None
        profiles[path] = profiles.get(path) or owned
    return profiles


def render_services(
    ctx: RenderContext,
    names: Sequence[str],
    *,
    knowledge_consumers: Mapping[str, Sequence[Mapping[str, Any]]],
    knowledge_drafts: Mapping[str, dict[str, Any]],
) -> dict[str, str]:
    """Render the shared service documents (knowledge, DINO) once."""

    _require_unique_output_owners(ctx.root, ctx.spec)
    written: dict[str, str] = {}
    for name in names:
        doc = ctx.spec.documents[name]
        built = (
            knowledge_drafts[doc.output]
            if doc.service_kind == "knowledge"
            else build_document(ctx.root, doc, base_config=ctx.base_config)
        )
        if doc.service_kind == "knowledge":
            base = _read_yaml(ctx.root, ctx.base_config)
            try:
                endpoints = base["knowledge"]["embedding"]["endpoints"]
                target = built["knowledge"]["embedding"]["endpoints"]
                if len(endpoints) != 1 or len(target) != 1:
                    raise ValueError("a Vast embedding listener needs one endpoint")
                target[0]["url"] = endpoints[0]["url"]
            except (KeyError, IndexError, TypeError, ValueError) as error:
                raise FlowProfileError(
                    "knowledge embedding endpoint is missing or ambiguous"
                ) from error
            _bind_knowledge_reader(built, knowledge_consumers[name])
        _publish_shared_service(ctx.root, doc, built)
        ctx.built[name] = built
        written[name] = doc.output
    return written


def arm_output(tag: str, kind: str) -> str:
    """The generated file of an arm's runtime profile (``config``), client or preflight."""

    suffix = {"config": "", "client": "-client", "preflight": ""}[kind]
    directory = "configs/preflight" if kind == "preflight" else "configs/evaluation"
    return f"{directory}/{tag}{suffix}.local.yaml"


def _arm_plan_output(spec: FlowProfileSpec, arm: ArmSpec) -> str:
    return f"{spec.arm_plan_directory}/{arm.arm_id}.json"


def _owned_outputs(spec: FlowProfileSpec) -> Iterator[tuple[str, str]]:
    for doc in spec.documents.values():
        yield f"document {doc.doc_id}", doc.output
    for flow in spec.flows.values():
        if flow.plan_variant is not None:
            yield f"flow {flow.flow_id} variant plan", flow.plan_variant.output
    for arm in spec.arms.values():
        if arm.reuse_flow_run is not None:
            continue
        tag = f"vast-arm-{arm.arm_id}"
        yield f"arm {arm.arm_id} runtime", arm_output(tag, "config")
        yield f"arm {arm.arm_id} preflight", arm_output(tag, "preflight")
        if spec.flows[arm.flow].client_doc is not None:
            yield f"arm {arm.arm_id} client", arm_output(tag, "client")
        yield f"arm {arm.arm_id} plan", _arm_plan_output(spec, arm)


def _require_unique_output_owners(root: Path, spec: FlowProfileSpec) -> None:
    """Refuse collisions between writers before any output is opened or staged."""

    owners: dict[Path | tuple[int, int], str] = {}
    for owner, output in _owned_outputs(spec):
        try:
            path = resolve_in_root(root, output)
            try:
                stat = path.stat()
            except FileNotFoundError:
                stat = None
        except (OSError, RuntimeError, VastHostError) as error:
            raise FlowProfileError(f"output destination {output} is invalid") from error
        identities: list[Path | tuple[int, int]] = [path]
        if stat is not None and stat.st_ino:
            identities.append((stat.st_dev, stat.st_ino))
        for identity in identities:
            if identity in owners:
                raise FlowProfileError(
                    f"output destination {output} is shared by {owners[identity]} and {owner}"
                )
            owners[identity] = owner


def render_flow(
    ctx: RenderContext,
    flow_id: str,
    *,
    arm: ArmSpec | None = None,
    built_config: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Render one flow (or one arm of it); ``not_run`` when a same-rental report is missing."""

    spec = ctx.spec
    flow = spec.flows[flow_id]
    tag = f"vast-arm-{arm.arm_id}" if arm else None
    run_id = tag or flow.run_id
    plan_path = flow.plan
    arm_plan = derive_arm_plan(ctx.root, spec, arm) if arm else None
    config_doc = spec.documents[flow.config_doc]
    config_out = _runtime_output(spec, flow, arm.arm_id if arm is not None else None)
    result: dict[str, Any] = {"flow": flow_id, "run_id": run_id, "plan": plan_path}
    if arm:
        result["arm"] = arm.arm_id
    listeners = arm.evidence if arm and arm.evidence is not None else flow.evidence
    rows = [row for listener in listeners for row in spec.evidence[listener]]
    built = _build_flow_runtime(ctx, flow, arm) if built_config is None else built_config
    if ctx.fold_check:
        result["fold_check"] = "cross_check"
    # The listener selection, including an arm's overrides, determines whether HTTP proof is
    # required. An omitted evidence group cannot carry a historical route into a new rental.
    qwen_routes: list[tuple[str, bool, bool]] = []
    root = ctx.root.resolve()
    runtime_path = _resolve_roster_profile(root, config_out)
    try:
        for name in _selected_service_ids(flow, arm):
            service = spec.services[name]
            if service.serve != "editor-serve":
                continue
            profile = _resolve_roster_profile(
                root, _profile_output(spec, service.config, config_out)
            )
            if not profile.is_relative_to(root / "configs"):
                raise ValueError("editor listener profile is outside configs")
            in_flow = profile == runtime_path
            document = built if in_flow else _read_yaml(root, profile.relative_to(root).as_posix())
            route_id, _ = _editor_listener(document, service.service_name)
            local = lookup(document, f"editor.local_services.{route_id}")
            if local["backend"] == "qwen_image_2_1":
                references = local["reference_evaluation_enabled"]
                if not isinstance(references, bool):
                    raise ValueError("Qwen reference setting must be a boolean")
                qwen_routes.append((route_id, references, in_flow))
    except (AttributeError, KeyError, TypeError, ValueError) as error:
        raise FlowProfileError("selected editor listener is invalid") from error
    requires_http = any(references for _, references, _ in qwen_routes)
    if requires_http or any(row.row_id == "qwen-http" for row in rows):
        if len(qwen_routes) != 1:
            raise FlowProfileError("Qwen HTTP evidence requires one selected managed Qwen route")
        route_id, _, in_flow = qwen_routes[0]
        if not in_flow:
            raise FlowProfileError("Qwen HTTP evidence requires the rendered flow's editor profile")
        bind_qwen_http_output(built, rows, ctx.run_dir, route_id=route_id)
        for prefix in ("capability", "concurrency"):
            key = f"editor.local_services.{route_id}.service.{prefix}_evidence_path"
            selected = [row for row in rows if row.path_key == key]
            if len(selected) != 1 or selected[0].report is None:
                raise FlowProfileError(f"no unique same-rental report is declared for {key}")
    missing, unbound = bind_evidence(built, rows, ctx.root, ctx.run_dir)
    result["unbound_evidence"] = unbound
    # The stage table is checked on the built profile even when the flow cannot run yet.
    ctx.built[flow.config_doc] = built
    missing_plan = [] if (ctx.root / plan_path).is_file() else [plan_path]
    if (
        flow.plan_sha256
        and not missing_plan
        and sha256_file(ctx.root / plan_path) != flow.plan_sha256
    ):
        # A pinned plan is a registered set: other bytes are a different set, never run silently.
        result.update(status="not_run", reason="plan_digest_mismatch", plan_sha256=flow.plan_sha256)
        return result
    variant = flow.plan_variant if arm is None else None
    derived = None
    if variant is not None and not missing_plan:
        derived = derive_plan_variant(ctx.root / plan_path, variant)
        if derived is None:
            result.update(
                status="not_run",
                reason="plan_cases_digest_mismatch",
                cases_sha256=variant.cases_sha256,
            )
            return result
    if missing or missing_plan:
        result.update(status="not_run", reason="missing_input")
        if missing:
            result["missing_evidence"] = missing
        if missing_plan:
            result["missing_plan"] = plan_path
        return result
    # Refuse an over-card roster before publishing the flow's runtime, plans or preflight.
    result["gpu_roster"] = check_gpu_roster(ctx, flow_id, built, arm=arm)
    if arm_plan is not None:
        plan_path, arm_document = arm_plan
        write_derived_plan(ctx.root, plan_path, arm_document)
        result["plan"] = plan_path
    if variant is not None and derived is not None:
        target = ctx.root / variant.output
        write_derived_plan(ctx.root, variant.output, derived)
        result.update(
            plan=variant.output,
            registered_plan=plan_path,
            variant={
                "label": variant.label,
                "cases_sha256": variant.cases_sha256,
                "plan_sha256": sha256_file(target),
            },
        )
        plan_path = variant.output
    documents = {"config": config_out}
    write_document(ctx.root, config_doc, built, config_out)
    if flow.client_doc:
        client_doc = spec.documents[flow.client_doc]
        client_out = arm_output(tag, "client") if tag else client_doc.output
        client = build_document(ctx.root, client_doc, base_config=ctx.base_config)
        write_document(ctx.root, client_doc, client, client_out)
        ctx.built[flow.client_doc] = client
        documents["client"] = client_out
    preflight_doc = spec.documents[flow.preflight_doc]
    preflight_out = arm_output(tag, "preflight") if tag else preflight_doc.output
    output_dir = flow.output_path or f"{_plan_output_root(ctx.root, plan_path)}/{run_id}"
    if output_dir.startswith(RUN_OUTPUT_PREFIX):
        output_dir = relative_path(
            f"{ctx.run_dir}/{output_dir[len(RUN_OUTPUT_PREFIX) :]}",
            "rental output path",
            prefixes=("runs",),
        )
    preflight = build_document(
        ctx.root,
        preflight_doc,
        base_config=ctx.base_config,
        extra_sets={
            "runtime_profiles": json.dumps([config_out]),
            "outputs": json.dumps([output_dir]),
        },
    )
    write_document(ctx.root, preflight_doc, preflight, preflight_out)
    ctx.built[flow.preflight_doc] = preflight
    documents["preflight"] = preflight_out
    result.update(status="rendered", documents=documents, output_dir=output_dir)
    return result


def key_files(documents: Sequence[Mapping[str, Any]]) -> list[str]:
    """The ``.secrets/`` key files the rendered documents name (paths only, never read)."""

    found: set[str] = set()

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            for key, value in node.items():
                if key in _KEY_FILE_KEYS and isinstance(value, str):
                    normal = value[2:] if value.startswith("./") else value
                    if normal.startswith(".secrets/"):
                        found.add(normal)
                else:
                    walk(value)
        elif isinstance(node, list):
            for item in node:
                walk(item)

    for document in documents:
        walk(document)
    return sorted(found)


def render_all(
    root: Path,
    spec: FlowProfileSpec,
    *,
    base_config: str,
    run_dir: str,
    flows: Sequence[str] | None = None,
    fold_check: bool = False,
) -> dict[str, Any]:
    """Render the selected flows (default all) with their service documents."""

    selected = list(flows) if flows else list(spec.flows)
    _known(spec.flows, selected, "flow")
    relative_path(run_dir, "run dir", prefixes=("runs",))
    ctx = RenderContext(root, spec, base_config, run_dir, {}, fold_check)
    flow_configs = {flow_id: _build_flow_runtime(ctx, spec.flows[flow_id]) for flow_id in selected}
    profiles = {
        flow_id: _selected_knowledge_profiles(spec, spec.flows[flow_id]) for flow_id in selected
    }
    generated = {
        path: doc
        for selection in profiles.values()
        for path, doc in selection.items()
        if doc is not None
    }
    drafts = {
        path: build_document(root, doc, base_config=base_config) for path, doc in generated.items()
    }
    knowledge_consumers: dict[str, list[Mapping[str, Any]]] = {
        doc.doc_id: [] for doc in generated.values()
    }
    for flow_id, consumer in flow_configs.items():
        listeners, existing = _knowledge_listener_apis(ctx, spec.flows[flow_id], consumer, drafts)
        if not listeners:
            continue
        routed = _routed_knowledge_paths(_active_knowledge_endpoints(consumer), listeners)
        for path in profiles[flow_id]:
            if path not in routed:
                continue
            if path in generated:
                knowledge_consumers[generated[path].doc_id].append(consumer)
            else:
                _require_matching_knowledge_reader(
                    existing[path], _project_store_reader(consumer), path
                )
    service_docs = sorted(
        knowledge_consumers.keys()
        | {
            name
            for flow_id in selected
            for name in spec.flows[flow_id].service_docs
            if spec.documents[name].service_kind != "knowledge"
        }
    )
    report: dict[str, Any] = {
        "schema": "vast-flow-render/1",
        "services": render_services(
            ctx, service_docs, knowledge_consumers=knowledge_consumers, knowledge_drafts=drafts
        ),
        "flows": [
            render_flow(ctx, flow_id, built_config=flow_configs[flow_id]) for flow_id in selected
        ],
    }
    selected_documents = frozenset(service_docs).union(
        document
        for flow_id in selected
        for document in (
            spec.flows[flow_id].config_doc,
            spec.flows[flow_id].preflight_doc,
            spec.flows[flow_id].client_doc,
        )
        if document is not None
    )
    if selected_documents.difference(ctx.built) or any(
        flow["status"] != "rendered" for flow in report["flows"]
    ):
        report["stages_verified"] = False
        report["stages"] = [
            {
                "stage": row.stage,
                "state": "not_run",
                "reason": "selected flow inputs are incomplete",
            }
            for row in spec.stages
        ]
    else:
        report["stages"] = check_stages(spec, ctx.built, selected_documents=selected_documents)
        report["stages_verified"] = True
    report["references"] = check_references(root, spec)
    report["unmeasured_values"] = unmeasured_report(spec)
    return report


# ---------------------------------------------------------------------------------------
# Arms
# ---------------------------------------------------------------------------------------


def write_derived_plan(root: Path, path: str, document: Mapping[str, Any]) -> None:
    target = root / path
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("w", encoding="utf-8", newline="\n") as handle:
        json.dump(document, handle, indent=2, ensure_ascii=False)
        handle.write("\n")


def derive_arm_plan(root: Path, spec: FlowProfileSpec, arm: ArmSpec) -> tuple[str, dict[str, Any]]:
    """Build the arm's plan: the first ``arm.cases`` cases with the arm's own output root."""

    flow = spec.flows[arm.flow]
    try:
        raw = _read_json_file(root / flow.plan)
    except (OSError, UnicodeError, ValueError) as error:
        raise FlowProfileError(f"plan {flow.plan} is unreadable") from error
    cases = raw.get("cases") if isinstance(raw, dict) else None
    if not isinstance(cases, list) or len(cases) < arm.cases:
        raise FlowProfileError(f"plan {flow.plan} has fewer than {arm.cases} cases")
    raw["cases"] = cases[: arm.cases]
    raw["output_root"] = f"runs/r3-vast-arm-{arm.arm_id}"
    raw["registered_set"] = f"{raw['registered_set']} [arm {arm.arm_id}: first {arm.cases} cases]"
    return _arm_plan_output(spec, arm), raw


def runnable_arm(spec: FlowProfileSpec, arm_id: str) -> ArmSpec:
    """The arm, refused when it is a reused baseline (it has no run, profile or listener)."""

    _known(spec.arms, [arm_id], "arm")
    arm = spec.arms[arm_id]
    if arm.reuse_flow_run is not None:
        raise FlowProfileError(
            f"arm {arm_id} reuses the main run of flow {arm.reuse_flow_run}; it is not run"
        )
    return arm


def arm_case_ids(root: Path, spec: FlowProfileSpec, arm: ArmSpec) -> list[str]:
    """The case ids an arm runs: the first ``arm.cases`` cases of its flow's plan."""

    flow = spec.flows[arm.flow]
    try:
        raw = _read_json_file(root / flow.plan)
        cases = raw["cases"]
        ids = [case["case_id"] for case in cases]
    except (OSError, UnicodeError, ValueError, KeyError, TypeError) as error:
        raise FlowProfileError(f"plan {flow.plan} is unreadable or has no case ids") from error
    if len(ids) < arm.cases or not all(isinstance(item, str) for item in ids):
        raise FlowProfileError(f"plan {flow.plan} has fewer than {arm.cases} cases")
    return ids[: arm.cases]


def render_arm(
    root: Path,
    spec: FlowProfileSpec,
    arm_id: str,
    *,
    base_config: str,
    run_dir: str,
    fold_check: bool = False,
) -> dict[str, Any]:
    arm = runnable_arm(spec, arm_id)
    flow = spec.flows[arm.flow]
    ctx = RenderContext(root, spec, base_config, run_dir, {}, fold_check)
    built = _build_flow_runtime(ctx, flow, arm)
    # An arm reuses the flow's shared outputs. Check its planned reader before writing the arm.
    baseline = _selected_knowledge_profiles(spec, flow)
    profiles = _selected_knowledge_profiles(spec, flow, arm)
    drafts = {
        path: build_document(root, doc, base_config=base_config)
        for path, doc in profiles.items()
        if doc is not None and not (root / path).exists()
    }
    listeners, existing = _knowledge_listener_apis(ctx, flow, built, drafts, arm_id)
    routed = (
        _routed_knowledge_paths(_active_knowledge_endpoints(built), listeners)
        if listeners
        else set()
    )
    baseline_consumer = _build_flow_runtime(ctx, flow) if baseline.keys() & routed else None
    baseline_endpoints = (
        _active_knowledge_endpoints(baseline_consumer) if baseline_consumer is not None else {}
    )
    for path, doc in profiles.items():
        if path not in routed:
            if doc is not None and path in drafts and path not in baseline:
                render_services(
                    ctx, [doc.doc_id], knowledge_consumers={doc.doc_id: []}, knowledge_drafts=drafts
                )
            continue
        shares_target = (
            baseline_consumer is not None
            and path in baseline
            and (
                not baseline_endpoints
                or any(
                    _knowledge_endpoint_matches(endpoint, *listeners[path])
                    for endpoint in baseline_endpoints.values()
                )
            )
        )
        consumers = (
            (baseline_consumer, built)
            if baseline_consumer is not None and shares_target
            else (built,)
        )
        if path not in drafts:
            for consumer in consumers:
                _require_matching_knowledge_reader(
                    existing[path], _project_store_reader(consumer), path
                )
        elif shares_target:
            _bind_knowledge_reader(drafts[path], consumers)
        else:
            assert doc is not None
            render_services(
                ctx,
                [doc.doc_id],
                knowledge_consumers={doc.doc_id: [built]},
                knowledge_drafts=drafts,
            )
    # The shared service documents are the flow's own and are rendered by `render`; the arm
    # only changes the runtime profile (and so the listeners the arm names).
    result = render_flow(ctx, arm.flow, arm=arm, built_config=built)
    result["services"] = list(_selected_service_ids(flow, arm))
    return result


def check_reused_baseline(
    root: Path, spec: FlowProfileSpec, arm: ArmSpec, base_config: str
) -> None:
    """Refuse a reused baseline whose overlay changes the main flow's runtime profile.

    The reuse is sound only when the arm's profile is the flow's profile: the document built
    with the overlay must equal the document built without it.
    """

    flow = spec.flows[arm.flow]
    doc = spec.documents[flow.config_doc]
    main = build_document(root, doc, base_config=base_config)
    built = build_document(root, doc, base_config=base_config, extra_overlays=(arm.overlay,))
    if built != main:
        raise FlowProfileError(
            f"arm {arm.arm_id} changes the runtime profile of flow {arm.flow}: "
            "it cannot reuse the main run"
        )


def comparison_spec(
    root: Path, spec: FlowProfileSpec, group: str, *, base_config: str
) -> dict[str, Any]:
    """The ``method-comparison-spec/1`` of one arm group (one latency target per spec).

    A reused baseline reads the main run of its flow (``plan output_root/run_id``) for its first
    ``cases`` case ids, after the profile equality check.
    """

    arms = [arm for arm in spec.arms.values() if arm.group == group]
    if not arms:
        raise FlowProfileError(f"arm group {group} is not defined")
    flow = spec.flows[arms[0].flow]
    ordered = sorted(arms, key=lambda arm: (arm.role != "baseline", arm.arm_id))
    runs: list[dict[str, Any]] = []
    for arm in ordered:
        if arm.reuse_flow_run is None:
            runs.append(
                {
                    "run_directory": f"runs/r3-vast-arm-{arm.arm_id}/vast-arm-{arm.arm_id}",
                    "state": arm.state,
                    "labels": None,
                }
            )
            continue
        check_reused_baseline(root, spec, arm, base_config)
        main_flow = spec.flows[arm.reuse_flow_run]
        runs.append(
            {
                "run_directory": f"{_plan_output_root(root, main_flow.plan)}/{main_flow.run_id}",
                "state": arm.state,
                "labels": None,
                "case_ids": arm_case_ids(root, spec, arm),
            }
        )
    return {
        "schema": COMPARISON_SCHEMA,
        "latency_target_seconds": flow.latency_target_seconds,
        "target_percentile": spec.comparison["target_percentile"],
        "small_n_threshold": spec.comparison["small_n_threshold"],
        "runs": runs,
    }


# ---------------------------------------------------------------------------------------
# Listener table and key files for run_flow.sh
# ---------------------------------------------------------------------------------------


def flow_service_table(
    spec: FlowProfileSpec,
    flow_id: str,
    arm_id: str | None = None,
    *,
    embedding: tuple[int, str] | None = None,
) -> list[dict[str, Any]]:
    flow = spec.flows[flow_id]
    arm = runnable_arm(spec, arm_id) if arm_id else None
    names = _selected_service_ids(flow, arm)
    flow_config = _runtime_output(spec, flow, arm_id)
    rows = []
    for service_id in names:
        service = spec.services[service_id]
        config = _profile_output(spec, service.config, flow_config)
        port = service.port
        if service.serve == "embedding-serve" and embedding is not None:
            port, config = embedding
        rows.append(
            {
                "service_id": service_id,
                "port": port,
                "health_path": service.health_path,
                "serve": service.serve,
                "service_name": service.service_name,
                "config": config,
            }
        )
    if len({row["port"] for row in rows}) != len(rows):
        raise FlowProfileError("two selected services share a port")
    return rows


def validate_listener_bindings(root: Path, rows: Sequence[Mapping[str, Any]]) -> None:
    """Compare the actual listener configs with the readiness table before launch."""

    documents: dict[str, dict[str, Any]] = {}
    embedding_port = next((row["port"] for row in rows if row["serve"] == "embedding-serve"), None)
    for row in rows:
        config = row["config"]
        try:
            resolve_in_root(root, config)
            if config not in documents:
                documents[config] = _read_yaml(root, config)
            document = documents[config]
            match row["serve"]:
                case "editor-serve":
                    _, api = _editor_listener(document, row["service_name"])
                case "correction-serve":
                    api = document["correction"]["service"]
                case "embedding-serve" | "knowledge-serve" | "dino-serve":
                    section = row["serve"].removesuffix("-serve")
                    api = document[section]["api"]
                case _:
                    raise ValueError("unknown listener kind")
            if api["port"] != row["port"]:
                raise ValueError("the listener port differs from the readiness probe port")
            if row["serve"] == "knowledge-serve" and embedding_port is not None:
                endpoints = document["knowledge"]["embedding"]["endpoints"]
                if len(endpoints) != 1 or urlsplit(endpoints[0]["url"]).port != embedding_port:
                    raise ValueError(
                        "the knowledge client port differs from the embedding listener port"
                    )
        except (AttributeError, IndexError, KeyError, TypeError, ValueError) as error:
            raise FlowProfileError(
                f"invalid listener binding for {row['service_id']}: {error}"
            ) from error


def validate_hosted_flow_policy(
    root: Path,
    spec: FlowProfileSpec,
    flow_id: str,
    arm_id: str | None,
    rows: Sequence[Mapping[str, Any]],
) -> None:
    """Check the rented-host configuration before keys or listeners are created."""
    from .requirement_runtime import configured_store_transfer_policy

    _require_unique_output_owners(root, spec)
    flow = spec.flows[flow_id]
    runtime = spec.documents[flow.config_doc]
    path = _runtime_output(spec, flow, arm_id)
    documents = [(runtime, path)]
    documents.extend(
        (spec.documents[name], spec.documents[name].output)
        for name in flow.service_docs
        if spec.documents[name].service_kind != "knowledge"
    )
    consumer = None
    for doc, path in documents:
        try:
            resolve_in_root(root, path)
        except VastHostError as error:
            raise FlowProfileError(f"{doc.doc_id}: hosted profile path is invalid") from error
        # Decision 262: paid orchestration stays with the local credential authority.
        if doc.kind == "runtime":
            _require_hosted_flow_cloud_policy(root, path, doc.doc_id)
        try:
            resolved = _validate(root, doc, path)
            if doc.kind == "runtime":
                consumer = resolved
        except ValueError as error:
            raise FlowProfileError(
                f"{doc.doc_id}: hosted configuration refused: {error}"
            ) from error
    knowledge_rows = [row for row in rows if row["serve"] == "knowledge-serve"]
    if knowledge_rows:
        assert consumer is not None
        expected = configured_store_transfer_policy(consumer, index=False)
        knowledge_labels = {
            doc.output: name
            for name, doc in spec.documents.items()
            if doc.service_kind == "knowledge"
        }
        listeners = {}
        policies = {}
        for row in knowledge_rows:
            path = row["config"]
            actual, api = _load_hosted_knowledge_listener(
                root, path, knowledge_labels.get(path, row["service_id"])
            )
            port = row["port"]
            if port != api["port"] or path in listeners:
                raise FlowProfileError(
                    f"{path}: the selected knowledge profile must bind its own listener port"
                )
            listeners[path] = port, api
            policies[path] = actual
        endpoints = _active_knowledge_endpoints(consumer.settings.model_dump(mode="python"))
        routed = _routed_knowledge_paths(endpoints, listeners)
        for path, policy in policies.items():
            if path in routed:
                _require_matching_knowledge_reader(policy, expected, path)
    _admit_flow_roster(root, spec, flow_id, arm_id, rows)
    try:
        findings = foreign_credential_findings(
            root, os.environ, [Path(key).name for key in spec.generated_key_files]
        )
    except VastHostError as error:
        raise FlowProfileError("the rented host credential check could not run") from error
    if findings:
        raise FlowProfileError("the rented host credential check found a foreign credential")


def flow_key_files(
    root: Path, spec: FlowProfileSpec, flow_id: str, arm_id: str | None = None
) -> list[str]:
    """The service key files the rendered documents name, limited to the ones the spec lets the
    kit generate on the host (a cloud-provider key is never generated); render the documents
    first."""

    flow = spec.flows[flow_id]
    if arm_id:
        runnable_arm(spec, arm_id)
    paths = [
        arm_output(f"vast-arm-{arm_id}", "config")
        if arm_id
        else spec.documents[flow.config_doc].output
    ]
    paths.extend(
        spec.documents[name].output
        for name in flow.service_docs
        if spec.documents[name].service_kind != "knowledge"
    )
    if flow.client_doc:
        paths.append(
            arm_output(f"vast-arm-{arm_id}", "client")
            if arm_id
            else spec.documents[flow.client_doc].output
        )
    paths.extend(row["config"] for row in flow_service_table(spec, flow_id, arm_id))
    referenced = key_files([_read_yaml(root, path) for path in dict.fromkeys(paths)])
    return [name for name in referenced if name in spec.generated_key_files]


# ---------------------------------------------------------------------------------------
# Transfer
# ---------------------------------------------------------------------------------------


def _transfer_files(root: Path, entry: TransferEntry) -> list[Path]:
    target = root / entry.path
    if target.is_symlink():
        raise FlowProfileError(f"transfer path {entry.path} is a link")
    if entry.kind == "file":
        if not target.is_file():
            raise FlowProfileError(f"transfer file {entry.path} is missing")
        return [target]
    if not target.is_dir():
        raise FlowProfileError(f"transfer directory {entry.path} is missing")
    found = sorted(target.rglob("*"))
    if any(path.is_symlink() for path in found):
        raise FlowProfileError(f"transfer directory {entry.path} contains a link")
    return [path for path in found if path.is_file()]


def build_transfer(root: Path, spec: FlowProfileSpec, output_dir: str) -> dict[str, Any]:
    """Pack the listed local data into one archive plus a manifest of size and sha256 per file."""

    relative_path(output_dir, "transfer output", prefixes=("runs",))
    directory = root / output_dir
    directory.mkdir(parents=True, exist_ok=True)
    archive_path = directory / TRANSFER_ARCHIVE
    manifest: list[dict[str, Any]] = []
    skipped: list[str] = []
    with tarfile.open(archive_path, "w") as archive:
        for entry in spec.transfer:
            if not entry.required and not (root / entry.path).exists():
                skipped.append(entry.path)
                continue
            for path in _transfer_files(root, entry):
                relative = path.relative_to(root).as_posix()
                info = archive.gettarinfo(str(path), arcname=relative)
                info.uid = info.gid = 0
                info.uname = info.gname = ""
                info.mtime = 0
                with path.open("rb") as handle:
                    archive.addfile(info, handle)
                manifest.append(
                    {"path": relative, "size": path.stat().st_size, "sha256": sha256_file(path)}
                )
    document = {
        "schema": TRANSFER_SCHEMA,
        "archive_sha256": sha256_file(archive_path),
        "archive_bytes": archive_path.stat().st_size,
        "skipped_optional": skipped,
        "files": manifest,
    }
    (directory / TRANSFER_MANIFEST).write_text(
        json.dumps(document, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    return document


def place_transfer(root: Path, spec: FlowProfileSpec, input_dir: str) -> dict[str, Any]:
    """Verify the archive against its manifest and the spec, then extract it.

    Members land under ``data/`` or under the ``runs/`` plans the spec lists.
    """

    relative_path(input_dir, "transfer input", prefixes=("runs",))
    directory = root / input_dir
    try:
        manifest = _read_json_file(directory / TRANSFER_MANIFEST)
    except (OSError, UnicodeError, ValueError) as error:
        raise FlowProfileError("the transfer manifest is unreadable") from error
    if not isinstance(manifest, dict) or manifest.get("schema") != TRANSFER_SCHEMA:
        raise FlowProfileError("the transfer manifest has the wrong schema")
    archive_path = directory / TRANSFER_ARCHIVE
    if not archive_path.is_file() or sha256_file(archive_path) != manifest.get("archive_sha256"):
        raise FlowProfileError("the transfer archive does not match its manifest")
    try:
        listed = {row["path"]: row for row in manifest["files"]}
        sizes_ok = all(
            isinstance(row["size"], int) and isinstance(row["sha256"], str)
            for row in listed.values()
        )
    except (KeyError, TypeError) as error:
        raise FlowProfileError("the transfer manifest lists malformed files") from error
    if not sizes_ok:
        raise FlowProfileError("the transfer manifest lists malformed files")
    roots = tuple(entry.path for entry in spec.transfer)
    placed = 0
    with tarfile.open(archive_path, "r") as archive:
        members = archive.getmembers()
        if len(members) != len(listed) or {member.name for member in members} != set(listed):
            raise FlowProfileError("the transfer archive members differ from the manifest")
        for member in members:
            name = relative_path(member.name, "transfer member", prefixes=TRANSFER_PREFIXES)
            if not member.isreg() or not any(name == r or name.startswith(r + "/") for r in roots):
                raise FlowProfileError(f"transfer member {name} is not a listed regular file")
            handle = archive.extractfile(member)
            if handle is None:
                raise FlowProfileError(f"transfer member {name} is unreadable")
            data = handle.read()
            row = listed[name]
            if len(data) != row["size"] or hashlib.sha256(data).hexdigest() != row["sha256"]:
                raise FlowProfileError(f"transfer member {name} does not match its manifest")
            target = root / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
            placed += 1
    return {"placed": placed, "archive_sha256": manifest["archive_sha256"]}


# ---------------------------------------------------------------------------------------
# VLM member of a host file
# ---------------------------------------------------------------------------------------


def member_header(member: VlmMember) -> str:
    return (
        "# Generated by `python -m image_correction.vast_flow_profile vlm-member --member "
        f"{member.member_id}` (R3 batch F; decisions 399, 455).\n"
        "# The Vast VLM identity (configs/vast/l40s-host.json) as a standalone member of\n"
        f"# {member.host_file}: GPU lease on that host file, VRAM and RAM budget from\n"
        "# configs/vast/flow-profiles.json. Regenerate it, never edit it.\n"
    )


def render_vlm_member(root: Path, spec: FlowProfileSpec, member_id: str) -> str:
    """The standalone VLM service profile of a host file: Vast identity, host-lease resources."""

    from .vast_host import load_host_profile, render_vast_profile

    if member_id not in spec.vlm_members:
        raise FlowProfileError(f"vlm member {member_id} is not defined")
    member = spec.vlm_members[member_id]
    host = load_host_profile(root / member.host_profile)
    rendered = _loads(
        render_vast_profile((root / "configs/dev.yaml").read_text(encoding="utf-8"), host)
    )
    built = _read_yaml(root, "configs/services/vlm-b3-single-gpu.example.yaml")
    built["verification"] = copy.deepcopy(rendered["verification"])
    vision = copy.deepcopy(rendered["vision"])
    vision["service"] = built["vision"]["service"]
    vision["resources"] = copy.deepcopy(built["vision"]["resources"])
    vision["resources"].update(
        gpu_vram_budget_bytes={0: member.vram_budget_bytes},
        ram_budget_bytes=member.ram_budget_bytes,
        share=member.share,
    )
    vision["service"]["request_timeout_seconds"] = member.gateway_request_timeout_seconds
    built["scaling"]["drain_deadline_seconds"] = member.drain_deadline_seconds
    vision["gpu_lease"] = {
        **built["vision"]["gpu_lease"],
        "host_service_set": f"./{member.host_file}",
        "lease_timeout_seconds": member.lease_timeout_seconds,
    }
    built["vision"] = vision
    built["vlm"]["providers"] = copy.deepcopy(rendered["vlm"]["providers"])
    import yaml

    dumped: str = yaml.safe_dump(built, sort_keys=False, width=120, allow_unicode=True)
    return member_header(member) + _comment_scaling(dumped, member)


def _comment_scaling(dumped: str, member: VlmMember) -> str:
    """Put the scaling comments of ``configs/services/vlm.example.yaml`` back into a dump.

    ``yaml.safe_dump`` drops comments, and the committed profiles state the drain floor they
    cite (decision 418 values and S2) beside the keys.
    """

    comments = {
        "drain_deadline_seconds": (
            "S2: >= vision.service.request_timeout_seconds "
            f"({member.gateway_request_timeout_seconds:g}), the longest served request timeout.",
        ),
        "workload_class": (
            "S6 (decision 418): a user choice. latency_gated needs min_replicas >= 1; batch may "
            "use 0 with an idle period >= 1.",
            "min_replicas counts running service processes, never resident model weights "
            "(weights still load on demand and unload when idle).",
        ),
        "idle_period_seconds": ("Unmeasured; no effect while min_replicas == max_replicas.",),
    }
    lines = dumped.splitlines(keepends=True)
    start = lines.index("scaling:\n")
    out = lines[: start + 1]
    for line in lines[start + 1 :]:
        key = line.strip().split(":", 1)[0]
        if line.startswith("  ") and not line.startswith("   ") and key in comments:
            out.extend(f"  # {text}\n" for text in comments.pop(key))
        out.append(line)
    if comments:
        raise FlowProfileError(f"the scaling block lacks {sorted(comments)}")
    return "".join(out)


# ---------------------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------------------


def _emit(data: object) -> None:
    sys.stdout.write(json.dumps(data, indent=2, ensure_ascii=False) + "\n")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="vast_flow_profile", description=__doc__)
    parser.add_argument("--project-root", default=".")
    parser.add_argument("--spec", default=DEFAULT_SPEC)
    sub = parser.add_subparsers(dest="command", required=True)

    def rendered(name: str) -> argparse.ArgumentParser:
        command = sub.add_parser(name)
        command.add_argument("--base-config", required=True)
        command.add_argument("--run-dir", required=True, help="runs/vast/<id> of this rental")
        command.add_argument(
            "--fold-check",
            action="store_true",
            help="switch requirement_planner.edit_fold_check to cross_check in the flow runtime "
            "profiles; off by default, needs --fold-check-record, the results.json of a "
            "passing probe 4 run on the local checker (docs/note/R3-vast-round-plan.md "
            "section 10a)",
        )
        command.add_argument(
            "--fold-check-record",
            default=None,
            help="project-relative runs/... results.json of fold_risks_probe.py --route local; "
            "its gate must read PASS for probe 4 (required with --fold-check)",
        )
        return command

    render = rendered("render")
    render.add_argument("--flow", action="append", default=None)
    arm = rendered("render-arm")
    arm.add_argument("--arm", required=True)
    for name in ("services", "keys"):
        listing = sub.add_parser(name)
        listing.add_argument("--flow", required=True)
        listing.add_argument("--arm", default=None)
        if name == "services":
            listing.add_argument("--host-profile")
            listing.add_argument("--embedding-config")
            listing.add_argument("--validate-bindings", action="store_true")
    compare = sub.add_parser("comparison-spec")
    compare.add_argument("--group", required=True)
    compare.add_argument("--output", required=True)
    compare.add_argument("--base-config", required=True)
    compare_all = sub.add_parser("comparison-specs")
    compare_all.add_argument("--output-dir", required=True)
    compare_all.add_argument("--base-config", required=True)
    sub.add_parser("stages")
    sub.add_parser("arms")
    pack = sub.add_parser("transfer-list")
    pack.add_argument("--output-dir", required=True)
    place = sub.add_parser("place-transfer")
    place.add_argument("--input-dir", required=True)
    member = sub.add_parser("vlm-member")
    member.add_argument("--member", required=True)
    member.add_argument("--check", action="store_true", help="compare with the committed file")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    root = Path(args.project_root).resolve()
    try:
        return _run(args, root, load_spec(root, args.spec))
    except FlowProfileError as error:
        sys.stderr.write(f"vast_flow_profile: {error}\n")
        return 2


def _run(args: argparse.Namespace, root: Path, spec: FlowProfileSpec) -> int:
    command = args.command
    if command in {"render", "render-arm"}:
        if args.fold_check:
            require_passing_fold_gate(root, args.fold_check_record)
        elif args.fold_check_record is not None:
            raise FlowProfileError("--fold-check-record only goes with --fold-check")
    if command == "render":
        report = render_all(
            root,
            spec,
            base_config=args.base_config,
            run_dir=args.run_dir,
            flows=args.flow,
            fold_check=args.fold_check,
        )
        _emit(report)
        return 0 if report["stages_verified"] else 2
    elif command == "render-arm":
        report = render_arm(
            root,
            spec,
            args.arm,
            base_config=args.base_config,
            run_dir=args.run_dir,
            fold_check=args.fold_check,
        )
        _emit(report)
        return 0 if report["status"] == "rendered" else 2
    elif command == "services":
        if (args.host_profile is None) != (args.embedding_config is None):
            raise FlowProfileError(
                "--host-profile and --embedding-config must be supplied together"
            )
        embedding = None
        if args.host_profile is not None:
            try:
                host = load_host_profile(resolve_in_root(root, args.host_profile))
                config = relative_path(
                    args.embedding_config, "embedding service config", prefixes=("configs",)
                )
                resolve_in_root(root, config)
            except VastHostError as error:
                raise FlowProfileError(str(error)) from error
            embedding = host.embedding_port, config
        rows = flow_service_table(spec, args.flow, args.arm, embedding=embedding)
        if args.validate_bindings:
            validate_hosted_flow_policy(root, spec, args.flow, args.arm, rows)
            validate_listener_bindings(root, rows)
        for row in rows:
            fields = [
                row["service_id"],
                str(row["port"]),
                row["health_path"],
                row["serve"],
                row["service_name"] or "-",
                row["config"],
            ]
            sys.stdout.write("\t".join(fields) + "\n")
    elif command == "keys":
        for path in flow_key_files(root, spec, args.flow, args.arm):
            sys.stdout.write(path + "\n")
    elif command == "comparison-spec":
        output = relative_path(args.output, "output", prefixes=("runs", ".tmp"))
        target = root / output
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(
            json.dumps(
                comparison_spec(root, spec, args.group, base_config=args.base_config), indent=2
            )
            + "\n",
            encoding="utf-8",
            newline="\n",
        )
        sys.stdout.write(f"wrote {output}\n")
    elif command == "comparison-specs":
        directory = relative_path(args.output_dir, "output-dir", prefixes=("runs", ".tmp"))
        for group in dict.fromkeys(arm.group for arm in spec.arms.values()):
            target = root / directory / f"{group}.json"
            try:
                document = comparison_spec(root, spec, group, base_config=args.base_config)
            except FlowProfileError as error:
                # A reused baseline needs the main flow's bound plan; without it the group's
                # compare step stays not_run on this missing spec file, the others are written.
                sys.stdout.write(f"not written {directory}/{group}.json: {error}\n")
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8", newline="\n")
            sys.stdout.write(f"wrote {directory}/{group}.json\n")
    elif command == "stages":
        _emit([{"stage": r.stage, "state": r.state, "reason": r.reason} for r in spec.stages])
    elif command == "arms":
        for arm in spec.arms.values():
            reuse = arm.reuse_flow_run or "-"
            sys.stdout.write(f"{arm.arm_id}\t{arm.group}\t{arm.flow}\t{arm.cases}\t{reuse}\n")
    elif command == "transfer-list":
        _emit(build_transfer(root, spec, args.output_dir))
    elif command == "place-transfer":
        _emit(place_transfer(root, spec, args.input_dir))
    else:
        text = render_vlm_member(root, spec, args.member)
        output = spec.vlm_members[args.member].output
        if args.check:
            if (root / output).read_text(encoding="utf-8") != text:
                raise FlowProfileError(f"{output} differs from its render")
            sys.stdout.write(f"{output} matches\n")
        else:
            (root / output).write_text(text, encoding="utf-8", newline="\n")
            sys.stdout.write(f"wrote {output}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
