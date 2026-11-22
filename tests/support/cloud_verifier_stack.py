"""The one fixture path for a cloud verifier stacked on a base with method B's SAM source counter.

Method B's SAM source counter converts a claim that is not read as English with a model call
(G2j). ``concept_provider_id: local`` needs the local verification VLM, so a stack that moves
``verification.provider_id`` to a cloud provider needs one of two things:

- the provider's own concept window (the tracked Gemini edit overlay carries it), or
- method B off, as ``configs/overlays/vast-arm-relative-unverified.yaml`` does (the byte-pinned
  Claude verifier overlay of decision 439 cannot grant the ``sam_concept`` role, so a 439 stack
  applies that overlay).

``relative_unverified`` is the second form for a raw profile dict; it mirrors the tracked overlay
and changes nothing else.
"""

from __future__ import annotations

import copy
from typing import Any


def relative_unverified(raw: dict[str, Any]) -> dict[str, Any]:
    """``raw`` with method B off, no SAM block and no local count VLM (the overlay's keys)."""

    result = copy.deepcopy(raw)
    block = result["count_verification"]
    block["relative_count"] = {"method": "unverified"}
    block.pop("sam", None)
    # Decision 659: the block makes no local call without a sam concept or a vlm source counter.
    block.pop("local_vlm", None)
    return result
