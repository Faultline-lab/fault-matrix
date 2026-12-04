"""Non-printing re-rank: the body of ``fault-matrix rank`` (M4a Task E)."""

from __future__ import annotations

import dataclasses
from dataclasses import dataclass
from typing import Any

from fault_matrix.decide import Decision, _widen_with_wilson, decide, is_fully_measured
from fault_matrix.demand import Demand, FactMust, MetricMust, Prefer, breaks, rule_label
from fault_matrix.metrics import (
    KNOWN_METRICS,
    config_metrics,
    first_preference,
    is_rate_need,
    judge_must,
    judge_rate_need,
    rank as rank_metrics,
    tie_of,
)
from fault_matrix.records import Record
from fault_matrix.results import Results
from fault_matrix.schemas import InputError


@dataclass(frozen=True)
class RerankResult:
    """Everything ``fault-matrix rank`` prints, with nothing printed."""

    outcome: str
    decision: Decision
    rows: list[dict]
    candidate: str | None
    runs_needed: dict[str, int]
    provisional: bool
    race_again: list[tuple[str, str]]
    newly_allowed: list[str]
    warnings: list[str]


def _must_key(m: FactMust | MetricMust, m_count: int = 1) -> tuple:
    """Identity of a must for reuse across demands: metric/threshold/confidence/scope."""
    if isinstance(m, MetricMust):
        conf = m.confidence if m.confidence is not None else (0.95 if m.metric != "violation_rate" else None)
        count_key = m_count if (is_rate_need(m) and m.metric in ("correctness", "latency_p95_s")) else None
        return ("metric", m.metric, m.min, m.max, conf, m.scope, count_key)
    in_tuple = tuple(sorted(str(x) for x in m.in_)) if m.in_ is not None else None
    not_in_tuple = tuple(sorted(str(x) for x in m.not_in)) if m.not_in is not None else None
    return ("fact", m.fact, in_tuple, not_in_tuple)


