"""Bind a sealed curator snapshot to a cache-only plan and its approved execution."""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from hashlib import sha256
from pathlib import Path
from typing import Any

from image_correction.claude_call_ledger import ClaudeLedgerError, StoreTransferWindowError
from image_correction.claude_capabilities import ClaudeSetupError
from image_correction.config import load_service_settings
from image_correction.image_vector_cache import ImageVectorCache, resolve_cache_directory
from image_correction.knowledge_curator_import import (
    CuratorImportError,
    CuratorImportProfile,
    PlannedImport,
)
from image_correction.knowledge_runtime import KnowledgeRuntimeSettings
from image_correction.knowledge_store_description import (
    MAX_UTF8_CHARACTER,
    DescriptionSchedule,
    apply_descriptions,
    digest,
    plan_description_calls,
    require_description_reply_capacity,
)
from image_correction.knowledge_store_description_lanes import (
    OpenAIDescriptionSender,
    description_transport_reply_limit,
    maximum_description_usd,
    open_description_sender,
)
from image_correction.knowledge_store_description_run import (
    description_evidence,
    inspect_descriptions,
    run_descriptions,
)
from image_correction.local_filesystem import LocalFilesystemError
from image_correction.openai_vlm_ledger import LedgerError
from image_correction.qwen_client import QwenClientError
from image_correction.requirement_planner import PlannerProviderError
from image_correction.rights_classes import RightsClassUse
from image_correction.secrets import SecretLoadError
from image_correction.vlm_backends import bound_backend
from image_correction.vlm_provider_ids import DESCRIBE_ROLE, PROVIDER_LOCAL, PROVIDER_OPENAI
from image_correction.vlm_providers import ProviderSetupError


