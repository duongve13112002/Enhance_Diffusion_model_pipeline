"""R3-VLM-NEUTRAL R2: the pinned expectation of a served OpenAI-compatible model (454, 456).

Fail-closed invariant under test: a role call may use a non-registry model only if the profile
carries a complete ``vision.served_model`` block whose id is byte-equal to the connection alias,
the verification id and the descriptor id, whose proof labels the runtime's proof table allows,
and every reply or listing presents an id (and, for ``reported_root``, a root) that is a ``str``
byte-equal to the pinned one. Servers are labelled doubles (no model, GPU, network or key).
"""

from __future__ import annotations

import copy
import json
import unicodedata
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.config import RuntimeSettings, load_runtime_settings, resolve_runtime_settings
from image_correction.model_artifacts import (
    APPROVED_QWEN38_27B_MODEL_ID,
    APPROVED_QWEN_MODEL_ID,
    APPROVED_VLM_GGUF_IDENTITIES,
    QWEN4_LMF691_MODEL_ID,
)
from image_correction.qwen_client import (
    _normalize_completion_response,
    qwen_client_config_from_settings,
)
from image_correction.vlm_backend import (
    AttachedBackend,
    BackendIdentityError,
    BackendProtocolError,
    attached_spec,
    require_listed_served_model,
)
from image_correction.vlm_selection import (
    UnsupportedVlmSetupError,
    role_call_identity,
    role_settings,
    validate_role_call_identity,
)
from image_correction.vlm_served_identity import (
    ARTIFACT_UNPROVEN_CODE,
    IDENTITY_MISMATCH_CODE,
    MAX_SERVED_TEXT,
    NAME_UNPROVEN_CODE,
    REGISTRY_ID_RESERVED_CODE,
    REGISTRY_ONLY_CODE,
    RUNTIME_SERVED_PROOFS,
    ServedModelExpectation,
    registered_vlm_names,
    served_text_matches,
)
from tests.support.vlm_backend_doubles import FakeClock, ScriptedTransport, good_routes

ROOT = Path(__file__).resolve().parents[2]
EXAMPLE = "configs/vlm-vllm-served-model.example.yaml"
ATTACHED = "configs/services/vlm-attached-vllm.example.yaml"
SERVED = "qwen3-vl-8b-instruct"
REPOSITORY = "Qwen/Qwen3-VL-8B-Instruct"
REVISION = "0c351dd01ed87e9c1b53cbc748cba10e6187ff3b"
SGLANG_PIN = {
    "runtime_release": "v0.5.20",
    "runtime_revision": "94602c9c2b7cbdb8efd5c52802dac6a1c180089e",
}
EXPECTATION = {
    "served_model_id": SERVED,
    "family": "qwen3-vl",
    "variant": "8b-instruct",
    "name_proof": "server_reply",
    "artifact_proof": "declared_only",
    "reported_root": None,
}


def _dump(profile: str) -> dict[str, Any]:
    # ``exclude_unset`` keeps stage overrides partial, exactly as the profile wrote them.
    settings = load_runtime_settings(profile, ROOT).settings
    return copy.deepcopy(settings.model_dump(mode="python", exclude_unset=True))


def _bind_served(raw: dict[str, Any], model: str = SERVED) -> None:
    """Point every id and descriptor of a registry profile at a served model."""

    raw["vision"]["model_alias"] = model
    raw["vision"]["weight_quantization"] = "none"
    raw["vision"]["artifact_repository"] = REPOSITORY
    raw["vision"]["artifact_revision"] = REVISION
    raw["verification"]["model_id"] = model
    for backend in (raw.get("vlm_backends") or {}).values():
        if backend["provider"] == "local" and backend["connection"] == "vision":
            backend["model_id"] = model
    for descriptor in raw["vlm"]["providers"].values():
        if descriptor["connection"] == "vision":
            descriptor.update(
                family="qwen3-vl",
                variant="8b-instruct",
                quantization="none",
                model_id=model,
                artifact_repository=REPOSITORY,
                artifact_revision=REVISION,
                artifact_hashes={},
            )


def served_vllm() -> dict[str, Any]:
    return _dump(EXAMPLE)


def served_attached(*, root: str | None = REPOSITORY) -> dict[str, Any]:
    raw = _dump(ATTACHED)
    _bind_served(raw)
    raw["vision"]["served_model"] = EXPECTATION | {
        "name_proof": "gateway_listing",
        "artifact_proof": "declared_only" if root is None else "reported_root",
        "reported_root": root,
    }
    return raw


def served_sglang() -> dict[str, Any]:
    raw = served_vllm()
    raw["vision"].update(runtime="sglang", **SGLANG_PIN)
    raw["vision"]["served_model"]["name_proof"] = "declared_gateway_listing"
    for descriptor in raw["vlm"]["providers"].values():
        descriptor.update(runtime="sglang", runtime_revision=SGLANG_PIN["runtime_revision"])
    return raw


def refused(raw: dict[str, Any], match: str) -> None:
    with pytest.raises(ValueError, match=match):
        RuntimeSettings.model_validate(raw)


# ---- the exact comparison (property tests) ----


