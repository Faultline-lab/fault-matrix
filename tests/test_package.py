import json
import tomllib
from pathlib import Path

import fault_matrix

REPO_ROOT = Path(__file__).resolve().parent.parent


def test_package_data_ships_every_file_under_web_dist():
    """A built SPA keeps its chunks in web/dist/assets/, so the glob must recurse."""
    config = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    patterns = config["tool"]["setuptools"]["package-data"]["fault_matrix"]
    assert "web/dist/*" in patterns
    assert "web/dist/**/*" in patterns


def test_package_import_and_version():
    assert fault_matrix.__version__ == "0.1.0"


def test_license_is_apache_2_0():
    text = (REPO_ROOT / "LICENSE").read_text(encoding="utf-8")
    assert "Apache License" in text
    assert "Version 2.0, January 2004" in text
    assert "END OF TERMS AND CONDITIONS" in text
    assert "APPENDIX: How to apply the Apache License to your work." in text


def test_notice_names_the_copyright_holder():
    text = (REPO_ROOT / "NOTICE").read_text(encoding="utf-8")
    assert "Fault-Matrix" in text
    assert "Copyright 2026 Faultline Labs (Samir Sawarkar)" in text
    assert "THIRD_PARTY_NOTICES.md" in text


def test_package_metadata_declares_apache_2_0():
    pyproject = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert pyproject["project"]["license"] == "Apache-2.0"
    assert "NOTICE" in pyproject["project"]["license-files"]
    package_json = json.loads((REPO_ROOT / "web" / "package.json").read_text(encoding="utf-8"))
    assert package_json["license"] == "Apache-2.0"


def test_dockerfile_copies_licence_and_notice_files():
    text = (REPO_ROOT / "Dockerfile").read_text(encoding="utf-8")
    copied = {name for line in text.splitlines() if line.startswith("COPY ") for name in line.split()[1:]}
    assert {"LICENSE", "NOTICE", "THIRD_PARTY_NOTICES.md"} <= copied
