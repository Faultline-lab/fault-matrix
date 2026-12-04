"""Tests for scripts/check_licences.py: metadata-only licence policy check."""

from __future__ import annotations

import contextlib
import importlib.util
import io
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPT = REPO_ROOT / "scripts" / "check_licences.py"


def _load_script():
    spec = importlib.util.spec_from_file_location("check_licences", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


CHECK = _load_script()


def _dist(root: Path, name: str, version: str, headers: list[str]) -> None:
    """Write a fake <name>-<version>.dist-info/METADATA under root."""
    info = root / f"{name}-{version}.dist-info"
    info.mkdir(parents=True)
    lines = ["Metadata-Version: 2.1", f"Name: {name}", f"Version: {version}", *headers]
    (info / "METADATA").write_text("\n".join(lines) + "\n", encoding="utf-8")


def _run(root: Path) -> subprocess.CompletedProcess:
    """One script invocation on ``root``: same argv, exit code and stdout as a subprocess.

    The script's main() is a pure function of the path it is given, so the cases call it
    in-process instead of paying ~0.15 s of interpreter start each.
    """
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = CHECK.main(["--path", str(root)])
    return subprocess.CompletedProcess([], code, out.getvalue(), err.getvalue())


def test_mit_passes(tmp_path: Path):
    _dist(tmp_path, "okpkg", "1.0", ["License: MIT"])
    _dist(tmp_path, "pip", "26.0", ["License: MIT"])
    res = _run(tmp_path)
    assert res.returncode == 0, res.stdout + res.stderr
    assert "okpkg 1.0 MIT" in res.stdout
    assert "pip 26.0 MIT" not in res.stdout
    assert "tools not checked (not shipped): pip" in res.stdout
    assert "NEEDS A HUMAN CHECK" not in res.stdout


def test_gpl_fails(tmp_path: Path):
    _dist(tmp_path, "copyleft", "2.0", ["License: GPL-3.0"])
    res = _run(tmp_path)
    assert res.returncode == 1, res.stdout + res.stderr
    assert "copyleft 2.0 GPL-3.0" in res.stdout
    assert "NEEDS A HUMAN CHECK" in res.stdout


def test_unknown_licence_fails(tmp_path: Path):
    _dist(tmp_path, "nolicence", "0.1", ["Summary: no licence anywhere"])
    res = _run(tmp_path)
    assert res.returncode == 1, res.stdout + res.stderr
    assert "nolicence 0.1 UNKNOWN" in res.stdout
    assert "NEEDS A HUMAN CHECK" in res.stdout


def test_gpl_text_below_first_line_passes(tmp_path: Path):
    # scipy's Metadata: BSD first line, bundled GPL text in the body below it.
    _dist(
        tmp_path,
        "bsdpkg",
        "3.0",
        [
            "License: Copyright (c) 2024 Someone",
            "Classifier: License :: OSI Approved :: BSD License",
            "",
            "Name: GCC runtime library",
            "License: GPL-3.0-or-later WITH GCC-exception-3.1",
        ],
    )
    res = _run(tmp_path)
    assert res.returncode == 0, res.stdout + res.stderr
    assert "bsdpkg 3.0 BSD License" in res.stdout
    assert "NEEDS A HUMAN CHECK" not in res.stdout


@pytest.mark.parametrize(
    "licence,should_flag",
    [
        ("GPLv2", True),
        ("GPLv3", True),
        ("GPL-2.0-only", True),
        ("GPL-3.0-or-later", True),
        ("LGPLv2.1", True),
        ("LGPL-3.0", True),
        ("AGPLv3", True),
        ("AGPL-3.0", True),
        ("GNU General Public License", True),
        ("GNU Lesser General Public License", True),
        ("GNU Affero General Public License", True),
        ("ELv2", True),
        ("Elastic License", True),
        ("MIT", False),
        ("BSD-3-Clause", False),
        ("Apache-2.0", False),
        ("PSF-2.0", False),
        ("MPL-2.0", False),
        ("ISC", False),
        ("BSD License", False),
    ],
)
def test_licence_flagging(tmp_path: Path, licence: str, should_flag: bool):
    # 1. via License-Expression
    d_expr = tmp_path / "expr"
    _dist(d_expr, "pkg-expr", "1.0", [f"License-Expression: {licence}"])
    res_expr = _run(d_expr)
    if should_flag:
        assert res_expr.returncode == 1, res_expr.stdout + res_expr.stderr
        assert "NEEDS A HUMAN CHECK" in res_expr.stdout
    else:
        assert res_expr.returncode == 0, res_expr.stdout + res_expr.stderr
        assert "NEEDS A HUMAN CHECK" not in res_expr.stdout

    # 2. via the first License line
    d_line = tmp_path / "line"
    _dist(d_line, "pkg-line", "1.0", [f"License: {licence}"])
    res_line = _run(d_line)
    if should_flag:
        assert res_line.returncode == 1, res_line.stdout + res_line.stderr
        assert "NEEDS A HUMAN CHECK" in res_line.stdout
    else:
        assert res_line.returncode == 0, res_line.stdout + res_line.stderr
        assert "NEEDS A HUMAN CHECK" not in res_line.stdout

    # 3. via a classifier
    d_clf = tmp_path / "clf"
    clf = (
        "License :: OSI Approved :: GNU General Public License v3 (GPLv3)"
        if licence == "GNU General Public License"
        else f"License :: OSI Approved :: {licence}"
    )
    _dist(d_clf, "pkg-clf", "1.0", [f"Classifier: {clf}"])
    res_clf = _run(d_clf)
    if should_flag:
        assert res_clf.returncode == 1, res_clf.stdout + res_clf.stderr
        assert "NEEDS A HUMAN CHECK" in res_clf.stdout
    else:
        assert res_clf.returncode == 0, res_clf.stdout + res_clf.stderr
        assert "NEEDS A HUMAN CHECK" not in res_clf.stdout


@pytest.mark.parametrize("lic", ["GPL", "LGPL", "AGPL"])
def test_unversioned_copyleft_first_line_recognized(tmp_path: Path, lic: str):
    _dist(tmp_path, "copyleft", "1.0", [f"License: {lic}"])
    res = _run(tmp_path)
    assert res.returncode == 1, res.stdout + res.stderr
    assert f"copyleft 1.0 {lic}" in res.stdout
    assert "NEEDS A HUMAN CHECK" in res.stdout


WEB_DEPENDENCIES = (
    "fastapi",
    "uvicorn",
    "starlette",
    "anyio",
    "annotated-doc",
    "annotated-types",
    "click",
    "h11",
    "idna",
    "opentelemetry-api",
    "pydantic",
    "pydantic_core",
    "typing_extensions",
    "typing-inspection",
)


def _normalized(name: str) -> str:
    return name.lower().replace("_", "-")


def _notices_rows() -> dict[str, tuple[str, str]]:
    rows: dict[str, tuple[str, str]] = {}
    for line in (REPO_ROOT / "THIRD_PARTY_NOTICES.md").read_text(encoding="utf-8").splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) == 4 and cells[1] and cells[2]:
            rows[_normalized(cells[0])] = (cells[1], cells[2])
    return rows


