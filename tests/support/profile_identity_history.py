"""Replay approved profile edits for historical identity pins."""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from typing import Any

from image_correction.config import RuntimeSettings, runtime_settings_identity_payload
from image_correction.flux_prompt_contract import FLUX_MODEL_FAMILY
from image_correction.qwen_prompt_contract import QWEN_MODEL_FAMILY, QWEN_PROCESSOR_FILES_SHA256
from image_correction.vlm_prompts import GENERATION_ENHANCER_PROMPT_IDS

# Required profile keys whose historical rollback only depends on their presence.
# Declarations with pinned values use an explicit rollback check below.
POST_PIN_ADDED_KEY_PATHS: tuple[tuple[str, ...], ...] = (
    ("requirement_planner", "max_stated_items"),
    ("correction", "service", "max_prompt_characters"),
    ("generation_pipeline", "admission", "verdict_reason_characters"),
    ("generation_pipeline", "admission", "verdict_rows_bytes"),
    ("generation_pipeline", "retrieval", "entity_span_rows"),
    ("qualification", "max_consecutive_missed_samples"),
)


_T58_ROUTE_SETTINGS = {
    "enabled": True,
    "difference_threshold": 15.0,
    "blur_sigma": 8.0,
    "transition_width": 60.0,
    "color_match": True,
    "max_global_restored_fraction": 0.0,
    "global_edit_policy": "skip_restore",
    "request_override": "allow",
}


def restore_pre_t58(payload: dict[str, Any]) -> None:
    """Reconstruct identity before correction routes declared restoration settings."""
    for route in ((payload.get("correction") or {}).get("preservation") or {}).values():
        if "keep_unchanged" in route:
            assert route.pop("keep_unchanged") == _T58_ROUTE_SETTINGS


def pre_t58_base_profile_bytes(data: bytes) -> bytes:
    """Remove the exact committed T58 blocks from a historical raw-byte pin."""
    return data.replace(
        b"      keep_unchanged:\n"
        b"        enabled: true\n"
        b"        difference_threshold: 15.0\n"
        b"        blur_sigma: 8.0\n"
        b"        transition_width: 60.0\n"
        b"        color_match: true\n"
        b"        max_global_restored_fraction: 0.0\n"
        b"        global_edit_policy: skip_restore\n"
        b"        request_override: allow\n",
        b"",
    )


_T59_QUEUE_SETTINGS = {
    "disk_budget_bytes": 4294967296,
    "min_free_bytes": 2147483648,
    "max_wait_seconds": None,
    "input_read_retry_seconds": 30.0,
    "scan_interval_seconds": 5.0,
    "max_concurrent_uploads": 4,
    "fairness": "tenant_fifo",
}


def restore_pre_t59(payload: dict[str, Any]) -> None:
    """Reconstruct identity before the durable queue replaced the count of waiting jobs.

    Every committed profile allowed four waiting jobs per running generation job and eight per
    running correction job. The runtime identity leaves ``queue`` out and a full dump carries it,
    so the missing retired key marks a current payload. A historical one still has that key.
    """
    admission = (payload.get("generation_pipeline") or {}).get("admission")
    service = (payload.get("correction") or {}).get("service")
    for block, per_running_job in ((admission, 4), (service, 8)):
        if not isinstance(block, dict) or "max_queue_jobs" in block:
            continue
        assert block.pop("queue", _T59_QUEUE_SETTINGS) == _T59_QUEUE_SETTINGS
        if "max_concurrent_jobs" in block:
            # At its old position: some pins hash an ordered dump.
            retired = ("max_queue_jobs", per_running_job * block["max_concurrent_jobs"])
            _insert_keys(block, None, "max_concurrent_jobs", [retired])


def _pre_t59_base_profile_bytes(data: bytes) -> bytes:
    """Reverse the same edit in a historical raw-byte pin."""
    text = data.decode("utf-8").replace(
        "    queue:\n"
        "      disk_budget_bytes: 4294967296\n"
        "      min_free_bytes: 2147483648\n"
        "      max_wait_seconds: null\n"
        "      input_read_retry_seconds: 30.0\n"
        "      scan_interval_seconds: 5.0\n"
        "      max_concurrent_uploads: 4\n"
        "      fairness: tenant_fifo\n",
        "",
    )
    for following, per_running_job in (
        ("max_concurrent_heavy_stages", 4),
        ("job_timeout_seconds", 8),
    ):
        for running in (2, 4, 16):
            kept = f"    max_concurrent_jobs: {running}\n"
            retired = f"    max_queue_jobs: {per_running_job * running}\n"
            text = text.replace(f"{kept}    {following}:", f"{kept}{retired}    {following}:")
    return text.encode("utf-8")


_T64_GEMINI_REFERENCE_TRANSFER = {
    "max_edge_px": 2048,
    "min_edge_px": 1,
    "max_pixels": 4194304,
    "max_transfer_bytes": 14680064,
    "max_total_transfer_bytes": 14680064,
    "max_original_bytes": 67108864,
    "max_decode_pixels": 16777216,
    "max_total_decode_pixels": 67108864,
    "max_aspect_error": 0.02,
}
_T64_THIRD_PARTY_REFERENCE_TRANSFER = _T64_GEMINI_REFERENCE_TRANSFER | {
    "max_transfer_bytes": 16777216,
    "max_total_transfer_bytes": 67108864,
}
_T64_OPENAI_REFERENCE_TRANSFER = _T64_GEMINI_REFERENCE_TRANSFER | {
    "max_edge_px": 1024,
    "max_pixels": 1048576,
    "max_transfer_bytes": 4194304,
    "max_total_transfer_bytes": 6291456,
    "max_original_bytes": 33554432,
    "max_total_decode_pixels": 33554432,
}


def restore_pre_t64(payload: dict[str, Any]) -> None:
    """Remove the committed source-orientation and reference-transfer additions."""
    editor = payload.get("editor") or {}
    for listener in (editor.get("local"), *(editor.get("local_services") or {}).values()):
        if listener is not None and "edit_source_orientation" in listener:
            assert listener.pop("edit_source_orientation") == "upright"

    bindings = editor.get("openai_images_routes") or {}
    for binding in (editor.get("openai_images"), *bindings.values()):
        if binding is None or "edit_source_orientation" not in binding:
            continue
        boundary = binding["data_boundary"]
        assert boundary in ("self_hosted", "third_party")
        if boundary == "self_hosted":
            assert binding.pop("edit_source_orientation") == "upright"
            assert binding.pop("reference_transfer") is None
        else:
            assert binding.pop("edit_source_orientation") == "preserve_bytes"
            assert binding.pop("reference_transfer") == _T64_THIRD_PARTY_REFERENCE_TRANSFER

    gemini = editor.get("gemini")
    if gemini is not None and "edit_source_orientation" in gemini:
        assert gemini.pop("edit_source_orientation") == "preserve_bytes"
        assert gemini.pop("max_input_pixels") == 16777216
        assert gemini.pop("reference_transfer") == _T64_GEMINI_REFERENCE_TRANSFER

    openai = payload.get("openai_image")
    if openai is not None and "edit_source_orientation" in openai:
        assert openai.pop("edit_source_orientation") == "upright"
        assert openai.pop("reference_transfer") == _T64_OPENAI_REFERENCE_TRANSFER


def _restore_pre_t6_generation_mask(payload: dict[str, Any]) -> None:
    """Reverse the shipped generation mask policy for older profile pins."""
    images = (payload.get("generation_pipeline") or {}).get("request_images")
    if isinstance(images, dict) and "outside_user_mask_change" in images:
        assert images.pop("outside_user_mask_change") == "deliver_unverified"


def restore_pre_936_reread_leaves(payload: dict[str, Any]) -> dict[str, Any]:
    """Remove the reader re-read counts of decision 936 (committed value 1) from a dump."""
    planner = payload.get("requirement_planner")
    fields = planner.get("language_fields") if isinstance(planner, dict) else None
    if isinstance(fields, dict):
        for reader in (fields.get("model_text_reader"), fields.get("image_reader")):
            if isinstance(reader, dict) and "max_unbound_rereads" in reader:
                assert reader.pop("max_unbound_rereads") in (0, 1)
    return payload


def restore_pre_harness1_missed_samples(payload: dict[str, Any]) -> dict[str, Any]:
    """Remove the HARNESS-1 limit of missed resource samples (committed value 0) from a dump."""
    assert payload["qualification"].pop("max_consecutive_missed_samples") == 0
    return payload


def restore_pre_cqual_rate(payload: dict[str, Any]) -> dict[str, Any]:
    """Remove the cqual-fix ``min_attested_positive_rate`` (committed value 0.8) from a dump."""
    count = payload.get("count_verification")
    if count is not None and count.get("qualification") is not None:
        count["qualification"].pop("min_attested_positive_rate", None)
    return payload


FRESH_ATTEMPTS_KEY = "max_fresh_attempts_after_unusable_reply"


def restore_pre_plretry_fresh_leaf(payload: dict[str, Any]) -> dict[str, Any]:
    """Remove the plretry fresh-attempt count (committed value 0) from a dump."""
    claude = payload.get("claude")
    roles = claude.get("roles") if isinstance(claude, dict) else None
    primary = roles.get("planner_primary") if isinstance(roles, dict) else None
    if isinstance(primary, dict) and FRESH_ATTEMPTS_KEY in primary:
        assert primary.pop(FRESH_ATTEMPTS_KEY) == 0
    return payload


def restore_pre_1083_leaves(payload: dict[str, Any]) -> dict[str, Any]:
    """Remove the safety re-ask count (decision 1083, value 0) and the rewrite check order
    (``reader_first``) from a dump. An identity payload already lacks both at these values."""
    primary = ((payload.get("claude") or {}).get("roles") or {}).get("planner_primary") or {}
    assert primary.pop("max_fresh_attempts_after_safety_block", 0) == 0
    enhancement = (payload.get("vlm") or {}).get("enhancement") or {}
    assert enhancement.pop("rewrite_check_order", "reader_first") == "reader_first"
    return payload


def restore_pre_1090_enhancer_prompt_ids(payload: dict[str, Any]) -> dict[str, Any]:
    """Decision 1090 moved the committed enhancer ``prompt_ids`` from V02 to V04: put V02 back.

    Applies to a dump that declares the IDs; each current value is checked.
    """
    enhancement = (payload.get("generation_pipeline") or {}).get("enhancement") or {}
    if "with_references" in enhancement:
        assert enhancement.pop("with_references") == "enhance"
    prompt_ids = enhancement.get("prompt_ids")
    if prompt_ids is not None:
        for family in GENERATION_ENHANCER_PROMPT_IDS:
            stem = f"PROMPT_ENHANCER_GEN_{family.upper()}_V0"
            assert prompt_ids[family] == f"{stem}4"
            prompt_ids[family] = f"{stem}2"
    return payload


def pre_1090_base_profile_bytes(data: bytes) -> bytes:
    """Reverse decision 1090's three ``prompt_ids`` lines of a base profile; each occurs once."""
    data = _replace_overlay_bytes(data, b"    with_references: enhance\n", b"")
    for family in GENERATION_ENHANCER_PROMPT_IDS:
        line = f"      {family}: PROMPT_ENHANCER_GEN_{family.upper()}_V0"
        data = _replace_overlay_bytes(data, f"{line}4\n".encode(), f"{line}2\n".encode())
    return data


