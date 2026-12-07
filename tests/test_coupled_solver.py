"""Checks for the feedback-loop solver (coupled_solver.py)."""
import math
import sys
from pathlib import Path

import pytest
import sympy as sp

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from coupled_solver import solve_coupled_block


def symbols(*names):
    return {name: sp.Symbol(name) for name in names}


def test_linear_loop_gives_the_exact_solution():
    # x = 0.5 y + a and y = 0.5 x + 1 with a = 1. By hand: x = y = 2.
    s = symbols("x", "y", "a")
    equations = {"x": 0.5 * s["y"] + s["a"], "y": 0.5 * s["x"] + 1}
    values, sweeps, step = solve_coupled_block(["x", "y"], equations, s, {"a": 1.0})
    assert values["x"] == pytest.approx(2.0, rel=1e-9)
    assert values["y"] == pytest.approx(2.0, rel=1e-9)
    assert sweeps > 1 and step == 1.0


def test_heat_loop_satisfies_both_equations():
    # Leakage power grows with temperature; temperature grows with power.
    s = symbols("P", "T", "T0", "R")
    equations = {"P": 50 * sp.exp(0.01 * (s["T"] - 300)), "T": s["T0"] + s["R"] * s["P"]}
    values, _, _ = solve_coupled_block(["P", "T"], equations, s, {"T0": 300.0, "R": 0.1})
    P, T = values["P"], values["T"]
    assert T == pytest.approx(300 + 0.1 * P, rel=1e-9)
    assert P == pytest.approx(50 * math.exp(0.01 * (T - 300)), rel=1e-9)


def test_overshooting_loop_is_solved_with_smaller_steps():
    # x = y and y = 5 - 1.5 x: each full step overshoots by 1.5x, so full steps blow up.
    # Half steps settle on the same answer as the hand solution x = y = 2.
    s = symbols("x", "y")
    equations = {"x": s["y"], "y": 5 - 1.5 * s["x"]}
    values, _, step = solve_coupled_block(["x", "y"], equations, s, {})
    assert step < 1
    assert values["x"] == pytest.approx(2.0, rel=1e-8)


def test_thermal_runaway_is_reported_not_invented():
    # Same loop with a much worse heat path: T - 300 = 50 exp(0.05 (T - 300)) has no solution.
    s = symbols("P", "T", "T0", "R")
    equations = {"P": 50 * sp.exp(0.05 * (s["T"] - 300)), "T": s["T0"] + s["R"] * s["P"]}
    with pytest.raises(ValueError):
        solve_coupled_block(["P", "T"], equations, s, {"T0": 300.0, "R": 1.0})