def _rank_from_stored(
    records_by_config, configs, race, weights, stored_demand, new_demand, stored_rows, seed
) -> Decision:
    """Rank on point estimates; copy stored musts and intervals the demand cannot change."""
    metric_musts = [m for m in new_demand.must if isinstance(m, MetricMust)]
    stored_specs = {m.metric: m for m in stored_demand.must if isinstance(m, MetricMust)}
    stored_metric_musts = [m for m in stored_demand.must if isinstance(m, MetricMust)]
    m_count = max(len(metric_musts), 1)
    stored_m_count = max(len(stored_metric_musts), 1)
    level = 1.0 - 0.05 / m_count
    race_set = set(race)
    points: dict[str, dict] = {}
    musts_by_cid: dict[str, list[dict]] = {}
    intervals_by_cid: dict[str, dict] = {}
    warnings: list[str] = []
    for cid in configs:
        recs = [
            r for r in records_by_config.get(cid, [])
            if r.scenario in race_set and r.seed in (0, 1)
        ]
        if not is_fully_measured(recs, race):
            continue
        points[cid] = config_metrics(recs, weights, new_demand)
        stored = stored_rows.get(cid)
        stored_musts = {m.must: m for m in stored.musts} if stored else {}
        must_list: list[dict] = []
        for m in metric_musts:
            prior = stored_musts.get(m.metric)
            unchanged = (
                prior is not None
                and m.metric in stored_specs
                and _must_key(m, m_count) == _must_key(stored_specs[m.metric], stored_m_count)
            )
            if unchanged:
                must_list.append(prior.model_dump() if hasattr(prior, "model_dump") else dict(prior))
            elif is_rate_need(m):
                res = judge_rate_need(m, recs, weights, m_count)
                for w in res.warnings:
                    if w not in warnings:
                        warnings.append(w)
                must_list.append(dataclasses.asdict(res))
            else:
                res = judge_must(m, recs, weights, new_demand, seed=seed, level=level)
                if m.metric in ("correctness", "consistency"):
                    res = _widen_with_wilson(res, m, recs, level)
                for w in res.warnings:
                    if w not in warnings:
                        warnings.append(w)
                must_list.append(dataclasses.asdict(res))
        musts_by_cid[cid] = must_list
        intervals = dict(stored.intervals) if stored else {}
        for name in KNOWN_METRICS:
            intervals.setdefault(name, None)
        for m_res in must_list:
            if m_res["must"] == "latency_p95_s":
                intervals["latency_p95_s"] = None
            elif m_res["lo"] is not None and m_res["hi"] is not None:
                intervals[m_res["must"]] = [float(m_res["lo"]), float(m_res["hi"])]
            else:
                intervals[m_res["must"]] = None
        intervals_by_cid[cid] = intervals

    if not points:
        return Decision(
            outcome="NONE",
            candidate=None,
            runner_up=None,
            leaderboard=[],
            runs_needed={},
            reason="no configuration was fully measured",
            warnings=warnings,
        )

    prefs = new_demand.prefer if new_demand.prefer else [first_preference(new_demand)]
    pairs = rank_metrics(
        [{"config_id": cid, "metrics": points[cid]} for cid in points], prefs
    )
    leaderboard: list[dict] = []
    all_met: list[str] = []
    for rank_idx, (cid, tie_group) in enumerate(pairs, start=1):
        met = all(m_res["status"] == "met" for m_res in musts_by_cid[cid])
        if met:
            all_met.append(cid)
        leaderboard.append(
            {
                "config_id": cid,
                "options": configs[cid],
                "metrics": points[cid],
                "intervals": intervals_by_cid[cid],
                "musts": musts_by_cid[cid],
                "all_met": met,
                "tie_group": tie_group,
                "rank": rank_idx,
            }
        )

    runs_needed: dict[str, int] = {}
    for row in leaderboard:
        for m_res in row["musts"]:
            if m_res["status"] == "unknown" and m_res.get("runs_needed") is not None:
                runs_needed[m_res["must"]] = max(
                    runs_needed.get(m_res["must"], 0), m_res["runs_needed"]
                )

    if all_met:
        outcome = "RECOMMEND"
        candidate = all_met[0]
        runner_up = all_met[1] if len(all_met) > 1 else None
        reason = None
    elif all(any(m_res["status"] == "failed" for m_res in row["musts"]) for row in leaderboard):
        outcome = "NONE"
        candidate = runner_up = None
        reason = "no configuration meets the musts"
    else:
        outcome = "UNDECIDED"
        candidate = runner_up = None
        reason = None
    return Decision(
        outcome=outcome,
        candidate=candidate,
        runner_up=runner_up,
        leaderboard=leaderboard,
        runs_needed=runs_needed,
        reason=reason,
        warnings=warnings,
    )


def _declaring_factors(entries, fact: str) -> list[str]:
    """Factors that declare a fact, mirroring space._scope; all factors if none do."""
    declaring = sorted(
        {factor for e in entries for factor, facts in e.facts.items() if fact in facts}
    )
    if declaring:
        return declaring
    return sorted({factor for e in entries for factor in e.facts})


