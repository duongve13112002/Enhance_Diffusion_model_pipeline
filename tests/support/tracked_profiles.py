"""Tracked example profiles that intentionally refuse validation (test-only registry).

Profile sweeps skip these files; ``tests/unit/test_noncomposable_profiles.py`` proves each
one still refuses for its recorded reason, so an entry cannot hide an unrelated breakage.
The registry is empty since R3-VAST-READY a2: the SGLang Qwen-Image-2.1 example, its last
entry, now carries the runtime-specific prompt contract derived from SGLang source.
"""

from __future__ import annotations

# Project-relative POSIX path -> the validation message the profile must keep producing.
NONCOMPOSABLE_TRACKED_PROFILES: dict[str, str] = {}

# The exact Pydantic error location of each registered refusal; it must be the only error.
NONCOMPOSABLE_ERROR_LOCATIONS: dict[str, tuple[str, ...]] = {}


# Tracked YAML under configs/ that is not a runtime service profile, so runtime-profile sweeps
# skip it. Project-relative POSIX path -> why. ``test_knowledge_curator_import.py`` proves each
# entry still loads as the file kind named here, so an entry cannot hide a broken profile.
NON_RUNTIME_TRACKED_PROFILES: dict[str, str] = {
    "configs/knowledge-curator-import.example.yaml": (
        "curator import profile for knowledge_curator_cli (R-230 licence allowlist, PIN settings)"
    ),
}

# R3-CONCEPT-RETRIEVAL tool documents under configs/services/. Each holds one block that its own
# loader validates (no schema_version, no policy block), so a runtime or service sweep skips
# them. ``test_non_runtime_tool_profiles.py`` proves each still loads with the named loader and
# is refused by the runtime loader, so an entry cannot hide a broken profile.
NON_RUNTIME_TOOL_PROFILES: dict[str, str] = {
    "configs/evaluation/m833-multimodal-comparison.example.yaml": (
        "multimodal_embedding_comparison block for the offline R-261 evaluation"
    ),
    "configs/services/concept-models.dev-8gb.example.yaml": (
        "concept_model_pool block (concept_model_pool.load_concept_model_pool), 8 GB board"
    ),
    "configs/services/concept-models.h200.example.yaml": (
        "concept_model_pool block (concept_model_pool.load_concept_model_pool), H200 board"
    ),
    "configs/services/concept-models.l40s.example.yaml": (
        "concept_model_pool block (concept_model_pool.load_concept_model_pool), Vast L40S board"
    ),
    "configs/services/diacritics-restorer.example.yaml": (
        "diacritics_restorer block (diacritics_restoration.load_restorer_profile)"
    ),
    "configs/services/reranker.example.yaml": "reranker block (reranker.load_reranker_profile)",
}


