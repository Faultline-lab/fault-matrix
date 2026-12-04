# Braintrust Fixtures

- **Source Documentation:** Braintrust Public API & Dataset Reference (`https://www.braintrust.dev/docs/reference/api`, `https://www.braintrust.dev/docs/guides/datasets`)
- **Verification Date:** 2026-11-18
- **Files:**
  - `dataset.json`: Realistic export of a Braintrust dataset containing records with `id`, `input`, optional `expected`, and `metadata`.
  - `experiment.json`: Realistic export of logged evaluation spans containing root spans with `input`, `output`, `expected`, `scores` (platform scorers: `Factuality`, `Levenshtein`), and `metrics` (start, end, tokens, `total_cost`).
  - `invalid_shape.json`: Export with an unrecognized structure/field (`unexpected_payload_key`) to verify loud exit-2 failure.

## Fields to Verify
- `scores`: In Braintrust experiments, scorers are mapped as a key-value dictionary (`scores: {ScorerName: float}`). Where docs are unclear on whether scorers can be nested objects in future schema revisions, this is flagged "to verify".
