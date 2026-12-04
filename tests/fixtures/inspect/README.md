# Inspect AI importer fixtures

Hand-built from Inspect's public documentation on 2026-11-18, trimmed to the fields the
importer reads. They are not produced by a real eval; the shape is `inspect log dump`'s
JSON (an `EvalLog` with samples, `null` fields omitted).

- Log files and `inspect log dump`: https://inspect.aisi.org.uk/eval-logs.html (read 2026-11-18)
- `EvalLog`, `EvalSpec`, `EvalSample`, `Score` fields: https://inspect.aisi.org.uk/reference/inspect_ai.log.html (read 2026-11-18)
- Field names cross-checked against https://github.com/UKGovernmentBEIS/inspect_ai/blob/main/src/inspect_ai/log/_log.py (read 2026-11-18)

| File | What it holds |
|---|---|
| `log-dump.json` | 3 samples graded by match-style scorers (`match`, `includes`, `exact`) |
| `model-graded-log-dump.json` | 2 samples: one graded by `model_graded_qa` (lost), one by `match` (kept) |
