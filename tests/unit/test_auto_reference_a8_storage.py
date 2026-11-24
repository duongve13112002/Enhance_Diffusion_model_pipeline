"""B-bracket connection, migration and conditional validator controls."""

from __future__ import annotations

import inspect
import json
import os
import sqlite3
import threading
import time
from datetime import UTC, datetime

import pytest

from image_correction import auto_reference_access as access
from image_correction.correction_jobs import AutoReferenceRevokedError, CorrectionJobStoreError
from image_correction.reviewed_authorizations import ReviewedAuthorizationError
from tests.support.reviewed_fork_profile import HUMAN_REVIEWED_PACKET
from tests.unit import test_reviewed_ledger_simulation as fixture
from tests.unit.test_auto_reference_a8 import WAIT, peer_for
from tests.unit.test_auto_reference_authority import prepared_at
from tests.unit.test_auto_reference_one_door import first_image, gate_read


class Connections:
    """Instrument actual SQL and close, including connections opened before preparation."""

    def __init__(self, monkeypatch):
        self.live: set[sqlite3.Connection] = set()
        self.bracket = None
        self.methods = set()
        self.writes = []
        self.durations: list[float] = []
        self.started = None
        self.serial = 0
        oracle = self
        connect = sqlite3.connect

        class Connection(sqlite3.Connection):
            def __init__(self, *args, **kwargs):
                super().__init__(*args, **kwargs)
                self.owner = (os.getpid(), threading.get_ident())
                self.serial = oracle.serial
                oracle.live.add(self)
                self.set_authorizer(self.authorize)

            def authorize(self, action, arg1, arg2, database, source):
                if oracle.bracket is not None and action in (
                    sqlite3.SQLITE_INSERT,
                    sqlite3.SQLITE_UPDATE,
                    sqlite3.SQLITE_DELETE,
                    sqlite3.SQLITE_CREATE_TABLE,
                    sqlite3.SQLITE_DROP_TABLE,
                ):
                    oracle.writes.append((action, arg1))
                    return sqlite3.SQLITE_DENY
                return sqlite3.SQLITE_OK

            def execute(self, sql, parameters=()):
                assert self.owner == (os.getpid(), threading.get_ident())
                if oracle.bracket is not None and self is not oracle.bracket:
                    assert self.serial == oracle.serial, "pre-B connection reused"
                    current = inspect.currentframe()
                    assert current is not None
                    frame = current.f_back
                    while frame is not None:
                        if frame.f_code.co_filename.endswith("correction_jobs.py"):
                            oracle.methods.add(frame.f_code.co_name)
                        frame = frame.f_back
                result = super().execute(sql, parameters)
                frame = inspect.currentframe()
                assert frame is not None and frame.f_back is not None
                caller = frame.f_back.f_code.co_name
                if sql == "BEGIN IMMEDIATE" and caller == "_handoff_reservation":
                    assert oracle.bracket is None
                    oracle.serial += 1
                    oracle.bracket = self
                    oracle.started = time.perf_counter()
                    assert self.execute("PRAGMA busy_timeout").fetchone() == (0,)
                if sql == "ROLLBACK" and self is oracle.bracket:
                    assert oracle.live == {self}, "validator connection outlived B"
                    assert oracle.started is not None
                    oracle.durations.append(time.perf_counter() - oracle.started)
                    oracle.bracket = None
                return result

            def close(self):
                try:
                    super().close()
                finally:
                    oracle.live.discard(self)
                    if oracle.bracket is self:
                        oracle.bracket = None

        monkeypatch.setattr(
            sqlite3, "connect", lambda *a, **kw: connect(*a, **{**kw, "factory": Connection})
        )

    def assert_clean(self, required=()):
        assert not self.live and self.bracket is None and not self.writes
        assert set(required) <= self.methods, set(required) - self.methods


def test_every_validator_connection_is_fresh_read_only_and_closed(tmp_path, monkeypatch):
    oracle = Connections(monkeypatch)
    stored, _, prepared = prepared_at(tmp_path)

    def forbid_write(*args, **kwargs):
        pytest.fail("validator entered write transaction")

    monkeypatch.setattr(stored.store, "_write_transaction", forbid_write)
    prepared.use.dispatch(lambda: gate_read(first_image(prepared)))
    oracle.assert_clean(
        {
            "get_authorization",
            "get_job",
            "artifacts_for_job",
            "read_artifact",
            "placement_for_child",
        }
    )
    assert len(oracle.durations) == 1


