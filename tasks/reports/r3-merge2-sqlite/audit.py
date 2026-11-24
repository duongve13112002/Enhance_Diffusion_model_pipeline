"""Row-by-row profile deltas against both parents; no production mutation."""

from pathlib import Path
import json
import yaml
from evidence import ROOT, REPORT, SCRATCH, flatten, dump

members = json.loads((REPORT / "candidate-files.json").read_text(encoding="utf-8"))
rows = []
for relative in sorted(members):
    if not relative.endswith(".yaml"):
        continue
    final = yaml.safe_load((SCRATCH / "candidate" / relative).read_text(encoding="utf-8"))
    if not isinstance(final, dict):
        continue
    current = flatten(final)
    parents = {}
    for label in ("parent", "incoming"):
        path = SCRATCH / label / relative
        parents[label] = flatten(yaml.safe_load(path.read_text(encoding="utf-8"))) if path.is_file() else {}
    for key, value in current.items():
        old = {label: leaves.get(key, "<absent>") for label, leaves in parents.items()}
        if all(item == value for item in old.values()):
            continue
        classification = "configurable"
        if key.endswith(("sqlite_driver", "sqlite_minimum_version", "sqlite_accepted_risk")):
            owner = "SQLite-P2"
            validation = "SqliteSettings and SqlitePolicy: required driver enum, canonical triplet, null/ASCII bounded risk; selected runtime before connection"
            tests = "test_sqlite_driver: configuration_rejects_ambiguous_policy/configuration_requires_each_value/profile_policy_and_override; owner native tests"
        elif key.startswith("claude.") or key == "verification.independence_scope":
            owner = "retained Claude"
            validation = "accepted ClaudeSettings / VerificationSettings and runtime boundary; no new value"
            tests = "test_claude_config; test_claude_fix_round common-section and example tables; test_config"
        elif key.startswith("generation.") or ".images_generations." in key:
            owner = "retained GEN-QI21"
            validation = "accepted GenerationSettings / GenerationClientSettings / listener and runtime binding; no new value"
            tests = "test_image_generation; test_image_generation_fix_round; test_image_generation_followup"
        else:
            owner = "retained SAM/complete Claude example"
            validation = "accepted RuntimeSettings nested schema; explicit SAM/retrieval defaults equal validated predecessor behavior"
            tests = "test_config; test_noncomposable_profiles; Claude example/common-section tests"
        if key in {"schema_version", "paths.project_root", "claude.sdk_max_retries", "claude.max_attempts_per_call"}:
            classification = "protocol-bound"
        elif key == "claude.capability_snapshot_sha256":
            classification = "artifact-bound"
        rows.append({"profile": relative, "key": key, "value": value, "parents": old,
                     "owner": owner, "validation": validation, "tests": tests, "class": classification})
dump(REPORT / "configuration-audit.json", rows)
lines = ["# SQLite-P2 combined profile audit", "", "Both-parent values are in configuration-audit.json. Retained accepted settings use their owning task's bounds and overrides.", "", "| Profile | Key | Owner | Validation | Override/refusal tests | Class |", "|---|---|---|---|---|---|"]
for row in rows:
    lines.append("| " + " | ".join(str(row[key]) for key in ("profile", "key", "owner", "validation", "tests", "class")) + " |")
(REPORT / "configuration-audit.md").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
print("Audit rows:", len(rows), "new SQLite policy leaves:", sum(row["owner"] == "SQLite-P2" for row in rows))
