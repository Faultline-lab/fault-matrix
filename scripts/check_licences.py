#!/usr/bin/env python
"""List every installed distribution's licence from metadata; fail on copyleft or unknown.

Reads only three metadata fields: License-Expression, the first line of License, and
the License :: classifiers. The License body below its first line is never read (scipy
embeds a bundled GCC runtime DLL's GPL-3.0 text there; the package itself is BSD).
"""

from __future__ import annotations

import argparse
import importlib.metadata as md
import re
import sys

# Tools, not shipped with Fault-Matrix.
TOOLS = {"pip", "setuptools", "wheel"}
# This project: its licence is its own LICENSE file, not a third-party dependency.
OWN_PROJECT = "fault-matrix"

# A License first line counts only when it names a licence; otherwise fall back to classifiers.
_LICENCE_NAME = re.compile(
    r"^(?:MIT|ISC|Zlib|BSD(?:[- ]?(?:[23][- ]Clause|License))?|Apache(?:[- ]2\.0)?|PSF(?:-2\.0)?|"
    r"MPL-2\.0|CC0-1\.0|Unlicense|Python-2\.0|"
    r"(?:AGPL|LGPL|GPL)(?:[-_ ]?v?\d(?:\.\d+)*(?:[-_](?:only|or[-_]later))?)?|"
    r"GNU (?:Lesser |Affero )?General Public License(?:[-_ ]?v?\d(?:\.\d+)*)?|"
    r"Elastic License(?: 2\.0)?|ELv2)\b",
    re.IGNORECASE,
)
_FLAGGED = re.compile(
    r"\b(?:AGPL|LGPL|GPL)(?:[-_ ]?v?\d(?:\.\d+)*(?:[-_](?:only|or[-_]later))?)?\b|"
    r"\bELv2\b|Elastic License|GNU (?:Lesser |Affero )?General Public License",
    re.IGNORECASE,
)


def _first_line(meta) -> str:
    field = (meta.get("License") or "").strip()
    return field.splitlines()[0].strip() if field else ""


def _licence(meta) -> str:
    expr = (meta.get("License-Expression") or "").strip()
    if expr:
        return expr
    first = _first_line(meta)
    if first and _LICENCE_NAME.match(first):
        return first
    classifiers = [
        c.rsplit("::", 1)[-1].strip()
        for c in meta.get_all("Classifier") or []
        if c.startswith("License ::")
    ]
    return ", ".join(classifiers) if classifiers else "UNKNOWN"


def _problem(meta, licence: str) -> str | None:
    """Why this licence needs a human: UNKNOWN, or the copyleft/elastic term it names."""
    if licence == "UNKNOWN":
        return "UNKNOWN"
    classifiers = [
        c.rsplit("::", 1)[-1].strip()
        for c in meta.get_all("Classifier") or []
        if c.startswith("License ::")
    ]
    sources = (
        [licence, *classifiers]
        if (meta.get("License-Expression") or "").strip()
        else [licence, _first_line(meta), *classifiers]
    )
    for source in sources:
        if _FLAGGED.search(source):
            return source
    return None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--path", metavar="DIR", help="scan this sys.path entry instead of the environment"
    )
    args = parser.parse_args(argv)

    dists = md.distributions(path=[args.path]) if args.path else md.distributions()
    rows: list[tuple[str, str, str]] = []
    tools_seen: list[str] = []
    own_seen: list[str] = []
    problems: list[tuple[str, str, str, str]] = []
    for dist in dists:
        meta = dist.metadata
        name = meta["Name"] or "?"
        if name.lower() in TOOLS:
            tools_seen.append(name)
            continue
        if name.lower().replace("_", "-") == OWN_PROJECT:
            own_seen.append(name)
            continue
        version = dist.version or "?"
        licence = _licence(meta)
        rows.append((name, version, licence))
        why = _problem(meta, licence)
        if why is not None:
            problems.append((name, version, licence, why))

    for name, version, licence in sorted(rows, key=lambda r: r[0].lower()):
        print(f"{name} {version} {licence}")

    if tools_seen:
        print(f"tools not checked (not shipped): {', '.join(sorted(tools_seen))}")
    if own_seen:
        print(f"own project not checked (see LICENSE): {', '.join(sorted(set(own_seen)))}")

    if problems:
        print("NEEDS A HUMAN CHECK:")
        for name, version, licence, why in sorted(problems, key=lambda r: r[0].lower()):
            print(f"  {name} {version} {licence}: {why}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
