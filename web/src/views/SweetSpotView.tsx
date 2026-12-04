import React, { useEffect, useMemo, useRef, useState } from "react";
import { AlertTriangle, Download } from "lucide-react";
import { useResults } from "../api/queries";
import { useStoredLeaderboard, useReRank, type RankResponse } from "../api/whatIfQueries";
import { useTitle } from "../lib/useTitle";
import {
  computeSweetSpot,
  factLabel,
  frontier,
  isFactValue,
  sameFact,
  setupsFromLeaderboard,
  type FactMust,
  type FactValue,
  type Inputs,
  type MetricMust,
  type SetupIn,
  type SetupOut,
  type SweetSpotResult,
} from "../lib/sweetspot";
import {
  formatCurrencyValue,
  formatModelName,
  formatPct,
  formatSetupOptions,
  INR_PER_USD,
} from "../components/sweetspot/format";
import type { PolicyFilters } from "../components/sweetspot/types";
import { CostOfQualityGraph } from "../components/sweetspot/CostOfQualityGraph";
import { TradeoffMapGraph } from "../components/sweetspot/TradeoffMapGraph";
import { InputsForm } from "../components/sweetspot/InputsForm";
import { Top3List } from "../components/sweetspot/Top3List";
import { exportJson } from "../components/sweetspot/exportUtils";
import { SegmentedControl } from "../components/ui/SegmentedControl";
import { StatusPill } from "../components/ui/StatusPill";
import { LoadingState } from "../components/ui/skeleton";
import { ErrorState } from "../components/ui/error-state";
import { cn } from "../lib/cn";

/** The metric limits the form edits; every other stored metric must is kept. */
const EDITABLE_METRICS = new Set(["correctness", "latency_p95_s", "monthly_cost_usd"]);
const OPEN_LICENCES = ["mit", "apache-2.0", "bsd-2-clause", "bsd-3-clause"];

/** Canonical cent rounding matching Python math.floor(x * 100 + 0.5). */
function cents(value: number): number {
  return Math.floor(value * 100 + 0.5);
}

function recomputeFrontier(rows: SetupOut[]): SetupOut[] {
  const frontierIds = new Set(
    frontier(
      rows
        .filter(
          (setup) =>
            !setup.excluded &&
            setup.totalCost != null &&
            setup.correctness != null
        )
        .map((setup) => ({
          id: setup.configId,
          cost: setup.totalCost as number,
          quality: setup.correctness as number,
        }))
    )
  );
  return rows.map((setup) => ({
    ...setup,
    onFrontier: frontierIds.has(setup.configId),
  }));
}

function sortEligibleByNet(rows: SetupOut[], rankById: Map<string, number>): SetupOut[] {
  return rows
    .filter(
      (setup) =>
        !setup.excluded && setup.netValue != null && setup.totalCost != null
    )
    .sort(
      (a, b) =>
        cents(b.netValue as number) - cents(a.netValue as number) ||
        (rankById.get(a.configId) ?? Number.MAX_SAFE_INTEGER) -
          (rankById.get(b.configId) ?? Number.MAX_SAFE_INTEGER) ||
        cents(a.totalCost as number) - cents(b.totalCost as number) ||
        a.configId.localeCompare(b.configId)
    );
}

/**
 * The view's starting inputs: the run's own demand (volume, money, its fact
 * musts including `not_in`, and the metric floors/ceilings the form can show).
 */
