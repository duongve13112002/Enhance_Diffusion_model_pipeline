"""``host-resources/1`` host sets (B2; PM answers Q1-Q3): totals, kinds, budgeted claims.

Each test copies the tracked dev-8gb host file and its member profiles into a test-owned
root and edits the copies; tracked files are never changed.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
import yaml

from image_correction.config import ConfigurationError, load_service_settings
from image_correction.dino_settings import load_dino_service_settings
from image_correction.gpu_ledger import GpuCapacity
from image_correction.host_service_set import (
    HostServiceSetError,
    budgeted_lease_claim,
    load_host_service_set,
    validate_host_service_set,
)
from image_correction.ocr_settings import load_ocr_service_settings

GIB = 1 << 30
HOST = "configs/hosts/dev-8gb.example.yaml"
DINO = "configs/services/dino-dev-8gb.example.yaml"
SURYA = "configs/services/ocr-surya-dev-8gb.example.yaml"
PADDLE = "configs/services/ocr-paddle-dev-8gb.example.yaml"
SAM3 = "configs/services/sam3.example.yaml"
EMBEDDING = "configs/services/embedding-qwen3-vl.example.yaml"
MEASURED_TOTAL = 8_546_942_976  # nvidia-smi 8151 MiB (task file, B2 progress 1)


@pytest.fixture
def root(project_root: Path, project_tmp: Path) -> Path:
    owned = project_tmp / "host-root"
    for relative in (HOST, DINO, SURYA, PADDLE, SAM3, EMBEDDING):
        target = owned / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes((project_root / relative).read_bytes())
    return owned


def edit(root: Path, relative: str, change: Callable[[dict[str, Any]], None]) -> None:
    path = root / relative
    payload = yaml.safe_load(path.read_text(encoding="utf-8"))
    change(payload)
    path.write_text(yaml.safe_dump(payload, sort_keys=False), encoding="utf-8")


def resolved(root: Path, relative: str, kind: Any) -> Any:
    # What each server passes: the owned (semantic) loader of its kind.
    if kind == "dino":
        return load_dino_service_settings(relative, root)
    if kind == "ocr":
        return load_ocr_service_settings(relative, root)
    return load_service_settings(relative, root, kind)


def share(section: str, value: str) -> Callable[[dict[str, Any]], None]:
    def change(payload: dict[str, Any]) -> None:
        payload[section]["resources"]["share"] = value

    return change


def test_the_committed_dev_host_validates_for_every_member(root: Path) -> None:
    host = load_host_service_set(root, HOST)
    assert host.vram_totals() == {0: MEASURED_TOTAL}
    for relative, kind in ((DINO, "dino"), (SURYA, "ocr"), (PADDLE, "ocr")):
        claims = validate_host_service_set(resolved(root, relative, kind), kind)
        assert sorted(claim.member.kind for claim in claims) == ["dino", "ocr", "ocr"]
        assert all(claim.gpu_ids == frozenset({0}) for claim in claims)
        assert budgeted_lease_claim(resolved(root, relative, kind), kind) is None  # time_shared


def test_warm_peers_bind_each_overlapping_editor_route(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from image_correction import host_service_set
    from image_correction.config import GpuSharingSettings
    from image_correction.gpu_lease import GpuLeaseManager, GpuLeasePolicy

    profile = "configs/services/editor.example.yaml"
    editor_ids = ("editor-a", "editor-b", "editor-c")
    editor_gpus = dict(zip(editor_ids, (0, 0, 1), strict=True))
    sharing = GpuSharingSettings(
        mode="host_lease",
        lease_timeout_seconds=2.0,
        host_service_set=HOST,
        lease_directory=".tmp/v4-test-leases",
    )

    def editors(payload: dict[str, Any]) -> None:
        payload.update(
            lease_directory=sharing.lease_directory,
            gpus=[{"id": index, "vram_total_bytes": MEASURED_TOTAL} for index in (0, 1)],
            members=[
                *[
                    {"profile": profile, "kind": "editor", "service_id": route}
                    for route in editor_ids
                ],
                {"profile": DINO, "kind": "dino", "service_id": None},
            ],
        )

    edit(root, HOST, editors)

    # Double only loaded profile resources. Host parsing and peer projection are production.
    def member_claim(_root: Path, member: host_service_set.HostServiceMember):
        if member.kind == "dino":
            return sharing, frozenset({1}), None
        return sharing, frozenset({editor_gpus[member.service_id]}), None

    monkeypatch.setattr(host_service_set, "_load_member_claim", member_claim)
    a, b, c = (
        host_service_set.lease_participant_label(root, root / profile, "editor", route)
        for route in editor_ids
    )
    assert len({a, b, c}) == 3
    labels = host_service_set.peer_lease_labels(root, sharing, own_label=a, gpu_ids=(0,))
    assert labels == (b,), "a same-kind overlapping editor was lost from the peer set"
    peers = host_service_set.peer_lease_protocols(root, sharing, own_label=a, gpu_ids=(0,))
    assert peers is not None
    assert peers.participants == (b,) and peers.legacy_labels == ("editor",)

    policy = GpuLeasePolicy("host_lease", root / sharing.lease_directory, 2.0, label="editor")
    own, peer = (GpuLeaseManager(policy, participant=label) for label in (a, b))
    try:
        own.publish_protocol()
        assert own.missing_protocol(labels) == (b,)
        peer.publish_protocol()
        assert own.missing_protocol(labels) == ()
        (policy.directory / "protocol-dino").write_bytes(b"gpu-lease/2\n")
        assert (
            own.warm_protocol_refusal(peers.participants, legacy_labels=peers.legacy_labels) is None
        )
        own.retract_protocol()
        assert own.missing_protocol(labels) == ()
    finally:
        own.retract_protocol()
        peer.retract_protocol()


def test_a_budgeted_member_gets_its_need_and_the_gpu_capacity(root: Path) -> None:
    edit(root, DINO, share("dino", "budgeted"))
    claim = budgeted_lease_claim(resolved(root, DINO, "dino"), "dino")
    assert claim is not None
    # DINO: one worker x (6 GiB budget + 1 GiB reserve). The OCR members are time_shared with
    # release_proof process_exit, so they leave nothing idle: capacity is the board total.
    assert dict(claim.need_bytes) == {0: 7 * GIB}
    assert dict(claim.capacity) == {0: GpuCapacity(MEASURED_TOTAL, MEASURED_TOTAL)}


def test_idle_residency_outside_the_group_reduces_the_capacity(root: Path) -> None:
    # Surya joins the budgeted group; DINO stays time_shared under allocator_zero, so its
    # 1 GiB CUDA context stays resident while idle and is not available to the group.
    edit(root, SURYA, share("ocr", "budgeted"))
    claim = budgeted_lease_claim(resolved(root, SURYA, "ocr"), "ocr")
    assert claim is not None
    assert dict(claim.need_bytes) == {0: 6 * GIB}
    assert dict(claim.capacity) == {0: GpuCapacity(MEASURED_TOTAL, MEASURED_TOTAL - GIB)}


def test_two_budgeted_members_must_fit_together(root: Path) -> None:
    edit(root, DINO, share("dino", "budgeted"))
    edit(root, SURYA, share("ocr", "budgeted"))
    # 7 GiB DINO + (5 + 1) GiB Surya > 7.96 GiB: refused before serving.
    with pytest.raises(HostServiceSetError, match="budgeted"):
        validate_host_service_set(resolved(root, DINO, "dino"), "dino")
    # 3 GiB + 4 GiB fit the measured board together.
    edit(
        root,
        DINO,
        lambda payload: payload["dino"]["resources"].update(gpu_vram_budget_bytes={0: 2 * GIB}),
    )
    edit(
        root,
        SURYA,
        lambda payload: payload["ocr"]["resources"].update(gpu_vram_budget_bytes={0: 3 * GIB}),
    )
    claim = budgeted_lease_claim(resolved(root, DINO, "dino"), "dino")
    assert claim is not None and dict(claim.need_bytes) == {0: 3 * GIB}
    ocr = budgeted_lease_claim(resolved(root, SURYA, "ocr"), "ocr")
    assert ocr is not None and dict(ocr.need_bytes) == {0: 4 * GIB}
    assert claim.capacity == ocr.capacity  # one GPU, one capacity for the whole group


def test_a_budgeted_member_beside_sam3_admits_the_sam3_bytes(root: Path) -> None:
    # B3: SAM 3 declares ``resources``, so a budgeted member beside it is admitted by bytes
    # (pre-B3 a SAM 3 member had no resources block and this set was refused outright).
    edit(root, DINO, share("dino", "budgeted"))

    def time_shared_sam(budget: int) -> Callable[[dict[str, Any]], None]:
        def change(payload: dict[str, Any]) -> None:
            section = payload["segmentation"]
            section["resources"].update(
                share="time_shared", gpu_ids=[0], gpu_vram_budget_bytes={0: budget}
            )
            section["gpu_lease"].update(lease_timeout_seconds=30.0, host_service_set=f"./{HOST}")

        return change

    edit(root, SAM3, time_shared_sam(3 * GIB))
    edit(
        root,
        HOST,
        lambda payload: payload["members"].append(
            {"profile": f"./{SAM3}", "kind": "sam3", "service_id": None}
        ),
    )
    claims = validate_host_service_set(resolved(root, DINO, "dino"), "dino")
    assert "sam3" in {claim.member.kind for claim in claims}
    # A SAM 3 holding phase larger than the board is refused by its bytes.
    edit(root, SAM3, time_shared_sam(MEASURED_TOTAL))
    with pytest.raises(HostServiceSetError, match="exceed"):
        validate_host_service_set(resolved(root, DINO, "dino"), "dino")


def test_a_member_on_an_undeclared_gpu_is_refused(root: Path) -> None:
    edit(root, HOST, lambda payload: payload.update(gpus=[{"id": 1, "vram_total_bytes": 8 * GIB}]))
    with pytest.raises(HostServiceSetError, match="GPU 0 is not declared"):
        validate_host_service_set(resolved(root, DINO, "dino"), "dino")


def test_members_that_do_not_fit_the_declared_total_are_refused(root: Path) -> None:
    edit(root, HOST, lambda payload: payload["gpus"][0].update(vram_total_bytes=6 * GIB))
    with pytest.raises(HostServiceSetError, match="exceeds the total"):
        validate_host_service_set(resolved(root, DINO, "dino"), "dino")


@pytest.mark.parametrize("kind", ["reranker", "restorer"])
def test_a_pool_member_is_never_a_serving_process_of_a_host_set(root: Path, kind: str) -> None:
    # B4 lifted the B2 refusal of the reranker: the two concept-pool members are read from their
    # own profiles as peers, but no host-set service process is one of them.
    with pytest.raises(HostServiceSetError, match="loaded in process by the concept model pool"):
        validate_host_service_set(resolved(root, DINO, "dino"), kind)  # type: ignore[arg-type]


@pytest.mark.parametrize("kind", ["reranker", "restorer"])
def test_a_listed_pool_member_without_a_profile_fails_the_set(root: Path, kind: str) -> None:
    edit(
        root,
        HOST,
        lambda payload: payload["members"].append(
            {"profile": f"./configs/services/{kind}.yaml", "kind": kind, "service_id": None}
        ),
    )
    with pytest.raises(HostServiceSetError, match="member profile is invalid"):
        validate_host_service_set(resolved(root, DINO, "dino"), "dino")


def test_the_0_1_schema_is_refused_by_name(root: Path) -> None:
    (root / HOST).write_text(
        "schema_version: '0.1'\nlease_directory: ./.tmp/gpu-leases\nmembers: []\n",
        encoding="utf-8",
    )
    with pytest.raises(HostServiceSetError, match=r"0\.1 is replaced by host-resources/1"):
        load_host_service_set(root, HOST)


def test_a_budgeted_profile_without_a_host_file_is_refused(root: Path) -> None:
    edit(root, DINO, share("dino", "budgeted"))
    edit(root, DINO, lambda payload: payload["dino"]["gpu_lease"].update(host_service_set=None))
    with pytest.raises(ConfigurationError):
        resolved(root, DINO, "dino")


def test_a_member_its_own_service_would_refuse_fails_the_set(root: Path) -> None:
    # The DINO member is loaded semantically even when OCR validates the set: a profile
    # with two workers per slot (refused by DINO) cannot contribute a claim.
    edit(root, DINO, lambda payload: payload["dino"]["resources"].update(workers_per_gpu=2))
    with pytest.raises(HostServiceSetError, match="member profile is invalid"):
        validate_host_service_set(resolved(root, SURYA, "ocr"), "ocr")


def test_an_ocr_member_its_own_service_would_refuse_fails_the_set(root: Path) -> None:
    # The OCR member goes through the OCR loader even when DINO validates the set: a release
    # proof outside the OCR capability table (structurally valid) cannot contribute a claim.
    edit(
        root,
        PADDLE,
        lambda payload: payload["ocr"]["resources"]["lifecycle"].update(
            release_proof="allocator_zero"
        ),
    )
    with pytest.raises(HostServiceSetError, match="member profile is invalid"):
        validate_host_service_set(resolved(root, DINO, "dino"), "dino")


def list_embedding(root: Path, *, without: tuple[str, ...] = ()) -> None:
    # The committed example leaves host_service_set null (reviews A F-2 / B B-2): the static
    # check refuses it beside DINO on the measured board. These tests list it explicitly.
    def member(payload: dict[str, Any]) -> None:
        payload["members"] = [m for m in payload["members"] if m["profile"] not in without]
        payload["members"].append(
            {"profile": "./" + EMBEDDING, "kind": "embedding", "service_id": None}
        )

    edit(root, HOST, member)
    edit(
        root,
        EMBEDDING,
        lambda p: p["embedding"]["engine"]["gpu_lease"].update(host_service_set="./" + HOST),
    )


def test_the_committed_embedding_profile_declares_no_host_set(project_root: Path) -> None:
    payload = yaml.safe_load((project_root / EMBEDDING).read_text(encoding="utf-8"))
    assert payload["embedding"]["engine"]["gpu_lease"]["host_service_set"] is None


def test_the_vl_embedding_beside_dino_exceeds_the_measured_8gb_board(root: Path) -> None:
    # 7 GiB DINO peak + the embedding's 1 GiB allocator_zero idle CUDA context = 8 GiB, which is
    # more than the measured 7.96 GiB board: fail closed before serving, no silent co-residency.
    list_embedding(root)

    with pytest.raises(HostServiceSetError, match="idle members' resident bytes exceed"):
        validate_host_service_set(resolved(root, EMBEDDING, "embedding"), "embedding")


def test_the_vl_embedding_is_admitted_beside_the_ocr_readers_on_the_8gb_board(root: Path) -> None:
    # Without DINO the OCR readers leave nothing resident (process_exit), so the 7 GiB peak fits.
    list_embedding(root, without=("./" + DINO,))

    claims = validate_host_service_set(resolved(root, EMBEDDING, "embedding"), "embedding")

    (claim,) = (item for item in claims if item.member.kind == "embedding")
    assert {item.member.kind for item in claims} == {"embedding", "ocr"}
    assert claim.gpu_ids == frozenset({0})
    assert claim.sharing.mode == "host_lease"


def test_a_larger_board_admits_the_vl_embedding_beside_dino(root: Path) -> None:
    # Override: with 8 GiB (7 + 1) available the same set is accepted, so the refusal above
    # comes from the board total and not from the member.
    list_embedding(root)
    edit(root, HOST, lambda p: p["gpus"][0].update(vram_total_bytes=8 * GIB))

    claims = validate_host_service_set(resolved(root, EMBEDDING, "embedding"), "embedding")

    assert {item.member.kind for item in claims} == {"dino", "embedding", "ocr"}


def test_a_board_below_the_vl_embedding_peak_is_refused(root: Path) -> None:
    list_embedding(root, without=("./" + DINO,))
    edit(root, HOST, lambda p: p["gpus"][0].update(vram_total_bytes=6 * GIB + GIB // 2))

    with pytest.raises(HostServiceSetError, match="exceeds the total"):
        validate_host_service_set(resolved(root, EMBEDDING, "embedding"), "embedding")


def test_an_exclusive_vl_embedding_beside_other_members_is_refused(root: Path) -> None:
    list_embedding(root, without=("./" + DINO,))

    def exclusive(payload: dict[str, Any]) -> None:
        payload["embedding"]["engine"]["resources"]["share"] = "exclusive"
        payload["embedding"]["engine"]["gpu_lease"]["lease_timeout_seconds"] = None

    edit(root, EMBEDDING, exclusive)

    with pytest.raises(HostServiceSetError, match="claimed by more than one service"):
        validate_host_service_set(resolved(root, EMBEDDING, "embedding"), "embedding")


def test_a_vl_embedding_that_names_the_host_but_is_not_listed_is_refused(root: Path) -> None:
    edit(
        root,
        EMBEDDING,
        lambda p: p["embedding"]["engine"]["gpu_lease"].update(host_service_set="./" + HOST),
    )

    with pytest.raises(HostServiceSetError, match="not a member"):
        validate_host_service_set(resolved(root, EMBEDDING, "embedding"), "embedding")


def test_a_non_member_cannot_borrow_the_declaration(root: Path) -> None:
    edit(
        root,
        HOST,
        lambda payload: payload.update(
            members=[m for m in payload["members"] if not m["profile"].endswith(DINO)]
        ),
    )
    with pytest.raises(HostServiceSetError, match="not a member"):
        budgeted_lease_claim(resolved(root, DINO, "dino"), "dino")
