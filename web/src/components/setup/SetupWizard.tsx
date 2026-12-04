import React, { useId, useState } from "react";
import type {
  ConfigDocumentResponse,
  ConfigFormSpec,
  ConfigSaveResponse,
  ConfigValidateResponse,
  FactMust,
  FactValue,
  JudgeFormSpec,
  JudgeRuleSpec,
  MetricMust,
  ParsedConfig,
  Prefer,
  ProviderSpec,
  TestRowSpec,
} from "../../api/jobsQueries";
import { useSaveConfig, useValidateConfig } from "../../api/jobsQueries";
import { errorMessage } from "../ui/error-state";
import { InlineNotice } from "../ui/inline-notice";
import { Input } from "../ui/input";
import { Button } from "../ui/button";
import { Select } from "../ui/select";
import { cn } from "../../lib/cn";
import { Field, TextArea } from "./fields";
import { ChecksPanel } from "./ChecksPanel";

const NONE = "__none__";
const DEFAULT_PROVIDER: ProviderSpec = {
  type: "openai",
  base_url: "https://api.openai.com/v1",
  api_key_env: "OPENAI_API_KEY",
  model: "",
  system: "",
  timeout_s: 60,
  allow_insecure_http: false,
  price: null,
};

let rowCounter = 0;
function nextKey(): string {
  rowCounter += 1;
  return `row-${rowCounter}`;
}

interface FactorDraft {
  key: string;
  name: string;
  options: string;
  current: string;
}

interface TestDraft {
  key: string;
  id: string;
  weight: string;
  task: string;
  originalTask: unknown;
  originalTaskText: string;
  expected: string;
  judge: JudgeRuleSpec[];
}

interface ProviderDraft {
  type: "openai" | "http";
  base_url: string;
  api_key_env: string;
  model: string;
  system: string;
  timeout_s: string;
  inputPrice: string;
  outputPrice: string;
}

interface WizardDraft {
  name: string;
  mode: "provider" | "command";
  provider: ProviderDraft;
  command: string;
  free: boolean;
  factors: FactorDraft[];
  tests: TestDraft[];
  requests: string;
  minCorrect: string;
  dataMayGo: string;
  maxRuleBreaks: string;
  budget: string;
  parallel: string;
  timeout: string;
}

interface Preserved {
  never: ConfigFormSpec["never"];
  exclude: Record<string, string>[];
  judge: JudgeFormSpec | null;
  extraMust: (FactMust | MetricMust)[];
  prefer: Prefer[];
  money: ConfigFormSpec["needs"]["money"];
  maxRuns: number | null;
  optionArgs: ParsedConfig["factors"];
}

function splitList(value: string): string[] {
  return value
    .split(",")
    .map((part) => part.trim())
    .filter(Boolean);
}

function optionalNumber(value: string): number | null {
  const trimmed = value.trim();
  if (!trimmed) return null;
  const parsed = Number(trimmed);
  return Number.isFinite(parsed) ? parsed : null;
}

function positiveNumber(value: string, fallback: number): number {
  const parsed = optionalNumber(value);
  return parsed !== null && parsed > 0 ? parsed : fallback;
}

function nonNegativeNumber(value: string): number {
  const parsed = optionalNumber(value);
  return parsed !== null && parsed >= 0 ? parsed : 0;
}

function isMetricMust(value: FactMust | MetricMust): value is MetricMust {
  return "metric" in value;
}

function metricMust(
  parsed: ParsedConfig | null,
  metric: MetricMust["metric"]
): MetricMust | null {
  if (!parsed) return null;
  const found = parsed.needs.must.find(
    (must): must is MetricMust => isMetricMust(must) && must.metric === metric
  );
  return found ?? null;
}

function residencyPlaces(parsed: ParsedConfig | null): string {
  const fact = parsed?.needs.must.find(
    (must): must is FactMust => !isMetricMust(must) && must.fact === "residency"
  );
  if (!fact || !Array.isArray(fact.in)) return "";
  return fact.in.filter((place): place is string => typeof place === "string").join(", ");
}

function taskText(task: unknown): string {
  if (typeof task === "string") return task;
  if (task === null || task === undefined) return "";
  return JSON.stringify(task);
}

function blankFactor(): FactorDraft {
  return { key: nextKey(), name: "", options: "", current: NONE };
}

