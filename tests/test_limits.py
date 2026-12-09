"""Exceeded min/max limits on calculated parameters: kept, labelled and traced back.

Template example (rows 8-16): A = 200, n = 8, Amem = A, C = 0.02*n*Amem = 32,
U = (C - 12.8)/(L*8e-6) = 73.24, s and Theta are the KPIs.
Column O is the maximum, column N the minimum.
"""
import math
import sys
from pathlib import Path

import matplotlib
import pytest

matplotlib.use("Agg")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from dsm_model import DSMModel
from dsm_html import build_viewer_data, input_kpi_summary
from dsm_plot import plot_dsm
from limits import exceeded_limits, limit_traceback
from test_excel import edit_workbook, filled, workbooks  # noqa: F401  (fixtures)


def test_calculated_value_above_maximum_is_kept_and_downstream_runs(filled):
    edit_workbook(filled[0], [("O12", 20)])  # C = 32 > max 20
    r = DSMModel.from_excel(*filled).evaluate()
    assert r.values["C"] == pytest.approx(32)
    assert r.parameters.loc["C", "calculation_status"] == "available"
    assert r.parameters.loc["C", "limit_status"] == "above maximum"
    assert r.parameters.loc["B", "limit_status"] == "within limits"
    assert r.parameters.loc["U", "calculation_status"] == "available"   # not blocked
    assert math.isfinite(r.E.loc["C", "n"])                                # sensitivities kept
    issue = r.issues.loc[r.issues.code == "limit_exceeded"]
    assert list(issue["item"]) == ["C"] and list(issue["severity"]) == ["warning"]
    assert "by 12" in issue["message"].iloc[0] and "+60.0%" in issue["message"].iloc[0]


def test_traceback_ranks_inputs_and_estimates_the_fix(filled):
    edit_workbook(filled[0], [("O12", 20)])
    r = DSMModel.from_excel(*filled).evaluate()
    table = limit_traceback(r)
    # C = 0.02*n*A: e_total = 1 for both A and n. Back to 20 needs C -37.5 %,
    # so each input must change by -37.5 % / 1 (outside the linear range).
    assert set(table["input"]) == {"A", "n"}
    assert table["e_total"].tolist() == pytest.approx([1, 1])
    assert table["input_change_needed_pct"].tolist() == pytest.approx([-37.5, -37.5])
    assert table["note"].str.contains("large change").all()
    # U = (C - 12.8)/(L*8e-6): e_U,C = 32/19.2, so a -37.5 % change in n moves U by -62.5 %.
    assert "s_effect_pct" in table and "Theta_effect_pct" in table


def test_value_below_minimum_is_labelled_with_needed_increase(filled):
    edit_workbook(filled[0], [("N14", 100)])  # U = 73.24 < min 100
    r = DSMModel.from_excel(*filled).evaluate()
    assert r.parameters.loc["U", "limit_status"] == "below minimum"
    row = limit_traceback(r).set_index("input").loc["n"]
    needed = 100 / r.values["U"] - 1
    assert row["input_change_needed_pct"] == pytest.approx(100 * needed / row["e_total"])
    assert row["input_change_needed_pct"] > 0


def test_limit_inside_feedback_loop_keeps_solved_value(filled):
    edit_workbook(filled[0], [("K11", "A + C"), ("O11", 200)])  # Amem = 200/0.84 = 238.1 > 200
    r = DSMModel.from_excel(*filled).evaluate()
    assert r.values["Amem"] == pytest.approx(200 / 0.84)
    assert r.parameters.loc["Amem", "limit_status"] == "above maximum"
    # Amem = A/(1 - 0.02n): n reaches Amem only through the loop (no direct edge),
    # with total e = 0.02n/(1 - 0.02n) = 0.16/0.84. A stays proportional: e = 1.
    table = limit_traceback(r).set_index("input")
    assert table.loc["n", "e_total"] == pytest.approx(0.16 / 0.84)
    assert table.loc["A", "e_total"] == pytest.approx(1)