class _EqualsEverything(str):
    def __eq__(self, other: object) -> bool:  # pragma: no cover - the point is it is not used
        return True

    __hash__ = str.__hash__


def test_only_plain_equal_text_matches() -> None:
    assert served_text_matches(SERVED, SERVED)
    assert not served_text_matches(SERVED, _EqualsEverything("other"))
    assert not served_text_matches(_EqualsEverything(SERVED), "other")
    assert not served_text_matches(SERVED, SERVED.encode())
    assert not served_text_matches(SERVED, None)
    assert not served_text_matches(None, None)
    assert not served_text_matches(7, 7)


@given(st.text(max_size=40), st.text(max_size=40))
def test_property_two_texts_match_only_when_code_point_equal(left: str, right: str) -> None:
    assert served_text_matches(left, right) == (left == right)


def _spellings(name: str) -> list[str]:
    forms = [
        name.upper(),
        name.lower(),
        name.casefold(),
        name.title(),
        name.swapcase(),
        f" {name}",
        f"{name} ",
        f"{name}\n",
        f"\t{name}",
        f"{name}\u200b",
        f"\u00a0{name}",
        f"./{name}",
        f"/{name}",
        f"{name}/",
        f"models/{name}",
        f"/models/{name}",
        f"models\\{name}",
        f"C:\\models\\{name}",
        name.replace("/", "\\"),
        name.replace("-", "_"),
        name.replace("-", "\u2011"),
    ]
    forms += [unicodedata.normalize(form, name) for form in ("NFC", "NFD", "NFKC", "NFKD")]
    return forms


@given(st.text(min_size=1, max_size=40))
def test_property_no_case_whitespace_unicode_or_path_spelling_matches_unless_byte_equal(
    name: str,
) -> None:
    for spelling in _spellings(name):
        same = spelling.encode("utf-8", "surrogatepass") == name.encode("utf-8", "surrogatepass")
        assert served_text_matches(name, spelling) == same
        assert served_text_matches(spelling, name) == same


@pytest.mark.parametrize(
    "spelling",
    [
        "Qwen3-VL-8B-Instruct",
        "qwen3-vl-8b-instruct ",
        " qwen3-vl-8b-instruct",
        "qwen3\u2011vl-8b-instruct",
        f"qwen3-vl-8b-instr{chr(0x3C5)}ct",  # Greek upsilon for u
        "./qwen3-vl-8b-instruct",
        "/models/qwen3-vl-8b-instruct",
        "qwen3-vl-8b-instruct/",
        "Qwen/Qwen3-VL-8B-Instruct",
        "qwen3_vl_8b_instruct",
    ],
)
def test_named_spellings_of_the_served_id_never_match(spelling: str) -> None:
    assert not served_text_matches(SERVED, spelling)


# ---- the expectation block ----


def test_the_block_loads_with_the_four_declared_fields() -> None:
    block = ServedModelExpectation.model_validate(EXPECTATION)
    assert (block.served_model_id, block.name_proof, block.artifact_proof) == (
        SERVED,
        "server_reply",
        "declared_only",
    )
    rooted = ServedModelExpectation.model_validate(
        EXPECTATION | {"artifact_proof": "reported_root", "reported_root": REPOSITORY}
    )
    assert rooted.reported_root == REPOSITORY


