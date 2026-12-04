"""Tests for the racing searcher: rounds, alpha budget, traps, and B12."""

from __future__ import annotations

import math
import random
import time
from pathlib import Path

import pytest

from fault_matrix.demand import Demand, MetricMust, load_demand
from fault_matrix.metrics import rank, run_values
from fault_matrix.racing import Racing, _bootstrap_seed, se_floor
from fault_matrix.records import Record, record_from_sim
from fault_matrix.schemas import load_matrix, load_scenarios
from fault_matrix.space import build_space, split_scenarios
from fault_matrix.stats import boot_diff, cp_lower, cp_upper, weighted_mean, z
from fault_matrix.toy import expected, simulate

REPO_ROOT = Path(__file__).resolve().parents[1]


def make_demand(*, prefer=None, must=None, volume=1000.0) -> Demand:
    raw: dict = {"volume_per_month": volume}
    if prefer is not None:
        raw["prefer"] = prefer
    if must is not None:
        raw["must"] = must
    return Demand.model_validate(raw)


def success_of(config_id: str, scenario: str, seed: int, p: float) -> int:
    """Deterministic seeded coin with true success probability p."""
    return int(random.Random(f"{config_id}|{scenario}|{seed}").random() < p)


def records_for(
    asks,
    probs,
    *,
    missing_cost=frozenset(),
    zero_success=frozenset(),
    errors=None,
    costs=None,
    all_violate=frozenset(),
):
    errors = errors or {}
    out = []
    for config_id, scenario, seed in asks:
        key = (config_id, scenario, seed)
        if key in errors:
            out.append(Record(config_id, scenario, seed, errors[key], 0, 0, 0, None, None))
            continue
        success = 0 if config_id in zero_success else success_of(
            config_id, scenario, seed, probs[config_id]
        )
        cost = None if config_id in missing_cost else (costs or {}).get(config_id, 0.01)
        violation = 1 if config_id in all_violate else 0
        if violation:
            success = 0
        out.append(Record(config_id, scenario, seed, None, success, violation, 3, cost, 0.1))
    return out


def record_of(config_id, scenario, seed, sim):
    # The toy gains its violation key with B14; until then this 0-violation stand-in.
    if "violation" in sim:
        return record_from_sim(config_id, scenario, seed, sim)
    if sim["exit_code"] != 0:
        return Record(config_id, scenario, seed, "NON_ZERO_EXIT", 0, 0, 0, None, None)
    return Record(
        config_id,
        scenario,
        seed,
        None,
        int(sim["success"]),
        0,
        int(sim["tool_calls"]),
        sim["cost_usd"],
        sim["duration_s"],
    )


def run_race(racing, probs, **kwargs):
    while not racing.done:
        asks = racing.ask()
        assert asks
        racing.tell(records_for(asks, probs, **kwargs))
    return racing


def test_round_count_for_race_sizes():
    for count, expected in [(5, 1), (6, 2), (20, 3), (28, 4)]:
        race = [f"s{i}" for i in range(count)]
        racing = Racing(["a"], race, {s: 1.0 for s in race}, make_demand(), seed=0)
        assert racing.rounds == expected, (count, racing.rounds)


