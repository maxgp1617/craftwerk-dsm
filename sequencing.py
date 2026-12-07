"""Order equation blocks using SCC detection and topological sorting."""
from __future__ import annotations

from dataclasses import dataclass

import networkx as nx
import pandas as pd


@dataclass(frozen=True)
class ModelSequence:
    order: tuple[str, ...]
    blocks: tuple[tuple[str, ...], ...]
    feedback_blocks: tuple[tuple[str, ...], ...]
    edges: tuple[tuple[str, str], ...]

    def table(self):
        """One row per parameter; block numbers follow calculation order."""
        rows = []
        for number, block in enumerate(self.blocks, 1):
            for key in block:
                rows.append(dict(position=len(rows) + 1, id=key, block=number,
                                 block_size=len(block), coupled=block in self.feedback_blocks))
        return pd.DataFrame(rows, columns=["position", "id", "block", "block_size", "coupled"])

    def matrix(self):
        """Binary parsed-equation DSM: rows depend on columns."""
        matrix = pd.DataFrame(0, index=self.order, columns=self.order, dtype=int)
        for source, target in self.edges:
            matrix.loc[target, source] = 1
        matrix.index.name = "dependent_parameter"
        matrix.columns.name = "influencing_parameter"
        return matrix

    def cycle_examples(self):
        """Return one closed dependency path per feedback block, not all cycles."""
        graph = nx.DiGraph(self.edges)
        examples = []
        for block in self.feedback_blocks:
            cycle = nx.find_cycle(graph.subgraph(block))
            examples.append(tuple(source for source, _ in cycle) + (cycle[-1][1],))
        return tuple(examples)


def sequence_dependencies(ids, parents):
    """Keep every ID, group cycles, then order blocks with inputs first.

    Ordering uses structure only. Workbook order breaks ties; values and
    sensitivity weights never affect the sequence.
    """
    ids = tuple(ids)
    if len(set(ids)) != len(ids):
        raise ValueError("Sequencing requires unique parameter IDs.")
    position = {key: i for i, key in enumerate(ids)}
    unknown = (set(parents) | {p for inputs in parents.values() for p in inputs}) - set(ids)
    if unknown:
        raise ValueError(f"Unknown parameter IDs in equation graph: {sorted(unknown)}")
    graph = nx.DiGraph()
    graph.add_nodes_from(ids)
    for target in ids:
        graph.add_edges_from((source, target)
                             for source in sorted(parents.get(target, ()), key=position.get))

    condensed = nx.condensation(graph)
    blocks, feedback = [], []
    for generation in nx.topological_generations(condensed):
        for block_id in sorted(generation, key=lambda b: min(
                position[k] for k in condensed.nodes[b]["members"])):
            block = tuple(sorted(condensed.nodes[block_id]["members"], key=position.get))
            blocks.append(block)
            if len(block) > 1 or graph.has_edge(block[0], block[0]):
                feedback.append(block)
    return ModelSequence(tuple(k for block in blocks for k in block),
                         tuple(blocks), tuple(feedback), tuple(graph.edges))


def sequence_model(model):
    """Sequence parsed equations; incomplete equations still need status checks."""
    return sequence_dependencies(model.ids, model.parents)
