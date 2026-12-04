"""Tests for the Fault-Matrix model catalogue (Task 2)."""

import datetime
from pathlib import Path
import pytest
import yaml

from fault_matrix.catalogue import (
    DateOrStr,
    StaleEntry,
    apply_overrides,
    get_catalogue_path,
    load_catalogue,
    lookup,
    override,
    stale_entries,
)


def test_catalogue_yaml_parses_with_safe_load():
    """Verify catalogue.yaml parses cleanly with yaml.safe_load."""
    cat_path = get_catalogue_path()
    assert cat_path.is_file(), f"catalogue.yaml not found at {cat_path}"

    with cat_path.open("r", encoding="utf-8") as f:
        data = yaml.safe_load(f)

    assert isinstance(data, list), "catalogue.yaml root must be a list"
    assert len(data) > 0, "catalogue.yaml must not be empty"
    for item in data:
        assert isinstance(item, dict), "Every entry in catalogue.yaml must be a mapping"
        assert "id" in item, "Every entry in catalogue.yaml must have an 'id'"


def test_every_entry_has_required_fields():
    """Verify every entry in catalogue has vendor, source_url, checked date of 2026-11-18."""
    cat_path = get_catalogue_path()
    with cat_path.open("r", encoding="utf-8") as f:
        entries = yaml.safe_load(f)

    for entry in entries:
        model_id = entry.get("id")
        assert model_id, "Entry missing id"

        # Required fields per specification
        assert "vendor" in entry, f"Entry {model_id} missing vendor"
        assert isinstance(entry["vendor"], str) and entry["vendor"], f"Entry {model_id} invalid vendor"

        assert "source_url" in entry, f"Entry {model_id} missing source_url"
        assert isinstance(entry["source_url"], str) and entry["source_url"].startswith("http"), (
            f"Entry {model_id} invalid source_url: {entry.get('source_url')}"
        )

        assert "checked" in entry, f"Entry {model_id} missing checked"
        checked_val = entry["checked"]
        assert str(checked_val) == "2026-11-18", (
            f"Entry {model_id} checked date must be 2026-11-18, got {checked_val}"
        )

        # source and source_url parity
        assert "source" in entry, f"Entry {model_id} missing source"
        assert entry["source"] == entry["source_url"], f"Entry {model_id} source != source_url"

        # licence and residency
        assert "licence" in entry, f"Entry {model_id} missing licence"
        assert "residency" in entry, f"Entry {model_id} missing residency"
        assert entry["residency"] in {"us", "eu", "cn", "onprem"}, (
            f"Entry {model_id} unexpected residency: {entry['residency']}"
        )


def test_lookup_hit_and_miss():
    """Verify lookup returns facts for known models and None for unknown models."""
    # Hit
    facts = lookup("gpt-4.1")
    assert facts is not None, "lookup('gpt-4.1') should be a hit"
    assert facts["vendor"] == "openai"
    assert facts["residency"] == "us"
    assert facts["licence"] == "proprietary"
    assert "price" in facts
    assert facts["price"]["input_per_m"] > 0
    assert facts["price"]["output_per_m"] > 0
    assert facts["source_url"].startswith("https://")
    assert str(facts["checked"]) == "2026-11-18"

    # Miss
    assert lookup("nonexistent-model-xyz") is None
    assert lookup("") is None
    assert lookup("unknown_provider:unknown_model") is None


