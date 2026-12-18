"""6a invariant tests: real durable authority/store, synthetic images, no transports."""

from __future__ import annotations

import asyncio
import dataclasses
import gc
import hashlib
import logging
import os
import pickle
from contextlib import suppress
from contextvars import copy_context
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from uuid import uuid4
from weakref import ref as weakref

import pytest
from hypothesis import settings
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, invariant, rule
from pydantic import BaseModel, TypeAdapter, ValidationError

from image_correction.auto_reference_access import (
    _SCOPE,
    AutomaticReferenceImage,
    ReferenceWireValue,
    release_to_transport,
)
from image_correction.config import CorrectionReferenceSettings
from image_correction.correction_jobs import AutoReferencePurgeError, AutoReferenceRevokedError
from image_correction.correction_pipeline import CorrectionPipeline, PipelineStatus
from image_correction.deterministic_composite import NATIVE_ONLY_PRESERVATION
from image_correction.editor_contracts import ImagePayload
from image_correction.reference_downscale import ReferenceCap, cap_request_references
from image_correction.reviewed_authorizations import ReviewedExecutionRegistry
from tests.unit.auto_reference_doubles import NOW, Ref, png
from tests.unit.test_auto_reference_authority import prepared_at
from tests.unit.test_auto_reference_config import _references
from tests.unit.test_auto_reference_execution import Stored, _prepare, _resolved, _support
from tests.unit.test_auto_reference_revocation import revoke
from tests.unit.test_auto_reference_use_guard import OPERATIONS, attempt_for


def first_image(prepared):
    return next(iter(prepared.images.values())).image


def gate_read(image):
    """Read through the release gate; the recording invocation is the test transport."""
    return release_to_transport(ReferenceWireValue(image, "bytes"), lambda value: value)


@pytest.mark.parametrize("change", ["unregistered", "expired_claim", "route", "config", "actor"])
def test_mint_resolves_registered_exact_authorization(tmp_path, change):
    stored, _, prepared = prepared_at(tmp_path)
    auth = stored.authorization
    material = stored.registry.auto_reference_material(auth)
    updates = {
        "unregistered": {"authorization_id": "never-registered"},
        "expired_claim": {"expires_at": NOW - timedelta(seconds=1)},
        "route": {"service_id": "another-route"},
        "config": {"config_sha256": "f" * 64},
        "actor": {"actor_id": "another-actor"},
    }[change]
    claim = replace(auth, **updates)
    with pytest.raises(AutoReferenceRevokedError):
        stored.registry.auto_reference_use(claim, material)
    # Exact F1 sequence: a forged claim and material derived from that same claim
    # must not validate each other without consulting the durable authorization.
    with pytest.raises(AutoReferenceRevokedError):
        claimed_material = stored.registry.auto_reference_material(claim)
        stored.registry.auto_reference_use(claim, claimed_material)
    assert prepared.use is not None


def test_new_issuer_with_stale_config_cannot_read_or_mint(tmp_path):
    stored, _, _ = prepared_at(tmp_path)
    registry = ReviewedExecutionRegistry(
        stored.store,
        config_sha256="f" * 64,
        now=lambda: NOW,
        reference_settings=CorrectionReferenceSettings.model_validate(_references()),
    )
    with pytest.raises(AutoReferenceRevokedError):
        registry.auto_reference_material(stored.authorization)


@pytest.mark.parametrize("surface", ["read_artifact", "artifact_path"])
def test_generic_store_surfaces_refuse_even_during_an_admitted_call(tmp_path, surface):
    stored, _, prepared = prepared_at(tmp_path)
    image = first_image(prepared)
    read = getattr(stored.store, surface)
    with pytest.raises(AutoReferenceRevokedError):
        read(image.blob.artifact_id)

    def consumer():
        with pytest.raises(AutoReferenceRevokedError):
            read(image.blob.artifact_id)
        assert hashlib.sha256(gate_read(image)).hexdigest() == image.blob.sha256

    prepared.use.dispatch(consumer)


