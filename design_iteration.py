"""Two design iterations per mode, each step chosen from the current KPI DSM (compare_modes.py).

Every user that fits in memory is served (KPI STK_users), so an interactive and a throughput
configuration are two different DESIGNS. Iteration 0 is the workbook design: 19.6 users fit
and it is compute-bound. Each step changes only the chiplet level inputs that the KPI DSM of
the current design ranks highest for the KPI of that mode, sized just large enough to move the
bottleneck, and reruns the full model (all limits are checked again).

Interactive design (goal: interactivity, tokens/s per user)
  1. Iteration 0 DSM: interactivity e = -3.30 on memory layers (every user that fits slows the
     others) -> one memory layer fewer (4 -> 3): 3.2 users fit, now memory-bandwidth-bound.
  2. Iteration 1 DSM: interactivity e = +0.97 on data rate per connection, which (unlike
     connection density) does not cost user slots and lowers cost per token -> data rate x2.5.
Throughput design (goal: throughput, tokens/s per system)
  1. Iteration 0 DSM: throughput e = +0.95 on compute tiles and MACs per tile, which also lower
     cost per token -> tiles x2, MACs per tile x1.375 (1,024 -> 1,408): now memory-bandwidth-bound;
     the tiles take 49 % of the non-SRAM logic area, just inside the 50 % limit (x1.5 would
     break it).
  2. Iteration 1 DSM: throughput e = +3.07 on logic die area (more users fit) -> die area x1.1
     (600 -> 660 mm2): 26.5 users fit, compute-bound, area use 0.45.

Run `python design_iteration.py`; results go to outputs/design_iteration/.
"""
from __future__ import annotations

import argparse
import math
from pathlib import Path

import matplotlib
import matplotlib.pyplot as plt
import pandas as pd

from compare_modes import INVERTED_KPIS, _kpi_label, _select_columns, compare_modes, plot_mode_comparison
from dsm_model import DSMModel
from limits import exceeded_limits
from regimes import operating_regime

# Per mode, one dict per iteration: factor on the workbook value of each changed input.
STEPS = {
    "interactive": [{"MEM_layers": 0.75}, {"MIF_rate_conn": 2.5}],
    "throughput": [{"CMP_tiles": 2.0, "CMP_macs_tile": 1.375}, {"LOG_area": 1.1}],
}
MIN_ABS_E = 0.20


def design_after(model: DSMModel, mode: str, iteration: int) -> dict[str, float]:
    """Absolute input values of `mode` after `iteration` steps (integers stay integers)."""
    workbook = dict(zip(model.design_ids, model.read_design_vector()[0]))
    values = {}
    for step in STEPS[mode][:iteration]:
        for key, factor in step.items():
            value = float(workbook[key]) * factor
            values[key] = float(round(value)) if model.meta[key]["data_type"] == "integer" else value
    return values


def run_iterations(model: DSMModel):
    """[iteration 0 (workbook design), iteration 1, iteration 2] as ModeComparison objects."""
    n = len(STEPS["interactive"])
    assert n == len(STEPS["throughput"])
    return [compare_modes(model, design_after(model, "interactive", i), design_after(model, "throughput", i))
            for i in range(n + 1)]


def _change_text(model: DSMModel, key: str, before: float, after: float) -> str:
    """'name a → b' for counts and small numbers, 'name ×F' for large physical values."""
    name = model.meta[key]["name"]
    name = name[0].lower() + name[1:] if name[1:2].islower() else name
    if max(abs(before), abs(after)) < 1e5:
        fmt = lambda v: f"{v:,.0f}" if v == int(v) else f"{v:g}"
        return f"{name} {fmt(before)} → {fmt(after)}"
    return f"{name} ×{after / before:g}"


def step_notes(model: DSMModel, iteration: int) -> tuple[str, ...]:
    """Header lines: what changed in this iteration, per design."""
    notes = []
    for mode, label in (("interactive", "Top, interactive design"), ("throughput", "Bottom, throughput design")):
        before, after = design_after(model, mode, iteration - 1), design_after(model, mode, iteration)
        workbook = dict(zip(model.design_ids, model.read_design_vector()[0]))
        parts = [_change_text(model, key, before.get(key, float(workbook[key])), value)
                 for key, value in after.items() if before.get(key, float(workbook[key])) != value]
        notes.append(f"{label}, step {iteration}: " + ", ".join(parts) + ".")
    return tuple(notes)


