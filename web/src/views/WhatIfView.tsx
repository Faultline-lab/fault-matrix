import React, { useEffect, useMemo, useRef, useState } from "react";
import { Plus, Trash2 } from "lucide-react";
import { readDemand, recommendationCase } from "../lib/recommendation";
import { metricLabel } from "../lib/labels";
import { rateLimitLabel } from "../lib/wording";
import { useResults } from "../api/queries";
import {
  useReRank,
  useStoredLeaderboard,
  type RankResponse,
} from "../api/whatIfQueries";
import {
  formFromDemand,
  demandFromForm,
  fieldIdForPath,
  isRateNeed,
  metricMustText,
  type FormState,
  type FormMetricMust,
  type FormPreferItem,
} from "../lib/demandForm";
import { ApiError } from "../api/client";
import { ErrorMessage } from "../components/ErrorMessage";
import { useTitle } from "../lib/useTitle";
import { Button } from "../components/ui/button";
import { PageHeader } from "../components/ui/page-header";
import { Section } from "../components/ui/panel";
import { InlineNotice } from "../components/ui/inline-notice";
import { LoadingState } from "../components/ui/skeleton";
import { ErrorState } from "../components/ui/error-state";
import { ChoiceField, TextField } from "../components/whatif/fields";
import { RankResult } from "../components/whatif/RankResult";
import { WHAT_IF_COMMAND, WHAT_IF_LABEL } from "../components/whatif/text";

export { WHAT_IF_COMMAND, WHAT_IF_LABEL };