@pytest.mark.parametrize(
    "field",
    [
        "job_id",
        "bundle_id",
        "blob_sha256",
        "consumer",
        "route",
        "authorization_id",
        "lease",
    ],
)
def test_every_store_lease_binding_is_required(tmp_path, field):
    stored, _, prepared = prepared_at(tmp_path)
    image = first_image(prepared)

    def consumer():
        scope = _SCOPE.get()
        assert scope is not None
        values = {
            "lease": scope.lease,
            "job_id": image.blob.job_id,
            "bundle_id": image.blob.bundle_id,
            "blob_sha256": image.blob.sha256,
            "consumer": consumer,
            "route": image.blob.route,
            "authorization_id": image.blob.authorization_id,
        }
        values[field] = (
            replace(scope.lease)
            if field == "lease"
            else (lambda: None)
            if field == "consumer"
            else "foreign"
        )
        with pytest.raises(AutoReferenceRevokedError):
            stored.store.read_auto_reference_image(image.blob.artifact_id, **values)
        assert gate_read(image) == stored.built.blobs[image.blob.sha256]

    prepared.use.dispatch(consumer)


@pytest.mark.parametrize("operation", OPERATIONS)
def test_model_copy_cannot_replace_approved_material_with_validated_bytes(tmp_path, operation):
    attempt = attempt_for(tmp_path, operation, composite=False)
    request = attempt.work.edit_request
    original = request.references[0]
    descriptor = original.image.descriptor
    data = png(999, descriptor.size.width, descriptor.size.height)
    payload = ImagePayload(
        descriptor=descriptor.model_copy(
            update={"sha256": hashlib.sha256(data).hexdigest(), "byte_count": len(data)}
        ),
        data=data,
    )
    request = request.model_copy(
        update={
            "references": (
                original.model_copy(update={"image": payload}),
                *request.references[1:],
            )
        }
    )
    changed = attempt.work.model_copy(update={"edit_request": request})
    changed.validate_frozen_input_shape()
    with pytest.raises(AutoReferenceRevokedError):
        attempt.stored.registry.validate_auto_reference_request(attempt.prepared.use, request)
    calls = []

    def forbidden(*args, **kwargs):
        calls.append(True)
        pytest.fail("unapproved bytes reached a consumer")

    result = CorrectionPipeline(
        auto_reference_store=attempt.stored.store,
        editor=forbidden,
        technical_verifier=forbidden,
        visual_verifier=forbidden,
        preservation=NATIVE_ONLY_PRESERVATION,
    ).run(changed)
    assert result.status is PipelineStatus.FAILED
    assert result.reason_codes == ("auto_reference_authority_revoked",)
    assert not calls


def test_serialization_vars_variadics_and_copies_cannot_extract_bytes(tmp_path):
    attempt = attempt_for(tmp_path, OPERATIONS[0], composite=False)
    image = attempt.work.edit_request.references[0].image
    snapshot = attempt.work.model_dump(mode="python")
    revoke(attempt.stored)

    def indirect(carrier):
        return carrier.model_dump(mode="python")["references"][0]["image"]["data"]

    def variadic(*values, **kwargs):
        return gate_read(values[0]) if values else gate_read(kwargs["carrier"])

    with pytest.raises(KeyError):
        indirect(attempt.work.edit_request)
    with pytest.raises(TypeError):
        vars(image)
    # The carrier has no byte accessor at all; the gate refuses outside a dispatch.
    with pytest.raises(AttributeError):
        _ = image.data
    for reader in (
        lambda: gate_read(image),
        lambda: variadic(image),
        lambda: variadic(carrier=image),
        lambda: gate_read(replace(image)),
    ):
        with pytest.raises(AutoReferenceRevokedError):
            reader()
    assert "data" not in snapshot["edit_request"]["references"][0]["image"]


def test_captured_context_and_lease_expire_on_dispatch_exit(tmp_path):
    stored, _, prepared = prepared_at(tmp_path)
    image = first_image(prepared)
    context = prepared.use.dispatch(copy_context)
    with pytest.raises(AutoReferenceRevokedError):
        context.run(gate_read, image)
    assert not stored.store._auto_reference_leases


def test_every_read_resolves_again_inside_one_dispatch(tmp_path):
    stored, _, prepared = prepared_at(tmp_path)
    image = first_image(prepared)

    def consumer():
        assert gate_read(image)
        stored.registry._config_sha256 = "f" * 64
        with pytest.raises(AutoReferenceRevokedError):
            gate_read(image)

    with pytest.raises(AutoReferenceRevokedError):
        prepared.use.dispatch(consumer)


