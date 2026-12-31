import os
from pathlib import Path
import image_correction

def assert_origin():
    expected = Path(os.environ["R3_EXPECTED_SRC"]).resolve() / "image_correction"
    assert Path(image_correction.__file__).resolve().parent == expected

def pytest_sessionstart(session):
    assert_origin()

def pytest_sessionfinish(session, exitstatus):
    assert_origin()