# AUD-040 (1b16bf20) retired these profiles' embedded listener. The current pins
# hash the full resolved settings. The older A1/A2 witnesses use the block below.
# cqual-fix and decision 936 moved all six again (the rate and the reader re-read counts are
# required leaves); the previous pins were 74e6c7a9, 035fa507, 2c9ca1ad, 3176b114, 7504468b and
# ce928d1f (re-pinned from the observed current digests, not derived).
# Decisions 929/930 and b1fix re-pinned all six: the required leaves the two restore helpers below
# remove (``audit_not_applicable_kinds``, ``n.when_count_requirement``, ``count_repair``,
# ``output_failure_capture``, ``prompt_text_record``; the only changes to these profiles) moved each
# digest. Removing them from the current payload gives back the earlier pins e983d491, 8c1bd51a,
# 4dcf89d6, c97918ca, c611dc7d and cea86ce2 in this order (ratchet3 probe, checked per profile).
# negplan RC-6 added ``correction.review.automatic_plural_approval: refuse`` to automatic
# profiles (previous digests for the two automatic entries: 05334c81... and ae4dbc28...).
# T19 added ``requirement_planner.count_reader_failure_capture`` and (for automatic profiles)
# ``correction.review.automatic_count_removal.tie_break_policy: refuse_ambiguous``; stripping
# only those T19 keys via ``restore_pre_t19_count_reader_and_tie_break`` reproduces the pre-T19
# digests below. N5 added ``correction.support_preview.source_selector_box_margin_fraction: 0.1``
# and ``correction.support_preview.source_selector_min_mask_inside_fraction: 0.85``; stripping
# those two keys via ``restore_pre_n5_source_selector_scope`` reproduces the pre-N5 digests below.
PRE_T19_EMBEDDING_LISTENER_RETIREMENT_DIGESTS = {
    "configs/external-vllm-omni-flux2-klein-9b.example.yaml": (
        "549ba946040b2744023f816341636f036bf9c4328ad262a955824bcbe63cd3da"
    ),
    "configs/external-vllm-omni-flux2-klein.example.yaml": (
        "302a1f6c2d9dc5080aff4de3f98a97fdb174991149409b5f3121c719ddcff2fa"
    ),
    "configs/r1-c06-three-route-evaluation.example.yaml": (
        "a644da3a2a6c5064cfff0e1b12a4c06a1eadd480b74c08bbf3f808b81f33bb52"
    ),
    "configs/r1-gemini-planner-e2e.example.yaml": (
        "6ea1f316373e538bde96b60242b29bd8d949b6ed973bd26b55a914d814f4aa2b"
    ),
    "configs/r1-private-flux-evaluation.example.yaml": (
        "6b29d2ef5e774d598f46d8fbfe1aea2aef754cc418f226cc78ea23ee78e831cf"
    ),
    "configs/r1-white-mug-e2e.example.yaml": (
        "d7967fbe529fa3cfcf8049bb6f9666121691da6f924784d5ac660f7ca7ea15d2"
    ),
}
PRE_N5_EMBEDDING_LISTENER_RETIREMENT_DIGESTS = {
    "configs/external-vllm-omni-flux2-klein-9b.example.yaml": (
        "ccb94791e53a1ef595de5a8da463756ed706845d835e9f3b10077c34f81fcf0b"
    ),
    "configs/external-vllm-omni-flux2-klein.example.yaml": (
        "03b9999991b25b73cbbd6fdb9d72898db95340aae96df53ea39cdf89a6f01c13"
    ),
    "configs/r1-c06-three-route-evaluation.example.yaml": (
        "b1cda025df4775f84f05d01ed565c3317f41abb1a1febd54d706bbb20c572b2d"
    ),
    "configs/r1-gemini-planner-e2e.example.yaml": (
        "8ebf456792dbaf1018c6961810a5627eed478269eb12cbaf1b53cb68fc303a27"
    ),
    "configs/r1-private-flux-evaluation.example.yaml": (
        "5553da2ba0523c041382500dbff8a6c9c16fed0c9bdbe2a0d77a65d464f61703"
    ),
    "configs/r1-white-mug-e2e.example.yaml": (
        "33b74f648a01cea2261a33c333f4c78f7ec5d0d2d382a001ca1968e0ed4701f2"
    ),
}
# n7gen1 (decision 994) renamed the prompt-contract keys of every listener and route; the
# pins below predate that (``restore_pre_n7gen1_prompt_contract`` reproduces them exactly,
# checked per profile).
PRE_N7GEN1_EMBEDDING_LISTENER_RETIREMENT_DIGESTS = {
    "configs/external-vllm-omni-flux2-klein-9b.example.yaml": (
        "85f8e2fed0f8f465af617c90cf2e232679198eef0e5fc9dade2ac102c631266c"
    ),
    "configs/external-vllm-omni-flux2-klein.example.yaml": (
        "33aff867f26229d4917b3961628a837f56da251fdd8064260a97b9254a7538bb"
    ),
    "configs/r1-c06-three-route-evaluation.example.yaml": (
        "63b9dea23adb4d7243fb2d0137d2b088f358a2aa69cf6b15d0154e5cf97df6a1"
    ),
    "configs/r1-gemini-planner-e2e.example.yaml": (
        "6fba16028a5a55c620c15819f959f3e984b39ecd3969231566dc8c915cb022f4"
    ),
    "configs/r1-private-flux-evaluation.example.yaml": (
        "8e97cd07244d8b9e6eca65e9b9e10c930acb4c601ecfff873edc987d4c9113c7"
    ),
    "configs/r1-white-mug-e2e.example.yaml": (
        "2b9a0696c3931cb5043bff34187e1699d742e9dd5a52cc6f5503fbee9dec6fea"
    ),
}
EMBEDDING_LISTENER_RETIREMENT_DIGESTS = {
    "configs/external-vllm-omni-flux2-klein-9b.example.yaml": (
        "54002de2e775e0de942f192b6333a3a891c7aba6736f86f70ae613ca93c33d35"
    ),
    "configs/external-vllm-omni-flux2-klein.example.yaml": (
        "103365bdc271954c5fd6969add30650d18f481e5234d26f59ce43cbc980307d0"
    ),
    "configs/r1-c06-three-route-evaluation.example.yaml": (
        "2d2cd2c2b0a82aa1e5dd68ba46e55cc3e1ea02b9c8ff8226c7daf96fbebe2869"
    ),
    "configs/r1-gemini-planner-e2e.example.yaml": (
        "4fb6615535e02dc588971e0a11c3491a1c5d1375702a876e322ae1ac5acf1727"
    ),
    "configs/r1-private-flux-evaluation.example.yaml": (
        "da9e13a582d76f66a1128e8bc50548a9b8bc3d7121bbaed47e3fe0f1dcdd037b"
    ),
    "configs/r1-white-mug-e2e.example.yaml": (
        "2955c98c58b2c2086904dc4ccf117e77a5022c7227d4a20afa0aa21d89954200"
    ),
}


def _restore_pre_embedding_listener_retirement(payload: dict[str, Any], profile: str) -> None:
    if profile not in EMBEDDING_LISTENER_RETIREMENT_DIGESTS:
        return
    # Values from the six identical blocks at 1b16bf20^, in the canonical profile dump.
    active = {
        "bind_host": "127.0.0.1",
        "port": 8093,
        "default_input_kind": "query",
        "max_request_bytes": 2097152,
        "max_response_bytes": 4194304,
        "max_concurrent_requests": 4,
        "request_timeout_seconds": 65.0,
        "cleanup_timeout_seconds": 5.0,
        "server_backlog": 128,
        "keep_alive_timeout_seconds": 5,
        "server_graceful_shutdown_seconds": 10,
        "access_log_enabled": True,
        "proxy_headers_enabled": False,
        "tls": {
            "mode": "none",
            "certificate_file": None,
            "private_key_file": None,
            "trusted_proxy_addresses": [],
        },
        "server_header_enabled": False,
    }
    shared = {"allow_remote_bind": False, "inbound_api_key_file": None}
    assert payload["knowledge"]["embedding_service"] == dict.fromkeys(active) | shared | {
        "enabled": False
    }
    payload["knowledge"]["embedding_service"] = active | shared | {"enabled": True}


def drop_post_pin_keys(payload: dict[str, Any]) -> dict[str, Any]:
    """Remove the keys of ``POST_PIN_ADDED_KEY_PATHS`` that a historical dump never carried."""
    for path in POST_PIN_ADDED_KEY_PATHS:
        node: Any = payload
        for part in path[:-1]:
            node = node.get(part) if isinstance(node, dict) else None
        if isinstance(node, dict):
            node.pop(path[-1], None)
    return payload


def restore_pre_v16_planner_settings(payload: dict[str, Any]) -> None:
    """Remove the two required declarations added by f38208ca to legacy planner profiles."""
    planner = payload["requirement_planner"]
    assert planner["wire_revision"] == "v15"
    assert planner["count_verdict"] == {"route": "none"}
    del planner["wire_revision"], planner["count_verdict"]


def restore_pre_672_candidate_check(
    payload: dict[str, Any], *, previous_claude_cap: int | None = None
) -> dict[str, Any]:
    """Restore the approved mode and, when applicable, a changed effective Claude cap."""
    count = payload.get("count_verification")
    if (
        count is not None
        and (qualification := count.get("qualification")) is not None
        and qualification.get("report_path") is None
    ):
        # C4a made the former implicit null explicit; historical dumps omitted it.
        qualification.pop("report_path", None)
    restore_pre_v16_planner_settings(payload)
    drop_post_pin_keys(payload)
    # cqual-fix (min_attested_positive_rate) and decision 936 (reader re-read counts).
    restore_pre_cqual_rate(payload)
    restore_pre_936_reread_leaves(payload)
    restore_pre_plretry_fresh_leaf(payload)
    restore_pre_1083_leaves(payload)
    restore_pre_1090_enhancer_prompt_ids(payload)
    merged = payload["merged_vlm"]
    assert merged["candidate_check"] == "structured_then_vlm"
    merged["candidate_check"] = "structured_only"
    if previous_claude_cap is not None:
        budget = payload["claude"]["escalation"]["budget"]
        assert budget["max_calls_per_job"] == 5
        budget["max_calls_per_job"] = previous_claude_cap
    return payload


def restore_pre_676_attesters(payload: dict[str, Any]) -> None:
    """Replay the originally local-only attestation policy of the Haiku arm."""
    verification = payload["verification"]
    assert verification["attesting_providers"] == ["local", "claude"]
    verification["attesting_providers"] = ["local"]


def _restore_pre_n7gen1_node(node: Any) -> None:
    if isinstance(node, list):
        for item in node:
            _restore_pre_n7gen1_node(item)
        return
    if not isinstance(node, dict):
        return
    if "prompt_contract" in node and ("prompt_projections" in node or "prompt_projection" in node):
        # In place: the old fields sat at the generic fields' positions (dumps are order-keyed).
        contract = node["prompt_contract"]
        projections = node.get("prompt_projections")
        family = None if contract is None else contract["model_family"]
        flux_block = None
        qwen_block = None
        if family == FLUX_MODEL_FAMILY:
            pin = contract["tokenizer"]
            flux_block = {
                "max_tokens": contract["max_prompt_tokens"],
                "repository": pin["repository"],
                "revision": pin["revision"],
                "manifest_sha256": pin["manifest_sha256"],
                "files": pin["files"],
                "chat_template_revision": contract["template_revision"],
            }
        elif family == QWEN_MODEL_FAMILY:
            pin = contract["tokenizer"]
            assert contract["tokenizer"]["files"], "a Qwen contract records its processor files"
            qwen_block = {
                "processor_repository": pin["repository"],
                "processor_revision": pin["revision"],
                "processor_manifest_sha256": pin["manifest_sha256"],
                "processor_files_sha256": QWEN_PROCESSOR_FILES_SHA256,
                "algorithm_revision": contract["template_revision"],
                "max_prompt_tokens": contract["max_prompt_tokens"],
                "condition_resolution": contract.get("condition_resolution"),
            }
            if "condition_size_policy" in contract:
                # The old dump omitted the default policy, exactly as the generic dump does.
                qwen_block["condition_size_policy"] = contract["condition_size_policy"]
            image = node.get("qwen_image")
            if isinstance(image, dict):
                image["max_prompt_tokens"] = contract["max_prompt_tokens"]
        entries: list[tuple[str, Any]] = []
        for key, value in node.items():
            if key == "prompt_contract":
                entries += [
                    ("flux_prompt_contract", flux_block),
                    ("qwen_prompt_contract", qwen_block),
                ]
            elif key == "prompt_projections":
                # Only a FLUX listener advertised projections before n7gen1.
                entries.append(
                    ("flux_prompt_projections", projections if family == FLUX_MODEL_FAMILY else [])
                )
            else:
                entries.append((key, value))
        node.clear()
        node.update(entries)
    for value in list(node.values()):
        _restore_pre_n7gen1_node(value)


