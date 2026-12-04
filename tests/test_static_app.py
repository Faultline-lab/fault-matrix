"""Checks on the packaged web app that hold for the placeholder and for a real build.

Dropped because they only described the placeholder, not an app:
- pure ASCII (bundled libraries carry non-ASCII strings)
- `<pre id="status">loading</pre>` (placeholder markup)
- the literal `fetch("api/status", {credentials: "same-origin"})` line (app.js only)
- "no import" in the script (a build is made of ES modules)
- the `defer` attribute (a module script is deferred by definition)
"""

from __future__ import annotations

import re

from server_helpers import WEB_DIST as DIST
from server_helpers import dist_files, entry_script

INDEX = DIST / "index.html"


def _index() -> str:
    assert INDEX.is_file(), f"Missing index.html at {INDEX}"
    return INDEX.read_text(encoding="utf-8")


def test_index_html_exists_and_is_not_empty():
    assert len(_index()) > 0


def test_index_html_has_no_inline_script():
    bodies = re.findall(r"<script\b[^>]*>(.*?)</script>", _index(), re.IGNORECASE | re.DOTALL)
    assert bodies, "index.html must contain a <script> tag"
    for body in bodies:
        assert body.strip() == "", f"Inline script body found in index.html: {body!r}"


def test_index_html_has_no_event_attributes():
    match = re.search(r"\son[a-z]+\s*=", _index(), re.IGNORECASE)
    assert match is None, f"Event attribute found in index.html: {match.group(0)!r}"


def test_every_reference_is_same_origin_and_exists():
    refs = re.findall(r"""(?:src|href)\s*=\s*["']([^"']+)["']""", _index(), re.IGNORECASE)
    assert refs, "index.html references no script, stylesheet or icon"
    for ref in refs:
        assert not ref.startswith(("http:", "https:", "//", "data:")), f"external reference {ref!r}"
        assert ":" not in ref.split("/", 1)[0], f"reference {ref!r} is not a same-origin path"
        path = DIST / ref.lstrip("/")
        assert path.is_file(), f"index.html references {ref!r} which is not in dist"


def test_no_source_maps_are_shipped():
    files = dist_files()
    assert files
    maps = [path.name for path in files if path.suffix == ".map"]
    assert not maps, f"source maps shipped in dist: {maps}"


def test_title_is_the_product_name():
    assert "<title>Fault-Matrix</title>" in _index()


def test_entry_script_is_a_file_in_dist():
    entry = entry_script()
    assert (DIST / entry.lstrip("/")).is_file()
