"""Diagnosis replay of one reference-verification payload (R3-REFVERIFY-V02).

Builds the exact production user payload (``verification_user_text``) and response schema for
one reference under each selected template version. Default is a dry run: no profile is loaded,
no key is read, no network call is made. ``--local --confirm-gpu`` sends the calls through the
managed local ``verification`` lease and ``qwen_reference_verifier``, the judge run 439d used
(GPU live; sampling comes from the profile). ``--live --confirm-cloud`` sends one labelled
Claude call per version (decision 382 diagnosis: a prompt-vs-model probe, never Qwen
evidence). The requirements and the subject are a labelled reconstruction (run 439d did not
record them); they are command-line values, not hidden defaults of the pipeline.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import sys
import time
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from image_correction.generation_reference_verification import (
    GENERATION_REFERENCE_VERIFY_TEMPLATES,
    ReferenceVerifierError,
    VerifyTemplate,
    parse_verdicts_with_code,
    qwen_reference_verifier,
    reference_verify_template,
    response_schema,
    verification_user_text,
)
from image_correction.image_headers import read_encoded_image_header
from image_correction.paths import resolve_project_path

WIRE_ID = "R1"


class ReplayError(RuntimeError):
    """A closed setup refusal; the message never carries payload text."""


def build_requirements(rows: Sequence[str]) -> list[dict[str, str]]:
    if not rows:
        raise ReplayError("requirements_missing")
    result = []
    for index, row in enumerate(rows, start=1):
        kind, separator, text = row.partition(":")
        if not separator or not kind.strip() or not text.strip():
            raise ReplayError("a requirement must be kind:text")
        result.append({"id": f"req-{index}", "kind": kind.strip(), "text": text.strip()})
    return result


def load_reference(root: Path, path: str, expected_sha256: str, max_pixels: int) -> dict[str, Any]:
    resolved = resolve_project_path(root, path, require_exists=True)
    data = resolved.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    if digest != expected_sha256:
        raise ReplayError("the reference blob does not match --reference-sha256")
    header = read_encoded_image_header(data, max_image_pixels=max_pixels)
    return {
        "data": data,
        "sha256": digest,
        "media_type": header.media_type,
        "width": header.width,
        "height": header.height,
    }


def plan_calls(
    versions: Sequence[str],
    *,
    request_text: str,
    requirements: Sequence[Mapping[str, str]],
    subject: str,
    keywords: Sequence[str],
) -> list[dict[str, Any]]:
    if not request_text.strip():
        raise ReplayError("request_text_missing")
    user_text = verification_user_text(request_text, requirements, [(WIRE_ID, subject, keywords)])
    schema = response_schema([WIRE_ID])
    planned = []
    for version in versions:
        template: VerifyTemplate = reference_verify_template(version)
        planned.append(
            {
                "template_id": template.template_id,
                "template_sha256": template.sha256,
                "system_text": template.system,
                "user_text": user_text,
                "schema": schema,
            }
        )
    return planned


def dry_run_report(
    planned: Sequence[Mapping[str, Any]], image: Mapping[str, Any]
) -> dict[str, Any]:
    return {
        "mode": "dry_run",
        "paid_calls": 0,
        "image": {key: image[key] for key in ("sha256", "media_type", "width", "height")},
        "calls": [dict(item) for item in planned],
    }


def local_verifier(resolved: Any, stage: str) -> tuple[Any, Callable[[], None]]:
    """The production reference verifier over the managed local lease, and its pool stop."""

    from image_correction.qwen_client import managed_qwen_client_pool_from_settings

    pool = managed_qwen_client_pool_from_settings(resolved, stage=stage)
    return qwen_reference_verifier(pool.lease_factory(stage)), pool.stop


def run_local(
    root: Path,
    config: str,
    planned: Sequence[Mapping[str, Any]],
    image: Mapping[str, Any],
    rounds: int,
) -> dict[str, Any]:
    """Call the real local judge ``rounds`` times per version, versions in order each round."""

    from image_correction.config import load_runtime_settings
    from image_correction.qwen_client import InlineImageAttachment

    resolved = load_runtime_settings(config, root)
    vision = resolved.settings.require_vision()
    pipeline = resolved.settings.generation_pipeline
    if vision.deployment_mode != "managed_local" or pipeline is None:
        raise ReplayError("--local needs a managed_local vision profile with generation_pipeline")
    verification = pipeline.retrieval.reference_verification
    attachment = InlineImageAttachment(
        WIRE_ID,
        "reference-1",
        image["sha256"],
        image["media_type"],
        image["width"],
        image["height"],
        image["data"],
    )
    verifier, stop = local_verifier(resolved, verification.vlm_stage)
    token = uuid4().hex[:12]
    results: list[dict[str, Any]] = []
    try:
        for index in range(rounds):
            for item in planned:
                started = time.perf_counter()
                entry: dict[str, Any] = {
                    "round": index + 1,
                    "template_id": item["template_id"],
                    "time": datetime.now(UTC).isoformat(),
                }
                try:
                    reply = verifier(
                        system_text=item["system_text"],
                        user_text=item["user_text"],
                        images=(attachment,),
                        owner_run_id=f"refverify-replay-{token}-{len(results) + 1}",
                        response_schema=item["schema"],
                        timeout_seconds=float(verification.timeout_seconds),
                    )
                except ReferenceVerifierError as error:
                    entry["failure"] = error.code
                except Exception as error:
                    entry["failure"] = type(error).__name__
                else:
                    parsed, code = parse_verdicts_with_code(reply.content, [WIRE_ID])
                    entry |= {
                        "model": reply.model,
                        "reply_sha256": reply.sha256,
                        "reply_text": reply.content,
                        "parse_code": code,
                        "image_transfers": [dict(t) for t in reply.image_transfers],
                    }
                    if parsed is not None:
                        entry["verdict"], entry["reason"] = parsed[WIRE_ID]
                entry["seconds"] = round(time.perf_counter() - started, 2)
                results.append(entry)
    finally:
        stop()
    return {
        "mode": "gpu_live_local_replay",
        "label": "diagnosis_reference_verification_local_judge",
        "stage": verification.vlm_stage,
        "sampling": {
            "temperature": vision.sampling_temperature,
            "seed": vision.sampling_seed,
            "thinking": vision.thinking,
        },
        "timeout_seconds": verification.timeout_seconds,
        "image": {key: image[key] for key in ("sha256", "media_type", "width", "height")},
        "results": results,
    }


async def run_live(
    root: Path,
    config: str,
    planned: Sequence[Mapping[str, Any]],
    image: Mapping[str, Any],
    cap: int,
) -> dict[str, Any]:
    from image_correction.claude_client import ClaudeImage, ClaudeStageRequest
    from image_correction.claude_runtime import claude_stage_client_from_settings
    from image_correction.config import load_runtime_settings

    if len(planned) > cap:
        raise ReplayError("more calls than --max-calls")
    resolved = load_runtime_settings(config, root)
    claude = resolved.settings.claude
    if (
        claude is None
        or not claude.enabled
        or not resolved.settings.policy.allow_cloud
        or not claude.roles.allows("verification")
    ):
        raise ReplayError("the profile needs enabled Claude, the verification role and allow_cloud")
    # The project's own loader reads the credential inside the client; this script never does.
    client = claude_stage_client_from_settings(resolved)
    claude_image = ClaudeImage(
        f"REFERENCE:{WIRE_ID}",
        f"reference-{WIRE_ID}",
        image["media_type"],
        image["width"],
        image["height"],
        image["sha256"],
        image["data"],
    )
    requests = [
        ClaudeStageRequest(
            role="verification",
            call_id=f"refverify-replay:{item['template_id']}:{uuid4().hex}",
            prompt_revision=str(item["template_id"]),
            system_text=item["system_text"],
            user_text=item["user_text"],
            schema=item["schema"],
            images=(claude_image,),
        )
        for item in planned
    ]
    for request in requests:
        client.prepare(request)

    def validate(payload: Mapping[str, Any]) -> tuple[str, str]:
        parsed, code = parse_verdicts_with_code(json.dumps(payload), [WIRE_ID])
        if parsed is None:
            raise ValueError(code or "invalid_reply")
        return parsed[WIRE_ID]

    results = []
    for item, request in zip(planned, requests, strict=True):
        started = datetime.now(UTC).isoformat()
        try:
            completion = await client.complete(request, validate)
        except Exception as error:
            results.append(
                {
                    "template_id": item["template_id"],
                    "time": started,
                    "failure": type(error).__name__,
                }
            )
            break
        verdict, reason = completion.value
        receipt = completion.receipt
        results.append(
            {
                "template_id": item["template_id"],
                "template_sha256": item["template_sha256"],
                "time": started,
                "model": claude.model_id,
                "verdict": verdict,
                "reason": reason,
                "reply_sha256": completion.sha256,
                "input_tokens": receipt.get("input_tokens"),
                "output_tokens": receipt.get("output_tokens"),
                "stop_reason": receipt.get("stop_reason"),
                "response_identity_verified": receipt.get("response_identity_verified"),
                "sent_images": receipt.get("images"),
            }
        )
    return {
        "mode": "cloud_live_replay",
        "label": "diagnosis_prompt_vs_model_decision_382",
        "qwen_2b_evidence": False,
        "paid_calls_attempted": len(results),
        "results": results,
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", type=Path, required=True)
    parser.add_argument("--reference-blob", required=True, help="path below the project root")
    parser.add_argument("--reference-sha256", required=True)
    parser.add_argument("--max-image-pixels", type=int, required=True)
    parser.add_argument("--request-text", required=True)
    parser.add_argument(
        "--requirement", action="append", required=True, help="kind:text (repeatable)"
    )
    parser.add_argument("--subject", required=True, help="the reference subject, as reconstructed")
    parser.add_argument("--keyword", action="append", required=True)
    parser.add_argument(
        "--version",
        action="append",
        required=True,
        choices=sorted(GENERATION_REFERENCE_VERIFY_TEMPLATES),
        help="template id (repeatable)",
    )
    parser.add_argument("--config", help="Claude profile (--live) or local VLM profile (--local)")
    parser.add_argument("--local", action="store_true", help="GPU replay on the local judge")
    parser.add_argument("--confirm-gpu", action="store_true")
    parser.add_argument("--rounds", type=int, required=True, help="calls per version")
    parser.add_argument(
        "--max-calls", type=int, required=True, help="paid-call cap; 0 without --live"
    )
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--confirm-cloud", action="store_true")
    parser.add_argument("--report", help="JSON report path below the project root")
    args = parser.parse_args(argv)
    root = args.project_root.resolve(strict=True)
    versions = args.version
    try:
        if args.rounds < 1 or args.max_calls < 0 or (not args.live and args.max_calls != 0):
            raise ReplayError("invalid_rounds_or_call_cap")
        image = load_reference(
            root, args.reference_blob, args.reference_sha256, args.max_image_pixels
        )
        planned = plan_calls(
            versions,
            request_text=args.request_text,
            requirements=build_requirements(args.requirement),
            subject=args.subject,
            keywords=args.keyword,
        )
        if args.live and args.local:
            raise ReplayError("--live and --local are exclusive")
        if args.local and (not args.confirm_gpu or not args.config or args.rounds < 1):
            raise ReplayError("--local needs --confirm-gpu, --config and --rounds >= 1")
        if args.live and not args.confirm_cloud:
            raise ReplayError("--live needs --confirm-cloud")
        if args.live and (not args.config or args.max_calls < len(planned) * args.rounds):
            raise ReplayError("--live needs --config and --max-calls covering every version")
        if args.local:
            report = run_local(root, args.config, planned, image, args.rounds)
        elif args.live:
            repeated = [dict(call) for _ in range(args.rounds) for call in planned]
            report = asyncio.run(run_live(root, args.config, repeated, image, args.max_calls))
        else:
            repeated = [dict(call) for _ in range(args.rounds) for call in planned]
            report = dry_run_report(repeated, image)
    except ReplayError as error:
        print(json.dumps({"status": "refused", "reason": str(error)}))
        return 2
    text = json.dumps(report, ensure_ascii=False, indent=1, sort_keys=True)
    if args.report:
        target = resolve_project_path(root, args.report)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
