"""Export one offline DSM explorer with three views of the model results."""
from __future__ import annotations

import json
import math
from pathlib import Path

import networkx as nx
import pandas as pd

from clustering import cluster_sensitivities
from dsm_plot import COLORS
from limits import (dependency_graph, depends_on_exceeded, describe, exceeded_limits, limit_traceback,
                    total_sensitivities)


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
    # Exceeded limits are added as extra rows: their total sensitivities show which inputs drive them.
    limited = [item["id"] for item in exceeded_limits(result) if item["id"] not in kpis]
    graph = dependency_graph(model)
    summaries = []
    for target in kpis + limited:
        traced = total_sensitivities(result, target, graph)
        totals, reason = traced["totals"], traced["reason"]
        for source in inputs:
            summaries.append(dict(source=source, target=target,
                                  reachable=nx.has_path(graph, source, target) if traced["complete"] else None,
                                  e=totals[source] if totals is not None else None,
                                  reason=reason))
    return dict(inputs=inputs, kpis=kpis, limited=limited, cells=summaries)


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
    limits = []
    traceback = limit_traceback(result) if exceeded_limits(result) else None
    for item in exceeded_limits(result):
        rows = traceback.loc[(traceback["limited_parameter"] == item["id"]) & (traceback["input"] != "")]
        levers = []
        for row in rows.head(8).to_dict("records"):
            levers.append(dict(input=row["input"], e=_number(row["e_total"]),
                               change=_number(row["input_change_needed_pct"]), note=row["note"] or "",
                               effects={kpi: _number(row.get(f"{kpi}_effect_pct"))
                                        for kpi in model.ids if model.meta[kpi]["role"] == "performance"}))
        pending = traceback.loc[(traceback["limited_parameter"] == item["id"]) & (traceback["input"] == ""), "note"]
        limits.append(dict(id=item["id"], text=describe(item), bound=item["bound"],
                           causes=[dict(source=s, e=e) for s, e in item["direct_causes"]], levers=levers,
                           pending=str(pending.iloc[0]) if len(pending) else ""))
    upstream = depends_on_exceeded(result) if limits else {}
    for node in parameters:
        node["limit"] = next((entry["text"] for entry in limits if entry["id"] == node["id"]), "")
        node["infeasible"] = upstream.get(node["id"], [])
    from regimes import describe_regime, operating_regime
    regime = [dict(kind=kind, text=text) for kind, text in describe_regime(operating_regime(result))]
    example_E = _default_example() if example_E is None else example_E
    examples = []
    for inflation in (2.0, 3.0, 4.0):
        groups = cluster_sensitivities(example_E, inflation)
        examples.append(dict(inflation=inflation, order=list(groups.order),
                             clusters=[list(group) for group in groups.clusters]))
    return dict(parameters=parameters, order=list(result.sequence.order), dependencies=dependencies,
                colors=COLORS, summary=input_kpi_summary(result), limits=limits, regime=regime,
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