function blankTest(): TestDraft {
  return {
    key: nextKey(),
    id: "",
    weight: "1",
    task: "",
    originalTask: null,
    originalTaskText: "",
    expected: "",
    judge: [],
  };
}

function initialDraft(parsed: ParsedConfig | null): WizardDraft {
  return {
    name: parsed?.name ?? "",
    mode: parsed?.agent_mode === "command" ? "command" : "provider",
    provider: {
      type: parsed?.provider?.type ?? DEFAULT_PROVIDER.type,
      base_url: parsed?.provider?.base_url ?? DEFAULT_PROVIDER.base_url,
      api_key_env: parsed?.provider?.api_key_env ?? DEFAULT_PROVIDER.api_key_env,
      model: parsed?.provider?.model ?? DEFAULT_PROVIDER.model,
      system: parsed?.provider?.system ?? DEFAULT_PROVIDER.system,
      timeout_s: String(parsed?.provider?.timeout_s ?? DEFAULT_PROVIDER.timeout_s),
      inputPrice:
        parsed?.provider?.price?.input_per_mtok !== undefined
          ? String(parsed.provider.price.input_per_mtok)
          : "",
      outputPrice:
        parsed?.provider?.price?.output_per_mtok !== undefined
          ? String(parsed.provider.price.output_per_mtok)
          : "",
    },
    command: parsed?.command?.join("\n") ?? "",
    free: parsed?.agent_free ?? false,
    factors: parsed
      ? Object.entries(parsed.factors).map(([name, options]) => ({
          key: nextKey(),
          name,
          options: Object.keys(options).join(", "),
          current: parsed.incumbent?.[name] ?? NONE,
        }))
      : [blankFactor()],
    tests:
      parsed && parsed.tests.length > 0
        ? parsed.tests.map((row) => ({
            key: nextKey(),
            id: row.id,
            weight: String(row.weight),
            task: taskText(row.task),
            originalTask: row.task,
            originalTaskText: taskText(row.task),
            expected: row.expected ?? "",
            judge: row.judge,
          }))
        : [blankTest()],
    requests: String(parsed?.needs.volume_per_month ?? 5000),
    minCorrect: metricMust(parsed, "correctness")?.min?.toString() ?? "",
    dataMayGo: residencyPlaces(parsed),
    maxRuleBreaks: metricMust(parsed, "violation_rate")?.max?.toString() ?? "",
    budget: parsed?.limits.max_cost_usd?.toString() ?? "25",
    parallel: String(parsed?.limits.parallel ?? 4),
    timeout: String(parsed?.limits.timeout_s ?? 300),
  };
}

function preservedFrom(parsed: ParsedConfig | null): Preserved {
  return {
    never: parsed?.never ?? null,
    exclude: parsed?.exclude ?? [],
    judge: parsed?.judge ?? null,
    extraMust:
      parsed?.needs.must.filter((must) => {
        if (isMetricMust(must)) {
          return (
            must.metric !== "correctness" && must.metric !== "violation_rate"
          );
        }
        return must.fact !== "residency";
      }) ?? [],
    prefer: parsed?.needs.prefer ?? [],
    money: parsed?.needs.money
      ? {
          success_usd: parsed.needs.money.value_per_success_usd,
          failure_usd: parsed.needs.money.cost_per_failure_usd,
          rule_break_usd: parsed.needs.money.cost_per_violation_usd,
        }
      : null,
    maxRuns: parsed?.limits.max_runs ?? null,
    optionArgs: parsed?.factors ?? {},
  };
}

