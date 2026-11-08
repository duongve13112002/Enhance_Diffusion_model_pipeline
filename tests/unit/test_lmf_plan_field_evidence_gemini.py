"""Gemini run-plan consumer evidence with owned dummy credentials and SDK doubles only."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from image_correction import gemini_reference_smoke as smoke
from image_correction.secrets import LoadedSecret, SecretLoader
from tests.unit import test_gemini_reference_smoke as fixtures
from tests.unit.test_gemini_editor import DUMMY_KEY, FakeClientFactory, interaction

# Reuse the existing isolated project, cloud denial and deterministic palette fixtures.
project_root = fixtures.project_root
deny_cloud_and_cleanup = fixtures.deny_cloud_and_cleanup
fixed_nonce = fixtures.fixed_nonce


class DummySecretLoader(SecretLoader):
    """Owned credential double; never opens a credential file."""

    def load(self, configured_path: str | Path) -> LoadedSecret:
        return LoadedSecret(DUMMY_KEY)


@pytest.mark.asyncio
async def test_matrix_call_cap_cloud_permission_and_output_reach_record(
    project_root: Path, project_tmp: Path
) -> None:
    resolved = fixtures.reference_profile(project_root)
    selected = fixtures.options(
        project_tmp, max_calls=5, allow_cloud=True, output_directory="runs/audit-alternative-matrix"
    )
    interactions = fixtures.PaletteFollowingDouble(interaction())
    factory = FakeClientFactory(interactions)
    report = await smoke.run_reference_qualification(
        resolved,
        selected,
        client_factory=factory,
        secret_loader=DummySecretLoader(resolved.project_paths),
    )
    assert report.evidence_type == "mock_contract"
    assert report.options.max_calls == 5
    assert report.options.allow_cloud is True
    assert report.ledger_used_after == len(interactions.calls) == 5
    output = project_root / selected.output_directory / smoke.REPORT_NAME
    assert (
        json.loads(output.read_bytes())["options"]["output_directory"] == selected.output_directory
    )
    assert all(client.closed and client.aio.closed for client in factory.clients)
    before = len(interactions.calls)
    with pytest.raises(smoke.GeminiReferenceError, match="allow-cloud"):
        await smoke.run_reference_qualification(
            resolved,
            fixtures.options(project_tmp, allow_cloud=False),
            client_factory=factory,
            secret_loader=DummySecretLoader(resolved.project_paths),
        )
    assert len(interactions.calls) == before


@pytest.mark.asyncio
async def test_diagnostic_choices_reach_schedule_and_record(
    project_root: Path, project_tmp: Path
) -> None:
    resolved = fixtures.reference_profile(project_root)
    factory = FakeClientFactory(fixtures.PaletteFollowingDouble(interaction()))
    await smoke.run_reference_qualification(
        resolved,
        fixtures.options(project_tmp, max_calls=5),
        client_factory=factory,
        secret_loader=DummySecretLoader(resolved.project_paths),
    )
    selected = fixtures.options(
        project_tmp,
        diagnostic_only=True,
        diagnostics=(("slot-3", "Test-owned third-slot repeat."),),
        output_directory="runs/audit-alternative-diagnostic",
    )
    report = await smoke.run_reference_qualification(
        resolved,
        selected,
        client_factory=factory,
        secret_loader=DummySecretLoader(resolved.project_paths),
    )
    assert report.options.diagnostic_only is True
    assert report.options.diagnostics == (("slot-3", "Test-owned third-slot repeat."),)
    assert len(report.calls) == 1
    assert report.calls[0].matrix_case == "slot-3"
    assert report.calls[0].diagnostic_reason == "Test-owned third-slot repeat."
    assert report.exercised_reference_count == 0
    assert (report.ledger_used_before, report.ledger_used_after) == (5, 6)
    assert all(client.closed and client.aio.closed for client in factory.clients)
