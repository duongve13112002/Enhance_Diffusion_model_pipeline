"""TEST DOUBLE of the merged VLM step (R3-MERGED-VLM M1): scripted replies, never live evidence.

The double answers a rendered merged request from a gold verdict table. It stands in for the
local Qwen and the Claude route in CPU tests; nothing it returns says anything about a real
model. Behaviours: ``oracle`` (the gold verdicts), ``wrong`` (every ``excluded`` gold flipped to
``wanted``, as the spike's wrong double), ``outage`` (no reply at all), ``malformed`` (a reply
that the strict validator must refuse) and ``flaky`` (outage first, then a behaviour).
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal

from image_correction.merged_vlm_contract import (
    MERGED_VLM_CONTRACT_VERSION,
    RenderedMergedRequest,
)

Behaviour = Literal["oracle", "wrong", "outage", "malformed"]
MalformedKind = Literal[
    "not_json",
    "missing_concept",
    "extra_concept",
    "repeated_concept",
    "unknown_concept",
    "bad_verdict",
    "blank_reason",
    "wrong_version",
    "plan_missing",
    "plan_unexpected",
    "extra_key",
]


class DoubleOutageError(RuntimeError):
    """The scripted outage: the call produced no reply."""


@dataclass
class MergedVlmDouble:
    """Labelled test double. ``script`` is consumed one behaviour per call, then ``default``."""

    gold: Mapping[str, str]
    script: Sequence[Behaviour] = ()
    default: Behaviour = "oracle"
    malformed_kind: MalformedKind = "not_json"
    prompt: str | None = None
    plan: Mapping[str, Any] | None = None
    # The image numbers the double's prompt states (entries of ``{index, quote}``); none by default.
    image_references: Sequence[Mapping[str, Any]] = ()
    calls: int = 0
    requests: list[RenderedMergedRequest] = field(default_factory=list)

    @classmethod
    def oracle(cls, gold: Mapping[str, str], **options: Any) -> MergedVlmDouble:
        return cls(gold=gold, **options)

    @classmethod
    def wrong(cls, gold: Mapping[str, str], **options: Any) -> MergedVlmDouble:
        return cls(gold=gold, default="wrong", **options)

    @classmethod
    def outage(cls, **options: Any) -> MergedVlmDouble:
        return cls(gold={}, default="outage", **options)

    @classmethod
    def malformed(
        cls, gold: Mapping[str, str], kind: MalformedKind = "not_json", **options: Any
    ) -> MergedVlmDouble:
        return cls(gold=gold, default="malformed", malformed_kind=kind, **options)

    @classmethod
    def flaky(
        cls,
        gold: Mapping[str, str],
        failures: int,
        then: Behaviour = "oracle",
        **options: Any,
    ) -> MergedVlmDouble:
        return cls(gold=gold, script=("outage",) * failures, default=then, **options)

    def __call__(self, rendered: RenderedMergedRequest) -> str:
        behaviour = self.script[self.calls] if self.calls < len(self.script) else self.default
        self.calls += 1
        self.requests.append(rendered)
        if behaviour == "outage":
            raise DoubleOutageError("scripted outage")
        payload = self._payload(rendered, flip=behaviour == "wrong")
        if behaviour == "malformed":
            return self._corrupt(payload)
        return json.dumps(payload, ensure_ascii=False)

    def _payload(self, rendered: RenderedMergedRequest, *, flip: bool) -> dict[str, Any]:
        request = rendered.request
        payload: dict[str, Any] = {"contract_version": MERGED_VLM_CONTRACT_VERSION}
        if request.plan_required:
            payload["plan"] = (
                dict(self.plan)
                if self.plan is not None
                else {
                    "coverage_complete": True,
                    "requirements": [
                        {
                            "atomic": True,
                            "segment": item.index,
                            "excerpt": item.text,
                            "kind": "entity",
                        }
                        for item in request.plan_segments
                    ],
                    "non_visual": [],
                    "source_selectors": [],
                }
            )
        payload["concepts"] = [
            {
                "concept_id": concept_id,
                "reason": "double",
                "verdict": "wanted"
                if flip and self.gold[concept_id] == "excluded"
                else self.gold[concept_id],
            }
            for concept_id in request.concept_ids
        ]
        payload["prompt"] = self.prompt if self.prompt is not None else request.original.raw_content
        payload["image_references"] = [dict(item) for item in self.image_references]
        # Explicit labelled model reading, not a parser of the fixture prompt.
        payload["intent"] = {"complete": True, "identities": [], "variants": []}
        return payload

    def _corrupt(self, payload: dict[str, Any]) -> str:
        kind = self.malformed_kind
        concepts: list[dict[str, Any]] = payload["concepts"]
        if kind == "not_json":
            return "Sure! " + json.dumps(payload)
        if kind == "missing_concept":
            del concepts[-1]
        elif kind == "extra_concept":
            concepts.append({"concept_id": "zz_extra", "reason": "x", "verdict": "wanted"})
        elif kind == "repeated_concept":
            concepts.append(dict(concepts[0]))
        elif kind == "unknown_concept":
            concepts[0]["concept_id"] = "zz_unknown"
        elif kind == "bad_verdict":
            concepts[0]["verdict"] = "maybe"
        elif kind == "blank_reason":
            concepts[0]["reason"] = "  "
        elif kind == "wrong_version":
            payload["contract_version"] = "merged-vlm-v0"
        elif kind == "plan_missing":
            payload.pop("plan", None)
        elif kind == "plan_unexpected":
            payload["plan"] = {
                "coverage_complete": True,
                "requirements": [],
                "non_visual": [],
                "source_selectors": [],
            }
        elif kind == "extra_key":
            payload["note"] = "x"
        return json.dumps(payload, ensure_ascii=False)