def test_web_dependencies_listed():
    # check_licences.py scans the environment, so it must name every one of them and pass.
    res = subprocess.run([sys.executable, str(SCRIPT)], capture_output=True, text=True)
    assert res.returncode == 0, res.stdout + res.stderr
    printed = {
        _normalized(ln.split(" ", 1)[0]) for ln in res.stdout.splitlines() if ln.count(" ") >= 2
    }
    rows = _notices_rows()
    for name in WEB_DEPENDENCIES:
        assert _normalized(name) in printed, f"{name} missing from check_licences output"
        assert _normalized(name) in rows, f"{name} missing from THIRD_PARTY_NOTICES.md"
        version, licence = rows[_normalized(name)]
        assert version, f"{name} has no version in THIRD_PARTY_NOTICES.md"
        assert licence and licence != "UNKNOWN", f"{name} has no licence in THIRD_PARTY_NOTICES.md"


def test_own_project_normalized(tmp_path: Path):
    _dist(tmp_path, "fault_matrix", "0.3.0", ["License: UNKNOWN"])
    _dist(tmp_path, "fault-matrix", "0.3.0", ["License: UNKNOWN"])
    res = _run(tmp_path)
    assert res.returncode == 0, res.stdout + res.stderr
    assert "own project not checked (see LICENSE): fault-matrix, fault_matrix" in res.stdout
    assert "NEEDS A HUMAN CHECK" not in res.stdout
