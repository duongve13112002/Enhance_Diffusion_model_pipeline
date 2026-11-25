"""Required store-reader configuration and owned lifecycle, with labelled collaborators."""

from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path

import pytest
from pydantic import ValidationError

from image_correction.claude_call_ledger import ClaudeCallLedger
from image_correction.config import RuntimeSettings, load_runtime_settings
from image_correction.gpu_preflight import _check_runtime_profiles
from image_correction.paths import ProjectPaths
from image_correction.requirement_runtime import (
    configured_store_transfer_policy,
    configured_store_transfer_reader,
)
from image_correction.vast_flow_profile import build_document, load_spec
from tests.support.generation_polarity import with_test_authority
from tests.unit.claude_fixtures import legacy_budget_sha, reserve_evaluation
from tests.unit.test_store_transfer_stamp import StoreReaderDouble, source, stamp

ROOT = Path(__file__).resolve().parents[2]


def vast_knowledge_payload():
    spec = load_spec(ROOT)
    return build_document(ROOT, spec.documents["knowledge-service"], base_config="configs/dev.yaml")


def labelled_vast_window_payload(window: str, *, reader_limit: int | None = None):
    payload = vast_knowledge_payload()
    ledger = payload["claude"]["ledger"]
    ledger.update(path=f"runs/{window}.sqlite3", reader_window=window)
    ceiling_raise = ledger.pop("role_ceiling_raise", None)
    if ceiling_raise is not None:
        # A labelled window of its own: the 649 raise (decision 687) binds only the 649 hash.
        ledger.update(ceiling_raise["base"])
    if reader_limit is not None:
        ledger["role_limits"]["reader"] = reader_limit
    ledger["budget_binding_migration_from_sha256"] = legacy_budget_sha(ledger)
    return payload


def active_settings():
    resolved = load_runtime_settings("configs/dev.yaml", ROOT)
    payload = resolved.settings.model_dump(mode="python")
    payload["requirement_planner"]["language_fields"]["mode"] = "required"
    # C11 e3 keys and the authority stand-in (labelled test double); mode required needs both.
    with_test_authority(payload)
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


def test_vast_haiku_refuses_missing_or_invalid_reader_window_and_ceiling():
    from copy import deepcopy

    payload = vast_knowledge_payload()
    for path, invalid, message in (
        (("knowledge", "index", "transfer_reader"), {"mode": "judge"}, "transfer_reader"),
        (("knowledge", "index", "transfer_reader", "mode"), "off", "reader_window"),
        (("knowledge", "index", "transfer_reader", "provider_id"), "invalid", "provider"),
        (("claude", "ledger", "reader_window"), "", "reader_window"),
        (("claude", "ledger", "path"), "runs/another.sqlite3", "reader_window"),
        (("claude", "ledger", "max_successful_calls"), 0, "max_successful_calls"),
        (("claude", "ledger", "role_limits", "reader"), None, "reader"),
    ):
        for remove in (False, True):
            varied = deepcopy(payload)
            target = varied
            for key in path[:-1]:
                target = target[key]
            if remove:
                del target[path[-1]]
            else:
                target[path[-1]] = invalid
            with pytest.raises(ValidationError, match=message if not remove else None):
                RuntimeSettings.model_validate(varied)


def test_vast_haiku_preflight_uses_overridden_window_and_refuses_missing_or_spent(
    tmp_path, monkeypatch
):
    import image_correction.gpu_preflight as preflight

    payload = labelled_vast_window_payload("labelled-store-reader", reader_limit=2)
    resolved = load_runtime_settings("configs/dev.yaml", ROOT)
    paths = ProjectPaths(tmp_path)
    selected = replace(
        resolved, settings=RuntimeSettings.model_validate(payload), project_paths=paths
    )
    assert selected.settings.claude is not None
    ledger = selected.settings.claude.ledger
    runtime_path = tmp_path / "configs" / "labelled.yaml"
    runtime_path.parent.mkdir()
    runtime_path.touch()
    # Labelled loader double. SQLite reservation and GPU preflight checks are real.
    monkeypatch.setattr(preflight, "load_runtime_settings", lambda *_args: selected)

    def reasons():
        rows, _ = _check_runtime_profiles(paths, ("configs/labelled.yaml",))
        return [row.detail.partition(":")[0] for row in rows if row.status == "fail"]

    assert reasons() == ["store_transfer_window_missing"]
    assert not (tmp_path / ledger.path).exists()
    store = ClaudeCallLedger(paths, ledger)
    assert reasons() == []
    first = reserve_evaluation(store, "labelled-index-stamp", "reader")
    store.dispatch(first)
    store.settle(first, "api_error")
    assert reasons() == []
    reserve_evaluation(store, "labelled-in-flight-stamp", "reader")
    assert reasons() == ["store_transfer_window_spent"]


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
