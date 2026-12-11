"""Tests for the KPI DSM: one workbook design, or an interactive vs. a throughput design."""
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
    INVERTED_KPIS,
    NOT_CLASSIFIED,
    _bottleneck_note,
    _kpi_value_text,
    _select_columns,
    design_parameter_type,
    compare_modes,
    evaluate_state,
    plot_mode_comparison,
    save_mode_comparison,
)
from dsm_model import DSMModel, ModelError
from dsm_plot import e_label

MODEL = DSMModel.from_excel(ROOT / "inputs" / "craftwerk_parameters_updated_new.xlsx",
                            ROOT / "inputs" / "craftwerk_dependencies_updated.xlsx")
FEWER_LAYERS = {"MEM_layers": 3.0}          # fewer users fit -> memory-bandwidth-bound
WORKBOOK = compare_modes(MODEL)             # single design: the workbook (compute-bound)


def _texts(fig):
    return [t.get_text() for t in fig.findobj(matplotlib.text.Text)]


def test_evaluate_state_rejects_unknown_parameter_and_preserves_workbook():
    params_path = ROOT / "inputs" / "craftwerk_parameters_updated_new.xlsx"
    before = params_path.read_bytes()
    with pytest.raises(ModelError, match="Unknown design parameter"):
        evaluate_state(MODEL, {"NOT_A_REAL_ID": 1.0})
    assert params_path.read_bytes() == before


def test_two_designs_and_finite_difference_agreement():
    comp = compare_modes(MODEL, interactive_overrides=FEWER_LAYERS)
    assert not comp.single and WORKBOOK.single
    assert comp.interactive.values["MEM_layers"] == 3.0 and comp.throughput.values["MEM_layers"] == 4.0
    assert _bottleneck_note(comp.interactive) == "memory-bandwidth-bound"
    assert _bottleneck_note(comp.throughput) == "compute-bound"
    assert comp.interactive.values["STK_users"] < comp.throughput.values["STK_users"]
    # Bottleneck flip seen in the sensitivities
    assert comp.E_interactive.loc["STK_interactivity", "MIF_rate_conn"] > 0.8
    assert abs(comp.E_interactive.loc["STK_interactivity", "CMP_freq"]) < 0.05
    assert comp.E_throughput.loc["STK_throughput", "CMP_freq"] > 0.8
    assert comp.E_throughput.loc["STK_interactivity", "MEM_layers"] < -2.0

    # Analytical totals (linear system incl. the loop) against a +0.01 % re-solve.
    eps = 1e-4
    workbook = dict(zip(MODEL.design_ids, MODEL.read_design_vector()[0]))
    for overrides, result, E in ((FEWER_LAYERS, comp.interactive, comp.E_interactive),
                                 ({}, comp.throughput, comp.E_throughput)):
        for lever in ("LOG_area", "CMP_freq", "MIF_conn_density", "EXT_temp_top"):
            pert = evaluate_state(MODEL, {**overrides, lever: float(workbook[lever]) * (1.0 + eps)})
            for kpi in E.index:
                y0, y1 = float(result.values[kpi]), float(pert.values[kpi])
                assert ((y1 - y0) / y0) / eps == pytest.approx(float(E.loc[kpi, lever]), rel=1e-2, abs=1e-3)


def test_workbook_design_draws_one_panel_and_writes_csvs(tmp_path):
    fig = plot_mode_comparison(WORKBOOK, min_abs_e=0.05)
    texts = _texts(fig)
    joined = " ".join(texts)
    assert "Workbook design" in texts and "Throughput design" not in texts and "Interactive design" not in texts
    assert "compute-bound" in joined and "users fit" in joined and "requested" not in joined
    assert "Tokens per joule" in texts and "Tokens per euro" in texts and "Energy/token" not in texts
    for kpi in WORKBOOK.E_interactive.index:              # IDs never on the figure
        assert f"({kpi})" not in joined
    assert len(fig.axes) == 1
    matplotlib.pyplot.close(fig)

    out_dir = save_mode_comparison(WORKBOOK, tmp_path, min_abs_e=0.05)
    for fname in ("mode_comparison.png", "mode_comparison.svg", "mode_comparison_kpis.csv",
                  "mode_comparison_sensitivities.csv", "mode_comparison_regimes.csv"):
        assert (out_dir / fname).exists() and (out_dir / fname).stat().st_size > 0
    kpis = pd.read_csv(out_dir / "mode_comparison_kpis.csv", sep=";", index_col=0)
    assert set(kpis.index) == set(WORKBOOK.E_interactive.index) and "value" in kpis.columns
    assert kpis.loc["STK_energy_token", "value"] == pytest.approx(WORKBOOK.interactive.values["STK_energy_token"])
    sens = pd.read_csv(out_dir / "mode_comparison_sensitivities.csv", sep=";", index_col=0)
    assert len(sens) == len(MODEL.design_ids) and "STK_users" in sens.columns
    regimes = pd.read_csv(out_dir / "mode_comparison_regimes.csv", sep=";", index_col=0)
    assert list(regimes.columns) == ["workbook"]


def test_energy_and_cost_rows_are_shown_inverted_so_blue_means_better():
    e = float(WORKBOOK.E_interactive.loc["STK_energy_token", "CMP_voltage"])
    assert e > 0.5                                          # higher voltage: more energy per token
    fig = plot_mode_comparison(WORKBOOK, columns=["CMP_voltage"])
    texts = _texts(fig)
    assert e_label(-e) in texts and e_label(e) not in texts  # shown as tokens per joule: sign flipped
    assert "KPI improves (e > 0)" in texts
    matplotlib.pyplot.close(fig)
    energy = WORKBOOK.interactive.values["STK_energy_token"]
    assert _kpi_value_text(MODEL, "STK_energy_token", energy) == f"{1 / energy:,.1f} tokens/J"
    assert set(INVERTED_KPIS) == {"STK_energy_token", "STK_cost_token"}


