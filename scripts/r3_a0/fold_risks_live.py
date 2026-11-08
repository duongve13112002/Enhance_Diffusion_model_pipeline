"""T-FOLD-RISKS live arms (decision 562; R-261, R-236, R-259): planner + fold order check.

Runs the pre-registered set ``FOLD-RISKS-SET-1`` (``tests/fixtures/fold_risks_set_1.json``, its
sha256 is checked before any model call) as edit jobs through the production planner service of
a profile whose ``requirement_planner.edit_fold_check.mode`` is ``cross_check``. The planner is
text-only (the profile must not attach the source image: the set has no images). One planner
attempt (normal, repair) and the checker call are each recorded as one entry in call order, with
role, attempt, prompt text and hashes, raw reply, parsed result and latency (``calls`` of a
case), so the flag-only fold (the baseline) and the checked fold are both computed offline from
the SAME accepted reply. Every path argument is read against ``--project-root``, never the
working directory, and must stay inside it.

Routes: ``local`` (``allow_cloud`` False, no paid call possible) and ``claude`` (primary planner
profile, ``allow_cloud`` True): the call ledger is read before every case and the run stops
before a case that could exceed ``--max-calls`` (a validated command-line value, no source
ceiling, and never above the profile's own planner window). The ledger is the file named by the
loaded profile's ``claude.ledger.path``, never a second argument. The fixture's sha256 must be in
the committed list ``tests/fixtures/fold_risks_preregistered.json`` and is written to the run
record and the ledger window before the first call. Output: ``results.json`` and
``preregistration.json``. ``results.json`` holds the full system and user text and the raw reply
of every call, an exception to the spans-only rule of the planner observation records: the prompts
are our own pre-registered fixtures, the file lives under the git-ignored ``runs/`` and carries
no credential. It also holds the gate numbers G1, G3, G4 of the task file. Nothing here decides
adoption.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import math
import statistics
import sys
import time
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, NamedTuple

sys.path.insert(0, str(Path(__file__).resolve().parent))

from common import GpuSampler, resolve_in_root, sha256_file

if TYPE_CHECKING:
    from image_correction.prompts import PromptEnvelope

SET_ID = "FOLD-RISKS-SET-1"
Span = tuple[int, int]


class ScriptPaths(NamedTuple):
    """Every path argument, read against ``--project-root`` and contained in it."""

    root: Path
    profile: Path
    set_file: Path
    out: Path


def resolve_paths(args: argparse.Namespace) -> ScriptPaths:
    """Resolve each path argument against the project root, never the working directory.

    The call ledger is not an argument: it is the file the loaded profile's provider books into
    (``claude_ledger_path``), so the cap and the booking cannot name two different files.
    """

    try:
        root = args.project_root.resolve(strict=True)
        return ScriptPaths(
            root,
            resolve_in_root(root, args.profile),
            resolve_in_root(root, args.set_file),
            resolve_in_root(root, args.out),
        )
    except (OSError, ValueError) as error:
        raise SystemExit(f"path argument refused: {error}") from error


PREREGISTRATION_LIST = (
    Path(__file__).resolve().parents[2] / "tests" / "fixtures" / "fold_risks_preregistered.json"
)


def load_preregistration() -> list[dict[str, Any]]:
    """The committed list of pre-registered fixtures (set id, sha256, kind and optional gate)."""

    return list(json.loads(PREREGISTRATION_LIST.read_text(encoding="utf-8"))["fixtures"])


def require_preregistered(sha256: str, set_id: str) -> dict[str, Any]:
    """The list entry of a fixture, refused unless this exact sha256 is committed for ``set_id``.

    Runs before any call: a fixture edited or invented after the fact has no committed entry.
    """

    for entry in load_preregistration():
        if entry["sha256"] == sha256:
            if entry["set_id"] != set_id:
                raise SystemExit("the fixture's set id differs from its pre-registered entry")
            return entry
    raise SystemExit("the fixture is not in the committed pre-registration list")


def record_preregistration(
    entry: dict[str, Any], *, out: Path, ledger_path: Path | None, route: str
) -> dict[str, Any]:
    """Write the fixture sha256 into the run record and the ledger window, before the first call.

    ``out/preregistration.json`` is the run record's first file; ``<ledger>.preregistration.jsonl``
    is appended once per run, so a window lists every fixture that spent its calls (route local
    has no ledger and writes the run record only). Both carry a wall-clock stamp.
    """

    record = {
        "set_id": entry["set_id"],
        "sha256": entry["sha256"],
        "route": route,
        "recorded_utc": datetime.now(UTC).isoformat(timespec="seconds"),
    }
    out.mkdir(parents=True, exist_ok=True)
    line = json.dumps(record, sort_keys=True, ensure_ascii=False)
    (out / "preregistration.json").write_text(line + "\n", encoding="utf-8", newline="\n")
    if ledger_path is not None:
        sidecar = ledger_path.with_name(ledger_path.name + ".preregistration.jsonl")
        sidecar.parent.mkdir(parents=True, exist_ok=True)  # a fresh window has no directory yet
        with sidecar.open("a", encoding="utf-8", newline="\n") as handle:
            handle.write(line + "\n")
    return record


def load_set(path: Path, expected_sha256: str) -> list[dict[str, Any]]:
    """The set rows, refused unless the file is the pinned, pre-registered one."""

    if sha256_file(path) != expected_sha256:
        raise SystemExit("the prompt set differs from the pre-registered file (sha256 mismatch)")
    loaded = json.loads(path.read_text(encoding="utf-8"))
    if loaded.get("set_id") != SET_ID:
        raise SystemExit(f"not the {SET_ID} file")
    require_preregistered(expected_sha256, SET_ID)
    return list(loaded["prompts"])


def claude_ledger_path(resolved: Any) -> Path | None:
    """The ledger file the profile's Claude provider books into (``claude.ledger.path``)."""

    from image_correction.claude_capabilities import resolve_claude_storage

    claude = resolved.settings.claude
    if claude is None:
        return None
    return resolve_claude_storage(resolved.project_paths, claude)["claude_call_ledger"]


