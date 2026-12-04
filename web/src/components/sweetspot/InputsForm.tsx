import React, { useEffect, useState } from "react";
import { RotateCcw } from "lucide-react";
import { sameFact, type FactValue } from "../../lib/sweetspot";
import type { FactMust, Inputs, PolicyFilters } from "./types";
import { INR_PER_USD } from "./format";
import { cn } from "../../lib/cn";

interface InputsFormProps {
  inputs: Inputs;
  onChange: (inputs: Inputs) => void;
  currency: "USD" | "INR";
  availableFacts: Record<string, string[]>;
  policyFilters: PolicyFilters;
  onPolicyFilterChange: (next: PolicyFilters) => void;
  /** The typed value a fact's label stands for (true for "true", 4 for "4"). */
  factValue: (fact: string, label: string) => FactValue;
  onReset: () => void;
  onMoneyErrorChange?: (hasError: boolean) => void;
  resetVersion?: number;
}

type FieldKey =
  | "volume"
  | "valuePerSuccess"
  | "costPerFailure"
  | "costPerViolation"
  | "maxMonthlyCost"
  | "maxLatencyP95"
  | "minCorrectness";

interface FieldSpec {
  key: FieldKey;
  name: string;
  label: string;
  money?: boolean;
  suffix?: string;
  min: number;
  max?: number;
  step: string;
  integer?: boolean;
  optionalCap?: boolean;
  allowInitiallyUnset?: boolean;
  placeholder?: string;
}

const DEMAND_FIELDS: FieldSpec[] = [
  {
    key: "volume",
    name: "volume",
    label: "Tasks per month",
    suffix: "tasks/mo",
    min: 1,
    step: "1",
    integer: true,
  },
  {
    key: "valuePerSuccess",
    name: "value_per_success",
    label: "Correct task value",
    money: true,
    min: 0,
    step: "any",
  },
  {
    key: "costPerFailure",
    name: "cost_per_failure",
    label: "Failed task cost",
    money: true,
    min: 0,
    step: "any",
  },
  {
    key: "costPerViolation",
    name: "cost_per_violation",
    label: "Rule-break cost",
    money: true,
    min: 0,
    step: "any",
  },
];

const LIMIT_FIELDS: FieldSpec[] = [
  {
    key: "maxMonthlyCost",
    name: "max_monthly_cost",
    label: "Spend cap (optional)",
    money: true,
    min: 0,
    step: "any",
    optionalCap: true,
    allowInitiallyUnset: true,
    placeholder: "No cap",
  },
  {
    key: "maxLatencyP95",
    name: "max_latency_p95",
    label: "Max p95 latency",
    suffix: "s",
    min: 0,
    step: "any",
    allowInitiallyUnset: true,
    placeholder: "No limit",
  },
  {
    key: "minCorrectness",
    name: "min_correctness",
    label: "Min correctness",
    suffix: "%",
    min: 0,
    max: 100,
    step: "any",
    allowInitiallyUnset: true,
    placeholder: "No limit",
  },
];

function readFieldValue(inputs: Inputs, key: FieldKey): number | null | undefined {
  switch (key) {
    case "volume":
      return inputs.volume;
    case "valuePerSuccess":
      return inputs.money.valuePerSuccess;
    case "costPerFailure":
      return inputs.money.costPerFailure;
    case "costPerViolation":
      return inputs.money.costPerViolation;
    case "maxMonthlyCost":
      return inputs.limits.maxMonthlyCost;
    case "maxLatencyP95":
      return inputs.limits.maxLatencyP95;
    case "minCorrectness":
      return inputs.limits.minCorrectness == null
        ? undefined
        : inputs.limits.minCorrectness * 100;
  }
}

function formatInputNumber(val: number | null | undefined, mult: number): string {
  if (val == null || !Number.isFinite(val)) return "";
  return String(Number((val * mult).toFixed(6)));
}

function isPolicySingletonFact(fact: string, values: string[]): boolean {
  if (fact === "upstream_residency") return true;
  if (fact === "residency" && values.length === 1 && values[0] === "global") return true;
  if (fact === "licence" && values.length === 1 && values[0] === "proprietary") return true;
  return false;
}

interface NumberFieldRowProps {
  spec: FieldSpec;
  appliedValue: number | null | undefined;
  currencySymbol: string;
  rate: number;
  resetVersion: number;
  error: string | undefined;
  onErrorChange: (key: FieldKey, message: string | undefined) => void;
  onApply: (key: FieldKey, rawNumber: number | undefined) => void;
}

