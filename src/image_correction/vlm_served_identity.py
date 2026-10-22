"""Pinned expectation of a served OpenAI-compatible model (R3-VLM-NEUTRAL R2; decisions 454, 456).

A vLLM or SGLang server serves whatever its operator started it with, so the profile pins what it
expects instead of a source registry naming one model. The expectation carries the exact served
id and says, per field, how far the runtime can prove it. Nothing here normalises a spelling: an
id or root matches only when it is a ``str`` byte-equal to the pinned one.

Runtime facts (primary sources: ``docs/note/R3-served-model-identity.md``):

* vLLM v0.30.0 answers a chat call with its first served name (never the request's) and lists
  ``root`` = the raw ``--model`` argument; it reports no revision or hash.
* SGLang v0.5.20 echoes the *request's* ``model`` in a chat reply, so only its ``/v1/models``
  listing (``id`` = ``root`` = the served name) proves the name; it reports no artifact field.
* llama.cpp is not covered: a managed GGUF is proven by the supervisor's sha256 manifest and an
  external ``llama-server`` reports only a size/parameter fingerprint.
"""

from __future__ import annotations

import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, StrictStr, model_validator

from .model_artifacts import APPROVED_VLM_GGUF_IDENTITIES
from .vlm_runtime import VlmRuntime

# server_reply: the runtime's own reply names the model (vLLM external). gateway_listing: this
# process polls the project VLM gateway's /v1/models (attached only). declared_gateway_listing: the
# admin claims the external endpoint is such a gateway; nothing here reads its listing.
NameProof = Literal["server_reply", "gateway_listing", "declared_gateway_listing"]
ArtifactProof = Literal["declared_only", "reported_root"]
DeploymentMode = Literal["managed_local", "external", "attached"]

# Protocol-bound: fixed refusal codes, the first token of every message of this module.
REGISTRY_ONLY_CODE = "served_model_registry_only"
NAME_UNPROVEN_CODE = "served_name_unproven"
ARTIFACT_UNPROVEN_CODE = "served_artifact_unproven"
IDENTITY_MISMATCH_CODE = "served_model_identity_mismatch"
REGISTRY_ID_RESERVED_CODE = "served_model_id_registered"

# Parser-bound: the longest id or root text (the client's own bound on ``expected_model``).
MAX_SERVED_TEXT = 256
# Parser-bound: the descriptor's own pattern for ``family`` and ``variant``.
_LABEL_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$"
_UNCLEAN_CATEGORIES = frozenset({"Cc", "Cs", "Cf", "Zl", "Zp"})


@dataclass(frozen=True, slots=True)
class RuntimeServedProof:
    """What one runtime can prove about the model it serves (protocol-bound, from the research)."""

    # May a profile pin a non-registry model on this runtime at all.
    supports_served_model: bool
    # Is the chat reply's ``model`` owned by the server (never the request's echo).
    reply_model_server_owned: bool
    # Does the ``/v1/models`` entry carry the raw ``--model`` argument as ``root``.
    listing_root_is_model_argument: bool


RUNTIME_SERVED_PROOFS: Mapping[VlmRuntime, RuntimeServedProof] = {
    "llama_cpp": RuntimeServedProof(False, True, False),
    "vllm": RuntimeServedProof(True, True, True),
    "sglang": RuntimeServedProof(True, False, False),
}


def registered_vlm_names() -> frozenset[str]:
    """Every name a registry entry answers to: its key and its ``model_id``.

    The registry's ``model_id`` is also the managed wire alias and the id a registry profile's
    verification and descriptors carry (``model_artifacts.py``: one id per entry, no second
    alias field), so these two sources are every name the registry uses.
    """

    return frozenset(APPROVED_VLM_GGUF_IDENTITIES) | frozenset(
        entry.model_id for entry in APPROVED_VLM_GGUF_IDENTITIES.values()
    )


def served_text_matches(expected: object, actual: object) -> bool:
    """True only for two plain ``str`` values that are code-point equal.

    No case folding, Unicode normalisation, stripping, path handling or alias lookup: a
    ``str`` subclass (which could override ``==``), bytes and a name that merely resolves to the
    same model are all different identities.
    """

    return type(expected) is str and type(actual) is str and expected == actual


def _plain_text(value: str, label: str) -> str:
    if not value or len(value) > MAX_SERVED_TEXT:
        raise ValueError(
            f"{label} must be a non-empty text of at most {MAX_SERVED_TEXT} characters"
        )
    if value != value.strip():
        raise ValueError(f"{label} must not start or end with whitespace")
    # Cc/Cs controls and surrogates, Cf format characters (zero-width, bidi override), Zl/Zp
    # line and paragraph separators: invisible in a log or a diff, never part of a served id.
    if any(unicodedata.category(character) in _UNCLEAN_CATEGORIES for character in value):
        raise ValueError(
            f"{label} must not contain control, surrogate, format or separator characters"
        )
    return value


