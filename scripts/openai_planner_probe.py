"""Prepare or submit the lead's single registered OpenAI planner comparison."""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

from image_correction.config import (
    MAX_CONFIG_BYTES,
    ResolvedRuntimeSettings,
    RuntimeSettings,
    load_profile_yaml,
)
from image_correction.generation_planning import generation_prompt_envelope
from image_correction.openai_planner_schema import schema_measurements
from image_correction.openai_requirement_provider import (
    OpenAIRequirementPlannerProvider,
    PlannerCodec,
    planner_stage_request,
)
from image_correction.openai_vlm_ledger import LedgerError, require_openai_spend_root
from image_correction.openai_vlm_provider import OpenAIVlmProvider, bound_attempt_body
from image_correction.openai_vlm_settings import PLANNER_STAGE, CallAdmission
from image_correction.paths import ProjectPaths
from image_correction.prompt_segments import bind_profile_declared_kind_keys
from image_correction.prompts import PromptRole
from image_correction.requirement_ledger import PlannerAttemptKind
from image_correction.requirement_planner import (
    PlannerProviderCompletion,
    RequirementPlannerService,
    RequirementPlanningInvocation,
    render_requirement_planner_prompt,
)
from image_correction.vast_flow_profile import merge_overlay
from image_correction.vlm_providers import JobIdentity, StageBinding

# Test-only comparison case and wire identity, fixed by GO1.
PROBE_PROMPT = "A canvas. Avoid: the lid not closed"
PROBE_JOB = "oaiplan-1227-probe"