@pytest.mark.parametrize("field", sorted(EXPECTATION))
def test_a_missing_field_is_refused_never_defaulted(field: str) -> None:
    raw = dict(EXPECTATION)
    del raw[field]
    with pytest.raises(ValidationError, match="every field explicitly"):
        ServedModelExpectation.model_validate(raw)


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"extra": 1}, "Extra inputs"),
        ({"served_model_id": ""}, "non-empty"),
        ({"served_model_id": "x" * (MAX_SERVED_TEXT + 1)}, "non-empty"),
        ({"served_model_id": f" {SERVED}"}, "whitespace"),
        ({"served_model_id": f"{SERVED}\n"}, "whitespace"),
        ({"served_model_id": "a\x00b"}, "control"),
        ({"served_model_id": "a\x7fb"}, "control"),
        # Cf (zero-width, bidi override) and Zl/Zp (line and paragraph separator) are invisible in
        # a log or a diff; inside the text they are not stripped, so the category check refuses.
        ({"served_model_id": "a\u200bb"}, "format or separator"),
        ({"served_model_id": "a\u202eb"}, "format or separator"),
        ({"served_model_id": "a\u2028b"}, "format or separator"),
        ({"served_model_id": "a\u2029b"}, "format or separator"),
        ({"artifact_proof": "reported_root", "reported_root": "o/a\u200bb"}, "format or sepa"),
        ({"family": "llama 3"}, "family"),
        ({"family": ""}, "family"),
        ({"family": "qwen3-vl\u200b"}, "family"),
        ({"variant": "/8b"}, "variant"),
        ({"variant": None}, "variant"),
        ({"served_model_id": "qwen35-2b"}, REGISTRY_ID_RESERVED_CODE),
        ({"served_model_id": "qwen38-27b"}, REGISTRY_ID_RESERVED_CODE),
        ({"served_model_id": 7}, "valid string"),
        ({"served_model_id": None}, "valid string"),
        ({"name_proof": "alias"}, "name_proof"),
        ({"name_proof": "Server_Reply"}, "name_proof"),
        ({"artifact_proof": "revision"}, "artifact_proof"),
        ({"artifact_proof": "reported_root"}, ARTIFACT_UNPROVEN_CODE),
        ({"reported_root": REPOSITORY}, ARTIFACT_UNPROVEN_CODE),
        ({"artifact_proof": "reported_root", "reported_root": f"{REPOSITORY} "}, "whitespace"),
        ({"artifact_proof": "reported_root", "reported_root": 7}, "valid string"),
    ],
)
def test_an_invalid_block_is_refused(changes: dict[str, Any], message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        ServedModelExpectation.model_validate(EXPECTATION | changes)


@given(st.text(max_size=300))
def test_property_a_block_never_normalises_or_keeps_an_unclean_id(text: str) -> None:
    try:
        block = ServedModelExpectation.model_validate(EXPECTATION | {"served_model_id": text})
    except ValidationError:
        assert (
            not text
            or len(text) > MAX_SERVED_TEXT
            or text != text.strip()
            or any(unicodedata.category(c) in {"Cc", "Cs", "Cf", "Zl", "Zp"} for c in text)
            or text in APPROVED_VLM_GGUF_IDENTITIES
        )
        return
    assert block.served_model_id == text
    assert text and text == text.strip() and len(text) <= MAX_SERVED_TEXT
    assert not any(unicodedata.category(c) in {"Cc", "Cs", "Cf", "Zl", "Zp"} for c in text)


@given(st.sampled_from(["\u200b", "\u200d", "\u2060", "\ufeff", "\u202e", "\u2028", "\u2029"]))
def test_property_an_invisible_character_anywhere_in_the_id_is_refused(character: str) -> None:
    # Inside the text (never at its ends, where strip() already catches the separators).
    with pytest.raises(ValidationError):
        ServedModelExpectation.model_validate(
            EXPECTATION | {"served_model_id": f"qwen3{character}vl"}
        )


# ---- the per-runtime proof table ----

_ALLOWED = [
    ("vllm", "external", "server_reply", "declared_only"),
    ("vllm", "external", "declared_gateway_listing", "declared_only"),
    ("vllm", "attached", "gateway_listing", "declared_only"),
    ("vllm", "attached", "gateway_listing", "reported_root"),
    ("sglang", "external", "declared_gateway_listing", "declared_only"),
    ("sglang", "attached", "gateway_listing", "declared_only"),
]
_REFUSED = [
    ("llama_cpp", "external", "server_reply", "declared_only", REGISTRY_ONLY_CODE),
    ("llama_cpp", "managed_local", "server_reply", "declared_only", REGISTRY_ONLY_CODE),
    ("vllm", "managed_local", "server_reply", "declared_only", REGISTRY_ONLY_CODE),
    ("sglang", "external", "server_reply", "declared_only", NAME_UNPROVEN_CODE),
    ("sglang", "attached", "server_reply", "declared_only", NAME_UNPROVEN_CODE),
    ("vllm", "attached", "server_reply", "declared_only", NAME_UNPROVEN_CODE),
    # The listing of an external endpoint is never read here, so only the declared label fits it;
    # an attached deployment's poll is the one that reads it, so the declared label never fits.
    ("vllm", "external", "gateway_listing", "declared_only", NAME_UNPROVEN_CODE),
    ("sglang", "external", "gateway_listing", "declared_only", NAME_UNPROVEN_CODE),
    ("vllm", "attached", "declared_gateway_listing", "declared_only", NAME_UNPROVEN_CODE),
    ("sglang", "attached", "declared_gateway_listing", "declared_only", NAME_UNPROVEN_CODE),
    ("vllm", "external", "server_reply", "reported_root", ARTIFACT_UNPROVEN_CODE),
    ("vllm", "external", "declared_gateway_listing", "reported_root", ARTIFACT_UNPROVEN_CODE),
    ("sglang", "attached", "gateway_listing", "reported_root", ARTIFACT_UNPROVEN_CODE),
    ("sglang", "external", "declared_gateway_listing", "reported_root", ARTIFACT_UNPROVEN_CODE),
]


def _block(name_proof: str, artifact_proof: str) -> ServedModelExpectation:
    return ServedModelExpectation.model_validate(
        EXPECTATION
        | {
            "name_proof": name_proof,
            "artifact_proof": artifact_proof,
            "reported_root": REPOSITORY if artifact_proof == "reported_root" else None,
        }
    )


@pytest.mark.parametrize(("runtime", "mode", "name", "artifact"), _ALLOWED)
def test_the_proof_table_allows_what_the_runtime_can_deliver(
    runtime: Any, mode: Any, name: str, artifact: str
) -> None:
    _block(name, artifact).require_fits(runtime, mode)


@pytest.mark.parametrize(("runtime", "mode", "name", "artifact", "code"), _REFUSED)
def test_the_proof_table_refuses_a_label_the_runtime_cannot_deliver(
    runtime: Any, mode: Any, name: str, artifact: str, code: str
) -> None:
    with pytest.raises(ValueError, match=code):
        _block(name, artifact).require_fits(runtime, mode)


def test_the_table_records_the_research_verdict() -> None:
    assert RUNTIME_SERVED_PROOFS["vllm"].reply_model_server_owned
    assert not RUNTIME_SERVED_PROOFS["sglang"].reply_model_server_owned
    assert not RUNTIME_SERVED_PROOFS["llama_cpp"].supports_served_model
    assert {r for r, p in RUNTIME_SERVED_PROOFS.items() if p.listing_root_is_model_argument} == {
        "vllm"
    }


# ---- profile loading: override and refusal (config audit) ----


def test_the_committed_example_loads_with_a_non_registry_model() -> None:
    settings = load_runtime_settings(EXAMPLE, ROOT).settings
    vision = settings.require_vision()
    assert vision.served_model is not None and vision.served_model.served_model_id == SERVED
    assert vision.model_alias == SERVED and settings.verification.model_id == SERVED
    assert vision.artifact_repository == REPOSITORY and vision.artifact_revision == REVISION


def test_a_profile_without_the_block_keeps_the_registry_rule_and_its_digest() -> None:
    settings = load_runtime_settings("configs/dev.yaml", ROOT).settings
    assert settings.require_vision().served_model is None
    assert "served_model" not in settings.model_dump(mode="json")["vision"]
    # The registry rule still refuses an unregistered id and a foreign safetensors source.
    raw = _dump("configs/vlm-vllm.example.yaml")
    raw["verification"]["model_id"] = SERVED
    refused(raw, "approved VLM id")
    raw = _dump("configs/vlm-vllm.example.yaml")
    raw["vision"]["artifact_repository"] = REPOSITORY
    refused(raw, "pinned repository revision")


@pytest.mark.parametrize(
    ("section", "key", "value", "message"),
    [
        ("vision", "model_alias", SERVED.upper(), IDENTITY_MISMATCH_CODE),
        ("vision", "model_alias", f"./{SERVED}", IDENTITY_MISMATCH_CODE),
        ("vision", "model_alias", SERVED[:-1], IDENTITY_MISMATCH_CODE),
        ("verification", "model_id", SERVED[:-1], IDENTITY_MISMATCH_CODE),
        ("verification", "model_id", f"{SERVED}x", IDENTITY_MISMATCH_CODE),
        ("verification", "model_id", "qwen35-2b", IDENTITY_MISMATCH_CODE),
        ("verification", "model_id", SERVED.upper(), "should match pattern"),
        ("vision", "artifact_repository", None, "artifact_repository"),
        ("vision", "artifact_repository", "no-owner", "artifact_repository"),
        ("vision", "artifact_repository", f"{REPOSITORY}/extra", "artifact_repository"),
        ("vision", "artifact_revision", None, "artifact_revision"),
        ("vision", "artifact_revision", REVISION.upper(), "artifact_revision"),
        ("vision", "artifact_revision", REVISION[:-1], "artifact_revision"),
        ("vision", "artifact_revision", "main", "artifact_revision"),
        ("vision", "gguf_model_path", "./models/x.gguf", "cannot claim local artifacts"),
        ("vision", "weight_quantization", None, "explicit weight_quantization"),
    ],
)
def test_the_connection_ids_and_source_must_agree_with_the_block(
    section: str, key: str, value: Any, message: str
) -> None:
    raw = served_vllm()
    raw[section][key] = value
    refused(raw, message)


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("task", "text_chat", "descriptor_connection_identity_mismatch"),
        ("format", "gguf", "descriptor_connection_identity_mismatch"),
        ("quantization", "fp8", "descriptor_connection_identity_mismatch"),
        ("runtime", "sglang", "descriptor_connection_identity_mismatch"),
        ("runtime_revision", "0" * 40, "descriptor_connection_identity_mismatch"),
        ("endpoint_mode", "attached", "descriptor_connection_identity_mismatch"),
        ("artifact_repository", "someone/else", "descriptor_connection_identity_mismatch"),
        ("artifact_revision", "1" * 40, "descriptor_connection_identity_mismatch"),
    ],
)
def test_a_descriptor_that_claims_another_model_or_source_is_refused(
    field: str, value: Any, message: str
) -> None:
    raw = served_vllm()
    for descriptor in raw["vlm"]["providers"].values():
        descriptor[field] = value
    refused(raw, message)