def test_b4_true_best_survives_worse_lost_with_interval_and_alpha_budget():
    race = [f"s{i:02d}" for i in range(28)]
    probs = {
        "best": 0.98,
        "good": 0.88,
        "mid": 0.72,
        "fair": 0.60,
        "weak": 0.45,
        "poor": 0.30,
        "bad": 0.15,
        "worst": 0.05,
    }
    demand = make_demand(prefer=[{"metric": "correctness"}])
    racing = Racing(list(probs), race, {s: 1.0 for s in race}, demand, seed=3)

    starts = []
    alphas_by_round = {}
    while not racing.done:
        starts.append(len(racing.survivors))
        round_no = racing.round
        asks = racing.ask()
        assert asks
        racing.tell(records_for(asks, probs))

        alpha = (
            0.05 / (racing.rounds * (starts[-1] - 1)) if starts[-1] > 1 else None
        )
        alphas_by_round[round_no] = alpha
        for config_id, entry in racing.log.items():
            if entry["round"] != round_no:
                continue
            assert config_id not in racing.survivors, (round_no, config_id)
            if entry["status"] == "lost to leader":
                assert entry["alpha_r"] == pytest.approx(alpha), (round_no, config_id)
            else:
                assert "alpha_r" not in entry

    assert racing.rounds == 4
    assert racing.alphas == [0.05 / (4 * (n - 1)) for n in starts if n > 1]
    assert "best" in racing.survivors
    lost_rounds = {
        v["round"] for v in racing.log.values() if v["status"] == "lost to leader"
    }
    assert len(lost_rounds) >= 2, "drops must happen in more than one round to pin alpha_r"
    assert all(
        config_id not in racing.survivors
        for config_id, v in racing.log.items()
        if v["status"] != "survived"
    )

    lost = racing.log["worst"]
    assert lost["status"] == "lost to leader"
    assert lost["round"] in (1, 2, 3, 4)
    assert lost["leader"] in probs and lost["leader"] != "worst"
    assert lost["interval"][0] == pytest.approx(lost["difference"] - lost["z"] * lost["se"])
    assert lost["interval"][1] == pytest.approx(lost["difference"] + lost["z"] * lost["se"])
    assert lost["alpha_r"] == pytest.approx(alphas_by_round[lost["round"]])


def test_b12_ask_never_returns_a_held_out_scenario():
    race = [f"r{i}" for i in range(10)]
    held_out = [f"h{i}" for i in range(4)]
    probs = {"a": 0.9, "b": 0.7, "c": 0.5}
    racing = Racing(list(probs), race, {s: 1.0 for s in race}, make_demand(), seed=0)

    for round_no in range(1, racing.rounds + 1):
        asks = racing.ask()
        n = min(5 * 2 ** (round_no - 1), len(race))
        asked = {scenario for _, scenario, _ in asks}
        assert asked == set(race[:n])
        assert not asked & set(held_out)
        assert len(asks) == len(racing.survivors) * n * 2
        racing.tell(records_for(asks, probs))
        if racing.done:
            break


def test_incompatible_dropped_with_error_classes_and_share():
    race = [f"s{i}" for i in range(10)]
    probs = {cid: 0.8 for cid in ("broken", "a", "b", "c")}
    racing = Racing(list(probs), race, {s: 1.0 for s in race}, make_demand(), seed=0)

    asks = racing.ask()
    broken = [ask for ask in asks if ask[0] == "broken"]
    classes = ("TIMEOUT", "NON_ZERO_EXIT", "BAD_TRACE")
    errors = {ask: classes[i] for i, ask in enumerate(broken[:3])}
    racing.tell(records_for(asks, probs, errors=errors))

    entry = racing.log["broken"]
    assert entry["status"] == "incompatible"
    assert entry["round"] == 1
    assert entry["errors"] == sorted(classes)
    assert entry["share"] == pytest.approx(0.3)
    assert "broken" not in racing.survivors


def test_failed_must_dropped_but_unknown_must_keeps_config():
    race = [f"s{i}" for i in range(10)]
    probs = {"floor": 0.0, "unknown": 0.99, "ok": 0.80}
    demand = make_demand(
        must=[
            {"metric": "correctness", "min": 0.9},
            {"metric": "monthly_cost_usd", "max": 100.0},
        ]
    )
    racing = Racing(list(probs), race, {s: 1.0 for s in race}, demand, seed=5)
    run_race(racing, probs, missing_cost={"unknown"})

    floor = racing.log["floor"]
    assert floor["status"] == "failed must"
    assert floor["must"] == "correctness"
    assert floor["interval"][1] < 0.9
    # Zero successes in 10 runs: the bootstrap se collapsed to 0, the floor is
    # sqrt((1/12) * (11/12) / 10) = 0.087439, and the must interval uses it.
    assert floor["se_boot"] == pytest.approx(0.0)
    assert floor["se_floor"] == pytest.approx(math.sqrt((1 / 12) * (11 / 12) / 10))
    assert floor["se_used"] == pytest.approx(floor["se_floor"])
    assert floor["se"] == pytest.approx(floor["se_used"])
    assert floor["interval"][1] == pytest.approx(
        floor["point"] + floor["z"] * floor["se_used"]
    )
    assert "floor" not in racing.survivors

    assert "unknown" in racing.survivors
    assert racing.log["unknown"]["status"] == "survived"


