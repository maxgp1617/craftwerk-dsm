"""Operating regime of a model state: memory capacity, memory bandwidth and compute.

Two different things are both called "memory-bound" in practice; this module keeps them apart.

1. Memory CAPACITY (how many users fit). Each user needs KV cache next to the model
   weights, so memory holds at most MEM_users_max users. The workbook serves
   EXT_users = Min(EXT_users_req, MEM_users_max): if more users are requested than fit,
   the model silently serves only the users that fit. That state is called
   "capacity-capped" here. Its values and sensitivities belong to the served users, and
   memory-capacity inputs then act on the number of users.

2. Time per decode step (what sets the pace). Each step reads the weights and KV cache
   from memory (MIF_time_read, set by memory BANDWIDTH) and does the arithmetic
   (CMP_time_step, set by COMPUTE). The longer one sets the step time:
   "memory-bandwidth-bound" or "compute-bound".

3. Crossover user count U*: memory read time grows slowly with users (only the KV cache
   grows), compute time grows in proportion to users. Below U* more users raise
   throughput almost one-for-one at nearly the same interactivity; above U* throughput
   levels off and interactivity falls roughly as 1/U. U* is a linear estimate at the
   current state (bandwidth and compute efficiency held at their current values).

The IDs are those of the Craftwerk named workbooks; any missing ID makes
operating_regime() return None, so other models are unaffected.
"""
from __future__ import annotations

import math

IDS = dict(requested="EXT_users_req", fit="MEM_users_max", served="EXT_users",
           t_mem="MIF_time_read", t_comp="CMP_time_step", bytes_weights="MEM_bytes_weights",
           bandwidth="MIF_bw_eff")
BANDWIDTH_BOUND, COMPUTE_BOUND = "memory-bandwidth-bound", "compute-bound"
CAPACITY_TOLERANCE = 1e-9  # relative; requested users above fit*(1+tol) count as capped


def _value(result, key):
    try:
        value = float(result.values.get(key))
    except (TypeError, ValueError):
        return None
    return value if math.isfinite(value) else None


def _levers(result, target, count=3, fixed_users=False):
    """Strongest inputs on `target` by total sensitivity (all paths, incl. loops).

    fixed_users: hold the number of served users constant. When the state is
    capacity-capped, EXT_users follows MEM_users_max, so every input that adds memory
    capacity would also add users; for "what makes one step faster" that path is cut.
    """
    from dataclasses import replace
    from limits import total_sensitivities
    if fixed_users:
        E = result.E.copy()
        E.loc[IDS["served"], [key for key in (IDS["fit"], IDS["requested"]) if key in E.columns]] = 0.0
        result = replace(result, E=E)
    totals = total_sensitivities(result, target)["totals"]
    if not totals:
        return []
    meta = result.model.meta
    ranked = sorted(((key, e) for key, e in totals.items() if abs(e) >= 1e-3 and key != IDS["requested"]),
                    key=lambda item: -abs(item[1]))
    return [dict(id=key, name=meta[key]["name"], e=e, fixed=meta[key].get("value_status") == "known")
            for key, e in ranked[:count]]


def operating_regime(result, with_levers=True):
    """Capacity, time bottleneck and crossover user count at this state, or None."""
    model = result.model
    if any(key not in model.meta for key in IDS.values()):
        return None
    v = {name: _value(result, key) for name, key in IDS.items()}
    if any(v[name] is None for name in ("requested", "fit", "served", "t_mem", "t_comp")):
        return None
    capped = v["requested"] > v["fit"] * (1 + CAPACITY_TOLERANCE)
    bottleneck = BANDWIDTH_BOUND if v["t_mem"] >= v["t_comp"] else COMPUTE_BOUND
    slow, fast = max(v["t_mem"], v["t_comp"]), min(v["t_mem"], v["t_comp"])
    knee = None
    if v["bytes_weights"] is not None and v["bandwidth"] and v["served"] > 0:
        fixed_read = v["bytes_weights"] / v["bandwidth"]          # weight read time, the same for any user count
        read_per_user = (v["t_mem"] - fixed_read) / v["served"]  # KV-cache read time per user
        compute_per_user = v["t_comp"] / v["served"]
        if compute_per_user > read_per_user > -math.inf and fixed_read > 0:
            knee = fixed_read / (compute_per_user - read_per_user)
    regime = dict(users_requested=v["requested"], users_fit=v["fit"], users_served=v["served"],
                  whole_users_fit=math.floor(v["fit"] + 1e-9), capacity_capped=capped,
                  unused_user_slots=max(0.0, v["fit"] - v["served"]),
                  time_memory_read=v["t_mem"], time_compute=v["t_comp"], bottleneck=bottleneck,
                  bottleneck_ratio=slow / fast if fast > 0 else math.inf, crossover_users=knee,
                  capacity_levers=[], pace_levers=[])
    if with_levers:
        if capped:
            regime["capacity_levers"] = _levers(result, IDS["fit"])
        regime["pace_levers"] = _levers(result, IDS["t_mem"] if bottleneck == BANDWIDTH_BOUND else IDS["t_comp"],
                                        fixed_users=True)
    return regime


