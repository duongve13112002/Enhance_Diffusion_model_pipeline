"""TEST DOUBLES for the merged VLM Claude route (R3-MERGED-VLM M4): never live evidence.

``RouteDouble`` stands in for the decision-236 ``MergedEscalationRoute``: it records every call the
service makes, answers from a gold verdict table built out of the request text it receives (the
merged request, or the repair payload that wraps it), or raises a scripted failure, or hangs. No
network is involved and nothing it returns says anything about a real model.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from image_correction.claude_requirement_provider import claude_planner_descriptor
from image_correction.merged_concept_evidence import EscalationTrigger
from image_correction.merged_vlm_service import MergedEscalationError, MergedTransportReply
from image_correction.requirement_ledger import PlannerAttemptOutcome
from image_correction.requirement_planner import PlannerImage, PlannerProviderDescriptor

CLAUDE_MODEL = "claude-haiku-5-5"
CLAUDE_DESCRIPTOR = claude_planner_descriptor(CLAUDE_MODEL)


@dataclass(frozen=True)
class RouteCall:
    """One Claude call as the route saw it."""

    system_text: str
    user_text: str
    response_schema: Mapping[str, object]
    image: PlannerImage | None
    prompt_revision: str
    job_id: str
    owner_run_id: str
    trigger: EscalationTrigger
    repair: bool
    deadline: float
    started: float

    @property
    def request(self) -> dict[str, Any]:
        """The merged request payload (unwrapped from the repair payload on a repair)."""

        payload = json.loads(self.user_text)
        return payload["request"] if self.repair else payload


def oracle_reply(
    call: RouteCall,
    gold: Mapping[str, str],
    *,
    prompt: str | None = None,
    verdicts: Mapping[str, str] | None = None,
    bad_plan: bool = False,
) -> str:
    """A well-formed reply to ``call`` from the gold table (``verdicts`` overrides single ids)."""

    return reply_for_payload(
        call.request, gold, prompt=prompt, verdicts=verdicts, bad_plan=bad_plan
    )


def reply_for_payload(
    request: Mapping[str, Any],
    gold: Mapping[str, str],
    *,
    prompt: str | None = None,
    verdicts: Mapping[str, str] | None = None,
    bad_plan: bool = False,
) -> str:
    """A well-formed reply to the merged request payload ``request`` (the user text as JSON)."""

    payload: dict[str, Any] = {"contract_version": request["contract_version"]}
    if "segments" in request:
        payload["plan"] = {
            "coverage_complete": True,
            "requirements": [
                {
                    "atomic": True,
                    "segment": item["segment"],
                    "excerpt": "not in the prompt" if bad_plan else item["text"],
                    "kind": "entity",
                }
                for item in request["segments"]
            ],
            "non_visual": [],
            "source_selectors": [],
        }
    chosen = {**gold, **(verdicts or {})}
    payload["concepts"] = [
        {
            "concept_id": item["concept_id"],
            "reason": "double",
            "verdict": chosen[item["concept_id"]],
        }
        for item in request["concepts"]
    ]
    payload["prompt"] = prompt if prompt is not None else request["prompt"]
    payload["image_references"] = []
    # Labelled model reading for these entity-only fixtures; never inferred from prompt words.
    payload["intent"] = {"complete": True, "identities": [], "variants": []}
    return json.dumps(payload, ensure_ascii=False)


@dataclass
class RouteDouble:
    """Scripted Claude route. A step is a reply text, a callable of the call, an error or "hang"."""

    steps: Sequence[Any] = ()
    default: Any = None
    descriptor: PlannerProviderDescriptor = CLAUDE_DESCRIPTOR
    per_request: bool = True
    repair_attempts: int = 1
    window: bool = False
    # Decision 412: a primary route asks no window and records no local outcome; ``registered``
    # answers the manifest question.
    primary: bool = False
    registered: bool = True
    model_id: str | None = None
    delay: float = 0.0
    calls: list[RouteCall] = field(default_factory=list)
    locals_: list[tuple[str, bool]] = field(default_factory=list)
    window_asks: list[str] = field(default_factory=list)
    admission_asks: list[tuple[str, str]] = field(default_factory=list)
    events: list[str] = field(default_factory=list)
    open_calls: int = 0

    def admits(self, *, mode: str, original_sha256: str) -> bool:
        self.admission_asks.append((mode, original_sha256))
        return self.registered

    async def window_route(self, job_id: str) -> bool:
        self.window_asks.append(job_id)
        return self.window

    async def record_local(self, job_id: str, *, failed: bool) -> None:
        self.locals_.append((job_id, failed))

    async def complete(
        self,
        *,
        system_text: str,
        user_text: str,
        response_schema: Mapping[str, object],
        image: PlannerImage | None,
        prompt_revision: str,
        job_id: str,
        owner_run_id: str,
        trigger: EscalationTrigger,
        repair: bool,
        deadline: float,
    ) -> MergedTransportReply:
        loop = asyncio.get_running_loop()
        call = RouteCall(
            system_text,
            user_text,
            response_schema,
            image,
            prompt_revision,
            job_id,
            owner_run_id,
            trigger,
            repair,
            deadline,
            loop.time(),
        )
        index = len(self.calls)
        self.calls.append(call)
        self.events.append(f"claude:start:{owner_run_id}")
        self.open_calls += 1
        try:
            step = self.steps[index] if index < len(self.steps) else self.default
            if isinstance(step, BaseException):
                raise step
            try:
                async with asyncio.timeout_at(deadline):
                    if step == "hang":
                        await asyncio.sleep(3600)
                    if self.delay:
                        await asyncio.sleep(self.delay)
            except TimeoutError:
                raise MergedEscalationError(
                    "claude_deadline_exceeded", PlannerAttemptOutcome.DEADLINE_EXCEEDED, sent=True
                ) from None
            assert step is not None, "the route double has no scripted behaviour"
            content = step(call) if callable(step) else str(step)
            return MergedTransportReply(
                content=content,
                sha256=hashlib.sha256(content.encode("utf-8", "surrogatepass")).hexdigest(),
                model_id=self.model_id or self.descriptor.model_id,
            )
        finally:
            self.open_calls -= 1
            self.events.append(f"claude:end:{owner_run_id}")


def answering(gold: Mapping[str, str], **options: Any) -> Callable[[RouteCall], str]:
    """A step that answers every call from the gold table."""

    return lambda call: oracle_reply(call, gold, **options)
