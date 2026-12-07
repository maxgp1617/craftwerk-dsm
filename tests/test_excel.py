"""Excel importer integration tests against the delivered workbook templates.

Temporary fixture edits use the XLSX XML directly and preserve the template's
formatting and dropdowns. Delivered input workbooks are never modified.
"""
import copy
import math
import sys
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from dsm_model import DSMModel, ModelError
from excel_input import parse_equation

NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
T = lambda name: f"{{{NS}}}{name}"


def edit_workbook(path, changes=(), examples=False, truncate_at=None):
    with zipfile.ZipFile(path) as archive:
        parts = {name: archive.read(name) for name in archive.namelist()}
    sheet = ET.fromstring(parts["xl/worksheets/sheet1.xml"])
    data = sheet.find(T("sheetData"))
    if examples:
        source = ET.fromstring(parts["xl/worksheets/sheet2.xml"]).find(T("sheetData"))
        for row in list(data):
            if int(row.attrib["r"]) >= 8: data.remove(row)
        for row in source:
            if int(row.attrib["r"]) >= 8: data.append(copy.deepcopy(row))
    if truncate_at is not None:
        for row in list(data):
            if int(row.attrib["r"]) > truncate_at: data.remove(row)
    for address, value in changes:
        row_number = int("".join(c for c in address if c.isdigit()))
        row = next((r for r in data if int(r.attrib["r"]) == row_number), None)
        if row is None: row = ET.SubElement(data, T("row"), {"r": str(row_number)})
        cell = next((c for c in row if c.attrib["r"] == address), None)
        if cell is None: cell = ET.SubElement(row, T("c"), {"r": address})
        for child in list(cell): cell.remove(child)
        cell.attrib.pop("t", None)
        if value is None: continue
        if isinstance(value, tuple):
            ET.SubElement(cell, T("f")).text = value[0]
        elif isinstance(value, str):
            cell.set("t", "inlineStr")
            ET.SubElement(ET.SubElement(cell, T("is")), T("t")).text = value
        else: ET.SubElement(cell, T("v")).text = str(value)
    parts["xl/worksheets/sheet1.xml"] = ET.tostring(sheet, encoding="utf-8", xml_declaration=True)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, blob in parts.items(): archive.writestr(name, blob)


@pytest.fixture
def workbooks(tmp_path):
    paths = []
    for name in ("craftwerk_parameters_template.xlsx", "craftwerk_dependencies_template.xlsx"):
        target = tmp_path / name
        target.write_bytes((ROOT / "inputs" / name).read_bytes())
        paths.append(target)
    return paths


@pytest.fixture
def filled(workbooks):
    for path in workbooks: edit_workbook(path, examples=True)
    return workbooks


def test_blank_templates_are_usable_without_importing_examples(workbooks, tmp_path):
    for path in workbooks:
        edit_workbook(path, truncate_at=7)
    r = DSMModel.from_excel(*workbooks).evaluate()
    assert r.parameters.empty and r.dependencies.empty
    assert r.design_vector.shape == (1, 0)
    assert "empty_inventory" in set(r.issues.code)
    r.export(tmp_path / "out")
    from dsm_plot import plot_dsm, plot_teacher_dsm
    import matplotlib.pyplot as plt
    plt.close(plot_dsm(r))
    assert plot_teacher_dsm(r) is not None


def test_filled_templates_match_existing_equations_and_retain_pending_rows(filled):
    r = DSMModel.from_excel(*filled).evaluate()
    baseline = DSMModel(ROOT).evaluate()
    for key, value in baseline.values.items(): assert r.values[key] == pytest.approx(value)
    assert r.parameters.loc["T_cool", "calculation_status"] == "missing_value"
    assert r.parameters.loc["T_logic", "calculation_status"] == "missing_equation"
    assert r.values["memory_technology"] == "DRAM"
    assert r.values["refresh_enabled"] == 1
    assert "memory_technology" not in r.model.design_ids
    assert r.design_vector.shape == (1, 5)
    assert r.existence.loc["T_logic", "T_cool"] == 1
    assert math.isnan(r.E.loc["T_logic", "T_cool"])
    assert math.isnan(r.existence.loc["s", "T_logic"])
    assert math.isnan(r.E.loc["s", "T_logic"])
    assert math.isnan(r.existence.loc["A", "n"]), "unlisted pairs are not known absent"
    assert r.existence.loc["Theta", "A"] == 0
    assert r.E.loc["Theta", "A"] == 0
    assert (r.dependencies.query("source == 'U' and target == 's'")["e"].iloc[0]) == pytest.approx(-0.6)


