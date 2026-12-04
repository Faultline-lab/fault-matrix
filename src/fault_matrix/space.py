"""Fault-Matrix search space: fact filtering, excludes, config ids, scenario split."""

from __future__ import annotations

import hashlib
import itertools
import json
import math
import random
from dataclasses import dataclass

from ConfigSpace import Categorical, ConfigurationSpace
from ConfigSpace.forbidden import ForbiddenAndConjunction, ForbiddenEqualsClause
from ConfigSpace.util import generate_grid

from fault_matrix.demand import Demand, FactMust, breaks, rule_label
from fault_matrix.results import ConfigurationEntry
from fault_matrix.schemas import InputError, Matrix, Scenario


def config_id(
    options: dict[str, str], facts: dict[str, dict], command: list[str]
) -> str:
    """First 16 hex chars of sha256 over the canonical configuration JSON."""
    payload = {"options": options, "facts": facts, "command": command}
    canonical = json.dumps(
        payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]


@dataclass(frozen=True)
class Config:
    id: str
    options: dict[str, str]


@dataclass
class SpacePlan:
    total: int
    removed_by_rule: list[tuple[str, int]]
    removed_by_exclude: int
    configs: list[Config]
    empty_factors: list[str]
    incumbent_passes: bool | None
    # The exact space build_space made; None when it returns before building one.
    cs: ConfigurationSpace | None = None


def _scope(matrix: Matrix, factors: list[str], m: FactMust) -> list[str]:
    """Factors that declare a fact rule's fact; if none do, every option is checked."""
    declaring = [
        f
        for f in factors
        if any(m.fact in matrix.factors[f][o] for o in matrix.factors[f])
    ]
    return declaring or factors


def build_space(matrix: Matrix, demand: Demand) -> SpacePlan:
    """Apply fact musts, then excludes, and enumerate legal configurations."""
    factors = sorted(matrix.factors)
    total = math.prod(len(matrix.factors[f]) for f in factors)
    fact_rules = [
        (m, _scope(matrix, factors, m))
        for m in demand.must
        if isinstance(m, FactMust)
    ]

    # Sequential attribution: each rule counts what the previous rules left.
    kept = {f: set(matrix.factors[f]) for f in factors}
    removed_by_rule: list[tuple[str, int]] = []
    for m, scope in fact_rules:
        before = math.prod(len(kept[f]) for f in factors)
        for f in scope:
            kept[f] = {o for o in kept[f] if not breaks(matrix.factors[f][o], m)}
        after = math.prod(len(kept[f]) for f in factors)
        removed_by_rule.append((rule_label(m), before - after))

    surviving = {f: sorted(kept[f]) for f in factors}
    empty_factors = [f for f in factors if not surviving[f]]

    incumbent = matrix.incumbent
    incumbent_passes: bool | None = None
    if incumbent is not None:
        incumbent_passes = not any(
            breaks(matrix.factors[f][incumbent[f]], m)
            for f in factors
            for m, scope in fact_rules
            if f in scope
        )

    if empty_factors:
        return SpacePlan(
            total, removed_by_rule, 0, [], empty_factors, incumbent_passes
        )

    # An exclude naming an option removed by a fact must cannot match.
    kept_excludes = [
        entry for entry in matrix.exclude if all(entry[f] in kept[f] for f in entry)
    ]

    def legal(options: dict[str, str]) -> bool:
        return not any(
            all(options.get(f) == o for f, o in entry.items())
            for entry in kept_excludes
        )

    default: dict[str, str] | None = None
    if incumbent is not None and incumbent_passes and legal(incumbent):
        default = incumbent
    else:
        for combo in itertools.product(*(surviving[f] for f in factors)):
            candidate = dict(zip(factors, combo))
            if legal(candidate):
                default = candidate
                break

    product = math.prod(len(surviving[f]) for f in factors)
    if default is None:
        return SpacePlan(
            total, removed_by_rule, product, [], empty_factors, incumbent_passes
        )

    # Defaults must be a legal configuration or ConfigSpace.add(forbidden) fails.
    cs = ConfigurationSpace()
    cs.add([Categorical(f, surviving[f], default=default[f]) for f in factors])
    forbiddens = []
    for entry in kept_excludes:
        clauses = [ForbiddenEqualsClause(cs[f], entry[f]) for f in sorted(entry)]
        forbiddens.append(
            clauses[0] if len(clauses) == 1 else ForbiddenAndConjunction(*clauses)
        )
    if forbiddens:
        cs.add(forbiddens)

    configs = []
    for raw in generate_grid(cs):
        options = dict(raw)
        configs.append(
            Config(
                id=config_id(
                    options,
                    {f: matrix.factors[f][options[f]] for f in factors},
                    matrix.command,
                ),
                options=options,
            )
        )
    configs.sort(key=lambda c: tuple(c.options[f] for f in factors))

    return SpacePlan(
        total,
        removed_by_rule,
        product - len(configs),
        configs,
        empty_factors,
        incumbent_passes,
        cs,
    )


def removed_configs(matrix: Matrix, demand: Demand) -> dict[str, dict]:
    """Every combination build_space removes, keyed by id, with the rule that removed it."""
    factors = sorted(matrix.factors)
    fact_rules = [
        (m, _scope(matrix, factors, m))
        for m in demand.must
        if isinstance(m, FactMust)
    ]
    removed: dict[str, dict] = {}
    for combo in itertools.product(*(sorted(matrix.factors[f]) for f in factors)):
        options = dict(zip(factors, combo))
        rule = next(
            (
                m
                for m, scope in fact_rules
                for f in scope
                if breaks(matrix.factors[f][options[f]], m)
            ),
            None,
        )
        if rule is not None:
            removal = {"status": "fact must", "reason": rule_label(rule)}
        else:
            # A surviving combination matches an exclude exactly when build_space's
            # kept_excludes does, so the same entry attributes the removal.
            entry = next(
                (
                    entry
                    for entry in matrix.exclude
                    if all(options.get(f) == o for f, o in entry.items())
                ),
                None,
            )
            if entry is None:
                continue
            removal = {"status": "excluded", "reason": f"exclude {entry}"}
        removed[
            config_id(
                options,
                {f: matrix.factors[f][options[f]] for f in factors},
                matrix.command,
            )
        ] = removal
    return removed


def split_scenarios(
    scenarios: list[Scenario], seed: int
) -> tuple[list[str], list[str]]:
    """Return (race, held_out) scenario ids; held_out is ceil(30%) of the ids."""
    ids = sorted(s.id for s in scenarios)
    if len(ids) < 10:
        raise InputError("need at least 10 scenarios")
    random.Random(seed).shuffle(ids)
    held_out_count = -(-3 * len(ids) // 10)
    return ids[held_out_count:], ids[:held_out_count]


def all_configurations(matrix: Matrix) -> list[ConfigurationEntry]:
    """Every combination of the matrix (full product), sorted by config_id."""
    factors = sorted(matrix.factors)
    entries: list[ConfigurationEntry] = []
    for combo in itertools.product(*(sorted(matrix.factors[f]) for f in factors)):
        options = dict(zip(factors, combo))
        facts = {f: matrix.factors[f][options[f]] for f in factors}
        cid = config_id(options, facts, matrix.command)
        excluded = any(
            all(options.get(f) == o for f, o in entry.items())
            for entry in matrix.exclude
        )
        entries.append(
            ConfigurationEntry(
                config_id=cid,
                options=options,
                facts=facts,
                excluded=excluded,
            )
        )
    entries.sort(key=lambda e: e.config_id)
    return entries