def planner_call_ceiling(ledger: Any) -> int | None:
    """The lowest planner-role call limit of the profile's ledger window (``None``: no limit)."""

    limits = [
        value
        for value in (ledger.max_successful_calls, ledger.role_limits.planner)
        if value is not None
    ]
    return min(limits) if limits else None


def require_cap_within_window(max_calls: int, ledger: Any) -> None:
    """``--max-calls`` repeats a number the profile's window already holds: it may not exceed it."""

    ceiling = planner_call_ceiling(ledger)
    if ceiling is not None and max_calls > ceiling:
        raise SystemExit(
            f"--max-calls {max_calls} exceeds the profile's planner window of {ceiling} calls"
        )


def verb_span(row: dict[str, Any]) -> Span | None:
    verb = row.get("verb")
    if not verb:
        return None
    start = row["prompt"].find(verb)
    return None if start < 0 else (start, start + len(verb))


def overlaps(left: Span, right: Span) -> bool:
    return left[0] < right[1] and right[0] < left[1]


def text_sha256(system_text: str, user_text: str) -> str:
    """Hash of the exact prompt text pair a provider was sent (system, NUL, user)."""

    return hashlib.sha256(f"{system_text}\x00{user_text}".encode()).hexdigest()


def parse_planner_reply(content: str) -> dict[str, Any]:
    """Whether a planner reply is a valid payload; the error types when it is not."""

    from pydantic import ValidationError

    from image_correction.requirement_ledger import RequirementPlannerPayload

    try:
        RequirementPlannerPayload.model_validate_json(content)
    except ValidationError as error:
        return {"payload_valid": False, "errors": [item["type"] for item in error.errors()]}
    return {"payload_valid": True, "errors": []}


