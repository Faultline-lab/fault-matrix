"""The web app's generated API types must match the committed OpenAPI contract.

Skips when there is no web app checked out, no installed node_modules, or no
Node.js on the machine.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
WEB_DIR = REPO_ROOT / "web"
NPM = "npm.cmd" if os.name == "nt" else "npm"
NODE = "node.exe" if os.name == "nt" else "node"


def _from_env_dir(name: str) -> str | None:
    directory = os.environ.get("FM_NODE_DIR")
    if not directory:
        return None
    candidate = Path(directory) / name
    return str(candidate) if candidate.is_file() else None


def test_web_api_types_match_the_contract():
    if not (WEB_DIR / "package.json").is_file():
        pytest.skip("web/package.json does not exist")
    if not (WEB_DIR / "node_modules").is_dir():
        pytest.skip("web/node_modules does not exist; install the web dependencies first")
    node = _from_env_dir(NODE) or shutil.which("node")
    if node is None:
        pytest.skip("node is not on PATH and FM_NODE_DIR does not name it")
    npm = _from_env_dir(NPM) or shutil.which(NPM)
    if npm is None:
        pytest.skip(f"{NPM} not found next to node or on PATH")

    result = subprocess.run(
        [npm, "run", "check:api"],
        cwd=WEB_DIR,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert result.returncode == 0, result.stdout + result.stderr
