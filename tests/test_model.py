"""Mathematical and workflow checks; independent of display implementation."""
import csv
import math
import shutil
import sys
from pathlib import Path

import numpy as np
import pytest
import sympy as sp

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "example"
sys.path.insert(0, str(ROOT))
from dsm_model import DEPENDENCY_TYPES, DSMModel, ModelError


@pytest.fixture
def project(tmp_path):
    target = tmp_path / "model"
    shutil.copytree(EXAMPLE / "data", target / "data")
    shutil.copyfile(EXAMPLE / "equations.py", target / "equations.py")
    return target


def test_sample_values_and_structure():
    r = DSMModel(EXAMPLE).evaluate()
    expected = dict(A=200, n=8, L=32768, Amem=200, C=32, B=250,
                    U=73.2421875, s=7812.5, Theta=572204.58984375)
    assert r.values == pytest.approx(expected)
    assert r.design_vector.shape == (1, 3)
    assert len(r.graph.nodes) == 9
    assert len(r.graph.edges) == 11
    assert r.existence.to_numpy().sum() == 11


def test_every_symbolic_partial_against_independent_numerical_difference():
    model = DSMModel(EXAMPLE)
    r = model.evaluate()
    for row in r.dependencies.to_dict("records"):
        x, y = row["source"], row["target"]
        function = sp.lambdify([model.symbols[k] for k in model.ids], model.equations[y], "numpy")
        v = np.array([r.values[k] for k in model.ids], dtype=float)
        column = model.ids.index(x)
        step = 1e-5 * abs(v[column])
        plus, minus = v.copy(), v.copy()
        plus[column] += step
        minus[column] -= step
        numerical_partial = (function(*plus) - function(*minus)) / (2 * step)
        assert row["partial_value"] == pytest.approx(numerical_partial, rel=2e-8, abs=1e-10)
        assert row["e"] == pytest.approx(r.values[x] / r.values[y] * numerical_partial, rel=2e-8)


def test_immediate_inputs_remain_independent_for_direct_e():
    r = DSMModel(EXAMPLE).evaluate()
    assert r.E.loc["s", "U"] == pytest.approx(-0.6)
    assert r.E.loc["s", "L"] == pytest.approx(-0.6)
    assert r.E.loc["U", "C"] == pytest.approx(5 / 3)
    # Area influences interactivity indirectly, but has no DIRECT mark there.
    assert r.existence.loc["s", "A"] == 0
    assert r.E.loc["s", "A"] == 0
    assert r.existence.loc["Theta", "s"] == 1
    assert r.E.loc["Theta", "s"] == pytest.approx(1)


def test_independent_chain_rule_check_for_future_propagation():
    model = DSMModel(EXAMPLE)
    r = model.evaluate()
    # Reference only: differentiate the fully expanded KPI, then compare to
    # local chain-rule accumulation. Neither is part of the production engine.
    expanded = {k: model.symbols[k] for k in model.design_ids}
    slopes = {k: {x: float(k == x) for x in model.design_ids} for k in model.design_ids}
    for y in model.evaluation_order:
        if y not in model.equations:
            continue
        expanded[y] = model.equations[y].xreplace({model.symbols[k]: expr for k, expr in expanded.items()})
        slopes[y] = {x: sum(float(r.E.loc[y, parent]) * slopes[parent][x]
                            for parent in model.parents[y]) for x in model.design_ids}
    subs = {model.symbols[x]: r.values[x] for x in model.design_ids}
    for y in ("s", "Theta"):
        for x in model.design_ids:
            total = float(sp.diff(expanded[y], model.symbols[x]).evalf(subs=subs))
            total *= r.values[x] / r.values[y]
            assert slopes[y][x] == pytest.approx(total, abs=1e-12)


def test_changed_design_row_updates_values_and_e(project):
    (project / "data/design_vector.csv").write_text("A;n;L\n400;8;32768\n")
    r = DSMModel(project).evaluate()
    assert r.values["C"] == pytest.approx(64)
    assert r.values["B"] == pytest.approx(500)
    assert r.E.loc["U", "C"] == pytest.approx(1.25)
    assert r.E.loc["s", "U"] == pytest.approx(-0.8)


def test_exact_integer_layer_change():
    r = DSMModel(EXAMPLE).evaluate([[200, 9, 32768]])
    assert r.values["C"] == pytest.approx(36)
    assert r.values["s"] == pytest.approx(250000 / 36)


@pytest.mark.parametrize("vector, message", [
    ([[200, 8]], "shape"),
    ([200, 8, 32768], "shape"),
    ([[200], [8], [32768]], "shape"),
    ([[200, 8.5, 32768]], "integer"),
    ([[200, 8, 0]], "greater than zero"),
    ([[math.inf, 8, 32768]], "infinity"),
    ([[200, 2, 32768]], "12.8"),
])
def test_invalid_inputs_are_reported(vector, message):
    with pytest.raises(ModelError, match=message):
        DSMModel(EXAMPLE).evaluate(vector)