def test_input_limits_stay_hard_errors(filled):
    edit_workbook(filled[0], [("O8", 100)])  # input A = 200 > max 100
    r = DSMModel.from_excel(*filled).evaluate()
    assert r.parameters.loc["A", "calculation_status"] == "invalid_value"
    assert exceeded_limits(r) == []


def test_no_limits_no_labels(filled):
    r = DSMModel.from_excel(*filled).evaluate()
    assert exceeded_limits(r) == [] and limit_traceback(r).empty
    data = build_viewer_data(r)
    assert data["limits"] == [] and input_kpi_summary(r)["limited"] == []


def test_viewer_and_figure_label_the_exceeded_limit(filled, tmp_path):
    edit_workbook(filled[0], [("O12", 20)])
    r = DSMModel.from_excel(*filled).evaluate()
    data = build_viewer_data(r)
    (entry,) = data["limits"]
    assert entry["id"] == "C" and "C = 32" in entry["text"] and "max 20" in entry["text"]
    assert [lever["input"] for lever in entry["levers"]] == ["A", "n"]
    assert {cause["source"] for cause in entry["causes"]} == {"n", "Amem"}
    assert input_kpi_summary(r)["limited"] == ["C"]
    kpis = {node["id"]: node["infeasible"] for node in data["parameters"] if node["role"] == "performance"}
    assert kpis == {"s": ["C"], "Theta": ["C"]}
    figure = plot_dsm(r, order=r.sequence.order, feedback_blocks=r.sequence.feedback_blocks)
    texts = " ".join(text.get_text() for text in figure.findobj(matplotlib.text.Text))
    assert "LIMIT EXCEEDED: C = 32" in texts and "D!" in texts
    r.export(tmp_path)
    assert (tmp_path / "limit_traceback.csv").read_text().count("\nC;") == 2


def test_dsm_excerpt_keeps_order_values_and_labels(filled):
    edit_workbook(filled[0], [("O12", 20)])
    r = DSMModel.from_excel(*filled).evaluate()
    figure = plot_dsm(r, order=r.sequence.order, feedback_blocks=r.sequence.feedback_blocks,
                      subset=["n", "Amem", "C", "U"])
    texts = [text.get_text() for text in figure.findobj(matplotlib.text.Text)]
    assert "Excerpt: 4 of" in " ".join(texts) and "D!" in texts
    assert not any("(A)" in text for text in texts)  # A is left out of the excerpt


def test_folded_dsm_drops_only_empty_input_rows(filled):
    from matplotlib.patches import Rectangle
    from dsm_plot import foldable_inputs, plot_structural_dsm
    r = DSMModel.from_excel(*filled).evaluate()
    status = dict(r.parameters["calculation_status"])
    folded = foldable_inputs(r.model, status, r.dependencies)
    # A, n, L and the two choices are complete inputs; T_cool has no value yet, so its row stays.
    assert folded == {"A", "n", "L", "refresh_enabled", "memory_technology"}
    order = list(r.sequence.order)
    figure = plot_dsm(r, order=order, feedback_blocks=r.sequence.feedback_blocks, fold_inputs=True)
    ax = figure.axes[0]
    assert ax.get_ylim() == (len(order) - len(folded) - 0.5, -0.5)   # fewer rows
    assert ax.get_xlim() == (-0.5, len(order) - 0.5)                 # every column kept
    texts = [t.get_text() for t in ax.texts]
    assert sum(t.endswith("(A)") for t in texts) == 1                 # column label only, no row label
    # Every dependency cell is still drawn: one coloured cell per existing edge.
    cells = [p for p in ax.patches if isinstance(p, Rectangle) and abs(p.get_width() - 0.92) < 1e-9]
    assert len(cells) == len(r.graph.edges)
    assert "5 empty input rows folded" in " ".join(t.get_text() for t in figure.texts)
    plot_structural_dsm(r.model, fold_inputs=True)