function NumberFieldRow({
  spec,
  appliedValue,
  currencySymbol,
  rate,
  resetVersion,
  error,
  onErrorChange,
  onApply,
}: NumberFieldRowProps) {
  const mult = spec.money ? rate : 1;
  const formattedApplied = formatInputNumber(appliedValue, mult);
  const [draft, setDraft] = useState(formattedApplied);

  useEffect(() => {
    setDraft(formattedApplied);
    onErrorChange(spec.key, undefined);
    // Sync only on reset, currency switch, or external applied change.
  }, [resetVersion, rate, formattedApplied]);

  const inputId = `number-${spec.key}`;
  const unitId = `${inputId}-unit`;
  const errorId = `${inputId}-error`;
  const affix = spec.money ? currencySymbol : spec.suffix ?? "";

  const validateAndCommit = () => {
    const trimmed = draft.trim();
    if (trimmed === "") {
      if (spec.allowInitiallyUnset && appliedValue == null) {
        onErrorChange(spec.key, undefined);
        return;
      }
      onErrorChange(
        spec.key,
        spec.min >= 1 ? "Enter a whole number of 1 or more." : "Enter a number of 0 or more."
      );
      return;
    }

    const parsed = Number(trimmed);
    if (!Number.isFinite(parsed) || parsed < spec.min) {
      onErrorChange(
        spec.key,
        spec.min >= 1 ? "Enter a whole number of 1 or more." : "Enter a number of 0 or more."
      );
      return;
    }
    if (spec.max !== undefined && parsed > spec.max) {
      onErrorChange(spec.key, `Enter ${spec.max}% or less.`);
      return;
    }
    if (spec.integer && !Number.isInteger(parsed)) {
      onErrorChange(spec.key, "Enter a whole number.");
      return;
    }

    onErrorChange(spec.key, undefined);
    if (trimmed === formattedApplied) return;
    const stored = spec.key === "minCorrectness" ? parsed / 100 : parsed / mult;
    onApply(spec.key, stored);
  };

  return (
    <div className="my-3 first:mt-2.5">
      <div className="mb-1 flex items-center justify-between gap-2">
        <label
          htmlFor={inputId}
          className="text-[12px] font-medium text-text-primary cursor-pointer"
        >
          {spec.label}
        </label>
        {spec.optionalCap && (
          <button
            type="button"
            onClick={() => {
              setDraft("");
              onErrorChange(spec.key, undefined);
              onApply(spec.key, undefined);
            }}
            className="text-[11px] font-medium text-accent underline underline-offset-2 hover:opacity-80 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-focus-ring rounded-xs cursor-pointer"
          >
            Remove cap
          </button>
        )}
      </div>

      <div
        className={cn(
          "flex w-full items-center gap-2 rounded-[5px] border bg-surface-raised px-3 text-[12px] text-text-muted",
          "focus-within:outline-2 focus-within:outline-focus-ring focus-within:outline-offset-2",
          error ? "border-status-failed-border" : "border-border-hairline"
        )}
      >
        {spec.money && (
          <span id={unitId} className="select-none shrink-0 font-mono text-[12px]">
            {affix}
          </span>
        )}
        <input
          id={inputId}
          name={spec.name}
          type="number"
          min={spec.min}
          max={spec.max}
          step={spec.step}
          autoComplete="off"
          placeholder={
            appliedValue == null && spec.placeholder ? spec.placeholder : undefined
          }
          aria-invalid={error ? "true" : undefined}
          aria-describedby={error ? `${unitId} ${errorId}` : unitId}
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          onBlur={validateAndCommit}
          onKeyDown={(e) => {
            if (e.key === "Enter") {
              e.preventDefault();
              validateAndCommit();
            }
          }}
          className="h-[42px] min-w-0 flex-1 border-0 bg-transparent text-right font-mono text-[13px] tabular-nums text-text-primary placeholder:text-text-muted focus:outline-none [appearance:textfield] [&::-webkit-inner-spin-button]:appearance-none [&::-webkit-outer-spin-button]:appearance-none"
        />
        {!spec.money && spec.suffix && (
          <span id={unitId} className="select-none shrink-0 text-[12px]">
            {affix}
          </span>
        )}
      </div>

      <p
        id={errorId}
        data-testid={`error-${spec.key}`}
        aria-live="polite"
        className={cn(
          "text-[11px] font-medium text-status-failed-text",
          error ? "mt-1" : "sr-only"
        )}
      >
        {error ?? ""}
      </p>
    </div>
  );
}

