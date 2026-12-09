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
    _bottleneck_note,
    compare_modes,
    evaluate_state,
    plot_mode_comparison,
    save_mode_comparison,
)
from dsm_model import DSMModel, ModelError


def _named_model():
    return DSMModel.from_excel(
        ROOT / "inputs" / "craftwerk_parameters_named.xlsx",
        ROOT / "inputs" / "craftwerk_dependencies_named.xlsx",
    )


def test_evaluate_state_rejects_unknown_parameter_and_preserves_workbook():
    params_path = ROOT / "inputs" / "craftwerk_parameters_named.xlsx"
    before = params_path.read_bytes()
    model = _named_model()
    with pytest.raises(ModelError, match="Unknown design parameter"):
        evaluate_state(model, {"NOT_A_REAL_ID": 1.0})
    assert params_path.read_bytes() == before


def test_compare_modes_regimes_and_finite_difference_agreement():
    model = _named_model()
    comp = compare_modes(model, interactive_users=1.0, throughput_users=100.0)

    assert _bottleneck_note(comp.interactive) == "memory-bound"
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
    assert "memory-bound working state" in texts
    assert "compute-bound working state" in texts
    for kpi in comp.E_interactive.index:
        assert kpi in texts
    matplotlib.pyplot.close(fig)

    out_dir = save_mode_comparison(comp, tmp_path, min_abs_e=0.05, shift_threshold=0.50)
    for fname in (
        "mode_comparison.png",
        "mode_comparison.svg",
        "mode_comparison_kpis.csv",
        "mode_comparison_sensitivities.csv",
    ):
        fpath = out_dir / fname
        assert fpath.exists() and fpath.stat().st_size > 0

    kpi_csv = pd.read_csv(out_dir / "mode_comparison_kpis.csv", sep=";", index_col=0)
    assert set(kpi_csv.index) == set(comp.E_interactive.index)
    sens_csv = pd.read_csv(out_dir / "mode_comparison_sensitivities.csv", sep=";", index_col=0)
    assert len(sens_csv) == len(model.design_ids)
