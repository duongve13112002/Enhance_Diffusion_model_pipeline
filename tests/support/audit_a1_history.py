"""Reconstruct retired A1 configuration fields for historical hash assertions only.

These archived values never reach RuntimeSettings or a live evidence record. Current profiles
must reject them; retaining the old pins proves that the migration changed only its named leaves.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

ARCHIVE = json.loads(
    (Path(__file__).resolve().parents[1] / "fixtures/audit_a1_retired_config.json").read_text(
        encoding="utf-8"
    )
)


def retired_a1_payload(payload: dict[str, Any]) -> dict[str, Any]:
    """Return a copy with the exact retired shipped values and original serializer order."""
    result = copy.deepcopy(payload)

    def restore(block: dict[str, Any], kind: str, values: dict[str, Any]) -> None:
        assert not set(block).intersection(values), "retired fields unexpectedly remain active"
        expanded = {**block, **copy.deepcopy(values)}
        ordered = {key: expanded[key] for key in ARCHIVE["field_order"][kind] if key in expanded}
        ordered.update({key: value for key, value in expanded.items() if key not in ordered})
        block.clear()
        block.update(ordered)

    sam = (result.get("count_verification") or {}).get("sam")
    if sam is not None and sam.get("concept_timeout_seconds") is not None:
        restore(sam, "SamCountRouteSettings", {"concept_copy_max_distance": 1})
    pipeline = result.get("generation_pipeline")
    if pipeline is not None:
        retrieval = pipeline["retrieval"]
        restore(
            retrieval,
            "GenerationRetrievalSettings",
            {"keyword_scripts": ARCHIVE["keyword_scripts"]},
        )
        untrusted = retrieval.get("untrusted_ledger")
        if untrusted is not None:
            restore(
                untrusted["windows"],
                "ConceptWindowSettings",
                {
                    "max_words": 4,
                    "max_unspaced_characters": 6,
                    "include_whole_prompt": False,
                },
            )
        if pipeline.get("likeness") is not None:
            restore(pipeline["likeness"], "GenerationLikenessSettings", {"named_person_names": []})
        if pipeline.get("place_identity") is not None:
            restore(
                pipeline["place_identity"],
                "GenerationPlaceIdentitySettings",
                {"landmark_names": []},
            )
    merged = result.get("merged_vlm")
    if merged is not None and merged["mode"] == "on":
        restore(
            merged,
            "MergedVlmSettings",
            {
                "concepts": ARCHIVE["merged_client"],
            },
        )
    return result