def test_async_consumer_inherits_only_the_live_scope(tmp_path):
    _stored, _, prepared = prepared_at(tmp_path)
    image = first_image(prepared)

    async def consume():
        return hashlib.sha256(gate_read(image)).hexdigest()

    assert prepared.use.dispatch(lambda: asyncio.run(consume())) == image.blob.sha256


def test_transform_provenance_is_recreated_and_never_caches_bytes(tmp_path):
    attempt = attempt_for(tmp_path, OPERATIONS[0], composite=False)
    request = attempt.work.edit_request
    cap = ReferenceCap(
        max_pixels=4,
        size_multiple=1,
        max_decode_pixels=4096,
        max_aspect_error=0.05,
        size_policy="one_size",
    )
    transformed, records = attempt.prepared.use.dispatch(cap_request_references, request, cap)
    assert all(record.downscaled for record in records)
    image = transformed.references[0].image
    assert isinstance(image, AutomaticReferenceImage) and image.transforms
    assert all(not isinstance(getattr(image, f.name), bytes) for f in dataclasses.fields(image))
    with pytest.raises(AutoReferenceRevokedError):
        gate_read(image)
    digest = attempt.prepared.use.dispatch(lambda: hashlib.sha256(gate_read(image)).hexdigest())
    assert digest == records[0].sent_sha256
    forged = replace(image, transforms=())
    with pytest.raises(AutoReferenceRevokedError):
        attempt.prepared.use.dispatch(gate_read, forged)
    revoke(attempt.stored)
    with pytest.raises(AutoReferenceRevokedError):
        attempt.prepared.use.dispatch(gate_read, image)


def test_materialized_input_is_frozen_redacted_and_never_a_validation_input(tmp_path, caplog):
    stored, _, prepared = prepared_at(tmp_path)
    image = first_image(prepared)
    logger = logging.getLogger("a6a.synthetic.consumer")
    with caplog.at_level(logging.DEBUG):

        def consume():
            value = ReferenceWireValue(image, "bytes")
            assert not isinstance(value, BaseModel)
            assert type(value) is ReferenceWireValue
            # The recipe holds the carrier and the encoding name, never bytes.
            assert not hasattr(value, "data") and not hasattr(value, "_data")
            logger.debug("wire=%r carrier=%r", value, image)
            with pytest.raises(AttributeError, match="immutable"):
                value.data = b"changed"
            with pytest.raises(TypeError, match="serialized"):
                pickle.dumps(value)
            with pytest.raises(ValidationError) as caught:
                TypeAdapter(int).validate_python(value)
            logger.debug("validation=%s errors=%r", caught.value, caught.value.errors())
            logger.debug("validation-json=%s", caught.value.json())
            assert "redacted" in str(caught.value)

        prepared.use.dispatch(consume)
    for data in stored.built.blobs.values():
        assert repr(data) not in caplog.text
    assert "redacted" in caplog.text


@pytest.mark.parametrize("ttl,margin", [(17.0, 2.0), (0.5, 0.1)])
def test_nondefault_lease_ttl_and_margin_are_enforced(tmp_path, ttl, margin):
    stored, _, prepared = prepared_at(tmp_path)
    clock = [NOW]
    stored.registry._now = lambda: clock[0]
    grant = stored.registry._auto_reference_grant(prepared.use)
    # Re-mint from explicit settings; no runtime default or existing grant mutation.
    stored.registry._reference_settings = grant.settings.model_copy(
        update={
            "use_lease_ttl_seconds": ttl,
            "expiry_safety_margin_seconds": margin,
        }
    )
    use = stored.registry.auto_reference_use(stored.authorization, grant.material)
    prepared = replace(prepared, use=use)
    stored.registry.bind_auto_reference_allocation(use, prepared)
    image = first_image(prepared)
    read_after_deadline = []

    def consume():
        assert gate_read(image)
        clock[0] += timedelta(seconds=ttl - margin)
        with pytest.raises(AutoReferenceRevokedError):
            read_after_deadline.append(gate_read(image))

    with pytest.raises(AutoReferenceRevokedError):
        use.dispatch(consume)
    assert not read_after_deadline