function defaultsFromDemand(
  demand: Record<string, unknown>,
  setups: SetupIn[]
): Inputs {
  const moneyModel = (demand.money ?? {}) as Record<string, unknown>;
  const factMusts: FactMust[] = [];
  const metricMusts: MetricMust[] = [];
  let maxMonthlyCost: number | undefined;
  let minCorrectness: number | undefined;
  let maxLatencyP95: number | undefined;
  // Every declared value of a fact, typed, one per distinct label.
  const observed = (fact: string) => {
    const byLabel = new Map<string, FactValue>();
    for (const setup of setups) {
      for (const value of setup.facts[fact] ?? []) byLabel.set(factLabel(value), value);
    }
    return [...byLabel.values()];
  };

  for (const must of Array.isArray(demand.must) ? demand.must : []) {
    const m = must as Record<string, unknown>;
    if (typeof m.fact === "string") {
      if (Array.isArray(m.in)) {
        // D4: the allowed values keep their JSON type, so 4 never matches "4".
        factMusts.push({ fact: m.fact, allowed: m.in.filter(isFactValue) });
      } else if (Array.isArray(m.not_in)) {
        const forbidden = m.not_in.filter(isFactValue);
        const allowed = observed(m.fact).filter(
          (value) => !forbidden.some((bad) => sameFact(value, bad))
        );
        factMusts.push({ fact: m.fact, allowed, forbidden });
      }
    } else if (m.metric === "monthly_cost_usd") {
      if (typeof m.max === "number") maxMonthlyCost = m.max;
      if (typeof m.min === "number") {
        metricMusts.push({ metric: "monthly_cost_usd", min: m.min });
      }
    } else if (m.metric === "correctness") {
      if (typeof m.min === "number") minCorrectness = m.min;
      if (typeof m.max === "number") {
        metricMusts.push({ metric: "correctness", max: m.max });
      }
    } else if (m.metric === "latency_p95_s") {
      if (typeof m.max === "number") maxLatencyP95 = m.max;
      if (typeof m.min === "number") {
        metricMusts.push({ metric: "latency_p95_s", min: m.min });
      }
    } else if (typeof m.metric === "string") {
      metricMusts.push({
        metric: m.metric,
        min: typeof m.min === "number" ? m.min : undefined,
        max: typeof m.max === "number" ? m.max : undefined,
      });
    }
  }

  return {
    volume:
      typeof demand.volume_per_month === "number" ? demand.volume_per_month : 50000,
    money: {
      valuePerSuccess:
        typeof moneyModel.value_per_success_usd === "number"
          ? moneyModel.value_per_success_usd
          : null,
      costPerFailure:
        typeof moneyModel.cost_per_failure_usd === "number"
          ? moneyModel.cost_per_failure_usd
          : null,
      costPerViolation:
        typeof moneyModel.cost_per_violation_usd === "number"
          ? moneyModel.cost_per_violation_usd
          : null,
    },
    limits: { maxMonthlyCost, maxLatencyP95, minCorrectness },
    factMusts,
    metricMusts,
  };
}

function applyPolicyFilters(
  base: Inputs,
  policy: PolicyFilters
): Inputs {
  let factMusts = base.factMusts;
  if (policy.usUpstreamOnly) {
    const others = factMusts.filter((m) => m.fact !== "upstream_residency");
    factMusts = [...others, { fact: "upstream_residency", allowed: ["us"] }];
  }
  if (policy.openLicenceOnly) {
    const others = factMusts.filter((m) => m.fact !== "licence");
    factMusts = [...others, { fact: "licence", allowed: OPEN_LICENCES }];
  }
  return factMusts === base.factMusts ? base : { ...base, factMusts };
}

function formatFinalistReason(
  setup: SetupOut,
  winner: SetupOut | undefined,
  index: number,
  eligibleCount: number,
  formatMoney: (usd: number) => string
): string {
  if (index === 0) {
    if (eligibleCount === 1) {
      return `Only eligible setup: ${formatPct(setup.correctness, 1)} correct at ${formatMoney(setup.runningCost)} in running costs.`;
    }
    return `Highest eligible net value at ${formatMoney(setup.runningCost)} in running costs.`;
  }
  const diff = (winner?.netValue ?? setup.netValue) - setup.netValue;
  if (cents(diff) === 0) {
    return `Matches the leading projected net value at ${formatPct(setup.correctness, 1)} correctness.`;
  }
  return `${formatPct(setup.correctness, 1)} correct, with ${formatMoney(diff)} less net value per month.`;
}

type ServerState =
  | { status: "checking"; rank: null }
  | { status: "ready"; rank: RankResponse }
  | { status: "failed"; rank: null }
  | { status: "idle"; rank: null };