@pytest.mark.parametrize(
    "method",
    ["get_authorization", "get_job", "artifacts_for_job", "read_artifact", "placement_for_child"],
)
def test_cached_durable_reader_negative_control_is_detected(tmp_path, monkeypatch, method):
    oracle = Connections(monkeypatch)
    stored, _, prepared = prepared_at(tmp_path)
    original = getattr(stored.store, method)
    cache = {}

    def cached(*args):
        if args not in cache:
            cache[args] = original(*args)
        return cache[args]

    monkeypatch.setattr(stored.store, method, cached)
    prepared.use.require_current()  # Populate before B, just like the forbidden mutant.
    prepared.use.dispatch(lambda: gate_read(first_image(prepared)))
    with pytest.raises(AssertionError):
        oracle.assert_clean({method})


def assert_conditional_caches_detected(oracle, store, validate, methods, monkeypatch):
    """Each conditional durable reader must cause fresh SQL, even with valid cached data."""
    for method in methods:
        original = getattr(store, method)
        cache: dict[object, object] = {}

        def cached(*args, _original=original, _cache=cache, **kwargs):
            key = (args, tuple(sorted(kwargs.items())))
            if key not in _cache:
                _cache[key] = _original(*args, **kwargs)
            return _cache[key]

        with monkeypatch.context() as patch:
            patch.setattr(store, method, cached)
            validate()  # Deliberately populate the forbidden cache before B.
            oracle.methods.clear()
            with store._handoff_reservation():
                validate()
            with pytest.raises(AssertionError):
                oracle.assert_clean({method})
            assert not oracle.live and oracle.bracket is None and not oracle.writes


def test_sql_authorizer_detects_validator_dml_even_without_write_helper(tmp_path, monkeypatch):
    oracle = Connections(monkeypatch)
    stored, _, _ = prepared_at(tmp_path)
    with (
        stored.store._handoff_reservation(),
        stored.store._connection() as connection,
        pytest.raises(sqlite3.DatabaseError, match="authorized"),
    ):
        connection.execute("UPDATE correction_jobs SET cancel_requested = 1")
    assert oracle.writes and not oracle.live


def test_stale_connection_negative_control_is_detected(tmp_path, monkeypatch):
    oracle = Connections(monkeypatch)
    stored, _, _ = prepared_at(tmp_path)
    with stored.store._connection() as stale:
        stale.execute("BEGIN")
        with pytest.raises(AutoReferenceRevokedError), stored.store._handoff_reservation():
            stale.execute("SELECT * FROM correction_jobs")
        stale.execute("ROLLBACK")
    assert not oracle.live


def test_schema7_migration_preserves_instance_rows_and_token_history(tmp_path):
    stored, _, _ = prepared_at(tmp_path)
    store = stored.store
    with store._connection() as connection:
        jobs = connection.execute("SELECT * FROM correction_jobs").fetchall()
        artifacts = connection.execute("SELECT * FROM correction_artifacts").fetchall()
        tokens = connection.execute("SELECT * FROM correction_commit_tokens").fetchall()
        instance = connection.execute(
            "SELECT store_instance_id FROM correction_store_meta"
        ).fetchone()
    connection = sqlite3.connect(store.database_path, isolation_level=None)
    try:
        connection.execute("UPDATE correction_store_meta SET schema_version = 7")
    finally:
        connection.close()
    reopened = type(store)(
        store._project_root, store.database_path, store.artifact_root, store._limits
    )
    with reopened._connection() as connection:
        # Schema 9 is current since 2bc5ad4 (R3-SEMANTIC-DEFAULT a2); 7 still migrates.
        assert connection.execute(
            "SELECT schema_version FROM correction_store_meta"
        ).fetchone() == (9,)
        assert (
            connection.execute("SELECT store_instance_id FROM correction_store_meta").fetchone()
            == instance
        )
        assert connection.execute("SELECT * FROM correction_jobs").fetchall() == jobs
        assert connection.execute("SELECT * FROM correction_artifacts").fetchall() == artifacts
        assert (
            connection.execute("SELECT * FROM correction_commit_tokens").fetchall()[: len(tokens)]
            == tokens
        )
    store._SCHEMA_VERSION = 7  # Old binary's actual per-open version predicate.
    with pytest.raises(CorrectionJobStoreError, match="instance changed"):
        store.get_job("job-1")


