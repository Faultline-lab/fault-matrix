# LangSmith Fixtures

- **Source Documentation:** LangSmith Public API Reference & Evaluation Docs (`https://docs.smith.langchain.com/reference/openapi`, `https://docs.smith.langchain.com/evaluation/quickstart`)
- **Verification Date:** 2026-11-18
- **Files:**
  - `dataset.json`: Realistic export of LangSmith dataset examples with `id`, `inputs`, `outputs`, `metadata`, and `created_at`.
  - `runs.json`: Realistic export of LangSmith evaluation runs with `id`, `name`, `run_type`, `inputs`, `outputs`, `feedback` (evaluators: `correctness`, `conciseness`, `cot_qa`), `start_time`, `end_time`, `total_cost`, and token metrics.
  - `invalid_shape.json`: Export with an unrecognized structure/field (`unrecognised_ls_field`) to verify loud exit-2 failure.

## Fields to Verify
- `feedback`: Evaluators in LangSmith are attached to runs as feedback items with `key` and `score`. Where docs are unclear on whether feedback keys may appear in `feedback_stats` or nested run evaluation objects in future API versions, this is marked "to verify".
