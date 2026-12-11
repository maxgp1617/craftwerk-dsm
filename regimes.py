"""Operating regime of a model state: memory capacity, memory bandwidth and compute.

Two different things are both called "memory-bound" in practice; this module keeps them apart.

1. Memory CAPACITY (how many users fit). Each user needs a KV cache (MEM_bytes_kv_user) next
   to the model weights. The system serves every user that fits:
   STK_users = (MEM_capacity - MEM_bytes_weights) / MEM_bytes_kv_user (a KPI). There is no
   separate "users requested" input; the number of users is a hard limit set by the design.

2. Time per decode step (what sets the pace). Each step reads the weights and KV caches
   from memory (MIF_time_read, set by memory BANDWIDTH) and does the arithmetic
   (CMP_time_step, set by COMPUTE). The longer one sets the step time:
   "memory-bandwidth-bound" or "compute-bound".

3. Crossover user count U*: memory read time grows slowly with users (only the KV caches
   grow), compute time grows in proportion to users. Up to U* users, more users raise
   throughput almost one-for-one at nearly the same interactivity; above U* throughput
   levels off and interactivity falls roughly as 1/U. If more users fit than U*, extra
   memory capacity no longer buys throughput. U* is a linear estimate at the current state.

The IDs are those of the Craftwerk workbooks; any missing ID makes operating_regime()
return None, so other models are unaffected.
"""
from __future__ import annotations

import math

IDS = dict(users="STK_users", t_mem="MIF_time_read", t_comp="CMP_time_step",
           bytes_weights="MEM_bytes_weights", bandwidth="MIF_bw_eff")
BANDWIDTH_BOUND, COMPUTE_BOUND = "memory-bandwidth-bound", "compute-bound"


def _value(result, key):
    try:
        value = float(result.values.get(key))
    except (TypeError, ValueError):
        return None
    return value if math.isfinite(value) else None


def _levers(result, target, count=3, fixed_users=False):
    """Strongest inputs on `target` by total sensitivity (all paths, incl. loops).

    fixed_users: hold the number of users constant. Inputs that add memory capacity also
    add users; for "what makes one step faster" that path is cut.
    """
    from dataclasses import replace
    from limits import total_sensitivities
    if fixed_users:
        E = result.E.copy()
        E.loc[IDS["users"], :] = 0.0
        result = replace(result, E=E)
    totals = total_sensitivities(result, target)["totals"]
    if not totals:
        return []
    meta = result.model.meta
    ranked = sorted(((key, e) for key, e in totals.items() if abs(e) >= 1e-3), key=lambda item: -abs(item[1]))
    return [dict(id=key, name=meta[key]["name"], e=e, fixed=meta[key].get("value_status") == "known")
            for key, e in ranked[:count]]


def operating_regime(result, with_levers=True):
    """Users that fit, time bottleneck and crossover user count at this state, or None."""
    model = result.model
    if any(key not in model.meta for key in IDS.values()):
        return None
    v = {name: _value(result, key) for name, key in IDS.items()}
    if any(v[name] is None for name in ("users", "t_mem", "t_comp")):
        return None
    bottleneck = BANDWIDTH_BOUND if v["t_mem"] >= v["t_comp"] else COMPUTE_BOUND
    slow, fast = max(v["t_mem"], v["t_comp"]), min(v["t_mem"], v["t_comp"])
    knee = None
    if v["bytes_weights"] is not None and v["bandwidth"] and v["users"] > 0:
        fixed_read = v["bytes_weights"] / v["bandwidth"]          # weight read time, the same for any user count
        read_per_user = (v["t_mem"] - fixed_read) / v["users"]   # KV-cache read time per user
        compute_per_user = v["t_comp"] / v["users"]
        if compute_per_user > read_per_user > -math.inf and fixed_read > 0:
            knee = fixed_read / (compute_per_user - read_per_user)
    regime = dict(users=v["users"], whole_users=math.floor(v["users"] + 1e-9),
                  time_memory_read=v["t_mem"], time_compute=v["t_comp"], bottleneck=bottleneck,
                  bottleneck_ratio=slow / fast if fast > 0 else math.inf, crossover_users=knee,
                  capacity_levers=[], pace_levers=[])
    if with_levers:
        regime["capacity_levers"] = _levers(result, IDS["users"])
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
    text = (f"Memory capacity: {_users(r['users'])} fit ({r['whole_users']} whole users); "
            "every user that fits is served.")
    if r["capacity_levers"]:
        text += " To fit more: " + _lever_text(r["capacity_levers"], +1) + "."
    lines = [("info", text)]
    side = "memory read" if r["bottleneck"] == BANDWIDTH_BOUND else "compute"
    text = (f"Step time: memory read {r['time_memory_read'] * 1e6:,.0f} µs, compute {r['time_compute'] * 1e6:,.0f} µs, "
            f"so {r['bottleneck']} ({side} takes {r['bottleneck_ratio']:.1f}× longer).")
    if r["pace_levers"]:
        text += " To shorten it (users fixed): " + _lever_text(r["pace_levers"], -1) + "."
    lines.append(("info", text))
    if r["crossover_users"] is not None:
        lines.append(("info", f"Memory read and compute take equally long at about {r['crossover_users']:.1f} users: "
                              "up to there more users raise throughput almost one-for-one, above it throughput levels "
                              "off and interactivity falls."))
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
    """Short version for figure headers: [(kind, text)], one line, no lever lists."""
    if regime is None:
        return []
    r = regime
    text = (f"{_users(r['users'])} fit in memory · {r['bottleneck']} (memory read {r['time_memory_read'] * 1e6:,.0f} µs, "
            f"compute {r['time_compute'] * 1e6:,.0f} µs per step)")
    if r["crossover_users"] is not None:
        text += f" · throughput stops rising above about {r['crossover_users']:.1f} users"
    return [("info", text + ".")]
