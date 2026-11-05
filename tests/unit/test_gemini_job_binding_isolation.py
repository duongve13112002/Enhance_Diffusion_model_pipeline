"""The Gemini job binding is test-local (conftest ``gemini_job_binding_is_test_local``).

A synchronous ``admission_refusal`` binds the job in the calling context, which in a pytest worker
is the main context, so a later ``asyncio.run`` would copy a stale binding. The two tests below run
in file order: the first leaves a binding behind, the second proves the autouse fixture cleared it.
"""

from __future__ import annotations

from image_correction.gemini_vlm_provider import _JOB_BINDING


def test_a_test_may_leave_a_job_binding_in_the_calling_context() -> None:
    _JOB_BINDING.set(("job-leaked", "a" * 64))

    assert _JOB_BINDING.get() is not None


def test_the_next_test_starts_without_a_job_binding() -> None:
    assert _JOB_BINDING.get() is None
