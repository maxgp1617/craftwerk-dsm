"""Check block ordering, partial-model execution, and unchanged sensitivities."""
import sys
from pathlib import Path
from types import SimpleNamespace

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from dsm_model import DSMModel
from dsm_plot import plot_dsm, plot_structural_dsm, plot_teacher_dsm
from sequencing import sequence_dependencies, sequence_model


def assert_block_order(sequence):
    position = {key: i for i, block in enumerate(sequence.blocks) for key in block}
    assert len(position) == len(sequence.order)
    assert all(position[source] <= position[target] for source, target in sequence.edges)


def test_shuffled_chain_and_disconnected_inputs():
    ids = ["output", "middle", "input", "unused"]
    sequence = sequence_dependencies(ids, {"output": {"middle"}, "middle": {"input"}})
    assert sequence.order == ("input", "unused", "middle", "output")
    assert sequence.feedback_blocks == ()
    assert set(sequence.order) == set(ids)
    assert_block_order(sequence)


def test_separate_cycles_self_loop_and_downstream_node():
    ids = ["out", "a", "b", "c", "d", "self", "input"]
    parents = {"a": {"b", "input"}, "b": {"a"}, "c": {"d", "b"},
               "d": {"c"}, "out": {"c"}, "self": {"self"}}
    sequence = sequence_dependencies(ids, parents)
    assert set(sequence.feedback_blocks) == {("a", "b"), ("c", "d"), ("self",)}
    assert "out" not in {k for block in sequence.feedback_blocks for k in block}
    assert sequence.matrix().loc["self", "self"] == 1
    assert sequence.table().id.tolist() == list(sequence.order)
    for block, cycle in zip(sequence.feedback_blocks, sequence.cycle_examples()):
        assert cycle[0] == cycle[-1]
        assert set(cycle) <= set(block)
        assert all(edge in sequence.edges for edge in zip(cycle, cycle[1:]))
    assert ("self", "self") in sequence.cycle_examples()
    assert_block_order(sequence)


def test_empty_inventory_has_exportable_tables():
    sequence = sequence_dependencies([], {})
    assert sequence.order == sequence.blocks == sequence.feedback_blocks == ()
    assert sequence.table().empty and sequence.matrix().empty
    assert sequence.cycle_examples() == ()


@pytest.mark.parametrize("ids, parents", [(["a", "a"], {}), (["a"], {"b": {"a"}}),
                                         (["a"], {"a": {"unknown"}})])
def test_invalid_graph_ids_are_rejected(ids, parents):
    with pytest.raises(ValueError):
        sequence_dependencies(ids, parents)


def test_values_and_weights_do_not_change_structure():
    model = SimpleNamespace(ids=["y", "x"], parents={"y": {"x"}}, values={"x": 1})
    first = sequence_model(model)
    model.values = {"x": 0}
    model.E = pd.DataFrame([[0, 0], [0, 0]])
    assert sequence_model(model) == first
    assert model.ids == ["y", "x"]
    assert first.matrix().loc["y", "x"] == 1


def test_export_reorders_both_axes_without_changing_originals(tmp_path):
    result = DSMModel(ROOT).evaluate()
    original = result.E.copy(deep=True)
    ids, design_ids = result.model.ids[:], result.model.design_ids[:]
    vector = result.design_vector.copy()
    result.export(tmp_path)
    sequenced = pd.read_csv(tmp_path / "E_sequenced.csv", sep=";", index_col=0)
    pd.testing.assert_frame_equal(sequenced, original.loc[list(result.sequence.order), list(result.sequence.order)],
                                  check_names=False)
    pd.testing.assert_frame_equal(result.E, original)
    assert result.model.ids == ids and result.model.design_ids == design_ids
    assert (result.design_vector == vector).all()
    assert pd.read_csv(tmp_path / "feedback_blocks.csv", sep=";").empty


def test_plots_use_the_sequence_without_mutating_the_model():
    result = DSMModel(ROOT).evaluate()
    ids = result.model.ids[:]
    fig = plot_structural_dsm(result.model)
    assert [tick.get_text() for tick in fig.axes[0].get_yticklabels()] == list(result.sequence.order)
    plt.close(fig)
    fig = plot_dsm(result, order=result.sequence.order)
    plt.close(fig)
    assert plot_teacher_dsm(result, order=result.sequence.order) is not None
    assert result.model.ids == ids
    with pytest.raises(ValueError, match="exactly once"):
        plot_dsm(result, order=ids[:-1])
    with pytest.raises(ValueError, match="contiguous"):
        plot_dsm(result, feedback_blocks=[(ids[0], ids[2])])


def test_combined_workbook_sequence_before_evaluation():
    parameters = ROOT / "inputs" / "craftwerk_parameters_combined_SI_henri.xlsx"
    dependencies = ROOT / "inputs" / "craftwerk_dependencies_combined_SI_henri.xlsx"
    if not parameters.exists() or not dependencies.exists():
        pytest.skip("Combined inventory is not included in this checkout.")
    model = DSMModel.from_excel(parameters, dependencies)
    assert len(model.sequence.order) == 89  # tokenspersec removed (cost fix)
    assert len(model.sequence.blocks) == 73
    assert len(model.sequence.feedback_blocks) == 1
    assert len(model.sequence.feedback_blocks[0]) == 17
    assert_block_order(model.sequence)
    result = model.evaluate()
    coupled = set(result.parameters.index[result.parameters.calculation_status == "coupled_solver_required"])
    assert coupled == set(model.sequence.feedback_blocks[0])
    assert (result.parameters.calculation_status == "available").sum() == 66
    assert (result.dependencies.e_status == "ok").sum() == 64


def test_unknown_equation_does_not_create_an_active_feedback_loop(tmp_path):
    from test_excel import edit_workbook

    paths = []
    for name in ["craftwerk_parameters_template.xlsx", "craftwerk_dependencies_template.xlsx"]:
        path = tmp_path / name
        path.write_bytes((ROOT / "inputs" / name).read_bytes())
        edit_workbook(path, examples=True)
        paths.append(path)
    edit_workbook(paths[0], [("K11", "A+C"), ("M11", "unknown")])
    result = DSMModel.from_excel(*paths).evaluate()
    assert set(result.sequence.feedback_blocks[0]) == {"Amem", "C"}
    assert result.parameters.loc["Amem", "calculation_status"] == "missing_equation"
    assert result.parameters.loc["C", "calculation_status"] == "blocked"
    assert "coupled_solver_required" not in set(result.parameters.calculation_status)
    assert result.values["B"] == 250