def test_durable_authorization_expiry_caps_the_bundle_lifetime(tmp_path):
    support = _support()
    stored = Stored(tmp_path, support, authorization_expires_at=NOW + timedelta(seconds=30))
    _, prepared = _prepare(stored, support, _resolved())
    clock = [NOW]
    stored.registry._now = lambda: clock[0]
    image = first_image(prepared)

    def consumer():
        assert gate_read(image)
        clock[0] += timedelta(seconds=29)
        with pytest.raises(AutoReferenceRevokedError):
            gate_read(image)

    with pytest.raises(AutoReferenceRevokedError):
        prepared.use.dispatch(consumer)


def test_store_lease_mint_cannot_trust_a_caller_clock_or_recheck(tmp_path):
    stored, _, prepared = prepared_at(tmp_path)
    grant = stored.registry._auto_reference_grant(prepared.use)
    blob = first_image(prepared).blob
    values = {
        "use": prepared.use,
        "job_id": blob.job_id,
        "bundle_id": blob.bundle_id,
        "bundle_artifact_sha256": grant.bundle_sha256,
        "blob_sha256s": frozenset(grant.material.blobs),
        "consumer": lambda: None,
        "route": blob.route,
        "authorization_id": "unregistered",
        "deadline": NOW + timedelta(seconds=10),
    }
    with (
        pytest.raises(AutoReferenceRevokedError),
        stored.store.bound_auto_reference_lease(**values),
    ):
        pytest.fail("unregistered lease was minted")
    values["authorization_id"] = blob.authorization_id
    # Even an otherwise exact tuple is only a claim outside AutoReferenceUse.dispatch.
    with (
        pytest.raises(AutoReferenceRevokedError),
        stored.store.bound_auto_reference_lease(**values),
    ):
        pytest.fail("lease mint bypassed the dispatch door")
    # A lock held by another execution context is not this caller's dispatch.
    grant.active.acquire()
    grant.dispatch_owner.append(object())
    try:
        with (
            pytest.raises(AutoReferenceRevokedError),
            stored.store.bound_auto_reference_lease(**values),
        ):
            pytest.fail("foreign dispatch context minted a lease")
    finally:
        grant.dispatch_owner.clear()
        grant.active.release()
    stored.registry._now = lambda: stored.built.bundle.expires_at + timedelta(seconds=1)
    with (
        pytest.raises(AutoReferenceRevokedError),
        stored.store.bound_auto_reference_lease(**values),
    ):
        pytest.fail("caller clock revived expired rights")


def test_composite_and_cap_transform_chain_recreates_each_bound_digest(tmp_path):
    from image_correction.composite_transport import _sent_reference
    from image_correction.support_assembly import assemble_correction_pipeline_input
    from tests.unit.test_composite_pipeline import _strategy

    support = replace(_support(), max_image_pixels=65_536)
    stored = Stored(tmp_path, support, refs=(Ref("large", width=128, height=128),))
    routed, prepared = _prepare(stored, support, _resolved())
    work = assemble_correction_pipeline_input(
        routed,
        preservation_strategy=NATIVE_ONLY_PRESERVATION,
        placement_authority=stored.placement_authority,
        host_contact_base_fraction=1.0,
    )
    assert work.edit_request is not None
    reference = work.edit_request.references[0]
    strategy = replace(_strategy(), max_resolution=64, max_image_pixels=65_536)
    sent = prepared.use.dispatch(_sent_reference, reference, strategy, 1)
    assert sent.image.transforms[0].algorithm == "composite_source"
    assert sent.image.transforms[0].composite_source_resample == strategy.source_resample
    request = work.edit_request.model_copy(update={"references": (sent,)})
    cap = ReferenceCap(
        max_pixels=1024,
        size_multiple=1,
        max_decode_pixels=65_536,
        max_aspect_error=0.05,
        size_policy="one_size",
    )
    capped, _ = prepared.use.dispatch(cap_request_references, request, cap)
    image = capped.references[0].image
    assert [step.algorithm for step in image.transforms] == ["composite_source", "lanczos"]
    data = prepared.use.dispatch(gate_read, image)
    assert hashlib.sha256(data).hexdigest() == image.descriptor.sha256
    with pytest.raises(AutoReferenceRevokedError):
        gate_read(image)