def _apply_fact_musts(decision: Decision, res: Results, demand: Demand) -> Decision:
    """D4: a row that breaks a fact must is not all_met and cannot be the candidate.

    The metric-must judgement above cannot see facts, so the whole fact predicate
    is applied here, to every path, with the server's own ``breaks`` rule (a
    missing fact fails ``in`` and passes ``not_in``).
    """
    fact_musts = [m for m in demand.must if isinstance(m, FactMust)]
    if not fact_musts or not decision.leaderboard:
        return decision
    entries = {e.config_id: e.facts for e in res.configurations}
    scopes = {m.fact: _declaring_factors(res.configurations, m.fact) for m in fact_musts}

    def breaks_fact(cid: str) -> bool:
        facts = entries.get(cid, {})
        return any(
            breaks(facts.get(factor, {}), m)
            for m in fact_musts
            for factor in scopes[m.fact]
        )

    fact_failed = {row["config_id"] for row in decision.leaderboard if breaks_fact(row["config_id"])}
    if not fact_failed:
        return decision
    for row in decision.leaderboard:
        if row["config_id"] in fact_failed:
            row["all_met"] = False

    met = [row["config_id"] for row in decision.leaderboard if row["all_met"]]
    if met:
        decision.outcome = "RECOMMEND"
        decision.candidate = met[0]
        decision.runner_up = met[1] if len(met) > 1 else None
        decision.reason = None
        return decision
    decision.candidate = decision.runner_up = None
    # A fact must is decided by the run itself, never by more runs: the fallback
    # outcome is NONE only when every row fails a metric must or a fact must.
    everything_failed = all(
        any(m["status"] == "failed" for m in row["musts"])
        or row["config_id"] in fact_failed
        for row in decision.leaderboard
    )
    decision.outcome = "NONE" if everything_failed else "UNDECIDED"
    decision.reason = "no configuration meets the musts" if everything_failed else None
    return decision


def _newly_allowed(res: Results, stored_demand: Demand, demand: Demand) -> list[str]:
    """Configurations the new fact musts allow that the stored demand removed."""
    stored_fact = [m for m in stored_demand.must if isinstance(m, FactMust)]
    new_fact = [m for m in demand.must if isinstance(m, FactMust)]
    if sorted(rule_label(m) for m in stored_fact) == sorted(rule_label(m) for m in new_fact):
        return []
    entries = res.configurations
    scopes = {
        m.fact: _declaring_factors(entries, m.fact) for m in stored_fact + new_fact
    }

    def breaks_any(entry, musts: list[FactMust]) -> bool:
        return any(
            breaks(entry.facts.get(factor, {}), m)
            for m in musts
            for factor in scopes[m.fact]
        )

    return [
        e.config_id
        for e in entries
        if not e.excluded
        and breaks_any(e, stored_fact)
        and not breaks_any(e, new_fact)
    ]


def _exact_net_first(decision: Decision, demand: Demand) -> Decision:
    """D2/CEO 1: with net first and no explicit tie, the top row is the highest net.

    The stored 1% relative band still decides tie-group membership, and the
    remaining preferences still break ties, but inside a band the exact point
    estimate nets are ordered first. Before this, the band was re-ranked by the
    second preference, so $49,938.36 lost the top to $49,937.70.
    """
    prefs = demand.prefer if demand.prefer else [first_preference(demand)]
    if not prefs or prefs[0].metric != "net_value_per_month" or prefs[0].tie is not None:
        return decision
    if len(decision.leaderboard) < 2:
        return decision
    inside = [Prefer(metric="net_value_per_month", tie=0.0), *prefs[1:]]
    groups: dict[int, list[dict]] = {}
    for row in decision.leaderboard:
        groups.setdefault(row["tie_group"], []).append(row)
    ordered: list[dict] = []
    for group in sorted(groups):
        members = {row["config_id"]: row for row in groups[group]}
        pairs = rank_metrics(
            [{"config_id": cid, "metrics": members[cid]["metrics"]} for cid in members],
            inside,
        )
        ordered.extend(members[cid] for cid, _ in pairs)
    for index, row in enumerate(ordered, start=1):
        row["rank"] = index
    decision.leaderboard = ordered
    met = [row["config_id"] for row in ordered if row["all_met"]]
    decision.candidate = met[0] if met else None
    decision.runner_up = met[1] if len(met) > 1 else None
    return decision


