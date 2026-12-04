"""Tests for diagnostics module: variance split, pairing, and selection note.

Verifies PROMPT-E1 requirements 6, 7 and Acceptance 13 to 1e-9 precision.
Pure functions, standard library only.
"""

from __future__ import annotations

import math
import statistics

import pytest

from fault_matrix.diagnostics import pairing, selection_note, variance_split


# ---------------------------------------------------------------------------
# variance_split
# ---------------------------------------------------------------------------


def test_variance_split_equal_scenario_means():
    """Equal scenario means -> tau2 = 0, icc 0, design effect 1 (Acceptance 13)."""
    # Two scenarios with equal means (1.0) but non-zero within-scenario variance (2.0)
    values = {
        "s1": [0.0, 2.0],
        "s2": [2.0, 0.0],
    }
    res = variance_split(values)

    assert res["scenarios"] == 2
    assert res["seeds"] == 2
    assert res["sigma_w2"] == pytest.approx(2.0, abs=1e-9)
    assert res["tau2"] == pytest.approx(0.0, abs=1e-9)
    assert res["icc"] == pytest.approx(0.0, abs=1e-9)
    assert res["design_effect"] == pytest.approx(1.0, abs=1e-9)


def test_variance_split_hand_computed_unequal_means():
    """Hand-computed case with unequal scenario means.

    Scenario 1: [1.0, 3.0] -> mean = 2.0, var = 2.0
    Scenario 2: [2.0, 6.0] -> mean = 4.0, var = 8.0
    Scenario 3: [7.0, 11.0] -> mean = 9.0, var = 8.0

    sigma_w2 = (2.0 + 8.0 + 8.0) / 3 = 6.0
    M = 2 seeds, so sigma_w2 / M = 3.0
    scenario means: [2.0, 4.0, 9.0], grand mean = 5.0
    sample variance of means = ((-3)^2 + (-1)^2 + 4^2) / 2 = 26 / 2 = 13.0
    tau2 = max(0, 13.0 - 3.0) = 10.0
    icc = 10.0 / (10.0 + 6.0) = 10.0 / 16.0 = 0.625
    design_effect = 1.0 + (2 - 1) * 0.625 = 1.625
    """
    values = {
        "s1": [1.0, 3.0],
        "s2": [2.0, 6.0],
        "s3": [7.0, 11.0],
    }
    res = variance_split(values)

    assert res["scenarios"] == 3
    assert res["seeds"] == 2
    assert res["sigma_w2"] == pytest.approx(6.0, abs=1e-9)
    assert res["tau2"] == pytest.approx(10.0, abs=1e-9)
    assert res["icc"] == pytest.approx(0.625, abs=1e-9)
    assert res["design_effect"] == pytest.approx(1.625, abs=1e-9)


def test_variance_split_hand_computed_m3():
    """Hand-computed case with M = 3 seeds per scenario.

    Scenario 1: [1.0, 2.0, 3.0] -> mean = 2.0, var = 1.0
    Scenario 2: [4.0, 5.0, 6.0] -> mean = 5.0, var = 1.0

    sigma_w2 = (1.0 + 1.0) / 2 = 1.0
    M = 3 seeds, sigma_w2 / M = 1/3
    scenario means: [2.0, 5.0], grand mean = 3.5
    sample variance of means = ((-1.5)^2 + 1.5^2) / 1 = 4.5 = 9/2
    tau2 = 4.5 - 1/3 = 25/6 (~4.166666667)
    icc = (25/6) / (25/6 + 6/6) = 25 / 31 (~0.806451613)
    design_effect = 1 + (3 - 1) * (25/31) = 1 + 50/31 = 81/31 (~2.612903226)
    """
    values = {
        "s1": [1.0, 2.0, 3.0],
        "s2": [4.0, 5.0, 6.0],
    }
    res = variance_split(values)

    assert res["scenarios"] == 2
    assert res["seeds"] == 3
    assert res["sigma_w2"] == pytest.approx(1.0, abs=1e-9)
    assert res["tau2"] == pytest.approx(25.0 / 6.0, abs=1e-9)
    assert res["icc"] == pytest.approx(25.0 / 31.0, abs=1e-9)
    assert res["design_effect"] == pytest.approx(81.0 / 31.0, abs=1e-9)


def test_variance_split_zero_variance():
    """Zero variance across all scenarios and seeds -> icc and design_effect are None."""
    values = {
        "s1": [1.0, 1.0],
        "s2": [1.0, 1.0],
    }
    res = variance_split(values)

    assert res["scenarios"] == 2
    assert res["seeds"] == 2
    assert res["sigma_w2"] == pytest.approx(0.0, abs=1e-9)
    assert res["tau2"] == pytest.approx(0.0, abs=1e-9)
    assert res["icc"] is None
    assert res["design_effect"] is None