def test_a_descriptor_id_must_equal_the_pinned_id_byte_for_byte() -> None:
    # The load-time cross-check of the verification id fires first, so the descriptor method (also
    # run when a stored call identity is revalidated) is exercised directly.
    settings = load_runtime_settings(EXAMPLE, ROOT).settings
    vision = settings.require_vision()
    (label,) = settings.vlm.providers
    descriptor = settings.vlm.providers[label]
    descriptor.require_supported(vision)
    for wrong in (SERVED.upper(), f"{SERVED} ", f"./{SERVED}", "qwen35-2b", REPOSITORY):
        changed = descriptor.model_copy(update={"model_id": wrong})
        with pytest.raises(UnsupportedVlmSetupError, match="served_model_id_differs"):
            changed.require_supported(vision)


def test_a_stored_alias_is_the_stripped_text_so_the_exact_comparison_sees_one_value() -> None:
    # ``VisionSettings`` strips surrounding whitespace once, at load; the stored value is what
    # is sent, compared and digested, so no second spelling of the alias exists afterwards.
    raw = served_vllm()
    raw["vision"]["model_alias"] = f" {SERVED} "
    assert RuntimeSettings.model_validate(raw).require_vision().model_alias == SERVED


def test_a_declared_hash_table_is_allowed_and_a_malformed_one_is_not() -> None:
    raw = served_vllm()
    for descriptor in raw["vlm"]["providers"].values():
        descriptor["artifact_hashes"] = {"checkpoint": "a" * 64}
    RuntimeSettings.model_validate(raw)
    for descriptor in raw["vlm"]["providers"].values():
        descriptor["artifact_hashes"] = {"checkpoint": "A" * 64}
    refused(raw, "SHA-256")


