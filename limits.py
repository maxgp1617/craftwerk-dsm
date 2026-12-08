"""Exceeded limits: which calculated values break their Excel min/max, and why.

A calculated parameter outside its limit keeps its value (excel_input.py), so
its sensitivities stay available. This module turns them into a traceback:

1. direct causes: the e-values in the parameter's own DSM row;
2. root causes: the total sensitivity of the parameter to every design input,
   including indirect paths and feedback loops (same linear solve as the
   Inputs -> KPIs view);
3. a linear fix estimate: the relative input change that would bring the value
   back to its limit, and what that change does to each KPI.

The estimate is first order. Changes above LINEAR_RANGE are labelled, because
exponential relations (leakage, refresh) make them inaccurate: rerun to check.
"""
from __future__ import annotations

import math

import networkx as nx
import numpy as np
import pandas as pd

LINEAR_RANGE = 0.20  # relative input change above which the linear estimate is labelled unreliable


def _number(value):
    try:
        value = float(value)
    except (ValueError, TypeError):
        return None
    return value if math.isfinite(value) else None


def dependency_graph(model):
    graph = nx.DiGraph()
    graph.add_nodes_from(model.ids)
    graph.add_edges_from((source, target) for target, parents in model.parents.items() for source in parents)
    return graph


def total_sensitivities(result, target, graph=None):
    """Total relative sensitivity of `target` to every design input at this state.

    Solves (I - E_zz) T = E_zu over the calculated parameters upstream of the
    target. Returns dict(totals, reason, complete); totals is None when a value,
    equation or direct sensitivity on the path is unavailable.
    """
    model = result.model
    graph = dependency_graph(model) if graph is None else graph
    inputs = list(model.design_ids)
    relevant = nx.ancestors(graph, target) | {target}
    outputs = [key for key in model.ids if key in relevant and key not in inputs]
    complete = all(key in model.equations and key not in getattr(model, "definition_errors", {})
                   for key in outputs)
    pending = [key for key in relevant if _number(result.values.get(key)) is None
               or (hasattr(result, "parameters") and "calculation_status" in result.parameters
                   and result.parameters.loc[key, "calculation_status"] != "available")]
    if not complete:
        return dict(totals=None, complete=False,
                    reason="An equation or parameter definition on this path is unfinished.")
    if pending:
        return dict(totals=None, complete=True,
                    reason="Waiting for values on this path, including any unresolved feedback block.")
    positions = {key: i for i, key in enumerate(outputs)}
    input_positions = {key: i for i, key in enumerate(inputs)}
    system = np.eye(len(outputs))
    forcing = np.zeros((len(outputs), len(inputs)))
    for row in outputs:
        for source in model.parents[row]:
            weight = _number(result.E.loc[row, source])
            if weight is None:
                return dict(totals=None, complete=True, reason="A direct sensitivity on this path is unavailable.")
            if source in positions:
                system[positions[row], positions[source]] -= weight
            elif source in input_positions:
                forcing[positions[row], input_positions[source]] += weight
            else:
                return dict(totals=None, complete=True, reason="This path contains an input requiring configuration.")
    try:
        totals = np.linalg.solve(system, forcing)[positions[target]]
    except np.linalg.LinAlgError:
        return dict(totals=None, complete=True, reason="The coupled sensitivity system is singular at this state.")
    if not np.isfinite(totals).all():
        return dict(totals=None, complete=True, reason="Total sensitivities are not finite at this state.")
    return dict(totals=dict(zip(inputs, map(float, totals))), complete=True, reason="")


def exceeded_limits(result):
    """Calculated parameters whose value is outside their Excel min/max."""
    parameters = getattr(result, "parameters", None)
    if parameters is None or "limit_status" not in parameters:
        return []
    found = []
    for key in result.model.ids:
        state = str(parameters.loc[key, "limit_status"])
        if state not in {"above maximum", "below minimum"}:
            continue
        meta = result.model.meta[key]
        bound = "maximum" if state == "above maximum" else "minimum"
        value, limit = float(result.values[key]), float(meta[bound])
        unit = meta.get("unit", "")
        found.append(dict(id=key, name=meta["name"], unit="" if unit == "-" else unit, value=value,
                          bound=bound, limit=limit, excess=value - limit,
                          excess_relative=value / limit - 1 if limit != 0 else None,
                          direct_causes=sorted(((source, _number(result.E.loc[key, source]))
                                                for source in result.model.parents[key]),
                                               key=lambda item: -abs(item[1] or 0))))
    return found


