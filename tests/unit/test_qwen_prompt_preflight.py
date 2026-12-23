"""Exact CPU Qwen prompt preflight over the approved local processor bytes."""

from __future__ import annotations

import copy
import hashlib
import importlib
import os
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml
from pydantic import ValidationError
from test_audit_plan import valid_plan, validate
from test_flux_correction_prompt_budget import (
    _two_edit_reference_plan,
    job_f_plan,
    job_f_request,
)

from image_correction.config import (
    QWEN21_METADATA_MANIFEST_PATH,
    CorrectionEditorTextSettings,
    RuntimeSettings,
    load_runtime_settings,
)
from image_correction.correction_gate import PromptPreflightEvidence
from image_correction.correction_production import (
    CorrectionProductionComposition,
    CorrectionProductionError,
    _route_budget_finding,
)
from image_correction.edit_compiler import compile_edit_instruction
from image_correction.editor_contracts import MaskTransport
from image_correction.flux_prompt_preflight import compile_flux_plan_prompt
from image_correction.paths import ProjectPaths
from image_correction.prompt_budget import PromptBudgetRoute
from image_correction.prompt_contract import PromptContract
from image_correction.qwen_prompt_contract import qwen_prompt_contract
from image_correction.qwen_prompt_tokens import (
    QWEN21_PROMPT_RESERVED_TOKEN,
    QWEN21_PROMPT_TOO_LONG,
    QwenPromptCounter,
    QwenPromptError,
    load_qwen_prompt_counter,
    prompt_position_budget,
)
from image_correction.support_assembly import ReferenceImageEvidence
from tests.support.artifact_presence import artifact_absent

ROOT = Path(__file__).resolve().parents[2]
PROCESSOR = ROOT / "models/editors/qwen-image-2.1/official/processor"
EDITOR_TEXT_OFF = CorrectionEditorTextSettings(form="checklist", exclude_changed_from_keep=False)


def _assert_source_origin() -> None:
    expected = os.environ.get("QWEN_EXPECTED_SOURCE_ROOT")
    if expected is None:
        return
    root = Path(expected).resolve()
    for name in (
        "image_correction.config",
        "image_correction.correction_production",
        "image_correction.openai_images_editor",
        "image_correction.qwen_prompt_contract",
        "image_correction.qwen_prompt_tokens",
    ):
        module = importlib.import_module(name)
        assert Path(module.__file__).resolve().is_relative_to(root), name


@pytest.fixture(scope="module")
def counter() -> QwenPromptCounter:
    # A clean CI checkout lacks the ignored model directory; skip only when nothing is there.
    # A present but malformed or changed processor still fails inside load_qwen_prompt_counter.
    if artifact_absent(PROCESSOR):
        pytest.skip(f"approved Qwen processor is absent: {PROCESSOR.relative_to(ROOT).as_posix()}")
    resolved = load_runtime_settings("configs/dev.yaml", ROOT)
    route = resolved.settings.editor.openai_images_routes["qwen-image-images-edit"]
    assert route.prompt_contract is not None
    return load_qwen_prompt_counter(
        resolved.project_paths,
        tokenizer_path=PROCESSOR,
        contract=route.prompt_contract,
    )


def _contract(counter: QwenPromptCounter, **changes: object) -> PromptContract:
    return PromptContract.model_validate({**counter.contract.model_dump(), **changes})


def _route(
    counter: QwenPromptCounter,
    max_characters: int,
    max_resolution: int | None,
    size_multiple: int,
    max_references: int,
    route_id: str = "qwen",
) -> PromptBudgetRoute:
    """One guarded Qwen route of the single budget map (n7gen1)."""

    return PromptBudgetRoute(
        route_id=route_id,
        model_family=counter.model_family,
        counter=counter,
        projection="qwen_image_indexed_v1",
        mask_transport=MaskTransport.NONE,
        max_prompt_characters=max_characters,
        max_reference_images=max_references,
        size_multiple=size_multiple,
        max_resolution=max_resolution,
        reference_tag_style="qwen_angle",
    )


def _fits(
    plan: object,
    source: object,
    route: PromptBudgetRoute,
    references: object = None,
    support: object = None,
) -> bool:
    finding = _route_budget_finding(
        {route.route_id: route},
        route.route_id,
        plan,  # type: ignore[arg-type]
        source,  # type: ignore[arg-type]
        references,  # type: ignore[arg-type]
        support,  # type: ignore[arg-type]
    )
    return finding is None


class _DoubleCounter(QwenPromptCounter):
    """Test double over the real Qwen counter: ``check`` is replaced, the rest is production."""

    def __init__(self, contract: PromptContract) -> None:
        self.contract = contract