/** Download a demand file; the anchor and object URL are cleaned up on every path. */
export function downloadDemandJson(jsonStr: string) {
  const blob = new Blob([jsonStr], { type: "application/json" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  try {
    a.href = url;
    a.download = "demand.json";
    document.body.appendChild(a);
    a.click();
  } finally {
    a.remove();
    URL.revokeObjectURL(url);
  }
}

export function WhatIfView() {
  useTitle("What-if Analysis");

  const resultsQuery = useResults();
  const storedLeaderboardQuery = useStoredLeaderboard();
  const reRank = useReRank();

  const [formState, setFormState] = useState<FormState | null>(null);
  const [wasCancelled, setWasCancelled] = useState(false);
  const [focusAfterMove, setFocusAfterMove] = useState<{
    id: string;
    move: "up" | "down";
  } | null>(null);
  const [focusAfterRemove, setFocusAfterRemove] = useState<{
    kind: "must" | "prefer";
    index: number;
  } | null>(null);
  const [barFloats, setBarFloats] = useState(false);
  const formRef = useRef<HTMLFormElement | null>(null);
  const actionBarRef = useRef<HTMLDivElement | null>(null);
  const previousResultRef = useRef<RankResponse | null>(null);
  const abortControllerRef = useRef<AbortController | null>(null);

  const resultsData = resultsQuery.data;
  const ready = Boolean(formState && resultsData);

  // The stored demand is the view's data: the form is prefilled from it.
  useEffect(() => {
    if (!resultsData) return;
    setFormState(
      (prev) => prev ?? formFromDemand(readDemand(resultsData.demand))
    );
  }, [resultsData]);

  const apiError = reRank.error instanceof ApiError ? reRank.error : null;
  const is422 = apiError?.status === 422;

  const { fieldErrorMap, unmappedErrors } = useMemo(() => {
    const fieldMap = new Map<string, string>();
    const unmapped: Array<{ path: string; message: string }> = [];
    if (is422 && apiError && Array.isArray(apiError.fields)) {
      for (const f of apiError.fields) {
        const id = fieldIdForPath(f.path);
        if (id) fieldMap.set(id, f.message);
        else unmapped.push(f);
      }
    }
    return { fieldErrorMap: fieldMap, unmappedErrors: unmapped };
    // is422 and apiError.fields travel with apiError.
  }, [apiError, is422]);

  // BUGS D1: after a 422, move focus to the first invalid control in the
  // document so keyboard and screen-reader users land on the problem.
  useEffect(() => {
    if (!is422 || !apiError?.fields?.length) return;
    const elements = apiError.fields
      .map((f) => fieldIdForPath(f.path))
      .filter((id): id is string => id !== null)
      .map((id) => document.getElementById(id))
      .filter((el): el is HTMLElement => el !== null);
    if (elements.length === 0) return;
    const first = elements.reduce((a, b) =>
      a.compareDocumentPosition(b) & Node.DOCUMENT_POSITION_PRECEDING ? b : a
    );
    first.focus();
  }, [apiError, is422]);

  // A moved row is re-inserted by React, which drops focus: put it back on the
  // row's enabled move button so keyboard users keep their place.
  useEffect(() => {
    if (!focusAfterMove) return;
    const row = document.querySelector(
      `[data-prefer-id="${focusAfterMove.id}"]`
    );
    const wanted = row?.querySelector<HTMLButtonElement>(
      `[data-move="${focusAfterMove.move}"]:not([disabled])`
    );
    const anyEnabled = row?.querySelector<HTMLButtonElement>(
      "[data-move]:not([disabled])"
    );
    (wanted ?? anyEnabled)?.focus();
    setFocusAfterMove(null);
  }, [focusAfterMove, formState]);

  // A deleted row takes its Remove button with it: focus the Remove button of
  // the row that slid into its place, or the Add button when none is left.
  useEffect(() => {
    if (!focusAfterRemove) return;
    const buttons = Array.from(
      document.querySelectorAll<HTMLButtonElement>(
        `[data-remove-${focusAfterRemove.kind}]`
      )
    );
    const next =
      buttons[focusAfterRemove.index] ??
      document.querySelector<HTMLButtonElement>(
        `[data-add-${focusAfterRemove.kind}]`
      );
    next?.focus();
    setFocusAfterRemove(null);
  }, [focusAfterRemove, formState]);

  // The bar floats over the form only while the form's top is above the viewport,
  // so at first paint it sits at the end of the form and covers no label. No
  // layout space is reserved for it; the scroll port is inset by its height so a
  // control scrolled into view clears it whenever the bar floats.
  useEffect(() => {
    const form = formRef.current;
    const bar = actionBarRef.current;
    if (!form || !bar) return;
    const root = document.documentElement;
    const previous = root.style.scrollPaddingBottom;
    const measure = () => {
      root.style.scrollPaddingBottom = `${bar.getBoundingClientRect().height}px`;
    };
    const pin = () => setBarFloats(form.getBoundingClientRect().top < 0);
    measure();
    pin();
    window.addEventListener("scroll", pin, { passive: true });
    const observer =
      typeof ResizeObserver === "undefined" ? null : new ResizeObserver(measure);
    observer?.observe(bar);
    return () => {
      window.removeEventListener("scroll", pin);
      observer?.disconnect();
      root.style.scrollPaddingBottom = previous;
    };
  }, [ready]);

  const storedRankMap = useMemo(() => {
    const map = new Map<string, number>();
    for (const item of storedLeaderboardQuery.data?.items ?? []) {
      map.set(item.config_id, item.rank);
    }
    return map;
  }, [storedLeaderboardQuery.data]);

  const factorList = Object.keys(resultsData?.factors ?? {});
  const metricsList = resultsData?.metrics ?? [];
  // Never invent a metric the API did not list (no "correctness" fallback): a
  // row built from one sends a name the server rejects.
  const defaultMetric = metricsList[0]?.name ?? "";
  const canAddRows = defaultMetric !== "";
  const metricOptions = metricsList.map((m) => ({
    value: m.name,
    label: metricLabel(m.name),
    title: m.name,
  }));
  // Names repeat only when two rows read the same, then the row position tells them apart.
  const metricMustLabels = formState
    ? formState.must.flatMap((m) => (m.kind === "metric" ? [metricMustText(m)] : []))
    : [];
  const preferLabels = formState ? formState.prefer.map((p) => p.metric) : [];
  const repeated = (labels: string[], label: string) =>
    labels.filter((each) => each === label).length > 1;
  const tieUnitOf = (metric: string) =>
    metricsList.find((m) => m.name === metric)?.unit;
  const tieFieldName = (metric: string, position: number) => {
    const unit = tieUnitOf(metric);
    return `Tie tolerance for preference ${position}${unit ? ` in ${unit}` : ""}`;
  };

  const pending = reRank.isPending;

  const handleReRank = (e: React.FormEvent) => {
    e.preventDefault();
    if (!formState) return;

    abortControllerRef.current?.abort();
    const controller = new AbortController();
    abortControllerRef.current = controller;
    setWasCancelled(false);

    reRank.mutate(
      { demand: demandFromForm(formState), signal: controller.signal },
      {
        onSuccess: (data) => {
          previousResultRef.current = data;
          abortControllerRef.current = null;
        },
        onError: () => {
          abortControllerRef.current = null;
        },
      }
    );
  };

  const handleCancel = () => {
    abortControllerRef.current?.abort();
    abortControllerRef.current = null;
    setWasCancelled(true);
    reRank.reset();
  };

  const handleReset = () => {
    if (!resultsData) return;
    abortControllerRef.current?.abort();
    abortControllerRef.current = null;
    previousResultRef.current = null;
    setWasCancelled(false);
    reRank.reset();
    setFormState(formFromDemand(readDemand(resultsData.demand)));
  };

  const handleDownload = () => {
    if (!formState) return;
    downloadDemandJson(JSON.stringify(demandFromForm(formState), null, 2));
  };

  const updateVolume = (val: string) =>
    setFormState((prev) => (prev ? { ...prev, volume_per_month: val } : prev));

  const updateUseMoney = (checked: boolean) =>
    setFormState((prev) => (prev ? { ...prev, use_money: checked } : prev));

  const updateMoneyField = (
    field: "value_per_success_usd" | "cost_per_failure_usd" | "cost_per_violation_usd",
    val: string
  ) =>
    setFormState((prev) =>
      prev ? { ...prev, money: { ...prev.money, [field]: val } } : prev
    );

  const addMetricMust = () =>
    setFormState((prev) => {
      if (!prev || !defaultMetric) return prev;
      const newMust: FormMetricMust = {
        kind: "metric",
        id: `metric-new-${Date.now()}-${prev.must.length}`,
        metric: defaultMetric,
        min: "",
        max: "",
        confidence: "",
        scope: "scenario_set",
      };
      return { ...prev, must: [...prev.must, newMust] };
    });

  const removeMust = (index: number) => {
    if (!formState) return;
    // The button list holds metric musts only, while the array also holds facts.
    const visibleIndex = formState.must
      .slice(0, index)
      .filter((m) => m.kind === "metric").length;
    setFormState((prev) => {
      if (!prev) return prev;
      const must = [...prev.must];
      must.splice(index, 1);
      return { ...prev, must };
    });
    setFocusAfterRemove({ kind: "must", index: visibleIndex });
  };

  const updateMetricMust = (index: number, patch: Partial<FormMetricMust>) =>
    setFormState((prev) => {
      if (!prev) return prev;
      const must = [...prev.must];
      const existing = must[index];
      if (!existing || existing.kind !== "metric") return prev;
      must[index] = { ...existing, ...patch };
      return { ...prev, must };
    });

  const addPreference = () =>
    setFormState((prev) => {
      if (!prev || !defaultMetric) return prev;
      const newPref: FormPreferItem = {
        id: `prefer-new-${Date.now()}-${prev.prefer.length}`,
        metric: defaultMetric,
        tie: "",
      };
      return { ...prev, prefer: [...prev.prefer, newPref] };
    });

  const removePreference = (index: number) => {
    setFormState((prev) => {
      if (!prev) return prev;
      const prefer = [...prev.prefer];
      prefer.splice(index, 1);
      return { ...prev, prefer };
    });
    setFocusAfterRemove({ kind: "prefer", index });
  };

  const movePreference = (index: number, direction: -1 | 1) => {
    if (!formState) return;
    const target = index + direction;
    if (target < 0 || target >= formState.prefer.length) return;
    const prefer = [...formState.prefer];
    const current = prefer[index];
    const other = prefer[target];
    if (!current || !other) return;
    prefer[index] = other;
    prefer[target] = current;
    setFormState({ ...formState, prefer });
    setFocusAfterMove({
      id: current.id,
      move: direction === -1 ? "up" : "down",
    });
  };

  const updatePreference = (index: number, patch: Partial<FormPreferItem>) =>
    setFormState((prev) => {
      if (!prev) return prev;
      const prefer = [...prev.prefer];
      const existing = prefer[index];
      if (!existing) return prev;
      prefer[index] = { ...existing, ...patch };
      return { ...prev, prefer };
    });

  const activeResult: RankResponse | null = reRank.isSuccess
    ? reRank.data
    : wasCancelled
      ? previousResultRef.current
      : null;

  const storedTop = resultsData?.recommendation ?? null;
  const storedRow =
    storedLeaderboardQuery.data?.items.find(
      (item) => item.config_id === storedTop?.config_id
    ) ?? null;
  const storedSentence = resultsData ? recommendationCase(resultsData).sentence : "";

  return (
    <section data-ready={ready ? true : undefined} className="space-y-6">
      <PageHeader
        eyebrow="Analysis & exploration"
        title="What-if Analysis"
        description="Counterfactual demand optimisation: change the demand and re-rank the stored configurations."
      />

      {resultsQuery.isError ? (
        <ErrorState
          error={resultsQuery.error}
          onRetry={() => resultsQuery.refetch()}
        />
      ) : !ready || !formState ? (
        <LoadingState rows={8} />
      ) : (
        <>
          <div className="space-y-4">
            <div className="rounded-[10px] border border-border-hairline bg-surface shadow-xs">
              <form
                ref={formRef}
                onSubmit={handleReRank}
                aria-busy={pending || undefined}
                className="divide-y divide-border-hairline"
              >
                {reRank.isError &&
                  (is422 && apiError ? (
                    <div className="px-4 py-3">
                      <InlineNotice kind="error" title={apiError.message}>
                        {unmappedErrors.length > 0 && (
                          <ul className="mt-1 list-disc space-y-1 pl-5">
                            {unmappedErrors.map((err, i) => (
                              <li key={`${err.path}-${i}`}>{err.message}</li>
                            ))}
                          </ul>
                        )}
                      </InlineNotice>
                    </div>
                  ) : (
                    <div className="px-4 py-3">
                      <ErrorMessage error={reRank.error} />
                    </div>
                  ))}

                <fieldset className="space-y-3 px-4 py-4">
                  <legend className="text-2xs font-semibold uppercase tracking-wider text-text-muted">
                    Volume
                  </legend>
              <TextField
                id="volume_per_month"
                label="Volume per month"
                value={formState.volume_per_month}
                onChange={updateVolume}
                unit="runs / month"
                hint="Expected production runs per month."
                error={fieldErrorMap.get("volume_per_month")}
                className="max-w-xs"
              />
            </fieldset>

            <fieldset className="space-y-3 px-4 py-4">
              <legend className="text-2xs font-semibold uppercase tracking-wider text-text-muted">
                Money model
              </legend>
              <div className="flex items-center gap-2">
                <input
                  type="checkbox"
                  id="use_money"
                  checked={formState.use_money}
                  onChange={(e) => updateUseMoney(e.target.checked)}
                  className="h-4 w-4 rounded-xs border-border-default text-accent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-focus-ring"
                />
                <label htmlFor="use_money" className="text-xs font-medium text-text-secondary">
                  Use money values
                </label>
              </div>
              <p className="text-2xs text-text-muted">
                When this is off, the request omits the money model.
              </p>
              <div className="grid gap-3 sm:grid-cols-3">
                <TextField
                  id="money.value_per_success_usd"
                  label="Value per success (USD)"
                  value={formState.use_money ? formState.money.value_per_success_usd : ""}
                  onChange={(v) => updateMoneyField("value_per_success_usd", v)}
                  disabled={!formState.use_money}
                  prefix="$"
                  hint="Money earned by one successful run."
                  error={fieldErrorMap.get("money.value_per_success_usd")}
                />
                <TextField
                  id="money.cost_per_failure_usd"
                  label="Cost per failure (USD)"
                  value={formState.use_money ? formState.money.cost_per_failure_usd : ""}
                  onChange={(v) => updateMoneyField("cost_per_failure_usd", v)}
                  disabled={!formState.use_money}
                  prefix="$"
                  hint="Money lost by one failed run."
                  error={fieldErrorMap.get("money.cost_per_failure_usd")}
                />
                <TextField
                  id="money.cost_per_violation_usd"
                  label="Cost per violation (USD)"
                  value={formState.use_money ? formState.money.cost_per_violation_usd : ""}
                  onChange={(v) => updateMoneyField("cost_per_violation_usd", v)}
                  disabled={!formState.use_money}
                  prefix="$"
                  hint="Money lost by one policy violation."
                  error={fieldErrorMap.get("money.cost_per_violation_usd")}
                />
              </div>
            </fieldset>

            <fieldset className="space-y-4 px-4 py-4">
              <legend className="text-2xs font-semibold uppercase tracking-wider text-text-muted">
                Musts
              </legend>

              <Section level={2} title="Fact musts">
                <p className="text-xs text-text-secondary">
                  Fact musts are fixed here: configurations removed before running
                  cannot come back without a new run.
                </p>
                {formState.must.filter((m) => m.kind === "fact").length === 0 ? (
                  <p className="text-xs text-text-muted">No fact musts.</p>
                ) : (
                  <ul className="space-y-2">
                    {formState.must.map((item) => {
                      if (item.kind !== "fact") return null;
                      const inValues = Array.isArray(item.raw.in)
                        ? item.raw.in.join(", ")
                        : null;
                      const notInValues = Array.isArray(item.raw.not_in)
                        ? item.raw.not_in.join(", ")
                        : null;
                      return (
                        <li
                          key={item.id}
                          className="flex flex-wrap items-baseline gap-2 rounded-sm border border-border-hairline px-3 py-2 text-xs"
                        >
                          <span className="font-semibold text-text-primary">
                            {item.raw.fact}
                          </span>
                          {inValues !== null && (
                            <span className="text-text-secondary">in [{inValues}]</span>
                          )}
                          {notInValues !== null && (
                            <span className="text-text-secondary">
                              not in [{notInValues}]
                            </span>
                          )}
                        </li>
                      );
                    })}
                  </ul>
                )}
              </Section>

              <Section
                level={2}
                title="Metric musts"
                actions={
                  <Button type="button" variant="secondary" size="sm" onClick={addMetricMust} disabled={!canAddRows} data-add-must>
                    <Plus aria-hidden="true" className="h-3.5 w-3.5" />
                    Add must
                  </Button>
                }
              >
                {!canAddRows && (
                  <p className="text-xs text-text-muted">
                    No metrics are listed in this results file.
                  </p>
                )}
                {formState.must.filter((m) => m.kind === "metric").length === 0 ? (
                  <p className="text-xs text-text-muted">No metric musts.</p>
                ) : (
                  <ul className="space-y-3">
                    {formState.must.map((item, index) => {
                      if (item.kind !== "metric") return null;
                      const rateNeed = isRateNeed(item.metric, item.min, item.max);
                      const info = metricsList.find((m) => m.name === item.metric);
                      const unitHint = info ? `Measured in ${info.unit}.` : undefined;
                      // A rate need's bound is a bad-event share (demand.py), not
                      // the metric's unit: "Measured in s." invites 0.2 for a 20%
                      // failure-rate limit.
                      const limitLabel = rateLimitLabel(item.metric);
                      const minHint =
                        rateNeed && item.metric === "correctness"
                          ? "Success-rate floor, between 0 and 1."
                          : unitHint;
                      const maxHint =
                        rateNeed && item.metric === "violation_rate"
                          ? `${limitLabel.charAt(0).toUpperCase()}${limitLabel.slice(1)}, between 0 and 1.`
                          : unitHint;
                      const visibleIndex = formState.must
                        .slice(0, index)
                        .filter((m) => m.kind === "metric").length;
                      const mustText = metricMustText(item);

                      return (
                        <li
                          key={item.id}
                          className="rounded-sm border border-border-hairline p-3"
                        >
                          <div className="flex flex-wrap items-start gap-3 lg:flex-nowrap">
                            <ChoiceField
                              id={`must.${index}.metric`}
                              label="Metric"
                              value={item.metric}
                              onValueChange={(metric) =>
                                updateMetricMust(index, { metric })
                              }
                              options={metricOptions}
                              error={fieldErrorMap.get(`must.${index}.metric`)}
                              className="w-full sm:min-w-40 sm:flex-1 lg:min-w-0"
                            />
                            <TextField
                              id={`must.${index}.min`}
                              label="Min"
                              value={item.min}
                              onChange={(min) => updateMetricMust(index, { min })}
                              hint={minHint}
                              error={fieldErrorMap.get(`must.${index}.min`)}
                              className="w-full sm:w-28"
                            />
                            <TextField
                              id={`must.${index}.max`}
                              label="Max"
                              value={item.max}
                              onChange={(max) => updateMetricMust(index, { max })}
                              hint={maxHint}
                              error={fieldErrorMap.get(`must.${index}.max`)}
                              className="w-full sm:w-28"
                            />
                            {rateNeed && (
                              <>
                                <ChoiceField
                                  id={`must.${index}.scope`}
                                  label="Scope"
                                  value={item.scope ?? "scenario_set"}
                                  onValueChange={(scope) =>
                                    updateMetricMust(index, {
                                      scope: scope as "scenario_set" | "population",
                                    })
                                  }
                                  options={[
                                    { value: "scenario_set", label: "on your scenario set" },
                                    { value: "population", label: "on tasks like these" },
                                  ]}
                                  hint="Which scope decides this rate need."
                                  error={fieldErrorMap.get(`must.${index}.scope`)}
                                  className="w-full sm:min-w-44 sm:flex-1 lg:min-w-0"
                                />
                                <TextField
                                  id={`must.${index}.confidence`}
                                  label="Confidence"
                                  value={item.confidence}
                                  onChange={(confidence) =>
                                    updateMetricMust(index, { confidence })
                                  }
                                  hint="Between 0 and 1."
                                  error={fieldErrorMap.get(`must.${index}.confidence`)}
                                  className="w-full sm:w-28"
                                />
                              </>
                            )}
                            {/* pt-5 = the label line + gap, so the icon button shares the inputs' top edge; lg keeps it on that row. */}
                            <div className="flex shrink-0 items-center pt-5">
                              <Button
                                type="button"
                                variant="ghost"
                                size="icon"
                                data-remove-must
                                aria-label={
                                  repeated(metricMustLabels, mustText)
                                    ? `Remove must ${visibleIndex + 1}: ${mustText}`
                                    : `Remove must: ${mustText}`
                                }
                                title="Remove must"
                                onClick={() => removeMust(index)}
                              >
                                <Trash2 aria-hidden="true" className="h-3.5 w-3.5" />
                              </Button>
                            </div>
                          </div>
                        </li>
                      );
                    })}
                  </ul>
                )}
              </Section>
            </fieldset>

            <fieldset className="space-y-4 px-4 py-4">
              <legend className="text-2xs font-semibold uppercase tracking-wider text-text-muted">
                Preferences
              </legend>
              <p className="text-xs text-text-muted">
                Order matters: the first preference is optimised first.
              </p>
              {!canAddRows && (
                <p className="text-xs text-text-muted">
                  No metrics are listed in this results file.
                </p>
              )}
              {formState.prefer.length > 0 && (
                <ul className="space-y-3">
                  {formState.prefer.map((item, index) => (
                    <li
                      key={item.id}
                      data-prefer-id={item.id}
                      className="flex flex-wrap items-start gap-2 rounded-sm border border-border-hairline p-3"
                    >
                      {/* pt-5 puts the label-less select on the same input top edge as Tie tolerance. */}
                      <div className="flex w-full min-w-0 items-center gap-2 pt-5 sm:w-auto sm:min-w-40 sm:flex-1">
                        <span
                          aria-hidden="true"
                          className="text-xs font-semibold text-text-muted"
                        >
                          {index + 1}.
                        </span>
                        <ChoiceField
                          id={`prefer.${index}.metric`}
                          label={`Preference ${index + 1} metric`}
                          srOnlyLabel
                          value={item.metric}
                          onValueChange={(metric) => updatePreference(index, { metric })}
                          options={metricOptions}
                          error={fieldErrorMap.get(`prefer.${index}.metric`)}
                          className="w-full min-w-0 flex-1"
                        />
                      </div>
                      <TextField
                        id={`prefer.${index}.tie`}
                        label="Tie tolerance"
                        ariaLabel={tieFieldName(item.metric, index + 1)}
                        value={item.tie}
                        onChange={(tie) => updatePreference(index, { tie })}
                        unit={tieUnitOf(item.metric)}
                        hint="Optional tie tolerance."
                        error={fieldErrorMap.get(`prefer.${index}.tie`)}
                        className="w-full sm:w-40"
                      />
                      <div className="flex items-center gap-1 pt-5">
                        <Button
                          type="button"
                          variant="secondary"
                          size="sm"
                          data-move="up"
                          disabled={index === 0}
                          aria-label={`Move up preference ${index + 1}`}
                          onClick={() => movePreference(index, -1)}
                        >
                          Move up
                        </Button>
                        <Button
                          type="button"
                          variant="secondary"
                          size="sm"
                          data-move="down"
                          disabled={index === formState.prefer.length - 1}
                          aria-label={`Move down preference ${index + 1}`}
                          onClick={() => movePreference(index, 1)}
                        >
                          Move down
                        </Button>
                        <Button
                          type="button"
                          variant="ghost"
                          size="icon"
                          data-remove-prefer
                          aria-label={
                            repeated(preferLabels, item.metric)
                              ? `Remove preference ${index + 1}: ${item.metric}`
                              : `Remove preference: ${item.metric}`
                          }
                          title="Remove preference"
                          onClick={() => removePreference(index)}
                        >
                          <Trash2 aria-hidden="true" className="h-3.5 w-3.5" />
                        </Button>
                      </div>
                    </li>
                  ))}
                </ul>
              )}
              <Button type="button" variant="secondary" size="sm" onClick={addPreference} disabled={!canAddRows} data-add-prefer>
                <Plus aria-hidden="true" className="h-3.5 w-3.5" />
                Add preference
              </Button>
            </fieldset>

            <div
              ref={actionBarRef}
              data-action-bar
              className={
                barFloats
                  ? "sticky bottom-0 z-sticky flex flex-wrap items-center gap-2 rounded-b-[10px] border-t border-border-hairline bg-surface/95 px-4 py-3 backdrop-blur"
                  : "flex flex-wrap items-center gap-2 px-4 py-3"
              }
            >
              <div aria-live="polite" className="min-w-0 flex-1">
                {pending && (
                  <p className="text-xs font-medium text-accent">
                    Re-ranking. This can take up to 30 seconds.
                  </p>
                )}
                {wasCancelled && (
                  <p className="text-xs font-medium text-status-provisional-text">
                    Cancelled. Showing the previous result.
                  </p>
                )}
                {reRank.isSuccess && (
                  <p className="text-xs font-medium text-status-met-text">
                    Re-ranked. The result is below.
                  </p>
                )}
              </div>
              <Button type="button" variant="outline" size="sm" onClick={handleDownload}>
                Download demand.json
              </Button>
              <Button
                type="button"
                variant="secondary"
                size="sm"
                onClick={handleReset}
                disabled={pending}
              >
                Reset to stored demand
              </Button>
              {pending && (
                <Button type="button" variant="outline" size="sm" onClick={handleCancel}>
                  Cancel
                </Button>
              )}
              <Button type="submit" size="sm" loading={pending}>
                Re-rank
              </Button>
            </div>
              </form>
            </div>

            <div className="min-w-0 space-y-4">
              {activeResult && resultsData ? (
                <RankResult
                  result={activeResult}
                  results={resultsData}
                  storedRow={storedRow}
                  storedRanks={
                    storedLeaderboardQuery.data ? storedRankMap : null
                  }
                  storedSentence={storedSentence}
                  factors={factorList}
                />
              ) : (
                <div className="rounded-[10px] border border-border-hairline bg-surface p-4 shadow-xs">
                  <h2 className="text-xl font-semibold tracking-tight text-text-primary">
                    Modelled result
                  </h2>
                  <p className="mt-1 text-sm text-text-secondary">
                    No re-ranked result yet. Change the demand, then press
                    Re-rank; the top stack, the rank movement and every
                    must status appear here.
                  </p>
                </div>
              )}
            </div>
          </div>
        </>
      )}
    </section>
  );
}