@pytest.mark.parametrize("version", [10, -1])
def test_future_or_corrupt_schema_is_refused_before_ddl(tmp_path, version):
    stored, _, _ = prepared_at(tmp_path)
    store = stored.store
    connection = sqlite3.connect(store.database_path, isolation_level=None)
    try:
        connection.execute("UPDATE correction_store_meta SET schema_version = ?", (version,))
    finally:
        connection.close()
    with pytest.raises(CorrectionJobStoreError, match="schema is incompatible"):
        type(store)(store._project_root, store.database_path, store.artifact_root, store._limits)


def test_local_revocation_can_run_while_b_is_paused_in_store_io(tmp_path, monkeypatch):
    stored, _, prepared = prepared_at(tmp_path)
    group = __import__(
        "image_correction.admitted_threads", fromlist=["OperationGroup"]
    ).OperationGroup()
    original = stored.store.get_authorization
    sent: list[object] = []

    def read(*args):
        frame = inspect.currentframe()
        under_h = False
        while frame is not None:
            under_h |= frame.f_code.co_name == "hand_off"
            frame = frame.f_back
        if under_h:
            closed = threading.Event()

            def close_group():
                group.begin_close()
                closed.set()

            worker = threading.Thread(target=close_group)
            worker.start()
            assert closed.wait(WAIT), "L was held during SQL"
            worker.join(WAIT)
        return original(*args)

    monkeypatch.setattr(stored.store, "get_authorization", read)

    def consume():
        with group.operation():
            access.release_to_transport(
                access.ReferenceWireValue(first_image(prepared), "bytes"), sent.append
            )

    with pytest.raises(AutoReferenceRevokedError):
        prepared.use.dispatch(consume)
    assert not sent


@pytest.mark.asyncio
async def test_lineage_validation_under_b_and_unrelated_write_impact(
    tmp_path, project_root, monkeypatch
):

    oracle = Connections(monkeypatch)
    owned = tmp_path / ".tmp" / "tests" / "fixture"
    owned.mkdir(parents=True)
    # Decisions 697, 700: a listed simulated producer is refused at load and an unlisted one earns
    # no non-removal operation (``test_reviewed_ledger_simulation``), so the measured lineage is a
    # person-reviewed child on the reachable profile; this test is about store contention.
    h, proposal = await fixture._parent(
        owned, project_root, monkeypatch, language_fields=fixture.UNLISTED_FIELDS
    )
    try:
        result = fixture.fork_reviewed_child(
            h.composition,
            fixture._v2(h, proposal, **HUMAN_REVIEWED_PACKET),
            evaluated_at=datetime.now(UTC),
            second_reader=fixture.Judge(),
        )
        fixture._register(h, fixture._decision(h, result.child_job_id, "a8"))
        store = h.runtime.store
        # A separate ordinary job uses the same configured write budget.
        parent = store.get_job(h.parent_id)
        assert parent is not None
        store.create_job(
            "job-1",
            actor_id="a8",
            idempotency_key="a8",
            request_sha256="a" * 64,
            deadline_at=parent.deadline_at,
        )
        with peer_for(store) as peer:
            baseline = []
            contended = []
            for _ in range(3):
                assert peer.call("timed-write") == "attempt"
                baseline.append(json.loads(peer.receive())["seconds"])
            for _ in range(3):
                with store._handoff_reservation():
                    assert peer.call("timed-write") == "attempt"
                    assert (
                        h.composition.registry.resolve("authorization-a8", actor_id="actor-1")
                        is not None
                    )
                outcome = json.loads(peer.receive())
                assert outcome["outcome"] == "committed"
                contended.append(outcome["seconds"])
        oracle.assert_clean({"get_job", "read_artifact", "get_authorization", "artifacts_for_job"})
        print("D8_LINEAGE", json_report(oracle.durations, store._limits.busy_timeout_ms))
        print("D8_WRITES", {"baseline_seconds": baseline, "contended_seconds": contended})
        assert_conditional_caches_detected(
            oracle,
            store,
            lambda: h.composition.registry.resolve("authorization-a8", actor_id="actor-1"),
            ("get_job", "read_artifact", "get_authorization", "artifacts_for_job"),
            monkeypatch,
        )
        parent = store.get_job(h.parent_id)
        assert parent is not None
        # The actual parent writer is excluded while the child validator holds B.
        with peer_for(store) as peer:
            with store._handoff_reservation():
                assert peer.call("parent-cancel:" + parent.job_id) == "busy"
                assert (
                    h.composition.registry.resolve("authorization-a8", actor_id="actor-1")
                    is not None
                )
            assert peer.call("parent-cancel:" + parent.job_id) == "committed"
        with (
            store._handoff_reservation(),
            pytest.raises(ReviewedAuthorizationError, match="parent binding"),
        ):
            h.composition.registry.resolve("authorization-a8", actor_id="actor-1")
    finally:
        await h.runtime.close()


