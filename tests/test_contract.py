"""Requirement 8: the committed OpenAPI contract matches the app and is complete.

The export is compared as parsed JSON (not bytes) so the contract may be
reformatted without the test failing, but no schema detail may drift.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from fault_matrix.server.run import export_openapi

ROOT = Path(__file__).resolve().parent.parent
COMMITTED = ROOT / "src" / "fault_matrix" / "web" / "openapi.json"


def _committed() -> dict[str, Any]:
    return json.loads(COMMITTED.read_text(encoding="utf-8"))


def _description(node: dict[str, Any], schemas: dict[str, Any]) -> str | None:
    """The node's own description, or the one it inherits from a reference."""
    desc = node.get("description")
    if isinstance(desc, str) and desc.strip():
        return desc
    if "$ref" in node:
        target = schemas.get(node["$ref"].split("/")[-1], {})
        return _description(target, schemas)
    for key in ("anyOf", "allOf", "oneOf"):
        for branch in node.get(key, []):
            found = _description(branch, schemas)
            if found:
                return found
    return None


def _check_properties(
    schema: dict[str, Any], schemas: dict[str, Any], where: str
) -> None:
    for name, prop in schema.get("properties", {}).items():
        assert _description(prop, schemas), f"{where}.{name} has no description"
        _check_nested(prop, schemas, f"{where}.{name}")


def _check_nested(node: dict[str, Any], schemas: dict[str, Any], where: str) -> None:
    """Inline object schemas anywhere below a property, not only at the top."""
    if "properties" in node:
        _check_properties(node, schemas, where)
    for key in ("items", "additionalProperties", "not"):
        if isinstance(node.get(key), dict):
            _check_nested(node[key], schemas, f"{where}.{key}")
    for key in ("anyOf", "allOf", "oneOf"):
        for index, branch in enumerate(node.get(key, [])):
            _check_nested(branch, schemas, f"{where}.{key}[{index}]")


def test_exported_contract_equals_committed(tmp_path: Path):
    out = tmp_path / "openapi.json"
    assert export_openapi(out) == 0
    assert json.loads(out.read_text(encoding="utf-8")) == _committed()


def _collect_refs(node: Any, schemas: dict[str, Any], found: set[str]) -> None:
    """Every component schema reachable from a node, transitively."""
    if isinstance(node, dict):
        ref = node.get("$ref")
        if isinstance(ref, str) and ref.startswith("#/components/schemas/"):
            name = ref.split("/")[-1]
            if name not in found:
                found.add(name)
                _collect_refs(schemas[name], schemas, found)
        for value in node.values():
            _collect_refs(value, schemas, found)
    elif isinstance(node, list):
        for value in node:
            _collect_refs(value, schemas, found)


def _response_components(spec: dict[str, Any]) -> dict[str, Any]:
    """The schemas a client receives, including everything nested in them."""
    schemas = spec["components"]["schemas"]
    found: set[str] = set()
    for item in spec["paths"].values():
        for operation in item.values():
            _collect_refs(operation.get("responses", {}), schemas, found)
    return {name: schemas[name] for name in sorted(found)}


def test_every_response_field_is_documented_as_present():
    """A field the server always sends is required, never optional.

    Nullable stays nullable: the type list still contains null, the name is
    simply always there, so M4b can generate `x: T | null` instead of `x?: T`.
    Two documented exceptions: ErrorDetail.fields is sent only on a 422 that
    names body fields (POST /api/rank); LeaderboardItem.facts is an optional
    add-on (values are configuration data, not a measurement), so a client must
    see both as optional.
    """
    allowed_optional = {"ErrorDetail": {"fields"}, "LeaderboardItem": {"facts"}}
    components = _response_components(_committed())
    assert components, "no response components"
    assert {"ResultsResponse", "StatusResponse", "MetricValue"} <= set(components)
    for name, schema in components.items():
        properties = set(schema.get("properties", {}))
        assert properties, name
        optional = properties - set(schema.get("required", []))
        assert optional <= allowed_optional.get(name, set()), (
            name,
            sorted(optional),
        )


def test_leaderboard_facts_is_optional_and_defaults_to_empty(tmp_path: Path):
    """facts is an optional add-on: absent from required, and an item omits it safely."""
    out = tmp_path / "openapi.json"
    assert export_openapi(out) == 0
    item = json.loads(out.read_text(encoding="utf-8"))["components"]["schemas"]["LeaderboardItem"]
    assert "facts" not in item["required"]
    assert "facts" in item["properties"]
    # The always-sent neighbours stay required: only facts was relaxed.
    assert {"musts", "distribution", "metrics", "options"} <= set(item["required"])

    from fault_matrix.server.models import LeaderboardItem

    bare = LeaderboardItem(
        config_id="cfg-bare",
        options={"model": "m1"},
        rank=1,
        tie_group=1,
        all_met=True,
        metrics={},
    )
    assert bare.facts == {}


