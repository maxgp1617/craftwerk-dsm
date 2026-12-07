"""Cluster a complete signed sensitivity DSM with RaGraph's Markov method."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd
from ragraph.analysis import cluster
from ragraph.edge import Edge
from ragraph.graph import Graph
from ragraph.node import Node


@dataclass(frozen=True)
class ClusteringResult:
    clusters: tuple[tuple[str, ...], ...]
    inflation: float

    @property
    def order(self):
        return tuple(key for group in self.clusters for key in group)

    def table(self):
        rows = [dict(cluster=number, id=key, cluster_size=len(group))
                for number, group in enumerate(self.clusters, 1) for key in group]
        return pd.DataFrame(rows, columns=["cluster", "id", "cluster_size"])


def cluster_sensitivities(E, inflation=3.0):
    """Group parameters using |E|; preserve signed E and its axis order.

    E must be a complete numerical DSM: zero means known zero/absent, never
    unknown. Connections are symmetrized for coordination grouping. This
    function does not solve equations or determine their execution order.
    """
    if not isinstance(E, pd.DataFrame) or not E.index.equals(E.columns) or not E.index.is_unique:
        raise ValueError("E must be square with the same unique IDs on both axes.")
    if any(not isinstance(key, str) or not key for key in E.index):
        raise ValueError("Parameter IDs must be nonempty strings.")
    if np.iscomplexobj(E.to_numpy()):
        raise ValueError("Sensitivities must be real numbers.")
    try:
        weights = E.to_numpy(dtype=float, copy=True)
    except (TypeError, ValueError) as exc:
        raise ValueError("E must contain numerical sensitivities.") from exc
    if not np.isfinite(weights).all():
        raise ValueError("E contains pending or non-finite sensitivities. Resolve them; do not replace unknowns with zero.")
    inflation = float(inflation)
    if not 1 <= inflation <= 10:
        raise ValueError("Inflation must be between 1 and 10.")
    weights = np.abs(weights)
    np.fill_diagonal(weights, 0)
    ids = list(E.index)
    position = {key: i for i, key in enumerate(ids)}
    connected = (weights != 0).any(axis=0) | (weights != 0).any(axis=1)
    graph = Graph(name="Absolute direct sensitivities")
    for key, active in zip(ids, connected):
        if active:
            graph.add_node(Node(key))
    for row, column in zip(*np.nonzero(weights)):
        graph.add_edge(Edge(graph[ids[column]], graph[ids[row]],
                            weights={"coupling": float(weights[row, column])}))

    groups = [(key,) for key, active in zip(ids, connected) if not active]
    if graph.edges:
        _, roots = cluster.markov(graph, edge_weights=["coupling"], alpha=2,
                                  beta=inflation, mu=2.0, symmetrize=True, inplace=False)
        for root in roots:
            members = [node.name for node in [root, *root.descendants] if node.name in position]
            groups.append(tuple(sorted(members, key=position.get)))
    groups.sort(key=lambda group: min(position[key] for key in group))
    result = ClusteringResult(tuple(groups), inflation)
    if len(result.order) != len(ids) or set(result.order) != set(ids):
        raise RuntimeError("MCL did not return a partition of the input parameters.")
    return result