function PolicySwitchRow({
  id,
  label,
  checked,
  onChange,
}: {
  id: string;
  label: string;
  checked: boolean;
  onChange: (checked: boolean) => void;
}) {
  return (
    <label
      htmlFor={id}
      className="mt-2.5 flex cursor-pointer items-center justify-between gap-2 text-[12px] text-text-primary"
    >
      <span>{label}</span>
      <input
        id={id}
        type="checkbox"
        role="switch"
        aria-checked={checked}
        checked={checked}
        onChange={(e) => onChange(e.target.checked)}
        className={cn(
          "relative h-4 w-[27px] shrink-0 cursor-pointer appearance-none rounded-[10px] border transition-colors duration-150",
          "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-focus-ring focus-visible:ring-offset-1",
          "before:absolute before:top-[2px] before:left-[2px] before:h-2.5 before:w-2.5 before:rounded-full before:transition-transform before:duration-150 before:content-['']",
          checked
            ? "border-accent bg-accent before:translate-x-[11px] before:bg-surface"
            : "border-text-muted bg-surface-raised before:bg-text-muted"
        )}
      />
    </label>
  );
}

export function InputsForm({
  inputs,
  onChange,
  currency,
  availableFacts,
  policyFilters,
  onPolicyFilterChange,
  factValue,
  onReset,
  onMoneyErrorChange,
  resetVersion = 0,
}: InputsFormProps) {
  const currencySymbol = currency === "INR" ? "₹" : "$";
  const rate = currency === "INR" ? INR_PER_USD : 1;
  const [errors, setErrors] = useState<Partial<Record<FieldKey, string>>>({});

  const handleErrorChange = (key: FieldKey, message: string | undefined) => {
    setErrors((prev) => {
      if (prev[key] === message) return prev;
      const next = { ...prev };
      if (message) next[key] = message;
      else delete next[key];
      const hasMoneyError = Boolean(
        next.valuePerSuccess || next.costPerFailure || next.costPerViolation
      );
      onMoneyErrorChange?.(hasMoneyError);
      return next;
    });
  };

  const handleApply = (key: FieldKey, value: number | undefined) => {
    switch (key) {
      case "volume":
        if (value !== undefined) onChange({ ...inputs, volume: value });
        break;
      case "valuePerSuccess":
      case "costPerFailure":
      case "costPerViolation":
        if (value !== undefined) {
          onChange({ ...inputs, money: { ...inputs.money, [key]: value } });
        }
        break;
      case "maxMonthlyCost":
      case "maxLatencyP95":
      case "minCorrectness":
        onChange({
          ...inputs,
          limits: { ...inputs.limits, [key]: value },
        });
        break;
    }
  };

  const handleFactToggle = (fact: string, label: string, checked: boolean) => {
    const value = factValue(fact, label);
    const existing = inputs.factMusts.find((f) => f.fact === fact);
    let newFactMusts: FactMust[];
    if (!existing) {
      newFactMusts = checked
        ? [...inputs.factMusts, { fact, allowed: [value] }]
        : inputs.factMusts;
    } else {
      const allowed = checked
        ? existing.allowed.some((v) => sameFact(v, value))
          ? existing.allowed
          : [...existing.allowed, value]
        : existing.allowed.filter((v) => !sameFact(v, value));

      if (allowed.length === 0) {
        newFactMusts = inputs.factMusts.filter((f) => f.fact !== fact);
      } else {
        // Explicit checkbox edits replace any prior `not_in` (`forbidden`) rule with `in`.
        newFactMusts = inputs.factMusts.map((f) =>
          f.fact === fact ? { fact, allowed } : f
        );
      }
    }
    onChange({ ...inputs, factMusts: newFactMusts });
  };

  const extraFacts = Object.entries(availableFacts).filter(
    ([fact, values]) => !isPolicySingletonFact(fact, values)
  );

  return (
    <section
      data-testid="inputs-panel"
      aria-labelledby="assumptions-title"
      className="rounded-[10px] border border-border-hairline bg-surface shadow-xs"
    >
      <div className="flex items-center justify-between gap-2 border-b border-border-hairline px-[17px] py-[14px]">
        <h2
          id="assumptions-title"
          className="text-[17px] font-semibold tracking-tight text-text-primary"
        >
          Assumptions
        </h2>
        <button
          type="button"
          onClick={onReset}
          aria-label="Reset to run demand"
          title="Reset to run demand"
          className="inline-flex h-7 w-7 items-center justify-center rounded-[5px] text-text-muted hover:bg-surface-raised hover:text-text-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-focus-ring transition-colors duration-150 cursor-pointer"
        >
          <RotateCcw className="h-4 w-4" aria-hidden="true" />
        </button>
      </div>

      <div className="px-[17px] py-4">
        <div className="text-[10px] font-semibold uppercase tracking-[0.085em] text-text-muted">
          Demand &amp; value
        </div>
        <div>
          {DEMAND_FIELDS.map((spec) => (
            <NumberFieldRow
              key={spec.key}
              spec={spec}
              appliedValue={readFieldValue(inputs, spec.key)}
              currencySymbol={currencySymbol}
              rate={rate}
              resetVersion={resetVersion}
              error={errors[spec.key]}
              onErrorChange={handleErrorChange}
              onApply={handleApply}
            />
          ))}
        </div>

        <div className="mt-[18px] mb-[13px] border-t border-border-hairline" />

        <div className="text-[10px] font-semibold uppercase tracking-[0.085em] text-text-muted">
          Operating limits
        </div>
        <div>
          {LIMIT_FIELDS.map((spec) => (
            <NumberFieldRow
              key={spec.key}
              spec={spec}
              appliedValue={readFieldValue(inputs, spec.key)}
              currencySymbol={currencySymbol}
              rate={rate}
              resetVersion={resetVersion}
              error={errors[spec.key]}
              onErrorChange={handleErrorChange}
              onApply={handleApply}
            />
          ))}
        </div>

        <div className="mt-[18px] mb-[13px] border-t border-border-hairline" />

        <div className="text-[10px] font-semibold uppercase tracking-[0.085em] text-text-muted">
          Policy filters
        </div>
        <PolicySwitchRow
          id="us-only"
          label="US upstream region only"
          checked={policyFilters.usUpstreamOnly}
          onChange={(checked) =>
            onPolicyFilterChange({ ...policyFilters, usUpstreamOnly: checked })
          }
        />
        <PolicySwitchRow
          id="open-only"
          label="Open licence only"
          checked={policyFilters.openLicenceOnly}
          onChange={(checked) =>
            onPolicyFilterChange({ ...policyFilters, openLicenceOnly: checked })
          }
        />
        <PolicySwitchRow
          id="proven-only"
          label="Require proven musts"
          checked={policyFilters.requireProvenMusts}
          onChange={(checked) =>
            onPolicyFilterChange({ ...policyFilters, requireProvenMusts: checked })
          }
        />

        {extraFacts.length > 0 && (
          <>
            <div className="mt-[18px] mb-[13px] border-t border-border-hairline" />
            <div className="text-[10px] font-semibold uppercase tracking-[0.085em] text-text-muted">
              Fact rules
            </div>
            <div className="mt-2.5 space-y-2.5">
              {extraFacts.map(([fact, values]) => {
                const existingMust = inputs.factMusts.find((f) => f.fact === fact);
                return (
                  <div key={fact} className="space-y-1">
                    <span className="block break-all text-[11px] font-semibold text-text-primary">
                      {fact}
                    </span>
                    <div className="flex flex-wrap gap-1.5">
                      {values.map((val) => {
                        const isAllowed = existingMust
                          ? existingMust.allowed.some((v) =>
                              sameFact(v, factValue(fact, val))
                            )
                          : false;
                        return (
                          <label
                            key={val}
                            className="inline-flex max-w-full cursor-pointer items-center gap-1.5 rounded-sm border border-border-hairline bg-surface-raised px-2 py-1 text-[11px] text-text-secondary hover:text-text-primary"
                          >
                            <input
                              type="checkbox"
                              aria-label={`${fact}: ${val}`}
                              checked={isAllowed}
                              onChange={(e) =>
                                handleFactToggle(fact, val, e.target.checked)
                              }
                              className="h-3.5 w-3.5 shrink-0 rounded-xs accent-accent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-focus-ring"
                            />
                            <span className="min-w-0 break-all font-mono">{val}</span>
                          </label>
                        );
                      })}
                    </div>
                  </div>
                );
              })}
            </div>
          </>
        )}
      </div>
    </section>
  );
}