export function buildConfigSpec(
  draft: WizardDraft,
  preserved: Preserved
): ConfigFormSpec {
  const tryFactors: Record<string, Record<string, Record<string, FactValue>>> = {};
  const current: Record<string, string> = {};
  let currentComplete = false;

  for (const factor of draft.factors) {
    const name = factor.name.trim();
    const options = splitList(factor.options);
    if (!name || options.length === 0) continue;
    tryFactors[name] = {};
    for (const option of options) {
      tryFactors[name][option] = preserved.optionArgs[name]?.[option] ?? {};
    }
    if (factor.current !== NONE && options.includes(factor.current)) {
      current[name] = factor.current;
    }
  }
  currentComplete =
    Object.keys(tryFactors).length > 0 &&
    Object.keys(current).length === Object.keys(tryFactors).length;

  const priceProvided =
    draft.provider.inputPrice.trim().length > 0 &&
    draft.provider.outputPrice.trim().length > 0;
  const budget = optionalNumber(draft.budget);

  const tests: TestRowSpec[] = draft.tests
    .filter((test) => test.id.trim().length > 0)
    .map((test) => {
      const weight = optionalNumber(test.weight);
      return {
        id: test.id.trim(),
        weight: weight !== null && weight > 0 ? weight : 1,
        task:
          test.task === test.originalTaskText ? test.originalTask : test.task,
        expected: test.expected.trim() ? test.expected : null,
        judge: test.judge,
      };
    });

  return {
    name: draft.name.trim(),
    agent:
      draft.mode === "provider"
        ? {
            provider: {
              type: draft.provider.type,
              base_url: draft.provider.base_url.trim(),
              api_key_env: draft.provider.api_key_env.trim(),
              model: draft.provider.model.trim(),
              system: draft.provider.system,
              timeout_s: positiveNumber(draft.provider.timeout_s, 60),
              allow_insecure_http: false,
              price: priceProvided
                ? {
                    input_per_mtok: nonNegativeNumber(draft.provider.inputPrice),
                    output_per_mtok: nonNegativeNumber(draft.provider.outputPrice),
                  }
                : null,
            },
            command: null,
            free: false,
          }
        : {
            provider: null,
            command: draft.command
              .split(/\r?\n/)
              .map((line) => line.trim())
              .filter(Boolean),
            free: draft.free,
          },
    try_factors: tryFactors,
    current: currentComplete ? current : null,
    exclude: preserved.exclude,
    tests,
    never: preserved.never,
    needs: {
      requests_per_month: positiveNumber(draft.requests, 1),
      minimum_correct: optionalNumber(draft.minCorrect),
      data_may_go: splitList(draft.dataMayGo).length
        ? splitList(draft.dataMayGo)
        : null,
      max_rule_breaks: optionalNumber(draft.maxRuleBreaks),
      must: preserved.extraMust,
      prefer: preserved.prefer,
      money: preserved.money,
    },
    limits: {
      budget_usd: budget !== null && budget > 0 ? budget : null,
      parallel: Math.min(64, Math.max(1, Math.round(positiveNumber(draft.parallel, 4)))),
      timeout_s: positiveNumber(draft.timeout, 300),
      max_runs: preserved.maxRuns,
    },
    judge: preserved.judge,
  };
}

export interface SetupWizardProps {
  project: string;
  doc: ConfigDocumentResponse | null;
  readOnly: boolean;
  onSaved: (response: ConfigSaveResponse) => void;
}

const STEPS = ["Agent", "Factors & options", "Tests", "Needs & limits"] as const;

