"""Check weighted grouping, retained signs, and rejection of pending weights."""
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from clustering import cluster_sensitivities
from sequencing import sequence_dependencies


@pytest.fixture
def example():
    ids = ["A", "D", "B", "E", "C", "F"]
    E = pd.DataFrame(0.0, index=ids, columns=ids)
    for source, target, weight in [("A", "B", 1), ("B", "C", -.9), ("C", "A", .8),
                                    ("D", "E", 1), ("E", "F", -.9), ("F", "D", .8),
                                    ("C", "D", .03), ("D", "C", .03)]:
        E.loc[target, source] = weight
    return E


@pytest.mark.parametrize("inflation", [2.0, 3.0, 4.0])
def test_one_feedback_component_can_contain_two_weighted_clusters(example, inflation):
    parents = {target: set(example.columns[example.loc[target].ne(0)]) for target in example.index}
    sequence = sequence_dependencies(example.index, parents)
    assert len(sequence.feedback_blocks) == 1
    assert len(sequence.feedback_blocks[0]) == 6
    result = cluster_sensitivities(example, inflation)
    assert result.clusters == (("A", "B", "C"), ("D", "E", "F"))
    assert result.order == ("A", "B", "C", "D", "E", "F")


def test_signed_values_and_cross_cluster_links_are_preserved(example):
    original = example.copy(deep=True)
    result = cluster_sensitivities(example)
    assert result.clusters == cluster_sensitivities(example.abs()).clusters
    reordered = example.loc[list(result.order), list(result.order)]
    assert reordered.loc["C", "B"] == -.9
    assert reordered.loc["D", "C"] == .03
    pd.testing.assert_frame_equal(reordered.loc[original.index, original.columns], original)
    pd.testing.assert_frame_equal(example, original)
    assert result.table().id.tolist() == list(result.order)


def test_isolated_parameters_remain_visible(example):
    ids = list(example.index) + ["unused"]
    example = example.reindex(index=ids, columns=ids, fill_value=0)
    result = cluster_sensitivities(example)
    assert result.clusters == (("A", "B", "C"), ("D", "E", "F"), ("unused",))


@pytest.mark.parametrize("ids", [[], ["A", "B", "C"]])
def test_no_couplings_produces_singletons(ids):
    E = pd.DataFrame(0.0, index=ids, columns=ids)
    result = cluster_sensitivities(E)
    assert result.clusters == tuple((key,) for key in ids)


@pytest.mark.parametrize("missing", [np.nan, np.inf, -np.inf])
def test_pending_or_invalid_weights_are_not_silently_removed(example, missing):
    example.loc["D", "C"] = missing
    with pytest.raises(ValueError, match="do not replace unknowns with zero"):
        cluster_sensitivities(example)


def test_axis_order_must_be_unambiguous(example):
    with pytest.raises(ValueError, match="same unique IDs"):
        cluster_sensitivities(example.loc[:, list(reversed(example.columns))])