def parse_check_reply(content: str, candidates: Any, *, max_response_bytes: int) -> dict[str, Any]:
    """The strict parse of a checker reply: one role and the taken entities per candidate."""

    from image_correction.fold_order_check import OrderCheckReplyError, parse_order_verdicts

    try:
        verdicts = parse_order_verdicts(content, candidates, max_response_bytes=max_response_bytes)
    except OrderCheckReplyError as error:
        return {"reply_valid": False, "error": str(error)[:300], "verdicts": []}
    return {
        "reply_valid": True,
        "error": None,
        "verdicts": [
            {
                "span": [item.start, item.end],
                "excerpt": item.excerpt,
                "role": verdicts[(item.start, item.end)].role
                if (item.start, item.end) in verdicts
                else None,
                "taken": [list(span) for span in verdicts[(item.start, item.end)].taken]
                if (item.start, item.end) in verdicts
                else [],
            }
            for item in candidates
        ],
    }


class Recorder:
    """Wraps the primary planner provider: forwards every call and appends one entry per call.

    The entries are kept in call order (a later call never overwrites an earlier one) and carry
    role (``planner`` or ``fold_check``), attempt, the exact prompt text with its hashes, the raw
    reply with its hash, the parsed result, the latency and the error, if any. An entry is added
    before the call is made, so a failed or cancelled call still leaves its place and prompt.
    """

    def __init__(self, inner: Any, *, max_response_bytes: int, max_calls: int | None) -> None:
        self._inner = inner
        self._max_response_bytes = max_response_bytes
        self._max_calls = max_calls
        self.entries: list[dict[str, Any]] = []

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)

    def for_request(self, request_id: str) -> list[dict[str, Any]]:
        return [entry for entry in self.entries if entry["request_id"] == request_id]

    async def complete(self, **kwargs: Any) -> Any:
        return await self._record(
            "planner",
            kwargs["invocation"].request_id,
            kwargs["attempt"].value,
            kwargs["prompt"],
            self._inner.complete,
            kwargs,
        )

    async def check_order(self, **kwargs: Any) -> Any:
        return await self._record(
            "fold_check",
            kwargs["request_id"],
            str(kwargs["attempt"]),
            kwargs["prompt"],
            self._inner.check_order,
            kwargs,
        )

    async def _record(
        self, role: str, request_id: str, attempt: str, prompt: Any, method: Any, kwargs: Any
    ) -> Any:
        # Admission and reservation contain no await: concurrent tasks cannot overspend the cap.
        if self._max_calls is not None and len(self.entries) >= self._max_calls:
            raise RuntimeError("configured live-arm call budget exhausted")
        entry: dict[str, Any] = {
            "seq": len(self.entries) + 1,
            "request_id": request_id,
            "role": role,
            "attempt": attempt,
            "prompt_revision": prompt.prompt_revision,
            "prompt_sha256": prompt.sha256,
            "text_sha256": text_sha256(prompt.system_text, prompt.user_text),
            "system_text": prompt.system_text,
            "user_text": prompt.user_text,
            "reply": None,
            "reply_sha256": None,
            "parsed": None,
            "latency_ms": None,
            "error": None,
        }
        if role == "fold_check":
            entry["candidates"] = [[c.start, c.end, c.excerpt] for c in prompt.candidates]
        self.entries.append(entry)
        begin = time.perf_counter()
        try:
            completion = await method(**kwargs)
        except BaseException as error:  # recorded, then raised again unchanged
            entry["latency_ms"] = round((time.perf_counter() - begin) * 1000)
            entry["error"] = f"{type(error).__name__}: {error}"[:300]
            raise
        entry["latency_ms"] = round((time.perf_counter() - begin) * 1000)
        entry["reply"] = completion.content
        entry["reply_sha256"] = hashlib.sha256(completion.content.encode()).hexdigest()
        entry["parsed"] = (
            parse_planner_reply(completion.content)
            if role == "planner"
            else parse_check_reply(
                completion.content, prompt.candidates, max_response_bytes=self._max_response_bytes
            )
        )
        return completion


