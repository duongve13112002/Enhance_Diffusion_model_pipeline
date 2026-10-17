"""Copied-source probes for the B3 credential authority checks."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from test_loopback_test_security import KEY, OTHER_KEY, _profile, _root, _write_key
from wp12_tls_material import self_signed_pair

from image_correction.endpoint_settings import set_section_url

SOURCE = Path(__file__).resolve().parents[2] / "src" / "image_correction"
MODE_PROBE = """
import json, sys
from pathlib import Path
import image_correction.config as config
assert Path(config.__file__).resolve().is_relative_to(Path(sys.argv[3]).resolve())
raw = json.loads(sys.argv[1])
try:
    config.RuntimeSettings.model_validate(raw)
except ValueError:
    sys.exit(0)
sys.exit(1)
"""
ROOT_PROBE = """
import json, sys
from pathlib import Path
import image_correction.config as config
assert Path(config.__file__).resolve().is_relative_to(Path(sys.argv[3]).resolve())
raw = json.loads(sys.argv[1])
resolved = config.resolve_runtime_settings(config.RuntimeSettings.model_validate(raw), sys.argv[2])
assert resolved.service_credential_root == Path(sys.argv[2]) / '.tmp' / 'b3-one'
"""
LOAD_PROBE = (
    """
import json, sys
from pathlib import Path
import image_correction.config as config
import image_correction.service_boundary as boundary
source = Path(sys.argv[3]).resolve()
assert Path(config.__file__).resolve().is_relative_to(source)
assert Path(boundary.__file__).resolve().is_relative_to(source)
resolved = config.resolve_runtime_settings(
    config.RuntimeSettings.model_validate(json.loads(sys.argv[1])), sys.argv[2]
)
service = resolved.settings.vision.service
security = boundary.load_inbound_security(
    resolved.project_paths, inbound_api_key_file=service.inbound_api_key_file,
    tls=service.tls, credential_context=resolved,
)
assert security.api_key.value == '"""
    + KEY
    + """'
assert security.certificate_file.is_relative_to(resolved.service_credential_root)
"""
)


def _copy_source(tmp_path: Path) -> Path:
    destination = tmp_path / "copied-source" / "src" / "image_correction"
    shutil.copytree(SOURCE, destination, ignore=shutil.ignore_patterns("__pycache__"))
    return destination.parent


def _probe(copy_src: Path, script: str, raw: dict, root: Path) -> int:
    environment = os.environ.copy()
    environment.update(
        PYTHONPATH=str(copy_src),
        PYTHONNOUSERSITE="1",
        PYTHONDONTWRITEBYTECODE="1",
        TMP=str(root / ".tmp"),
        TEMP=str(root / ".tmp"),
        TMPDIR=str(root / ".tmp"),
    )
    completed = subprocess.run(
        [sys.executable, "-c", script, json.dumps(raw), str(root), str(copy_src)],
        cwd=root,
        env=environment,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    return completed.returncode


@pytest.mark.parametrize(
    ("name", "source_file", "old", "new", "probe", "kind"),
    [
        (
            "mode",
            "config.py",
            "if self.loopback_test_security is None:",
            "if True:",
            MODE_PROBE,
            "remote_bind",
        ),
        (
            "loopback",
            "config.py",
            'parsed.hostname not in LOOPBACK_BIND_HOSTS or parsed.scheme != "https"',
            'False or parsed.scheme != "https"',
            MODE_PROBE,
            "remote_url",
        ),
        (
            "root",
            "config.py",
            "return resolved_root\n",
            'return paths.root / ".secrets"\n',
            ROOT_PROBE,
            "valid",
        ),
        (
            "propagation",
            "service_boundary.py",
            "else project_service_secret_loader(credential_context)",
            "else SecretLoader(project_paths)",
            LOAD_PROBE,
            "valid",
        ),
    ],
)
def test_copied_source_mutation_is_killed(
    tmp_path: Path, name: str, source_file: str, old: str, new: str, probe: str, kind: str
) -> None:
    scoped = _root(tmp_path, "b3-one")
    _write_key(scoped, KEY)
    self_signed_pair(scoped, "tls")
    canonical = tmp_path / ".secrets"
    canonical.mkdir()
    _write_key(tmp_path, OTHER_KEY)
    raw = _profile("vlm")
    if kind == "remote_bind":
        raw["vision"]["service"]["bind_host"] = "0.0.0.0"
        raw["vision"]["service"]["allow_remote_bind"] = True
    if kind == "remote_url":
        raw = _profile("correction")
        set_section_url(raw["vision"], "https://remote.example:8443/v1")
    copy_src = _copy_source(tmp_path)
    assert _probe(copy_src, probe, raw, tmp_path) == 0, name
    path = copy_src / "image_correction" / source_file
    text = path.read_text(encoding="utf-8")
    assert text.count(old) == 1, name
    path.write_text(text.replace(old, new), encoding="utf-8")
    assert _probe(copy_src, probe, raw, tmp_path) != 0, name