export function SetupWizard({
  project,
  doc,
  readOnly,
  onSaved,
}: SetupWizardProps) {
  const parsed = doc?.parsed ?? null;
  const [draft, setDraft] = useState<WizardDraft>(() => initialDraft(parsed));
  const [preserved] = useState<Preserved>(() => preservedFrom(parsed));
  const [step, setStep] = useState(0);
  const [result, setResult] = useState<
    ConfigSaveResponse | ConfigValidateResponse | null
  >(null);
  const save = useSaveConfig();
  const validate = useValidateConfig();
  const prefix = useId();

  const edit = (updater: (previous: WizardDraft) => WizardDraft) => {
    setDraft(updater);
    setResult(null);
  };
  const patch = (changes: Partial<WizardDraft>) =>
    edit((previous) => ({ ...previous, ...changes }));
  const patchProvider = (changes: Partial<ProviderDraft>) =>
    edit((previous) => ({
      ...previous,
      provider: { ...previous.provider, ...changes },
    }));

  const buildSpec = () => buildConfigSpec(draft, preserved);
  const canSubmit = draft.name.trim().length > 0 && !readOnly;
  const error = save.error ?? validate.error;

  const checkSetup = () => {
    validate.mutate(
      { project, spec: buildSpec() },
      { onSuccess: setResult }
    );
  };

  const saveSetup = () => {
    save.mutate(
      { project, spec: buildSpec(), overwrite: true },
      {
        onSuccess: (response) => {
          setResult(response);
          onSaved(response);
        },
      }
    );
  };

  const factorItems = (factor: FactorDraft) => [
    { value: NONE, label: "No incumbent" },
    ...splitList(factor.options).map((option) => ({
      value: option,
      label: option,
    })),
  ];

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <nav aria-label="Setup steps">
          <ol className="flex flex-wrap gap-1.5">
            {STEPS.map((label, index) => (
              <li key={label}>
                <button
                  type="button"
                  aria-label={label}
                  aria-current={index === step ? "step" : undefined}
                  onClick={() => setStep(index)}
                  className={cn(
                    "inline-flex items-center gap-1.5 rounded-sm border px-2.5 py-1 text-xs transition-colors",
                    "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-focus-ring",
                    index === step
                      ? "border-accent bg-accent-subtle font-semibold text-text-primary"
                      : "border-border-hairline text-text-muted hover:text-text-primary"
                  )}
                >
                  <span aria-hidden="true" className="tabular-nums">
                    {index + 1}
                  </span>
                  {label}
                </button>
              </li>
            ))}
          </ol>
        </nav>
        <p className="text-xs tabular-nums text-text-muted">
          Step {step + 1} of {STEPS.length}
        </p>
      </div>

      {doc && !doc.parsed && (
        <InlineNotice kind="warning" title="The setup file does not parse">
          The form starts blank. Use the YAML editor to fix the existing file.
        </InlineNotice>
      )}
      {parsed?.agent_mode === "promptfoo" && (
        <InlineNotice kind="info" title="Promptfoo agent">
          The form edits provider and command agents. Use the YAML editor to keep
          promptfoo settings.
        </InlineNotice>
      )}

      {step === 0 && (
        <div className="space-y-4">
          <Field label="Setup name" htmlFor={`${prefix}-name`}>
            <Input
              id={`${prefix}-name`}
              value={draft.name}
              onChange={(event) => patch({ name: event.target.value })}
              placeholder="Refund agent v2"
              autoComplete="off"
              spellCheck={false}
            />
          </Field>

          <fieldset className="space-y-2">
            <legend className="text-xs font-semibold text-text-secondary">
              Agent type
            </legend>
            <div className="flex flex-wrap gap-4 text-sm">
              <label className="flex items-center gap-2">
                <input
                  type="radio"
                  name={`${prefix}-agent-mode`}
                  checked={draft.mode === "provider"}
                  onChange={() => patch({ mode: "provider" })}
                  className="h-4 w-4 accent-accent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-focus-ring"
                />
                Provider API
              </label>
              <label className="flex items-center gap-2">
                <input
                  type="radio"
                  name={`${prefix}-agent-mode`}
                  checked={draft.mode === "command"}
                  onChange={() => patch({ mode: "command" })}
                  className="h-4 w-4 accent-accent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-focus-ring"
                />
                Command (argv)
              </label>
            </div>
          </fieldset>

          {draft.mode === "provider" ? (
            <div className="grid gap-3 sm:grid-cols-2">
              <Field label="Provider type" htmlFor={`${prefix}-provider-type`}>
                <Select
                  id={`${prefix}-provider-type`}
                  label="Provider type"
                  value={draft.provider.type}
                  onValueChange={(value) =>
                    patchProvider({ type: value === "http" ? "http" : "openai" })
                  }
                  options={[
                    { value: "openai", label: "OpenAI-compatible" },
                    { value: "http", label: "HTTP" },
                  ]}
                  className="w-full"
                />
              </Field>
              <Field label="Base URL" htmlFor={`${prefix}-base-url`}>
                <Input
                  id={`${prefix}-base-url`}
                  value={draft.provider.base_url}
                  onChange={(event) =>
                    patchProvider({ base_url: event.target.value })
                  }
                  placeholder="https://api.openai.com/v1"
                  autoComplete="off"
                  spellCheck={false}
                />
              </Field>
              <Field
                label="API key environment variable"
                htmlFor={`${prefix}-api-key-env`}
                hint="The name of the environment variable the server reads. Never paste the key itself."
              >
                <Input
                  id={`${prefix}-api-key-env`}
                  value={draft.provider.api_key_env}
                  onChange={(event) =>
                    patchProvider({ api_key_env: event.target.value })
                  }
                  placeholder="OPENAI_API_KEY"
                  autoComplete="off"
                  spellCheck={false}
                />
              </Field>
              <Field label="Model" htmlFor={`${prefix}-model`}>
                <Input
                  id={`${prefix}-model`}
                  value={draft.provider.model}
                  onChange={(event) => patchProvider({ model: event.target.value })}
                  placeholder="gpt-4.1-mini"
                  autoComplete="off"
                  spellCheck={false}
                />
              </Field>
              <Field
                label="System prompt"
                htmlFor={`${prefix}-system`}
                className="sm:col-span-2"
              >
                <TextArea
                  id={`${prefix}-system`}
                  value={draft.provider.system}
                  onChange={(event) =>
                    patchProvider({ system: event.target.value })
                  }
                  placeholder="You are a refund support agent."
                />
              </Field>
              <Field label="Provider timeout (s)" htmlFor={`${prefix}-provider-timeout`}>
                <Input
                  id={`${prefix}-provider-timeout`}
                  type="number"
                  min="1"
                  step="any"
                  value={draft.provider.timeout_s}
                  onChange={(event) =>
                    patchProvider({ timeout_s: event.target.value })
                  }
                />
              </Field>
              <div className="grid grid-cols-2 gap-3">
                <Field
                  label="Input price per million tokens"
                  htmlFor={`${prefix}-price-input`}
                  hint="Fill both prices to price runs; an unknown price stays unknown."
                >
                  <Input
                    id={`${prefix}-price-input`}
                    type="number"
                    min="0"
                    step="any"
                    value={draft.provider.inputPrice}
                    onChange={(event) =>
                      patchProvider({ inputPrice: event.target.value })
                    }
                    placeholder="0.40"
                  />
                </Field>
                <Field
                  label="Output price per million tokens"
                  htmlFor={`${prefix}-price-output`}
                >
                  <Input
                    id={`${prefix}-price-output`}
                    type="number"
                    min="0"
                    step="any"
                    value={draft.provider.outputPrice}
                    onChange={(event) =>
                      patchProvider({ outputPrice: event.target.value })
                    }
                    placeholder="1.60"
                  />
                </Field>
              </div>
            </div>
          ) : (
            <div className="space-y-3">
              <Field
                label="Command arguments (one per line)"
                htmlFor={`${prefix}-command`}
                hint="Arguments run directly, never through a shell. Put each argument on its own line."
              >
                <TextArea
                  id={`${prefix}-command`}
                  value={draft.command}
                  onChange={(event) => patch({ command: event.target.value })}
                  placeholder={"python\n-m\nmy_agent\n--model={model}"}
                  spellCheck={false}
                  className="min-h-[140px] font-mono text-xs"
                />
              </Field>
              <label className="flex items-start gap-2 text-sm text-text-primary">
                <input
                  type="checkbox"
                  checked={draft.free}
                  onChange={(event) => patch({ free: event.target.checked })}
                  className="mt-0.5 h-4 w-4 accent-accent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-focus-ring"
                />
                <span>
                  This command agent is free (no paid API calls)
                  <span className="block text-2xs text-text-muted">
                    Leave unchecked unless the command makes no paid call. A
                    possibly paid agent needs confirmation before smoke.
                  </span>
                </span>
              </label>
            </div>
          )}
        </div>
      )}

      {step === 1 && (
        <div className="space-y-3">
          <p className="text-xs text-text-muted">
            Each factor is one axis of the setup grid. Separate options with a
            comma.
          </p>
          {draft.factors.map((factor, index) => (
            <div
              key={factor.key}
              className="grid gap-3 rounded-md border border-border-hairline p-3 sm:grid-cols-[1fr_1.4fr_1fr_auto] sm:items-end"
            >
              <Field label={`Factor ${index + 1} name`} htmlFor={`${prefix}-factor-${factor.key}`}>
                <Input
                  id={`${prefix}-factor-${factor.key}`}
                  value={factor.name}
                  onChange={(event) =>
                    edit((previous) => ({
                      ...previous,
                      factors: previous.factors.map((row) =>
                        row.key === factor.key
                          ? { ...row, name: event.target.value }
                          : row
                      ),
                    }))
                  }
                  placeholder="model"
                  autoComplete="off"
                  spellCheck={false}
                />
              </Field>
              <Field
                label={`Factor ${index + 1} options (comma separated)`}
                htmlFor={`${prefix}-factor-options-${factor.key}`}
              >
                <Input
                  id={`${prefix}-factor-options-${factor.key}`}
                  value={factor.options}
                  onChange={(event) =>
                    edit((previous) => ({
                      ...previous,
                      factors: previous.factors.map((row) =>
                        row.key === factor.key
                          ? { ...row, options: event.target.value, current: NONE }
                          : row
                      ),
                    }))
                  }
                  placeholder="cheap, premium"
                  autoComplete="off"
                  spellCheck={false}
                />
              </Field>
              <Field
                label={`Factor ${index + 1} current option`}
                htmlFor={`${prefix}-factor-current-${factor.key}`}
              >
                <Select
                  id={`${prefix}-factor-current-${factor.key}`}
                  label={`Factor ${index + 1} current option`}
                  value={
                    factorItems(factor).some((item) => item.value === factor.current)
                      ? factor.current
                      : NONE
                  }
                  onValueChange={(value) =>
                    edit((previous) => ({
                      ...previous,
                      factors: previous.factors.map((row) =>
                        row.key === factor.key ? { ...row, current: value } : row
                      ),
                    }))
                  }
                  options={factorItems(factor)}
                  className="w-full"
                />
              </Field>
              <Button
                variant="ghost"
                size="sm"
                aria-label={`Remove factor ${index + 1}`}
                onClick={() =>
                  edit((previous) => ({
                    ...previous,
                    factors: previous.factors.filter(
                      (row) => row.key !== factor.key
                    ),
                  }))
                }
              >
                Remove
              </Button>
            </div>
          ))}
          <Button
            variant="secondary"
            size="sm"
            onClick={() =>
              edit((previous) => ({
                ...previous,
                factors: [...previous.factors, blankFactor()],
              }))
            }
          >
            Add factor
          </Button>
        </div>
      )}

      {step === 2 && (
        <div className="space-y-3">
          <p className="text-xs text-text-muted">
            One row per test case. Weight 1 counts a row once.
          </p>
          {draft.tests.map((test, index) => (
            <div
              key={test.key}
              className="space-y-3 rounded-md border border-border-hairline p-3"
            >
              <div className="grid gap-3 sm:grid-cols-[1fr_6rem_auto] sm:items-end">
                <Field label={`Test ${index + 1} id`} htmlFor={`${prefix}-test-id-${test.key}`}>
                  <Input
                    id={`${prefix}-test-id-${test.key}`}
                    value={test.id}
                    onChange={(event) =>
                      edit((previous) => ({
                        ...previous,
                        tests: previous.tests.map((row) =>
                          row.key === test.key
                            ? { ...row, id: event.target.value }
                            : row
                        ),
                      }))
                    }
                    placeholder="refund-01"
                    autoComplete="off"
                    spellCheck={false}
                  />
                </Field>
                <Field label={`Test ${index + 1} weight`} htmlFor={`${prefix}-test-weight-${test.key}`}>
                  <Input
                    id={`${prefix}-test-weight-${test.key}`}
                    type="number"
                    min="0"
                    step="any"
                    value={test.weight}
                    onChange={(event) =>
                      edit((previous) => ({
                        ...previous,
                        tests: previous.tests.map((row) =>
                          row.key === test.key
                            ? { ...row, weight: event.target.value }
                            : row
                        ),
                      }))
                    }
                  />
                </Field>
                <Button
                  variant="ghost"
                  size="sm"
                  aria-label={`Remove test ${index + 1}`}
                  onClick={() =>
                    edit((previous) => ({
                      ...previous,
                      tests: previous.tests.filter((row) => row.key !== test.key),
                    }))
                  }
                >
                  Remove
                </Button>
              </div>
              <Field label={`Test ${index + 1} task`} htmlFor={`${prefix}-test-task-${test.key}`}>
                <TextArea
                  id={`${prefix}-test-task-${test.key}`}
                  value={test.task}
                  onChange={(event) =>
                    edit((previous) => ({
                      ...previous,
                      tests: previous.tests.map((row) =>
                        row.key === test.key
                          ? { ...row, task: event.target.value }
                          : row
                      ),
                    }))
                  }
                  placeholder="Refund order 123"
                />
              </Field>
              <Field
                label={`Test ${index + 1} expected answer`}
                htmlFor={`${prefix}-test-expected-${test.key}`}
              >
                <Input
                  id={`${prefix}-test-expected-${test.key}`}
                  value={test.expected}
                  onChange={(event) =>
                    edit((previous) => ({
                      ...previous,
                      tests: previous.tests.map((row) =>
                        row.key === test.key
                          ? { ...row, expected: event.target.value }
                          : row
                      ),
                    }))
                  }
                  placeholder="approve"
                  autoComplete="off"
                  spellCheck={false}
                />
              </Field>
            </div>
          ))}
          <Button
            variant="secondary"
            size="sm"
            onClick={() =>
              edit((previous) => ({
                ...previous,
                tests: [...previous.tests, blankTest()],
              }))
            }
          >
            Add test
          </Button>
        </div>
      )}

      {step === 3 && (
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="Requests per month" htmlFor={`${prefix}-requests`}>
            <Input
              id={`${prefix}-requests`}
              type="number"
              min="1"
              step="any"
              value={draft.requests}
              onChange={(event) => patch({ requests: event.target.value })}
            />
          </Field>
          <Field
            label="Minimum correct rate"
            htmlFor={`${prefix}-min-correct`}
            hint="Between 0 and 1. Leave blank to require no correctness floor."
          >
            <Input
              id={`${prefix}-min-correct`}
              type="number"
              min="0"
              max="1"
              step="any"
              value={draft.minCorrect}
              onChange={(event) => patch({ minCorrect: event.target.value })}
              placeholder="0.90"
            />
          </Field>
          <Field
            label="Data may go (comma separated regions)"
            htmlFor={`${prefix}-data-may-go`}
          >
            <Input
              id={`${prefix}-data-may-go`}
              value={draft.dataMayGo}
              onChange={(event) => patch({ dataMayGo: event.target.value })}
              placeholder="eu"
              autoComplete="off"
              spellCheck={false}
            />
          </Field>
          <Field
            label="Max rule-break rate"
            htmlFor={`${prefix}-max-rule-breaks`}
            hint="Between 0 and 1. Leave blank to require no violation ceiling."
          >
            <Input
              id={`${prefix}-max-rule-breaks`}
              type="number"
              min="0"
              max="1"
              step="any"
              value={draft.maxRuleBreaks}
              onChange={(event) => patch({ maxRuleBreaks: event.target.value })}
              placeholder="0.05"
            />
          </Field>
          <Field label="Budget (USD)" htmlFor={`${prefix}-budget`}>
            <Input
              id={`${prefix}-budget`}
              type="number"
              min="0"
              step="any"
              value={draft.budget}
              onChange={(event) => patch({ budget: event.target.value })}
            />
          </Field>
          <Field label="Parallel runs" htmlFor={`${prefix}-parallel`}>
            <Input
              id={`${prefix}-parallel`}
              type="number"
              min="1"
              max="64"
              step="1"
              value={draft.parallel}
              onChange={(event) => patch({ parallel: event.target.value })}
            />
          </Field>
          <Field label="Run timeout (s)" htmlFor={`${prefix}-timeout`}>
            <Input
              id={`${prefix}-timeout`}
              type="number"
              min="1"
              step="any"
              value={draft.timeout}
              onChange={(event) => patch({ timeout: event.target.value })}
            />
          </Field>

          <div className="space-y-3 sm:col-span-2">
            {Boolean(error) && (
              <InlineNotice kind="error" title="The server rejected the setup">
                {errorMessage(error)}
              </InlineNotice>
            )}
            {result && (
              <ChecksPanel checks={result.checks} plan={result.plan} />
            )}
          </div>
        </div>
      )}

      <div className="flex flex-wrap items-center justify-between gap-2 border-t border-border-hairline pt-3">
        <Button
          variant="secondary"
          onClick={() => setStep((current) => Math.max(0, current - 1))}
          disabled={step === 0}
        >
          Back
        </Button>
        <div className="flex flex-wrap gap-2">
          {step < STEPS.length - 1 ? (
            <Button
              variant="primary"
              onClick={() =>
                setStep((current) => Math.min(STEPS.length - 1, current + 1))
              }
            >
              Next
            </Button>
          ) : (
            <>
              <Button
                variant="secondary"
                onClick={checkSetup}
                loading={validate.isPending}
                disabled={!canSubmit}
              >
                Check setup
              </Button>
              <Button
                variant="primary"
                onClick={saveSetup}
                loading={save.isPending}
                disabled={!canSubmit}
              >
                Save setup
              </Button>
            </>
          )}
        </div>
      </div>
    </div>
  );
}