def test_override_key_by_key():
    """Verify config overrides win key by key over catalogue facts."""
    base = lookup("gpt-4.1")
    assert base is not None
    assert base["residency"] == "us"
    assert base["vendor"] == "openai"

    # Single key override
    overridden = override(base, {"residency": "eu"})
    assert overridden["residency"] == "eu"
    assert overridden["vendor"] == "openai"
    assert overridden["licence"] == "proprietary"
    assert overridden["price"] == base["price"]

    # Price override (e.g. self-hosted GPU hours)
    gpu_price = {"gpu_hour_usd": 2.40, "concurrency": 16}
    overridden_price = override(base, {"price": gpu_price})
    assert overridden_price["price"] == gpu_price
    assert overridden_price["vendor"] == "openai"

    # Additional custom key override
    overridden_custom = override(base, {"notes": "custom-tuned"})
    assert overridden_custom["notes"] == "custom-tuned"
    assert overridden_custom["vendor"] == "openai"

    # Override on None base (unknown model with config facts)
    standalone_facts = {"residency": "onprem", "licence": "apache-2.0"}
    assert override(None, standalone_facts) == standalone_facts
    assert apply_overrides(None, standalone_facts) == standalone_facts

    # Override on empty overrides returns copy of base
    assert override(base, {}) == base
    assert override(base, None) == base

    # lookup with overrides parameter
    lookup_ov = lookup("gpt-4.1", overrides={"residency": "eu"})
    assert lookup_ov is not None
    assert lookup_ov["residency"] == "eu"
    assert lookup_ov["vendor"] == "openai"

    # lookup on unknown model with overrides still returns None (miss)
    assert lookup("unknown-model", overrides={"residency": "eu"}) is None


def test_stale_detection_fixed_date():
    """Verify stale entry detection with fixed dates (threshold > 180 days)."""
    # On checked date: 0 stale entries
    checked_date = datetime.date(2026, 11, 18)
    stale_today = stale_entries(checked_date)
    assert len(stale_today) == 0, f"Expected 0 stale entries on {checked_date}, got {stale_today}"

    # Also test with string date format
    assert len(stale_entries("2026-11-18")) == 0

    # 100 days later (2027-02-26): still fresh (<= 180 days)
    day_100 = datetime.date(2027, 2, 26)
    assert len(stale_entries(day_100)) == 0

    # Exactly 180 days later (2027-05-17): not stale (> 180 days is stale)
    day_180 = checked_date + datetime.timedelta(days=180)
    assert len(stale_entries(day_180)) == 0

    # 181 days later (2027-05-18): all 2026-11-18 entries are stale
    day_181 = checked_date + datetime.timedelta(days=181)
    stale_181 = stale_entries(day_181)
    all_models = load_catalogue()
    assert len(stale_181) == len(all_models)
    assert "gpt-4.1" in stale_181
    assert "claude-sonnet-5-5" in stale_181

    # StaleEntry items act as strings and support dict access
    sample = stale_181[0]
    assert isinstance(sample, str)
    assert sample == sample.id
    assert sample["vendor"] is not None


def test_stale_detection_custom_catalogue():
    """Verify stale_entries logic on controlled mock catalogue data."""
    mock_cat = [
        {"id": "fresh-model", "vendor": "v1", "checked": "2026-11-18"},
        {"id": "stale-model", "vendor": "v2", "checked": "2026-01-01"},
        {"id": "missing-checked-model", "vendor": "v3"},
        {"id": "bad-date-model", "vendor": "v4", "checked": "invalid-date"},
    ]
    ref_date = datetime.date(2026, 11, 18)
    stale = stale_entries(today=ref_date, catalogue=mock_cat)
    stale_ids = [s.id for s in stale]

    assert "fresh-model" not in stale_ids
    assert "stale-model" in stale_ids
    assert "missing-checked-model" in stale_ids
    assert "bad-date-model" in stale_ids


def test_all_required_models_present():
    """Verify all models required by the prompt and plan exist in the catalogue."""
    cat = load_catalogue()

    required_models = [
        "gpt-4.1",
        "gpt-4.1-mini",
        "claude-sonnet-5-5",
        "claude-haiku-5-5",
        "claude-opus-5-5",
        "deepseek-v4.1-flash",
        # Mistral
        "mistral-large-2411",
        "mistral-large",
        # Gemini
        "gemini-2.5-flash",
        "gemini-2.5-pro",
        # Local open-weight
        "llama-local",
        "llama-3.3-70b-instruct",
        "mistral-7b-instruct",
        "qwen-2.5-72b-instruct",
    ]

    for model_id in required_models:
        assert model_id in cat, f"Required model {model_id!r} not found in catalogue"
        entry = cat[model_id]
        assert entry["id"] == model_id
        assert entry["vendor"]
        assert entry["source_url"]
        assert str(entry["checked"]) == "2026-11-18"