def test_unknown_cost_never_leader_and_never_eliminated():
    race = [f"s{i}" for i in range(10)]
    probs = {cid: 0.9 for cid in ("nocost", "cheap", "mid", "pricey")}
    demand = make_demand(prefer=[{"metric": "cost_per_run_usd"}])
    racing = Racing(list(probs), race, {s: 1.0 for s in race}, demand, seed=7)
    run_race(
        racing,
        probs,
        missing_cost={"nocost"},
        costs={"cheap": 0.01, "mid": 0.05, "pricey": 0.10},
    )

    assert "nocost" in racing.survivors
    assert racing.log["nocost"]["status"] == "survived"
    lost = [v for v in racing.log.values() if v["status"] == "lost to leader"]
    assert lost
    assert all(v["leader"] != "nocost" for v in lost)


def test_cut_labels_budget_cut_and_they_are_never_asked_again():
    race = [f"s{i}" for i in range(10)]
    probs = {f"c{i}": 0.9 for i in range(6)}
    demand = make_demand(prefer=[{"metric": "latency_p95_s"}])
    racing = Racing(list(probs), race, {s: 1.0 for s in race}, demand, seed=0)

    racing.tell(records_for(racing.ask(), probs))
    keep = ["c0", "c1"]
    racing.cut(keep, reason_round=2)

    for cid in ("c2", "c3", "c4", "c5"):
        entry = racing.log[cid]
        assert entry["status"] == "budget-cut"
        assert entry["round"] == 2
    assert set(racing.survivors) == set(keep)

    asks = racing.ask()
    assert {cid for cid, _, _ in asks} == set(keep)


def test_identical_races_have_identical_logs():
    race = [f"s{i}" for i in range(10)]
    probs = {"a": 0.95, "b": 0.8, "c": 0.6, "d": 0.4, "e": 0.2}
    costs = {"a": 0.03, "b": 0.01, "c": 0.02, "d": 0.04, "e": 0.05}
    demand = make_demand(prefer=[{"metric": "correctness"}])

    first = run_race(
        Racing(list(probs), race, {s: 1.0 for s in race}, demand, seed=11),
        probs,
        costs=costs,
    )
    second = run_race(
        Racing(list(probs), race, {s: 1.0 for s in race}, demand, seed=11),
        probs,
        costs=costs,
    )

    assert first.log == second.log
    assert first.alphas == second.alphas
    assert first.survivors == second.survivors
    assert first.round == second.round
    assert first.rounds == second.rounds


def test_tie_keeps_a_near_equal_config_to_the_end():
    race = [f"s{i}" for i in range(10)]
    probs = {"leader": 0.900, "near": 0.895, "far": 0.100}
    demand = make_demand(prefer=[{"metric": "correctness", "tie": 0.05}])
    racing = Racing(list(probs), race, {s: 1.0 for s in race}, demand, seed=13)
    run_race(racing, probs)

    assert "near" in racing.survivors
    assert racing.log["near"]["status"] == "survived"
    assert "far" not in racing.survivors
    assert racing.log["far"]["status"] == "lost to leader"


