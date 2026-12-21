"""Explicit synthetic media authority for provider protocol and budgeting doubles."""

import time
from collections.abc import Iterable

from image_correction.generation_media_authority import GenerationMediaAuthority


def fixture_media_authority(
    job_id: str,
    prompt_sha256: str,
    references: Iterable[str] = (),
    *,
    unavailable: Iterable[str] = (),
) -> GenerationMediaAuthority:
    """Admit only the fixture's specified digests, never a real reference or provider."""

    permitted = frozenset(references)
    denied = frozenset(unavailable)
    return GenerationMediaAuthority(
        job_id,
        prompt_sha256,
        time.monotonic() + 300.0,
        lambda: False,
        permitted - denied,
        permitted | denied,
    )