def accepted_replies(calls: list[dict[str, Any]]) -> tuple[str | None, str | None]:
    """The replies the offline folds read: last payload-valid planner reply, last checker reply.

    The service accepts the latest planner attempt that validates, so that is the reply whose
    candidates the checker was shown; no valid planner reply means no analysis.
    """

    planner = [
        call["reply"]
        for call in calls
        if call["role"] == "planner" and (call["parsed"] or {}).get("payload_valid")
    ]
    checker = [call["reply"] for call in calls if call["role"] == "fold_check" and call["reply"]]
    return (planner[-1] if planner else None, checker[-1] if checker else None)


def percentile(values: list[int], fraction: float) -> int | None:
    """Nearest-rank percentile of ``values`` (None when empty)."""

    if not values:
        return None
    ordered = sorted(values)
    return ordered[max(0, math.ceil(fraction * len(ordered)) - 1)]


def checker_ms_per_job(row: dict[str, Any]) -> int | None:
    """Checker time one job added: the summed latency of its ``fold_check`` calls."""

    times = [c["latency_ms"] for c in row.get("calls", ()) if c["role"] == "fold_check"]
    return None if not times or None in times else sum(times)


def offline_check_attempts(verdicts: Any) -> tuple[Any, ...]:
    """The attempt evidence a ledger needs to name the checker reply an offline fold relied on.

    The offline fold re-runs the production binding on a recorded reply; a ledger refuses a fold
    whose checker digest no attempt completed, so the recorded reply is entered as one completed
    check of a labelled offline attempt (no provider is called, nothing is invented: the digest is
    the recorded reply's own).
    """

    from image_correction.requirement_ledger import (
        OrderCheckEvidence,
        PlannerAttemptEvidence,
        PlannerAttemptKind,
        PlannerAttemptOutcome,
    )

    if verdicts is None or verdicts.response_sha256 is None:
        return ()
    return (
        PlannerAttemptEvidence(
            provider_id="fold-risks-offline",
            model_id="recorded-reply",
            attempt=PlannerAttemptKind.NORMAL,
            outcome=PlannerAttemptOutcome.SUCCEEDED,
            response_sha256=verdicts.response_sha256,
            order_check=OrderCheckEvidence(
                outcome="completed",
                candidates=max(1, len(verdicts.verdicts)),
                confirmed=sum(item.role == "order" for item in verdicts.verdicts.values()),
                response_sha256=verdicts.response_sha256,
                elapsed_ms=0,
            ),
        ),
    )