def test_variance_split_m_less_than_two():
    """M < 2 (single seed per scenario) -> sigma_w2 is None, icc is None."""
    values = {
        "s1": [1.0],
        "s2": [2.0],
        "s3": [3.0],
    }
    res = variance_split(values)

    assert res["scenarios"] == 3
    assert res["seeds"] == 1
    assert res["sigma_w2"] is None
    assert res["tau2"] is None
    assert res["icc"] is None
    assert res["design_effect"] is None


def test_variance_split_unbalanced_seeds():
    """Unbalanced runs uses the common minimum count M."""
    values = {
        "s1": [1.0, 3.0, 99.0],
        "s2": [2.0, 6.0],
        "s3": [7.0, 11.0, -99.0],
    }
    res = variance_split(values)

    # Common count M = 2, using first 2 seeds of each scenario
    assert res["scenarios"] == 3
    assert res["seeds"] == 2
    assert res["sigma_w2"] == pytest.approx(6.0, abs=1e-9)
    assert res["tau2"] == pytest.approx(10.0, abs=1e-9)
    assert res["icc"] == pytest.approx(0.625, abs=1e-9)
    assert res["design_effect"] == pytest.approx(1.625, abs=1e-9)


def test_variance_split_empty_and_zero_run_scenarios():
    """Empty inputs and scenarios with zero runs."""
    empty_res = variance_split({})
    assert empty_res == {
        "sigma_w2": None,
        "tau2": None,
        "icc": None,
        "design_effect": None,
        "scenarios": 0,
        "seeds": 0,
    }

    # Scenario with 0 runs is left out
    one_valid = variance_split({"s1": [1.0, 2.0], "s2": []})
    assert one_valid["scenarios"] == 1
    assert one_valid["seeds"] == 2
    assert one_valid["sigma_w2"] == pytest.approx(0.5, abs=1e-9)
    assert one_valid["tau2"] is None
    assert one_valid["icc"] is None
    assert one_valid["design_effect"] is None


# ---------------------------------------------------------------------------
# pairing
# ---------------------------------------------------------------------------


def test_pairing_identical_configurations():
    """Identical configurations -> rho 1, ratio 0, removed 100 (Acceptance 13)."""
    a = {"s1": 1.0, "s2": 2.0, "s3": 3.0}
    b = {"s1": 1.0, "s2": 2.0, "s3": 3.0}
    res = pairing(a, b)

    assert res["s1_2"] == pytest.approx(1.0, abs=1e-9)
    assert res["s2_2"] == pytest.approx(1.0, abs=1e-9)
    assert res["rho"] == pytest.approx(1.0, abs=1e-9)
    assert res["variance_ratio"] == pytest.approx(0.0, abs=1e-9)
    assert res["removed_pct"] == pytest.approx(100.0, abs=1e-9)


def test_pairing_independent_case_hand_computed():
    """Independent case computed by hand (rho = 0, ratio = 1, removed = 0).

    a = [1.0, 3.0, 1.0, 3.0], mean = 2.0, deviations = [-1, 1, -1, 1]
    b = [1.0, 1.0, 3.0, 3.0], mean = 2.0, deviations = [-1, -1, 1, 1]
    sum of product deviations = 1 - 1 - 1 + 1 = 0.0 -> cov = 0.0, rho = 0.0
    s1_2 = 4/3, s2_2 = 4/3
    ratio = (4/3 + 4/3 - 0) / (4/3 + 4/3) = 1.0
    removed_pct = 100 * (1 - 1.0) = 0.0
    """
    a = {"s1": 1.0, "s2": 3.0, "s3": 1.0, "s4": 3.0}
    b = {"s1": 1.0, "s2": 1.0, "s3": 3.0, "s4": 3.0}
    res = pairing(a, b)

    assert res["s1_2"] == pytest.approx(4.0 / 3.0, abs=1e-9)
    assert res["s2_2"] == pytest.approx(4.0 / 3.0, abs=1e-9)
    assert res["rho"] == pytest.approx(0.0, abs=1e-9)
    assert res["variance_ratio"] == pytest.approx(1.0, abs=1e-9)
    assert res["removed_pct"] == pytest.approx(0.0, abs=1e-9)