def describe_folder_snapshot(
    root: Path,
    profile: CuratorImportProfile,
    runtime: KnowledgeRuntimeSettings,
    planned: PlannedImport,
    files: Sequence[dict[str, Any]],
    *,
    source: str,
    rights_class: str,
    store_binding: str,
    profile_bindings: Mapping[str, str],
    read_config: Callable[[Path, str], bytes],
    verify_input: Callable[[], None],
    plan_only: bool,
    approved_sha256: str | None,
    check_manifest: Callable[[PlannedImport, str], int],
) -> tuple[PlannedImport, dict[str, Any]]:
    rule = profile.infor_import
    assert rule is not None and rule.declared_names is not None
    declared = rule.declared_names
    settings = declared.description
    assert settings is not None
    if set(profile_bindings) != {"config", "profile"}:
        raise CuratorImportError("description schedule requires both sealed curator profiles")
    vector_settings, selection = runtime.image_vectors, runtime.reference_selection
    if vector_settings is None or selection is None:
        topics = Counter(draft["folder"] for draft in planned.origin.get("drafts", ()))
        picture_count = sum(
            topics[picture["path"].split("/", 1)[0]] > 1
            for picture in planned.origin.get("pictures", ())
        )
        raise CuratorImportError(
            "description plan requires knowledge.image_vectors and knowledge.reference_selection "
            f"for {picture_count} pictures in {sum(count > 1 for count in topics.values())} folders"
        )
    managed, external = runtime.managed_embedding, runtime.external_embedding
    if managed is not None:
        dimensions = managed.dimensions
    elif external is not None and external.config.dimensions is not None:
        dimensions = external.config.dimensions
    else:
        raise CuratorImportError("description plan requires a configured embedding identity")
    cache = ImageVectorCache(
        resolve_cache_directory(root, vector_settings.cache_directory),
        project_root=root,
        binding_sha256=settings.vector_binding_sha256,
        dimensions=dimensions,
    )
    encoded = read_config(root, settings.vlm_profile)
    resolved = load_service_settings(settings.vlm_profile, root, "vlm", encoded=encoded)
    backend = bound_backend(resolved.settings, DESCRIBE_ROLE)
    if backend is None:
        raise CuratorImportError("description plan requires vlm_role_backends.store_description")
    if settings.max_images_per_call > backend.capabilities.max_images:
        raise CuratorImportError(
            f"max_images_per_call={settings.max_images_per_call} exceeds the selected VLM's "
            f"{backend.capabilities.max_images}-image capacity"
        )
    paid = backend.provider != PROVIDER_LOCAL
    uses = runtime.retrieval.rights_class_uses.get(rights_class, frozenset())
    if paid:
        if (
            not resolved.settings.policy.allow_cloud
            or profile.cloud_use != "granted"
            or RightsClassUse.CLOUD_VLM not in uses
        ):
            raise CuratorImportError(
                "cloud description requires dataset and runtime transfer rights"
            )
    elif RightsClassUse.LOCAL_VLM not in uses:
        raise CuratorImportError("local description requires the dataset local VLM right")
    local_config_sha256 = sha256(encoded).hexdigest()
    schedule = plan_description_calls(
        planned,
        settings,
        selection,
        cache.read,
        source_sha256=digest((source, store_binding, rights_class, files)),
        config_sha256=digest((profile_bindings, local_config_sha256)),
        provider=backend.provider,
        model=backend.model_id,
        paid=paid,
        max_description_characters=rule.max_description_characters,
    )

    def verify() -> None:
        verify_input()
        if sha256(read_config(root, settings.vlm_profile)).hexdigest() != local_config_sha256:
            raise CuratorImportError("description VLM profile changed after plan")

    try:
        outstanding, held = inspect_descriptions(root, settings, schedule)
        if outstanding.calls:
            transport_bound = description_transport_reply_limit(resolved, backend)
            if settings.max_reply_bytes < transport_bound:
                raise CuratorImportError(
                    f"max_reply_bytes={settings.max_reply_bytes} cannot hold the configured "
                    f"{transport_bound}-byte VLM response envelope"
                )
            require_description_reply_capacity(
                outstanding.calls, transport_bound, key="VLM max_response_bytes"
            )
        report = outstanding.report()
        report["full_schedule_sha256"] = schedule.sha256
        report["held_calls"] = held
        report["budget"]["maximum_usd"] = maximum_description_usd(
            resolved, backend, len(outstanding.calls)
        )
        if backend.provider == PROVIDER_OPENAI:
            report["job_grants"] = OpenAIDescriptionSender.grant_rows(
                outstanding.calls, {source.sha256: source for source in planned.sources.values()}
            )
        if outstanding.calls or plan_only or approved_sha256 is not None:
            upper = _largest_description_snapshot(
                planned, schedule, max_characters=rule.max_description_characters
            )
            report["manifest_bytes_upper_bound"] = check_manifest(upper, schedule.sha256)
        if plan_only:
            verify()
            return planned, report
        replies, evidence = run_descriptions(
            root,
            settings,
            schedule,
            approved_sha256,
            planned.sources,
            verify_input=verify,
            open_sender=(
                None
                if approved_sha256 is None
                else lambda: open_description_sender(resolved, backend, settings)
            ),
        )
    except PlannerProviderError as error:
        raise CuratorImportError(f"description provider refused ({error.outcome.value})") from None
    except (QwenClientError, StoreTransferWindowError) as error:
        raise CuratorImportError(f"description provider refused ({error.code})") from None
    except SecretLoadError as error:
        raise CuratorImportError(str(error)) from None
    except LocalFilesystemError as error:
        raise CuratorImportError(str(error)) from None
    except (ClaudeLedgerError, ClaudeSetupError, LedgerError, ProviderSetupError) as error:
        raise CuratorImportError(f"description provider refused ({type(error).__name__})") from None
    result = apply_descriptions(
        planned,
        replies,
        evidence,
        single_name_folder_first=declared.description_order == "single_name_folder_first",
        max_characters=rule.max_description_characters,
    )
    return result, report


def _largest_description_snapshot(
    planned: PlannedImport,
    schedule: DescriptionSchedule,
    *,
    max_characters: int,
) -> PlannedImport:
    replies = {
        (call.folder, item.concept_id): MAX_UTF8_CHARACTER * item.max_characters
        for call in schedule.calls
        for item in call.items
    }
    evidence = [
        description_evidence(
            schedule,
            call,
            wire_request_sha256=call.sha256,
            reply_sha256=call.sha256,
            skipped_claim=None,
        )
        for call in schedule.calls
    ]
    return apply_descriptions(
        planned,
        replies,
        evidence,
        single_name_folder_first=False,
        max_characters=max_characters,
        upper_bound=True,
    )