def test_v06_plan_projection_is_the_final_instruction() -> None:
    plan = job_f_plan()
    prompt = compile_flux_plan_prompt(
        plan,  # type: ignore[arg-type]
        projection="edit_instruction_v06",
        mask_transport=MaskTransport.NONE,
    )
    request = job_f_request()
    canonical_ids = {
        text: f"preserve-{hashlib.sha256(text.encode()).hexdigest()[:24]}"
        for text in plan.edits[0].preserve_content
    }
    request.edits[0].preservation_ids = tuple(canonical_ids.values())
    for item in request.preservation:
        item.preservation_id = canonical_ids[item.text]
    request.selected_mask_transport = MaskTransport.NONE
    assert prompt == compile_edit_instruction(request).text  # type: ignore[arg-type]


def test_cpu_counter_imports_no_gpu_runtime(project_tmp: Path) -> None:
    environment = os.environ.copy()
    environment.update(
        PYTHONPATH=str(ROOT / "src"),
        PYTHONNOUSERSITE="1",
        PYTHONDONTWRITEBYTECODE="1",
        TMP=str(project_tmp),
        TEMP=str(project_tmp),
        TMPDIR=str(project_tmp),
        HF_HOME=str(project_tmp / "hf-cache"),
        HF_HUB_OFFLINE="1",
        TRANSFORMERS_OFFLINE="1",
        DIFFUSERS_OFFLINE="1",
    )
    check = (
        "import sys, image_correction.qwen_prompt_tokens as q; "
        "assert 'torch' not in sys.modules; "
        "assert 'transformers' not in sys.modules; "
        "print(q.__file__)"
    )
    result = subprocess.run(
        [sys.executable, "-c", check],
        cwd=ROOT,
        env=environment,
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert str(ROOT / "src" / "image_correction") in result.stdout


def test_selected_model_runtime_constants_match_listener() -> None:
    from image_correction.config import QWEN21_METADATA_MANIFEST_SHA256, WEELLM_REVISION
    from image_correction.qwen21_editor import QWEN21_MODEL_ID
    from image_correction.qwen_prompt_contract import (
        QWEN_PROCESSOR_MANIFEST_SHA256,
        QWEN_PROMPT_MODEL_ID,
        QWEN_PROMPT_RUNTIME_REVISION,
    )

    assert QWEN_PROMPT_MODEL_ID == QWEN21_MODEL_ID
    assert f"weellm:{WEELLM_REVISION}" == QWEN_PROMPT_RUNTIME_REVISION
    assert QWEN_PROCESSOR_MANIFEST_SHA256 == QWEN21_METADATA_MANIFEST_SHA256


def test_listener_and_cpu_counter_use_identical_prompt_positions(
    counter: QwenPromptCounter,
) -> None:
    import tokenizers

    from image_correction.qwen21_editor import _PinnedPromptTokenizer
    from image_correction.qwen21_editor import prompt_position_budget as listener_budget
    from image_correction.qwen_prompt_tokens import system_drop_tokens

    listener_tokenizer = _PinnedPromptTokenizer(
        tokenizers.Tokenizer.from_file(str(PROCESSOR / "tokenizer.json"))
    )
    assert listener_tokenizer.reserved_tokens() == counter._reserved
    assert system_drop_tokens(listener_tokenizer) == counter._drop_tokens
    cases = (
        ("Paint 蓝色 mug.", ((1024, 768),)),
        ('Keep {"tag":"猫"}.', ((1024, 768), (2048, 512))),
        ("red " * 63, ((512, 512),)),
    )
    for prompt, sizes in cases:
        expected = counter.check(
            prompt,
            condition_sizes=sizes,
            target_size=(1024, 768),
            max_prompt_characters=len(prompt),
        )
        actual = listener_budget(
            listener_tokenizer,
            prompt,
            condition_sizes=sizes,
            target_size=(1024, 768),
            resolution=counter.contract.condition_resolution,
            drop_tokens=system_drop_tokens(listener_tokenizer),
        )
        assert actual.target_frame == expected.target_frame
        assert actual.condition_frames == expected.condition_frames
        assert actual.text_tokens == expected.text_tokens


def test_old_qwen_v4_evidence_cannot_claim_the_v6_contract() -> None:
    from test_openai_images_editor import evidence as probe_evidence

    from image_correction.openai_images_editor import OpenAIImagesEditCapabilityEvidence

    old = probe_evidence().model_dump(mode="python")
    old.update(
        evidence_revision="openai_images_edit_probe_v4",
        model_variant="qwen-image-2.1",
        prompt_projection=None,
        prompt_contract=None,
    )
    with pytest.raises(ValidationError, match="evidence_revision does not fit the model family"):
        OpenAIImagesEditCapabilityEvidence.model_validate(old)


def test_real_processor_unicode_conditions_caps_and_controls(counter: QwenPromptCounter) -> None:
    prompt = 'Paint 蓝色 mug; keep {"tag":"猫"} and <item>文字</item>.'
    one = counter.check(
        prompt,
        condition_sizes=((1024, 768),),
        target_size=(1024, 768),
        max_prompt_characters=len(prompt),
    )
    two = counter.check(
        prompt,
        condition_sizes=((1024, 768), (2048, 512)),
        target_size=(1024, 768),
        max_prompt_characters=len(prompt),
    )
    assert two.condition_frames > one.condition_frames
    assert two.target_frame > one.target_frame
    with pytest.raises(QwenPromptError) as characters:
        counter.check(
            prompt + "!",
            condition_sizes=((1024, 768),),
            target_size=(1024, 768),
            max_prompt_characters=len(prompt),
        )
    assert characters.value.code == QWEN21_PROMPT_TOO_LONG
    exact = "red " * 63
    short = QwenPromptCounter(counter._tokenizer, _contract(counter, max_prompt_tokens=64))
    assert (
        short.check(
            exact,
            condition_sizes=((1024, 768),),
            target_size=(1024, 768),
            max_prompt_characters=len(exact),
        ).prompt_tokens
        == 64
    )
    with pytest.raises(QwenPromptError) as caught:
        short.check(
            exact + "red ",
            condition_sizes=((1024, 768),),
            target_size=(1024, 768),
            max_prompt_characters=len(exact) + 4,
        )
    assert caught.value.code == QWEN21_PROMPT_TOO_LONG
    for reserved in counter._reserved:
        with pytest.raises(QwenPromptError) as refused:
            counter.check(
                "literal " + reserved,
                condition_sizes=((1024, 768),),
                target_size=(1024, 768),
                max_prompt_characters=1024,
            )
        assert refused.value.code == QWEN21_PROMPT_RESERVED_TOKEN


def test_nondefault_resolution_and_concurrent_first_use(counter: QwenPromptCounter) -> None:
    reduced = QwenPromptCounter(counter._tokenizer, _contract(counter, condition_resolution=512))

    def check_one(index: int) -> int:
        return reduced.check(
            f"Paint mug {index} blue.",
            condition_sizes=((1024, 768),),
            target_size=(1024, 768),
            max_prompt_characters=128,
        ).target_frame

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(check_one, range(32)))
    assert len(results) == 32
    assert (
        max(results)
        < counter.check(
            "Paint mug 0 blue.",
            condition_sizes=((1024, 768),),
            target_size=(1024, 768),
            max_prompt_characters=128,
        ).target_frame
    )