def test_pairing_partially_correlated_hand_computed():
    """Hand-computed case with rho = 0.8.

    a = [1.0, 2.0, 3.0, 4.0], mean = 2.5, deviations = [-1.5, -0.5, 0.5, 1.5]
    b = [1.0, 3.0, 2.0, 4.0], mean = 2.5, deviations = [-1.5, 0.5, -0.5, 1.5]
    s1_2 = 5/3, s2_2 = 5/3
    sum of products = 2.25 - 0.25 - 0.25 + 2.25 = 4.0
    cov = 4/3
    rho = (4/3) / (5/3) = 0.8
    2 * rho * s1 * s2 = 2 * 0.8 * (5/3) = 8/3
    s1_2 + s2_2 = 10/3
    ratio = (10/3 - 8/3) / (10/3) = (2/3) / (10/3) = 0.2
    removed_pct = 100 * (1 - 0.2) = 80.0
    """
    a = {"s1": 1.0, "s2": 2.0, "s3": 3.0, "s4": 4.0}
    b = {"s1": 1.0, "s2": 3.0, "s3": 2.0, "s4": 4.0}
    res = pairing(a, b)

    assert res["s1_2"] == pytest.approx(5.0 / 3.0, abs=1e-9)
    assert res["s2_2"] == pytest.approx(5.0 / 3.0, abs=1e-9)
    assert res["rho"] == pytest.approx(0.8, abs=1e-9)
    assert res["variance_ratio"] == pytest.approx(0.2, abs=1e-9)
    assert res["removed_pct"] == pytest.approx(80.0, abs=1e-9)


def test_pairing_zero_variance_nulls():
    """Zero variance -> nulls for all fields."""
    zero_a = {"s1": 2.0, "s2": 2.0, "s3": 2.0}
    normal_b = {"s1": 1.0, "s2": 2.0, "s3": 3.0}

    # Zero variance in candidate
    res1 = pairing(zero_a, normal_b)
    assert all(v is None for v in res1.values())

    # Zero variance in incumbent
    res2 = pairing(normal_b, zero_a)
    assert all(v is None for v in res2.values())

    # Zero variance in both
    res3 = pairing(zero_a, zero_a)
    assert all(v is None for v in res3.values())


def test_pairing_unshared_scenarios_ignored():
    """Only shared scenarios are used; unshared scenarios are excluded."""
    a = {"s1": 1.0, "s2": 2.0, "s3": 3.0, "s4": 4.0, "only_a": 999.0}
    b = {"s1": 1.0, "s2": 3.0, "s3": 2.0, "s4": 4.0, "only_b": -999.0}
    res = pairing(a, b)

    assert res["s1_2"] == pytest.approx(5.0 / 3.0, abs=1e-9)
    assert res["s2_2"] == pytest.approx(5.0 / 3.0, abs=1e-9)
    assert res["rho"] == pytest.approx(0.8, abs=1e-9)
    assert res["variance_ratio"] == pytest.approx(0.2, abs=1e-9)
    assert res["removed_pct"] == pytest.approx(80.0, abs=1e-9)


def test_pairing_insufficient_shared_scenarios():
    """Fewer than 2 shared scenarios returns all nulls."""
    res_one = pairing({"s1": 1.0}, {"s1": 2.0})
    assert all(v is None for v in res_one.values())

    res_none = pairing({"s1": 1.0}, {"s2": 2.0})
    assert all(v is None for v in res_none.values())


# ---------------------------------------------------------------------------
# selection_note
# ---------------------------------------------------------------------------


def test_selection_note_k_1_and_350_against_normal_dist():
    """selection_note for K = 1 and K = 350 against NormalDist directly."""
    # K = 1: p = (1 - 0.375) / (1 + 0.25) = 0.625 / 1.25 = 0.5 -> inv_cdf(0.5) = 0.0
    res1 = selection_note(0.05, 1)
    assert res1 is not None
    assert res1["K"] == 1
    assert res1["label"] == "indicative"
    assert res1["z_K"] == pytest.approx(0.0, abs=1e-9)
    assert res1["optimism"] == pytest.approx(0.0, abs=1e-9)

    # K = 350: p = (350 - 0.375) / (350 + 0.25) = 349.625 / 350.25
    expected_p = (350 - 0.375) / (350 + 0.25)
    expected_z = statistics.NormalDist().inv_cdf(expected_p)
    se = 0.025
    res350 = selection_note(se, 350)
    assert res350 is not None
    assert res350["K"] == 350
    assert res350["label"] == "indicative"
    assert res350["z_K"] == pytest.approx(expected_z, abs=1e-9)
    assert res350["optimism"] == pytest.approx(se * expected_z, abs=1e-9)


def test_selection_note_none_cases():
    """None if se is None or K < 1."""
    assert selection_note(None, 10) is None
    assert selection_note(0.05, 0) is None
    assert selection_note(0.05, -5) is None
    assert selection_note(None, 0) is None


def test_selection_note_calling_conventions():
    """Accepts positional k, keyword k, or keyword K."""
    res_pos = selection_note(0.04, 10)
    res_kw_k = selection_note(0.04, k=10)
    res_kw_cap = selection_note(0.04, K=10)

    assert res_pos == res_kw_k == res_kw_cap
    assert res_pos is not None
    assert res_pos["K"] == 10
    assert res_pos["label"] == "indicative"


def test_selection_note_zero_se():
    """Zero standard error gives zero optimism."""
    res = selection_note(0.0, 50)
    assert res is not None
    assert res["optimism"] == 0.0
    assert res["K"] == 50
    assert res["label"] == "indicative"