def rerank(res: Results, demand: Demand) -> RerankResult:
    """Re-rank the stored runs against ``demand``; prints nothing, runs nothing."""
    stored_demand = Demand.model_validate(res.inputs.demand)
    weights = getattr(res.inputs, "weights", None)
    race = getattr(res.inputs, "race", None)
    if weights is None or race is None:
        raise InputError("results.json: missing weights or race in results inputs")
    weights = dict(weights)
    race = list(race)

    records_by_config: dict[str, list[Record]] = {}
    for r in res.records:
        rec = Record(
            config_id=r.config_id,
            scenario=r.scenario,
            seed=r.seed,
            error=r.error,
            success=r.success,
            violation=r.violation,
            calls=r.calls,
            cost_usd=r.cost_usd,
            latency_s=r.latency_s,
            checks_fired=r.checks_fired,
        )
        records_by_config.setdefault(r.config_id, []).append(rec)

    configs: dict[str, dict] = {row.config_id: row.options for row in res.leaderboard}
    if res.incumbent is not None:
        configs[res.incumbent.config_id] = res.incumbent.options
    stored_rows = {row.config_id: row for row in res.leaderboard}
    if res.incumbent is not None:
        stored_rows[res.incumbent.config_id] = res.incumbent

    vol_changed = (stored_demand.volume_per_month != demand.volume_per_month)
    money_changed = (stored_demand.money != demand.money)

    stored_first = first_preference(stored_demand)
    new_first = first_preference(demand)

    stored_prefs = stored_demand.prefer if stored_demand.prefer else [stored_first]
    new_prefs = demand.prefer if demand.prefer else [new_first]
    stored_pref_tuples = [(p.metric, tie_of(p)) for p in stored_prefs]
    new_pref_tuples = [(p.metric, tie_of(p)) for p in new_prefs]
    pref_differ = (stored_pref_tuples != new_pref_tuples)

    stored_metric_musts = sum(1 for m in stored_demand.must if isinstance(m, MetricMust))
    new_metric_musts = sum(1 for m in demand.must if isinstance(m, MetricMust))

    stored_must_set = {_must_key(m, max(stored_metric_musts, 1)) for m in stored_demand.must}
    new_must_set = {_must_key(m, max(new_metric_musts, 1)) for m in demand.must}
    musts_differ = (stored_must_set != new_must_set)

    seed = res.inputs.seed
    if not vol_changed and not money_changed and stored_metric_musts == new_metric_musts:
        # Nothing the bootstrap would see has changed except preferences: rank on
        # point estimates and reuse the stored musts and intervals.
        decision = _rank_from_stored(
            records_by_config, configs, race, weights, stored_demand, demand,
            stored_rows, seed,
        )
    else:
        interval_metrics: set[str] = {
            m.metric for m in demand.must if isinstance(m, MetricMust)
        }
        if vol_changed or money_changed:
            interval_metrics.add("monthly_cost_usd")
            interval_metrics.add("net_value_per_month")
        try:
            decision = decide(
                records_by_config,
                configs,
                race,
                weights,
                demand,
                seed,
                interval_metrics=interval_metrics,
            )
        except TypeError:
            decision = decide(records_by_config, configs, race, weights, demand, seed)
        # Copy every other interval from the stored leaderboard row
        for row in decision.leaderboard:
            stored_ints = (
                stored_rows[row["config_id"]].intervals
                if row["config_id"] in stored_rows
                else None
            )
            if stored_ints:
                for metric, inter in stored_ints.items():
                    if metric not in interval_metrics:
                        row["intervals"][metric] = inter

    decision = _exact_net_first(_apply_fact_musts(decision, res, demand), demand)

    demand_changed = pref_differ or musts_differ

    race_again: list[tuple[str, str]] = []
    if demand_changed:
        # A pure preference change only re-orders: musts that failed did not change.
        dropped_statuses = {"lost to leader", "budget-cut"}
        if musts_differ:
            dropped_statuses.add("failed must")
        race_again = [
            (
                cid,
                res.search_log[cid].get("reason", res.search_log[cid].get("status")),
            )
            for cid, entry in sorted(res.search_log.items())
            if entry.get("status") in dropped_statuses
        ]

    return RerankResult(
        outcome=decision.outcome,
        decision=decision,
        rows=decision.leaderboard,
        candidate=decision.candidate,
        runs_needed=decision.runs_needed,
        provisional=demand_changed,
        race_again=race_again,
        newly_allowed=_newly_allowed(res, stored_demand, demand),
        warnings=decision.warnings,
    )