def test_an_empty_hash_table_is_still_refused_on_the_registry_path() -> None:
    raw = _dump("configs/dev.yaml")
    for descriptor in raw["vlm"]["providers"].values():
        descriptor["artifact_hashes"] = {}
    refused(raw, "unqualified_artifact_or_runtime_identity")


@pytest.mark.parametrize(
    "profile",
    [
        "configs/vlm-vllm.example.yaml",
        "configs/vlm-sglang.example.yaml",
        ATTACHED,
    ],
)
def test_an_empty_hash_table_is_refused_on_the_registry_safetensors_path(profile: str) -> None:
    # R2 fix round 1 (rev2 #1): the safetensors registry path never reaches ``require_supported``,
    # so the empty table is refused where the descriptor meets a connection without a block.
    raw = _dump(profile)
    RuntimeSettings.model_validate(raw)
    for descriptor in raw["vlm"]["providers"].values():
        descriptor["artifact_hashes"] = {}
    refused(raw, "explicit SHA-256 identities")


def test_an_empty_table_loads_beside_a_block_but_a_second_connection_keeps_the_rule() -> None:
    RuntimeSettings.model_validate(served_vllm())
    RuntimeSettings.model_validate(served_attached())
    # A descriptor bound to a connection WITHOUT a block keeps the rule even when the primary
    # connection has one (the check is per connection, not per profile).
    raw = served_vllm()
    other = copy.deepcopy(_dump("configs/vlm-vllm.example.yaml")["vision"])
    raw["vlm"]["connections"] = {"other": other}
    primary = next(iter(raw["vlm"]["providers"].values()))
    second = copy.deepcopy(primary) | {
        "provider_id": "second",
        "connection": "other",
        "model_id": "qwen35-2b",
        "family": "qwen3.5",
        "variant": "2b",
        "artifact_repository": other["artifact_repository"],
        "artifact_revision": other["artifact_revision"],
        "quantization": other["weight_quantization"],
    }
    raw["vlm"]["providers"]["second"] = second
    refused(raw, "explicit SHA-256 identities")


def test_a_descriptor_family_or_variant_that_differs_from_the_block_is_refused() -> None:
    # R2 fix round 1 (rev2 #2): a descriptor labelled llama over the Qwen3-VL repository.
    for field, value in (("family", "llama"), ("variant", "70b"), ("family", "Qwen3-VL")):
        raw = served_vllm()
        for descriptor in raw["vlm"]["providers"].values():
            descriptor[field] = value
        refused(raw, "served_model_label_differs")
    raw = served_vllm()
    for descriptor in raw["vlm"]["providers"].values():
        descriptor.update(family="llama", variant="3.2")
    # The block, not the descriptor, is the declaration: moving both together still loads.
    raw["vision"]["served_model"].update(family="llama", variant="3.2")
    RuntimeSettings.model_validate(raw)
    # The stored-identity revalidation runs the same comparison.
    settings = load_runtime_settings(EXAMPLE, ROOT).settings
    (label,) = settings.vlm.providers
    changed = settings.vlm.providers[label].model_copy(update={"family": "llama"})
    with pytest.raises(UnsupportedVlmSetupError, match="served_model_label_differs"):
        changed.require_supported(settings.require_vision())


@pytest.mark.parametrize("registry_name", sorted(registered_vlm_names()))
def test_a_registry_name_is_refused_as_a_served_model_id(registry_name: str) -> None:
    # R2 fix round 1 (rev2 #3, PM ruling 1): a registry name on the 8B repository, ids agreeing.
    raw = served_vllm()
    _bind_served(raw, registry_name)
    raw["vision"]["served_model"]["served_model_id"] = registry_name
    refused(raw, REGISTRY_ID_RESERVED_CODE)


