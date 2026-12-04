# Langfuse fixtures

Hand-written from Langfuse's public documentation on 2026-11-18. No network is used by
the tests; these are static JSON files.

## `traces.json`

Two trace objects with their observations, the shape of `GET /api/public/traces/{id}`
(one object per file, here two in a list). The first trace reports `latency` and
`totalCost`; the second reports neither, which is the "no cost" path.

- Public API: <https://langfuse.com/docs/api-and-data-platform/features/public-api>
- Migration of deprecated APIs (the trace read API was served until 2026-11-16 and the
  replacement is `GET /api/public/v2/observations`, grouped by `traceId`):
  <https://langfuse.com/faq/all/deprecated-api-migration>
- Data model (trace → observation, `TOOL` / `GENERATION` types):
  <https://langfuse.com/docs/observability/data-model>

Fields used, per faultgate 0.5.0's Langfuse reader (`faultgate/formats.py`):
trace `id`, `name`, `timestamp`, `input`, `output`, `userId`, `metadata`, `latency`,
`totalCost`, `observations`; observation `id`, `traceId`, `type`, `name`, `model`,
`startTime`, `endTime`, `parentObservationId`, `input`, `output`, `level`,
`usageDetails`, `costDetails`.

**To verify:** the trace object's own `latency` and `totalCost` fields. The migration
guide states that the legacy trace `totalCost` is the sum of its observations'
`totalCost`, but the retired trace schema is no longer in the current OpenAPI document,
so the exact field names on a live `GET /api/public/traces/{id}` response were not
re-checked here.

## `observations.json`

One v2 observation page (`GET /api/public/v2/observations`): a `data` list in camelCase
plus a `meta` page block. All three rows belong to one trace; `totalCost` is per row
and only present because the request asks for the `usage` field group (per the Public
API page above). This is the current, supported read shape.

**To verify:** the exact JSON of a real v2 page returned by a self-hosted or cloud
deployment (only the documented field names and the page wrapper are used).