def test_csv_requires_one_numeric_row_and_matching_column_order(project):
    path = project / "data/design_vector.csv"
    path.write_text("n;A;L\n8;200;32768\n")
    with pytest.raises(ModelError, match="exact order"):
        DSMModel(project).evaluate()
    path.write_text("A;n;L\n200;8;32768\n400;8;32768\n")
    with pytest.raises(ModelError, match="ONE numerical row"):
        DSMModel(project).evaluate()


def test_disabled_equation_dependency_is_not_silently_removed(project):
    path = project / "data/dependencies.csv"
    path.write_text(path.read_text().replace("C;U;1;data", "C;U;0;data"))
    with pytest.raises(ModelError, match="Missing or disabled"):
        DSMModel(project)


def test_explicit_absent_pair_does_not_create_edge(project):
    path = project / "data/dependencies.csv"
    with path.open("a") as handle:
        handle.write("A;Theta;0;cost;Explicitly absent direct link\n")
    r = DSMModel(project).evaluate()
    absent = r.dependencies.iloc[-1]
    assert absent["e_status"] == "absent"
    assert r.existence.loc["Theta", "A"] == 0
    assert r.E.loc["Theta", "A"] == 0
    assert len(r.graph.edges) == 11


@pytest.mark.parametrize("kind", DEPENDENCY_TYPES)
def test_all_five_types_are_supported(project, kind):
    path = project / "data/dependencies.csv"
    path.write_text(path.read_text().replace("A;Amem;1;spatial", f"A;Amem;1;{kind.capitalize()}"))
    r = DSMModel(project).evaluate()
    assert r.types.loc["Amem", "A"] == kind
    edge = next(e for e in r.graph.edges if e.target.name == "Amem")
    assert edge.kind == kind
    assert edge.weights["exists"] == 1
    assert edge.weights["e"] == pytest.approx(1)


def test_circular_equations_are_detected(project):
    path = project / "equations.py"
    path.write_text(path.read_text().replace('"Amem": A,', '"Amem": A + C,'))
    with pytest.raises(ModelError, match="Circular equations"):
        DSMModel(project)


def test_equations_reload_after_developer_edit(project):
    original = DSMModel(project).evaluate()
    path = project / "equations.py"
    path.write_text(path.read_text().replace('sp.Rational("1.25")', 'sp.Rational("2.50")'))
    updated = DSMModel(project).evaluate()
    assert updated.values["B"] == pytest.approx(2 * original.values["B"])
    assert updated.values["s"] == pytest.approx(2 * original.values["s"])


def toy_project(tmp_path, equation, x=1):
    target = tmp_path / "toy"
    (target / "data").mkdir(parents=True)
    (target / "data/parameters.csv").write_text(
        "id;name;role;component;unit;domain;integer\n"
        "x;Input;design;Toy;-;real;0\n"
        "y;Response;derived;Toy;-;real;0\n"
        "p;KPI;performance;Toy;-;real;0\n"
    )
    (target / "data/design_vector.csv").write_text(f"x\n{x}\n")
    (target / "data/dependencies.csv").write_text(
        "source;target;exists;type\nx;y;1;data\ny;p;1;data\n"
    )
    (target / "equations.py").write_text(
        "def build_equations(symbols):\n"
        "    x, y = symbols['x'], symbols['y']\n"
        f"    return {{'y': {equation}, 'p': 2*y}}\n"
    )
    return target


def test_existing_dependency_can_have_zero_sensitivity(tmp_path):
    r = DSMModel(toy_project(tmp_path, "(x-1)**2 + 1")).evaluate()
    assert r.existence.loc["y", "x"] == 1
    assert r.E.loc["y", "x"] == 0
    assert len(r.graph.edges) == 2


@pytest.mark.parametrize("equation, x", [("x - 1", 1), ("x + 1", 0)])
def test_zero_reference_is_marked_undefined_not_absent(tmp_path, equation, x):
    with pytest.warns(RuntimeWarning, match="zero reference"):
        r = DSMModel(toy_project(tmp_path, equation, x)).evaluate()
    assert r.existence.loc["y", "x"] == 1
    assert math.isnan(r.E.loc["y", "x"])
    assert r.dependencies.iloc[0]["partial_value"] == 1
    assert r.dependencies.iloc[0]["e_status"] == "undefined_zero_reference"


def test_export_preserves_original_input_and_matrix_orientation(tmp_path):
    original = (EXAMPLE / "data/design_vector.csv").read_bytes()
    r = DSMModel(EXAMPLE).evaluate()
    out = r.export(tmp_path / "outputs")
    assert (EXAMPLE / "data/design_vector.csv").read_bytes() == original
    with (out / "E_direct.csv").open() as handle:
        rows = list(csv.DictReader(handle, delimiter=";"))
    u = next(row for row in rows if row["dependent_parameter"] == "U")
    assert float(u["C"]) == pytest.approx(5 / 3)
    with (out / "design_vector_used.csv").open() as handle:
        assert list(csv.reader(handle, delimiter=";")) == [
            ["A", "n", "L"], ["200.0", "8.0", "32768.0"]
        ]