def test_wire_values_and_store_leases_cannot_be_reused_after_exit(tmp_path):
    stored, _, prepared = prepared_at(tmp_path)
    image = first_image(prepared)
    captured = []

    def consumer():
        captured.extend((ReferenceWireValue(image, "bytes"), _SCOPE.get().lease))
        assert release_to_transport(captured[0], lambda value: value)

    prepared.use.dispatch(consumer)
    with pytest.raises(AutoReferenceRevokedError):
        release_to_transport(captured[0], lambda value: value)
    with pytest.raises(AutoReferenceRevokedError):
        stored.store.read_auto_reference_image(
            image.blob.artifact_id,
            lease=captured[1],
            job_id=image.blob.job_id,
            bundle_id=image.blob.bundle_id,
            blob_sha256=image.blob.sha256,
            consumer=consumer,
            route=image.blob.route,
            authorization_id=image.blob.authorization_id,
        )


def test_weak_grants_do_not_retain_completed_allocations(tmp_path):
    stored, support, prepared = prepared_at(tmp_path)
    token = weakref(prepared.use)
    assert len(stored.registry._auto_reference_uses) == 1
    del support, prepared
    gc.collect()
    assert token() is None
    assert len(stored.registry._auto_reference_uses) == 0


def test_store_read_deadline_cannot_be_bypassed_before_dispatch_returns(tmp_path):
    stored, _, prepared = prepared_at(tmp_path)
    clock = [NOW]
    stored.registry._now = lambda: clock[0]
    image = first_image(prepared)
    leaked = []

    def consumer():
        lease = _SCOPE.get().lease
        clock[0] = lease.deadline
        with suppress(AutoReferenceRevokedError):
            leaked.append(
                stored.store.read_auto_reference_image(
                    image.blob.artifact_id,
                    lease=lease,
                    job_id=image.blob.job_id,
                    bundle_id=image.blob.bundle_id,
                    blob_sha256=image.blob.sha256,
                    consumer=consumer,
                    route=image.blob.route,
                    authorization_id=image.blob.authorization_id,
                )
            )

    with pytest.raises(AutoReferenceRevokedError):
        prepared.use.dispatch(consumer)
    assert not leaked, "store returned bytes after its dispatch lease deadline"


def test_explicit_settings_have_one_source_and_missing_settings_refuse(tmp_path):
    from image_correction.config import load_runtime_settings
    from image_correction.reviewed_authorizations import runtime_config_sha256

    stored, _, _ = prepared_at(tmp_path)
    root = Path(__file__).resolve().parents[2]
    resolved = load_runtime_settings(root / "configs/dev.yaml", root)
    registry = ReviewedExecutionRegistry(
        stored.store, config_sha256=runtime_config_sha256(resolved), resolved=resolved
    )
    assert registry._reference_settings is resolved.settings.correction.references
    with pytest.raises(ValueError, match="exactly one source"):
        ReviewedExecutionRegistry(
            stored.store,
            config_sha256=runtime_config_sha256(resolved),
            resolved=resolved,
            reference_settings=registry._reference_settings,
        )
    bare = ReviewedExecutionRegistry(
        stored.store, config_sha256=stored.authorization.config_sha256, now=lambda: NOW
    )
    with pytest.raises(AutoReferenceRevokedError, match="stale or unregistered"):
        bare.auto_reference_material(stored.authorization)
    # Bind the fixture's reader policy to isolate the separate missing-lease guard.
    assert stored.registry._resolved is not None
    bare._resolved = stored.registry._resolved
    material = bare.auto_reference_material(stored.authorization)
    with pytest.raises(AutoReferenceRevokedError, match="explicit lease settings"):
        bare.auto_reference_use(stored.authorization, material)