def test_main_sheets_are_authoritative_and_input_changes_reload(filled):
    edit_workbook(filled[0], [("H8", 400)])
    r = DSMModel.from_excel(*filled).evaluate()
    assert r.values["C"] == 64
    assert r.E.loc["U", "C"] == pytest.approx(1.25)


def test_unknown_status_does_not_use_stale_value(filled):
    edit_workbook(filled[0], [("L8", "unknown")])
    r = DSMModel.from_excel(*filled).evaluate()
    assert math.isnan(r.values["A"])
    assert r.parameters.loc["Amem", "calculation_status"] == "blocked"
    assert r.values["L"] == 32768


def test_missing_equation_blocks_only_its_downstream(filled):
    edit_workbook(filled[0], [("K12", None), ("M12", "unknown")])
    r = DSMModel.from_excel(*filled).evaluate()
    assert r.parameters.loc["C", "calculation_status"] == "missing_equation"
    assert r.parameters.loc["U", "calculation_status"] == "blocked"
    assert r.parameters.loc["Theta", "calculation_status"] == "blocked"
    assert r.values["B"] == 250


def test_equations_infer_missing_dependencies_with_explicit_warning(filled):
    edit_workbook(filled[1], truncate_at=7)
    r = DSMModel.from_excel(*filled).evaluate()
    assert len(r.dependencies) == 11
    assert set(r.dependencies.origin) == {"inferred"}
    assert set(r.dependencies.type) == {"unknown"}
    assert r.values["Theta"] == pytest.approx(572204.58984375)
    assert "dependency_inferred" in set(r.issues.code)


def test_explicit_absent_relation_conflicting_with_equation_is_blocked(filled):
    edit_workbook(filled[1], [("D8", 0)])
    r = DSMModel.from_excel(*filled).evaluate()
    assert r.parameters.loc["Amem", "calculation_status"] == "inconsistent_dependency"
    assert math.isnan(r.values["Amem"])
    assert r.values["B"] == 250


def test_feedback_loop_is_solved_and_downstream_runs(filled):
    # Make a loop: Amem = A + C while C = n*Amem/50, with A = 200 and n = 8.
    # By hand: Amem = 200 + 0.16*Amem, so Amem = 200/0.84 = 238.1 and C = 38.1.
    edit_workbook(filled[0], [("K11", "A + C")])
    r = DSMModel.from_excel(*filled).evaluate()
    assert r.values["Amem"] == pytest.approx(200 / 0.84, rel=1e-9)
    assert r.values["C"] == pytest.approx(8 * (200 / 0.84) / 50, rel=1e-9)
    assert r.parameters.loc["U", "calculation_status"] == "available"
    assert r.values["B"] == 250


def test_runaway_loop_is_reported_and_downstream_waits(filled):
    # Amem = A + 10*C gives Amem = 200 + 1.6*Amem: the loop amplifies (gain 1.6 > 1).
    edit_workbook(filled[0], [("K11", "A + 10*C")])
    r = DSMModel.from_excel(*filled).evaluate()
    assert r.parameters.loc["Amem", "calculation_status"] == "loop_not_solved"
    assert r.parameters.loc["U", "calculation_status"] == "blocked"
    assert r.values["B"] == 250


