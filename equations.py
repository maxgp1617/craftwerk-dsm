"""Developer-editable equations for the numerical illustrative example.

Each output is defined in terms of its IMMEDIATE inputs. Do not substitute
intermediate equations here: the DSM stores direct partial sensitivities.
SymPy expressions let the engine differentiate before numerical substitution.
All coefficients and design values are illustrative Illustrative placeholders.
"""

import sympy as sp


def build_equations(symbols):
    A, n, L = (symbols[key] for key in ("A", "n", "L"))
    Amem, C, B, U, s = (symbols[key] for key in ("Amem", "C", "B", "U", "s"))

    # Exact coefficients; no new model parameters are introduced.
    memory_density = sp.Rational("0.02")     # GB / (mm² * layer)
    bandwidth_density = sp.Rational("1.25")  # TB / (s * mm²)
    weight_memory = sp.Rational("12.8")      # GB
    context_memory = sp.Rational("0.000008") # GB / (token * user)
    tb_to_gb = sp.Integer(1000)

    return {
        "Amem": A,
        "C": memory_density * n * Amem,
        "B": bandwidth_density * A,
        "U": (C - weight_memory) / (L * context_memory),
        "s": tb_to_gb * B / (weight_memory + U * L * context_memory),
        "Theta": U * s,
    }


def validate_state(values):
    """Model-specific feasibility checks, separate from numerical derivatives."""
    if "C" in values and values["C"] <= 12.8:
        raise ValueError(
            "Illustrative model needs memory capacity C > 12.8 GB to store the weights "
            "and serve users. Increase A or n."
        )
