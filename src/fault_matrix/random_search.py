"""Random baseline searcher for the Fault-Matrix M3 benchmark."""

from __future__ import annotations

import random

from fault_matrix.demand import Demand
from fault_matrix.metrics import config_metrics, first_preference
from fault_matrix.racing import Ask
from fault_matrix.records import Record
from fault_matrix.search import FINALISTS, SearcherFactory, _preference_order


class RandomSearcher:
    """Ask every configuration once, in a seeded random order, and rank like racing."""

    name: str = "random"
    version: str | None = None
    seconds_per_trial: float | None = None

    def __init__(
        self,
        config_ids: list[str],
        race: list[str],
        weights: dict[str, float],
        demand: Demand,
        seed: int,
    ) -> None:
        self._config_ids = list(config_ids)
        self._race = list(race)
        self._weights = weights
        self._demand = demand
        self._order = sorted(self._config_ids)
        random.Random(seed).shuffle(self._order)
        self._index = 0
        self._records: dict[str, list[Record]] = {}
        self.done = not self._order
        self.stop_reason: str | None = None

    def ask(self) -> list[Ask]:
        """Next config on every race scenario x seeds 0,1; [] when done."""
        if self.done or self._index >= len(self._order):
            self.done = True
            return []
        config_id = self._order[self._index]
        self._index += 1
        return [(config_id, scenario, seed) for scenario in self._race for seed in (0, 1)]

    def tell(self, records: list[Record]) -> None:
        for record in records:
            self._records.setdefault(record.config_id, []).append(record)

    def stop(self, reason: str) -> None:
        self.done = True
        self.stop_reason = reason

    def finalists(self) -> list[str]:
        """Top FINALISTS told configs on the first preference: unknown last, config_id ties."""
        told = [config_id for config_id in self._config_ids if self._records.get(config_id)]
        return _preference_order(told, self._records, self._weights, self._demand)[:FINALISTS]

    def log(self) -> dict[str, dict]:
        pref = first_preference(self._demand)
        out: dict[str, dict] = {}
        for config_id in self._config_ids:
            records = self._records.get(config_id, [])
            if records:
                out[config_id] = {
                    "status": "proposed",
                    "round": None,
                    "reason": "proposed",
                    "trials": len(records),
                    "mean": config_metrics(records, self._weights, self._demand).get(pref.metric),
                }
            elif self.stop_reason == "budget":
                out[config_id] = {"status": "budget-cut", "round": None, "reason": "budget stop"}
            else:
                out[config_id] = {
                    "status": "never proposed",
                    "round": None,
                    "reason": "never proposed",
                }
        return out

    def close(self) -> None:
        pass


def make_random_searcher(
    race: list[str], weights: dict[str, float], demand: Demand, seed: int
) -> SearcherFactory:
    return lambda config_ids: RandomSearcher(config_ids, race, weights, demand, seed)


__all__ = ["RandomSearcher", "make_random_searcher"]
