"""The standalone correction client profile follows the shared origin parser."""

from pathlib import Path

import httpx
import pytest
import yaml

from image_correction.correction_http_client import CorrectionHttpClientSettings


def test_remote_origin_width_follows_the_client_parser() -> None:
    root = Path(__file__).resolve().parents[2]
    profile = root / "configs/evaluation/r3-edit-8gb-correction-client.example.yaml"
    values = yaml.safe_load(profile.read_text(encoding="utf-8"))
    # Exercise URL parsing only. This synthetic host has no DNS resolution in the test.
    url = f"https://{'a' * 2_049}.example.test:9443"
    remote = {
        **values,
        "url": url,
        "allow_remote_endpoint": True,
        "api_key_file": ".secrets/other.key",
    }
    settings = CorrectionHttpClientSettings.model_validate(remote)
    assert settings.url == url
    assert httpx.URL(settings.url).port == 9443

    with pytest.raises(ValueError, match="explicit approval"):
        CorrectionHttpClientSettings.model_validate({**remote, "allow_remote_endpoint": False})
    with pytest.raises(ValueError, match="without path or query"):
        CorrectionHttpClientSettings.model_validate({**remote, "url": f"{url}/alternate"})
    with pytest.raises(ValueError, match="must declare every setting explicitly"):
        CorrectionHttpClientSettings.model_validate(
            {key: value for key, value in remote.items() if key != "url"}
        )