def _users(n):
    return f"{n:g} user" if n == 1 else f"{n:.3g} users"


def _lever_text(levers, good_sign=+1):
    """'raise X (e +0.95)' when raising X helps; good_sign=+1 for capacity, -1 for step time."""
    parts = []
    for item in levers:
        verb = "raise" if item["e"] * good_sign > 0 else "lower"
        parts.append(f"{verb} {item['name']} (e {item['e']:+.2f}{', fixed fact' if item['fixed'] else ''})")
    return ", ".join(parts)


def describe_regime(regime):
    """Readable lines: [(kind, text)] with kind 'warning' or 'info'."""
    if regime is None:
        return []
    r = regime
    lines = []
    if r["capacity_capped"]:
        text = (f"⚠ Memory capacity: {_users(r['users_requested'])} requested, only {r['users_fit']:.3g} fit "
                f"({r['whole_users_fit']} whole users), so {r['users_served']:.3g} are served. "
                f"KPIs and sensitivities are for {r['users_served']:.3g} users.")
        if r["capacity_levers"]:
            text += " To fit more: " + _lever_text(r["capacity_levers"], +1) + "."
        lines.append(("warning", text))
    else:
        lines.append(("info", f"Memory capacity: {_users(r['users_requested'])} requested, {r['users_fit']:.3g} fit, "
                              f"all served ({r['unused_user_slots']:.3g} user slots unused)."))
    side = "memory read" if r["bottleneck"] == BANDWIDTH_BOUND else "compute"
    text = (f"Step time: memory read {r['time_memory_read'] * 1e6:,.0f} µs, compute {r['time_compute'] * 1e6:,.0f} µs, "
            f"so {r['bottleneck']} ({side} takes {r['bottleneck_ratio']:.1f}× longer).")
    if r["pace_levers"]:
        text += " To shorten it (users fixed): " + _lever_text(r["pace_levers"], -1) + "."
    lines.append(("info", text))
    if r["crossover_users"] is not None:
        lines.append(("info", f"Memory read and compute take equally long at about {r['crossover_users']:.1f} users: "
                              "below that more users raise throughput almost one-for-one, above it throughput levels off "
                              "and interactivity falls."))
    return lines


def regime_table(regime):
    """One-column table for CSV export (empty when the regime is unavailable)."""
    import pandas as pd
    if regime is None:
        return pd.DataFrame(columns=["value"])
    flat = {key: value for key, value in regime.items() if not key.endswith("_levers")}
    flat["capacity_levers"] = _lever_text(regime["capacity_levers"], +1)
    flat["pace_levers"] = _lever_text(regime["pace_levers"], -1)
    flat["summary"] = " | ".join(text for _, text in describe_regime(regime))
    return pd.DataFrame({"value": flat}).rename_axis("item")


def compact_regime_lines(regime):
    """Short version for figure headers: [(kind, text)], at most two lines, no lever lists."""
    if regime is None:
        return []
    r, lines = regime, []
    if r["capacity_capped"]:
        lines.append(("warning", f"⚠ {_users(r['users_requested'])} requested, only {r['users_fit']:.3g} fit in memory: "
                                 f"the values are for {r['users_served']:.3g} users (capacity-capped)."))
        users = f"{r['users_served']:.3g} users served"
    else:
        users = f"{_users(r['users_requested'])} requested, {r['users_fit']:.3g} fit in memory"
    text = (f"{users} · {r['bottleneck']} (memory read {r['time_memory_read'] * 1e6:,.0f} µs, "
            f"compute {r['time_compute'] * 1e6:,.0f} µs per step)")
    if r["crossover_users"] is not None:
        text += f" · throughput stops rising above about {r['crossover_users']:.1f} users"
    lines.append(("info", text + "."))
    return lines
