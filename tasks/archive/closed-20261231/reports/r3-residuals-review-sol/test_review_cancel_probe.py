"""Reviewer cancellation-class probe with real inherited authority/store."""
import asyncio
import pytest
import tests.unit.test_a3_synthesized_placement as support
from tests.unit.test_a3_synthesized_placement import inherited
from image_correction.correction_jobs import CorrectionJobState


@pytest.mark.asyncio
async def test_user_cancellation_with_cancelled_error_is_acknowledged(inherited, monkeypatch):
    value = inherited
    runtime = value.composition.runtime
    store = runtime.store
    parent = store.get_job(value.parent.job_id)
    child = store.get_job(value.authorization.job_id)
    cancellation = asyncio.CancelledError('reviewer-labelled cancellation double')

    def cancel_transport(*_):
        runtime.request_cancel(child.job_id, expected_etag=store.get_job(child.job_id).etag)
        raise cancellation

    monkeypatch.setattr(support, 'release_to_transport', cancel_transport)
    with pytest.raises(asyncio.CancelledError):
        await runtime.run_candidates(child.job_id, expected_etag=child.etag)
    actual = store.get_job(child.job_id)
    print('OBSERVED:', actual.state.value, actual.reason_code, 'cancel_requested=', actual.cancel_requested)
    assert store.get_job(parent.job_id) == parent
    assert actual.state is CorrectionJobState.CANCELLED
    assert actual.reason_code == 'cancellation_acknowledged'