def _json(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()


def _settings(paths: ProjectPaths, profiles: list[str]) -> RuntimeSettings:
    merged: dict[str, Any] = {}
    for name in profiles:
        path = paths.resolve(name, approved_directories={"configs"}, require_exists=True)
        with path.open("rb") as stream:
            data = stream.read(MAX_CONFIG_BYTES + 1)
        if len(data) > MAX_CONFIG_BYTES:
            raise ValueError("probe profile exceeds the configuration byte cap")
        profile = load_profile_yaml(data.decode())
        if not isinstance(profile, dict):
            raise ValueError("probe profile must be a mapping")
        merge_overlay(merged, profile)
    return RuntimeSettings.model_validate(merged)


class _SingleSendPlanner(OpenAIRequirementPlannerProvider):
    def __init__(self, resolved: ResolvedRuntimeSettings, capture: Callable[[str], None]) -> None:
        super().__init__(resolved)
        self.capture = capture
        self.called = False

    async def complete(self, **kwargs: Any) -> PlannerProviderCompletion:
        if self.called:
            raise RuntimeError("the probe may dispatch only one planner call")
        self.called = True
        return await super().complete(**kwargs, send_once=True, capture_text=self.capture)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--dry-run", action="store_true")
    mode.add_argument("--send-once", action="store_true")
    parser.add_argument("--config", required=True)
    parser.add_argument("--overlay", action="append", default=[])
    parser.add_argument("--decision")
    parser.add_argument("--output")
    args = parser.parse_args()
    paths = ProjectPaths(Path(__file__).resolve().parents[1])
    if args.send_once:
        try:
            require_openai_spend_root(paths)
        except LedgerError as error:
            parser.error(str(error))
    settings = _settings(paths, [args.config, *args.overlay])
    block = settings.openai_vlm
    planner = settings.requirement_planner
    if block is None or planner is None or block.wire_api != "responses":
        parser.error("the approved comparison requires an OpenAI planner using Responses")
    if settings.correction is None:
        parser.error("the comparison needs the profile's declared prompt keys")
    bind_profile_declared_kind_keys(settings.correction)
    if args.send_once and (args.decision != block.window.authorizing_decision or not args.output):
        parser.error("--send-once requires the approved window decision and an output below .tmp/")

    invocation = RequirementPlanningInvocation(
        request_id=PROBE_JOB,
        escalation_job_id=PROBE_JOB,
        original_prompt=generation_prompt_envelope(PROBE_JOB, PromptRole.ORIGINAL, PROBE_PROMPT),
        source_image=None,
        allow_cloud=True,
        edit_instruction=False,
    )
    codec = PlannerCodec(settings)
    if not codec.inventories:
        parser.error("the approved comparison needs predicate negation inventories")
    prompt = render_requirement_planner_prompt(
        invocation,
        attempt=PlannerAttemptKind.NORMAL,
        previous_content=None,
        include_source_image=planner.include_source_image,
        language_fields=codec.fields,
        count_noun=codec.fields,
        relation=codec.fields,
        scoped_generation=codec.scope,
        predicate_generation=codec.inventories,
        wire_revision=planner.wire_revision,
    )
    original = invocation.original_prompt.sha256
    admission = CallAdmission(mode="generate", role=PLANNER_STAGE, original_sha256=original)
    jobs, _, variant = block.resolve_grant(paths)
    grant = jobs.get((admission.mode, original))
    if grant is None or not grant.permits(admission):
        parser.error("the exact approved comparison prompt must be registered for planning")
    identity = JobIdentity(StageBinding(PLANNER_STAGE, "generate"), original)
    request = planner_stage_request(invocation, prompt, PlannerAttemptKind.NORMAL, identity)
    body, _, _ = OpenAIVlmProvider.prepare(
        request, admission, settings=block, codec=codec, grant=grant
    )
    body, _ = bound_attempt_body(
        body,
        block,
        admission,
        variant=variant,
        job_id=PROBE_JOB,
        call_id=f"{request.call_id}-0",
        revision=request.prompt_revision,
    )
    size = len(_json(body))
    if size > block.max_request_bytes:
        parser.error("prepared comparison exceeds the request byte cap")
    schema = body["text"]["format"]["schema"]
    print(
        json.dumps(
            {
                "model": block.model,
                "wire": block.wire_api,
                "prompt_revision": prompt.prompt_revision,
                "schema_sha256": hashlib.sha256(_json(schema)).hexdigest(),
                "request_bytes": size,
                "schema": schema_measurements(schema),
            },
            sort_keys=True,
        ),
        flush=True,
    )
    if args.dry_run:
        return 0

    output = paths.resolve(args.output, approved_directories={".tmp"})
    output.parent.mkdir(parents=True, exist_ok=True)
    output = paths.resolve(args.output, approved_directories={".tmp"})
    with output.open("xb") as reply:

        def capture(text: str) -> None:
            reply.write(text.encode("utf-8"))
            reply.flush()

        provider = _SingleSendPlanner(ResolvedRuntimeSettings(settings, paths, {}, {}, {}), capture)
        service = RequirementPlannerService(
            primary=provider,
            max_concurrency=planner.max_concurrent_requests,
            max_queue_size=planner.max_queue_depth,
            timeout_seconds=planner.request_timeout_seconds,
            cleanup_timeout_seconds=planner.cleanup_timeout_seconds,
            max_response_bytes=planner.max_response_bytes,
            include_source_image=planner.include_source_image,
            primary_repair_attempts=0,
            local_attempts=1,
            max_attempts=1,
            order_check_timeout_seconds=None,
            language_fields_mode=planner.language_fields.mode,
            language_fields_max_quote_characters=planner.language_fields.max_quote_characters,
            scoped_generation=codec.scope,
            predicate_generation=codec.inventories,
            stage_count_review=planner.count_verdict.route == "reader",
            wire_revision=planner.wire_revision,
        )
        result = asyncio.run(service.plan(invocation))
    print(
        json.dumps(
            {
                "decision": result.decision.value,
                "ledger_status": result.ledger.status.value,
                "ledger_diagnostics": [item.code for item in result.ledger.diagnostics],
                "attempts": [
                    {"outcome": item.outcome.value, "reply_sha256": item.response_sha256}
                    for item in result.ledger.planner_attempts
                ],
                "raw_reply_bytes": output.stat().st_size,
            },
            sort_keys=True,
        )
    )
    return 0 if result.ledger.planner_attempts and output.stat().st_size else 1


if __name__ == "__main__":
    raise SystemExit(main())