def iteration_tables(model: DSMModel, its):
    """Changed inputs, KPI values and every KPI-input cell, per design and iteration."""
    workbook = dict(zip(model.design_ids, model.read_design_vector()[0]))
    inputs, kpis, cells = [], [], []
    for mode in ("interactive", "throughput"):
        changed = sorted({key for step in STEPS[mode] for key in step}, key=model.design_ids.index)
        for i, comp in enumerate(its):
            result = comp.interactive if mode == "interactive" else comp.throughput
            E = comp.E_interactive if mode == "interactive" else comp.E_throughput
            design = design_after(model, mode, i)
            for key in changed:
                inputs.append(dict(design=mode, iteration=i, id=key, name=model.meta[key]["name"],
                                   unit=model.meta[key]["unit"], value=design.get(key, float(workbook[key]))))
            for kpi in E.index:
                kpis.append(dict(design=mode, iteration=i, id=kpi, name=model.meta[kpi]["name"],
                                 unit=model.meta[kpi]["unit"], value=float(result.values[kpi])))
            if i == 0:
                continue
            E_prev = its[i - 1].E_interactive if mode == "interactive" else its[i - 1].E_throughput
            for kpi in E.index:
                sign = -1.0 if kpi in INVERTED_KPIS else 1.0       # as shown in the figures
                for key in E.columns:
                    a, b = sign * float(E_prev.loc[kpi, key]), sign * float(E.loc[kpi, key])
                    cells.append(dict(design=mode, iteration=i, kpi_as_shown=_kpi_label(model, kpi),
                                      input_id=key, input=model.meta[key]["name"],
                                      e_before=a, e_after=b, delta_e=b - a))
    kpis = pd.DataFrame(kpis)
    first = kpis[kpis["iteration"] == 0].set_index(["design", "id"])["value"]
    kpis["change_vs_workbook_pct"] = [100 * (row.value / first[(row.design, row.id)] - 1)
                                      if first[(row.design, row.id)] else math.nan for row in kpis.itertuples()]
    cells = pd.DataFrame(cells)
    cells = (cells.assign(_abs=cells["delta_e"].abs())
             .sort_values(["design", "iteration", "_abs"], ascending=[True, True, False], kind="stable")
             .drop(columns="_abs"))
    return pd.DataFrame(inputs), kpis, cells


def save_design_iteration(model: DSMModel, directory: Path | str) -> Path:
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    its = run_iterations(model)
    # Same columns in every figure: everything shown in any iteration, in workbook order.
    shown = set().union(*(_select_columns(comp, MIN_ABS_E, "workbook") for comp in its))
    columns = [key for key in model.design_ids if key in shown]
    for i, comp in enumerate(its):
        title = "Iteration 0: workbook design" if i == 0 else f"Iteration {i}: interactive vs. throughput design"
        fig = plot_mode_comparison(comp, min_abs_e=MIN_ABS_E, shift_threshold=None, columns=columns,
                                   title=title, header_notes=step_notes(model, i) if i else ())
        fig.savefig(directory / f"kpi_dsm_iteration_{i}.png", dpi=180, facecolor="white", bbox_inches="tight",
                    pad_inches=0.2)
        fig.savefig(directory / f"kpi_dsm_iteration_{i}.svg", facecolor="white", bbox_inches="tight", pad_inches=0.2)
        plt.close(fig)
    inputs, kpis, cells = iteration_tables(model, its)
    inputs.to_csv(directory / "design_iteration_inputs.csv", sep=";", index=False, encoding="utf-8")
    kpis.to_csv(directory / "design_iteration_kpis.csv", sep=";", index=False, encoding="utf-8")
    cells.to_csv(directory / "design_iteration_delta_e.csv", sep=";", index=False, encoding="utf-8")

    for i, comp in enumerate(its):
        for mode, result in (("interactive", comp.interactive), ("throughput", comp.throughput)):
            reg = operating_regime(result, with_levers=False)
            exceeded = [item["id"] for item in exceeded_limits(result)]
            print(f"iteration {i} {mode:11s}: {reg['users']:.3g} users fit, {reg['bottleneck']}; "
                  f"limits exceeded: {', '.join(exceeded) if exceeded else 'none'}")
    print(kpis.round(4).to_string(index=False))
    print(f"\nSaved figures and CSVs to {directory}.")
    return directory


def main():
    folder = Path(__file__).resolve().parent
    parser = argparse.ArgumentParser(description="KPI-DSM-guided design iterations: interactive and throughput design.")
    parser.add_argument("--parameters", type=Path,
                        default=folder / "inputs" / "craftwerk_parameters_updated_new.xlsx")
    parser.add_argument("--dependencies", type=Path,
                        default=folder / "inputs" / "craftwerk_dependencies_updated.xlsx")
    parser.add_argument("--output", type=Path, default=folder / "outputs" / "design_iteration")
    args = parser.parse_args()
    save_design_iteration(DSMModel.from_excel(args.parameters, args.dependencies), args.output)


if __name__ == "__main__":
    matplotlib.use("Agg")
    main()
