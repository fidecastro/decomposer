import sys
from pathlib import Path

# Tests import the fakes by module name; make the tests directory importable.
sys.path.insert(0, str(Path(__file__).resolve().parent))

import pytest


@pytest.fixture(autouse=True)
def _never_the_real_controller(monkeypatch):
    # Call mode runs through opal-controller wherever it is installed. A test
    # that reaches the daemon's real environment must not boot the camera on
    # the developer's desk; tests of the hybrid path pass their own.
    monkeypatch.setenv("DECOMPOSER_HYBRID", "0")
