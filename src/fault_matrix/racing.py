"""Racing searcher: ask/tell rounds with an error budget and confidence-based elimination."""

from __future__ import annotations

import hashlib
import math
import statistics

from fault_matrix.demand import Demand, MetricMust
from fault_matrix.metrics import (
    HIGHER_BETTER,
    MustResult,
    error_share,
    first_preference,
    is_incompatible,
    judge_must,
    run_values,
    tie_of,
)
from fault_matrix.records import Record
from fault_matrix.stats import (
    boot_table,
    diff_interval,
    pass_k,
    weighted_mean,
    z,
)

Ask = tuple[str, str, int]

_FLOOR_METRICS = ("correctness", "consistency", "violation_rate", "net_value_per_month")
# More than half a round's runs erroring is an outage of the agent command (transport,
# budget), not evidence about any configuration, so the round eliminates nobody.
_STOP_ERROR_SHARE = 0.5


def se_floor(records: list[Record], metric: str, demand: Demand) -> float:
    """Pseudo-count standard-error floor for one config over its non-error runs.

    CEO option A: a paired bootstrap se collapses to 0 when a round shows no
    failure, so cost noise used to certify drops. Treat the pooled runs as a
    posterior with one pseudo-success, one pseudo-failure, one pseudo-violation:
    p_s = (k+1)/(n+2), p_v = (j+1)/(n+2), var_s = p_s(1-p_s)/n,
    var_v = p_v(1-p_v)/n. Metrics without a binomial signal have no floor.
    """
    if metric not in _FLOOR_METRICS:
        return 0.0
    valid = [r for r in records if r.error is None]
    n = len(valid)
    if n == 0:
        return 0.0
    p_s = (sum(r.success for r in valid) + 1) / (n + 2)
    p_v = (sum(r.violation for r in valid) + 1) / (n + 2)
    var_s = p_s * (1.0 - p_s) / n
    var_v = p_v * (1.0 - p_v) / n
    if metric == "violation_rate":
        return math.sqrt(var_v)
    if metric != "net_value_per_month":
        return math.sqrt(var_s)
    money = demand.money
    if money is None:
        return 0.0
    gain = money.value_per_success_usd + money.cost_per_failure_usd
    return demand.volume_per_month * math.sqrt(
        gain**2 * var_s + money.cost_per_violation_usd**2 * var_v
    )


def _bootstrap_seed(seed: int, round_no: int, config_ids: list[str]) -> int:
    payload = f"{seed}:{round_no}:{','.join(sorted(config_ids))}".encode("utf-8")
    return int(hashlib.sha256(payload).hexdigest()[:16], 16)


def _reducer(metric: str, values: dict[str, dict[str, list[float]]]):
    """Per-scenario statistic: pass^k for consistency, the mean otherwise."""
    if metric != "consistency":
        return statistics.fmean
    k = min(len(runs) for per_scenario in values.values() for runs in per_scenario.values() if runs)
    return lambda runs: pass_k(runs, k)


def _metric_values(
    metric: str,
    records_by_config: dict[str, list[Record]],
    config_ids: list[str],
    demand: Demand,
) -> dict[str, dict[str, list[float]]]:
    values: dict[str, dict[str, list[float]]] = {}
    for config_id in config_ids:
        found = run_values(records_by_config.get(config_id, []), metric, demand)
        if found is not None and any(found.values()):
            values[config_id] = found
    return values


def _could_fail(must: MetricMust, point: float) -> bool:
    """True when the point alone cannot rule out a failed must."""
    return (must.min is not None and point < must.min) or (
        must.max is not None and point > must.max
    )


def _judge_from_table(
    must: MetricMust,
    config_id: str,
    values: dict,
    table: dict[str, list[float]],
    per_scenario,
    weights: dict[str, float],
    z_value: float,
    floor: float,
) -> tuple[MustResult, float | None]:
    """Race-mode must interval from cached table samples (no second bootstrap).

    Returns the result and the bootstrap se (None when no interval was needed).
    """
    unknown = MustResult(must.metric, "unknown", None, None, None)
    if config_id not in values or config_id not in table:
        return unknown, None
    point = weighted_mean(values[config_id], weights, per_scenario)
    if point is None:
        return unknown, None
    se_boot = statistics.stdev(table[config_id])
    se = max(se_boot, floor)
    lo = point - z_value * se
    hi = point + z_value * se

    failed_min = must.min is not None and hi < must.min
    met_min = must.min is None or lo >= must.min
    failed_max = must.max is not None and lo > must.max
    met_max = must.max is None or hi <= must.max

    if failed_min or failed_max:
        status = "failed"
    elif met_min and met_max:
        status = "met"
    else:
        status = "unknown"
    return MustResult(must.metric, status, point, lo, hi), se_boot