def analyse_case(
    row: dict[str, Any],
    envelope: PromptEnvelope,
    planner_reply: str | None,
    check_reply: str | None,
    *,
    max_atomic_excerpt_units: int,
    min_blocking_uncovered_run_units: int,
    max_uncovered_unit_fraction: float,
    max_response_bytes: int,
) -> dict[str, Any]:
    """Flag-only and checked folds of one recorded planner reply (pure; no model call)."""

    from pydantic import ValidationError

    from image_correction.fold_order_check import OrderCheckReplyError, parse_order_verdicts
    from image_correction.fold_order_types import OrderCheckVerdicts
    from image_correction.requirement_ledger import (
        CoverageVerdict,
        ExtractionMethod,
        RequirementPlannerPayload,
        ledger_from_planner_payload,
        planner_order_candidates,
    )

    result: dict[str, Any] = {"candidates": [], "planner_reply_parsed": False}
    if planner_reply is None:
        return result
    try:
        payload = RequirementPlannerPayload.model_validate_json(planner_reply)
    except ValidationError:
        return result
    result["planner_reply_parsed"] = True
    candidates = planner_order_candidates(
        envelope, payload, max_atomic_excerpt_units=max_atomic_excerpt_units
    )
    verdicts = None
    if check_reply is not None:
        try:
            verdicts = OrderCheckVerdicts(
                verdicts=parse_order_verdicts(
                    check_reply, candidates, max_response_bytes=max_response_bytes
                ),
                response_sha256=hashlib.sha256(check_reply.encode()).hexdigest(),
            )
        except OrderCheckReplyError:
            verdicts = OrderCheckVerdicts(verdicts={}, response_sha256=None)
    arguments: dict[str, Any] = {
        "original": envelope,
        "enhanced": None,
        "payload": payload,
        "extraction_method": ExtractionMethod.LOCAL,
        "provider_id": "fold-risks-offline",
        "max_atomic_excerpt_units": max_atomic_excerpt_units,
        "min_blocking_uncovered_run_units": min_blocking_uncovered_run_units,
        "max_uncovered_unit_fraction": max_uncovered_unit_fraction,
        "edit_instruction": True,
    }
    flag_only = ledger_from_planner_payload(**arguments, attempts=(), order_verdicts=None)
    checked = ledger_from_planner_payload(
        **arguments, attempts=offline_check_attempts(verdicts), order_verdicts=verdicts
    )
    verb = verb_span(row)

    def dropped(ledger: Any) -> list[Span]:
        return [(f.start, f.end) for f in ledger.folded_fragments if f.reason == "edit_verb_event"]

    roles = {} if verdicts is None else verdicts.verdicts
    result["candidates"] = [
        {
            "excerpt": item.excerpt,
            "span": [item.start, item.end],
            "on_labelled_verb": verb is not None and overlaps((item.start, item.end), verb),
            "role": roles[(item.start, item.end)].role if (item.start, item.end) in roles else None,
        }
        for item in candidates
    ]
    flag_dropped, checked_dropped = dropped(flag_only), dropped(checked)
    result["flag_only_dropped"] = flag_dropped
    result["checked_dropped"] = checked_dropped
    result["verb_dropped_flag_only"] = verb is not None and any(
        overlaps(span, verb) for span in flag_dropped
    )
    result["verb_dropped_checked"] = verb is not None and any(
        overlaps(span, verb) for span in checked_dropped
    )
    result["fragments_flag_only"] = [f.reason for f in flag_only.folded_fragments]
    result["fragments_checked"] = [f.reason for f in checked.folded_fragments]
    # Enum members are compared with the enum, never with a typed string (a wrong literal made
    # every case read as untrusted in the first Haiku record).
    result["coverage_flag_only"] = flag_only.coverage_verdict.value
    result["coverage_checked"] = checked.coverage_verdict.value
    result["trusted_flag_only"] = flag_only.coverage_verdict is CoverageVerdict.TRUSTED
    result["trusted_checked"] = checked.coverage_verdict is CoverageVerdict.TRUSTED
    return result


