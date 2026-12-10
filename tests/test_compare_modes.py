"""Tests for Interactive vs. Throughput operating-mode comparison."""
import sys
from pathlib import Path

import matplotlib
import pandas as pd
import pytest

matplotlib.use("Agg")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from compare_modes import (
    DESIGN_PARAMETER_TYPES,
    NOT_CLASSIFIED,
    _bottleneck_note,
    _select_columns,
    design_parameter_type,
    compare_modes,
    evaluate_state,
    plot_mode_comparison,
    save_mode_comparison,
)
from dsm_model import DSMModel, ModelError


def _named_model():
    return DSMModel.from_excel(
        ROOT / "inputs" / "craftwerk_parameters_updated_new.xlsx",
        ROOT / "inputs" / "craftwerk_dependencies_updated.xlsx",
    )


def test_evaluate_state_rejects_unknown_parameter_and_preserves_workbook():
    params_path = ROOT / "inputs" / "craftwerk_parameters_updated_new.xlsx"
    before = params_path.read_bytes()
    model = _named_model()
    with pytest.raises(ModelError, match="Unknown design parameter"):
        evaluate_state(model, {"NOT_A_REAL_ID": 1.0})
    assert params_path.read_bytes() == before


def test_compare_modes_regimes_and_finite_difference_agreement():
    model = _named_model()
    comp = compare_modes(model, interactive_users=1.0, throughput_users=100.0)

    assert _bottleneck_note(comp.interactive) == "memory-bandwidth-bound"
    assert _bottleneck_note(comp.throughput) == "compute-bound"

    # Regime-flip expectations
    assert comp.E_interactive.loc["STK_interactivity", "MEM_layers"] > 0.5
    assert comp.E_throughput.loc["STK_interactivity", "MEM_layers"] < -2.0
    assert abs(comp.E_interactive.loc["STK_throughput", "CMP_freq"]) < 0.05
    assert comp.E_throughput.loc["STK_throughput", "CMP_freq"] > 0.8

    # Cross-check analytical linear system totals against +0.01% brute-force re-solve
    # on continuous design levers (integer inputs like MEM_layers enforce integer values).
    eps = 1e-4
    base_map = {
        "interactive": (1.0, comp.interactive, comp.E_interactive),
        "throughput": (100.0, comp.throughput, comp.E_throughput),
    }
    base_vec = model.read_design_vector()
    idx = {k: i for i, k in enumerate(model.design_ids)}

    for _, (users, base_res, e_mat) in base_map.items():
        for lever in ("LOG_area", "CMP_freq", "MIF_conn_density", "EXT_temp_top"):
            x0 = float(base_vec[0, idx[lever]])
            pert = evaluate_state(model, {"EXT_users_req": users, lever: x0 * (1.0 + eps)})
            for kpi in e_mat.index:
                y0 = float(base_res.values[kpi])
                y1 = float(pert.values[kpi])
                fd = ((y1 - y0) / y0) / eps
                analytic = float(e_mat.loc[kpi, lever])
                assert fd == pytest.approx(analytic, rel=1e-2, abs=1e-3)

    # Discrete step check for integer MEM_layers (4 -> 5): verify regime-flip direction.
    step_int = evaluate_state(model, {"EXT_users_req": 1.0, "MEM_layers": 5.0})
    step_thr = evaluate_state(model, {"EXT_users_req": 100.0, "MEM_layers": 5.0})
    assert step_int.values["STK_interactivity"] > comp.interactive.values["STK_interactivity"]
    assert step_thr.values["STK_interactivity"] < comp.throughput.values["STK_interactivity"]


def test_plot_and_save_mode_comparison(tmp_path):
    model = _named_model()
    comp = compare_modes(model, interactive_users=1.0, throughput_users=100.0)

    fig = plot_mode_comparison(comp, min_abs_e=0.05, shift_threshold=0.50)
    texts = " ".join(t.get_text() for t in fig.findobj(matplotlib.text.Text))
    assert "memory-bandwidth-bound" in texts
    assert "compute-bound" in texts
    assert "capacity-capped" in texts          # 100 users requested, fewer fit: must be said
    for kpi in comp.E_interactive.index:       # names only on the figure (IDs are in the CSVs)
        assert model.meta[kpi]["name"] in texts
        assert f"({kpi})" not in texts
    matplotlib.pyplot.close(fig)

    out_dir = save_mode_comparison(comp, tmp_path, min_abs_e=0.05, shift_threshold=0.50)
    for fname in (
        "mode_comparison.png",
        "mode_comparison.svg",
        "mode_comparison_kpis.csv",
        "mode_comparison_sensitivities.csv",
        "mode_comparison_regimes.csv",
    ):
        fpath = out_dir / fname
        assert fpath.exists() and fpath.stat().st_size > 0

    kpi_csv = pd.read_csv(out_dir / "mode_comparison_kpis.csv", sep=";", index_col=0)
    assert set(kpi_csv.index) == set(comp.E_interactive.index)
    sens_csv = pd.read_csv(out_dir / "mode_comparison_sensitivities.csv", sep=";", index_col=0)
    assert len(sens_csv) == len(model.design_ids)

    regimes = pd.read_csv(out_dir / "mode_comparison_regimes.csv", sep=";", index_col=0)
    assert str(regimes.loc["capacity_capped", "interactive"]) == "False"
    assert str(regimes.loc["capacity_capped", "throughput"]) == "True"