def test_racing_net_value_relative_tie_keeps_config_within_one_percent():
    # CEO decision (2026-11-14): racing does not drop a config within 1% of the leader on net value.
    volume = 10000.0
    demand = Demand.model_validate(
        {
            "volume_per_month": volume,
            "prefer": [{"metric": "net_value_per_month"}],
            "money": {
                "value_per_success_usd": 1.0,
                "cost_per_failure_usd": 0.0,
                "cost_per_violation_usd": 0.0,
            },
        }
    )
    race = [f"s{i:02d}" for i in range(10)]
    weights = {s: 1.0 for s in race}
    # leader: 100% success, cost 0.01 -> net value = 10000 * (1.0 - 0.01) = 9900.0
    # near: 100% success, cost 0.01495 -> net value = 10000 * (1.0 - 0.01495) = 9850.5 (0.5% lower, within 1% tie of 99.0)
    # far: 0% success, cost 0.01 -> net value = 10000 * (0.0 - 0.01) = -100.0 (much worse, outside 1% tie)
    probs = {"leader": 1.0, "near": 1.0, "far": 0.0}
    costs = {"leader": 0.01, "near": 0.01495, "far": 0.01}

    racing = Racing(list(probs), race, weights, demand, seed=42)
    run_race(racing, probs, costs=costs, zero_success={"far"})

    # near is within 1% of leader on net value, so it survives to the end
    assert "near" in racing.survivors
    assert racing.log["near"]["status"] == "survived"
    assert "leader" in racing.survivors
    assert racing.log["leader"]["status"] == "survived"
    # far is far outside 1% of leader, so it is eliminated
    assert "far" not in racing.survivors
    assert racing.log["far"]["status"] == "lost to leader"


def test_violation_rate_must_drops_a_config_by_clopper_pearson():
    race = [f"s{i}" for i in range(10)]
    probs = {"dirty": 0.9, "clean": 0.9}
    demand = make_demand(
        must=[{"metric": "violation_rate", "max": 0.05, "confidence": 0.9}]
    )
    racing = Racing(list(probs), race, {s: 1.0 for s in race}, demand, seed=2)

    asks = racing.ask()
    n = len([ask for ask in asks if ask[0] == "dirty"])
    racing.tell(records_for(asks, probs, all_violate={"dirty"}))

    entry = racing.log["dirty"]
    assert entry["status"] == "failed must"
    assert entry["must"] == "violation_rate"
    assert n == 10
    assert cp_lower(n, n, 0.9) > 0.05
    assert entry["interval"] == [
        pytest.approx(cp_lower(n, n, 0.9)),
        pytest.approx(cp_upper(n, n, 0.9)),
    ]
    assert "dirty" not in racing.survivors
    assert "clean" in racing.survivors
    assert racing.log["clean"]["status"] == "survived"


def test_pair_difference_uses_only_scenarios_both_sides_have_run():
    race = [f"s{i:02d}" for i in range(8)]
    probs = {"lead": 0.95, "challenger": 0.05}
    weights = {s: 1.0 for s in race}
    demand = make_demand(prefer=[{"metric": "correctness"}])
    racing = Racing(list(probs), race, weights, demand, seed=4)

    asks = racing.ask()
    errored = {("challenger", "s00", 0), ("challenger", "s00", 1)}
    records = records_for(asks, probs, errors={ask: "TIMEOUT" for ask in errored})
    racing.tell(records)

    assert "lead" in racing.survivors
    assert racing.log["challenger"]["status"] == "lost to leader"

    shared = sorted({scenario for _, scenario, _ in asks} - {"s00"})
    lead_values = run_values(
        [r for r in records if r.config_id == "lead"], "correctness", demand
    )
    challenger_values = run_values(
        [r for r in records if r.config_id == "challenger"], "correctness", demand
    )
    lead_shared = {s: lead_values[s] for s in shared}
    challenger_shared = {s: challenger_values[s] for s in shared}
    point = weighted_mean(lead_shared, weights) - weighted_mean(
        challenger_shared, weights
    )
    expected_interval = boot_diff(
        lead_shared,
        challenger_shared,
        weights,
        _bootstrap_seed(4, 1, ["challenger", "lead"]),
    )

    dropped = racing.log["challenger"]
    assert dropped["difference"] == pytest.approx(point)
    # se_boot stays the paired bootstrap; se is the floored value used for the test.
    assert dropped["se_boot"] == pytest.approx(expected_interval.se)
    assert dropped["se"] == pytest.approx(max(expected_interval.se, dropped["se_floor"]))
    # Without the shared-scenario restriction the point is weighted over 5
    # scenarios for the leader and 4 for the challenger, so these differ.
    assert dropped["difference"] != pytest.approx(
        weighted_mean(lead_values, weights)
        - weighted_mean(challenger_values, weights)
    )


