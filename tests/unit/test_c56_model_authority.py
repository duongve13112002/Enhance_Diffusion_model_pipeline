"""Model-field authority, binding and bounded transport: CPU doubles only."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest
from hypothesis import given
from hypothesis import strategies as st

import image_correction
from image_correction.language_fields import CountReading
from scripts.r3_e2e import collect_references as collector
from scripts.r3_e2e import licence_model as model
from tests.support import field_readings
from tests.support.reference_model import model_config, model_session
from tests.unit.test_r3_e2e_collector import ReplayClient, commons, config, prompts


def test_legacy_count_text_reader_is_refused():
    with pytest.raises(TypeError):
        field_readings.reading_for("two dogs")


def test_full_model_manifest_must_fit_its_configured_reader_budget(tmp_path):
    report = collector.collect(
        tmp_path,
        config(max_api_bytes=1000).collector,
        prompts(),
        ReplayClient(),
        rights_model=model_session(),
    )
    assert report["total_images"] == 0
    assert report["human_review"][0]["reason"] == "rights_model_manifest_oversize"
    output = tmp_path / config().collector.output_directory
    assert not any(path.is_dir() for path in output.iterdir())


@pytest.fixture(autouse=True)
def labelled_credential_file(tmp_path, monkeypatch):
    """Labelled loader double returns a synthetic credential without any file access."""
    from types import SimpleNamespace

    class Loader:
        def __init__(self, paths, *, max_bytes):
            assert paths.root == tmp_path and max_bytes > 0

        def load(self, filename):
            assert filename == "labelled-dummy"
            return SimpleNamespace(value="fixture-dummy")

    monkeypatch.setattr(model, "SecretLoader", Loader)


def test_origin_is_the_worktree_source() -> None:
    assert (
        Path(image_correction.__file__)
        .resolve()
        .is_relative_to(Path(__file__).resolve().parents[2] / "src")
    )


@pytest.mark.parametrize("key", list(model.RightsModelConfig.model_fields))
def test_every_model_configuration_key_is_required(key: str) -> None:
    raw = model_config().model_dump(mode="json")
    del raw[key]
    with pytest.raises(ValueError):
        model.RightsModelConfig.model_validate(raw)


@pytest.mark.parametrize(
    "key,value",
    [
        ("provider", " "),
        ("model", ""),
        ("call_budget", -1),
        ("call_budget", True),
        ("retries", -1),
        ("timeout_seconds", 0.0),
        ("timeout_seconds", float("inf")),
        ("max_output_tokens", 0),
        ("max_metadata_bytes", 0),
        ("max_response_bytes", 0),
        ("response_chunk_bytes", 0),
        ("asset_chunk_bytes", 0),
        ("jurisdiction_codes", ["de", "de"]),
        ("endpoint", "http://foreign.example/chat"),
        ("credential_file", " "),
        ("credential_max_bytes", 0),
        ("provider", "x\n"),
        ("transport_factory", "os:system"),
        ("evidence_text_characters", 0),
        ("evidence_category_limit", 0),
        ("permission_evidence_characters", 0),
        ("jurisdiction_codes", ["DE"]),
    ],
)
def test_invalid_model_configuration_refuses(key: str, value) -> None:
    with pytest.raises(ValueError):
        model_config(**{key: value})


def test_nondefault_identity_and_budget_reach_the_model() -> None:
    session = model_session()
    session.config = model_config(
        provider="fixture-provider",
        model="fixture-model",
        call_budget=1,
        jurisdiction_codes=("xy",),
    )
    record = {"title": "fixture evidence", "unexpected_rights_key": "complete untrusted metadata"}
    result = session.assess(record)
    assert (result.provider, result.model) == ("fixture-provider", "fixture-model")
    assert session.transport.calls[0]["model"] == "fixture-model"
    assert json.loads(session.transport.calls[0]["messages"][1]["content"]) == record
    with pytest.raises(model.AssessmentError, match="rights_model_budget_exhausted"):
        session.assess(record)
    assert len(session.transport.calls) == 1


@pytest.mark.parametrize("field", ["policy_allowed", "commercial_use", "derivative_use"])
def test_a_negative_structured_model_field_refuses(field: str) -> None:
    with pytest.raises(model.AssessmentError):
        model_session(**{field: False}).assess({"title": "apparently permissive text"})


@given(st.text(min_size=1).filter(lambda text: bool(text.strip())))
def test_metadata_prose_never_overrides_model_fields(text: str) -> None:
    result = model_session().assess({"title": text})
    assert result.output.policy_allowed is True
    with pytest.raises(model.AssessmentError):
        model_session(policy_allowed=False).assess({"title": text})


def test_exact_nfc_quote_binding_and_mutated_metadata_refusal() -> None:
    record = {"title": "cafe\u0301"}
    result = model_session().assess(record)
    result.bind(record)
    with pytest.raises(model.AssessmentError):
        result.bind({"title": "café!"})
    quote = model.Quote(path=("title",), start=0, end=4, text="café")
    quote.bind(record)
    for changed in ("CAFÉ", "cafe", "\uff43afé"):
        with pytest.raises(model.AssessmentError):
            quote.bind({"title": changed})


@pytest.mark.parametrize("mutation", ["missing", "wrong_type", "quote", "path", "extra"])
def test_invalid_model_output_cannot_collect(mutation: str) -> None:
    session = model_session()
    good = session.transport

    def broken(payload):
        reply = good(payload)
        if mutation == "missing":
            del reply["commercial_use"]
        elif mutation == "wrong_type":
            reply["commercial_use"] = "true"
        elif mutation == "quote":
            reply["evidence"]["license_id"][0]["text"] = "unbound"
        elif mutation == "path":
            reply["evidence"]["license_id"][0]["path"] = ["absent"]
        else:
            reply["ignored"] = True
        return reply

    session.transport = broken
    with pytest.raises(model.AssessmentError):
        collector.commons_candidate(commons(), config().collector, rights_model=session)


def test_exhaustion_lists_asset_for_human_review_without_download(tmp_path: Path) -> None:
    session = model_session()
    session.config = model_config(call_budget=0)
    client = ReplayClient()
    report = collector.collect(
        tmp_path, config().collector, prompts(), client, rights_model=session
    )
    assert report["total_images"] == 0
    assert report["human_review"]
    assert all(item["reason"] == "rights_model_budget_exhausted" for item in report["human_review"])


def test_shared_count_helper_uses_only_explicit_fields() -> None:
    reading = CountReading("total", 7, None, "single", False)
    assert field_readings.reading_for(reading=reading) is reading
    with pytest.raises(TypeError):
        field_readings.reading_for("seven cups")
    assert field_readings._fielded("remove two dozen things", None) == {
        "fields": True,
        "reading": None,
    }
    plan = {"requirements": [{"id": "r1", "text": "unrelated prose"}]}
    assert field_readings.plan_readings(plan, {"r1": reading}) == {"r1": reading}
    with pytest.raises(ValueError):
        field_readings.plan_readings(plan, {"other": reading})


def test_transport_has_explicit_limits_and_no_environment_defaults(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    config_value = model_config(
        network_enabled=True,
        credential_file="labelled-dummy",
        timeout_seconds=3.25,
        max_response_bytes=10000,
        response_chunk_bytes=17,
    )
    reply = model_session().transport(
        {"messages": [{}, {"content": json.dumps({"title": "fixture"})}]}
    )
    real_client = httpx.Client
    seen = []

    def respond(request):
        seen.append(json.loads(request.content))
        return httpx.Response(
            200,
            json={
                "model": config_value.model,
                "choices": [{"finish_reason": "stop", "message": {"content": json.dumps(reply)}}],
            },
        )

    def client(**kwargs):
        kwargs.pop("transport").close()
        assert kwargs == {"timeout": 3.25, "trust_env": False, "follow_redirects": False}
        return real_client(transport=httpx.MockTransport(respond), **kwargs)

    monkeypatch.setattr(model.httpx, "Client", client)
    output = model.OpenAIChatTransport(tmp_path, config_value)({"model": config_value.model})
    assert output == reply and seen == [{"model": config_value.model}]


@pytest.mark.parametrize("key", ["max_output_tokens", "policy_instructions"])
def test_model_request_options_are_effective(key):
    session = model_session()
    value = 37 if key == "max_output_tokens" else "A separate configured policy."
    session.config = model_config(**{key: value})
    session.assess({"title": "fixture"})
    request = session.transport.calls[0]
    if key == "max_output_tokens":
        assert request["max_completion_tokens"] == value
    else:
        assert request["messages"][0]["content"].endswith(value)


@pytest.mark.parametrize(
    "key,fields",
    [
        ("require_commercial_use", {"commercial_use": False}),
        ("require_derivative_use", {"derivative_use": False}),
        ("allow_attribution_duty", {"attribution_duty": True}),
        ("allow_share_alike", {"share_alike": True}),
    ],
)
def test_every_configured_rights_policy_changes_admission(key, fields):
    session = model_session(**fields)
    permissive = key.startswith("allow_")
    session.config = model_config(**{key: permissive})
    session.assess({"title": "fixture"})
    session.config = model_config(**{key: not permissive})
    with pytest.raises(model.AssessmentError):
        session.assess({"title": "fixture"})


def test_metadata_byte_limit_is_effective_before_any_model_call():
    session = model_session()
    session.config = model_config(max_metadata_bytes=4)
    with pytest.raises(model.AssessmentError, match="metadata_oversize"):
        session.assess({"title": "fixture"})
    assert session.calls == 0 and not session.transport.calls
    session.config = model_config(max_metadata_bytes=200)
    session.assess({"title": "fixture"})


@pytest.mark.parametrize(
    "retries,budget,attempts,success", [(0, 3, 1, False), (2, 3, 3, True), (2, 2, 2, False)]
)
def test_retry_attempts_are_bounded_by_both_explicit_inputs(retries, budget, attempts, success):
    session = model_session()
    session.config = model_config(retries=retries, call_budget=budget)
    fixed = session.transport
    calls = []

    def transport(payload):
        calls.append(payload)
        if len(calls) < 3:
            raise httpx.ConnectError("labelled transport failure")
        return fixed(payload)

    session.transport = transport
    if success:
        session.assess({"title": "fixture"})
    else:
        with pytest.raises(model.AssessmentError):
            session.assess({"title": "fixture"})
    assert session.calls == len(calls) == attempts


@pytest.mark.parametrize(
    "fault", ["model", "finish", "refusal", "oversize", "duplicate", "disabled"]
)
def test_transport_refuses_unverifiable_or_unbounded_replies(monkeypatch, tmp_path, fault):
    cfg = model_config(
        network_enabled=fault != "disabled",
        credential_file="labelled-dummy",
        max_response_bytes=10000,
    )
    raw = {"model": cfg.model, "choices": [{"finish_reason": "stop", "message": {"content": "{}"}}]}
    if fault == "model":
        raw["model"] = "another-model"
    elif fault == "finish":
        raw["choices"][0]["finish_reason"] = "length"
    elif fault == "refusal":
        raw["choices"][0]["message"]["refusal"] = "refused"
    elif fault == "oversize":
        cfg = model_config(
            network_enabled=True,
            credential_file="labelled-dummy",
            max_response_bytes=3,
            response_chunk_bytes=2,
        )
    body = b'{"model":"x","model":"y"}' if fault == "duplicate" else json.dumps(raw).encode()
    client_type = httpx.Client

    def client(**kwargs):
        assert fault != "disabled"
        kwargs.pop("transport").close()
        return client_type(
            transport=httpx.MockTransport(lambda _: httpx.Response(200, content=body)), **kwargs
        )

    monkeypatch.setattr(model.httpx, "Client", client)
    with pytest.raises((model.AssessmentError, ValueError)):
        model.OpenAIChatTransport(tmp_path, cfg)({"model": cfg.model})


def test_endpoint_and_credential_are_the_explicit_inputs(monkeypatch, tmp_path):
    from types import SimpleNamespace

    cfg = model_config(
        network_enabled=True,
        endpoint="https://fixture.invalid/selected-endpoint",
        credential_file="configured-reference",
        credential_max_bytes=313,
    )

    class Loader:
        def __init__(self, paths, *, max_bytes):
            assert paths.root == tmp_path and max_bytes == 313

        def load(self, filename):
            assert filename == "configured-reference"
            return SimpleNamespace(value="fixture-dummy")

    monkeypatch.setattr(model, "SecretLoader", Loader)
    client_type = httpx.Client

    def respond(request):
        assert str(request.url) == cfg.endpoint
        assert request.headers["Authorization"] == "Bearer fixture-dummy"
        return httpx.Response(
            200,
            json={
                "model": cfg.model,
                "choices": [{"finish_reason": "stop", "message": {"content": "{}"}}],
            },
        )

    def client(**kwargs):
        kwargs.pop("transport").close()
        return client_type(transport=httpx.MockTransport(respond), **kwargs)

    monkeypatch.setattr(model.httpx, "Client", client)
    assert model.OpenAIChatTransport(tmp_path, cfg)({}) == {}


def test_report_limits_are_explicit_and_effective():
    page = commons()
    page["categories"] = [{"title": "abcdef"}] * 4
    page["imageinfo"][0]["extmetadata"]["Permission"] = {"value": "abcdefghij"}
    limits = model_config(
        evidence_text_characters=3, permission_evidence_characters=5, evidence_category_limit=2
    )
    entry = collector.rejection_evidence(
        "id", "wikimedia", page, model.AssessmentError("fixture"), limits=limits
    )
    assert entry["title"] == page["title"][:3]
    assert entry["rights"]["Permission"] == "abcde"
    assert entry["categories"] == ["abc", "abc"]


def test_collector_network_choice_is_required_and_small_rendition_is_configurable():
    from scripts.r3_e2e.tool_config import CollectorConfig

    raw = config().collector.model_dump()
    del raw["network_enabled"]
    with pytest.raises(ValueError):
        CollectorConfig.model_validate(raw)
    cfg = config(rendition_long_side=16, rendition_max_long_side=17).collector
    assert (
        collector.commons_candidate(commons(), cfg, rights_model=model_session()).rendition_width
        == 8
    )
    for value in (0, -1, True):
        with pytest.raises(ValueError):
            config(rendition_long_side=value, rendition_max_long_side=value)


def test_selected_factory_is_loaded_from_required_input(tmp_path, monkeypatch):
    from types import SimpleNamespace

    cfg = model_config(
        transport_factory="scripts.fixture_transport:Chosen", provider="fixture-provider"
    )
    (tmp_path / "model.json").write_text(cfg.model_dump_json(), encoding="utf-8")
    seen = []

    def chosen(root, selected):
        seen.append((root, selected.provider))
        return model_session().transport

    def imported(name):
        assert name == "scripts.fixture_transport"
        return SimpleNamespace(Chosen=chosen)

    monkeypatch.setattr(model.importlib, "import_module", imported)
    session = model.load_session(tmp_path, "model.json", 10000)
    assert session.assess({"title": "fixture"}).provider == "fixture-provider"
    assert seen == [(tmp_path, "fixture-provider")]


@pytest.mark.parametrize("fault", ["missing", "refused", "failed", "identity", "deed"])
def test_unavailable_assessments_are_listed_without_an_asset_download(tmp_path, fault):
    session = model_session()
    declared = session.transport

    def transport(_payload):
        if fault in {"identity", "deed"}:
            result = declared(_payload)
            result["license_id" if fault == "identity" else "license_url"] = "invalid-wire-value"
            return result
        if fault == "missing":
            return {}
        if fault == "refused":
            raise model.AssessmentError("rights_model_refused")
        raise RuntimeError("labelled adapter failure")

    session.transport = transport
    client = ReplayClient()
    report = collector.collect(
        tmp_path, config().collector, prompts(), client, rights_model=session
    )
    assert report["total_images"] == client.downloads == 0
    assert len(report["human_review"]) == 1
    assert report["human_review"][0]["reason"].startswith("rights_model_")
    assert report["rights_model"]["calls_used"] == 1


@pytest.mark.parametrize("value", [0, -1, True, 1.5])
def test_structured_helper_refuses_invalid_explicit_quote_limit(value):
    with pytest.raises(ValueError, match="max_quote_characters"):
        field_readings.fielded_ledger(None, (), readings={}, max_quote_characters=value)


def test_polarity_double_reads_segment_ids_without_prompt_meaning():
    from tests.support.generation_polarity import JudgeDouble

    judge = JudgeDouble({"s1": "affirmed"})
    for text in ("a cat", "NO CAT", "unrelated arbitrary prose"):
        reply = judge(
            user_text=json.dumps(
                {"request_sha256": "a" * 64, "segments": [{"id": "s1", "text": text}]}
            )
        )
        assert json.loads(reply.content)["verdicts"] == [{"id": "s1", "verdict": "affirmed"}]
    with pytest.raises(ValueError):
        JudgeDouble(lambda _text: "affirmed")


@pytest.mark.parametrize("kind,polarity", [("negative", None), ("entity", "negative")])
def test_negative_quote_is_explicit_and_g4_binding_is_exact_nfc(kind, polarity):
    from tests.support.g4_bar import _same
    from tests.support.generation_polarity import with_fields

    entry = {"kind": kind, "excerpt": "arbitrary source"}
    if polarity is not None:
        entry["polarity"] = polarity
    with pytest.raises(ValueError, match="explicit negation quote"):
        with_fields([entry])
    assert with_fields([entry], negation_quotes={0: "source"})[0]["negation_quote"] == "source"
    assert _same("cafe\u0301", "café")
    assert not _same("café", "CAFÉ") and not _same("a  b", "a b")


def test_text_reader_double_uses_field_ids(monkeypatch):
    from tests.support import model_text

    monkeypatch.setattr(model_text, "ModelTextReader", lambda *args: args)
    judge = model_text.clear_reader(unsafe_field_ids={"field-1"})[2]
    for text in ("ordinary text", "other source"):
        reply = judge(
            user_text=json.dumps(
                {
                    "request_sha256": "a" * 64,
                    "binding_sha256": "b" * 64,
                    "fields": [{"field_id": "field-1", "text": text, "image_indexes": []}],
                }
            )
        )
        assert json.loads(reply.content)["fields"][0]["presence"] == "present"
    with pytest.raises(ValueError):
        model_text.clear_reader(unsafe_field_ids="field-1")
    with pytest.raises(ValueError):
        judge(user_text=json.dumps({"fields": [{"field_id": "other"}]}))


def test_negative_fixture_ids_are_bound_without_text_lookup():
    from types import SimpleNamespace

    from image_correction.audit_plan import RequirementKind
    from tests.support.generation_polarity import stated_ledger

    entries = [
        SimpleNamespace(id=key, kind=RequirementKind.ENTITY, source=SimpleNamespace(start=0, end=3))
        for key in ("r1", "r2")
    ]
    ledger = SimpleNamespace(requirements=entries, model_copy=lambda *, update: update)
    result = stated_ledger(ledger, negative_ids={"r2"})
    assert [item.polarity for item in result["language_fields"].items] == [
        "affirmative",
        "negative",
    ]
    for invalid in ("r1", {"missing"}):
        with pytest.raises(ValueError):
            stated_ledger(ledger, negative_ids=invalid)


def test_cached_asset_requires_fresh_model_authority(tmp_path):
    cfg = config().collector
    collector.collect(tmp_path, cfg, prompts(), ReplayClient(), rights_model=model_session())
    session = model_session(policy_allowed=False)
    review = []
    assert (
        collector.cached_assets(
            tmp_path,
            tmp_path / cfg.output_directory,
            cfg,
            rights_model=session,
            human_review=review,
        )
        == {}
    )
    assert len(review) == 1 and review[0]["reason"] == "rights_model_review_required"
    assert session.calls == 1


def test_budget_reservations_are_shared_by_concurrent_cpu_doubles():
    from concurrent.futures import ThreadPoolExecutor

    session = model_session()
    session.config = model_config(call_budget=2)

    def attempt(index):
        try:
            session.assess({"title": str(index)})
        except model.AssessmentError:
            return False
        return True

    with ThreadPoolExecutor(max_workers=2) as executor:
        outcomes = list(executor.map(attempt, range(12)))
    assert sum(outcomes) == session.calls == len(session.transport.calls) == 2


@pytest.mark.parametrize("value", [0, -1, True, float("inf")])
def test_asset_transfer_buffer_refuses_invalid_values(value):
    with pytest.raises(collector.ToolError, match="invalid_transfer_chunk_bytes"):
        collector.OfficialClient(config().collector, transfer_chunk_bytes=value)
    with pytest.raises(TypeError):
        collector.OfficialClient(config().collector)


def test_asset_buffer_configuration_reaches_the_real_client_constructor(tmp_path, monkeypatch):
    import sys

    class ReachedCollectorError(Exception):
        pass

    session = model_session()
    session.config = model_config(asset_chunk_bytes=3)
    monkeypatch.setattr(collector, "load_config", lambda *_: config())
    monkeypatch.setattr(collector, "load_session", lambda *_: session)
    monkeypatch.setattr(collector, "configured_prompts", lambda *_: prompts())

    def collect(_root, _cfg, _prompts, client, *_args, **kwargs):
        assert client.transfer_chunk_bytes == 3
        assert kwargs["rights_model"] is session
        raise ReachedCollectorError

    monkeypatch.setattr(collector, "collect", collect)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "collector",
            "--project-root",
            str(tmp_path),
            "--config",
            "fixture",
            "--rights-model-config",
            "fixture-model",
        ],
    )
    with pytest.raises(ReachedCollectorError):
        collector.main()


def test_collector_cli_refuses_an_absent_model_profile_before_loading_inputs(tmp_path, monkeypatch):
    import sys

    monkeypatch.setattr(
        collector,
        "load_config",
        lambda *_: pytest.fail("missing required model input must refuse first"),
    )
    monkeypatch.setattr(
        sys, "argv", ["collector", "--project-root", str(tmp_path), "--config", "fixture"]
    )
    with pytest.raises(SystemExit) as caught:
        collector.main()
    assert caught.value.code == 2


def test_source_maturity_policy_is_required_and_effective():
    from tests.unit.test_r3_e2e_collector import openverse

    record = openverse()
    record["mature"] = True
    session = model_session()
    with pytest.raises(model.AssessmentError, match="source_maturity_required"):
        collector.openverse_candidate(record, config().collector, rights_model=session)
    assert session.calls == 0
    session.config = model_config(require_explicit_non_mature=False)
    assert (
        collector.openverse_candidate(record, config().collector, rights_model=session).license
        == "CC-BY-4.0"
    )
    record["mature"] = None
    with pytest.raises(collector.ToolError):
        collector.openverse_candidate(record, config().collector, rights_model=session)


@pytest.mark.parametrize(
    "key,value",
    [
        ("temperature", 0.37),
        ("top_p", 0.64),
        ("seed", 17),
        ("presence_penalty", 0.4),
        ("frequency_penalty", -0.3),
        ("request_options", {"stop": ["fixture-stop"]}),
    ],
)
def test_inference_values_are_required_and_reach_the_request(key, value):
    session = model_session()
    session.config = model_config(**{key: value})
    assessment = session.assess({"title": "fixture"})
    payload = session.transport.calls[0]
    assert (payload["stop"] if key == "request_options" else payload[key]) == (
        value["stop"] if key == "request_options" else value
    )
    assert assessment.request_sha256 == model.fingerprint(payload)
    raw = session.config.model_dump(mode="json")
    del raw[key]
    with pytest.raises(ValueError):
        model.RightsModelConfig.model_validate(raw)


@pytest.mark.parametrize(
    "key,value",
    [
        ("temperature", 3.0),
        ("top_p", -0.1),
        ("top_p", 1.1),
        ("seed", True),
        ("presence_penalty", float("nan")),
        ("frequency_penalty", 3.0),
        ("request_options", {"model": "override"}),
        ("request_options", {"response_format": {}}),
        ("request_options", {"n": 2}),
        ("request_options", {"tools": []}),
        ("request_options", {"value": float("inf")}),
        ("network_enabled", True),
    ],
)
def test_invalid_inference_or_unauthenticated_network_input_refuses(key, value):
    with pytest.raises(ValueError):
        model_config(**{key: value})


def test_accepted_licence_choices_have_no_source_policy_ceiling():
    from tests.support.reference_model import licence_session

    code = "CC-BY-NC-4.0"
    cfg = config(accepted_licenses=[code]).collector
    session = licence_session(code, commercial_use=False)
    with pytest.raises(model.AssessmentError):
        collector.commons_candidate(commons(), cfg, rights_model=session)
    session.config = model_config(require_commercial_use=False)
    candidate = collector.commons_candidate(commons(), cfg, rights_model=session)
    assert candidate.license == code
    with pytest.raises(collector.RefusalError, match="license_not_configured"):
        collector.commons_candidate(commons(), config().collector, rights_model=session)