def test_every_name_a_registry_profile_uses_is_a_registered_name() -> None:
    # The class: the alias, the verification id and the descriptor ids of a registry profile are
    # all names the block must refuse (the set is the registry keys plus each entry's model_id).
    settings = load_runtime_settings("configs/dev.yaml", ROOT).settings
    used = {settings.require_vision().model_alias, settings.verification.model_id}
    used |= {descriptor.model_id for descriptor in settings.vlm.providers.values()}
    assert used and used <= registered_vlm_names()
    # The approved ids stay registered; the exact set follows the registry (next assertion).
    assert {
        APPROVED_QWEN_MODEL_ID,
        APPROVED_QWEN38_27B_MODEL_ID,
        QWEN4_LMF691_MODEL_ID,
    } <= registered_vlm_names()
    assert registered_vlm_names() == {
        *APPROVED_VLM_GGUF_IDENTITIES,
        *(entry.model_id for entry in APPROVED_VLM_GGUF_IDENTITIES.values()),
    }


PROBE_ID = "qwen3.5-2b-q4-k-m"


def test_the_reviewers_probe_verbatim_is_not_a_registry_name_so_it_loads_as_declared_only() -> None:
    # rev2 #3 probe: this id on the 8B repository with a block. No registry key, model_id, alias
    # or verification id equals it (model_artifacts.py:99-131; the 25 registry profiles use only
    # qwen35-2b), so the class rule cannot refuse it. It loads, and nothing can mistake it for
    # the registered 2B artifact: the block labels the artifact as declared and unproven.
    assert PROBE_ID not in registered_vlm_names()
    raw = served_vllm()
    _bind_served(raw, PROBE_ID)
    raw["vision"]["served_model"]["served_model_id"] = PROBE_ID
    assert raw["vision"]["artifact_repository"] == REPOSITORY
    resolved = _resolved(raw)
    identity = role_call_identity(resolved, "planner")
    assert identity["descriptor"]["model_id"] == PROBE_ID
    assert identity["served_model_proof"] == {
        "name_proof": "server_reply",
        "artifact_proof": "declared_only",
        "hash_proof": "none",
    }
    assert identity["identity_source"] == "configured_external_expectation"
    approved = APPROVED_VLM_GGUF_IDENTITIES["qwen35-2b"]
    assert identity["descriptor"]["artifact_repository"] != approved.repository


def test_the_attached_name_label_is_the_polled_one_and_the_external_label_is_declared() -> None:
    # R2 fix round 1 (rev1 #1): the evidence never says "gateway_listing" for a listing this process
    # did not read.
    attached = role_call_identity(_resolved(served_attached()), "planner")
    assert attached["served_model_proof"]["name_proof"] == "gateway_listing"
    external = role_call_identity(_resolved(served_sglang()), "planner")
    assert external["served_model_proof"]["name_proof"] == "declared_gateway_listing"
    assert external["connection"]["served_model"]["name_proof"] == "declared_gateway_listing"
    # Neither label is accepted on the other deployment.
    raw = served_sglang()
    raw["vision"]["served_model"]["name_proof"] = "gateway_listing"
    refused(raw, NAME_UNPROVEN_CODE)
    raw = served_attached()
    raw["vision"]["served_model"]["name_proof"] = "declared_gateway_listing"
    refused(raw, NAME_UNPROVEN_CODE)


@pytest.mark.parametrize("runtime", ["vllm", "sglang"])
def test_the_block_is_refused_on_llama_cpp_and_on_a_managed_connection(runtime: str) -> None:
    raw = _dump("configs/dev.yaml")
    raw["vision"]["served_model"] = EXPECTATION
    refused(raw, REGISTRY_ONLY_CODE)
    raw = served_vllm()
    raw["vision"].update(runtime=runtime, deployment_mode="managed_local")
    refused(raw, "registry|managed")


def test_sglang_needs_the_gateway_listing_because_its_reply_echoes_the_request() -> None:
    RuntimeSettings.model_validate(served_sglang())
    raw = served_sglang()
    raw["vision"]["served_model"]["name_proof"] = "server_reply"
    refused(raw, NAME_UNPROVEN_CODE)


def test_an_attached_deployment_loads_with_and_without_a_reported_root() -> None:
    for root in (REPOSITORY, None):
        settings = RuntimeSettings.model_validate(served_attached(root=root))
        vision = settings.require_vision()
        assert vision.served_model is not None and vision.served_model.reported_root == root
        assert attached_spec(vision).reported_root == root


def test_a_reported_root_is_refused_for_an_external_deployment() -> None:
    raw = served_vllm()
    raw["vision"]["served_model"].update(artifact_proof="reported_root", reported_root=REPOSITORY)
    refused(raw, ARTIFACT_UNPROVEN_CODE)


def test_an_attached_profile_must_use_the_listing_proof() -> None:
    raw = served_attached()
    raw["vision"]["served_model"]["name_proof"] = "server_reply"
    refused(raw, NAME_UNPROVEN_CODE)


# ---- role path, call identity and the reply check ----


def _resolved(raw: dict[str, Any]) -> Any:
    return resolve_runtime_settings(RuntimeSettings.model_validate(raw), ROOT)