def restore_pre_n7gen1_prompt_contract(payload: dict[str, Any]) -> dict[str, Any]:
    """Rewrite the one generic ``prompt_contract`` back to the per-family keys of a dump.

    n7gen1 (decision 994) replaced ``flux_prompt_contract``/``qwen_prompt_contract``/
    ``flux_prompt_projections`` and ``qwen_image.max_prompt_tokens`` by ``prompt_contract`` and
    ``prompt_projections``; pins that predate it hash the old shape, so every historical chain
    starts here. It starts with the decision-1011 restore, which puts the planner chain back.
    """
    restore_pre_1011_planner_backend(payload)
    _restore_pre_n7gen1_node(payload)
    return payload


# Decision 1011 (T3) replaced the planner chain, its Gemini fallback, the Claude
# ``planner_fallback`` role and the planner escalation role with the ``vlm_backends`` and
# ``vlm_role_backends`` blocks and the leaves ``requirement_planner.planner_provider_id``,
# ``local_attempts`` and ``gemini_planner``.
# Every committed profile that ran the single local planner declared the chain below and the
# disabled Gemini fallback and Claude switches below, so a pin that predates 1011 omits only these.
PRE_1011_GEMINI_FALLBACK = {
    "enabled": False,
    "model": "gemini-3.1-flash-lite",
    "transport_retries": 0,
    "repair_attempts": 0,
    "sampling_temperature": None,
    "response_format_mode": "provider_json_schema",
    "max_output_tokens": 8192,
    "trust_env": False,
}


def _replace_key_in_place(
    node: dict[str, Any], replacements: dict[str, tuple[str, Any] | None]
) -> None:
    """Swap or drop keys of ``node`` keeping every other key at its position."""
    entries: list[tuple[str, Any]] = []
    for key, value in node.items():
        if key not in replacements:
            entries.append((key, value))
            continue
        replacement = replacements[key]
        if replacement is not None:
            entries.append(replacement)
    node.clear()
    node.update(entries)


def restore_pre_store_pages(payload: dict[str, Any]) -> dict[str, Any]:
    """Reverse T17's committed scan and artifact settings for historical profile pins.

    Reverse the editor media, queue, restoration and mask settings that followed T17 first.
    """
    restore_pre_t64(payload)
    restore_pre_t59(payload)
    restore_pre_t58(payload)
    _restore_pre_t6_generation_mask(payload)
    knowledge = payload.get("knowledge")
    if knowledge is not None:
        store = knowledge["store"]
        if "scan_page_rows" in store:
            assert store.pop("scan_page_rows") == 256
            assert store.pop("scan_page_bytes") == 8388608
            assert store.pop("scan_timeout_seconds") == 120.0
            assert knowledge["index"].pop("max_snapshot_file_bytes") == 1073741824
    return payload


def restore_pre_1011_planner_backend(payload: dict[str, Any]) -> dict[str, Any]:
    """Put the pre-1011 planner chain, Gemini fallback and Claude planner switches back.

    A payload without the new planner leaves (a historical authorization body, a legacy dump) is
    returned unchanged. Only the shapes the committed profiles used are restorable: a local
    planner (``chain`` of one ``local_vlm`` member with its attempts, the fallback off) and the
    former Gemini fallback of ``r1-gemini-planner-e2e`` (``local_vlm`` twice then ``gemini``, the
    fallback on). Anything else fails loudly rather than guessing.
    """
    restore_pre_store_pages(payload)
    # Decision 1040 added one required switch after these identities were frozen.
    # Legacy authorization dumps and a second projection lack this leaf.
    pipeline = payload.get("generation_pipeline")
    # Decision 1050 added two more switches after 1040; every committed profile keeps them off.
    for leaf in (
        "dispatch_original_on_local_planner_schema_rejection",
        "dispatch_original_on_planner_unavailable",
    ):
        if isinstance(pipeline, dict) and leaf in pipeline:
            assert pipeline.pop(leaf) is False
    if isinstance(pipeline, dict) and "dispatch_original_on_planner_schema_rejection" in pipeline:
        assert pipeline.pop("dispatch_original_on_planner_schema_rejection") is True
    planner = payload.get("requirement_planner")
    if isinstance(planner, dict) and "planner_provider_id" in planner:
        provider = planner["planner_provider_id"]
        attempts = planner["local_attempts"]
        gemini = planner["gemini_planner"]
        if provider == "local":
            assert gemini is None and isinstance(attempts, int)
            chain = [{"member": "local_vlm", "attempts": attempts}]
            fallback = dict(PRE_1011_GEMINI_FALLBACK)
            if payload.get("profile") == "r1_gemini_planner_e2e":
                # Restore only this profile's historical second member for pre-1011 pins.
                assert attempts == 2
                chain.append({"member": "gemini", "attempts": None})
                fallback.update(enabled=True, response_format_mode="prompt_only")
        else:
            assert provider == "gemini" and attempts is None and isinstance(gemini, dict)
            chain = [
                {"member": "local_vlm", "attempts": 2},
                {"member": "gemini", "attempts": None},
            ]
            fallback = {"enabled": True, **gemini}
        _replace_key_in_place(
            planner,
            {
                "planner_provider_id": ("chain", chain),
                "local_attempts": None,
                "gemini_planner": ("gemini_fallback", fallback),
            },
        )
    payload.pop("vlm_backends", None)
    payload.pop("vlm_role_backends", None)
    claude = payload.get("claude")
    # EDITSCHEMA-1: historical profile digests predate the required Claude wire budget.
    if isinstance(claude, dict) and "max_optional_parameters_per_object" in claude:
        assert claude.pop("max_optional_parameters_per_object") == 12
    if isinstance(claude, dict) and "planner_fallback" not in claude.get(
        "roles", {"planner_fallback": 1}
    ):
        roles = claude["roles"]
        entries = []
        for key, value in roles.items():
            entries.append((key, value))
            if key == "planner_primary":
                entries.append(("planner_fallback", {"enabled": False}))
        roles.clear()
        roles.update(entries)
        escalation_roles = claude["escalation"]["roles"]
        assert "planner" not in escalation_roles
        kept = list(escalation_roles.items())
        escalation_roles.clear()
        escalation_roles["planner"] = {"enabled": False}
        escalation_roles.update(kept)
    restore_pre_1011_t4_escalation(payload)
    return payload


def _insert_keys(
    node: dict[str, Any], before: str | None, after: str | None, items: list[tuple[str, Any]]
) -> None:
    """Insert ``items`` before key ``before`` (or after key ``after``), else at the end."""
    entries = list(node.items())
    position = len(entries)
    for index, (key, _) in enumerate(entries):
        if before is not None and key == before:
            position = index
            break
        if after is not None and key == after:
            position = index + 1
            break
    entries[position:position] = items
    node.clear()
    node.update(entries)


def restore_pre_1011_t4_escalation(payload: dict[str, Any]) -> dict[str, Any]:
    """Put back the decision-236 escalation keys and the ledger-recheck switch that T4 removed.

    Every committed profile carried the retired roles off, the ``triggers`` block and the
    ``claude_ledger_recheck`` switch off, except the 8 GB generation profiles whose per-request
    trigger was on with one repair attempt. Keys return at their old positions (ordered dumps are
    hashed); a payload without a Claude escalation block is returned unchanged.
    """
    off = {"enabled": False}
    claude = payload.get("claude")
    if isinstance(claude, dict) and isinstance(claude.get("escalation"), dict):
        escalation = claude["escalation"]
        roles = escalation.get("roles")
        if isinstance(roles, dict) and "verification" not in roles:
            _insert_keys(
                roles,
                "count",
                None,
                [("prompt_enhancement", dict(off)), ("verification", dict(off))],
            )
            _insert_keys(
                roles, None, "count", [("concept_card", dict(off)), ("merged_vlm", dict(off))]
            )
            _insert_keys(roles, None, "merged_vlm_primary", [("audit", dict(off))])
        if "triggers" not in escalation:
            admission = (payload.get("generation_pipeline") or {}).get("admission") or {}
            share_8gb = admission.get("default_allow_cloud") is True
            triggers = {
                "per_request": {"enabled": share_8gb, "repair_attempts": int(share_8gb)},
                "failure_rate_window": {
                    "enabled": False,
                    "window_jobs": 10,
                    "failure_threshold": 0.5,
                    "cooldown_jobs": 10,
                },
            }
            _insert_keys(escalation, "budget", None, [("triggers", triggers)])
    pipeline = payload.get("generation_pipeline")
    if isinstance(pipeline, dict) and isinstance(pipeline.get("enhancement"), dict):
        enhancement = pipeline["enhancement"]
        if "claude_ledger_recheck" not in enhancement:
            _insert_keys(enhancement, None, "ledger_check", [("claude_ledger_recheck", False)])
    return payload


