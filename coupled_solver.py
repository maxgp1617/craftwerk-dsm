"""Solve a feedback loop (coupled block) by repeated substitution.

Why this is needed
    Most parameters can be calculated one after another: inputs first, then
    everything that only uses known values. A feedback loop breaks that, e.g.

        STK_power -> MEM_temp_max -> MEM_refresh_share -> MIF_bw_eff -> MIF_time_read
                  -> STK_time_memory -> STK_time_token -> STK_interactivity -> CMP_power -> STK_power

    Chip power sets the temperature, the temperature sets DRAM refresh, refresh
    sets bandwidth and speed, and speed sets power again. Every parameter in the
    loop needs another one that is not known yet. sequencing.py finds these
    loops ("coupled blocks"); this file calculates them.

How it works
    1. Everything outside the loop is already known and stays fixed.
    2. Start "cold": every loop parameter at 0 (no power, no refresh loss, ...).
    3. One sweep = calculate every loop parameter once with its own equation,
       in calculation order, always using the newest values.
    4. Repeat until a sweep changes no parameter by more than 1e-10 (relative).
       The values then satisfy all loop equations at the same time.

    This is fixed-point iteration (Gauss-Seidel). It settles when a change sent
    round the loop comes back smaller (loop gain below 1). For the Craftwerk loop
    at the v2 design point the gain is about 0.78: hotter means more leakage and
    refresh power (which reinforces), but also slower tokens and so less compute
    power (which counteracts).

Smaller steps when full steps overshoot
    Near a thermal limit, a full step can overshoot so far that the values blow
    up, although a steady state exists. Then the solver starts again from cold
    and moves each value only part of the way to its newly calculated value:

        value = old + step * (calculated - old),   step = 1/2, 1/4, 1/8, 1/16

    This changes how fast it gets there, not where it ends: every step size
    gives the same answer. If no step size settles, there is no steady state to
    be found (e.g. thermal runaway); an error is raised and no number is returned.
"""
from __future__ import annotations

import math

import sympy as sp

STEPS = (1.0, 0.5, 0.25, 0.125, 0.0625)


def solve_coupled_block(block, equations, symbols, known, tolerance=1e-10, max_sweeps=20000):
    """Return ({id: value}, sweeps, step) for the parameters of one feedback loop.

    block      IDs of the loop parameters, in calculation order
    equations  {id: sympy expression} for every loop parameter
    symbols    {id: sympy Symbol}
    known      {id: number} for the parameters outside the loop that it uses
    Raises ValueError when no step size settles.
    """
    # Fill in the known outside values once and turn each equation into a fast
    # Python function of the loop parameters only.
    loop_symbols = [symbols[key] for key in block]
    fixed = {symbols[key]: value for key, value in known.items()}
    functions = {key: sp.lambdify(loop_symbols, equations[key].subs(fixed), "math") for key in block}

    for step in STEPS:
        values = {key: 0.0 for key in block}
        try:
            for sweep in range(1, max_sweeps + 1):
                largest_change = 0.0
                for key in block:
                    calculated = float(functions[key](*(values[k] for k in block)))
                    new = values[key] + step * (calculated - values[key])
                    if not math.isfinite(new):
                        raise OverflowError(f"{key} became infinite")
                    largest_change = max(largest_change, abs(new - values[key]) / max(abs(new), 1e-300))
                    values[key] = new
                if largest_change < tolerance:
                    return values, sweep, step
        except (ZeroDivisionError, OverflowError, ValueError):
            continue  # blew up: start again with a smaller step
    raise ValueError(f"no steady state found (tried steps 1 to {STEPS[-1]}, up to {max_sweeps} "
                     "sweeps each); the loop may run away at this design point.")