def test_the_role_path_serves_a_pinned_model_and_labels_the_proof_in_the_identity() -> None:
    resolved = _resolved(served_vllm())
    selected = role_settings(resolved, "planner")
    assert selected.settings.require_vision().served_model is not None
    identity = role_call_identity(resolved, "planner")
    assert identity["identity_source"] == "configured_external_expectation"
    assert identity["descriptor"]["model_id"] == SERVED
    assert identity["connection"]["served_model"] == EXPECTATION
    assert identity["served_model_proof"] == {
        "name_proof": "server_reply",
        "artifact_proof": "declared_only",
        "hash_proof": "none",
    }
    validate_role_call_identity(identity, model=SERVED, runtime="vllm")
    with pytest.raises(ValueError, match="inconsistent"):
        validate_role_call_identity(identity, model=SERVED.upper(), runtime="vllm")


def _with_declared_hashes(raw: dict[str, Any]) -> dict[str, Any]:
    for descriptor in raw["vlm"]["providers"].values():
        descriptor["artifact_hashes"] = {"checkpoint": "a" * 64, "projector": "b" * 64}
    return raw


@pytest.mark.parametrize("make", [served_vllm, served_attached, served_sglang])
def test_a_hash_table_beside_a_block_is_labelled_declared_in_every_evidence_writer(
    make: Any,
) -> None:
    # R2 fix round 1 (PM ruling 2): declared hashes are never recorded as verified. Every writer
    # of the descriptor (the stored call identity, the client config's JSON that the completion
    # evidence embeds) carries ``hash_proof`` next to the digest-bound hashes.
    raw = _with_declared_hashes(make())
    resolved = _resolved(raw)
    identity = role_call_identity(resolved, "planner")
    assert identity["descriptor"]["artifact_hashes"] == {
        "checkpoint": "a" * 64,
        "projector": "b" * 64,
    }
    assert identity["served_model_proof"]["hash_proof"] == "declared"
    assert identity["served_model_proof"]["artifact_proof"] in {"declared_only", "reported_root"}
    config = qwen_client_config_from_settings(resolved, stage="planner")
    assert config.call_identity_json is not None
    recorded = json.loads(config.call_identity_json)
    assert recorded["served_model_proof"]["hash_proof"] == "declared"
    validate_role_call_identity(recorded, model=SERVED, runtime=recorded["descriptor"]["runtime"])
    # The label cannot be dropped, relabelled or set when no hash is declared.
    for tamper in (None, "none", "verified"):
        changed = copy.deepcopy(identity)
        if tamper is None:
            del changed["served_model_proof"]["hash_proof"]
        else:
            changed["served_model_proof"]["hash_proof"] = tamper
        with pytest.raises(ValueError, match="inconsistent"):
            validate_role_call_identity(
                changed, model=SERVED, runtime=identity["descriptor"]["runtime"]
            )
    bare = role_call_identity(_resolved(make()), "planner")
    assert bare["served_model_proof"]["hash_proof"] == "none"
    bare["served_model_proof"]["hash_proof"] = "declared"
    with pytest.raises(ValueError, match="inconsistent"):
        validate_role_call_identity(bare, model=SERVED, runtime=bare["descriptor"]["runtime"])


def test_a_registry_profile_records_no_hash_label_because_its_hashes_are_compared() -> None:
    identity = role_call_identity(_resolved(_dump("configs/dev.yaml")), "planner")
    assert "served_model_proof" not in identity
    assert set(identity["descriptor"]["artifact_hashes"]) == {"checkpoint", "projector"}


def test_a_tampered_identity_cannot_swap_the_pinned_model_or_its_proof() -> None:
    resolved = _resolved(served_vllm())
    identity = copy.deepcopy(role_call_identity(resolved, "planner"))
    identity["connection"]["served_model"]["artifact_proof"] = "reported_root"
    with pytest.raises(ValueError):
        validate_role_call_identity(identity, model=SERVED, runtime="vllm")
    identity = copy.deepcopy(role_call_identity(resolved, "planner"))
    identity["connection"]["served_model"]["served_model_id"] = "other"
    with pytest.raises(ValueError):
        validate_role_call_identity(identity, model=SERVED, runtime="vllm")
    # The named proof labels must agree with the connection: relabelled, dropped or invented.
    relabelled = copy.deepcopy(role_call_identity(resolved, "planner"))
    relabelled["served_model_proof"]["artifact_proof"] = "reported_root"
    dropped = copy.deepcopy(role_call_identity(resolved, "planner"))
    del dropped["served_model_proof"]
    for tampered in (relabelled, dropped):
        with pytest.raises(ValueError, match="inconsistent"):
            validate_role_call_identity(tampered, model=SERVED, runtime="vllm")
    registry = role_call_identity(_resolved(_dump("configs/dev.yaml")), "planner")
    assert "served_model_proof" not in registry
    validate_role_call_identity(registry, model="qwen35-2b", runtime="llama_cpp")
    registry["served_model_proof"] = {
        "name_proof": "server_reply",
        "artifact_proof": "declared_only",
        "hash_proof": "none",
    }
    with pytest.raises(ValueError, match="inconsistent"):
        validate_role_call_identity(registry, model="qwen35-2b", runtime="llama_cpp")