def test_real_processor_positive_position_boundary(counter: QwenPromptCounter) -> None:
    _assert_source_origin()
    for repeats, expected in ((8112, 8191), (8113, 8192)):
        prompt = "red " * repeats
        budget = prompt_position_budget(
            counter._tokenizer,
            prompt,
            condition_sizes=((1024, 1024),),
            target_size=(1024, 1024),
            resolution=1024,
            drop_tokens=counter._drop_tokens,
        )
        assert budget.target_frame == expected
        wide = QwenPromptCounter(counter._tokenizer, _contract(counter, max_prompt_tokens=8192))
        if expected == 8191:
            assert wide.check(
                prompt,
                condition_sizes=((1024, 1024),),
                target_size=(1024, 1024),
                max_prompt_characters=len(prompt),
            ).within_limit
        else:
            with pytest.raises(QwenPromptError) as refused:
                wide.check(
                    prompt,
                    condition_sizes=((1024, 1024),),
                    target_size=(1024, 1024),
                    max_prompt_characters=len(prompt),
                )
            assert refused.value.code == QWEN21_PROMPT_TOO_LONG


@pytest.mark.parametrize("change", ["missing", "changed", "extra", "symlink", "outside"])
def test_processor_requires_exact_project_local_files(
    counter: QwenPromptCounter, project_tmp: Path, change: str
) -> None:
    manifest_source = ROOT / QWEN21_METADATA_MANIFEST_PATH
    manifest_target = project_tmp / QWEN21_METADATA_MANIFEST_PATH
    manifest_target.parent.mkdir(parents=True)
    shutil.copy2(manifest_source, manifest_target)
    processor = project_tmp / "models/processor"
    shutil.copytree(PROCESSOR, processor)
    target = processor / "added_tokens.json"
    if change == "missing":
        target.unlink()
    elif change == "changed":
        target.write_bytes(target.read_bytes() + b"x")
    elif change == "extra":
        (processor / "other.json").write_bytes(b"{}")
    else:
        if change == "symlink":
            target.unlink()
            try:
                target.symlink_to(processor / "tokenizer.json")
            except OSError:
                pytest.skip("this Windows account cannot create a symlink")
        else:
            processor = PROCESSOR
    with pytest.raises(QwenPromptError, match="approved Qwen processor"):
        load_qwen_prompt_counter(
            ProjectPaths(project_tmp), tokenizer_path=processor, contract=counter.contract
        )