def test_groups_in_order_chiplet_level_then_higher_level_then_external():
    model = _named_model()
    comp = compare_modes(model, interactive_users=1.0, throughput_users=100.0)
    chiplet, higher, external = ([key for key in model.design_ids if design_parameter_type(model, key) == name]
                                 for name in DESIGN_PARAMETER_TYPES)
    assert (len(chiplet), len(higher), len(external)) == (12, 18, 40)   # workbook column design_parameter_type
    strong = lambda key: max(abs(comp.E_interactive[key]).max(), abs(comp.E_throughput[key]).max()) >= 0.2
    cols = _select_columns(comp, min_abs_e=0.2, sort="workbook")
    # chiplet level first, all of them (also when |e| is small); then the strong higher level and
    # external inputs; every group in workbook order
    assert cols == chiplet + [k for k in higher if strong(k)] + [k for k in external if strong(k)]
    assert len(cols) > 12
    # with no threshold every input is shown, same group order
    assert _select_columns(comp, min_abs_e=0.0, sort="workbook") == chiplet + higher + external
    fig = plot_mode_comparison(comp, min_abs_e=0.2)
    texts = " ".join(t.get_text() for t in fig.findobj(matplotlib.text.Text))
    assert "Chiplet level design parameters (12)" in texts
    assert "Higher level design parameters (" in texts and "of 18 shown)" in texts
    assert "External effects (" in texts and "of 40 shown)" in texts
    matplotlib.pyplot.close(fig)
    table = comp.sensitivity_table
    assert list(table.index) == chiplet + higher + external
    assert list(table["design_parameter_type"][:12]) == [DESIGN_PARAMETER_TYPES[0]] * 12


def test_column_order_does_not_change_when_inputs_change(monkeypatch):
    """The KPI DSM keeps its columns in place; only the cell values change."""
    model = _named_model()
    base = model.read_design_vector()
    index = {key: i for i, key in enumerate(model.design_ids)}

    def columns(overrides, interactive_users, throughput_users):
        vector = base.copy()
        for key, value in overrides.items():
            vector[0, index[key]] = value
        monkeypatch.setattr(model, "read_design_vector", lambda: vector.copy())
        comp = compare_modes(model, interactive_users=interactive_users, throughput_users=throughput_users)
        return _select_columns(comp, min_abs_e=0.0, sort="workbook"), list(comp.sensitivity_table.index)

    reference = columns({}, 1.0, 100.0)
    # these cases reshuffled the columns when they were ranked by |e|
    for overrides, users in [({}, (4.0, 50.0)), ({"MEM_layers": 8}, (1.0, 100.0)),
                             ({"CMP_tiles": 2 * base[0, index["CMP_tiles"]]}, (1.0, 100.0))]:
        assert columns(overrides, *users) == reference
    assert plot_mode_comparison.__kwdefaults__["sort"] == "workbook"


def test_design_parameter_type_reads_the_workbook_column():
    model = _named_model()
    assert {design_parameter_type(model, key) for key in model.design_ids} == set(DESIGN_PARAMETER_TYPES)
    assert design_parameter_type(model, "MEM_layers") == "Chiplet level design parameters"
    assert design_parameter_type(model, "EXT_users_req") == "Higher level design parameters"
    assert design_parameter_type(model, "EXT_cost_energy") == "External effects"
    model.meta["MEM_layers"]["design_parameter_type"] = "  chiplet LEVEL design parameters "   # case/space tolerant
    assert design_parameter_type(model, "MEM_layers") == DESIGN_PARAMETER_TYPES[0]
    model.meta["MEM_layers"]["design_parameter_type"] = ""                                  # blank: own group, last
    assert design_parameter_type(model, "MEM_layers") == NOT_CLASSIFIED
