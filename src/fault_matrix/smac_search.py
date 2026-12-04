"""SMAC3 searcher: SMAC proposes trials, our runner measures them, SMAC only learns.

SMAC is imported lazily inside ``_build`` so importing this module stays cheap and
``plan``/``run --searcher racing`` never load smac or dask.
"""

from __future__ import annotations

import logging
import math
import statistics
import time
from importlib import metadata
from pathlib import Path

from fault_matrix.demand import Demand, MetricMust
from fault_matrix.metrics import (
    HIGHER_BETTER,
    config_metrics,
    first_preference,
    judge_must,
)
from fault_matrix.racing import (
    Racing,
    _bootstrap_seed,
    _could_fail,
    _judge_from_table,
    _metric_values,
    _reducer,
    se_floor,
)
from fault_matrix.records import Record
from fault_matrix.runner import _MAX_PATH
from fault_matrix.schemas import InputError, Matrix
from fault_matrix.search import FINALISTS
from fault_matrix.space import SpacePlan, config_id
from fault_matrix.stats import boot_table, weighted_mean, z

_LARGE_N_TRIALS = 10**9


def _never(config, instance, seed):
    """The target function SMAC would call in optimize(); ask/tell must never reach it."""
    raise RuntimeError("SMAC must not run trials")


def _options_id(matrix: Matrix, configuration) -> str:
    """Our config_id for a ConfigSpace configuration, exactly as build_space computes it."""
    factors = sorted(matrix.factors)
    options = {factor: str(configuration[factor]) for factor in factors}
    facts = {factor: matrix.factors[factor][options[factor]] for factor in factors}
    return config_id(options, facts, matrix.command)