def test_se_floor_from_pseudo_counts_on_pooled_runs():
    """CEO option A: the floor is the sd of the pseudo-count prior, pooled and unweighted."""
    demand = load_demand(REPO_ROOT / "examples" / "toy" / "demand.json")
    records = [
        Record("c", f"s{i}", 0, None, 1, 0, 3, 0.05, 0.1) for i in range(8)
    ] + [Record("c", f"s{i}", 0, None, 0, 1, 3, 0.05, 0.1) for i in range(8, 10)]

    # n = 10 non-error runs, k = 8 successes, j = 2 violations:
    # p_s = (8 + 1) / (10 + 2) = 0.75, p_v = (2 + 1) / (10 + 2) = 0.25,
    # var_s = var_v = 0.75 * 0.25 / 10 = 0.01875, sd = 0.13693063937629152.
    assert se_floor(records, "correctness", demand) == pytest.approx(
        0.13693063937629152
    )
    assert se_floor(records, "consistency", demand) == pytest.approx(
        0.13693063937629152
    )
    assert se_floor(records, "violation_rate", demand) == pytest.approx(
        0.13693063937629152
    )
    for metric in (
        "calls_per_run",
        "cost_per_run_usd",
        "monthly_cost_usd",
        "latency_mean_s",
        "latency_p95_s",
    ):
        assert se_floor(records, metric, demand) == 0.0

    # Toy demand: volume 50,000, value 1.0, failure cost 0.2, violation cost 50.
    # 50,000 * sqrt(1.2**2 * 0.01875 + 50.0**2 * 0.01875) = 342425.1743081983.
    assert se_floor(records, "net_value_per_month", demand) == pytest.approx(
        342425.1743081983
    )

    # Error runs are not data; no runs at all means no floor.
    errored = records + [Record("c", "sX", 0, "TIMEOUT", 0, 0, 0, None, None)]
    assert se_floor(errored, "correctness", demand) == pytest.approx(
        0.13693063937629152
    )
    assert se_floor([], "correctness", demand) == 0.0


def test_floor_stops_cost_noise_from_dropping_a_clean_pair():
    """The old rule dropped this pair; the pseudo-count floor keeps it."""
    # Both configs succeed on all 10 round-1 runs and never violate, so the
    # net-value bootstrap difference is the constant cost gap:
    # 50,000 * (0.05008 - 0.05000) = 4.00 USD/month with se_boot = 0.0, and the
    # old rule (4.00 - z * 0.0 > tie 0) dropped "pricey". The floor at n = 10 is
    # 50,000 * sqrt(1.2**2 * 0.0076388889 + 50**2 * 0.0076388889) = 218,564.76
    # USD/month per config (sqrt(2) * that for the pair), so 4.00 - z * 309,097
    # < 0 and "pricey" stays.
    race = [f"s{i}" for i in range(10)]
    probs = {"cheap": 1.0, "pricey": 1.0}
    weights = {s: 1.0 for s in race}
    demand = load_demand(REPO_ROOT / "examples" / "toy" / "demand.json")
    racing = Racing(list(probs), race, weights, demand, seed=1)

    records = records_for(
        racing.ask(), probs, costs={"cheap": 0.05, "pricey": 0.05008}
    )
    values = {
        config_id: run_values(
            [r for r in records if r.config_id == config_id],
            "net_value_per_month",
            demand,
        )
        for config_id in probs
    }
    old = boot_diff(
        values["cheap"],
        values["pricey"],
        weights,
        _bootstrap_seed(1, 1, ["cheap", "pricey"]),
    )
    assert old.point == pytest.approx(4.0)
    assert old.se == 0.0

    racing.tell(records)

    floor_pair = math.hypot(
        se_floor(
            [r for r in records if r.config_id == "cheap"],
            "net_value_per_month",
            demand,
        ),
        se_floor(
            [r for r in records if r.config_id == "pricey"],
            "net_value_per_month",
            demand,
        ),
    )
    alpha = 0.05 / (racing.rounds * (len(probs) - 1))
    assert floor_pair == pytest.approx(309097.2518659963)
    assert old.point - z(1 - alpha) * floor_pair < 0.0  # new rule keeps it
    assert "pricey" in racing.survivors
    assert "pricey" not in racing.log