def _label(value, unit):
    return f"{value:.5g} {unit}".strip()


def describe(item):
    """One readable line, e.g. 'MEM_temp_max = 338.84 K > max 330 K (+8.84 K, +2.7%)'."""
    sign = ">" if item["bound"] == "maximum" else "<"
    word = "max" if item["bound"] == "maximum" else "min"
    relative = f", {item['excess_relative']:+.1%}" if item["excess_relative"] is not None else ""
    return (f"{item['id']} = {_label(item['value'], item['unit'])} {sign} {word} {_label(item['limit'], item['unit'])} "
            f"({item['excess']:+.3g} {item['unit']}{relative})").replace(" )", ")").replace("  ", " ")


def limit_traceback(result, minimum_e=1e-3):
    """One row per (exceeded parameter, design input), strongest lever first."""
    model = result.model
    graph = dependency_graph(model)
    kpis = [key for key in model.ids if model.meta[key]["role"] == "performance"]
    kpi_totals = {kpi: total_sensitivities(result, kpi, graph)["totals"] for kpi in kpis}
    rows = []
    for item in exceeded_limits(result):
        base = dict(limited_parameter=item["id"], value=item["value"], limit_type=item["bound"],
                    limit=item["limit"], unit=item["unit"], exceeded_by=item["excess"],
                    exceeded_by_pct=None if item["excess_relative"] is None else 100 * item["excess_relative"],
                    direct_causes=", ".join(f"{s} ({e:+.2f})" if e is not None else f"{s} (?)"
                                            for s, e in item["direct_causes"]))
        traced = total_sensitivities(result, item["id"], graph)
        needed = -item["excess_relative"] / (1 + item["excess_relative"]) if item["excess_relative"] not in (None, -1) else None
        if traced["totals"] is None:
            rows.append({**base, "rank": None, "input": "", "note": traced["reason"]})
            continue
        levers = sorted(((source, e) for source, e in traced["totals"].items() if abs(e) >= minimum_e),
                        key=lambda pair: -abs(pair[1]))
        for rank, (source, e) in enumerate(levers, 1):
            change = None if needed is None else needed / e
            row = {**base, "rank": rank, "input": source, "input_value_status": model.meta[source]["value_status"],
                   "e_total": e, "input_change_needed_pct": None if change is None else 100 * change}
            notes = []
            if model.meta[source]["value_status"] == "known":
                notes.append("fixed fact (value_status known), not a design lever")
            if change is not None and abs(change) > LINEAR_RANGE:
                notes.append("large change: linear estimate only, rerun to check")
            for kpi in kpis:
                total = kpi_totals[kpi]
                row[f"{kpi}_effect_pct"] = (None if total is None or change is None
                                            else 100 * total.get(source, 0.0) * change)
            row["note"] = "; ".join(notes)
            rows.append(row)
    columns = ["limited_parameter", "value", "limit_type", "limit", "unit", "exceeded_by", "exceeded_by_pct",
               "direct_causes", "rank", "input", "input_value_status", "e_total", "input_change_needed_pct",
               *[f"{kpi}_effect_pct" for kpi in kpis], "note"]
    return pd.DataFrame(rows, columns=columns)


def depends_on_exceeded(result):
    """For each KPI: the exceeded limits upstream of it (the KPI is then a value for an infeasible design)."""
    graph = dependency_graph(result.model)
    exceeded = [item["id"] for item in exceeded_limits(result)]
    return {key: [x for x in exceeded if x == key or nx.has_path(graph, x, key)]
            for key in result.model.ids if result.model.meta[key]["role"] == "performance"}