# Decision 1122: selector fragment, tested after the generation overlay in test_openai_vlm.
OPENAI_SELECTOR_OVERLAY = "openai-vlm.example.yaml"
# Vision audit and enhancement fragment layered over the base and OpenAI selector.
OPENAI_VISION_OVERLAY = "openai-vlm-vision.example.yaml"
# Decision 1214: merged planning on OpenAI over the base, tested by test_openai_merged_primary.
OPENAI_MERGED_OVERLAY = "openai-merged.example.yaml"
# Decision 1214: Gemini generation verifier over a base profile with its pipeline enabled, tested by
# test_gemini_generation_verifier.
GEMINI_GENERATION_VERIFIER_OVERLAY = "gemini-generation-verifier.example.yaml"
# Decision 1158: hosted image fragment, disabled, tested by test_openai_image_settings.
OPENAI_IMAGE_OVERLAY = "openai-image.example.yaml"
IMAGE_CHANNEL_OVERLAY = "image-channel.example.yaml"
# Decision 655: the laptop demo fragment (the 649 store transfer reader over an 8 GB profile).
DEMO_STORE_READER_OVERLAY = "demo-8gb-store-reader.yaml"
# Decision 655 part 2: the two flow companions that turn the new generation / edit flow on.
DEMO_FLOW_OVERLAYS = frozenset({"demo-8gb-generation-flow.yaml", "demo-8gb-edit-flow.yaml"})
# Decision 706 (97bf3787): the C11 Haiku laptop generation fragment, composed after the demo
# generation flow; it carries no schema_version and is never loaded alone.
C11_LAPTOP_OVERLAY = "c11-haiku-laptop-gen.example.yaml"
# Decision 755: the generation overlay for the second named laptop window.
C11_SECOND_WINDOW_OVERLAY = "c11-haiku-laptop-2-gen.example.yaml"
# Decision 798: generation verification selector merged over the existing laptop profile.
C11_THIRD_WINDOW_OVERLAY = "c11-haiku-laptop-3-gen.example.yaml"
# Decision 835: diagnostic fragment applied after the LMF691 overlay. Generation is disabled.
QWEN4_LMF691_OVERLAY = "local-qwen4-lmf691.example.yaml"
# Decision 712 (e29664d5): the edit twin, composed after demo-8gb-edit-flow.yaml; same shape (no
# schema_version, never loaded alone).
C11_EDIT_OVERLAY = "c11-haiku-laptop-edit.example.yaml"
# Decision 942 (refon): the laptop correction-reference fragments (references on, then the C11
# second-reader negation judgement), composed after the generation overlays; never loaded alone.
CORRECTION_REFERENCES_OVERLAYS = frozenset(
    {"demo-8gb-correction-references.yaml", "c11-haiku-laptop-gen-references.example.yaml"}
)
# Decision 1019: native-mask FLUX.2 reference limits merged over a full laptop profile.
FLUX_REFERENCE_LAPTOP_OVERLAY = "flux-ref-laptop.yaml"
# Decision 821: the shadow fragment supplies OCR and source-mark settings over a full profile.
SOURCE_MARKS_SHADOW_OVERLAY = "source-marks-shadow.example.yaml"
# Decision 840: the enforce fragment adds an enabled local mark inventory over a full profile.
SOURCE_MARKS_ENFORCE_OVERLAY = "source-marks-enforce.example.yaml"
# Decision 1087: the web-page keys of the round flow, applied over a full laptop profile and
# tested by ``test_ui_fullon_examples.py``; never loaded alone.
FULLON_UI_OVERLAY = "fullon-ui.example.yaml"


def is_partial_overlay(path: str) -> bool:
    """Whether a project-relative or absolute path is a partial overlay below ``configs/``.

    The ``vast-*.yaml`` files in ``configs/overlays/`` (the arm and flow overlays) and the
    explicitly named overlays hold key fragments merged over a full profile;
    they are never loaded alone, so a sweep that expects every profile to declare a block skips
    them. The full profile they are merged over declares the block, and the dedicated tests check
    what each fragment may carry. The other files of that directory (route-A, Claude, concept,
    Gemini examples) are not exempt: a sweep reaches them and each test decides what they must
    show.
    """

    parts = path.replace("\\", "/").split("/")
    return (
        "configs" in parts
        and parts[-2:-1] == ["overlays"]
        and (
            parts[-1].startswith("vast-")
            or parts[-1]
            in {
                IMAGE_CHANNEL_OVERLAY,
                OPENAI_SELECTOR_OVERLAY,
                OPENAI_VISION_OVERLAY,
                OPENAI_MERGED_OVERLAY,
                GEMINI_GENERATION_VERIFIER_OVERLAY,
                OPENAI_IMAGE_OVERLAY,
                DEMO_STORE_READER_OVERLAY,
                C11_LAPTOP_OVERLAY,
                C11_SECOND_WINDOW_OVERLAY,
                C11_THIRD_WINDOW_OVERLAY,
                QWEN4_LMF691_OVERLAY,
                C11_EDIT_OVERLAY,
                FLUX_REFERENCE_LAPTOP_OVERLAY,
                SOURCE_MARKS_SHADOW_OVERLAY,
                SOURCE_MARKS_ENFORCE_OVERLAY,
                FULLON_UI_OVERLAY,
                *DEMO_FLOW_OVERLAYS,
                *CORRECTION_REFERENCES_OVERLAYS,
            }
        )
        and parts[-1].endswith(".yaml")
    )


def is_non_runtime(path: str) -> bool:
    """Whether a project-relative or absolute path is a registered non-runtime profile."""

    normalized = path.replace("\\", "/")
    return any(
        normalized == name or normalized.endswith("/" + name)
        for name in (*NON_RUNTIME_TRACKED_PROFILES, *NON_RUNTIME_TOOL_PROFILES)
    )


def is_noncomposable(path: str) -> bool:
    """Whether a project-relative or absolute profile path is a registered refusal."""

    normalized = path.replace("\\", "/")
    return any(
        normalized == name or normalized.endswith("/" + name)
        for name in NONCOMPOSABLE_TRACKED_PROFILES
    )