def json_report(durations, budget, writes=3):
    return {
        "hold_seconds": durations,
        "ordinary_busy_timeout_ms": budget,
        "unrelated_writes": writes,
    }


@pytest.mark.parametrize("phase", ["rollback", "close"])
@pytest.mark.parametrize("interrupt", [False, True])
def test_reservation_cleanup_failure_prevents_invoke_and_preserves_interrupt(
    tmp_path, monkeypatch, phase, interrupt
):
    stored, _, prepared = prepared_at(tmp_path)
    sent: list[object] = []
    connect = sqlite3.connect
    count = []

    class Connection(sqlite3.Connection):
        reserved = False

        def execute(self, sql, parameters=()):
            result = super().execute(sql, parameters)
            if sql == "BEGIN IMMEDIATE":
                self.reserved = True
                count.append("B")
            if self.reserved and sql == "ROLLBACK" and phase == "rollback":
                raise sqlite3.OperationalError("synthetic cleanup")
            return result

        def close(self):
            super().close()
            if self.reserved and phase == "close":
                raise sqlite3.OperationalError("synthetic cleanup")

    def connection(*args, **kwargs):
        return connect(*args, **{**kwargs, "factory": Connection})

    def consume():
        monkeypatch.setattr(sqlite3, "connect", connection)
        try:
            if interrupt:
                with stored.store._handoff_reservation():
                    raise KeyboardInterrupt("original")
            else:
                access.release_to_transport(
                    access.ReferenceWireValue(first_image(prepared), "bytes"), sent.append
                )
        finally:
            monkeypatch.setattr(sqlite3, "connect", connect)

    with pytest.raises(KeyboardInterrupt if interrupt else AutoReferenceRevokedError):
        prepared.use.dispatch(consume)
    assert count == ["B"] and not sent


@pytest.mark.asyncio
async def test_frozen_preview_validator_uses_fresh_reads_under_b(
    tmp_path, project_root, monkeypatch
):
    from tests.unit import test_support_preview_operator as fixture

    oracle = Connections(monkeypatch)
    h, decision, packet = await fixture.child(tmp_path, project_root, monkeypatch)
    try:
        receipt = fixture.preview_reviewed_support(
            h.composition, packet, evaluated_at=datetime.now(UTC), sam_executor=fixture.SamDouble()
        )
        decision = fixture.reviewed_decision(h, decision, receipt)
        result = fixture.register_human_reviewed_plan(
            h.composition, decision, evaluated_at=datetime.now(UTC)
        )
        with h.runtime.store._handoff_reservation():
            assert h.composition.registry.resolve(result[0], actor_id=decision.actor_id) is not None
        oracle.assert_clean({"get_authorization", "artifacts_for_job", "read_artifact", "get_job"})
        print(
            "D8_PREVIEW",
            json_report(oracle.durations, h.runtime.store._limits.busy_timeout_ms, writes=0),
        )
        assert_conditional_caches_detected(
            oracle,
            h.runtime.store,
            lambda: h.composition.registry.resolve(result[0], actor_id=decision.actor_id),
            ("get_authorization", "artifacts_for_job", "read_artifact", "get_job"),
            monkeypatch,
        )
    finally:
        await h.runtime.close()


@pytest.mark.asyncio
async def test_placement_validator_uses_fresh_reads_under_b(tmp_path, project_root, monkeypatch):
    from tests.unit import test_reviewed_placement as fixture

    oracle = Connections(monkeypatch)
    composition, placement, _ = fixture.integrated(tmp_path, project_root, monkeypatch)
    try:
        result = fixture.fork_reviewed_child(
            composition,
            fixture.packet(placement),
            evaluated_at=datetime.now(UTC),
            reviewer_id="a8-reviewer",
        )
        assert result.child_job_id is not None
        with composition.runtime.store._handoff_reservation():
            assert (
                composition.registry.resolve_placement(
                    result.child_job_id, actor_id=placement.proposal.parent_actor_id
                )
                is not None
            )
        oracle.assert_clean(
            {
                "placement_for_child",
                "placement_claim",
                "placement_decision",
                "get_placement_publication",
                "get_job",
                "read_artifact",
            }
        )
        print(
            "D8_PLACEMENT",
            json_report(
                oracle.durations, composition.runtime.store._limits.busy_timeout_ms, writes=0
            ),
        )
        assert_conditional_caches_detected(
            oracle,
            composition.runtime.store,
            lambda: composition.registry.resolve_placement(
                result.child_job_id, actor_id=placement.proposal.parent_actor_id
            ),
            (
                "placement_for_child",
                "placement_claim",
                "placement_decision",
                "get_placement_publication",
                "get_job",
                "read_artifact",
            ),
            monkeypatch,
        )
    finally:
        await composition.runtime.close()