def pre_n7gen1_authorization(data: bytes) -> bytes:
    """Canonical authorization bytes with the per-family prompt-contract keys of before n7gen1."""
    import json

    payload = restore_pre_n7gen1_prompt_contract(json.loads(data))
    return json.dumps(
        payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode()


def _old_prompt_contract_lines(contract: dict[str, Any], indent: str) -> list[str]:
    """The pre-n7gen1 per-family block text for one generic contract (same key order)."""
    pin = contract["tokenizer"]
    if contract["model_family"] == FLUX_MODEL_FAMILY:
        lines = [
            f"{indent}flux_prompt_contract:",
            f"{indent}  max_tokens: {contract['max_prompt_tokens']}",
            f"{indent}  repository: {pin['repository']}",
            f"{indent}  revision: {pin['revision']}",
            f"{indent}  manifest_sha256: {pin['manifest_sha256']}",
            f"{indent}  files:",
        ]
        lines += [f"{indent}    {name}: {digest}" for name, digest in pin["files"].items()]
        lines.append(f"{indent}  chat_template_revision: {contract['template_revision']}")
        return lines
    assert contract["model_family"] == QWEN_MODEL_FAMILY
    lines = [
        f"{indent}qwen_prompt_contract:",
        f"{indent}  processor_repository: {pin['repository']}",
        f"{indent}  processor_revision: {pin['revision']}",
        f"{indent}  processor_manifest_sha256: {pin['manifest_sha256']}",
        f"{indent}  processor_files_sha256: {QWEN_PROCESSOR_FILES_SHA256}",
        f"{indent}  algorithm_revision: {contract['template_revision']}",
        f"{indent}  max_prompt_tokens: {contract['max_prompt_tokens']}",
    ]
    for key in ("condition_resolution", "condition_size_policy"):
        if key in contract:
            lines.append(f"{indent}  {key}: {contract[key]}")
    return lines


def pre_n7gen1_base_profile_bytes(data: bytes) -> bytes:
    """Reverse n7gen1's byte edit of a committed profile (generic ``prompt_contract`` block).

    Every generic block becomes the per-family block it replaced, ``prompt_projections`` becomes
    ``flux_prompt_projections`` (a Qwen listener's line is dropped) and the Qwen backend's own
    ``max_prompt_tokens`` returns. Nothing else is touched, so any other byte change moves the pin.
    """
    import yaml

    data = pre_t58_base_profile_bytes(_pre_t59_base_profile_bytes(data)).replace(
        b"  request_images:\n"
        b"    edit_source_long_side: null\n"
        b'    reference_as_canvas: "off"\n'
        b"    canvas_roles: []\n"
        b"    outside_user_mask_change: deliver_unverified\n",
        b'  request_images: {edit_source_long_side: null, reference_as_canvas: "off", '
        b"canvas_roles: []}\n",
    )
    lines = data.decode("utf-8").split("\n")
    out: list[str] = []
    qwen_limit: int | None = None
    index = 0
    last_family: str | None = None
    while index < len(lines):
        line = lines[index]
        stripped = line.lstrip(" ")
        indent = line[: len(line) - len(stripped)]
        if stripped == "prompt_contract:":
            end = index + 1
            while end < len(lines) and (
                lines[end].startswith(indent + " ") or not lines[end].strip()
            ):
                end += 1
            body = "\n".join(lines[index + 1 : end])
            contract = yaml.safe_load(body)
            last_family = contract["model_family"]
            if last_family == QWEN_MODEL_FAMILY:
                qwen_limit = contract["max_prompt_tokens"]
            out.extend(_old_prompt_contract_lines(contract, indent))
            index = end
            continue
        if stripped.startswith("prompt_projections:"):
            if last_family == FLUX_MODEL_FAMILY:
                out.append(f"{indent}flux_{stripped}")
            index += 1
            continue
        out.append(line)
        if stripped == "use_kv_cache: false" and qwen_limit is not None:
            out.append(f"{indent}max_prompt_tokens: {qwen_limit}")
        index += 1
    return "\n".join(out).encode("utf-8")


def pre_candidate_check_profile_payload(settings: RuntimeSettings, profile: str) -> dict[str, Any]:
    """Project a standalone profile onto the identity before the candidate-check edit."""
    payload = restore_pre_n7gen1_prompt_contract(runtime_settings_identity_payload(settings))
    _restore_pre_embedding_listener_retirement(payload, profile)
    restore_pre_929_930_count_leaves(payload)
    restore_pre_b1fix_capture_leaves(payload)
    restore_pre_945_second_look(payload)
    return restore_pre_672_candidate_check(restore_pre_755(restore_pre_760(payload)))


def restore_pre_760(payload: dict[str, Any]) -> dict[str, Any]:
    """Remove the two declared-off OCR leaves from a historical identity payload."""
    generation = payload.get("generation_pipeline")
    if generation is not None:
        enhancement = generation["enhancement"]
        assert enhancement["reference_text_check"] is False
        assert enhancement["reference_text_min_span_bytes"] is None
        del enhancement["reference_text_check"], enhancement["reference_text_min_span_bytes"]
    return payload


def restore_pre_755(payload: dict[str, Any]) -> dict[str, Any]:
    """Reverse decision 755's role-inference row and local rewrite bound in place.

    Named-limit fields remain bound because these historical profiles carry no named window.
    """
    claude = payload.get("claude")
    if isinstance(claude, dict):
        rows = claude["role_inference"]
        assert rows["prompt_enhancement_primary"] == {
            "thinking_mode": "adaptive",
            "thinking_budget_tokens": None,
            "thinking_display": "omitted",
            "effort": None,
        }
        del rows["prompt_enhancement_primary"]
        named = claude["ledger"].get("named_escalation_role_limits")
        assert named is None, "a pinned payload with a named window needs its own witness"
    vlm = payload.get("vlm")
    if vlm is not None:
        enhancement = vlm["enhancement"]
        if "rewrite_max_output_tokens" in enhancement:
            assert enhancement["rewrite_max_output_tokens"] == 1024
            del enhancement["rewrite_max_output_tokens"]
    return payload


def _replace_overlay_bytes(data: bytes, current: bytes, historical: bytes) -> bytes:
    assert data.count(current) == 1, current
    return data.replace(current, historical)


# fix1007b (audit 1006/1007, decision 589) added this required table under top-level
# ``correction:``; the identity projection omits it, a full ``model_dump`` carries it.
DECLARED_KIND_KEYS_1007 = {
    "entity": "entity",
    "object": "entity",
    "subject": "entity",
    "attribute": "attribute",
    "detail": "attribute",
    "count": "count",
    "identity": "identity",
    "relation": "relation",
    "event": "event",
    "action": "event",
    "global": "global",
    "scene": "global",
    "context": "global",
    "negative": "negative",
    "negation": "negative",
    "forbidden": "negative",
}
_DECLARED_KIND_KEYS_BYTES = (
    b"  # Decision 589: structural key names that declare a requirement kind in tag, JSON and XML\n"
    b"  # prompts (case-folded name -> requirement kind). Required; bound for prompt "
    b"segmentation.\n"
    b"  declared_kind_keys:\n"
    + b"".join(f"    {key}: {kind}\n".encode() for key, kind in DECLARED_KIND_KEYS_1007.items())
)
_TRANSPORT_RETRIES_BYTES = (
    b"  # Edf1008: further attempts after an unclassified transport failure.\n"
    b"  transport_error_retries: 1\n"
)


def restore_pre_1007_declared_kind_keys(payload: dict[str, Any]) -> dict[str, Any]:
    """Remove the required ``correction.declared_kind_keys`` table fix1007b added to a full dump."""
    assert payload["correction"].pop("declared_kind_keys") == DECLARED_KIND_KEYS_1007
    return payload


def pre_1011_t4_base_profile_bytes(data: bytes) -> bytes:
    """Reverse decision 1011 (T4) on the two 8 GB generation base profiles, byte for byte.

    T4 removed the decision-236 escalation roles and triggers, and the ledger-recheck switch; the
    reversal runs before the T3 reversal because T4 is the newer change.
    """

    data = _replace_overlay_bytes(
        data,
        b"    ledger_check: additive  # strict (R-187) | additive (R-226: non-mandatory details "
        b"allowed)\n    prompt_ids:",
        b"    ledger_check: additive  # strict (R-187) | additive (R-226: non-mandatory details "
        b"allowed)\n"
        b"    claude_ledger_recheck: false  # decision 547: true = one Claude candidate-ledger "
        b"call per job when the local one is untrusted; needs "
        b"claude.escalation.roles.prompt_enhancement\n"
        b"    prompt_ids:",
    )
    data = _replace_overlay_bytes(
        data,
        b"    roles:\n      # R-256 primary Claude count route",
        b"    roles:\n"
        b"      prompt_enhancement:\n        enabled: false\n"
        b"      verification:\n        enabled: false\n"
        b"      # R-256 primary Claude count route",
    )
    data = _replace_overlay_bytes(
        data,
        b"      count:\n        enabled: false\n      # Decision 412: the primary Haiku VLM arm",
        b"      count:\n        enabled: false\n"
        b"      # Haiku cards for failed local concept cards (R3-CONCEPT-RETRIEVAL evaluation "
        b"runner).\n"
        b"      concept_card:\n        enabled: false\n"
        b"      # R3-MERGED-VLM M4: Haiku escalation of the merged VLM step; needs merged_vlm.mode "
        b'"on"\n'
        b"      # (and then the planner and prompt_enhancement roles off). Off here.\n"
        b"      merged_vlm:\n        enabled: false\n"
        b"      # Decision 412: the primary Haiku VLM arm",
    )
    return _replace_overlay_bytes(
        data,
        b"      merged_vlm_primary:\n        enabled: false\n    budget:\n",
        b"      merged_vlm_primary:\n        enabled: false\n"
        b"      audit:\n        enabled: false\n"
        b"    triggers:\n"
        b"      per_request:\n        enabled: true\n"
        b"        # 0 or 1 strict Claude repair after an untrusted escalated reply (R-246, "
        b"decision 296b).\n"
        b"        repair_attempts: 1\n"
        b"      failure_rate_window:\n        enabled: false\n"
        b"        window_jobs: 10\n        failure_threshold: 0.5\n        cooldown_jobs: 10\n"
        b"    budget:\n",
    )


# Decision 1052 added four off keys to the decision-1048 block and decisions 1065 and 1066 three
# more; all leave together.
_GENERATION_DISPATCH_BYTES = (
    b"    # Decision 1052: the same dispatch for a generation-API edit. In order: allow that leg\n"
    b"    # (needs unplanned_with_user_scope); allow it without an edit_scope in the request "
    b"(scope\n"
    b"    # recorded as implied); after a violation the plan lacks; deliver the edit, not the "
    b"source,\n"
    b"    # when both have the same label.\n"
    b"    unplanned_from_generation: false\n"
    b"    implied_whole_image_scope: false\n"
    b"    after_unplanned_violation: false\n"
    b"    deliver_unplanned_edit: false\n"
    b"    # Decisions 1065, 1066: path B also takes, in order: a target the audit could not "
    b"observe; a\n"
    b"    # request with an enhanced prompt or user selections (recorded, never sent); a "
    b"generation-API\n"
    b"    # edit whose planner reply is unusable (needs unplanned_from_generation).\n"
    b"    after_unobserved_target: false\n"
    b"    carry_unsent_inputs: false\n"
    b"    after_unusable_planner_reply: false\n"
)


def pre_1064_base_profile_bytes(data: bytes) -> bytes:
    """Reverse decision 1064: the ``correction.editor_text`` block at its earlier-text values.

    With the decision-1065/1066 keys, which leave with the 1048 block, the newest change of the
    8 GB base chain: reverse both before every older reversal. The two byte ranges do not overlap;
    this one is applied first.
    """

    return _replace_overlay_bytes(
        data,
        b"  # Decision 1064: the text sent to an editor. form: checklist (the plan's rows) or "
        b"direct (the\n"
        b"  # user's own sentence first, for an edit job one call performs whole or an edit sent "
        b"without\n"
        b"  # a plan; needs the key below and a route with a direct form). "
        b"exclude_changed_from_keep: true\n"
        b"  # leaves what the edit changes, and repeated lines, out of the keep list. Committed "
        b"values are\n"
        b"  # the earlier text.\n"
        b"  editor_text:\n"
        b"    form: checklist\n"
        b"    exclude_changed_from_keep: false\n",
        b"",
    )


def pre_1048_base_profile_bytes(data: bytes) -> bytes:
    """Reverse decision 1048 (T1): the off ``correction.planning_dispatch`` block, byte for byte.

    The block also holds the keys of decisions 1052, 1065 and 1066. Reverse it right after
    ``pre_1064_base_profile_bytes``, before every older reversal.
    """

    return _replace_overlay_bytes(
        data,
        b"  best_effort_edit:\n    enabled: true\n"
        b"  # Decision 1048: an automatic edit stopped in planning may reach the editor once, "
        b"unverified\n"
        b"  # (G40). Path A: a trusted plan stopped only by open questions. Path B: no plan, "
        b"scoped by the\n"
        b"  # user's mask or a request-level global grant. Off in every committed profile.\n"
        b"  planning_dispatch:\n"
        b"    after_open_questions: false\n"
        b"    unplanned_with_user_scope: false\n" + _GENERATION_DISPATCH_BYTES,
        b"  best_effort_edit:\n    enabled: true\n",
    )


def pre_1011_base_profile_bytes(data: bytes) -> bytes:
    """Reverse decision 1011 (T3) on the two 8 GB generation base profiles, byte for byte.

    The newest change of that chain: reverse it before every older reversal. Four blocks moved: the
    planner ``chain`` and ``gemini_fallback`` became ``local_attempts``, ``gemini_planner`` and the
    role-binding blocks, and the retired decision-236 escalation keys left the Claude block (which
    is then off, because the planner escalation was its only enabled role).
    """

    # Decision 1050 first (the newest change), then decision 1040.
    data = _replace_overlay_bytes(
        data,
        b"  dispatch_original_on_planner_schema_rejection: true\n"
        b"  dispatch_original_on_local_planner_schema_rejection: false\n"
        b"  dispatch_original_on_planner_unavailable: false\n",
        b"  dispatch_original_on_planner_schema_rejection: true\n",
    )
    data = _replace_overlay_bytes(
        data,
        b"generation_pipeline:\n  dispatch_original_on_planner_schema_rejection: true\n",
        b"generation_pipeline:\n",
    )
    data = pre_1011_t4_base_profile_bytes(data)
    planner_new = (
        b"  local_attempts: 2\n"
        b"  gemini_planner: null\n"
        b"# Decision 1011: named backends and one backend per used role (no fallback, no default). "
        b"The\n"
        b"# decision-236 planner escalation to Claude is retired, so this profile runs the local "
        b"planner only.\n"
        b"vlm_backends:\n"
        b"  local_vlm:\n"
        b"    provider: local\n"
        b"    model_id: qwen35-2b\n"
        b"    connection: vision\n"
        b"    capabilities:\n"
        b"      image_input: true\n"
        b"      structured_output: json_schema\n"
        b"      max_images: 4\n"
        b"vlm_role_backends:\n"
        b"  edit_planner: local_vlm\n"
        b"  audit: local_vlm\n"
        b"  edit_verifier: local_vlm\n"
        b"  count: local_vlm\n"
        b"  sam_concept: local_vlm\n"
    )
    planner_old = (
        b"  chain:\n"
        b"    - member: local_vlm\n"
        b"      attempts: 2\n"
        b"    - member: claude_escalation\n"
        b"  gemini_fallback:\n"
        b"    enabled: false\n"
        b"    trust_env: false\n"
        b"    model: gemini-3.1-flash-lite\n"
        b"    repair_attempts: 0\n"
        b"    transport_retries: 0\n"
        b"    sampling_temperature: null\n"
        b"    response_format_mode: provider_json_schema\n"
        b"    max_output_tokens: 8192\n"
    )
    data = _replace_overlay_bytes(data, planner_new, planner_old)
    data = _replace_overlay_bytes(
        data,
        b"claude:\n"
        b"  # Off: the only Claude role this profile ever enabled was the retired decision-236 "
        b"planner\n"
        b"  # escalation (decision 1011); no remaining role is enabled.\n"
        b"  enabled: false\n",
        b"claude:\n  enabled: true\n",
    )
    data = _replace_overlay_bytes(
        data,
        b"      max_fresh_attempts_after_unusable_reply: 0\n    audit:\n",
        b"      max_fresh_attempts_after_unusable_reply: 0\n"
        b"    planner_fallback:\n      enabled: false\n    audit:\n",
    )
    return _replace_overlay_bytes(
        data,
        b"  escalation:\n    enabled: false\n    model_id: claude-haiku-5-5\n    roles:\n"
        b"      prompt_enhancement:\n",
        b"  escalation:\n    enabled: true\n    model_id: claude-haiku-5-5\n    roles:\n"
        b"      planner:\n        enabled: true\n      prompt_enhancement:\n",
    )


def pre_1007_1008_base_profile_bytes(data: bytes) -> bytes:
    """Reverse the two byte blocks fix1007b and edf1008 added to a base profile (once each).

    The newest changes of the 8 GB base chain: reverse them before every older reversal.
    """
    data = _replace_overlay_bytes(data, _DECLARED_KIND_KEYS_BYTES, b"")
    return _replace_overlay_bytes(data, _TRANSPORT_RETRIES_BYTES, b"")


AUD009_MARK_INVENTORY_LINES = (
    b'    mode: "off"\n'
    b"    # Decision 840: the non-text mark inventory, off by default.\n"
    b"    mark_inventory:\n"
    b"      enabled: false\n"
)


def restore_pre_aud009_mark_inventory(payload: dict[str, Any]) -> dict[str, Any]:
    """Remove the disabled ``mark_inventory`` leaf aud009 (decision 840) added to a dump."""
    marks = payload["correction"]["source_marks"]
    assert marks.pop("mark_inventory") == {"enabled": False}
    return payload


def restore_pre_929_930_count_leaves(payload: dict[str, Any]) -> dict[str, Any]:
    """Remove the required leaves decisions 929 and 930 added to a dump, checking each value.

    ``generation_pipeline.n.when_count_requirement`` (2), ``generation_pipeline.correction.
    count_repair`` (on exactly where the correction stage is on, one round, ``count_only``) and
    ``requirement_planner.audit_not_applicable_kinds`` (the four kinds that can be non-visual).
    """
    pipeline = payload.get("generation_pipeline")
    if pipeline is not None:
        assert pipeline["n"].pop("when_count_requirement") == 2
        correction = pipeline.get("correction")
        if correction is not None:
            assert correction.pop("attested_removal") == {"route": "sam_mask"}
            repair = correction.pop("count_repair")
            assert (repair["max_rounds"], repair["trigger"]) == (1, "count_only")
            assert repair["enabled"] is (correction["mode"] == "after_generation")
    planner = payload.get("requirement_planner")
    if planner is not None:
        kinds = planner.pop("audit_not_applicable_kinds")
        assert kinds == ["attribute", "identity", "event", "global"]
    return payload


def restore_pre_b1fix_capture_leaves(payload: dict[str, Any]) -> dict[str, Any]:
    """Remove the two required opt-in leaves b1fix added to a dump, checking each is off.

    ``verification.output_failure_capture`` (and the same block of
    ``generation_pipeline.named_claude_verification`` when a profile has one) and
    ``generation_pipeline.prompt_text_record``: every committed profile declares them
    ``enabled: false``, so a pin that predates b1fix omits only their presence.
    """
    verification = payload.get("verification")
    if verification is not None:
        assert verification.pop("output_failure_capture")["enabled"] is False
        # Edf1008 added the required ``verification.transport_error_retries`` (committed 1); every
        # pin that predates b1fix predates it too, so this one restore serves all of those chains.
        assert verification.pop("transport_error_retries") == 1
    pipeline = payload.get("generation_pipeline")
    if pipeline is not None:
        assert pipeline.pop("prompt_text_record")["enabled"] is False
        named = pipeline.get("named_claude_verification")
        if named is not None:
            assert named.pop("output_failure_capture")["enabled"] is False
    return payload


def restore_pre_945_second_look(payload: dict[str, Any]) -> dict[str, Any]:
    """Remove the required ``reference_verification.second_look`` block decision 945 added.

    Every committed profile declares it ``mode: off`` (the live keys sit in ignored local
    profiles), so a pin that predates it omits only its presence.
    """
    pipeline = payload.get("generation_pipeline")
    if pipeline is not None:
        verification = pipeline["retrieval"]["reference_verification"]
        assert verification.pop("second_look")["mode"] == "off"
    # Decisions 950, RC-6, T19, 973, and N5 came after 945, so pins predating 945 predate them too.
    return restore_pre_n5_source_selector_scope(
        restore_pre_973_mask_dilation_scope(
            restore_pre_t19_count_reader_and_tie_break(
                restore_pre_rc6_plural_approval(restore_pre_950_identity_judge(payload))
            )
        )
    )


_COMMITTED_SOURCE_SELECTOR_BOX_MARGIN_FRACTION = 0.1
_COMMITTED_SOURCE_SELECTOR_MIN_MASK_INSIDE_FRACTION = 0.85


def restore_pre_n5_source_selector_scope(payload: dict[str, Any]) -> dict[str, Any]:
    """Remove N5 ``support_preview`` source-selector scope thresholds before pin checks."""
    correction = payload.get("correction")
    preview = correction.get("support_preview") if isinstance(correction, dict) else None
    if isinstance(preview, dict):
        if "source_selector_box_margin_fraction" in preview:
            assert (
                preview.pop("source_selector_box_margin_fraction")
                == _COMMITTED_SOURCE_SELECTOR_BOX_MARGIN_FRACTION
            )
        if "source_selector_min_mask_inside_fraction" in preview:
            assert (
                preview.pop("source_selector_min_mask_inside_fraction")
                == _COMMITTED_SOURCE_SELECTOR_MIN_MASK_INSIDE_FRACTION
            )
    return payload


def restore_pre_973_mask_dilation_scope(payload: dict[str, Any]) -> dict[str, Any]:
    """Remove the required ``mask_dilation_scope`` key decision 973 added."""
    correction = payload.get("correction")
    if correction is not None:
        preservation = correction.get("preservation")
        if preservation is not None:
            for route in preservation.values():
                # ``runtime_settings_identity_payload`` omits ``"all"`` already; raw
                # ``RuntimeSettings.model_dump`` payloads in stack pin tests keep it.
                if "mask_dilation_scope" in route:
                    assert route.pop("mask_dilation_scope") == "all"
    return payload


_COMMITTED_COUNT_READER_FAILURE_CAPTURE = {
    "enabled": False,
    "directory": "./runs/count-reader-failures",
    "max_bytes": 262144,
}


def restore_pre_t19_count_reader_and_tie_break(payload: dict[str, Any]) -> dict[str, Any]:
    """Remove T19 committed defaults before comparing against pre-T19 pins.

    Asserts the committed values (``count_reader_failure_capture`` off and
    ``automatic_count_removal.tie_break_policy == "refuse_ambiguous"``) before
    popping them so unexpected drift still fails.
    """
    planner = payload.get("requirement_planner")
    if isinstance(planner, dict) and "count_reader_failure_capture" in planner:
        assert (
            planner.pop("count_reader_failure_capture") == _COMMITTED_COUNT_READER_FAILURE_CAPTURE
        )
    correction = payload.get("correction")
    review = correction.get("review") if isinstance(correction, dict) else None
    removal = review.get("automatic_count_removal") if isinstance(review, dict) else None
    if isinstance(removal, dict) and "tie_break_policy" in removal:
        assert removal.pop("tie_break_policy") == "refuse_ambiguous"
    return payload


def restore_pre_rc6_plural_approval(payload: dict[str, Any]) -> dict[str, Any]:
    """Remove ``correction.review.automatic_plural_approval`` (committed ``refuse``)."""
    correction = payload.get("correction")
    review = correction.get("review") if isinstance(correction, dict) else None
    if isinstance(review, dict) and "automatic_plural_approval" in review:
        assert review.pop("automatic_plural_approval") == "refuse"
    return payload


def restore_pre_950_identity_judge(payload: dict[str, Any]) -> dict[str, Any]:
    """Remove the required ``acceptance.identity_judge`` block decision 950 added.

    Every committed profile declares the ``local`` route over the ``audit`` stage, the judge every
    earlier profile ran (the cloud keys sit in ignored local profiles), so a pin that predates it
    omits only its presence.
    """
    pipeline = payload.get("generation_pipeline")
    if pipeline is not None:
        judge = pipeline["acceptance"].pop("identity_judge")
        assert judge["provider_id"] == "local"
        assert judge["vlm_stage"] == "audit"
    return payload


_IDENTITY_JUDGE_HEAD_950 = b"    identity_judge:"
_IDENTITY_JUDGE_KEY_LINES_950 = 5


def pre_950_identity_judge_profile_bytes(data: bytes) -> bytes:
    """Remove the six-line ``acceptance.identity_judge`` block decision 950 added to a base
    profile: its header line and the five ``local`` route keys indented beneath it."""
    lines = data.splitlines(keepends=True)
    starts = [
        index for index, line in enumerate(lines) if line.startswith(_IDENTITY_JUDGE_HEAD_950)
    ]
    assert len(starts) == 1, "exactly one identity_judge block"
    start = starts[0]
    end = start + 1
    while end < len(lines) and lines[end].startswith(b"      "):
        end += 1
    assert end - start == 1 + _IDENTITY_JUDGE_KEY_LINES_950, "the six-line block"
    assert lines[start + 1].startswith(b"      provider_id: local"), "the committed route is local"
    result = b"".join(lines[:start] + lines[end:])
    plural_line = b"\n    automatic_plural_approval: refuse\n"
    if plural_line in result:
        assert result.count(plural_line) == 1
        result = result.replace(plural_line, b"\n")
    return result


_T19_COUNT_READER_FAILURE_CAPTURE_BYTES = (
    b"\n  # Opt-in copy of a count-reader reply the contract refused "
    b"(RC-4; off in committed profiles).\n"
    b"  count_reader_failure_capture:\n"
    b"    enabled: false\n"
    b"    directory: ./runs/count-reader-failures\n"
    b"    max_bytes: 262144\n"
)
_T19_TIE_BREAK_LINE_BYTES = b"\n      tie_break_policy: refuse_ambiguous\n"


_DECISION_973_MASK_DILATION_SCOPE_BYTES = b"\n      mask_dilation_scope: all\n"
_N5_SOURCE_SELECTOR_SCOPE_BYTES = (
    b"\n    source_selector_box_margin_fraction: 0.1\n"
    b"    source_selector_min_mask_inside_fraction: 0.85\n"
)


def pre_t19_base_profile_bytes(data: bytes) -> bytes:
    """Remove T19 committed lines (``count_reader_failure_capture`` and
    ``automatic_count_removal.tie_break_policy: refuse_ambiguous``) from raw base YAML bytes."""
    assert data.count(_T19_COUNT_READER_FAILURE_CAPTURE_BYTES) == 1
    result = data.replace(_T19_COUNT_READER_FAILURE_CAPTURE_BYTES, b"\n")
    assert result.count(_T19_TIE_BREAK_LINE_BYTES) == 1
    return result.replace(_T19_TIE_BREAK_LINE_BYTES, b"\n")


def pre_973_mask_dilation_scope_profile_bytes(data: bytes) -> bytes:
    """Remove Decision 973 ``mask_dilation_scope: all`` lines from raw base YAML bytes."""
    assert data.count(_DECISION_973_MASK_DILATION_SCOPE_BYTES) >= 1
    return data.replace(_DECISION_973_MASK_DILATION_SCOPE_BYTES, b"\n")


def pre_n5_source_selector_scope_profile_bytes(data: bytes) -> bytes:
    """Remove N5 ROI selector scope tolerance lines from raw base YAML bytes."""
    assert data.count(_N5_SOURCE_SELECTOR_SCOPE_BYTES) == 1
    return data.replace(_N5_SOURCE_SELECTOR_SCOPE_BYTES, b"\n")


_SECOND_LOOK_HEAD_945 = b"      second_look:"
_SECOND_LOOK_KEY_LINES_945 = 8


def pre_945_second_look_profile_bytes(data: bytes) -> bytes:
    """Remove the nine-line ``reference_verification.second_look`` block decision 945 added to a
    base profile: its header line and the eight ``mode: "off"`` keys indented beneath it (and
    the later ``acceptance.identity_judge`` block of decision 950)."""
    lines = pre_950_identity_judge_profile_bytes(data).splitlines(keepends=True)
    starts = [index for index, line in enumerate(lines) if line.startswith(_SECOND_LOOK_HEAD_945)]
    assert len(starts) == 1, "exactly one second_look block"
    start = starts[0]
    end = start + 1
    while end < len(lines) and lines[end].startswith(b"        "):
        end += 1
    assert end - start == 1 + _SECOND_LOOK_KEY_LINES_945, "the nine-line block"
    assert lines[start + 1].startswith(b'        mode: "off"'), "the committed block is off"
    return b"".join(lines[:start] + lines[end:])


_COUNT_LEAF_LINES_929_930 = (
    b'  # Decision 930: kinds whose audit row may be answered "not applicable to an image" '
    b"(entity,\n"
    b"  # count, relation and negative are always judged against the image and are refused "
    b"here).\n"
    b"  audit_not_applicable_kinds: [attribute, identity, event, global]\n",
    b"    # Decision 929: n of a job that left n unset when its trusted ledger has a COUNT row "
    b"(only\n"
    b"    # raises: max(default, this)); an explicit request n is never raised.\n"
    b"    when_count_requirement: 2\n",
)
_COUNT_REPAIR_HEAD_930 = (
    b"    # Decision 930: edit-based repair of an attested wrong count, re-verified by the "
    b"correction\n"
    b"    # (needs mode after_generation; max_rounds <= max_edit_rounds; trigger "
    b"count_only|count_any).\n"
    b"    count_repair:\n"
)
_COUNT_REPAIR_ENABLED_930 = (
    b"      enabled: true\n",
    b"      enabled: false  # correction is off in this profile; the correction example enables "
    b"it\n",
)
_COUNT_REPAIR_TAIL_930 = b"      max_rounds: 1\n      trigger: count_only\n"


_ATTESTED_REMOVAL_LINES_943 = (
    b"    # Corfix (decision 943): removal route of an attested prompt negative; sam_mask = SAM 3 "
    b"masks +\n"
    b"    # masked edit (needs object_remove in the ceiling); prompt_only is refused at load "
    b"(unsupported).\n"
    b"    attested_removal:\n"
    b"      route: sam_mask\n"
)


def pre_929_930_base_profile_bytes(data: bytes) -> bytes:
    """Remove the exact lines corfix and decisions 929 and 930 added to an 8 GB base profile."""
    data = _replace_overlay_bytes(data, _ATTESTED_REMOVAL_LINES_943, b"")
    for lines in _COUNT_LEAF_LINES_929_930:
        data = _replace_overlay_bytes(data, lines, b"")
    blocks = [
        _COUNT_REPAIR_HEAD_930 + enabled + _COUNT_REPAIR_TAIL_930
        for enabled in _COUNT_REPAIR_ENABLED_930
    ]
    present = [block for block in blocks if data.count(block) == 1]
    assert len(present) == 1, "exactly one count_repair block"
    return _replace_overlay_bytes(data, present[0], b"")


_REREAD_LINE_936 = b"      max_unbound_rereads: 1\n"


def pre_936_reread_profile_bytes(data: bytes) -> bytes:
    """Remove the one line decision 936 added to each of the two reader blocks of a base profile."""
    assert data.count(_REREAD_LINE_936) == 2, "one max_unbound_rereads line per reader block"
    return data.replace(_REREAD_LINE_936, b"")


def pre_1083_base_profile_bytes(data: bytes) -> bytes:
    """Reverse decision 1083's comment and key line and the ``rewrite_check_order`` line.

    The newest change of the 8 GB base chain: older reversals match the lines around these.
    """
    data = _replace_overlay_bytes(
        data,
        b"      # Fresh normal calls after a safety-blocked call (decision 1083); above 0 needs "
        b"enabled: true.\n"
        b"      max_fresh_attempts_after_safety_block: 0\n",
        b"",
    )
    return _replace_overlay_bytes(
        data,
        b"    rewrite_check_order: reader_first  # reader_first | same_intent_first (same-intent "
        b"check before the text reader)\n",
        b"",
    )


_FRESH_LEAF_LINES_PLRETRY = (
    b"      # Fresh normal calls after an unusable first reply that left no ledger (Q114); "
    b"0 = none.\n"
    b"      max_fresh_attempts_after_unusable_reply: 0\n"
)


def pre_plretry_fresh_profile_bytes(data: bytes) -> bytes:
    """Remove the comment and key line plretry added to the Claude ``planner_primary`` block."""
    return _replace_overlay_bytes(data, _FRESH_LEAF_LINES_PLRETRY, b"")


_B1FIX_LEAF_LINES = (
    b"  output_failure_capture: {enabled: false, directory: ./runs/verifier-output-failures, "
    b"max_bytes: 262144}\n",
    b"  prompt_text_record: {enabled: false, max_bytes: 16384}\n",
)


def pre_b1fix_base_profile_bytes(data: bytes) -> bytes:
    """Remove the two exact lines b1fix added to an 8 GB base profile (each occurs once)."""
    for line in _B1FIX_LEAF_LINES:
        data = _replace_overlay_bytes(data, line, b"")
    return data


_CQUAL_RATE_LINE = b"    min_attested_positive_rate: 0.8\n"


def pre_cqual_rate_profile_bytes(data: bytes) -> bytes:
    """Remove the one ``min_attested_positive_rate`` line cqual-fix added to a base profile."""
    return _replace_overlay_bytes(data, _CQUAL_RATE_LINE, b"")


def pre_aud009_base_profile_bytes(data: bytes) -> bytes:
    """Remove the exact three lines aud009 added beneath ``source_marks.mode``."""
    return _replace_overlay_bytes(data, AUD009_MARK_INVENTORY_LINES, b'    mode: "off"\n')


def restore_pre_v1g8_source_marks(payload: dict[str, Any]) -> dict[str, Any]:
    """Remove the single off leaf added by 4007e6a0 from an ordered profile dump."""
    correction = payload["correction"]
    assert correction["source_marks"] == {"mode": "off"}
    del correction["source_marks"]
    return payload


def pre_v1g8_base_profile_bytes(data: bytes) -> bytes:
    """Remove the exact two added lines beneath the top-level correction key."""
    return _replace_overlay_bytes(
        data, b'\ncorrection:\n  source_marks:\n    mode: "off"\n', b"\ncorrection:\n"
    )


def assert_v1g8_profile_pin(
    current: bytes,
    reconstructed: bytes,
    previous_pin: str,
    record_property: Callable[[str, str], None],
) -> None:
    """Record both digests at the same historical boundary and check the existing pin."""
    current_sha = hashlib.sha256(current).hexdigest()
    reconstructed_sha = hashlib.sha256(reconstructed).hexdigest()
    record_property("v1g8_old_sha256", previous_pin)
    record_property("v1g8_current_sha256", current_sha)
    record_property("v1g8_reconstructed_sha256", reconstructed_sha)
    assert reconstructed_sha == previous_pin
    assert current_sha != previous_pin


def pre_672_base_profile_bytes(data: bytes) -> bytes:
    """Reverse the byte-exact candidate-mode edit of a pinned base profile."""
    return _replace_overlay_bytes(
        data,
        b"  candidate_check: structured_then_vlm\n",
        b"  candidate_check: structured_only\n",
    )


def pre_683_base_profile_bytes(data: bytes) -> bytes:
    """Reverse decision 683's two added lines (fa868a3e: frozen-reuse comment and key).

    Each line must occur exactly once, so any other byte change still moves the pin.
    """
    without_comment = _replace_overlay_bytes(
        data,
        b"    # allow reuses only a bound frozen bundle when negation scope is unproven.\n",
        b"",
    )
    return _replace_overlay_bytes(
        without_comment, b"    frozen_reuse_unproven_negation: refuse\n", b""
    )


def pre_735_base_profile_bytes(data: bytes) -> bytes:
    """Reverse decision 735's one added line: ``requirement_planner.max_stated_items``.

    The line must occur exactly once, so any other byte change still moves the pin.
    """
    return _replace_overlay_bytes(data, b"  max_stated_items: 64\n", b"")


def pre_731_base_profile_bytes(data: bytes) -> bytes:
    """Reverse decision 731's one added line: ``correction.service.max_prompt_characters``."""
    return _replace_overlay_bytes(data, b"    max_prompt_characters: 65536\n", b"")


def pre_744_base_profile_bytes(data: bytes) -> bytes:
    """Reverse decision 744's one added line: the explicit null ``report_path`` (C4a)."""
    return _replace_overlay_bytes(data, b"    report_path: null\n", b"")


PRIMARY_REWRITE_ROLE_INFERENCE_LINE = (
    b"    prompt_enhancement_primary: {thinking_mode: adaptive, thinking_budget_tokens: null, "
    b"thinking_display: omitted, effort: null}\n"
)
REWRITE_OUTPUT_BOUND_LINE = (
    b"    rewrite_max_output_tokens: 1024  "
    b"# decision 755: rewrite-call loop guard, required once a flow rewrites\n"
)


def pre_755_base_profile_bytes(data: bytes) -> bytes:
    """Reverse decision 755's two added lines: the ``prompt_enhancement_primary`` inference row
    and ``vlm.enhancement.rewrite_max_output_tokens``.

    Each line must occur exactly once, so any other byte change still moves the pin.
    """
    without_row = _replace_overlay_bytes(data, PRIMARY_REWRITE_ROLE_INFERENCE_LINE, b"")
    return _replace_overlay_bytes(without_row, REWRITE_OUTPUT_BOUND_LINE, b"")


def pre_760_base_profile_bytes(data: bytes) -> bytes:
    """Remove the two decision-760 lines from the frozen 8 GB profile witness."""
    without_check = _replace_overlay_bytes(
        data,
        b"    reference_text_check: false  # decision 760: true = read each reference's text "
        b"with the text_verification readers and refuse a rewrite that copies it\n",
        b"",
    )
    return _replace_overlay_bytes(
        without_check,
        b"    reference_text_min_span_bytes: null  # span length of the copy check "
        b"(UTF-8 bytes of letters/digits); null exactly when the check is false\n",
        b"",
    )


def pre_575_base_profile_bytes(data: bytes) -> bytes:
    """Remove the two explicit UI verdict limits from a historical profile byte witness."""

    data = _replace_overlay_bytes(data, b"    verdict_reason_characters: 1024\n", b"")
    return _replace_overlay_bytes(data, b"    verdict_rows_bytes: 131072\n", b"")


def pre_787_base_profile_bytes(data: bytes) -> bytes:
    """Reverse the single same-intent declaration added by 5acd5e16."""
    return _replace_overlay_bytes(
        data,
        b"    same_intent: {enabled: false, max_calls_per_job: 1, timeout_seconds: 30.0, "
        b"max_output_tokens: 256}\n",
        b"",
    )


def pre_1071_base_profile_bytes(data: bytes) -> bytes:
    """Reverse decision 1071's one added line: ``enhancement.untrusted_ledger``, at ``skip``."""
    return _replace_overlay_bytes(
        data,
        b"    untrusted_ledger: skip  # skip | same_intent_check (decision 1071: rewrite on an "
        b"untrusted ledger, used only on the vlm.enhancement.same_intent verdict)\n",
        b"",
    )


def pre_harness1_base_profile_bytes(data: bytes) -> bytes:
    """Reverse HARNESS-1's one added line: ``qualification.max_consecutive_missed_samples``."""
    return _replace_overlay_bytes(data, b"  max_consecutive_missed_samples: 0\n", b"")


def pre_vnfix804_base_profile_bytes(data: bytes) -> bytes:
    """Reverse the explicit VN entity-span retrieval declaration."""

    return _replace_overlay_bytes(data, b"    entity_span_rows: true\n", b"")


def pre_reffix_base_profile_bytes(data: bytes) -> bytes:
    """Reverse the paired laptop catalogue declarations and the primary/reserve split."""
    start = b"    # Activating retrieval requires a qualified planner/reader"
    end = b"    # R3-REF-VERIFY (R-250)"
    _, marker, tail = data.partition(start)
    selector, boundary, _ = tail.partition(end)
    assert marker and boundary
    block = marker + selector
    assert hashlib.sha256(block).hexdigest() == (
        "57a7d000c770b9b8b001c2bbc23f120652b81830f1cc014064c0d4ee6558b5fb"
    )
    data = _replace_overlay_bytes(data, block, b"")
    data = _replace_overlay_bytes(
        data,
        b"    catalogue:\n"
        b"      selection: *laptop_concept_selection\n"
        b"      reserve_per_keyword: 1\n",
        b"",
    )
    primary = b"    trigger: on_vlm_mismatch\n    total_reference_limit: 2\n"
    return _replace_overlay_bytes(
        data,
        primary + b"    per_keyword_max_references: 1\n",
        primary + b"    per_keyword_max_references: 2\n",
    )


BUNDLE_BOUND_8_MIB_LINE = b"      max_bundle_bytes: 8388608\n"
BUNDLE_BOUND_1_MIB_LINE = b"      max_bundle_bytes: 1048576\n"


def pre_3644d8c7_bundle_bound_overlay_bytes(data: bytes) -> bytes:
    """Reverse 3644d8c7's one changed line: the auto-bundle client bound 1 MiB -> 8 MiB.

    STATUS.md 2026-12-08 records it as a PM decision pending user review (it resolved
    ``bundle_exceeds_client_bound`` in gen-vn-01-r15). The line must occur exactly once, so any
    other byte change of a pinned overlay still moves its pin.
    """
    return _replace_overlay_bytes(data, BUNDLE_BOUND_8_MIB_LINE, BUNDLE_BOUND_1_MIB_LINE)


def restore_pre_3644d8c7_bundle_bound(payload: dict[str, Any]) -> dict[str, Any]:
    """Put the pre-3644d8c7 auto-bundle client bound (1 MiB) back where the overlay set 8 MiB.

    Only the value 8 MiB is reverted; the pin that follows proves the payload was otherwise the
    historical one, so a payload that moved for another reason still fails its digest check.
    """
    retrieval = (payload.get("generation_pipeline") or {}).get("retrieval") or {}
    knowledge = retrieval.get("knowledge")
    if knowledge is not None and knowledge.get("max_bundle_bytes") == 8_388_608:
        knowledge["max_bundle_bytes"] = 1_048_576
    return payload


ROLE_RESPONSE_FORMAT_MODES_LINE = b"  role_response_format_modes: {reader: json_schema}\n"


def pre_b1reader_base_profile_bytes(data: bytes) -> bytes:
    """Reverse 0a713f2d's one added line: ``claude.role_response_format_modes`` (b1reader).

    The line must occur exactly once, so any other byte change still moves the pin.
    """
    return _replace_overlay_bytes(data, ROLE_RESPONSE_FORMAT_MODES_LINE, b"")


def pre_t22b_store_keys_profile_bytes(
    data: bytes, *, knowledge: bool = False, batch: bool = False
) -> bytes:
    """Recover historical YAML bytes before T17 budgets and T22b declarations."""
    data = _replace_overlay_bytes(data, b"  part_instruction: null\n", b"")
    if knowledge:
        data = _replace_overlay_bytes(
            data,
            b"    scan_page_rows: 256\n"
            b"    scan_page_bytes: 8388608\n"
            b"    scan_timeout_seconds: 120.0\n",
            b"",
        )
        data = _replace_overlay_bytes(data, b"    max_snapshot_file_bytes: 1073741824\n", b"")
        data = _replace_overlay_bytes(
            data, b"  image_vectors: null\n  reference_selection: null\n", b""
        )
    if batch:
        data = _replace_overlay_bytes(data, b"      batch: null\n", b"")
    return data


def pre_optional_budget_base_profile_bytes(data: bytes) -> bytes:
    """Reverse 5933b0f2's one added line: ``claude.max_optional_parameters_per_object`` (12).

    The line must occur exactly once, so any other byte change still moves the pin.
    """
    return _replace_overlay_bytes(data, b"  max_optional_parameters_per_object: 12\n", b"")


def restore_pre_b1reader_role_formats(payload: dict[str, Any]) -> dict[str, Any]:
    """Remove ``claude.role_response_format_modes`` (0a713f2d) from a historical payload."""
    claude = payload.get("claude")
    if isinstance(claude, dict):
        assert claude.pop("role_response_format_modes") == {"reader": "json_schema"}
    return payload


# c13le fix 1 (ruling S9, PM decision pending user review) deleted the concept-selection
# ``repair_attempts`` pin (always 0: the route-A stage has no repair call). The reversals re-add
# exactly the removed bytes / leaf, so any other change still moves the pins.
CONCEPT_REPAIR_ANCHOR = b"      max_calls_per_job: 3\n      max_reason_characters: 200\n"
CONCEPT_REPAIR_LINE = b"      repair_attempts: 0\n"
CONCEPT_REPAIR_OVERLAY_COMMENT = (
    b"      # The stage has no repair call (capability-bound): only 0 is accepted.\n"
)


def _with_concept_repair(data: bytes, removed: bytes) -> bytes:
    head, tail = CONCEPT_REPAIR_ANCHOR.split(b"\n", 1)
    return _replace_overlay_bytes(data, CONCEPT_REPAIR_ANCHOR, head + b"\n" + removed + tail)


def pre_c13le_concept_repair_profile_bytes(data: bytes) -> bytes:
    """Re-add the one ``repair_attempts: 0`` line c13le removed from a route-A profile block."""
    return _with_concept_repair(data, CONCEPT_REPAIR_LINE)


def pre_c13le_concept_repair_overlay_bytes(data: bytes) -> bytes:
    """Re-add the comment and ``repair_attempts: 0`` lines c13le removed from route-a-generation."""
    return _with_concept_repair(data, CONCEPT_REPAIR_OVERLAY_COMMENT + CONCEPT_REPAIR_LINE)


POOL_RETRY_INTERVAL_LINE = b"      pool_retry_interval_seconds: 5.0\n"


def pre_poolfix_selection_bytes(data: bytes) -> bytes:
    """Reverse poolfix's one added line of a route-A selection block: the caller's retry interval.

    The line must occur exactly once, so any other byte change still moves the pin.
    """
    return _replace_overlay_bytes(data, POOL_RETRY_INTERVAL_LINE, b"")


def restore_pre_poolfix_retry_leaves(payload: dict[str, Any]) -> dict[str, Any]:
    """Remove the required leaves poolfix added: the caller's retry interval of each route-A
    selection and the two build-retry values of a concept-pool block (committed values checked)."""
    for selection in _route_a_selections(payload):
        assert selection.pop("pool_retry_interval_seconds") == 5.0
    pool = (payload.get("knowledge") or {}).get("concept_pool")
    if pool is not None:
        assert pool.pop("catalogue_build_retries") == 10
        assert pool.pop("catalogue_build_retry_delay_seconds") == 30.0
    return payload


# Decision 1075 (coldstart): a job waits up to 900.0 s for a catalogue that is still being built.
# The deadlines that hold that wait, and the lifetimes that hold those deadlines, grew by as much.
COLDSTART_SECONDS = 900
COLDSTART_BASE_CHANGES = (
    (b"    job_seconds: 8100\n", b"    job_seconds: 7200\n"),
    (
        b"      # How long one job waits for a concept catalogue that is still being built"
        b" (cold builds took\n"
        b"      # 100-215 s on the 8 GB laptop). At least concept_pool.catalogue_build_seconds"
        b" (900.0 in the\n"
        b"      # 8 GB overlays); stage_seconds and job_seconds include it.\n"
        b"      catalogue_wait_seconds: 900.0\n"
        b"      stage_seconds: 1200\n",
        b"      stage_seconds: 300\n",
    ),
    (
        b"        # The correction catalogue searches 8 keywords (the 900.0 s catalogue wait,"
        b" 2 pool rounds of\n"
        b"        # 105.0 s and 3 calls of 50.0 s), more than the generation stage's 4, whose job"
        b" deadline has\n"
        b"        # no slack for it.\n"
        b"        stage_seconds: 1300\n",
        b"        # The correction catalogue searches 8 keywords (2 pool rounds of 105.0 s plus 3"
        b" calls of\n"
        b"        # 50.0 s), more than the generation stage's 4, whose job deadline has no slack"
        b" for it.\n"
        b"        stage_seconds: 400\n",
    ),
)
COLDSTART_GENERATION_LIFETIMES = (
    b"max(generation job 8100 s, correction job 4500 s) + 600 s margin.\n"
    b"    max_age_seconds: 8700\n"
    b"    min_rights_validity_seconds: 8700\n",
    b"max(generation job 7200 s, correction job 4500 s) + 600 s margin.\n"
    b"    max_age_seconds: 7800\n"
    b"    min_rights_validity_seconds: 7800\n",
)
COLDSTART_CORRECTION_LIFETIMES = (
    b"generation job 8100 s + correction job 4500 s = 12600 s, plus 600 s.\n"
    b"    max_age_seconds: 13200\n"
    b"    min_rights_validity_seconds: 13200\n",
    b"generation job 7200 s + correction job 4500 s = 11700 s, plus 600 s.\n"
    b"    max_age_seconds: 12300\n"
    b"    min_rights_validity_seconds: 12300\n",
)
# Its fix round: the edit planning limit holds that stage, and the drain holds the planning limit.
COLDSTART_CORRECTION_PLANNING = (
    (
        b"  # S2: >= correction.service.planning_timeout_seconds (2595), the longest served step"
        b" timeout.\n"
        b"  drain_deadline_seconds: 2595\n",
        b"  # S2: >= correction.service.candidate_timeout_seconds (1400), the longest served step"
        b" timeout.\n"
        b"  drain_deadline_seconds: 1400\n",
    ),
    (
        b"    # Holds every step of edit planning with automatic references on (the loader refuses"
        b" less):\n"
        b"    # merged VLM 155, the edit flow overlay's model text reader 60, two audit calls 240,"
        b" one\n"
        b"    # placement call and its repair 180, the catalogue stage 1300 (its 900 s wait"
        b" included), the\n"
        b"    # bundle 180 and four reference audit calls 480. A later placement call that would"
        b" not fit is\n"
        b"    # refused as placement_deadline_exceeded (decision 282b).\n"
        b"    planning_timeout_seconds: 2595.0\n",
        b"    # Decision 282b: 720 s holds four placement calls of (call + repair) x 90 s;\n"
        b"    # a later call that would not fit is refused as placement_deadline_exceeded.\n"
        b"    planning_timeout_seconds: 720.0\n",
    ),
)
COLDSTART_OVERLAY_CHANGES = (
    (
        b"# replaces. concept_selection.stage_seconds must cover catalogue_wait_seconds,"
        b" max_keywords pool\n"
        b"# requests and max_calls_per_job Claude calls (900 + 4 * 105 + 3 * 60 = 1500 <= 1500) and"
        b" counts\n"
        b"# against deadlines.job_seconds with the other stages (300 + 1500 + 300 + 300 + 600"
        b" + 3600 + 1800 =\n"
        b"# 8400 <= 8900).\n",
        b"# replaces. concept_selection.stage_seconds must cover max_keywords pool requests plus\n"
        b"# max_calls_per_job Claude calls (4 * 105 + 3 * 60 = 600 <= 600) and counts against\n"
        b"# deadlines.job_seconds with the other stages (300 + 600 + 300 + 300 + 600 + 3600"
        b" + 1800 = 7500 <=\n"
        b"# 8000).\n",
    ),
    (b"    job_seconds: 8900\n", b"    job_seconds: 8000\n"),
    (
        b"      # At least the knowledge service's concept_pool.catalogue_build_seconds (900.0).\n"
        b"      catalogue_wait_seconds: 900.0\n"
        b"      stage_seconds: 1500\n",
        b"      stage_seconds: 600\n",
    ),
)


def pre_coldstart_base_profile_bytes(data: bytes) -> bytes:
    """Reverse coldstart's edits of an 8 GB base profile; each block must occur exactly once."""
    own = (
        (COLDSTART_CORRECTION_LIFETIMES, *COLDSTART_CORRECTION_PLANNING)
        if COLDSTART_CORRECTION_LIFETIMES[0] in data
        else (COLDSTART_GENERATION_LIFETIMES,)
    )
    for current, historical in (*COLDSTART_BASE_CHANGES, *own):
        data = _replace_overlay_bytes(data, current, historical)
    return data


def pre_coldstart_overlay_bytes(data: bytes) -> bytes:
    """Reverse coldstart's edits of route-a-generation; each block must occur exactly once."""
    for current, historical in COLDSTART_OVERLAY_CHANGES:
        data = _replace_overlay_bytes(data, current, historical)
    return data


def restore_pre_coldstart_deadlines(payload: dict[str, Any]) -> dict[str, Any]:
    """Remove the catalogue wait of each route-A selection (committed value checked) and take it
    back out of the stage and job deadlines and of the 8 GB bases' auto-bundle lifetimes."""
    selections = _route_a_selections(payload)
    for selection in selections:
        assert selection.pop("catalogue_wait_seconds") == COLDSTART_SECONDS
        selection["stage_seconds"] -= COLDSTART_SECONDS
    if selections:
        payload["generation_pipeline"]["deadlines"]["job_seconds"] -= COLDSTART_SECONDS
        bundle = (payload.get("knowledge") or {}).get("auto_bundle") or {}
        for key in ("max_age_seconds", "min_rights_validity_seconds"):
            if bundle.get(key) in (8700, 13_200):
                bundle[key] -= COLDSTART_SECONDS
        service = (payload.get("correction") or {}).get("service") or {}
        if service.get("planning_timeout_seconds") == 2595.0:
            service["planning_timeout_seconds"] = 720.0
            assert payload["scaling"]["drain_deadline_seconds"] == 2595
            payload["scaling"]["drain_deadline_seconds"] = 1400
    return payload


# Decision 1071: the route-a-generation overlay's caller limit and the worst-case sum in its header.
POOL_TIMEOUT_1071_CHANGES = (
    (b"      pool_timeout_seconds: 105.0\n", b"      pool_timeout_seconds: 90.0\n"),
    (b"(4 * 105 + 3 * 60 = 600 <= 600)", b"(4 * 90 + 3 * 60 = 540 <= 600)"),
)


def pre_1071_caller_limit_overlay_bytes(data: bytes) -> bytes:
    """Reverse decision 1071's two edits of route-a-generation; each must occur exactly once."""
    for current, historical in POOL_TIMEOUT_1071_CHANGES:
        data = _replace_overlay_bytes(data, current, historical)
    return data


def restore_pre_1071_caller_limit(payload: dict[str, Any]) -> dict[str, Any]:
    """Put the caller limit 90.0 back; only for a payload that applies route-a-generation.

    The 8 GB base profiles have carried 105.0 since retfix, so never apply this to them.
    """
    for selection in _route_a_selections(payload):
        if selection.get("pool_timeout_seconds") == 105.0:
            selection["pool_timeout_seconds"] = 90.0
    return payload


POOL_TIMEOUT_65_LINE = b"      pool_timeout_seconds: 65.0\n"
POOL_TIMEOUT_105_BLOCK = (
    b"      # Above the knowledge service's concept_pool.pool_seconds (100.0 in the 8 GB overlays),"
    b" so the\n"
    b"      # service's own retrieval_timeout answer arrives before this client deadline.\n"
    b"      pool_timeout_seconds: 105.0\n"
)
CATALOGUE_ALIAS = (
    b"    catalogue:\n      selection: *laptop_concept_selection\n      reserve_per_keyword: 1\n"
)
CATALOGUE_STAGE_400 = (
    b"    catalogue:\n"
    b"      selection:\n"
    b"        <<: *laptop_concept_selection\n"
    b"        # The correction catalogue searches 8 keywords (2 pool rounds of 105.0 s plus 3 calls"
    b" of\n"
    b"        # 50.0 s), more than the generation stage's 4, whose job deadline has no slack for"
    b" it.\n"
    b"        stage_seconds: 400\n"
    b"      reserve_per_keyword: 1\n"
)


def pre_retfix_base_profile_bytes(data: bytes) -> bytes:
    """Reverse retfix's edited leaves of the route-A selection block of an 8 GB base profile.

    The knowledge service's pool deadline rose 60.0 -> 100.0 on the 8 GB board, so the client
    ``pool_timeout_seconds`` moved 65.0 -> 105.0 (with a two-line comment) and the correction
    catalogue's own selection (8 keywords, two pool rounds) got ``stage_seconds`` 400 instead of
    sharing the generation stage's 300. Each block must occur exactly once, so any other byte
    change still moves the pin.
    """
    data = _replace_overlay_bytes(data, POOL_TIMEOUT_105_BLOCK, POOL_TIMEOUT_65_LINE)
    if CATALOGUE_STAGE_400 in data:
        data = _replace_overlay_bytes(data, CATALOGUE_STAGE_400, CATALOGUE_ALIAS)
    return data


def restore_pre_retfix_pool_timeout(payload: dict[str, Any]) -> dict[str, Any]:
    """Put the pre-retfix client pool deadline (65.0) and the shared stage deadline (300) back."""
    for selection in _route_a_selections(payload):
        if selection.get("pool_timeout_seconds") == 105.0:
            selection["pool_timeout_seconds"] = 65.0
        if selection.get("stage_seconds") == 400:
            selection["stage_seconds"] = 300
    return payload


def _route_a_selections(payload: dict[str, Any]) -> list[dict[str, Any]]:
    """Every ``GenerationConceptSelectionSettings`` dump: the generation stage and the correction
    catalogue's selection (the 8 GB bases alias one YAML block into both)."""
    retrieval = (payload.get("generation_pipeline") or {}).get("retrieval") or {}
    references = (payload.get("correction") or {}).get("references") or {}
    catalogue = references.get("catalogue") or {}
    return [
        block
        for block in (retrieval.get("concept_selection"), catalogue.get("selection"))
        if isinstance(block, dict)
    ]


def restore_pre_c13le_concept_repair(payload: dict[str, Any]) -> dict[str, Any]:
    """Put ``repair_attempts: 0`` back after ``max_calls_per_job`` in each route-A selection dump.

    The key order is kept, so an ordered dump reproduces the historical bytes; a payload without a
    selection block is unchanged (the stacks that never enabled route A did not move).
    """
    for selection in _route_a_selections(payload):
        assert "repair_attempts" not in selection
        items = list(selection.items())
        assert [key for key, _ in items].count("max_calls_per_job") == 1
        selection.clear()
        for key, value in items:
            selection[key] = value
            if key == "max_calls_per_job":
                selection["repair_attempts"] = 0
    return payload


def pre_672_verifier_overlay_bytes(data: bytes) -> bytes:
    # Decision 1011 (T4) removed the retired ``verification`` escalation role from the overlay.
    data = _replace_overlay_bytes(
        data,
        b"  escalation:\n    budget:\n",
        b"  escalation:\n"
        b"    # The Qwen-first verification escalation (decision 248) stays off: a second cloud "
        b"route for\n"
        b"    # the same call is refused at load.\n"
        b"    roles:\n      verification:\n        enabled: false\n"
        b"    budget:\n",
    )
    return _replace_overlay_bytes(
        data,
        b"      max_calls_per_job: 5  "
        b"# plan, repair, candidate extraction and two default verifications\n",
        b"      max_calls_per_job: 4\n",
    )


def pre_1011_arm_overlay_bytes(data: bytes) -> bytes:
    """Reverse decision 1011: the role binding added to the overlay and the retired planner key."""
    binding = (
        b"# Decision 1011: the merged_vlm role is bound to one named Claude backend (the merge "
        b"adds it beside\n"
        b"# the base profile's backends and binds only that role to it).\n"
        b"vlm_backends:\n"
        b"  claude_haiku:\n"
        b"    provider: claude\n"
        b"    model_id: claude-haiku-5-5\n"
        b"    connection: null\n"
        b"    capabilities:\n"
        b"      image_input: true\n"
        b"      structured_output: json_schema\n"
        b"      max_images: 20\n"
        b"vlm_role_backends:\n"
        b"  merged_vlm: claude_haiku\n"
    )
    data = pre_1011_t4_arm_overlay_bytes(data)
    data = _replace_overlay_bytes(data, binding, b"")
    return _replace_overlay_bytes(
        data,
        b"    roles:\n      prompt_enhancement:\n",
        b"    roles:\n      planner:\n        enabled: false\n      prompt_enhancement:\n",
    )


def pre_1011_t4_arm_overlay_bytes(data: bytes) -> bytes:
    """Reverse decision 1011 (T4) on the Haiku arm overlay: the retired roles and triggers."""
    data = _replace_overlay_bytes(
        data,
        b"    roles:\n      count:\n        enabled: false\n      merged_vlm_primary:\n"
        b"        enabled: true\n",
        b"    roles:\n"
        b"      prompt_enhancement:\n        enabled: false\n"
        b"      verification:\n        enabled: false\n"
        b"      count:\n        enabled: false\n"
        b"      concept_card:\n        enabled: false\n"
        b"      # The fallback role of the merged call; refused beside the primary arm.\n"
        b"      merged_vlm:\n        enabled: false\n"
        b"      merged_vlm_primary:\n        enabled: true\n"
        b"      # Refused at load until a provider-neutral audit receipt exists (R-093, 202j).\n"
        b"      audit:\n        enabled: false\n"
        b"    # The primary arm has no trigger; these stay declared and off.\n"
        b"    triggers:\n"
        b"      per_request:\n        enabled: false\n        repair_attempts: 0\n"
        b"      failure_rate_window:\n        enabled: false\n"
        b"        window_jobs: 10\n        failure_threshold: 0.5\n        cooldown_jobs: 10\n",
    )
    return data


def pre_672_676_arm_overlay_bytes(data: bytes) -> bytes:
    """Reverse the edited leaves and their comments, leaving every other byte checked."""
    data = pre_1011_arm_overlay_bytes(data)
    for current, historical in (
        (
            b"# Qwen 2B evidence. The merged call, its repair and eligible rewrite checks "
            b"use this arm.\n"
            b"# Decision 676 lists Claude for the rewrite check. The listing applies "
            b"profile-wide to\n"
            b"# separately configured verifiers. Verification, count and placement keep "
            b"their selected providers.\n",
            b"# Qwen 2B evidence. Only the merged call and its repair move: verification, "
            b"count, placement and\n"
            b"# the rest keep the providers the base profile names.\n",
        ),
        (
            b"verification:\n"
            b"  attesting_providers: [local, claude]\n"
            b"# The primary arm owns merged planning and any candidate check. The judge "
            b"needs the Claude\n"
            b"# attestation opt-in, and its calls share the existing grant.\n",
            b"# No local call runs: the local attempt settings are null exactly under the "
            b"primary arm, and the\n"
            b"# merged step makes no local VLM check call.\n",
        ),
        (
            b"  candidate_check: structured_then_vlm\n"
            b"  edit_check_timeout_seconds: 15.0\n"
            b"  # Evidence size of a refused equivalence reply (decisions 449, 452).\n"
            b"  # Measurement value, decision 452; choose the cap from observed lengths.\n",
            b"  candidate_check: structured_only\n"
            b"  # Evidence size of a refused equivalence reply (decisions 449, 452); inert "
            b"while candidate_check\n"
            b"  # is structured_only. Measurement value, decision 452; choose the cap from "
            b"observed lengths.\n",
        ),
        (
            b"      max_calls_per_job: 5  # plan, repair, two edit-check calls and one "
            b"granted verifier\n",
            b"      max_calls_per_job: 3\n",
        ),
    ):
        data = _replace_overlay_bytes(data, current, historical)
    return data