def test_descriptor_omission_and_managed_override_validation(counter: QwenPromptCounter) -> None:
    _assert_source_origin()
    for key, field in PromptContract.model_fields.items():
        # condition_size_policy is optional: its runtime_default value is omitted from the
        # dump so pre-R3-GEN-WIRE contract digests stay stable.
        if not field.is_required():
            continue
        data = counter.contract.model_dump()
        data.pop(key)
        with pytest.raises(ValidationError):
            PromptContract.model_validate(data)
    omitted = counter.contract.model_dump()
    assert "condition_size_policy" not in omitted
    assert PromptContract.model_validate(omitted).condition_size_policy == "runtime_default"
    raw = yaml.safe_load((ROOT / "configs/dev.yaml").read_text(encoding="utf-8"))
    route = raw["editor"]["openai_images_routes"]["qwen-image-images-edit"]
    route["prompt_contract"]["max_prompt_tokens"] = 1536
    with pytest.raises(ValidationError, match="route prompt identity differs"):
        RuntimeSettings.model_validate(raw)
    raw = copy.deepcopy(raw)
    route = raw["editor"]["openai_images_routes"]["qwen-image-images-edit"]
    route["prompt_contract"]["max_prompt_tokens"] = 2048
    route["prompt_contract"] = None
    with pytest.raises(ValidationError, match="requires its prompt contract"):
        RuntimeSettings.model_validate(raw)
    raw = yaml.safe_load((ROOT / "configs/dev.yaml").read_text(encoding="utf-8"))
    route = raw["editor"]["openai_images_routes"]["qwen-image-images-edit"]
    route["runtime_revision"] = "main:f9c2791460b3"
    with pytest.raises(ValidationError, match="algorithm mapping is unsupported"):
        RuntimeSettings.model_validate(raw)
    raw = yaml.safe_load((ROOT / "configs/dev.yaml").read_text(encoding="utf-8"))
    route = raw["editor"]["openai_images_routes"]["qwen-image-images-edit"]
    route["max_prompt_characters"] -= 1
    with pytest.raises(ValidationError, match="route prompt identity differs"):
        RuntimeSettings.model_validate(raw)
    raw = yaml.safe_load((ROOT / "configs/dev.yaml").read_text(encoding="utf-8"))
    route = raw["editor"]["openai_images_routes"]["qwen-image-images-edit"]
    route["source_size_multiple"] = 16
    with pytest.raises(ValidationError, match="source geometry requires multiple 32"):
        RuntimeSettings.model_validate(raw)
    # The SGLang example carries its own prompt contract since R3-VAST-READY a2 and now
    # loads; test_auto_reference_off_golden covers it.


def test_qwen_route_uses_sent_geometry_and_refuses_unknown_references(
    counter: QwenPromptCounter,
) -> None:
    payload = valid_plan()
    payload["edits"][0]["reference_ids"] = []  # type: ignore[index]
    plan = validate(payload)
    recorded: list[tuple[tuple[int, int], ...]] = []

    class RecordingCounter(_DoubleCounter):
        # R2 P4a: pre-review budgets read the pinned condition resolution for references.
        def check(  # type: ignore[override]
            self, _prompt: str, *, condition_sizes: object, **_kwargs: object
        ) -> None:
            recorded.append(tuple(condition_sizes))  # type: ignore[arg-type]

    double = RecordingCounter(counter.contract)
    route = _route(double, 16384, 512, 32, 0)
    assert _fits(plan, SimpleNamespace(width=2048, height=1000), route)
    assert recorded == [((512, 224),)]
    # Without a resolution cap the unscaled 1000-pixel side is not a multiple of 32.
    assert not _fits(
        plan,
        SimpleNamespace(width=2048, height=1000),
        _route(counter, 16384, None, 32, 1),
    )


def _png(size: tuple[int, int], color: tuple[int, int, int]) -> bytes:
    from io import BytesIO

    from PIL import Image

    buffer = BytesIO()
    Image.new("RGB", size, color).save(buffer, format="PNG")
    return buffer.getvalue()


def _evidence(asset_id: str, data: bytes) -> ReferenceImageEvidence:
    """The real evidence type: production only trusts an instance of it."""

    return ReferenceImageEvidence(asset_id, f"image-{asset_id}", data)