def test_the_m4b_dashboard_fields_are_in_the_contract():
    """The four M4b additions are typed, and the closed reason set is an enum."""
    schemas = _committed()["components"]["schemas"]
    reason = schemas["StatusResponse"]["properties"]["provisional_reason"]
    enum = next(branch["enum"] for branch in reason["anyOf"] if "enum" in branch)
    assert enum == ["budget_stop", "changed_demand"]

    results = schemas["ResultsResponse"]["properties"]
    assert results["runner_up"]["anyOf"][0]["$ref"].endswith("/RunnerUp")
    assert results["safety"]["anyOf"][0]["$ref"].endswith("/SafetyView")
    assert reason["anyOf"][1] == {"type": "null"}

    detail = schemas["ErrorDetail"]
    assert "fields" not in detail["required"]
    assert detail["properties"]["fields"]["anyOf"][0]["items"]["$ref"].endswith("/FieldError")

    confirmation = schemas["ConfirmationView"]
    candidate = confirmation["properties"]["candidate"]
    assert candidate["anyOf"][0]["$ref"].endswith("/RunnerUp")
    assert candidate["anyOf"][1] == {"type": "null"}
    assert "candidate" in confirmation["required"]


def test_the_chart_statistics_are_in_the_contract():
    """Task 35: percentiles, the scenario matrix, scenario summaries and racing rounds."""
    spec = _committed()
    schemas = spec["components"]["schemas"]

    percentiles = schemas["Percentiles"]
    assert set(percentiles["required"]) == {
        "n",
        "min",
        "p50",
        "p90",
        "p95",
        "p99",
        "max",
    }
    assert set(schemas["Distribution"]["required"]) == {"latency_s", "cost_usd"}
    assert "search estimate (optimistic)" in (
        schemas["LeaderboardItem"]["properties"]["distribution"]["description"]
    )
    assert "held-out" in schemas["Headline"]["properties"]["distribution"]["description"]

    detail = schemas["ConfigDetail"]["properties"]
    assert detail["distribution"]["$ref"].endswith("/Distribution")
    assert detail["scenario_summary"]["items"]["$ref"].endswith("/ScenarioSummary")
    assert {branch.get("type") for branch in detail["held_out_scenario_summary"]["anyOf"]} == {
        "array",
        "null",
    }
    assert {branch.get("type") for branch in schemas["ResultsResponse"]["properties"]["racing_rounds"]["anyOf"]} == {
        "array",
        "null",
    }

    matrix = spec["paths"]["/api/scenario-matrix"]["get"]
    params = {parameter["name"]: parameter for parameter in matrix["parameters"]}
    assert set(params) == {"phase", "offset", "limit"}
    assert params["phase"]["schema"]["enum"] == ["race", "held_out"]
    assert params["phase"]["schema"]["default"] == "race"
    assert params["limit"]["schema"]["maximum"] == 100
    assert params["limit"]["schema"]["default"] == 25
    response = matrix["responses"]["200"]["content"]["application/json"]["schema"]
    assert response["$ref"].endswith("/ScenarioMatrixPage")


def test_every_parameter_has_a_description():
    spec = _committed()
    seen = 0
    for path, item in spec["paths"].items():
        for method, operation in item.items():
            for parameter in operation.get("parameters", []):
                seen += 1
                where = f"{method.upper()} {path} {parameter.get('in')} {parameter.get('name')}"
                description = parameter.get("description")
                assert isinstance(description, str) and description.strip(), where
    assert seen, "no parameters"


def test_every_component_property_has_a_description():
    schemas = _committed()["components"]["schemas"]
    assert schemas, "no component schemas"
    for name, schema in schemas.items():
        _check_properties(schema, schemas, name)


def test_every_operation_declares_its_error_responses():
    spec = _committed()
    paths = spec["paths"]
    assert paths, "no paths"
    for path, item in paths.items():
        for method, op in item.items():
            codes = {str(code) for code in op.get("responses", {})}
            where = f"{method.upper()} {path}"
            assert {"401", "403", "500"} <= codes, where
            if "parameters" in op or "requestBody" in op:
                assert "422" in codes, where
            if path == "/api/rank":
                assert {"413", "415"} <= codes, where
    for path in ("/api/config/{config_id}", "/api/runs"):
        codes = {str(code) for code in spec["paths"][path]["get"]["responses"]}
        assert "404" in codes, path


def test_security_schemes_are_the_cookie_and_bearer():
    schemes = _committed()["components"]["securitySchemes"]
    cookie = [
        scheme
        for scheme in schemes.values()
        if scheme.get("type") == "apiKey"
        and scheme.get("in") == "cookie"
        and scheme.get("name") == "fm_session"
    ]
    bearer = [
        scheme
        for scheme in schemes.values()
        if scheme.get("type") == "http" and scheme.get("scheme", "").lower() == "bearer"
    ]
    assert len(cookie) == 1, schemes
    assert len(bearer) == 1, schemes