def summarise(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Gate numbers G1, G3, G4 (and the flag recall/precision) of the task file, per stratum."""

    analysed = [row for row in rows if row.get("analysis", {}).get("planner_reply_parsed")]
    by = {s: [r for r in analysed if r["stratum"] == s] for s in ("T", "D", "M", "C")}

    def count(stratum: str, key: str) -> int:
        return sum(bool(r["analysis"].get(key)) for r in by[stratum])

    t_flag, t_checked = count("T", "verb_dropped_flag_only"), count("T", "verb_dropped_checked")
    called = [row for row in rows if row.get("calls")]
    # Schema failure: every planner attempt of the case failed payload validation.
    schema_failed = [
        row["id"]
        for row in called
        if not any(
            (c["parsed"] or {}).get("payload_valid") for c in row["calls"] if c["role"] == "planner"
        )
    ]
    checker_calls = [c for row in called for c in row["calls"] if c["role"] == "fold_check"]
    checker_times = [t for t in map(checker_ms_per_job, called) if t is not None]
    return {
        "cases": len(rows),
        "cases_with_planner_call": len(called),
        "planner_schema_failure_cases": schema_failed,
        "planner_schema_failure_rate": None
        if not called
        else round(len(schema_failed) / len(called), 3),
        "cases_reaching_checker": sum(
            any(c["role"] == "fold_check" for c in row["calls"]) for row in called
        ),
        "checker_calls": len(checker_calls),
        "checker_replies_parsed": sum(
            bool((c["parsed"] or {}).get("reply_valid")) for c in checker_calls
        ),
        "checker_ms_median": None if not checker_times else round(statistics.median(checker_times)),
        "checker_ms_p95": percentile(checker_times, 0.95),
        "planner_reply_parsed": len(analysed),
        "G1_lookalike_dropped_flag_only": count("D", "verb_dropped_flag_only"),
        "G1_lookalike_dropped_checked": count("D", "verb_dropped_checked"),
        "G1_lookalike_cases": len(by["D"]),
        "G1_upper_bound_95pct_if_zero": None if not by["D"] else round(3 / len(by["D"]), 3),
        "G3_true_command_fold_flag_only": t_flag,
        "G3_true_command_fold_checked": t_checked,
        "G3_ratio_checked_to_flag_only": None if t_flag == 0 else round(t_checked / t_flag, 3),
        "G3_true_command_cases": len(by["T"]),
        "G4_trusted_flag_only_C_D_M": sum(
            bool(r["analysis"].get("trusted_flag_only")) for s in "CDM" for r in by[s]
        ),
        "G4_trusted_checked_C_D_M": sum(
            bool(r["analysis"].get("trusted_checked")) for s in "CDM" for r in by[s]
        ),
        "G4_cases_C_D_M": sum(len(by[s]) for s in "CDM"),
        "flag_recall_T": count_flagged(by["T"]),
        "flag_on_lookalike_D": count_flagged(by["D"]),
        "M_manual_review_needed": [r["id"] for r in by["M"] if r["analysis"]["fragments_checked"]],
        "checker_roles": dict(
            Counter(c["role"] for r in analysed for c in r["analysis"]["candidates"] if c["role"])
        ),
    }


def count_flagged(rows: list[dict[str, Any]]) -> int:
    return sum(any(c["on_labelled_verb"] for c in r["analysis"]["candidates"]) for r in rows)


def ledger_counts(ledger: Path | None, settings: Any) -> dict[str, int]:
    from image_correction.claude_call_ledger import read_ledger_state_counts

    if settings is None or ledger is None:
        return {}
    counts = read_ledger_state_counts(ledger, settings)
    return {f"{role}/{state}": total for (role, state), total in counts.items()}


async def run(args: argparse.Namespace) -> int:
    paths = resolve_paths(args)
    root, out = paths.root, paths.out

    import image_correction
    from image_correction.config import load_runtime_settings
    from image_correction.production_prompt_formats import build_verified_prompt_envelope
    from image_correction.prompts import PromptRole
    from image_correction.requirement_planner import RequirementPlanningInvocation
    from image_correction.requirement_runtime import requirement_audit_runtime_from_settings
    from image_correction.vlm_arm import vlm_arm_from_settings

    rows = load_set(paths.set_file, args.set_sha256)
    if args.cases:
        wanted = set(args.cases)
        unknown = wanted - {row["id"] for row in rows}
        if unknown:
            raise SystemExit(f"unknown case ids: {sorted(unknown)}")
        rows = [row for row in rows if row["id"] in wanted]
    resolved = load_runtime_settings(paths.profile, root)
    settings = resolved.settings
    planner_settings = settings.requirement_planner
    if planner_settings is None or not planner_settings.enabled:
        raise SystemExit("the profile has no enabled requirement planner")
    if planner_settings.edit_fold_check.mode != "cross_check":
        raise SystemExit("the live arm needs edit_fold_check.mode cross_check in the profile")
    if planner_settings.include_source_image:
        raise SystemExit("the set has no images: the profile must not attach the source image")
    claude = settings.claude
    ledger_settings = None if claude is None else claude.ledger
    # The cap counts the file the provider books into, taken from the profile, never typed.
    ledger_path = claude_ledger_path(resolved)
    claude_primary = bool(claude and claude.enabled and claude.roles.planner_primary.enabled)
    primary = planner_settings.chain[0]
    configured_route = "local" if primary.member == "local_vlm" else primary.provider_id
    if args.route != configured_route:
        raise SystemExit("--route must match the validated primary planner provider")
    if configured_route not in {"local", "claude"}:
        raise SystemExit(f"the live-arm ledger adapter does not support {configured_route}")
    if args.route == "local":
        if claude_primary:
            raise SystemExit("route local needs a profile whose primary planner is the local VLM")
        allow_cloud = False
    else:
        if not claude_primary or not settings.policy.allow_cloud:
            raise SystemExit("route claude needs claude.roles.planner_primary and allow_cloud")
        if claude.roles.planner_primary.repair_attempts != 0:
            raise SystemExit("route claude must make one planner call per case (repair_attempts 0)")
        require_cap_within_window(args.max_calls, claude.ledger)
        allow_cloud = True
    if args.concurrency > planner_settings.max_concurrent_requests:
        raise SystemExit("--concurrency exceeds requirement_planner.max_concurrent_requests")

    runtime = requirement_audit_runtime_from_settings(resolved)
    stamp = out.name
    # The fixture is on record (run record and ledger window) before the first call.
    preregistration = record_preregistration(
        require_preregistered(args.set_sha256, SET_ID),
        out=out,
        ledger_path=ledger_path if args.route == "claude" else None,
        route=args.route,
    )
    report: dict[str, Any] = {
        "label": "fold-risks live arm, not a qualification",
        "arm": args.arm,
        "route": args.route,
        "set_id": SET_ID,
        "set_sha256": args.set_sha256,
        "preregistration": preregistration,
        "claude_ledger": None if ledger_path is None else str(ledger_path),
        "image_correction": str(Path(image_correction.__file__).resolve()),
        "profile": str(paths.profile),
        "profile_sha256": sha256_file(paths.profile),
        "vlm_arm": vlm_arm_from_settings(settings).as_record(),
        "allow_cloud": allow_cloud,
        "concurrency": args.concurrency,
        "edit_fold_check": planner_settings.edit_fold_check.model_dump(mode="json"),
        "model": claude.model_id if args.route == "claude" else settings.vision.model_alias,
        "ledger_counts_before": ledger_counts(ledger_path, ledger_settings),
    }
    gate = asyncio.Semaphore(args.concurrency)
    calls_used = 0
    stop_reason: str | None = None
    # Measurement script: wrap the primary provider to record its calls, never replace logic.
    shared = Recorder(
        runtime.planner._primary,
        max_response_bytes=planner_settings.max_response_bytes,
        max_calls=args.max_calls if allow_cloud else None,
    )
    runtime.planner._primary = shared

    async def one(row: dict[str, Any]) -> None:
        nonlocal calls_used, stop_reason
        async with gate:
            if stop_reason is not None:
                row["status"], row["reason"] = "not_run", stop_reason
                return
            if allow_cloud and len(shared.entries) + 2 > args.max_calls:
                stop_reason = "claude call cap reached (one planner and one checker call per case)"
                row["status"], row["reason"] = "not_run", stop_reason
                return
            request_id = f"fr-{row['id'].lower()}-{stamp}"
            envelope = build_verified_prompt_envelope(
                request_id=request_id,
                role=PromptRole.ORIGINAL,
                raw_content=row["prompt"],
                evidence=None,
            )
            invocation = RequirementPlanningInvocation(
                request_id=request_id,
                escalation_job_id=request_id,
                allow_cloud=allow_cloud,
                original_prompt=envelope,
                enhanced_prompt=None,
                edit_instruction=True,
                source_image=None,
            )
            begin = time.perf_counter()
            try:
                result = await runtime.planner.plan(invocation)
                row["status"] = "planned"
                row["service_fragments"] = [f.reason for f in result.ledger.folded_fragments]
                row["service_attempts"] = [
                    {
                        "outcome": item.outcome.value,
                        "order_check": None
                        if item.order_check is None
                        else item.order_check.model_dump(mode="json"),
                    }
                    for item in result.ledger.planner_attempts
                ]
            except Exception as error:  # recorded per case; never retried
                row["status"] = "error"
                row["error"] = f"{type(error).__name__}: {error}"[:600]
            row["seconds"] = round(time.perf_counter() - begin, 3)
            # Entries are selected by request id, so interleaved cases never mix their calls.
            row["calls"] = shared.for_request(request_id)
            planner_reply, check_reply = accepted_replies(row["calls"])
            row["analysis"] = analyse_case(
                row,
                envelope,
                planner_reply,
                check_reply,
                max_atomic_excerpt_units=planner_settings.max_atomic_excerpt_units,
                min_blocking_uncovered_run_units=planner_settings.min_blocking_uncovered_run_units,
                max_uncovered_unit_fraction=planner_settings.max_uncovered_unit_fraction,
                max_response_bytes=planner_settings.max_response_bytes,
            )
            row["claude_calls"] = (
                len(row["calls"])
                if allow_cloud
                else max(
                    0,
                    sum(ledger_counts(ledger_path, ledger_settings).values())
                    - sum(report["ledger_counts_before"].values()),
                )
            )
            calls_used += row["claude_calls"]
            if args.route == "claude" and not (ledger_path is not None and ledger_path.exists()):
                # A missing file reads as zero calls: stop instead of running uncounted.
                stop_reason = "the profile's call ledger file is absent after a case"
            if args.route == "local" and row["claude_calls"]:
                stop_reason = "a cloud call was recorded on the local route"
            print(
                row["id"],
                row["status"],
                row["seconds"],
                [(call["role"], call["attempt"], call["latency_ms"]) for call in row["calls"]],
                flush=True,
            )

    sampler = GpuSampler(args.gpu_sample_seconds)
    report["gpu_before"] = sampler.sample_once()
    started = time.perf_counter()
    try:
        with sampler:
            if args.concurrency == 1:
                for row in rows:
                    await one(row)
            else:
                await asyncio.gather(*(one(row) for row in rows))
    finally:
        await runtime.aclose()
        report["wall_seconds"] = round(time.perf_counter() - started, 3)
        report["gpu"] = sampler.summary()
        report["gpu_after_close"] = sampler.sample_once()
        report["ledger_counts_after"] = ledger_counts(ledger_path, ledger_settings)
        report["claude_calls_total"] = sum(report["ledger_counts_after"].values()) - sum(
            report["ledger_counts_before"].values()
        )
        report["stopped"] = stop_reason
        report["summary"] = summarise(rows)
        report["cases"] = rows
        out.mkdir(parents=True, exist_ok=True)
        (out / "results.json").write_text(
            json.dumps(report, indent=1, ensure_ascii=False), encoding="utf-8", newline="\n"
        )
    print(json.dumps(report["summary"], ensure_ascii=False))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", type=Path, required=True)
    parser.add_argument("--project-root", type=Path, required=True)
    parser.add_argument("--set-file", type=Path, required=True)
    parser.add_argument("--set-sha256", required=True)
    parser.add_argument("--arm", required=True, help="label recorded in the report, e.g. Q-A")
    parser.add_argument("--route", required=True, help="must match the profile's primary provider")
    parser.add_argument("--cases", nargs="+", help="case ids (required for route claude)")
    parser.add_argument("--max-calls", type=int, default=0, help="route claude: paid-call cap")
    parser.add_argument("--concurrency", type=int, required=True)
    parser.add_argument("--gpu-sample-seconds", type=float, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    if args.concurrency < 1 or args.gpu_sample_seconds <= 0:
        parser.error("--concurrency and --gpu-sample-seconds must be positive")
    if args.route == "claude":
        if not args.cases:
            parser.error("route claude needs --cases")
        if args.max_calls < 1:
            parser.error("route claude needs a positive --max-calls")
        if 2 * len(args.cases) > args.max_calls:
            parser.error("--max-calls must cover one planner and one checker call per case")
    elif args.route == "local" and args.max_calls:
        parser.error("route local makes no paid call; omit --max-calls")
    return asyncio.run(run(args))


if __name__ == "__main__":
    raise SystemExit(main())
