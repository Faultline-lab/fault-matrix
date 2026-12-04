# Promptfoo importer fixtures

Built from Promptfoo's public documentation, checked 2026-11-18:

- https://www.promptfoo.dev/docs/configuration/test-cases/ — inline tests, `file://` test files,
  globs, CSV special columns, `defaultTest`, `providers`/`prompts` filters.
- https://www.promptfoo.dev/docs/configuration/expected-outputs/ — assertion types, assertion
  properties, `assert-set`, CSV `__expected` string syntax and its `grade:` / `fn:` aliases.
- https://www.promptfoo.dev/docs/configuration/expected-outputs/deterministic/ — exact semantics of
  `equals`, `contains`, `icontains`, `regex`, `starts-with`, `is-json`, `contains-any/-all`,
  `cost`, `latency`.

| File | What it exercises |
|---|---|
| `clean.yaml` | everything the importer can map: inline tests, `file://cases.csv`, a `file://cases/*.yaml` glob, `contains`/`equals`/`icontains` (golden), `llm-rubric` and the CSV `grade:` alias (judge) |
| `default_test.yaml` | `defaultTest.assert` applied to every row; provider as a bare string; an inline prompt string |
| `strings.yaml` | compact string assertions (`"equals: …"`, `"is-json"`) |
| `lossy.yaml` | the types the importer reports lost: `javascript`, `python`, `regex`, `is-json`, `not-contains`, `similar`, `factuality`, `cost`, `latency`, `contains-all`, `assert-set`, `transform`, `weight: 0` |
| `no_providers.yaml` | a config with no `providers`, which cannot become a matrix |

Not covered by fixtures, because the public docs did not settle them: whether a test-level
`assert` list *replaces* or *is appended to* `defaultTest.assert` (Promptfoo says only that
`defaultTest` applies to all tests). This importer appends: the default's assertions first, then the
test's own. **to verify** against a real Promptfoo run.
