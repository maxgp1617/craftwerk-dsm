"""Check compact-view data and genuine input-to-KPI sensitivity projection."""
import json
import re
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from dsm_model import DSMModel
from dsm_html import build_viewer_data, input_kpi_summary, write_dsm_html


def test_kpi_projection_accumulates_paths_and_preserves_cancellation():
    result = DSMModel(ROOT).evaluate()
    cells = {(c["target"], c["source"]): c for c in input_kpi_summary(result)["cells"]}
    expected = {("s", "A"): 0, ("s", "n"): -1, ("s", "L"): 0,
                ("Theta", "A"): 5 / 3, ("Theta", "n"): 2 / 3, ("Theta", "L"): -1}
    for pair, value in expected.items():
        assert cells[pair]["reachable"] is True
        assert cells[pair]["e"] == pytest.approx(value, abs=1e-12)


def coupled_result(gain=.2):
    ids = ["x", "a", "b", "kpi"]
    model = SimpleNamespace(ids=ids, design_ids=["x"],
                            meta={k: {"role": "design" if k == "x" else "performance" if k == "kpi" else "derived"} for k in ids},
                            equations={k: "defined" for k in ids if k != "x"},
                            parents={"x": set(), "a": {"x", "b"}, "b": {"a"}, "kpi": {"b"}})
    E = pd.DataFrame(0.0, index=ids, columns=ids)
    E.loc["a", "x"], E.loc["a", "b"], E.loc["b", "a"], E.loc["kpi", "b"] = 1, gain, .5, 1
    return SimpleNamespace(model=model, E=E, values=dict(x=1, a=2, b=3, kpi=4))


def test_completed_coupled_sensitivity_system_includes_feedback():
    cell = input_kpi_summary(coupled_result())["cells"][0]
    assert cell["e"] == pytest.approx(.5 / (1 - .2 * .5))


def test_singular_coupled_sensitivity_system_is_unavailable():
    cell = input_kpi_summary(coupled_result(gain=2))["cells"][0]
    assert cell["e"] is None and "singular" in cell["reason"]


@pytest.mark.parametrize("missing", ["value", "derivative", "definition"])
def test_unfinished_paths_do_not_produce_false_zeros(missing):
    result = coupled_result()
    if missing == "value": result.values["a"] = np.nan
    if missing == "derivative": result.E.loc["b", "a"] = np.nan
    if missing == "definition": del result.model.equations["a"]
    cell = input_kpi_summary(result)["cells"][0]
    assert cell["e"] is None and cell["reason"]
    if missing == "definition": assert cell["reachable"] is None


def test_html_is_self_contained_and_embedded_data_remain_valid(tmp_path):
    result = DSMModel(ROOT).evaluate()
    result.model.meta["A"]["name"] = "</script><img src=x onerror=alert(1)>"
    path = write_dsm_html(result, tmp_path / "viewer.html")
    html = path.read_text(encoding="utf-8")
    payload = re.search(r'<script id="dsm-data" type="application/json">(.*?)</script>', html, re.S).group(1)
    data = json.loads(payload)
    assert data["parameters"][0]["name"] == result.model.meta["A"]["name"]
    assert "</script>" not in payload
    assert "<script src=" not in html
    assert len(data["parameters"]) == 9
    assert all(len(setting["clusters"]) == 2 for setting in data["example"]["settings"])


def test_combined_model_compacts_only_empty_available_input_rows():
    p = ROOT / "inputs" / "craftwerk_parameters_updated_new.xlsx"
    d = ROOT / "inputs" / "craftwerk_dependencies_updated.xlsx"
    if not p.exists() or not d.exists(): pytest.skip("Combined inventory is not included.")
    result = DSMModel.from_excel(p, d).evaluate()
    data = build_viewer_data(result)
    folded = {node["id"] for node in data["parameters"] if node["foldable"]}
    assert len(folded) == 69
    assert len(data["order"]) == 135
    assert len([edge for edge in data["dependencies"] if edge["exists"] == 1]) == 201
    assert not folded & {"STK_cost_token", "STK_energy_token", "STK_throughput", "STK_interactivity"}
    assert all(any(edge["source"] == key and edge["exists"] == 1 for edge in data["dependencies"]) for key in folded)
    assert len(data["summary"]["kpis"]) == 5
    # With the loop solved, every input -> KPI total sensitivity is available.
    assert all(cell["e"] is not None for cell in data["summary"]["cells"])


def test_unresolved_incoming_relation_prevents_folding():
    result = DSMModel(ROOT).evaluate()
    result.dependencies.loc[len(result.dependencies)] = dict(source="n", target="A", exists=np.nan,
                                                            type="unknown", e=np.nan, e_status="unknown_existence")
    data = build_viewer_data(result)
    assert next(node for node in data["parameters"] if node["id"] == "A")["foldable"] is False