@pytest.mark.parametrize(
    "updates",
    [
        {"expiry_safety_margin_seconds": -1.0},
        {"expiry_safety_margin_seconds": float("nan")},
        {"use_lease_ttl_seconds": float("inf")},
        {"use_lease_ttl_seconds": 0.0},
        {"use_lease_ttl_seconds": 1.0, "expiry_safety_margin_seconds": 1.0},
    ],
)
def test_invalid_lease_configuration_refuses(updates):
    with pytest.raises(ValidationError):
        CorrectionReferenceSettings.model_validate(_references(**updates))


class ReferenceAuthorityMachine(RuleBasedStateMachine):
    """Sequential state transitions with active-call mutations and real store leases."""

    def __init__(self):
        super().__init__()
        root = Path(os.environ["TEMP"]) / "state-machine" / uuid4().hex
        self.stored, _, self.prepared = prepared_at(root)
        self.clock = NOW
        self.stored.registry._now = lambda: self.clock
        self.revoked = False
        self.image = first_image(self.prepared)

    def current(self):
        return not self.revoked and self.clock < (
            self.stored.built.bundle.expires_at - timedelta(seconds=1)
        )

    @rule()
    def mint(self):
        if self.current():
            material = self.stored.registry.auto_reference_material(self.stored.authorization)
            use = self.stored.registry.auto_reference_use(self.stored.authorization, material)
            self.prepared = replace(self.prepared, use=use)
            self.stored.registry.bind_auto_reference_allocation(use, self.prepared)
        else:
            with pytest.raises((AutoReferenceRevokedError, RuntimeError)):
                material = self.stored.registry._auto_reference_grant(self.prepared.use).material
                self.stored.registry.auto_reference_use(self.stored.authorization, material)

    @rule()
    def read_without_lease(self):
        with pytest.raises(AutoReferenceRevokedError):
            gate_read(self.image)

    @rule()
    def lease_and_read(self):
        if self.current():
            assert (
                self.prepared.use.dispatch(gate_read, self.image)
                == (self.stored.built.blobs[self.image.blob.sha256])
            )
        else:
            with pytest.raises(AutoReferenceRevokedError):
                self.prepared.use.dispatch(gate_read, self.image)

    @rule(seconds=st.integers(min_value=0, max_value=3600))
    def clock_advance(self, seconds):
        self.clock += timedelta(seconds=seconds)

    @rule()
    def expire(self):
        self.clock = self.stored.built.bundle.expires_at + timedelta(seconds=1)

    @rule()
    def revoke(self):
        self.stored.store.purge_auto_reference_images("job-1", reason="rights_revoked")
        self.revoked = True

    @rule(
        interrupt=st.sampled_from(
            [asyncio.CancelledError, KeyboardInterrupt, SystemExit, BaseException, RuntimeError]
        )
    )
    def cancel_or_base_exception_during_lease(self, interrupt):
        if not self.current():
            return

        def consume():
            assert gate_read(self.image)
            with pytest.raises(AutoReferencePurgeError):
                self.stored.store.purge_auto_reference_images("job-1", reason="rights_revoked")
            self.revoked = True
            raise interrupt("labelled interruption")

        expected = (
            interrupt
            if interrupt in (asyncio.CancelledError, KeyboardInterrupt, SystemExit)
            else AutoReferenceRevokedError
        )
        with pytest.raises(expected):
            self.prepared.use.dispatch(consume)

    @rule(tamper=st.booleans())
    def model_copy_of_carriers(self, tamper):
        clone = replace(
            self.image,
            descriptor=self.image.descriptor.model_copy(
                update={"sha256": "f" * 64} if tamper else {},
            ),
        )
        if self.current() and not tamper:
            assert self.prepared.use.dispatch(gate_read, clone)
        else:
            with pytest.raises(AutoReferenceRevokedError):
                self.prepared.use.dispatch(gate_read, clone)
        with pytest.raises(AutoReferenceRevokedError):
            gate_read(clone)

    @invariant()
    def no_lease_or_bytes_survive_a_rule(self):
        assert not self.stored.store._auto_reference_leases
        assert not any(
            isinstance(getattr(self.image, f.name), bytes) for f in dataclasses.fields(self.image)
        )


TestReferenceAuthorityMachine = ReferenceAuthorityMachine.TestCase
TestReferenceAuthorityMachine.settings = settings(
    max_examples=12,
    stateful_step_count=15,
    deadline=None,
    derandomize=True,
    database=None,
)