def test_qwen_route_budget_counts_every_ordered_reference() -> None:
    """R2 P4a: the pinned Qwen RoPE counts the source plus each ordered reference."""

    plan, context = _two_edit_reference_plan(two_references=True)
    first, second = _png((640, 320), (200, 10, 10)), _png((96, 800), (10, 10, 200))
    digests = {
        "reference-1": hashlib.sha256(first).hexdigest(),
        "reference-2": hashlib.sha256(second).hexdigest(),
    }
    bound = SimpleNamespace(
        destination_bindings=context.destination_bindings,
        transfer_reader_policy=context.transfer_reader_policy,
        editor_references=tuple(
            SimpleNamespace(reference_asset_id=asset_id, reference_sha256=digest)
            for asset_id, digest in digests.items()
        ),
    )
    images = {
        "reference-1": _evidence("reference-1", first),
        "reference-2": _evidence("reference-2", second),
    }
    support = SimpleNamespace(
        evidence=SimpleNamespace(reference_images=images),
        max_image_pixels=4_000_000,
        editor_text=None,
    )
    recorded: list[tuple[tuple[int, int], ...]] = []
    refuse = {"over": False}

    class RecordingCounter(_DoubleCounter):
        """Test double: records the counted conditions and can refuse the budget."""

        def check(  # type: ignore[override]
            self, _prompt: str, *, condition_sizes: object, **_kwargs: object
        ) -> None:
            recorded.append(tuple(condition_sizes))  # type: ignore[arg-type]
            if refuse["over"]:
                raise QwenPromptError(QWEN21_PROMPT_TOO_LONG, "test double: frames exceeded")

    def fits(*args: object) -> bool:
        return _fits(*args)  # type: ignore[arg-type]

    source = SimpleNamespace(width=2048, height=1000)
    double = RecordingCounter(
        qwen_prompt_contract(max_prompt_tokens=2048, condition_resolution=1024)
    )
    route = _route(double, 16384, 512, 32, 2)
    # Pre-review has no bytes yet: each reference counts as a square condition.
    assert fits(plan, source, route, bound)
    assert recorded.pop() == ((512, 224), (1024, 1024), (1024, 1024))
    # Registration and import count each exact hash-bound header size in plan order.
    assert fits(plan, source, route, bound, support)
    assert recorded.pop() == ((512, 224), (640, 320), (96, 800))
    # A reference route also carries a plan without references: only the source counts.
    payload = valid_plan()
    payload["edits"][0]["reference_ids"] = []  # type: ignore[index]
    assert fits(validate(payload), source, route)
    assert recorded.pop() == ((512, 224),)
    # More ordered references than the route carries are refused before counting.
    narrow = _route(double, 16384, 512, 32, 1)
    assert not fits(plan, source, narrow, bound, support)
    assert recorded == []
    # Bytes that differ from the destination digest, or absent evidence, never fit.
    swapped = SimpleNamespace(
        evidence=SimpleNamespace(
            reference_images={**images, "reference-2": _evidence("reference-2", first)}
        ),
        max_image_pixels=4_000_000,
        editor_text=None,
    )
    assert not fits(plan, source, route, bound, swapped)
    missing = SimpleNamespace(
        evidence=SimpleNamespace(reference_images={"reference-1": images["reference-1"]}),
        max_image_pixels=4_000_000,
        editor_text=None,
    )
    assert not fits(plan, source, route, bound, missing)
    absent = SimpleNamespace(evidence=None, max_image_pixels=4_000_000, editor_text=None)
    assert not fits(plan, source, route, bound, absent)
    assert not fits(plan, source, route, None, support)
    # A reference over the configured pixel bound is refused by the bounded header read.
    tight = SimpleNamespace(
        evidence=support.evidence, max_image_pixels=640 * 320 - 1, editor_text=None
    )
    assert not fits(plan, source, route, bound, tight)
    assert recorded == []
    # The counter's refusal (frames or text over the RoPE table) is a refusal here.
    refuse["over"] = True
    assert not fits(plan, source, route, bound, support)
    assert recorded.pop() == ((512, 224), (640, 320), (96, 800))


def test_selected_registration_and_import_refuse_before_registry(
    counter: QwenPromptCounter, monkeypatch: pytest.MonkeyPatch
) -> None:
    _assert_source_origin()
    import image_correction.correction_production as production

    payload = valid_plan()
    payload["edits"][0]["reference_ids"] = []  # type: ignore[index]
    plan = validate(payload)
    authorization = SimpleNamespace(
        actor_id="actor-1",
        job_id="job-1",
        service_id="qwen",
        capability_id="capability-1",
        support_request=SimpleNamespace(reviewed_plan=SimpleNamespace(plan=plan), editor_text=None),
    )
    settings = SimpleNamespace(
        editor=SimpleNamespace(
            services={"qwen": object()},
            route_uses_cloud_boundary=lambda _id: False,
        )
    )

    class Runtime:
        def load_request_assets(self, *_args: object, **_kwargs: object) -> SimpleNamespace:
            return SimpleNamespace(
                request=SimpleNamespace(source_size=SimpleNamespace(width=1024, height=1024)),
                references=None,
            )

    class Registry:
        def register(self, *_args: object, **_kwargs: object) -> None:
            raise AssertionError("authorization must not be registered")

        def import_manifest(self, *_args: object, **_kwargs: object) -> None:
            raise AssertionError("authorization must not be imported")

    composition = CorrectionProductionComposition(
        app=object(),
        runtime=Runtime(),
        registry=Registry(),
        resolved=SimpleNamespace(settings=settings),
        route_capability_ids={"qwen": "capability-1"},
        budget_routes={"qwen": _route(counter, 1, None, 32, 0)},
    )
    now = datetime(2028, 1, 1, tzinfo=UTC)
    with pytest.raises(CorrectionProductionError, match="Prompt budget is unsupported"):
        composition.register_reviewed_authorization(
            authorization,
            idempotency_key="register-1",
            evaluated_at=now,
        )  # type: ignore[arg-type]
    monkeypatch.setattr(
        production, "decode_reviewed_execution_authorization", lambda _data: authorization
    )
    with pytest.raises(CorrectionProductionError, match="Prompt budget is unsupported"):
        composition.import_reviewed_authorization(
            b"manifest",
            idempotency_key="import-1",
            actor_id="actor-1",
            job_id="job-1",
            evaluated_at=now,
        )


