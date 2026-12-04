"""Session-wide results fixtures for the chart and fixture tests.

``scripts/make_results_fixture.py`` is deterministic (``FIXED_CREATED_UTC``, same seed
writes the same bytes), so a test that only reads a stored document can share one build
instead of paying for its own.
"""

from __future__ import annotations

import importlib.util
import os
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPT = REPO_ROOT / "scripts" / "make_results_fixture.py"

# Stub agents run as child processes in tmp_path, where a relative PYTHONPATH ("src") no
# longer resolves and the venv's installed fault_matrix is an old copy: pin this checkout.
_SRC = str(REPO_ROOT / "src")
_existing = os.environ.get("PYTHONPATH")
os.environ["PYTHONPATH"] = _SRC if not _existing else f"{_SRC}{os.pathsep}{_existing}"


def _load_script():
    spec = importlib.util.spec_from_file_location("make_results_fixture_shared", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


FIXTURE = _load_script()


@pytest.fixture(scope="session")
def _build_results(tmp_path_factory):
    """Build one ``make_results_fixture`` document per (grid, variant, seed), once."""

    def build(grid: str, variant: str = "plain", seed: int = 1) -> Path:
        out = tmp_path_factory.mktemp(f"built-{grid}") / f"{variant}.json"
        assert FIXTURE.main(
            ["--grid", grid, "--variant", variant, "--out", str(out), "--seed", str(seed)]
        ) == 0
        assert out.is_file(), f"{variant} on {grid} wrote no file"
        return out

    return build


@pytest.fixture(scope="session")
def plain_g16(_build_results) -> Path:
    """The default ``plain`` fixture on the g16 grid, seed 1."""
    return _build_results("g16")


@pytest.fixture(scope="session")
def plain_toy(_build_results) -> Path:
    """The default ``plain`` fixture on the toy grid, seed 1."""
    return _build_results("toy")