class ServedModelExpectation(BaseModel):
    """``vision.served_model``: every field is required, none has a default."""

    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    served_model_id: StrictStr
    # Model labels the evidence records; no registry entry exists to derive them from, so the
    # block declares them and every descriptor of the connection must carry the same text.
    family: StrictStr = Field(pattern=_LABEL_PATTERN)
    variant: StrictStr = Field(pattern=_LABEL_PATTERN)
    name_proof: NameProof
    artifact_proof: ArtifactProof
    reported_root: StrictStr | None

    @model_validator(mode="before")
    @classmethod
    def declare_every_field(cls, value: object) -> object:
        if isinstance(value, Mapping) and set(cls.model_fields).difference(value):
            raise ValueError("vision.served_model must declare every field explicitly")
        return value

    @model_validator(mode="after")
    def validate_text_and_root(self) -> ServedModelExpectation:
        _plain_text(self.served_model_id, "vision.served_model.served_model_id")
        if self.served_model_id in registered_vlm_names():
            # A registry name means the registry's hashed artifact; a block (declared, unproven)
            # must never wear that identity, whatever repository it points at.
            raise ValueError(
                f"{REGISTRY_ID_RESERVED_CODE}: {self.served_model_id} is a registered VLM id; "
                "a served_model block names a model the registry does not"
            )
        if self.artifact_proof == "reported_root":
            if self.reported_root is None:
                raise ValueError(
                    f"{ARTIFACT_UNPROVEN_CODE}: artifact_proof reported_root needs a reported_root"
                )
            _plain_text(self.reported_root, "vision.served_model.reported_root")
        elif self.reported_root is not None:
            raise ValueError(
                f"{ARTIFACT_UNPROVEN_CODE}: reported_root is set but artifact_proof is "
                "declared_only; a root the runtime is never asked for would be ignored"
            )
        return self

    def require_fits(self, runtime: VlmRuntime, deployment_mode: DeploymentMode) -> None:
        """Refuse a proof label the runtime and deployment cannot deliver (fail closed)."""

        rule = RUNTIME_SERVED_PROOFS[runtime]
        if not rule.supports_served_model:
            raise ValueError(
                f"{REGISTRY_ONLY_CODE}: {runtime} serves only a registered model; its managed "
                "artifact is proven by the supervisor manifest, not by a served-model block"
            )
        if deployment_mode == "managed_local":
            raise ValueError(f"{REGISTRY_ONLY_CODE}: a managed-local deployment is registry-bound")
        if deployment_mode == "attached":
            if self.name_proof != "gateway_listing":
                raise ValueError(
                    f"{NAME_UNPROVEN_CODE}: an attached deployment proves the name through its "
                    "own /v1/models poll; name_proof must be gateway_listing (a declared "
                    "listing is for external endpoints)"
                )
        elif self.name_proof == "gateway_listing":
            raise ValueError(
                f"{NAME_UNPROVEN_CODE}: this process never polls the listing of an external "
                "endpoint; declare name_proof declared_gateway_listing for a claimed gateway"
            )
        elif self.name_proof == "server_reply" and not rule.reply_model_server_owned:
            raise ValueError(
                f"{NAME_UNPROVEN_CODE}: {runtime} echoes the request's model in its reply, so "
                "the reply proves nothing; use name_proof declared_gateway_listing behind the "
                "VLM gateway"
            )
        if self.artifact_proof == "reported_root" and not (
            rule.listing_root_is_model_argument and deployment_mode == "attached"
        ):
            raise ValueError(
                f"{ARTIFACT_UNPROVEN_CODE}: only an attached vLLM listing reports a root; "
                "declare artifact_proof declared_only for this runtime and deployment"
            )


__all__ = [
    "ARTIFACT_UNPROVEN_CODE",
    "IDENTITY_MISMATCH_CODE",
    "MAX_SERVED_TEXT",
    "NAME_UNPROVEN_CODE",
    "REGISTRY_ID_RESERVED_CODE",
    "REGISTRY_ONLY_CODE",
    "RUNTIME_SERVED_PROOFS",
    "ArtifactProof",
    "NameProof",
    "RuntimeServedProof",
    "ServedModelExpectation",
    "registered_vlm_names",
    "served_text_matches",
]