def test_registration_and_import_count_the_exact_reference_sizes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """R2 P4a T1: registration and import pass ``support_request`` (exact header sizes).

    Pre-review counts each reference as a square. Without the support request,
    registration and import would repeat that lower bound and admit a plan whose exact
    reference sizes do not fit the RoPE table.
    """

    _assert_source_origin()
    import image_correction.correction_production as production

    plan, context = _two_edit_reference_plan(two_references=True)
    first, second = _png((640, 320), (200, 10, 10)), _png((96, 800), (10, 10, 200))
    bound = SimpleNamespace(
        destination_bindings=context.destination_bindings,
        transfer_reader_policy=context.transfer_reader_policy,
        editor_references=tuple(
            SimpleNamespace(
                reference_asset_id=asset_id, reference_sha256=hashlib.sha256(data).hexdigest()
            )
            for asset_id, data in (("reference-1", first), ("reference-2", second))
        ),
    )
    support = SimpleNamespace(
        reviewed_plan=SimpleNamespace(plan=plan),
        evidence=SimpleNamespace(
            reference_images={
                "reference-1": _evidence("reference-1", first),
                "reference-2": _evidence("reference-2", second),
            }
        ),
        max_image_pixels=4_000_000,
        editor_text=None,
    )
    authorization = SimpleNamespace(
        actor_id="actor-1",
        job_id="job-1",
        service_id="qwen",
        capability_id="capability-1",
        support_request=support,
    )
    settings = SimpleNamespace(
        editor=SimpleNamespace(
            services={"qwen": object()},
            route_uses_cloud_boundary=lambda _id: False,
        )
    )
    recorded: list[tuple[tuple[int, int], ...]] = []
    calls: list[tuple[str, object]] = []

    class SquareOnlyCounter(_DoubleCounter):
        """Test double: records the conditions; optionally fits square references only."""

        squares_only = False

        def check(  # type: ignore[override]
            self, _prompt: str, *, condition_sizes: object, **_kwargs: object
        ) -> None:
            sizes = tuple(condition_sizes)  # type: ignore[arg-type]
            recorded.append(sizes)
            if self.squares_only and any(width != height for width, height in sizes[1:]):
                raise QwenPromptError(QWEN21_PROMPT_TOO_LONG, "test double: frames exceeded")

    class Runtime:
        def load_request_assets(self, *_args: object, **_kwargs: object) -> SimpleNamespace:
            return SimpleNamespace(
                request=SimpleNamespace(source_size=SimpleNamespace(width=2048, height=1000)),
                references=bound,
            )

    class Registry:
        def register(self, _authorization: object, **kwargs: object) -> tuple[str, bool]:
            calls.append(("register", kwargs["destination_references"]))
            return "record", True

        def import_manifest(self, _payload: bytes, **kwargs: object) -> tuple[object, bool]:
            calls.append(("import", kwargs["destination_references"]))
            return SimpleNamespace(authorization_id="authorization-1"), True

    counter = SquareOnlyCounter(
        qwen_prompt_contract(max_prompt_tokens=2048, condition_resolution=1024)
    )
    route = _route(counter, 16384, 512, 32, 2)
    composition = CorrectionProductionComposition(
        app=object(),  # type: ignore[arg-type]
        runtime=Runtime(),  # type: ignore[arg-type]
        registry=Registry(),  # type: ignore[arg-type]
        resolved=SimpleNamespace(settings=settings),
        route_capability_ids={"qwen": "capability-1"},
        budget_routes={"qwen": route},
    )
    monkeypatch.setattr(
        production, "decode_reviewed_execution_authorization", lambda _data: authorization
    )
    now = datetime(2028, 1, 1, tzinfo=UTC)

    def register() -> object:
        return composition.register_reviewed_authorization(
            authorization,  # type: ignore[arg-type]
            idempotency_key="register-1",
            evaluated_at=now,
        )

    def import_manifest() -> object:
        return composition.import_reviewed_authorization(
            b"manifest",
            idempotency_key="import-1",
            actor_id="actor-1",
            job_id="job-1",
            evaluated_at=now,
        )

    exact = ((512, 224), (640, 320), (96, 800))
    assert register() == ("record", True)
    assert import_manifest() == ("authorization-1", True)
    assert recorded == [exact, exact]
    assert calls == [("register", bound), ("import", bound)]
    # The squares pre-review counts would fit; the exact sizes do not, so both refuse.
    counter.squares_only = True
    recorded.clear()
    for action in (register, import_manifest):
        with pytest.raises(CorrectionProductionError, match="Prompt budget is unsupported"):
            action()
    assert recorded == [exact, exact]
    assert len(calls) == 2


