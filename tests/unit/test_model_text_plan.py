"""Atomic plan promotion and deterministic receipt replay; all reader answers are test labels."""

from dataclasses import replace
from pathlib import Path

import pytest

from image_correction.auto_reference_synthesis import plan_reference_edits, verify_auto_plan
from image_correction.config import RuntimeSettings, load_runtime_settings
from image_correction.model_text_contract import plan_reading_matches_profile
from image_correction.reader_judges import configured_reader_identity
from tests.support.vlm_backend_profiles import bind_used_roles
from tests.unit import test_auto_reference_synthesis as fixture
from tests.unit.test_model_text_reader import WRITER, ScriptedReader, job, reader


def decide(configured, *, writer=WRITER, cancelled=lambda: False):
    return plan_reference_edits(
        [fixture._keyword("K1", fixture.BENCH_ID, "mismatch", query="bench")],
        plan=fixture.UNCHANGED,
        ledger=fixture.LEDGER,
        bundle=fixture.BUNDLE.bundle,
        settings=fixture.ON_MISMATCH,
        context=fixture.CONTEXT,
        policy=fixture.POLICY,
        has_editor_entries=lambda _: True,
        placement=None,
        cancelled=cancelled,
        model_text_reader=configured,
        model_writer=writer,
        reference_roster=("a" * 64,),
    )


def evidence(result):
    return fixture._evidence(result).model_copy(
        update={"model_text_reading": result.model_text_reading}
    )


def test_every_plan_field_is_read_in_one_atomic_batch_and_replayed_without_calls():
    scripted = ScriptedReader()
    with job():
        result = decide(reader(scripted))
    assert result.outcomes[0].decision == "reference_edit"
    assert result.model_text_reading is not None
    paths = [item.path for item in result.model_text_reading.writers]
    assert "requirements[0].text" in paths
    assert "requirements[0].evidence" in paths
    assert "edits[0].subject" in paths
    assert "coverage_notes" in paths
    assert len(scripted.calls) == 1
    assert verify_auto_plan(evidence(result), result.plan)
    assert len(scripted.calls) == 1


def test_unsupported_owned_template_refuses_instead_of_raising_key_error():
    from image_correction.audit_plan import EditOperationKind
    from image_correction.auto_reference_synthesis import _plan_text_fields

    with job():
        result = decide(reader(ScriptedReader()))
    edit = result.plan.edits[0].model_copy(update={"operation": EditOperationKind.REMOVE})
    malformed = result.plan.model_copy(update={"edits": (edit,)})
    with pytest.raises(ValueError, match="exact system template"):
        # C11 round 2: an owner is an ``EditOwner`` ``(ledger id, sub-span subject)`` pair.
        _plan_text_fields(malformed, {edit.id: [(fixture.BENCH_ID, None)]}, WRITER)


@pytest.mark.parametrize("configured,writer", [(None, WRITER), (reader(ScriptedReader()), None)])
def test_absent_reader_or_actual_writer_grants_no_reference_authority(configured, writer):
    with job():
        result = decide(configured, writer=writer)
    assert result.plan is fixture.UNCHANGED
    assert result.synthesis is None
    assert result.placement_proposal is None
    assert result.outcomes[0].decision == "text_only"
    assert result.outcomes[0].detail == "model_text_reader_unavailable"
    assert result.model_text_reading is None


@pytest.mark.parametrize("change", ["receipt", "settings", "roster", "writer", "plan", "coverage"])
def test_durable_plan_refuses_a_corrupted_binding(change):
    with job():
        result = decide(reader(ScriptedReader()))
    proof = result.model_text_reading
    assert proof is not None
    if change == "receipt":
        proof = None
    elif change == "settings":
        proof = proof.model_copy(
            update={"settings": proof.settings.model_copy(update={"max_calls": 9})}
        )
    elif change == "roster":
        proof = proof.model_copy(update={"roster": ("b" * 64,)})
    elif change == "writer":
        proof = proof.model_copy(
            update={
                "writers": (
                    proof.writers[0].model_copy(update={"model_id": "foreign"}),
                    *proof.writers[1:],
                )
            }
        )
    elif change == "plan":
        proof = proof.model_copy(update={"plan_sha256": "c" * 64})
    else:
        proof = proof.model_copy(update={"writers": proof.writers[:-1]})
    with pytest.raises(ValueError, match="model-text"):
        verify_auto_plan(
            evidence(result).model_copy(update={"model_text_reading": proof}), result.plan
        )


def test_one_failed_batch_revokes_all_reference_promotions():
    scripted = ScriptedReader(corrupt=lambda content: content[:-1])
    with job():
        result = decide(reader(scripted))
    assert result.outcomes[0].decision == "text_only"
    assert result.plan is fixture.UNCHANGED
    assert result.model_text_reading is None
    assert len(scripted.calls) == 1


@pytest.mark.parametrize("change", [None, "cap", "timeout", "envelope", "model", "cloud", "off"])
def test_durable_policy_must_match_the_current_profile_without_calls(change):
    resolved = load_runtime_settings("configs/dev.yaml", Path(__file__).resolve().parents[2])
    raw = resolved.settings.model_dump(mode="python")
    block = raw["requirement_planner"]["language_fields"]
    block["mode"] = "required"
    # Test-only C11 e3 keys (required under mode required): no split call.
    block.update(mixed_span_repair_max_calls=0, mixed_span_repair_timeout_seconds=30.0)
    block["mixed_span_repair_max_split_items"] = 64
    block["model_text_reader"].update(mode="judge", require_different_model=True)
    raw["knowledge"]["index"]["transfer_reader"] = {
        **{k: v for k, v in block["model_text_reader"].items() if k != "max_unbound_rereads"},
        "max_envelope_bytes": raw["requirement_planner"]["max_response_bytes"],
    }
    resolved = replace(resolved, settings=RuntimeSettings.model_validate(bind_used_roles(raw)))
    planner = resolved.settings.requirement_planner
    configured = reader(ScriptedReader())
    identity = configured_reader_identity(resolved, planner.language_fields.model_text_reader)
    scripted = ScriptedReader()

    def transport(**kwargs):
        return replace(scripted(**kwargs), model_identity=identity.model_id)

    configured = replace(
        configured,
        settings=planner.language_fields.model_text_reader,
        reader=identity,
        judge=transport,
        max_envelope_bytes=planner.max_response_bytes,
    )
    with job():
        proof = decide(configured).model_text_reading
    assert proof is not None
    if change == "cap":
        proof = proof.model_copy(
            update={
                "settings": proof.settings.model_copy(
                    update={"max_calls": proof.settings.max_calls + 1}
                )
            }
        )
    elif change == "timeout":
        proof = proof.model_copy(
            update={
                "settings": proof.settings.model_copy(
                    update={"timeout_seconds": proof.settings.timeout_seconds + 1}
                )
            }
        )
    elif change == "envelope":
        proof = proof.model_copy(update={"max_envelope_bytes": proof.max_envelope_bytes + 1})
    elif change == "model":
        proof = proof.model_copy(
            update={"receipt": proof.receipt.model_copy(update={"reader_model_id": "foreign"})}
        )
    elif change == "cloud":
        proof = proof.model_copy(update={"allow_cloud": True})
    elif change == "off":
        resolved = load_runtime_settings("configs/dev.yaml", resolved.project_paths.root)
    assert plan_reading_matches_profile(proof, resolved, allow_cloud=False) is (change is None)
    assert len(scripted.calls) == 1