def test_the_role_call_is_refused_when_the_profile_loses_its_block() -> None:
    raw = served_vllm()
    resolved = _resolved(raw)
    identity = role_call_identity(resolved, "planner")
    del identity["connection"]["served_model"]
    with pytest.raises(ValueError):
        validate_role_call_identity(identity, model=SERVED, runtime="vllm")
    with pytest.raises((UnsupportedVlmSetupError, ValueError)):
        raw["vision"].pop("served_model")
        RuntimeSettings.model_validate(raw)


def _completion(model: object) -> dict[str, Any]:
    return {
        "id": "double",
        "model": model,
        "choices": [{"finish_reason": "stop", "message": {"content": "{}"}}],
        "usage": {"prompt_tokens": 1, "completion_tokens": 1},
    }


def _normalise(model: object) -> Any:
    config = qwen_client_config_from_settings(_resolved(served_vllm()), stage="planner")
    assert config.expected_model == SERVED
    return _normalize_completion_response(
        response=_completion(model),
        config=config,
        owner_run_id="test",
        stage="planner",
        evidence_sink=None,
    )


def test_the_reply_model_must_equal_the_pinned_id_exactly() -> None:
    owned = _normalise(SERVED)
    assert owned.model == SERVED
    # The call identity is the descriptor's id, bound only because the reply matched.
    assert owned.model_identity == SERVED


@pytest.mark.parametrize(
    "spelling", [*_spellings(SERVED), "qwen35-2b", "Qwen/Qwen3-VL-8B-Instruct"]
)
def test_any_other_reply_spelling_is_a_model_mismatch(spelling: str) -> None:
    if spelling == SERVED:
        return
    with pytest.raises(Exception, match="unexpected model") as caught:
        _normalise(spelling)
    assert getattr(caught.value, "code", None) == "model_mismatch"


def test_a_reply_model_subclass_that_claims_equality_is_refused() -> None:
    with pytest.raises(Exception, match="unexpected model"):
        _normalise(_EqualsEverything("another"))


# ---- the attached poll (the one probe that can read /v1/models) ----


def _models_body(identifier: object, root: object = ..., **extra: object) -> bytes:
    entry: dict[str, object] = {"id": identifier, "object": "model", **extra}
    if root is not ...:
        entry["root"] = root
    return json.dumps({"object": "list", "data": [entry]}).encode()


def test_a_pinned_root_must_match_exactly_and_none_asks_for_nothing() -> None:
    body = _models_body(SERVED, REPOSITORY)
    require_listed_served_model(body, SERVED, REPOSITORY)
    require_listed_served_model(body, SERVED, None)
    require_listed_served_model(_models_body(SERVED), SERVED, None)


@pytest.mark.parametrize(
    "root",
    [
        REPOSITORY.lower(),
        f"{REPOSITORY} ",
        f"./{REPOSITORY}",
        f"{REPOSITORY}/",
        "/models/qwen3-vl-8b-instruct",
        REPOSITORY.replace("/", "\\"),
        "",
        None,
        7,
        [REPOSITORY],
        {"root": REPOSITORY},
    ],
)
def test_any_other_root_is_an_identity_mismatch(root: object) -> None:
    with pytest.raises(BackendIdentityError):
        require_listed_served_model(_models_body(SERVED, root), SERVED, REPOSITORY)


def test_a_listing_without_a_root_fails_when_one_is_pinned() -> None:
    with pytest.raises(BackendIdentityError):
        require_listed_served_model(_models_body(SERVED), SERVED, REPOSITORY)


def test_the_alias_check_still_runs_first() -> None:
    with pytest.raises(BackendIdentityError):
        require_listed_served_model(_models_body(SERVED.upper(), REPOSITORY), SERVED, REPOSITORY)
    with pytest.raises(BackendProtocolError):
        require_listed_served_model(b"[]", SERVED, REPOSITORY)


@given(st.text(max_size=20), st.text(max_size=20))
def test_property_a_root_passes_only_when_byte_equal(pinned: str, listed: str) -> None:
    body = _models_body(SERVED, listed)
    if pinned == listed:
        require_listed_served_model(body, SERVED, pinned)
    else:
        with pytest.raises(BackendIdentityError):
            require_listed_served_model(body, SERVED, pinned)


@pytest.mark.parametrize(("root", "ready"), [(REPOSITORY, True), (REPOSITORY.lower(), False)])
def test_the_poll_is_not_ready_when_the_listed_root_differs(root: str, ready: bool) -> None:
    vision = RuntimeSettings.model_validate(served_attached()).require_vision()
    routes = good_routes("vllm")
    routes["/v1/models"] = (200, _models_body(SERVED, root))
    backend = AttachedBackend(
        attached_spec(vision), transport=ScriptedTransport(routes), clock=FakeClock()
    )
    reading = backend.poll_once()
    assert reading.ready is ready
    assert reading.reason == (None if ready else "backend_identity_mismatch")


def test_a_declared_only_attached_profile_does_not_read_the_root() -> None:
    vision = RuntimeSettings.model_validate(served_attached(root=None)).require_vision()
    routes = good_routes("vllm")
    routes["/v1/models"] = (200, _models_body(SERVED, "anything-the-server-reports"))
    backend = AttachedBackend(
        attached_spec(vision), transport=ScriptedTransport(routes), clock=FakeClock()
    )
    assert backend.poll_once().ready
