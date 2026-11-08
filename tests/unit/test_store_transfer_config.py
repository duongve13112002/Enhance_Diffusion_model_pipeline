"""Required store-reader configuration and owned lifecycle, with labelled collaborators."""

from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path

import pytest

from image_correction.config import RuntimeSettings, load_runtime_settings
from image_correction.requirement_runtime import (
    configured_store_transfer_policy,
    configured_store_transfer_reader,
)
from tests.unit.test_store_transfer_stamp import StoreReaderDouble, source, stamp

ROOT = Path(__file__).resolve().parents[2]


def active_settings():
    resolved = load_runtime_settings("configs/dev.yaml", ROOT)
    payload = resolved.settings.model_dump(mode="python")
    payload["requirement_planner"]["language_fields"]["mode"] = "required"
    reader = payload["requirement_planner"]["language_fields"]["model_text_reader"]
    reader["mode"] = "judge"
    payload["knowledge"]["index"]["transfer_reader"] = {
        **reader,
        "max_envelope_bytes": payload["requirement_planner"]["max_response_bytes"],
    }
    return resolved, payload


def test_missing_block_is_refused_and_every_profile_mirrors_its_consumer():
    from tests.unit.test_object_fit_config import PROFILES

    seen = 0
    for profile in PROFILES:
        resolved = load_runtime_settings(profile, ROOT)
        payload = resolved.settings.model_dump(mode="python")
        if payload.get("knowledge") is None:
            continue
        seen += 1
        block = payload["knowledge"]["index"].pop("transfer_reader")
        consumer = (
            payload.get("requirement_planner", {})
            .get("language_fields", {})
            .get("model_text_reader")
        )
        if consumer is not None:
            assert {key: block[key] for key in consumer} == consumer
        with pytest.raises(ValueError, match="transfer_reader"):
            RuntimeSettings.model_validate(payload)
    assert seen > 0


def test_active_consumer_requires_matching_store_policy_and_off_stamping_is_refused():
    resolved, payload = active_settings()
    active = RuntimeSettings.model_validate(payload)
    selected = replace(resolved, settings=active)
    assert configured_store_transfer_policy(
        selected, index=True
    ) == configured_store_transfer_policy(selected, index=False)
    payload["knowledge"]["index"]["transfer_reader"]["max_calls"] = 2
    with pytest.raises(ValueError, match="must match"):
        RuntimeSettings.model_validate(payload)
    assert configured_store_transfer_policy(resolved, index=True) is None
    with pytest.raises(ValueError, match="off"):
        configured_store_transfer_reader(resolved)


@pytest.mark.parametrize("failure", [False, True])
def test_managed_reader_is_lazy_and_its_owned_pool_drains(monkeypatch, failure):
    import image_correction.requirement_runtime as runtime

    resolved, payload = active_settings()
    selected = replace(resolved, settings=RuntimeSettings.model_validate(payload))
    expected = configured_store_transfer_policy(selected, index=True)
    events = []

    class Pool:
        def lease_factory(self, role):
            @contextmanager
            def lease():
                events.append("lease")
                try:
                    yield object()
                finally:
                    events.append("release")

            return lease

        def stop(self):
            events.append("stop")

    def pool_factory(*args, **kwargs):
        events.append("pool")
        return Pool()

    def judge_factory(provider, context, **kwargs):
        double = StoreReaderDouble(
            failure=OSError("labelled transport failure") if failure else None
        )

        def judge(**call):
            with context():
                reply = double(**call)
                return replace(reply, model_identity=expected.reader_model_id)

        return judge

    monkeypatch.setattr(runtime, "managed_qwen_client_pool_from_settings", pool_factory)
    monkeypatch.setattr(runtime, "reader_judge", judge_factory)
    configured = configured_store_transfer_reader(selected)
    assert events == []
    if failure:
        with pytest.raises(OSError):
            stamp(configured, [(source(), "material")])
    else:
        assert stamp(configured, [(source(), "material")])
    assert events == ["pool", "lease", "release", "stop"]