def test_groups_in_order_chiplet_level_then_higher_level_then_external():
    chiplet, higher, external = ([key for key in MODEL.design_ids if design_parameter_type(MODEL, key) == name]
                                 for name in DESIGN_PARAMETER_TYPES)
    assert (len(chiplet), len(higher), len(external)) == (12, 17, 40)
    strong = lambda key: abs(WORKBOOK.E_interactive[key]).max() >= 0.2
    cols = _select_columns(WORKBOOK, min_abs_e=0.2, sort="workbook")
    # chiplet level first, all of them; then the strong higher level and external inputs; workbook order
    assert cols == chiplet + [k for k in higher if strong(k)] + [k for k in external if strong(k)]
    assert len(cols) > 12
    assert _select_columns(WORKBOOK, min_abs_e=0.0, sort="workbook") == chiplet + higher + external
    fig = plot_mode_comparison(WORKBOOK, min_abs_e=0.2)
    joined = " ".join(_texts(fig))
    assert "Chiplet level design parameters (12)" in joined
    assert "Higher level design parameters (" in joined and "of 17 shown)" in joined
    assert "External effects (" in joined and "of 40 shown)" in joined
    matplotlib.pyplot.close(fig)
    table = WORKBOOK.sensitivity_table
    assert list(table.index) == chiplet + higher + external
    assert list(table["design_parameter_type"][:12]) == [DESIGN_PARAMETER_TYPES[0]] * 12


def test_column_order_does_not_change_when_inputs_change():
    """The KPI DSM keeps its columns in place; only the cell values change."""
    reference = (_select_columns(WORKBOOK, 0.0, "workbook"), list(WORKBOOK.sensitivity_table.index))
    for interactive, throughput in [(FEWER_LAYERS, {}), ({"CMP_tiles": 512}, {"MEM_layers": 5})]:
        comp = compare_modes(MODEL, interactive, throughput)
        assert (_select_columns(comp, 0.0, "workbook"), list(comp.sensitivity_table.index)) == reference
    assert plot_mode_comparison.__kwdefaults__["sort"] == "workbook"


def test_design_parameter_type_reads_the_workbook_column():
    model = DSMModel.from_excel(ROOT / "inputs" / "craftwerk_parameters_updated_new.xlsx",
                                ROOT / "inputs" / "craftwerk_dependencies_updated.xlsx")
    assert {design_parameter_type(model, key) for key in model.design_ids} == set(DESIGN_PARAMETER_TYPES)
    assert design_parameter_type(model, "MEM_layers") == "Chiplet level design parameters"
    assert design_parameter_type(model, "EXT_context_length") == "Higher level design parameters"
    assert design_parameter_type(model, "EXT_cost_energy") == "External effects"
    model.meta["MEM_layers"]["design_parameter_type"] = "  chiplet LEVEL design parameters "   # case/space tolerant
    assert design_parameter_type(model, "MEM_layers") == DESIGN_PARAMETER_TYPES[0]
    model.meta["MEM_layers"]["design_parameter_type"] = ""                                  # blank: own group, last
    assert design_parameter_type(model, "MEM_layers") == NOT_CLASSIFIED


def test_two_panels_fixed_columns_title_and_notes():
    comp = compare_modes(MODEL, interactive_overrides=FEWER_LAYERS, throughput_overrides={"CMP_tiles": 512})
    fig = plot_mode_comparison(comp, columns=["EXT_context_length", "MEM_layers", "EXT_cost_energy"],
                               shift_threshold=None, title="Iteration 1", header_notes=("Top: changed.",))
    texts = _texts(fig)
    joined = " ".join(texts)
    assert "Iteration 1" in joined and "Top: changed." in joined and "Differs strongly" not in joined
    assert "Interactive design" in texts and "Throughput design" in texts and len(fig.axes) == 2
    labels = [MODEL.meta[k]["name"] for k in ("MEM_layers", "EXT_context_length", "EXT_cost_energy")]
    positions = [texts.index(label) for label in labels]
    assert positions == sorted(positions)                                   # put in group order
    matplotlib.pyplot.close(fig)
    fig = plot_mode_comparison(comp)                                        # default: outlines between designs
    assert any("Differs strongly between the designs" in t for t in _texts(fig))
    matplotlib.pyplot.close(fig)


def test_slide_options_bare_labels_and_boxed_cells():
    comp = compare_modes(MODEL, interactive_overrides=FEWER_LAYERS)
    chiplet = [k for k in MODEL.design_ids if design_parameter_type(MODEL, k) == DESIGN_PARAMETER_TYPES[0]]
    fig = plot_mode_comparison(comp, columns=chiplet, bare=True, shift_threshold=None,
                               panel_labels=("Interactive, step 1", "Workbook"),
                               boxed=((0, "STK_interactivity", "MIF_rate_conn"),))
    texts = _texts(fig)
    assert "Interactive, step 1" in texts and "Workbook" in texts and "Interactive design" not in texts
    assert not any(t.startswith("Inputs → KPIs") or t.startswith("Cell = ") for t in texts)   # bare: no title/legend
    label = e_label(float(comp.E_interactive.loc["STK_interactivity", "MIF_rate_conn"]))
    bold = [t for t in fig.findobj(matplotlib.text.Text) if t.get_text() == label and t.get_weight() == "bold"]
    assert bold                                                                               # boxed cell is bold
    matplotlib.pyplot.close(fig)
