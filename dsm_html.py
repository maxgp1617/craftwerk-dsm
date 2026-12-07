"""Export one offline DSM explorer with three views of the model results."""
from __future__ import annotations

import json
import math
from pathlib import Path

import networkx as nx
import numpy as np
import pandas as pd

from clustering import cluster_sensitivities
from dsm_plot import COLORS


def _number(value):
    try:
        value = float(value)
    except (ValueError, TypeError):
        return None
    return value if math.isfinite(value) else None


def input_kpi_summary(result):
    """Project equation paths and total local sensitivities onto inputs and KPIs.

    Only equation-defined pairs enter the local linear system. Pending values
    or derivatives stay unavailable; unreviewed cells are never filled with zero.
    """
    model = result.model
    inputs = list(model.design_ids)
    kpis = [key for key in model.ids if model.meta[key]["role"] == "performance"]
    graph = nx.DiGraph()
    graph.add_nodes_from(model.ids)
    graph.add_edges_from((source, target) for target, parents in model.parents.items() for source in parents)
    summaries = []
    for kpi in kpis:
        relevant = nx.ancestors(graph, kpi) | {kpi}
        outputs = [key for key in model.ids if key in relevant and key not in inputs]
        complete = all(key in model.equations and key not in getattr(model, "definition_errors", {})
                       for key in outputs)
        pending = [key for key in relevant if _number(result.values.get(key)) is None
                   or (hasattr(result, "parameters") and "calculation_status" in result.parameters
                       and result.parameters.loc[key, "calculation_status"] != "available")]
        reason = ""
        totals = None
        if not complete:
            reason = "An equation or parameter definition on this KPI path is unfinished."
        elif pending:
            reason = "Waiting for values on this KPI path, including any unresolved feedback block."
        else:
            positions = {key: i for i, key in enumerate(outputs)}
            input_positions = {key: i for i, key in enumerate(inputs)}
            system = np.eye(len(outputs))
            forcing = np.zeros((len(outputs), len(inputs)))
            for target in outputs:
                for source in model.parents[target]:
                    weight = _number(result.E.loc[target, source])
                    if weight is None:
                        reason = "A direct sensitivity on this KPI path is unavailable."
                        break
                    if source in positions:
                        system[positions[target], positions[source]] -= weight
                    elif source in input_positions:
                        forcing[positions[target], input_positions[source]] += weight
                    else:
                        reason = "This KPI path contains an input requiring configuration."
                        break
                if reason:
                    break
            if not reason:
                try:
                    totals = np.linalg.solve(system, forcing)[positions[kpi]]
                    if not np.isfinite(totals).all():
                        totals = None
                        reason = "Total sensitivities are not finite at this state."
                except np.linalg.LinAlgError:
                    reason = "The coupled sensitivity system is singular at this state."
        for column, source in enumerate(inputs):
            summaries.append(dict(source=source, target=kpi,
                                  reachable=nx.has_path(graph, source, kpi) if complete else None,
                                  e=float(totals[column]) if totals is not None else None,
                                  reason=reason))
    return dict(inputs=inputs, kpis=kpis, cells=summaries)


def _default_example():
    ids = ["A", "D", "B", "E", "C", "F"]
    matrix = pd.DataFrame(0.0, index=ids, columns=ids)
    for source, target, weight in [("A", "B", 1), ("B", "C", -.9), ("C", "A", .8),
                                   ("D", "E", 1), ("E", "F", -.9), ("F", "D", .8),
                                   ("C", "D", .03), ("D", "C", .03)]:
        matrix.loc[target, source] = weight
    return matrix


def build_viewer_data(result, example_E=None):
    """Keep parameter statuses and dependency existence separate from numbers."""
    model = result.model
    dependencies = []
    for row in result.dependencies.to_dict("records"):
        dependencies.append(dict(source=row["source"], target=row["target"],
                                 exists=_number(row.get("exists", 1)), type=row["type"],
                                 e=_number(row.get("e")), status=row.get("e_status", "ok"),
                                 partial=str(row.get("partial_symbolic", ""))))
    incoming = {row["target"] for row in dependencies if row["exists"] != 0}
    feedback = {key: number for number, block in enumerate(result.sequence.feedback_blocks, 1) for key in block}
    parameters = []
    for key in model.ids:
        meta = model.meta[key]
        status = (str(result.parameters.loc[key, "calculation_status"])
                  if "calculation_status" in result.parameters else "available")
        reason = str(result.parameters.loc[key, "reason"]) if "reason" in result.parameters else ""
        value = result.values.get(key)
        parameters.append(dict(id=key, name=meta["name"], role=meta["role"],
                               component=meta.get("component", ""), unit=meta.get("unit", ""),
                               value=_number(value), value_text=str(value) if _number(value) is not None or isinstance(value, str) else "pending",
                               status=status, reason=reason,
                               equation=str(model.equations.get(key, "")), feedback=feedback.get(key),
                               foldable=meta["role"] == "design" and status == "available"
                                        and key not in incoming and not model.parents[key]))
    example_E = _default_example() if example_E is None else example_E
    examples = []
    for inflation in (2.0, 3.0, 4.0):
        groups = cluster_sensitivities(example_E, inflation)
        examples.append(dict(inflation=inflation, order=list(groups.order),
                             clusters=[list(group) for group in groups.clusters]))
    return dict(parameters=parameters, order=list(result.sequence.order), dependencies=dependencies,
                colors=COLORS, summary=input_kpi_summary(result),
                feedback=[list(group) for group in result.sequence.feedback_blocks],
                example=dict(ids=list(example_E.index), matrix=example_E.to_numpy(dtype=float).tolist(), settings=examples),
                input_files=list(getattr(model, "input_paths", [])))


def write_dsm_html(result, path, example_E=None):
    """Write a self-contained snapshot; browser controls only change the view."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    data = json.dumps(build_viewer_data(result, example_E), ensure_ascii=False, allow_nan=False).replace("<", "\\u003c")
    template = (Path(__file__).parent / "templates/dsm_viewer.html").read_text(encoding="utf-8")
    path.write_text(template.replace("__DSM_DATA__", data), encoding="utf-8")
    return path