def test_production_composition_wires_qwen_review_guard(
    counter: QwenPromptCounter, monkeypatch: pytest.MonkeyPatch
) -> None:
    _assert_source_origin()
    import image_correction.correction_production as production

    captured: dict[str, object] = {}
    service = SimpleNamespace(enabled=True, gateway_actor_id=None, trusted_gateway_required=False)
    selected = SimpleNamespace(protocol="openai_images_edit")
    images = SimpleNamespace(data_boundary="self_hosted")
    editor = SimpleNamespace(
        services={"qwen": selected},
        openai_images_for_route=lambda _id: images,
        route_uses_cloud_boundary=lambda _id: False,
    )
    correction = SimpleNamespace(
        service=service,
        candidate_policy=SimpleNamespace(ordered_service_ids=("qwen",), route_chain=("qwen",)),
        preservation={"qwen": SimpleNamespace(max_resolution=None)},
        review=SimpleNamespace(automatic_add=None),
        region_replan_max_attempts=1,
        editor_text=EDITOR_TEXT_OFF,
    )
    resolved = SimpleNamespace(
        settings=SimpleNamespace(
            correction=correction,
            editor=editor,
            named_edit_verification=None,
            generation_pipeline=None,
            count_verification=None,
            merged_vlm=None,
        )
    )
    route_config = SimpleNamespace(
        model_variant="qwen-image-2.1",
        prompt_projection="qwen_image_indexed_v1",
        reference_tag_style="qwen_angle",
        max_prompt_characters=1,
        source_size_multiple=32,
        max_reference_images=0,
        mask_encoding="none",
    )

    class Executor:
        def __init__(self, **_kwargs: object) -> None:
            pass

        def supports(self, *_args: object) -> bool:
            return False

        def execute(self, *_args: object) -> None:
            raise AssertionError("no candidate may execute")

        def unplanned_prompt_fits(self, *_args: object) -> bool:
            return False

        def unplanned_references_fit(self, *_args: object) -> bool:
            return False

        def cancel_and_cleanup(self, *_args: object) -> None:
            pass

    class Runtime:
        def __init__(self, **_kwargs: object) -> None:
            pass

        def load_request_assets(self, *_args: object, **_kwargs: object) -> SimpleNamespace:
            return SimpleNamespace(
                request=SimpleNamespace(source_size=SimpleNamespace(width=1024, height=1024)),
                references=None,
            )

    monkeypatch.setattr(production, "correction_store_from_runtime", lambda _r: object())
    monkeypatch.setattr(
        production,
        "correction_settings_from_runtime",
        lambda _r: SimpleNamespace(config_sha256="a" * 64),
    )
    monkeypatch.setattr(production, "ReviewedExecutionRegistry", lambda *_args, **_kwargs: object())
    monkeypatch.setattr(
        production, "technical_profiles_from_runtime", lambda _r: {"qwen": object()}
    )
    monkeypatch.setattr(
        production,
        "_load_route_capabilities",
        lambda _r, _id: SimpleNamespace(
            capability_id="capability-1",
            supports_pixel_exact=False,
            mask_transport=MaskTransport.NONE,
        ),
    )
    monkeypatch.setattr(production, "_openai_images_route_config", lambda _r, _id: route_config)
    monkeypatch.setattr(production, "_openai_images_token_counter", lambda _r, _id: counter)
    monkeypatch.setattr(
        production, "openai_images_credential_provider", lambda _r, _images: lambda: "test-key"
    )
    monkeypatch.setattr(production, "OpenAIImagesCorrectionRouteExecutor", Executor)
    monkeypatch.setattr(production, "candidate_routes_from_runtime", lambda _r, _callbacks: ())
    monkeypatch.setattr(production, "candidate_settings_from_runtime", lambda _r: object())
    monkeypatch.setattr(production, "CandidateCoordinator", lambda **_kwargs: object())
    monkeypatch.setattr(production, "DurableCorrectionRuntime", Runtime)
    monkeypatch.setattr(
        production,
        "requirement_audit_runtime_from_settings",
        lambda _r, **kwargs: captured.update(kwargs) or object(),
    )
    monkeypatch.setattr(production, "correction_jobs_app_from_runtime", lambda **_kwargs: object())
    production.correction_production_from_settings(resolved)  # type: ignore[arg-type]
    check = captured.get("pre_review_check")
    assert callable(check)
    payload = valid_plan()
    payload["edits"][0]["reference_ids"] = []  # type: ignore[index]
    plan = validate(payload)
    invocation = SimpleNamespace(request=SimpleNamespace(request_id="job-1"))
    refused = check(plan, invocation)  # type: ignore[operator]
    assert isinstance(refused, PromptPreflightEvidence)
    assert refused.reason_code == "prompt_budget_unsupported"
    assert refused.route_id == "qwen" and refused.model_family == "qwen-image-2.1"
    # A fitting alternative can justify review; selected Qwen registration still refuses.
    # The check walks route_chain (primary then fallback, R3-FIX-282-A).
    correction.candidate_policy.ordered_service_ids = ("qwen", "other")
    correction.candidate_policy.route_chain = ("qwen", "other")
    assert check(plan, invocation) is True  # type: ignore[operator]