class Racing:
    """Eliminate configurations round by round while spending the 5% error budget."""

    def __init__(
        self,
        config_ids: list[str],
        race: list[str],
        weights: dict[str, float],
        demand: Demand,
        seed: int,
    ) -> None:
        self.race = list(race)
        self.weights = weights
        self.demand = demand
        self.seed = seed
        self.survivors = list(config_ids)
        self.log: dict[str, dict] = {}
        # Task 35 S4: one entry per round, built by the racing code itself.
        self.rounds_log: list[dict] = []
        self.alphas: list[float] = []
        self.rounds = self._round_count(len(self.race))
        self.round = 1
        # Set when a round is mostly runner errors: the driver reports it as a
        # provisional stop instead of an outcome computed from missing data.
        self.stop_reason: str | None = None
        self.done = len(self.survivors) <= 1 or self.rounds == 0
        self._records: dict[str, dict[tuple[str, int], Record]] = {
            config_id: {} for config_id in self.survivors
        }
        # Scoring data: non-error runs only. An errored run is missing data, never a
        # failure score, so it never reaches a comparison, an interval or a floor.
        self._valid: dict[str, dict[tuple[str, int], Record]] = {
            config_id: {} for config_id in self.survivors
        }
        if self.done:
            self._finish(self.survivors)

    @staticmethod
    def _round_count(race_count: int) -> int:
        if race_count <= 0:
            return 0
        rounds = 0
        while True:
            rounds += 1
            if min(5 * 2 ** (rounds - 1), race_count) >= race_count:
                return rounds

    def _round_records(self, config_id: str) -> list[Record]:
        """Every run so far, errors included: the incompatibility share reads these."""
        return list(self._records.get(config_id, {}).values())

    def _scored(self, config_id: str) -> list[Record]:
        """Non-error runs so far: the only data a comparison scores."""
        return list(self._valid.get(config_id, {}).values())

    def _record_round(
        self,
        round_no: int,
        scenarios_so_far: int,
        alive_before: int,
        already_logged: set[str],
    ) -> None:
        """Append this round's survivor counts; reasons are the search-log statuses."""
        eliminated: dict[str, int] = {}
        for config_id, entry in self.log.items():
            if config_id in already_logged or entry["status"] == "survived":
                continue
            status = entry["status"]
            eliminated[status] = eliminated.get(status, 0) + 1
        self.rounds_log.append(
            {
                "round": round_no,
                "scenarios_so_far": scenarios_so_far,
                "alive_before": alive_before,
                "eliminated": eliminated,
                "alive_after": len(self.survivors),
            }
        )

    def _finish(self, survivors: list[str]) -> None:
        self.survivors = survivors
        for config_id in survivors:
            if config_id not in self.log:
                self.log[config_id] = {
                    "status": "survived",
                    "round": None,
                    "reason": "survived",
                }
        self.done = True

    def _stop_on_broken_runs(
        self, failed: int, total: int, scenarios_so_far: int
    ) -> None:
        """A mostly-errored round: keep everyone, report the stop, eliminate nobody."""
        self.stop_reason = (
            f"stopped: {failed} of {total} runs failed to run (transport/budget errors); "
            "fix the agent command or budget and resume"
        )
        for config_id in self.survivors:
            self.log[config_id] = {
                "status": "stopped",
                "round": self.round,
                "reason": self.stop_reason,
            }
        self._finish(self.survivors)
        # Nobody was eliminated, so the round's only record is that the search stopped.
        self.rounds_log.append(
            {
                "round": self.round,
                "scenarios_so_far": scenarios_so_far,
                "alive_before": len(self.survivors),
                "eliminated": {},
                "alive_after": len(self.survivors),
            }
        )

    def ask(self) -> list[Ask]:
        if self.done:
            return []
        count = min(5 * 2 ** (self.round - 1), len(self.race))
        scenarios = self.race[:count]
        return [
            (config_id, scenario, seed)
            for config_id in self.survivors
            for scenario in scenarios
            for seed in (0, 1)
        ]

    def tell(self, records: list[Record]) -> None:
        if self.done:
            return
        start_alive = len(self.survivors)
        already_logged = set(self.log)
        round_no = self.round
        scenarios_so_far = min(5 * 2 ** (self.round - 1), len(self.race))
        for record in records:
            key = (record.scenario, record.seed)
            self._records.setdefault(record.config_id, {})[key] = record
            valid = self._valid.setdefault(record.config_id, {})
            if record.error is None:
                valid[key] = record
            else:
                # A retry that errored again leaves no scoring value behind.
                valid.pop(key, None)

        failed = sum(1 for record in records if record.error is not None)
        if records and failed > _STOP_ERROR_SHARE * len(records):
            self._stop_on_broken_runs(failed, len(records), scenarios_so_far)
            return

        start_count = len(self.survivors)
        alpha = 0.05 / (self.rounds * (start_count - 1)) if start_count > 1 else None
        z_value = z(1 - alpha) if alpha is not None else 0.0
        current = {config_id: self._round_records(config_id) for config_id in self.survivors}
        scored = {config_id: self._scored(config_id) for config_id in self.survivors}

        survivors: list[str] = []
        for config_id in self.survivors:
            config_records = current[config_id]
            if is_incompatible(config_records):
                classes = sorted(
                    {r.error for r in config_records if r.error is not None}
                )
                self.log[config_id] = {
                    "status": "incompatible",
                    "round": self.round,
                    "reason": "incompatible: " + ", ".join(classes),
                    "errors": classes,
                    "share": error_share(config_records),
                }
            else:
                survivors.append(config_id)

        first = first_preference(self.demand)
        metric_musts = [m for m in self.demand.must if isinstance(m, MetricMust)]
        needed = {
            m.metric
            for m in metric_musts
            if m.metric not in ("violation_rate", "latency_p95_s")
        }
        if first.metric != "latency_p95_s":
            needed.add(first.metric)

        bootstrap_seed = _bootstrap_seed(self.seed, self.round, self.survivors)
        musts_by_metric: dict[str, list[MetricMust]] = {}
        for must in metric_musts:
            if must.metric not in ("violation_rate", "latency_p95_s"):
                musts_by_metric.setdefault(must.metric, []).append(must)

        tables: dict[str, tuple[dict, dict[str, list[float]], object]] = {}
        for metric in sorted(needed):
            values = _metric_values(metric, scored, survivors, self.demand)
            if not values:
                tables[metric] = ({}, {}, statistics.fmean)
                continue
            per_scenario = _reducer(metric, values)
            if metric == first.metric:
                included = values
            else:
                # A config whose point cannot fail this must never needs its interval.
                included = {}
                for config_id, config_values in values.items():
                    point = weighted_mean(config_values, self.weights, per_scenario)
                    if point is not None and any(
                        _could_fail(must, point)
                        for must in musts_by_metric.get(metric, [])
                    ):
                        included[config_id] = config_values
            table = (
                boot_table(
                    included, self.weights, bootstrap_seed, per_scenario=per_scenario
                )
                if included
                else {}
            )
            tables[metric] = (values, table, per_scenario)

        kept: list[str] = []
        for config_id in survivors:
            config_records = scored[config_id]
            failed: MustResult | None = None
            failed_se: tuple[float, float] | None = None
            for must in metric_musts:
                if must.metric in ("violation_rate", "latency_p95_s"):
                    result = judge_must(
                        must, config_records, self.weights, self.demand
                    )
                    se_pair = None
                else:
                    values, table, per_scenario = tables[must.metric]
                    floor = se_floor(config_records, must.metric, self.demand)
                    result, se_boot = _judge_from_table(
                        must,
                        config_id,
                        values,
                        table,
                        per_scenario,
                        self.weights,
                        z_value,
                        floor,
                    )
                    se_pair = None if se_boot is None else (se_boot, floor)
                if result.status == "failed" and failed is None:
                    failed = result
                    failed_se = se_pair
            if failed is not None:
                entry = {
                    "status": "failed must",
                    "round": self.round,
                    "reason": f"failed must: {failed.must}",
                    "must": failed.must,
                    "point": failed.point,
                    "interval": [failed.lo, failed.hi],
                }
                if failed_se is not None:
                    se_boot, floor = failed_se
                    se_used = max(se_boot, floor)
                    entry.update(
                        se=se_used,
                        se_boot=se_boot,
                        se_floor=floor,
                        se_used=se_used,
                        z=z_value,
                    )
                self.log[config_id] = entry
            else:
                kept.append(config_id)

        if alpha is not None:
            self.alphas.append(alpha)

        if len(kept) <= 1:
            self._finish(kept)
            self._record_round(
                round_no, scenarios_so_far, start_alive, already_logged
            )
            return

        if first.metric == "latency_p95_s" or alpha is None:
            self._advance_or_finish(kept)
            self._record_round(
                round_no, scenarios_so_far, start_alive, already_logged
            )
            return

        values, table, per_scenario = tables[first.metric]
        points = {
            config_id: (
                weighted_mean(values[config_id], self.weights, per_scenario)
                if config_id in values
                else None
            )
            for config_id in kept
        }
        known = [config_id for config_id in kept if points[config_id] is not None]
        higher = first.metric in HIGHER_BETTER
        leader = (
            min(
                known,
                key=lambda config_id: (
                    -points[config_id] if higher else points[config_id],
                    config_id,
                ),
            )
            if known
            else None
        )

        if leader is not None:
            tie = tie_of(first, points[leader])
            all_scenarios = {
                scenario
                for config_values in values.values()
                for scenario in config_values
            }
            survivors = []
            for config_id in kept:
                if config_id == leader or points[config_id] is None:
                    survivors.append(config_id)
                    continue
                shared = sorted(set(values[leader]) & set(values[config_id]))
                if not shared:
                    survivors.append(config_id)
                    continue
                if set(shared) == all_scenarios:
                    table_a, table_b = table[leader], table[config_id]
                    point_a, point_b = points[leader], points[config_id]
                else:
                    # B7: the paired difference may use only scenarios both sides ran.
                    side_a = {s: values[leader][s] for s in shared}
                    side_b = {s: values[config_id][s] for s in shared}
                    pair = boot_table(
                        {leader: side_a, config_id: side_b},
                        self.weights,
                        bootstrap_seed,
                        per_scenario=per_scenario,
                    )
                    table_a, table_b = pair[leader], pair[config_id]
                    point_a = weighted_mean(side_a, self.weights, per_scenario)
                    point_b = weighted_mean(side_b, self.weights, per_scenario)
                if higher:
                    difference = point_a - point_b
                    interval = diff_interval(table_a, table_b, difference)
                else:
                    difference = point_b - point_a
                    interval = diff_interval(table_b, table_a, difference)
                floor = math.hypot(
                    se_floor(scored[leader], first.metric, self.demand),
                    se_floor(scored[config_id], first.metric, self.demand),
                )
                se_used = max(interval.se, floor)
                if difference - z_value * se_used > tie:
                    self.log[config_id] = {
                        "status": "lost to leader",
                        "round": self.round,
                        "reason": f"lost to leader: {leader}",
                        "leader": leader,
                        "difference": difference,
                        "se": se_used,
                        "se_boot": interval.se,
                        "se_floor": floor,
                        "se_used": se_used,
                        "interval": [
                            difference - z_value * se_used,
                            difference + z_value * se_used,
                        ],
                        "alpha_r": alpha,
                        "z": z_value,
                    }
                else:
                    survivors.append(config_id)
            kept = survivors

        self._advance_or_finish(kept)
        self._record_round(round_no, scenarios_so_far, start_alive, already_logged)

    def _advance_or_finish(self, survivors: list[str]) -> None:
        if len(survivors) <= 1 or self.round >= self.rounds:
            self._finish(survivors)
        else:
            self.survivors = survivors
            self.round += 1

    def cut(self, keep: list[str], reason_round: int) -> None:
        """Budget stop: keep these configurations, label the rest budget-cut."""
        if self.done:
            return
        alive_before = len(self.survivors)
        keep_set = set(keep)
        survivors = []
        for config_id in self.survivors:
            if config_id in keep_set:
                survivors.append(config_id)
            else:
                self.log[config_id] = {
                    "status": "budget-cut",
                    "round": reason_round,
                    "reason": "budget-cut",
                }
        cut = alive_before - len(survivors)
        if len(survivors) <= 1:
            self._finish(survivors)
        else:
            self.survivors = survivors
        self.rounds_log.append(
            {
                "round": reason_round,
                "scenarios_so_far": (
                    0
                    if reason_round <= 1
                    else min(5 * 2 ** (reason_round - 2), len(self.race))
                ),
                "alive_before": alive_before,
                "eliminated": {"budget-cut": cut},
                "alive_after": len(self.survivors),
            }
        )