@pytest.mark.parametrize("equation", ['__import__("os").system("echo unsafe")', 'A.__class__', 'A[0]', 'A^2', 'A + typo', '=A*n'])
def test_invalid_or_executable_equations_are_reported_without_evaluation(filled, equation):
    edit_workbook(filled[0], [("K11", equation)])
    r = DSMModel.from_excel(*filled).evaluate()
    assert r.parameters.loc["Amem", "calculation_status"] == "invalid_equation"
    assert math.isnan(r.values["Amem"])
    assert r.values["B"] == 250


def test_real_excel_formula_is_not_used_as_model_equation(filled):
    edit_workbook(filled[0], [("K11", ("A*2",))])
    r = DSMModel.from_excel(*filled).evaluate()
    assert r.parameters.loc["Amem", "calculation_status"] == "invalid_equation"


@pytest.mark.parametrize("changes, parameter", [
    ([("H9", 8.5)], "n"),
    ([("I19", 2)], "refresh_enabled"),
    ([("I20", "NOT_A_CATEGORY")], "memory_technology"),
    ([("G8", "degC")], "A"),
    ([("N8", 300)], "A"),
])
def test_invalid_input_types_units_and_bounds_are_reported(filled, changes, parameter):
    edit_workbook(filled[0], changes)
    r = DSMModel.from_excel(*filled).evaluate()
    assert r.parameters.loc[parameter, "calculation_status"] in {"invalid_value", "invalid_unit"}
    assert "error" in set(r.issues.severity)


def test_binary_zero_is_valid_and_not_unknown(filled):
    edit_workbook(filled[0], [("I19", 0)])
    r = DSMModel.from_excel(*filled).evaluate()
    assert r.values["refresh_enabled"] == 0
    assert r.parameters.loc["refresh_enabled", "calculation_status"] == "available"


def test_category_dependency_requires_configuration_instead_of_fake_derivative(filled):
    edit_workbook(filled[0], [("K13", "A*memory_technology")])
    r = DSMModel.from_excel(*filled).evaluate()
    assert r.parameters.loc["B", "calculation_status"] == "configuration_required"
    assert math.isnan(r.E.loc["B", "memory_technology"])


def test_minimum_tie_does_not_report_unique_sensitivity(filled):
    edit_workbook(filled[0], [("K13", "Min(A, Amem)")])
    r = DSMModel.from_excel(*filled).evaluate()
    assert r.values["B"] == 200
    assert math.isnan(r.E.loc["B", "A"])
    assert "nondifferentiable_point" in set(r.dependencies.e_status)


def test_duplicate_ids_are_actionable_structural_errors(filled):
    edit_workbook(filled[0], [("B9", "A")])
    with pytest.raises(ModelError, match="Duplicate parameter"):
        DSMModel.from_excel(*filled)


def test_sources_remain_unchanged_and_exports_preserve_statuses(filled, tmp_path):
    before = [p.read_bytes() for p in filled]
    r = DSMModel.from_excel(*filled).evaluate()
    out = r.export(tmp_path / "out")
    assert before == [p.read_bytes() for p in filled]
    assert "missing_equation" in (out / "parameter_values.csv").read_text()
    assert "missing_equation" in (out / "model_issues.csv").read_text()
    assert "DRAM" in (out / "parameter_values.csv").read_text()


def test_vector_override_preserves_partial_unknown_inputs(filled):
    m = DSMModel.from_excel(*filled)
    q = m.read_design_vector(); q[0, m.design_ids.index("A")] = 400
    r = m.evaluate(q)
    assert r.values["C"] == 64
    assert math.isnan(r.values["T_cool"])
    assert r.values["memory_technology"] == "DRAM"


def test_supported_functions_and_exact_coefficients():
    import sympy as sp
    symbols = {"x": sp.Symbol("x", real=True)}
    assert parse_equation("0.02*x", symbols) == symbols["x"] / 50
    for source in ["sqrt(x)", "exp(x)", "log(x)", "Abs(x)", "Min(x, 2)", "Max(x, 2)", "sin(x)", "x**2", "8e-6*x"]:
        assert parse_equation(source, symbols) is not None