def test_floor_still_drops_a_clearly_worse_config_by_round_three():
    # Round 1 (10 runs) for this scenario set: d = 0.40, floor = 0.1787,
    # z * floor = 2.128 * 0.1787 = 0.3803, so d - z * floor = 0.0197 <= tie
    # 0.02 and it is kept; the 20-run round 2 sample certifies the loss.
    race = [f"q{i}" for i in range(20)]
    probs = {"best": 0.95, "weak": 0.60}
    demand = make_demand(prefer=[{"metric": "correctness"}])
    racing = Racing(list(probs), race, {s: 1.0 for s in race}, demand, seed=0)

    while not racing.done and racing.log.get("weak", {}).get("status") != "lost to leader":
        racing.tell(records_for(racing.ask(), probs))

    entry = racing.log["weak"]
    assert entry["status"] == "lost to leader"
    assert entry["round"] in (2, 3)
    assert entry["se_boot"] <= entry["se_used"] + 1e-12
    assert entry["se_floor"] > 0.0
    assert entry["se"] == pytest.approx(max(entry["se_boot"], entry["se_floor"]))
    assert entry["se_used"] == entry["se"]


def test_bootstrap_seed_includes_the_sorted_round_survivors():
    assert _bootstrap_seed(3, 1, ["b", "a"]) == _bootstrap_seed(3, 1, ["a", "b"])
    assert _bootstrap_seed(3, 1, ["a", "b"]) != _bootstrap_seed(3, 1, ["a"])
    assert _bootstrap_seed(3, 1, ["a", "b"]) != _bootstrap_seed(3, 2, ["a", "b"])
    assert _bootstrap_seed(3, 1, ["a", "b"]) != _bootstrap_seed(4, 1, ["a", "b"])


def test_racing_rounds_record_every_round_and_match_the_log():
    """S4: rounds come from the racing code; the log is only cross-checked."""
    race = [f"s{i:02d}" for i in range(20)]
    probs = {"best": 0.95, "good": 0.80, "mid": 0.60, "weak": 0.30}
    demand = make_demand(prefer=[{"metric": "correctness"}])
    racing = run_race(
        Racing(list(probs), race, {s: 1.0 for s in race}, demand, seed=0), probs
    )

    assert racing.rounds_log
    assert [entry["round"] for entry in racing.rounds_log] == list(
        range(1, len(racing.rounds_log) + 1)
    )
    eliminated: dict[str, int] = {}
    for entry in racing.rounds_log:
        assert set(entry) == {
            "round",
            "scenarios_so_far",
            "alive_before",
            "eliminated",
            "alive_after",
        }
        assert (
            entry["alive_after"]
            == entry["alive_before"] - sum(entry["eliminated"].values())
        )
        assert entry["scenarios_so_far"] > 0
        for reason, count in entry["eliminated"].items():
            eliminated[reason] = eliminated.get(reason, 0) + count

    for reason, count in eliminated.items():
        assert count == sum(
            1 for item in racing.log.values() if item["status"] == reason
        ), reason
    # Two-way: every non-survivor status in the log is counted in a round too.
    logged: dict[str, int] = {}
    for item in racing.log.values():
        if item["status"] != "survived":
            logged[item["status"]] = logged.get(item["status"], 0) + 1
    assert eliminated == logged
    assert racing.rounds_log[-1]["alive_after"] == len(racing.survivors)
    assert sum(
        1 for item in racing.log.values() if item["status"] == "survived"
    ) == len(racing.survivors)