class SmacSearcher:
    """Ask-and-tell SMAC3 searcher behind the driver's Searcher protocol."""

    name = "smac"

    def __init__(
        self,
        config_ids: list[str],
        plan: SpacePlan,
        matrix: Matrix,
        race: list[str],
        weights: dict[str, float],
        demand: Demand,
        seed: int,
        *,
        batch: int,
        n_trials: int | None,
        output_dir: Path,
        name: str,
        log_file: Path,
    ) -> None:
        if plan.cs is None:
            raise InputError("SMAC needs a configuration space, but the search space is empty")
        # The installed artefact's version, read without importing smac.
        self.version = metadata.version("smac")
        self._config_ids = list(config_ids)
        self._allowed = set(config_ids)
        self._matrix = matrix
        self._race = list(race)
        self._weights = weights
        self._demand = demand
        self._seed = seed
        self._batch = batch
        self._volume = demand.volume_per_month
        self._pref = first_preference(demand)
        self._mean_weight = statistics.fmean(weights[scenario] for scenario in race)
        self._rounds = Racing._round_count(len(race))
        alpha = (
            0.05 / (self._rounds * (len(config_ids) - 1))
            if self._rounds and len(config_ids) > 1
            else None
        )
        self._z = z(1.0 - alpha) if alpha is not None else 0.0
        self._table_seed = _bootstrap_seed(seed, 1, sorted(config_ids))

        nested = output_dir / name / str(seed) / "intensifier.json"
        if len(str(nested)) > _MAX_PATH:
            raise InputError(
                f"SMAC output path is {len(str(nested))} characters (limit {_MAX_PATH}): "
                f"{nested}; use a shorter matrix folder"
            )

        self.done = False
        self.stop_reason: str | None = None
        self._own_seconds = 0.0
        self._trials = 0
        self._records: dict[str, list[Record]] = {}
        self._told: dict[str, list[float]] = {}
        self._failed: dict[str, str] = {}
        self._worst = -math.inf
        self._best = math.inf
        self._pending: list[tuple] = []

        self._build(plan, name, output_dir, log_file, n_trials)

    def _build(self, plan, name, output_dir: Path, log_file: Path, n_trials) -> None:
        from smac import AlgorithmConfigurationFacade, Scenario
        from smac.main.config_selector import ConfigSelector
        from smac.main.exceptions import ConfigurationSpaceExhaustedException
        from smac.model.random_forest.random_forest import RandomForest
        from smac.runhistory.dataclasses import TrialValue
        from smac.runhistory.enumerations import StatusType

        output_dir = Path(output_dir)
        log_file = Path(log_file)
        log_file.parent.mkdir(parents=True, exist_ok=True)
        self._logger = logging.getLogger("smac")
        self._logger.setLevel(logging.INFO)
        self._logger.propagate = False
        self._handler = logging.FileHandler(log_file, encoding="utf-8")
        self._handler.setFormatter(logging.Formatter("[%(levelname)s] %(message)s"))
        self._logger.addHandler(self._handler)

        self._exhausted = (StopIteration, ConfigurationSpaceExhaustedException)
        self._trial_value = TrialValue
        self._status = StatusType
        instances = [f"{scenario}::{run_seed}" for scenario in self._race for run_seed in (0, 1)]
        self._scenario = Scenario(
            configspace=plan.cs,
            instances=instances,
            deterministic=True,
            n_trials=int(n_trials) if n_trials is not None else _LARGE_N_TRIALS,
            seed=self._seed,
            output_directory=output_dir,
            name=name,
        )
        # Exactly AlgorithmConfigurationFacade.get_model's defaults; n_jobs=1 is a
        # speed choice (thread start-up was most of SMAC's own time).
        model = RandomForest(
            configspace=self._scenario.configspace,
            n_trees=10,
            ratio_features=5.0 / 6.0,
            min_samples_split=3,
            min_samples_leaf=3,
            max_depth=20,
            bootstrapping=True,
            log_y=False,
            instance_features=self._scenario.instance_features,
            pca_components=4,
            seed=self._scenario.seed,
            n_jobs=1,
        )
        self._facade = AlgorithmConfigurationFacade(
            self._scenario,
            target_function=_never,
            intensifier=AlgorithmConfigurationFacade.get_intensifier(
                self._scenario, max_config_calls=len(instances)
            ),
            config_selector=ConfigSelector(self._scenario, retrain_after=self._batch),
            model=model,
            logging_level=False,
            overwrite=True,
        )

    @property
    def seconds_per_trial(self) -> float | None:
        return self._own_seconds / self._trials if self._trials else None

    def ask(self) -> list[tuple[str, str, int]]:
        if self.done:
            return []
        start = time.perf_counter()
        asks: list[tuple[str, str, int]] = []
        self._pending = []
        dirty = False
        try:
            # One running trial per configuration, so never ask for more than there
            # are allowed configurations: SMAC's config selector spins forever when
            # every configuration is running and no trial has been told yet.
            while len(asks) < min(self._batch, len(self._config_ids)):
                try:
                    info = self._facade.ask()
                except self._exhausted:
                    self.done = True
                    self.stop_reason = "nothing new to propose"
                    break
                config = _options_id(self._matrix, info.config)
                if config not in self._allowed:
                    # Smoke-incompatible: crash it without running (counts no run).
                    self._facade.tell(
                        info,
                        self._trial_value(cost=self._crash_cost(), status=self._status.CRASHED),
                        save=False,
                    )
                    dirty = True
                    continue
                scenario, run_seed = info.instance.split("::", 1)
                ask = (config, scenario, int(run_seed))
                self._pending.append((info, ask))
                asks.append(ask)
            if dirty:
                self._facade.optimizer.save()
        finally:
            self._own_seconds += time.perf_counter() - start
        if not asks and not self.done:
            self.done = True
            self.stop_reason = "nothing new to propose"
        return asks

    def tell(self, records: list[Record]) -> None:
        assert len(records) == len(self._pending)
        start = time.perf_counter()
        try:
            for (info, ask), record in zip(self._pending, records):
                assert (record.config_id, record.scenario, record.seed) == ask
                config, scenario, _ = ask
                self._records.setdefault(config, []).append(record)
                if config in self._failed:
                    cost, status = self._worst_cost(), self._status.SUCCESS
                else:
                    cost, status = self._objective(record, scenario)
                    if status is self._status.SUCCESS:
                        # Only working runs set the range the crash penalty is built from.
                        self._worst = max(self._worst, cost)
                        self._best = min(self._best, cost)
                self._told.setdefault(config, []).append(cost)
                self._facade.tell(
                    info, self._trial_value(cost=cost, status=status), save=False
                )
            self._pending = []
            # Judge the musts exactly as Racing.tell does, on every config told now.
            for config in dict.fromkeys(record.config_id for record in records):
                if config in self._failed:
                    continue
                failed = self._failed_must(config)
                if failed is not None:
                    self._failed[config] = failed
            self._facade.optimizer.save()
            self._trials += len(records)
        finally:
            self._own_seconds += time.perf_counter() - start

    def _crash_cost(self) -> float:
        # Strictly worse than every non-crashed cost told so far (SMAC's np.inf
        # crash cost is rejected by sklearn's forest, and a huge sentinel such as
        # 1e12 distorts it): worst + max(1.0, the working range), or 1.0 at first.
        worst = self._worst if self._worst > -math.inf else 0.0
        best = self._best if self._best < math.inf else 0.0
        return worst + max(1.0, worst - best)

    def _worst_cost(self) -> float:
        """The failed-must penalty: the worst non-crashed cost told so far."""
        return self._worst if self._worst > -math.inf else self._crash_cost()

    def _objective(self, record: Record, scenario: str) -> tuple[float, object]:
        crashed = (self._crash_cost(), self._status.CRASHED)
        if record.error is not None:
            return crashed
        metric = self._pref.metric
        if metric in ("correctness", "consistency"):
            value = float(record.success)
        elif metric == "violation_rate":
            value = float(record.violation)
        elif metric == "calls_per_run":
            value = float(record.calls)
        elif metric == "cost_per_run_usd":
            if record.cost_usd is None:
                return crashed
            value = float(record.cost_usd)
        elif metric == "monthly_cost_usd":
            if record.cost_usd is None:
                return crashed
            value = float(record.cost_usd) * self._volume
        elif metric in ("latency_mean_s", "latency_p95_s"):
            if record.latency_s is None:
                return crashed
            value = float(record.latency_s)
        else:  # net_value_per_month, per run and without volume
            money = self._demand.money
            if record.cost_usd is None or money is None:
                return crashed
            value = (
                money.value_per_success_usd * record.success
                - money.cost_per_failure_usd * (1 - record.success)
                - money.cost_per_violation_usd * record.violation
                - record.cost_usd
            )
        cost = -value if metric in HIGHER_BETTER else value
        cost *= self._weights[scenario] / self._mean_weight
        return float(cost), self._status.SUCCESS

    def _failed_must(self, config: str) -> str | None:
        """First failed metric must, judged with Racing.tell's interval, table and floor."""
        metric_musts = [m for m in self._demand.must if isinstance(m, MetricMust)]
        # No comparison is possible with a single configuration (Racing has no alpha).
        if len(self._config_ids) <= 1 or not metric_musts:
            return None
        records = self._records.get(config, [])
        musts_by_metric: dict[str, list[MetricMust]] = {}
        for must in metric_musts:
            if must.metric not in ("violation_rate", "latency_p95_s"):
                musts_by_metric.setdefault(must.metric, []).append(must)

        tables: dict[str, tuple[dict, dict[str, list[float]], object]] = {}
        for metric in sorted(musts_by_metric):
            values = _metric_values(metric, {config: records}, [config], self._demand)
            if not values:
                tables[metric] = ({}, {}, statistics.fmean)
                continue
            per_scenario = _reducer(metric, values)
            if metric == self._pref.metric:
                included = values
            else:
                # As in Racing.tell: a point that cannot fail never needs an interval.
                point = weighted_mean(values[config], self._weights, per_scenario)
                included = (
                    values
                    if point is not None
                    and any(_could_fail(must, point) for must in musts_by_metric[metric])
                    else {}
                )
            table = (
                boot_table(
                    included, self._weights, self._table_seed, per_scenario=per_scenario
                )
                if included
                else {}
            )
            tables[metric] = (values, table, per_scenario)

        for must in metric_musts:
            if must.metric in ("violation_rate", "latency_p95_s"):
                result = judge_must(must, records, self._weights, self._demand)
            else:
                values, table, per_scenario = tables[must.metric]
                result, _ = _judge_from_table(
                    must,
                    config,
                    values,
                    table,
                    per_scenario,
                    self._weights,
                    self._z,
                    se_floor(records, must.metric, self._demand),
                )
            if result.status == "failed":
                return must.metric
        return None

    def _point(self, config: str) -> float | None:
        points = config_metrics(
            self._records.get(config, []), self._weights, self._demand
        )
        return points.get(self._pref.metric)

    def finalists(self) -> list[str]:
        points = {config: self._point(config) for config in self._config_ids}
        higher = self._pref.metric in HIGHER_BETTER

        def key(config: str):
            point = points.get(config)
            if point is None:
                return (1, 0.0, config)
            return (0, -point if higher else point, config)

        eligible = [
            config
            for config in self._config_ids
            if config not in self._failed
            and len(self._records.get(config, [])) >= 10
            and points.get(config) is not None
        ]
        best = min(eligible, key=key) if eligible else None

        incumbents = []
        for configuration in self._facade.intensifier.get_incumbents():
            config = _options_id(self._matrix, configuration)
            if config in self._allowed and config not in self._failed:
                incumbents.append(config)

        ordered = ([best] if best is not None else []) + sorted(incumbents, key=key)
        return list(dict.fromkeys(ordered))[:FINALISTS]

    def stop(self, reason: str) -> None:
        self.done = True
        self.stop_reason = reason

    def log(self) -> dict[str, dict]:
        budget_cut = self.stop_reason == "budget"
        out: dict[str, dict] = {}
        for config in self._config_ids:
            if config in self._failed:
                out[config] = {
                    "status": "failed must",
                    "round": None,
                    "reason": f"failed must: {self._failed[config]}",
                    "must": self._failed[config],
                }
            elif config in self._told:
                out[config] = {
                    "status": "proposed",
                    "round": None,
                    "reason": "proposed",
                    "trials": len(self._told[config]),
                    # The objective's own units and direction, not SMAC's told costs.
                    "mean": self._point(config),
                }
            elif budget_cut:
                out[config] = {
                    "status": "budget-cut",
                    "round": None,
                    "reason": "budget-cut",
                }
            else:
                out[config] = {
                    "status": "never proposed",
                    "round": None,
                    "reason": "never proposed",
                }
        return out

    def close(self) -> None:
        handler = getattr(self, "_handler", None)
        if handler is not None:
            self._logger.removeHandler(handler)
            handler.close()
            self._handler = None


__all__ = ["SmacSearcher"]