def test_hardlinked_database_cannot_split_handoff_authority(tmp_path):
    stored, _, prepared = prepared_at(tmp_path)
    alias = tmp_path / "alias.sqlite3"
    os.link(stored.store.database_path, alias)
    try:
        with pytest.raises(AutoReferenceRevokedError, match="aliases"):
            prepared.use.dispatch(lambda: gate_read(first_image(prepared)))
    finally:
        alias.unlink()


def test_one_handoff_owner_cannot_reuse_the_release(tmp_path):
    _stored, _, prepared = prepared_at(tmp_path)

    def consume():
        release = access._Release(access.ReferenceWireValue(first_image(prepared), "bytes"))
        try:
            assert release.hand_off()
            with pytest.raises(AutoReferenceRevokedError, match="already handed"):
                release.hand_off()
        finally:
            release.clear()

    prepared.use.dispatch(consume)


def test_pipeline_preserves_busy_without_claiming_durable_revocation(tmp_path):
    from image_correction.audit_plan import EditOperationKind
    from image_correction.correction_pipeline import CorrectionPipeline
    from image_correction.deterministic_composite import NATIVE_ONLY_PRESERVATION
    from tests.unit.test_auto_reference_use_guard import attempt_for

    attempt = attempt_for(tmp_path, EditOperationKind.ADD, composite=False)
    store = attempt.stored.store
    sent: list[object] = []

    def editor(*args):
        return access.release_to_transport(
            access.ReferenceWireValue(first_image(attempt.prepared), "bytes"), sent.append
        )

    def forbidden(*args, **kwargs):
        pytest.fail("a busy handoff reached verification")

    pipeline = CorrectionPipeline(
        auto_reference_store=store,
        editor=editor,
        technical_verifier=forbidden,
        visual_verifier=forbidden,
        preservation=NATIVE_ONLY_PRESERVATION,
    )
    with store._handoff_reservation():
        result = pipeline.run(attempt.work)
    assert result.reason_codes == ("handoff_busy",)
    assert not sent and store._handoff_busy_count == store._limits.handoff_max_attempts
    assert store.auto_reference_purge_state("job-1") == "none"


@pytest.mark.parametrize("committed", [False, True])
@pytest.mark.asyncio
async def test_api_distinguishes_precommit_busy_from_incomplete_drain(
    tmp_path, monkeypatch, committed
):
    """In-memory ASGI only; no socket, service credential or provider call."""
    import httpx

    from image_correction import correction_jobs_api as api
    from image_correction.correction_jobs import (
        AutoReferencePurgeError,
        AutoReferencePurgeNotCommittedError,
    )
    from tests.unit.test_correction_jobs_api import api_limits
    from tests.unit.test_correction_runtime import composed_runtime

    owned = tmp_path / ".tmp" / "tests" / "fixture"
    owned.mkdir(parents=True)
    runtime = composed_runtime(owned)

    def forbidden(*args, **kwargs):
        pytest.fail("revocation requested unrelated work")

    def refuse(*args):
        error = AutoReferencePurgeError if committed else AutoReferencePurgeNotCommittedError
        raise error("synthetic refusal")

    monkeypatch.setattr(api, "_revoke_owned_auto_references", refuse)
    app = api.create_correction_jobs_app(
        runtime=runtime,
        limits=api_limits(),
        planning_factory=forbidden,
        review_resolver=forbidden,
        review_importer=forbidden,
        authorize_request=lambda _: "actor-1",
    )
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://in-memory-test"
        ) as client:
            response = await client.post(
                "/v1/correction/jobs/job-1/automatic-references/revoke",
                json={"expected_etag": "a" * 64},
            )
        assert response.status_code == 409
        assert response.json() == {
            "error": "auto_reference_revocation_incomplete"
            if committed
            else "auto_reference_revocation_not_committed"
        }
    finally:
        await runtime.close()