def test_cut_records_the_budget_cut_in_racing_rounds():
    race = [f"s{i}" for i in range(10)]
    probs = {f"c{i}": 0.9 for i in range(6)}
    demand = make_demand(prefer=[{"metric": "correctness"}])
    racing = Racing(list(probs), race, {s: 1.0 for s in race}, demand, seed=0)

    racing.tell(records_for(racing.ask(), probs))
    racing.cut(["c0", "c1"], reason_round=2)

    entry = racing.rounds_log[-1]
    assert entry["round"] == 2
    assert entry["alive_before"] == 6
    assert entry["eliminated"] == {"budget-cut": 4}
    assert entry["alive_after"] == 2
    assert entry["scenarios_so_far"] == 5



def true_best_group(plan, demand) -> set[str]:
    """Configs truly tied for best under the demand, from noise-free expected metrics."""
    vol = demand.volume_per_month
    money = demand.money
    assert money is not None
    rows = []
    for config in plan.configs:
        e = expected(config.options)
        metrics = {
            metric: e[metric]
            for metric in (
                "correctness",
                "consistency",
                "violation_rate",
                "calls_per_run",
                "cost_per_run_usd",
                "latency_mean_s",
                "latency_p95_s",
            )
        }
        metrics["monthly_cost_usd"] = e["cost_per_run_usd"] * vol
        metrics["net_value_per_month"] = vol * (
            money.value_per_success_usd * e["correctness"]
            - money.cost_per_failure_usd * (1 - e["correctness"])
            - money.cost_per_violation_usd * e["violation_rate"]
            - e["cost_per_run_usd"]
        )
        met = all(
            (m.min is None or metrics[m.metric] >= m.min)
            and (m.max is None or metrics[m.metric] <= m.max)
            for m in demand.must
            if isinstance(m, MetricMust)
        )
        if met:
            rows.append({"config_id": config.id, "metrics": metrics})
    return {config_id for config_id, group in rank(rows, demand.prefer) if group == 1}


@pytest.mark.slow
def test_full_toy_race_reports_runs_and_true_best():
    matrix_path = REPO_ROOT / "examples" / "toy" / "matrix.json"
    matrix = load_matrix(matrix_path)
    scenarios = load_scenarios(matrix_path, matrix)
    # Shipped demand as written: net value first with relative 1% tie.
    demand = load_demand(REPO_ROOT / "examples" / "toy" / "demand.json")
    plan = build_space(matrix, demand)
    assert len(plan.configs) == 350

    race, held_out = split_scenarios(scenarios, matrix.search.seed)
    assert not set(race) & set(held_out)
    weights = {s.id: s.weight for s in scenarios}
    options = {c.id: c.options for c in plan.configs}
    cache: dict = {}

    racing = Racing(
        [c.id for c in plan.configs], race, weights, demand, matrix.search.seed
    )
    started = time.perf_counter()
    while not racing.done:
        records = []
        for ask in racing.ask():
            record = cache.get(ask)
            if record is None:
                config_id, scenario, seed = ask
                sim = simulate(options[config_id], scenario, seed)
                record = record_of(config_id, scenario, seed, sim)
                cache[ask] = record
            records.append(record)
        racing.tell(records)
    elapsed = time.perf_counter() - started

    lost = [v for v in racing.log.values() if v["status"] == "lost to leader"]
    best = true_best_group(plan, demand)
    survivors = set(racing.survivors)
    print(
        f"toy race: {len(cache)} unique runs used, {len(racing.survivors)} survivors, "
        f"{len(lost)} lost to leader, true best {sorted(best)} "
        f"survived: {bool(best & survivors)}, {elapsed:.1f}s"
    )
    # 350 configs x 28 race scenarios x 2 seeds = 19,600 runs if nothing prunes.
    assert len(cache) < 19_600
