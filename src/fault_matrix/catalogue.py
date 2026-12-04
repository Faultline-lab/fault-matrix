"""Fault-Matrix model catalogue.

Provides built-in facts for known LLM models (vendor, residency, licence, price),
lookups with key-by-key config override rules, and stale entry detection.
"""

from __future__ import annotations

import copy
import datetime
from pathlib import Path
from typing import Any

import yaml


class DateOrStr(datetime.date):
    """A date that compares equal to its ISO-8601 string representation as well as date."""

    def __eq__(self, other: Any) -> bool:
        if isinstance(other, str):
            return self.isoformat() == other
        return super().__eq__(other)

    def __hash__(self) -> int:
        return super().__hash__()


class StaleEntry(str):
    """String subclass representing a stale model ID, allowing dict-like and attribute access."""

    id: str
    entry: dict[str, Any]

    def __new__(cls, val: str, entry: dict[str, Any] | None = None) -> StaleEntry:
        obj = super().__new__(cls, val)
        obj.id = str(val)
        obj.entry = dict(entry) if entry else {}
        return obj

    def __getitem__(self, item: Any) -> Any:
        if isinstance(item, str):
            return self.entry.get(item)
        return super().__getitem__(item)

    def get(self, key: str, default: Any = None) -> Any:
        return self.entry.get(key, default)


_CATALOGUE_PATH = Path(__file__).resolve().parent / "catalogue.yaml"
_CATALOGUE_CACHE: dict[str, dict[str, Any]] | None = None


def get_catalogue_path() -> Path:
    """Return the filesystem Path to the built-in catalogue.yaml."""
    try:
        import importlib.resources as pkg_resources

        ref = pkg_resources.files("fault_matrix").joinpath("catalogue.yaml")
        p = Path(str(ref))
        if p.is_file():
            return p
    except Exception:
        pass
    return _CATALOGUE_PATH


def _normalize_entry(entry: dict[str, Any]) -> dict[str, Any]:
    """Normalize a catalogue entry dictionary."""
    normalized = dict(entry)
    # Ensure source / source_url consistency
    if "source_url" in normalized and "source" not in normalized:
        normalized["source"] = normalized["source_url"]
    elif "source" in normalized and "source_url" not in normalized:
        normalized["source_url"] = normalized["source"]

    # Wrap checked date in DateOrStr if present
    checked = normalized.get("checked")
    if isinstance(checked, datetime.datetime):
        normalized["checked"] = DateOrStr(checked.year, checked.month, checked.day)
    elif isinstance(checked, datetime.date):
        normalized["checked"] = DateOrStr(checked.year, checked.month, checked.day)
    elif isinstance(checked, str):
        try:
            d = datetime.date.fromisoformat(checked)
            normalized["checked"] = DateOrStr(d.year, d.month, d.day)
        except ValueError:
            pass

    return normalized


def load_catalogue(path: Path | str | None = None) -> dict[str, dict[str, Any]]:
    """Load model catalogue from YAML and return a dictionary keyed by model ID.

    Parameters
    ----------
    path : Path | str | None, optional
        Custom path to a catalogue YAML file. If None, loads the default built-in
        catalogue.yaml.

    Returns
    -------
    dict[str, dict[str, Any]]
        Mapping of model_id -> facts dictionary.
    """
    global _CATALOGUE_CACHE

    target_path = Path(path) if path is not None else get_catalogue_path()
    if path is None and _CATALOGUE_CACHE is not None and target_path == _CATALOGUE_PATH:
        return copy.deepcopy(_CATALOGUE_CACHE)

    if not target_path.is_file():
        raise FileNotFoundError(f"Catalogue file not found: {target_path}")

    with target_path.open("r", encoding="utf-8") as f:
        data = yaml.safe_load(f)

    catalogue: dict[str, dict[str, Any]] = {}
    if isinstance(data, list):
        for item in data:
            if isinstance(item, dict) and "id" in item:
                model_id = str(item["id"])
                catalogue[model_id] = _normalize_entry(item)
    elif isinstance(data, dict):
        for key, val in data.items():
            if isinstance(val, dict):
                entry = dict(val)
                entry.setdefault("id", key)
                catalogue[key] = _normalize_entry(entry)

    if path is None and target_path == _CATALOGUE_PATH:
        _CATALOGUE_CACHE = copy.deepcopy(catalogue)

    return copy.deepcopy(catalogue)


def apply_overrides(
    base_facts: dict[str, Any] | None,
    overrides: dict[str, Any] | None,
) -> dict[str, Any]:
    """Apply config facts over base facts key by key.

    Explicit facts in overrides always win, key by key.
    """
    result = dict(base_facts) if base_facts else {}
    if overrides:
        for k, v in overrides.items():
            result[k] = v
    return result


override = apply_overrides


def lookup(
    model_name: str,
    overrides: dict[str, Any] | None = None,
    catalogue: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any] | None:
    """Look up facts for a model name in the catalogue.

    Parameters
    ----------
    model_name : str
        The model identifier (e.g. 'gpt-4.1').
    overrides : dict[str, Any] | None, optional
        Explicit facts written in configuration that override catalogue facts key by key.
    catalogue : dict[str, dict[str, Any]] | None, optional
        Pre-loaded catalogue mapping. If None, loads via load_catalogue().

    Returns
    -------
    dict[str, Any] | None
        Dictionary of facts if model is found in catalogue, otherwise None.
        If overrides are provided and model is found, explicit facts win key by key.
    """
    cat = catalogue if catalogue is not None else load_catalogue()
    if model_name not in cat:
        return None

    facts = copy.deepcopy(cat[model_name])
    if overrides:
        facts = apply_overrides(facts, overrides)
    return facts


def _parse_ref_date(d: Any) -> datetime.date:
    if isinstance(d, datetime.datetime):
        return d.date()
    if isinstance(d, datetime.date):
        return d
    if isinstance(d, str):
        return datetime.date.fromisoformat(d)
    raise TypeError(f"Expected date, str, or datetime, got {type(d)}")


def stale_entries(
    today: datetime.date | str | None = None,
    max_age_days: int = 180,
    catalogue: dict[str, dict[str, Any]] | list[dict[str, Any]] | None = None,
) -> list[StaleEntry]:
    """Report catalogue entries whose checked date is older than max_age_days (default 180 days).

    Parameters
    ----------
    today : datetime.date | str | None, optional
        Reference date. If None, uses datetime.date.today().
    max_age_days : int, optional
        Maximum allowed age in days before an entry is considered stale (default 180).
    catalogue : dict | list | None, optional
        Custom catalogue data. If None, uses load_catalogue().

    Returns
    -------
    list[StaleEntry]
        List of stale model entries (each acts as model_id str and provides dict access).
    """
    ref_date = _parse_ref_date(today) if today is not None else datetime.date.today()

    if catalogue is None:
        entries = list(load_catalogue().values())
    elif isinstance(catalogue, dict):
        entries = list(catalogue.values())
    elif isinstance(catalogue, list):
        entries = catalogue
    else:
        entries = []

    stale: list[StaleEntry] = []
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        model_id = str(entry.get("id", ""))
        checked = entry.get("checked")

        if checked is None:
            # Missing checked date is considered stale / invalid
            stale.append(StaleEntry(model_id, entry))
            continue

        try:
            entry_date = _parse_ref_date(checked)
        except Exception:
            # Unparseable checked date
            stale.append(StaleEntry(model_id, entry))
            continue

        age_days = (ref_date - entry_date).days
        if age_days > max_age_days:
            stale.append(StaleEntry(model_id, entry))

    return stale