export function SweetSpotView() {
  useTitle("Sweet spot");

  const resultsQuery = useResults();
  const storedLeaderboardQuery = useStoredLeaderboard();
  const reRank = useReRank();

  const resultsData = resultsQuery.data;
  const storedItems = storedLeaderboardQuery.data?.items ?? [];

  // Currency state: USD ($) or INR (₹) at fixed ₹88 per $1
  const [currency, setCurrency] = useState<"USD" | "INR">("USD");
  const [inputs, setInputs] = useState<Inputs | null>(null);
  const [policyFilters, setPolicyFilters] = useState<PolicyFilters>({
    usUpstreamOnly: false,
    openLicenceOnly: false,
    requireProvenMusts: false,
  });
  const [moneyInputInvalid, setMoneyInputInvalid] = useState(false);
  const [resetVersion, setResetVersion] = useState(0);

  const [server, setServer] = useState<ServerState>({ status: "checking", rank: null });
  const requestSeqRef = useRef(0);
  const debounceTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const abortControllerRef = useRef<AbortController | null>(null);

  const rawSetups: SetupIn[] = useMemo(
    () => setupsFromLeaderboard(storedItems),
    [storedItems]
  );

  const rankById = useMemo(() => {
    const map = new Map<string, number>();
    if (server.status === "ready") {
      for (const row of server.rank.leaderboard) {
        if (typeof row.rank === "number") {
          map.set(row.config_id, row.rank);
        }
      }
    }
    for (const item of storedItems) {
      if (!map.has(item.config_id) && typeof item.rank === "number") {
        map.set(item.config_id, item.rank);
      }
    }
    return map;
  }, [server, storedItems]);

  const storedAllMetById = useMemo(() => {
    const map = new Map<string, boolean>();
    for (const item of storedItems) {
      map.set(item.config_id, Boolean(item.all_met));
    }
    return map;
  }, [storedItems]);

  const { availableFacts, typedFactValues } = useMemo(() => {
    const map: Record<string, Set<string>> = {};
    const typed = new Map<string, Map<string, FactValue>>();
    const recordValue = (fact: string, raw: FactValue) => {
      const str = factLabel(raw);
      if (!map[fact]) map[fact] = new Set<string>();
      map[fact]!.add(str);
      let perFact = typed.get(fact);
      if (!perFact) {
        perFact = new Map<string, FactValue>();
        typed.set(fact, perFact);
      }
      if (!perFact.has(str)) perFact.set(str, raw);
    };

    for (const s of rawSetups) {
      for (const [k, values] of Object.entries(s.facts)) {
        for (const value of values) recordValue(k, value);
      }
    }
    const result: Record<string, string[]> = {};
    for (const [k, vSet] of Object.entries(map)) {
      result[k] = Array.from(vSet).sort();
    }
    return { availableFacts: result, typedFactValues: typed };
  }, [rawSetups]);

  const storedDemand = useMemo(
    () =>
      ((resultsData?.demand ??
        (resultsData?.inputs as Record<string, unknown> | undefined)?.demand ??
        {}) as Record<string, unknown>),
    [resultsData]
  );

  // The typed value a checked fact label stands for (true for "true", 4 for "4",
  // null for "null"); has() keeps a stored null out of the `?? label` fallback.
  const typedFactValue = (fact: string, label: string): FactValue => {
    const perFact = typedFactValues.get(fact);
    return perFact?.has(label) ? (perFact.get(label) as FactValue) : label;
  };

  // Initialize inputs from stored run demand once the leaderboard is loaded
  // (a not_in fact must needs the values these setups actually declare).
  const storedReady = storedLeaderboardQuery.isSuccess;
  useEffect(() => {
    if (!resultsData || !storedReady || inputs) return;
    setInputs(defaultsFromDemand(storedDemand, rawSetups));
  }, [resultsData, storedReady, inputs, storedDemand, rawSetups]);

  const effectiveInputs = useMemo(
    () => (inputs ? applyPolicyFilters(inputs, policyFilters) : null),
    [inputs, policyFilters]
  );

  const hasMoney =
    effectiveInputs !== null &&
    effectiveInputs.money.valuePerSuccess !== null &&
    effectiveInputs.money.costPerFailure !== null &&
    effectiveInputs.money.costPerViolation !== null;

  const sweetSpotResult: SweetSpotResult | null = useMemo(() => {
    if (!effectiveInputs) return null;
    return computeSweetSpot(rawSetups, effectiveInputs);
  }, [rawSetups, effectiveInputs]);

  const rankDemandPayload = useMemo(() => {
    if (!effectiveInputs || !hasMoney || moneyInputInvalid) return null;
    const storedMusts = Array.isArray(storedDemand.must)
      ? (storedDemand.must as Record<string, unknown>[])
      : [];
    const defaults = resultsData ? defaultsFromDemand(storedDemand, rawSetups) : null;
    const defaultAllowed = new Map(
      (defaults?.factMusts ?? []).map((must) => [must.fact, must.allowed])
    );
    const storedFacts = new Set<string>();
    const handledMetrics = new Set<string>();
    const must: Record<string, unknown>[] = [];

    const sameSet = (a: FactValue[], b: FactValue[]) =>
      a.length === b.length && a.every((value) => b.some((other) => sameFact(value, other)));

    for (const storedMust of storedMusts) {
      if (typeof storedMust.fact === "string") {
        storedFacts.add(storedMust.fact);
        const current = effectiveInputs.factMusts.find(
          (m) => m.fact === storedMust.fact
        );
        if (!current) continue;
        if (current.forbidden !== undefined) {
          must.push({ fact: current.fact, not_in: current.forbidden });
        } else if (sameSet(current.allowed, defaultAllowed.get(storedMust.fact) ?? [])) {
          must.push(storedMust);
        } else {
          must.push({
            fact: storedMust.fact,
            in: current.allowed,
          });
        }
      } else if (
        typeof storedMust.metric === "string" &&
        EDITABLE_METRICS.has(storedMust.metric)
      ) {
        const metric = storedMust.metric;
        handledMetrics.add(metric);
        if (metric === "monthly_cost_usd") {
          const storedMax = typeof storedMust.max === "number" ? storedMust.max : undefined;
          const currentMax = effectiveInputs.limits.maxMonthlyCost;
          if (currentMax === storedMax) {
            must.push(storedMust);
          } else if (currentMax !== undefined) {
            must.push({ ...storedMust, max: currentMax });
          } else if (typeof storedMust.min === "number") {
            const { max: _max, ...rest } = storedMust;
            must.push({ ...rest, scope: "scenario_set" });
          }
        } else if (metric === "latency_p95_s") {
          const storedMax = typeof storedMust.max === "number" ? storedMust.max : undefined;
          const currentMax = effectiveInputs.limits.maxLatencyP95;
          if (currentMax === storedMax) {
            must.push(storedMust);
          } else if (currentMax !== undefined) {
            must.push({ ...storedMust, max: currentMax });
          } else if (typeof storedMust.min === "number") {
            const { max: _max, confidence: _conf, ...rest } = storedMust;
            must.push({ ...rest, scope: "scenario_set" });
          }
        } else if (metric === "correctness") {
          const storedMin = typeof storedMust.min === "number" ? storedMust.min : undefined;
          const currentMin = effectiveInputs.limits.minCorrectness;
          if (currentMin === storedMin) {
            must.push(storedMust);
          } else if (currentMin !== undefined) {
            must.push({ ...storedMust, min: currentMin });
          } else if (typeof storedMust.max === "number") {
            const { min: _min, confidence: _conf, ...rest } = storedMust;
            must.push({ ...rest, scope: "scenario_set" });
          }
        }
      } else {
        must.push(storedMust);
      }
    }

    for (const factMust of effectiveInputs.factMusts) {
      if (!storedFacts.has(factMust.fact)) {
        must.push({
          fact: factMust.fact,
          in: factMust.allowed,
        });
      }
    }
    if (!handledMetrics.has("monthly_cost_usd") && effectiveInputs.limits.maxMonthlyCost !== undefined) {
      must.push({
        metric: "monthly_cost_usd",
        max: effectiveInputs.limits.maxMonthlyCost,
        scope: "scenario_set",
      });
    }
    if (!handledMetrics.has("latency_p95_s") && effectiveInputs.limits.maxLatencyP95 !== undefined) {
      must.push({
        metric: "latency_p95_s",
        max: effectiveInputs.limits.maxLatencyP95,
        scope: "scenario_set",
      });
    }
    if (!handledMetrics.has("correctness") && effectiveInputs.limits.minCorrectness !== undefined) {
      must.push({
        metric: "correctness",
        min: effectiveInputs.limits.minCorrectness,
        scope: "scenario_set",
      });
    }

    const storedPrefer = Array.isArray(storedDemand.prefer)
      ? (storedDemand.prefer as Record<string, unknown>[])
      : [];
    const tieBreakers = storedPrefer.filter(
      (p) => p && typeof p === "object" && p.metric !== "net_value_per_month"
    );
    const prefer = [{ metric: "net_value_per_month", tie: 0 }, ...tieBreakers];

    return {
      volume_per_month: effectiveInputs.volume,
      money: {
        value_per_success_usd: effectiveInputs.money.valuePerSuccess,
        cost_per_failure_usd: effectiveInputs.money.costPerFailure,
        cost_per_violation_usd: effectiveInputs.money.costPerViolation,
      },
      must,
      prefer,
    };
  }, [effectiveInputs, storedDemand, resultsData, rawSetups, hasMoney, moneyInputInvalid]);

  // Debounced reconciliation with POST /api/rank (300 ms).
  useEffect(() => {
    if (!effectiveInputs) return;
    const seq = requestSeqRef.current + 1;
    requestSeqRef.current = seq;
    abortControllerRef.current?.abort();
    abortControllerRef.current = null;

    if (!rankDemandPayload) {
      setServer({ status: "idle", rank: null });
      return;
    }

    setServer({ status: "checking", rank: null });
    debounceTimerRef.current = setTimeout(() => {
      const controller = new AbortController();
      abortControllerRef.current = controller;
      reRank.mutate(
        { demand: rankDemandPayload as never, signal: controller.signal },
        {
          onSuccess: (data) => {
            if (seq === requestSeqRef.current) {
              setServer({ status: "ready", rank: data });
            }
          },
          onError: () => {
            if (seq === requestSeqRef.current) {
              setServer({ status: "failed", rank: null });
            }
          },
        }
      );
    }, 300);

    return () => {
      if (debounceTimerRef.current) {
        clearTimeout(debounceTimerRef.current);
      }
    };
  }, [effectiveInputs, rankDemandPayload]);

  const handleReset = () => {
    if (!resultsData) return;
    setMoneyInputInvalid(false);
    setPolicyFilters({
      usUpstreamOnly: false,
      openLicenceOnly: false,
      requireProvenMusts: false,
    });
    setInputs(defaultsFromDemand(storedDemand, rawSetups));
    setResetVersion((v) => v + 1);
  };

  const rate = currency === "INR" ? INR_PER_USD : 1;
  const sentenceMoney = (usd: number) => formatCurrencyValue(usd * rate, currency);

  // Reconcile local model with server rank & policy "Require proven musts".
  const setups: SetupOut[] = useMemo(() => {
    if (!sweetSpotResult) return [];

    const serverRows =
      server.status === "ready"
        ? new Map(server.rank.leaderboard.map((row) => [row.config_id, row]))
        : null;

    const reconciled = sweetSpotResult.setups.map((setup) => {
      const serverRow = serverRows?.get(setup.configId);
      const musts = serverRow?.musts ?? [];
      const failedMusts = musts
        .filter((m) => m.status === "failed")
        .map((m) => m.must);
      const hasUnknownMust = musts.some((m) => m.status === "unknown");

      // Server exclusion: explicit failed musts, or !all_met when not solely due to unknown statistical bounds
      const serverFailed = Boolean(
        serverRow &&
          !serverRow.all_met &&
          (failedMusts.length > 0 || !hasUnknownMust)
      );

      // "Require proven musts" excludes any setup whose original/server musts are unproven
      const allMet = serverRow ? serverRow.all_met : (storedAllMetById.get(setup.configId) ?? true);
      const unprovenExcluded = policyFilters.requireProvenMusts && !allMet;

      const excluded = setup.excluded || serverFailed || unprovenExcluded;
      const extraReasons: string[] = [];
      if (serverFailed) {
        extraReasons.push(...(failedMusts.length > 0 ? failedMusts : ["Server must failed"]));
      }
      if (unprovenExcluded) {
        extraReasons.push("Musts unproven");
      }

      const tieGroup =
        serverRow?.tie_group === null
          ? null
          : typeof serverRow?.tie_group === "number" && Number.isFinite(serverRow.tie_group)
            ? serverRow.tie_group
            : setup.tieGroup;

      return {
        ...setup,
        tieGroup,
        excluded,
        excludedBy: excluded
          ? [...new Set([...setup.excludedBy, ...extraReasons])]
          : [],
      };
    });

    return recomputeFrontier(reconciled);
  }, [sweetSpotResult, server, policyFilters.requireProvenMusts, storedAllMetById]);

  const reconciledEmpty: SweetSpotResult["empty"] =
    setups.length === 0
      ? "none-measured"
      : setups.every((setup) => setup.excluded)
        ? "all-excluded"
        : setups.length === 1
          ? "one-setup"
          : null;

  const eligibleLocally = useMemo(
    () => sortEligibleByNet(setups, rankById),
    [setups, rankById]
  );

  // Use localWinner from reconciled setups or sweetSpotResult
  const localWinner =
    sweetSpotResult?.sweetSpot &&
    !setups.find((s) => s.configId === sweetSpotResult.sweetSpot)?.excluded
      ? sweetSpotResult.sweetSpot
      : eligibleLocally[0]?.configId ?? null;

  const serverCandidate =
    server.status === "ready" ? server.rank.candidate : null;
  const serverOutcome =
    server.status === "ready" ? server.rank.outcome : resultsData?.outcome ?? null;

  // Authoritative winner:
  // - If server returned a candidate, use it.
  // - If server returned NONE (or Require proven musts is ON and server has no candidate), no winner.
  // - If server returned UNDECIDED with candidate=null (unresolved statistical bounds) and Require proven musts is OFF, keep point-estimate localWinner.
  const winnerId =
    server.status === "ready"
      ? serverCandidate !== null
        ? serverCandidate
        : server.rank.outcome === "UNDECIDED" && !policyFilters.requireProvenMusts
          ? localWinner
          : null
      : server.status === "idle"
        ? null
        : localWinner;

  const winner = setups.find((setup) => setup.configId === winnerId) ?? null;
  const markerSetup = winner && !winner.excluded ? winner : null;
  const displayedWinnerId = markerSetup?.configId ?? null;

  const top3 = useMemo(() => {
    if (!sweetSpotResult || server.status === "idle") return [];
    if (server.status === "ready" && serverCandidate !== null) {
      const eligible = server.rank.leaderboard
        .filter((row) => row.all_met)
        .map((row) => setups.find((setup) => setup.configId === row.config_id))
        .filter((setup): setup is SetupOut => setup !== undefined && !setup.excluded)
        .slice(0, 3);
      return eligible.map((setup, index) => ({
        configId: setup.configId,
        reason: formatFinalistReason(setup, eligible[0], index, eligible.length, sentenceMoney),
      }));
    }
    if (
      server.status === "ready" &&
      serverCandidate === null &&
      (server.rank.outcome !== "UNDECIDED" || policyFilters.requireProvenMusts)
    ) {
      return [];
    }
    const eligible = eligibleLocally.slice(0, 3);
    return eligible.map((setup, index) => ({
      configId: setup.configId,
      reason: formatFinalistReason(setup, eligible[0], index, eligible.length, sentenceMoney),
    }));
  }, [
    sweetSpotResult,
    server,
    serverCandidate,
    setups,
    eligibleLocally,
    policyFilters.requireProvenMusts,
    currency,
  ]);

  const tiedWithWinner =
    markerSetup && markerSetup.tieGroup !== null
      ? setups
          .filter(
            (setup) =>
              setup.configId !== markerSetup.configId &&
              setup.tieGroup === markerSetup.tieGroup
          )
          .map((setup) => setup.configId)
      : [];

  const localSetup = setups.find((setup) => setup.configId === sweetSpotResult?.sweetSpot);
  const serverIsTied = Boolean(
    serverCandidate &&
      localSetup &&
      localSetup.tieGroup !== null &&
      setups.find((setup) => setup.configId === serverCandidate)?.tieGroup ===
        localSetup.tieGroup
  );
  const serverDisagrees = Boolean(
    server.status === "ready" &&
      serverCandidate !== null &&
      serverCandidate !== sweetSpotResult?.sweetSpot
  );
  const noWinner =
    server.status === "ready" &&
    ((serverCandidate === null &&
      (server.rank.outcome !== "UNDECIDED" || policyFilters.requireProvenMusts)) ||
      !winner ||
      winner.excluded);

  const canExportJson = hasMoney && !moneyInputInvalid;
  const exportDisabledReason = !hasMoney
    ? "Enter all money model values to export JSON."
    : moneyInputInvalid
      ? "Fix invalid money inputs to export JSON."
      : null;

  const handleExportJson = () => {
    if (!effectiveInputs || !sweetSpotResult || !canExportJson) return;
    exportJson(
      {
        timestamp: new Date().toISOString(),
        currency,
        inrPerUsd: INR_PER_USD,
        inputs: effectiveInputs,
        policyFilters,
        winner: displayedWinnerId,
        result: {
          ...sweetSpotResult,
          setups,
          top3,
          sweetSpot: displayedWinnerId,
          tiedWithSweetSpot: tiedWithWinner,
          empty: reconciledEmpty,
        },
        serverReconciliation: {
          status: server.status,
          candidate: serverCandidate,
          outcome: server.status === "ready" ? server.rank.outcome : null,
          provisional: server.status === "ready" ? server.rank.provisional : null,
        },
      },
      "sweet-spot-analysis.json"
    );
  };

  const ready = Boolean(
    !resultsQuery.isLoading &&
      !storedLeaderboardQuery.isLoading &&
      effectiveInputs &&
      sweetSpotResult
  );

  const eligibleCount = eligibleLocally.length;
  const isLossBanner = Boolean(markerSetup && markerSetup.netValue < 0);

  return (
    <section data-ready={ready ? true : undefined} className="space-y-5">
      {/* Prototype Page Header */}
      <header className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <div className="mb-1.5 flex items-center gap-[7px] text-[10px] font-semibold uppercase tracking-[0.12em] text-accent">
            <span className="h-[2px] w-[17px] bg-accent" aria-hidden="true" />
            <span>Scenario planning</span>
          </div>
          <h1 className="text-[34px] xl:text-[38px] font-semibold leading-[1.12] tracking-[-1.75px] text-text-primary">
            Sweet spot
          </h1>
          <p className="mt-1 text-[13px] text-text-muted">
            Find the highest net value within your operating limits.
          </p>
        </div>

        {ready && (
          <div className="flex flex-col items-end gap-1">
            <div className="flex flex-wrap items-center gap-2">
              <SegmentedControl
                label="Display currency"
                size="sm"
                value={currency}
                onChange={(val) => setCurrency(val as "USD" | "INR")}
                options={[
                  { value: "USD", label: <span data-testid="currency-usd">$ USD</span> },
                  { value: "INR", label: <span data-testid="currency-inr">₹ INR</span> },
                ]}
              />
              <button
                type="button"
                data-export-json
                disabled={!canExportJson}
                aria-describedby={
                  exportDisabledReason ? "export-json-disabled-reason" : undefined
                }
                onClick={handleExportJson}
                aria-label="Export JSON"
                className="inline-flex h-[31px] items-center gap-1.5 rounded-[6px] border border-border-hairline bg-surface px-2.5 text-[12px] font-medium text-text-primary shadow-xs hover:bg-surface-raised focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-focus-ring disabled:cursor-not-allowed disabled:opacity-50 transition-colors duration-150 cursor-pointer"
              >
                <Download aria-hidden="true" className="h-3.5 w-3.5 text-text-muted" />
                <span>Export JSON</span>
              </button>
            </div>
            {exportDisabledReason && (
              <span
                id="export-json-disabled-reason"
                data-testid="export-json-disabled-reason"
                className="text-[11px] text-text-muted"
              >
                {exportDisabledReason}
              </span>
            )}
          </div>
        )}
      </header>

      {resultsQuery.isError ? (
        <ErrorState
          error={resultsQuery.error}
          onRetry={() => resultsQuery.refetch()}
        />
      ) : storedLeaderboardQuery.isError ? (
        <ErrorState
          error={storedLeaderboardQuery.error}
          onRetry={() => storedLeaderboardQuery.refetch()}
        />
      ) : !ready || !inputs || !effectiveInputs || !sweetSpotResult ? (
        <LoadingState rows={8} />
      ) : (
        <>
          <div className="grid grid-cols-1 items-start gap-[18px] md:grid-cols-[226px_minmax(0,1fr)] lg:grid-cols-[255px_minmax(0,1fr)]">
            <InputsForm
              inputs={inputs}
              onChange={(next) => setInputs(next)}
              currency={currency}
              availableFacts={availableFacts}
              policyFilters={policyFilters}
              onPolicyFilterChange={setPolicyFilters}
              factValue={typedFactValue}
              onReset={handleReset}
              onMoneyErrorChange={setMoneyInputInvalid}
              resetVersion={resetVersion}
            />

            <div className="grid min-w-0 gap-[15px]">
              {/* Modeled Sweet Spot Banner */}
              <section
                aria-live="polite"
                data-testid={markerSetup ? "sweet-spot-marker" : undefined}
                data-config-id={markerSetup?.configId}
                className={cn(
                  "flex flex-wrap items-center justify-between gap-3 rounded-[8px] border border-border-hairline border-l-[3px] px-[19px] py-4",
                  !markerSetup
                    ? "border-l-text-muted bg-surface-raised"
                    : isLossBanner
                      ? "border-l-status-failed-text bg-status-failed-bg"
                      : "border-l-status-met-text bg-status-met-bg"
                )}
              >
                <div className="min-w-0">
                  <div className="flex flex-wrap items-center gap-2">
                    <span
                      className={cn(
                        "text-[9px] font-bold uppercase tracking-[0.115em]",
                        !markerSetup
                          ? "text-text-muted"
                          : isLossBanner
                            ? "text-status-failed-text"
                            : "text-status-met-text"
                      )}
                    >
                      Modeled sweet spot
                    </span>
                    {server.status === "checking" && (
                      <StatusPill
                        status="info"
                        data-testid="server-checking"
                      >
                        Checking with server…
                      </StatusPill>
                    )}
                    {server.status === "failed" && (
                      <StatusPill
                        status="warning"
                        data-testid="server-check-failed"
                      >
                        Server offline · browser estimate
                      </StatusPill>
                    )}
                    {server.status === "ready" && serverCandidate !== null && !serverDisagrees && (
                      <StatusPill
                        status="met"
                        data-testid="server-agrees-badge"
                      >
                        Server agrees
                      </StatusPill>
                    )}
                    {serverDisagrees && (
                      <StatusPill
                        status="warning"
                        data-testid="server-disagrees-badge"
                      >
                        Server disagrees
                      </StatusPill>
                    )}
                    {server.status === "ready" &&
                      serverCandidate === null &&
                      server.rank.outcome === "UNDECIDED" &&
                      !policyFilters.requireProvenMusts && (
                        <StatusPill status="undecided">
                          Server undecided · point estimate
                        </StatusPill>
                      )}
                  </div>

                  <h2 className="my-1 text-[19px] font-semibold tracking-tight text-text-primary">
                    {markerSetup
                      ? formatModelName(markerSetup.options, markerSetup.configId)
                      : "No eligible setup"}
                  </h2>
                  <p className="text-[11px] text-text-muted">
                    {markerSetup
                      ? `${formatSetupOptions(markerSetup.options, markerSetup.configId)} · ${eligibleCount} eligible ${eligibleCount === 1 ? "setup" : "setups"}`
                      : "Adjust the limits or policy filters to include a setup."}
                  </p>
                  <p className="mt-1 text-[10px] text-text-muted">
                    search estimate (optimistic)
                  </p>
                </div>

                {markerSetup && (
                  <div className="text-left sm:text-right whitespace-nowrap">
                    <strong
                      className={cn(
                        "block text-[24px] font-semibold leading-tight tracking-[-1.1px] tabular-nums",
                        isLossBanner ? "text-status-failed-text" : "text-status-met-text"
                      )}
                    >
                      {formatCurrencyValue(markerSetup.netValue * rate, currency, 0)}
                    </strong>
                    <p className="text-[11px] text-text-muted">projected net / month</p>
                  </div>
                )}
              </section>

              {noWinner && (
                <div
                  role="alert"
                  data-testid="no-winner"
                  className="rounded-[8px] border border-status-provisional-border/40 bg-status-provisional-bg px-4 py-3 text-xs text-status-provisional-text"
                >
                  <p className="font-semibold">
                    {server.status === "ready" &&
                    serverCandidate !== null &&
                    server.rank.outcome !== "NONE" &&
                    winner?.excluded
                      ? "No setup meets every must for these inputs."
                      : server.status === "ready" && server.rank.outcome === "NONE"
                        ? "No setup meets every must for these inputs."
                        : policyFilters.requireProvenMusts
                          ? "No setup has all musts proven for these inputs."
                          : `No setup is decided for these inputs (server outcome ${
                              server.status === "ready" ? server.rank.outcome : "UNKNOWN"
                            }).`}
                  </p>
                </div>
              )}

              {serverDisagrees && (
                <div
                  role="alert"
                  data-testid="server-disagree-warning"
                  className="flex items-start gap-2.5 rounded-[8px] border border-status-provisional-border/40 bg-status-provisional-bg px-4 py-3 text-xs text-status-provisional-text"
                >
                  <AlertTriangle
                    aria-hidden="true"
                    className="mt-0.5 h-4 w-4 shrink-0 text-status-provisional-border"
                  />
                  <div className="space-y-0.5">
                    <p className="font-semibold">
                      {serverIsTied
                        ? `Server picks ${serverCandidate}; it is statistically tied with your pick ${sweetSpotResult.sweetSpot}.`
                        : sweetSpotResult.sweetSpot === null
                          ? `Server picks ${serverCandidate}; the browser found no eligible setup.`
                          : `Server picks ${serverCandidate}; the browser's estimate is ${sweetSpotResult.sweetSpot}.`}
                    </p>
                    <p className="text-[11px] opacity-90">
                      Showing the server&apos;s answer as authoritative.
                    </p>
                  </div>
                </div>
              )}

              {!hasMoney ? (
                <div
                  data-testid="no-money-model"
                  className="rounded-[10px] border border-border-hairline bg-surface p-6 text-center"
                >
                  <h3 className="text-sm font-semibold text-text-primary">
                    Enter your money model
                  </h3>
                  <p className="mt-1 text-xs text-text-muted">
                    This run has no money model. Enter the value of a correct task, the cost
                    of a failed task and the cost of a rule break to see a recommendation.
                  </p>
                </div>
              ) : reconciledEmpty === "none-measured" ? (
                <div
                  data-testid="empty-none-measured"
                  className="rounded-[10px] border border-border-hairline bg-surface p-8 text-center"
                >
                  <h3 className="text-sm font-semibold text-text-primary">
                    No measured configurations
                  </h3>
                  <p className="mt-1 text-xs text-text-muted">
                    None of the configurations in this run have complete benchmark metrics
                    (correctness, violation rate, cost per run, latency P95, and consistency).
                  </p>
                </div>
              ) : (
                <>
                  {reconciledEmpty === "all-excluded" && (
                    <div
                      data-testid="empty-all-excluded"
                      className="rounded-[8px] border border-border-hairline bg-surface px-4 py-3 text-xs text-text-muted"
                    >
                      Every tested configuration violates one or more active limits or policy filters.
                    </div>
                  )}
                  {reconciledEmpty === "one-setup" && (
                    <p
                      data-testid="one-setup-note"
                      className="rounded-[8px] border border-border-hairline bg-surface px-4 py-2 text-xs text-text-muted"
                    >
                      Only one configuration is fully measured; its numbers are shown below.
                    </p>
                  )}

                  <CostOfQualityGraph
                    setups={setups}
                    sweetSpot={markerSetup}
                    currency={currency}
                    rankById={rankById}
                  />

                  <TradeoffMapGraph
                    setups={setups}
                    sweetSpot={markerSetup}
                    currency={currency}
                    rankById={rankById}
                  />
                </>
              )}
            </div>
          </div>

          {hasMoney && reconciledEmpty !== "none-measured" && (
            <Top3List
              top3={top3}
              setups={setups}
              tiedWithSweetSpot={tiedWithWinner}
              sweetSpotId={displayedWinnerId}
              sweetSpotTieGroup={markerSetup?.tieGroup ?? null}
              currency={currency}
              volume={effectiveInputs.volume}
              outcome={serverOutcome}
              rankById={rankById}
              provisional={server.status === "ready" ? server.rank.provisional : undefined}
              provisionalReason={
                server.status === "ready" ? server.rank.provisional_reason : undefined
              }
            />
          )}

          {sweetSpotResult.notMeasured.length > 0 && (
            <div
              data-testid="not-measured-list"
              className="rounded-[10px] border border-border-hairline bg-surface p-4 text-xs"
            >
              <h3 className="text-[11px] font-semibold uppercase tracking-wider text-text-muted">
                Not fully measured ({sweetSpotResult.notMeasured.length})
              </h3>
              <ul className="mt-2 space-y-1">
                {sweetSpotResult.notMeasured.map((setup) => {
                  const missingMetric =
                    setup.correctness === null ||
                    setup.violationRate === null ||
                    setup.costPerRun === null ||
                    setup.latencyP95 === null ||
                    setup.consistency === null;
                  return (
                    <li
                      key={setup.configId}
                      data-testid={`not-measured-${setup.configId}`}
                      className="font-mono text-[11px] text-text-secondary"
                    >
                      {setup.label || setup.configId} —{" "}
                      {missingMetric
                        ? "missing at least one of correctness, violation rate, cost per run, latency P95, consistency"
                        : "no money model entered"}
                    </li>
                  );
                })}
              </ul>
            </div>
          )}
        </>
      )}
    </section>
  );
}