@pytest.mark.asyncio
async def test_final_client_preflight_refuses_before_provider(
    counter: QwenPromptCounter,
) -> None:
    _assert_source_origin()
    from test_openai_images_editor import (
        FakeTransport,
        config,
        evidence,
        image_payload,
        request_without_mask_or_references,
        route_instruction,
    )

    from image_correction.editor_contracts import (
        CanvasMode,
        CanvasRequest,
        EditorResultStatus,
        EditRequest,
        ImageRole,
        ReferenceSupport,
    )
    from image_correction.openai_images_editor import (
        AsyncOpenAIImagesEditorAdapter,
        managed_listener_budget,
        openai_images_capabilities_from_config,
    )
    from image_correction.qwen_prompt_contract import (
        QWEN_PROMPT_MODEL_ID,
        QWEN_PROMPT_RUNTIME_REVISION,
    )

    contract = _contract(counter, max_prompt_tokens=64)
    local = load_runtime_settings("configs/dev.yaml", ROOT).settings.editor.local_services[
        "qwen-image"
    ]
    # R3-A1: Qwen evidence is v7 and binds the indexed projection and its tag style.
    selected = evidence(
        evidence_revision="openai_images_edit_probe_v7",
        prompt_projection="qwen_image_indexed_v1",
        reference_tag_style="qwen_angle",
        model_variant="qwen-image-2.1",
        model=QWEN_PROMPT_MODEL_ID,
        runtime_revision=QWEN_PROMPT_RUNTIME_REVISION,
        backend_id="qwen_image_2_1",
        prompt_contract=contract,
        source_size_multiple=32,
        mask_transport=MaskTransport.NONE,
        reference_support=ReferenceSupport.NONE,
        max_reference_images=0,
        observed_reference_images=0,
        mask_empty_full_partial_tested=False,
        mask_source_canvas_tested=False,
        managed_listener_budget=managed_listener_budget(local),
    )
    binding = config(
        capability_evidence=selected,
        model=QWEN_PROMPT_MODEL_ID,
        runtime_revision=QWEN_PROMPT_RUNTIME_REVISION,
        prompt_contract=contract,
        prompt_projection="qwen_image_indexed_v1",
        reference_tag_style="qwen_angle",
        source_size_multiple=32,
        max_reference_images=0,
        max_input_pixels=1024,
        max_output_pixels=1024,
    )
    capability = openai_images_capabilities_from_config(binding)
    request = request_without_mask_or_references(
        capability, CanvasRequest(mode=CanvasMode.SOURCE_SIZE)
    )
    source = image_payload("source-image", ImageRole.SOURCE, color="black", size=(32, 32))
    payload = request.model_dump(mode="python")
    payload["source"] = source
    payload["regions"][0]["source_sha256"] = source.descriptor.sha256
    request = EditRequest.model_validate(payload)
    # R3-A1: the route admits only its own compiled projection (no tags, 0 references).
    instruction = route_instruction(request, binding)
    assert "<image" not in instruction.text and "the image" in instruction.text
    transport = FakeTransport()
    adapter = AsyncOpenAIImagesEditorAdapter(
        binding,
        lambda: "test-key",
        transport=transport,
        prompt_token_counter=QwenPromptCounter(counter._tokenizer, contract),
    )
    try:
        result = await adapter.edit(request, instruction)
    finally:
        await adapter.close()
    assert result.status is EditorResultStatus.UNSUPPORTED
    assert result.reason_codes == ("openai_images_prompt_too_long",)
    assert transport.calls == []