def test_local_open_weight_models_have_no_price():
    """Verify local open-weight entries have vendor, licence, residency onprem, and NO price."""
    open_weight_ids = [
        "llama-local",
        "llama-3.3-70b-instruct",
        "mistral-7b-instruct",
        "qwen-2.5-72b-instruct",
        "qwen3-32b-awq",
    ]

    for model_id in open_weight_ids:
        facts = lookup(model_id)
        assert facts is not None, f"Model {model_id} not in catalogue"
        assert facts["residency"] == "onprem", f"{model_id} must have residency 'onprem'"
        assert "vendor" in facts and facts["vendor"], f"{model_id} must have vendor"
        assert "licence" in facts and facts["licence"], f"{model_id} must have licence"
        assert "price" not in facts, f"{model_id} must not have a price listed in catalogue"


def test_api_models_price_structure():
    """Verify API models with listed prices have input_per_m and output_per_m."""
    # mistral-large-2411 is retired and carries no price on purpose (no public rate left).
    priced_models = [
        "gpt-4.1",
        "gpt-4.1-mini",
        "claude-sonnet-5-5",
        "claude-haiku-5-5",
        "claude-opus-5-5",
        "deepseek-v4.1-flash",
        "mistral-large",
        "gemini-2.5-flash",
        "gemini-2.5-pro",
    ]

    for model_id in priced_models:
        facts = lookup(model_id)
        assert facts is not None, f"Model {model_id} not in catalogue"
        assert "price" in facts, f"{model_id} should have a price"
        price = facts["price"]
        assert isinstance(price, dict), f"{model_id} price must be a dict"
        assert "input_per_m" in price and price["input_per_m"] > 0
        assert "output_per_m" in price and price["output_per_m"] > 0


def test_no_priced_entry_without_a_source_or_a_full_rate():
    """Every price in the catalogue is a sourced input/output pair; no half rates."""
    for model_id, facts in load_catalogue().items():
        if "price" not in facts:
            continue
        price = facts["price"]
        assert set(price) == {"input_per_m", "output_per_m"}, f"{model_id} price keys"
        assert price["input_per_m"] > 0 and price["output_per_m"] > 0, f"{model_id} price"
        assert facts["source_url"].startswith("https://"), f"{model_id} has a price but no source"


def test_load_catalogue_custom_path(tmp_path: Path):
    """Verify load_catalogue accepts custom file paths."""
    custom_yaml = tmp_path / "custom.yaml"
    custom_yaml.write_text(
        yaml.safe_dump(
            [
                {
                    "id": "test-custom-1",
                    "vendor": "custom-vendor",
                    "residency": "eu",
                    "licence": "mit",
                    "source_url": "https://example.com/custom",
                    "checked": "2026-11-18",
                }
            ]
        ),
        encoding="utf-8",
    )

    custom_cat = load_catalogue(custom_yaml)
    assert "test-custom-1" in custom_cat
    assert custom_cat["test-custom-1"]["vendor"] == "custom-vendor"
    assert custom_cat["test-custom-1"]["source"] == "https://example.com/custom"


def test_date_or_str_comparisons():
    """Verify DateOrStr equality comparisons with both datetime.date and str."""
    d = DateOrStr(2026, 11, 18)
    assert d == datetime.date(2026, 11, 18)
    assert d == "2026-11-18"
    assert str(d) == "2026-11-18"
    assert d.isoformat() == "2026-11-18"
    assert d.year == 2026
    assert d.month == 11
    assert d.day == 18
