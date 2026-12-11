"""Inputs -> KPIs: the KPI DSM of one design, or of an interactive and a throughput design.

The number of users is not an input: every user that fits in memory is served (KPI
STK_users). An "interactive" and a "throughput" configuration are therefore two DESIGNS
(different input values), not two user counts. compare_modes() evaluates both designs, computes
the exact total input-to-KPI sensitivities (indirect paths and the electro-thermal loop
included) and plot_mode_comparison() draws them; with no design changes it draws one panel,
the KPI DSM of the workbook design. design_iteration.py uses this for one design step per mode.
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass, field
import math
from pathlib import Path

import matplotlib.pyplot as plt
from matplotlib.colors import to_rgb
from matplotlib.patches import Patch, Rectangle
from matplotlib.textpath import TextPath
import numpy as np
import pandas as pd

from dsm_html import input_kpi_summary
from dsm_model import DSMModel, ModelError, ModelResult
from dsm_plot import COLORS, LIMIT_COLOR, ROLE_LETTERS, e_label
from limits import describe, exceeded_limits
from regimes import BANDWIDTH_BOUND, COMPUTE_BOUND, describe_regime, operating_regime, regime_table

# Column `design_parameter_type` of the parameter workbook. The KPI DSM shows the input groups
# in this order: chiplet level first (the engineer's own choices), then higher level, then external.
DESIGN_PARAMETER_TYPES = (
    "Chiplet level design parameters",
    "Higher level design parameters",
    "External effects",
)
NOT_CLASSIFIED = "Not classified"   # blank or unknown value in the workbook column


def design_parameter_type(model: DSMModel, key: str) -> str:
    """The input's group from the workbook column `design_parameter_type` (case-insensitive)."""
    value = str(model.meta[key].get("design_parameter_type", "") or "").strip().lower()
    return next((name for name in DESIGN_PARAMETER_TYPES if name.lower() == value), NOT_CLASSIFIED)


def input_groups(model: DSMModel, keys: list[str]) -> list[tuple[str, list[str]]]:
    """Split `keys` into the design-parameter groups, in the fixed group order; empty groups dropped."""
    groups = {name: [] for name in (*DESIGN_PARAMETER_TYPES, NOT_CLASSIFIED)}
    for key in keys:
        groups[design_parameter_type(model, key)].append(key)
    return [(name, members) for name, members in groups.items() if members]


SHIFT_COLOR = "#000000"  # black outline highlighting strong regime shifts
NEG_COLOR = "#D62828"    # crisp red for negative sensitivities (e < 0)
# KPIs where lower is better are drawn as their inverse in the KPI DSM, so that in every row a
# positive e (blue) is an improvement. e(1/y) = -e(y) exactly. CSVs keep the model KPIs.
INVERTED_KPIS = {
    "STK_energy_token": ("Tokens per joule", "tokens/J"),
    "STK_cost_token": ("Tokens per euro", "tokens/€"),
}


@dataclass(frozen=True)
class ModeComparison:
    """An interactive and a throughput design of the same model, with total input->KPI sensitivities.

    Without design changes both are the workbook design (`single` is then True).
    """

    interactive: ModelResult
    throughput: ModelResult
    E_interactive: pd.DataFrame
    E_throughput: pd.DataFrame
    kpi_table: pd.DataFrame
    sensitivity_table: pd.DataFrame
    interactive_overrides: dict = field(default_factory=dict)   # design changes of this design only
    throughput_overrides: dict = field(default_factory=dict)

    @property
    def single(self) -> bool:
        """Both designs are the same: one panel, one column of values."""
        return self.interactive_overrides == self.throughput_overrides


def evaluate_state(model: DSMModel, overrides: dict[str, float]) -> ModelResult:
    """Evaluate `model` with specific design-input overrides without mutating files."""
    vector = model.read_design_vector().copy()
    index = {key: i for i, key in enumerate(model.design_ids)}
    unknown = sorted(set(overrides) - set(index))
    if unknown:
        raise ModelError(f"Unknown design parameter(s): {', '.join(unknown)}.")
    for key, value in overrides.items():
        vector[0, index[key]] = float(value)
    return model.evaluate(vector)


def total_kpi_matrix(result: ModelResult) -> pd.DataFrame:
    """Return total local sensitivity matrix (KPIs as rows, design inputs as columns)."""
    summary = input_kpi_summary(result)
    kpis = list(summary["kpis"])
    inputs = list(summary["inputs"])
    frame = pd.DataFrame(summary["cells"])
    if frame.empty or not kpis or not inputs:
        return pd.DataFrame(index=kpis, columns=inputs, dtype=float)
    kpi_cells = frame.loc[frame["target"].isin(kpis)]
    matrix = kpi_cells.pivot(index="target", columns="source", values="e")
    return matrix.reindex(index=kpis, columns=inputs).astype(float)


def _bottleneck_note(result: ModelResult) -> str:
    """Time bottleneck per decode step: memory-bandwidth-bound vs. compute-bound.

    Not the same as memory CAPACITY (how many users fit, KPI STK_users); see regimes.py.
    """
    from regimes import memory_time_id
    t_mem = result.values.get(memory_time_id(result.model))
    t_comp = result.values.get("CMP_time_step")
    if t_mem is None or t_comp is None:
        return ""
    if not (math.isfinite(float(t_mem)) and math.isfinite(float(t_comp))):
        return ""
    return BANDWIDTH_BOUND if float(t_mem) >= float(t_comp) else COMPUTE_BOUND


def _format_kpi_value(value: float, unit: str) -> str:
    """Format a KPI value cleanly for presentation labels."""
    if value is None or not math.isfinite(float(value)):
        return "pending"
    v = float(value)
    unit = "" if unit in (None, "-") else str(unit)
    if unit == "J" and 0 < abs(v) < 1:
        return f"{v * 1e3:.4g} mJ"
    if unit == "Euros/token" and 0 < abs(v) < 1e-6:
        return f"{v * 1e9:.2f} n€"
    if unit == "1/s" and abs(v) >= 100:
        return f"{v:,.0f} 1/s" if abs(v) >= 1000 else f"{v:.1f} 1/s"
    if not unit and abs(v) >= 1e9:
        return f"{v / 1e9:.2f} B"
    return f"{v:.3g} {unit}".strip()


def compare_modes(
    model: DSMModel,
    interactive_overrides: dict[str, float] | None = None,
    throughput_overrides: dict[str, float] | None = None,
) -> ModeComparison:
    """Evaluate the interactive and the throughput design and build the comparison tables.

    Each `*_overrides` dict changes design inputs of that design only (e.g. one design iteration
    per mode). Without changes both designs are the workbook design and it is evaluated once.
    """
    interactive_overrides = dict(interactive_overrides or {})
    throughput_overrides = dict(throughput_overrides or {})
    interactive = evaluate_state(model, interactive_overrides)
    single = interactive_overrides == throughput_overrides
    throughput = interactive if single else evaluate_state(model, throughput_overrides)
    e_int = total_kpi_matrix(interactive)
    e_thr = e_int if single else total_kpi_matrix(throughput)

    kpi_rows = []
    for kpi in e_int.index:
        meta = model.meta[kpi]
        v_int = float(interactive.values.get(kpi, math.nan))
        row = dict(id=kpi, name=meta["name"], unit=meta.get("unit", ""))
        if single:
            row["value"] = v_int
        else:
            v_thr = float(throughput.values.get(kpi, math.nan))
            ratio = v_thr / v_int if math.isfinite(v_int) and math.isfinite(v_thr) and v_int != 0 else math.nan
            row.update(interactive=v_int, throughput=v_thr, ratio_thr_over_int=ratio,
                       change_pct=100.0 * (ratio - 1.0) if math.isfinite(ratio) else math.nan)
        kpi_rows.append(row)
    kpi_table = pd.DataFrame(kpi_rows).set_index("id") if kpi_rows else pd.DataFrame()

    sens_rows = []
    for source in e_int.columns:
        meta = model.meta[source]
        s_int, s_thr = e_int[source], e_thr[source]
        combined_abs = pd.concat([s_int.abs(), s_thr.abs()]).dropna()
        row = dict(id=source, name=meta["name"], design_parameter_type=design_parameter_type(model, source),
                   component=meta.get("component", ""), value_status=meta.get("value_status", ""),
                   max_abs_e=float(combined_abs.max()) if not combined_abs.empty else 0.0)
        if single:
            for kpi in e_int.index:
                row[kpi] = float(s_int.loc[kpi])
        else:
            delta_abs = (s_thr - s_int).abs().dropna()
            row["max_abs_delta"] = float(delta_abs.max()) if not delta_abs.empty else 0.0
            for kpi in e_int.index:
                row[f"{kpi}_interactive"] = float(s_int.loc[kpi])
                row[f"{kpi}_throughput"] = float(s_thr.loc[kpi])
                row[f"{kpi}_delta"] = float(s_thr.loc[kpi] - s_int.loc[kpi])
        sens_rows.append(row)
    # Same fixed row order as the figure (group order, then workbook order), so the CSV does not
    # reshuffle when input values change; sort on max_abs_e in Excel for a ranking.
    ordered = [key for _, members in input_groups(model, list(e_int.columns)) for key in members]
    sensitivity_table = pd.DataFrame(sens_rows).set_index("id").loc[ordered] if sens_rows else pd.DataFrame()

    return ModeComparison(
        interactive=interactive,
        throughput=throughput,
        E_interactive=e_int,
        E_throughput=e_thr,
        kpi_table=kpi_table,
        sensitivity_table=sensitivity_table,
        interactive_overrides=interactive_overrides,
        throughput_overrides=throughput_overrides,
    )


def _blend_hex(hex_color: str, strength: float) -> tuple[float, float, float]:
    """Interpolate linearly from white to `hex_color` for diverging sensitivity fills."""
    r, g, b = to_rgb(hex_color)
    t = max(0.0, min(1.0, strength))
    return (1.0 - t * (1.0 - r), 1.0 - t * (1.0 - g), 1.0 - t * (1.0 - b))


def _cell_style(value: float, vmax: float = 1.5) -> tuple[str | tuple[float, float, float] | None, str, str]:
    """Return (facecolor, text_label, text_color) matching dsm.png palette."""
    if value is None or not math.isfinite(float(value)):
        return "#EDF0F4", "?", "#526579"
    v = float(value)
    if abs(v) < 1e-9:
        return None, "0.00", "#9AA2AD"
    t = 0.16 + 0.84 * min(abs(v) / vmax, 1.0)
    base = COLORS["spatial"] if v > 0 else NEG_COLOR
    text_color = "white" if t >= 0.52 else "#1B283B"
    label = e_label(v) if abs(v) < 9.995 else f"{v:+.1f}"     # e.g. +16.1: fits the cell like +0.97
    return _blend_hex(base, t), label, text_color


def _select_columns(
    comparison: ModeComparison,
    min_abs_e: float,
    sort: str,
) -> list[str]:
    """Order the design-input columns by group: chiplet level, higher level, external effects.

    The chiplet level design parameters are always shown, also when their effect is small. The
    other groups show the inputs with max |e| >= min_abs_e in either state. Within a group the
    columns keep workbook order (sort="workbook", default: they stay in the same place when input
    values change) or are ranked by max |e| (sort="max_e": the order then follows the values).
    """
    if sort not in {"max_e", "workbook"}:
        raise ValueError(f"Unsupported sort mode: {sort!r}. Use 'max_e' or 'workbook'.")
    e_int, e_thr = comparison.E_interactive, comparison.E_throughput
    all_cols = list(e_int.columns)
    if not all_cols:
        return []
    model = comparison.interactive.model
    max_abs = {}
    for col in all_cols:
        vals = pd.concat([e_int[col].abs(), e_thr[col].abs()]).dropna()
        max_abs[col] = float(vals.max()) if not vals.empty else 0.0
    selected = []
    for name, members in input_groups(model, all_cols):
        if name != DESIGN_PARAMETER_TYPES[0] and min_abs_e > 0:
            members = [col for col in members if max_abs[col] >= min_abs_e]
        if sort == "max_e":
            members = sorted(members, key=lambda c: (-max_abs[c], all_cols.index(c)))
        selected += members
    return selected or [max(all_cols, key=max_abs.get)]


def _kpi_label(model: DSMModel, kpi: str) -> str:
    return INVERTED_KPIS[kpi][0] if kpi in INVERTED_KPIS else model.meta[kpi]["name"]


def _kpi_value_text(model: DSMModel, kpi: str, value) -> str:
    """Value as shown in the KPI DSM; inverted KPIs as 1/value in their own unit."""
    if kpi not in INVERTED_KPIS:
        return _format_kpi_value(value, model.meta[kpi].get("unit", ""))
    if value is None or not math.isfinite(float(value)) or float(value) == 0:
        return "pending"
    v = 1.0 / float(value)
    unit = INVERTED_KPIS[kpi][1]
    if v >= 1e9:
        return f"{v / 1e9:.3g} G {unit}"
    if v >= 1e6:
        return f"{v / 1e6:.3g} M {unit}"
    return f"{v:,.1f} {unit}" if v < 1000 else f"{v:,.0f} {unit}"


def plot_mode_comparison(
    comparison: ModeComparison,
    *,
    min_abs_e: float = 0.20,
    sort: str = "workbook",
    shift_threshold: float | None = 0.50,
    columns: list[str] | None = None,
    title: str | None = None,
    header_notes: tuple[str, ...] = (),
    panel_labels: tuple[str, ...] | None = None,
    boxed: tuple[tuple[int, str, str], ...] = (),
    bare: bool = False,
):
    """KPI DSM: total input -> KPI sensitivities, one panel per design (one panel if `single`).

    Labels are parameter names only (IDs are in the CSV files); text is sized for slides.
    `columns` fixes the inputs shown (put in group order), e.g. to keep two figures aligned;
    `shift_threshold` outlines cells that differ strongly between the two designs (None: no
    outlines); `header_notes` are extra lines under the title. For slides: `panel_labels`
    renames the panels, `boxed` = (panel index, KPI id, input id) cells to outline in black,
    `bare=True` leaves out title, notes, legend and footer (the slide carries them).
    """
    model = comparison.interactive.model
    single = comparison.single
    kpis = list(comparison.E_interactive.index)
    if columns is None:
        cols = _select_columns(comparison, min_abs_e=min_abs_e, sort=sort)
    else:
        cols = [key for _, members in input_groups(model, list(columns)) for key in members]
    n_rows, n_cols = len(kpis), len(cols)
    # Column groups as (first, stop, name, shown, total); the chiplet level group comes first.
    totals = {name: len(members) for name, members in input_groups(model, list(comparison.E_interactive.columns))}
    spans, start = [], 0
    for name, members in input_groups(model, cols):
        spans.append((start, start + len(members), name, len(members), totals[name]))
        start += len(members)
    n_chg = spans[0][3] if spans and spans[0][2] == DESIGN_PARAMETER_TYPES[0] else 0
    ink, muted, info, warn = "#1B283B", "#566173", "#245DA8", "#B35900"
    fs = dict(title=26, sub=15, note=15, panel=19, panel_sub=15, kpi=17, col=14.5, cell=14, tiny=11,
              value=15.5, value_head=13, legend=16, footer=15)
    if title is None:
        title = ("Inputs → KPIs: workbook design" if single and not comparison.interactive_overrides else
                 "Inputs → KPIs" if single else "Inputs → KPIs: interactive vs. throughput design")

    if n_rows == 0 or n_cols == 0:
        fig, ax = plt.subplots(figsize=(10, 4), facecolor="white")
        ax.axis("off")
        ax.text(0.05, 0.7, "Inputs → KPIs", fontsize=19, weight="bold", color=ink)
        ax.text(0.05, 0.45, "No KPIs or design inputs available to compare.", fontsize=12, color=muted)
        return fig

    if single:
        label = "Workbook design" if not comparison.interactive_overrides else "Design"
        panels = [(label, comparison.interactive, comparison.E_interactive.loc[kpis, cols])]
    else:
        panels = [("Interactive design", comparison.interactive, comparison.E_interactive.loc[kpis, cols]),
                  ("Throughput design", comparison.throughput, comparison.E_throughput.loc[kpis, cols])]
    if panel_labels is not None:
        panels = [(label, res, E) for label, (_, res, E) in zip(panel_labels, panels)]
    boxed_cells = {(i, kpis.index(kpi), cols.index(col)) for i, kpi, col in boxed if kpi in kpis and col in cols}
    exceeded = {label: {item["id"]: item for item in exceeded_limits(res)} for label, res, _ in panels}
    regimes = {label: operating_regime(res, with_levers=False) for label, res, _ in panels}

    def _panel_lines(label: str, result: ModelResult):
        """Short stacked heading for the left margin: users that fit, what sets the pace."""
        reg = regimes[label]
        if reg is None:
            return label, [(_bottleneck_note(result) or "", info)]
        return label, [(f"{reg['users']:.3g} users fit", muted), (reg["bottleneck"], info)]

    panel_text = [_panel_lines(label, res) for label, res, _ in panels]
    notes = [(text, ink, "normal") for text in header_notes]
    for label, reg in regimes.items():
        if reg is not None and reg["crossover_users"] is not None:
            prefix = "" if single else f"{label}: "
            notes.append((f"{prefix}memory read and compute take equally long at about {reg['crossover_users']:.1f} "
                          f"users; {reg['users']:.3g} fit, so the step is {reg['bottleneck']}.", info, "normal"))
    for label, items in exceeded.items():
        for item in items.values():
            notes.append((f"⚠ {label}, limit exceeded: " + describe(item), LIMIT_COLOR, "bold"))
    notes = [(text[0].upper() + text[1:], colour, weight) for text, colour, weight in notes]

    def width_in(text: str, size: float) -> float:
        return TextPath((0, 0), text, size=size).get_extents().width / 72

    # Layout in inches.
    cell = 0.70
    longest_col = max(width_in(model.meta[k]["name"], fs["col"]) for k in cols)
    longest_kpi = max(width_in(_kpi_label(model, k), fs["kpi"]) for k in kpis)
    longest_panel = max(max(width_in(t, fs["panel"]), *(width_in(s, fs["panel_sub"]) for s, _ in lines))
                        for t, lines in panel_text)
    matrix_w, panel_h = cell * n_cols, cell * n_rows
    left_in = max(longest_kpi, longest_panel) + 0.75   # headings sit in the left margin, clear of the labels
    right_in = 2.1
    panel_head_in = 0.35 + 0.30 * max(len(lines) for _, lines in panel_text) + 0.4
    group_band_in = 0.55 if len(spans) > 1 or n_chg else 0.0     # group names above the column labels
    col_label_in = max(longest_col + 0.3 + group_band_in, panel_head_in)
    header_in = 0.25 if bare else 1.25 + 0.38 * len(notes)
    footer_in = 0.25 if bare else 1.45
    width = left_in + matrix_w + right_in
    second = 0.0 if single else 0.45 + panel_head_in + panel_h
    height = header_in + col_label_in + panel_h + second + footer_in

    fig = plt.figure(figsize=(width, height), facecolor="white")
    axes = [fig.add_axes([left_in / width, (footer_in + second) / height, matrix_w / width, panel_h / height])]
    if not single:   # second panel below; its heading sits in the gap above it
        axes.append(fig.add_axes([left_in / width, footer_in / height, matrix_w / width, panel_h / height]))

    def from_top(inches: float) -> float:
        return 1.0 - inches / height

    shifts = set()
    if not single and shift_threshold is not None:
        for r_idx, kpi in enumerate(kpis):
            for c_idx, col in enumerate(cols):
                v1, v2 = float(panels[0][2].loc[kpi, col]), float(panels[1][2].loc[kpi, col])
                if math.isfinite(v1) and math.isfinite(v2) and abs(v2 - v1) >= shift_threshold:
                    shifts.add((r_idx, c_idx))

    for idx, (ax, (label, res, matrix), (panel_title, lines)) in enumerate(zip(axes, panels, panel_text)):
        broken_ids = exceeded[label]
        ax.set(xlim=(-0.5, n_cols - 0.5), ylim=(n_rows - 0.5, -0.5))
        ax.set_aspect("equal")
        ax.set_xticks([])
        ax.set_yticks([])
        for spine in ax.spines.values():
            spine.set(color="#525B68", linewidth=1.0)
        if idx == 0:
            for c_idx, key in enumerate(cols):
                ax.text(c_idx, -0.62, model.meta[key]["name"], rotation=90, ha="center", va="bottom",
                        fontsize=fs["col"], color=ink if c_idx < n_chg else "#242A33",
                        weight="bold" if c_idx < n_chg else "normal", clip_on=False)
            if group_band_in:
                # Group names with a bracket line, above the tallest column label.
                y_line = -0.62 - (longest_col + 0.12) / cell
                for first_col, stop, name, shown, total in spans:
                    group = f"{name} ({shown})" if shown == total else f"{name} ({shown} of {total} shown)"
                    ax.plot([first_col - 0.42, stop - 0.58], [y_line, y_line], color=ink, lw=1.6,
                            clip_on=False, solid_capstyle="butt")
                    ax.text(first_col - 0.42, y_line - 0.1, group, ha="left", va="bottom",
                            fontsize=fs["panel_sub"] + 1, weight="bold", color=ink, clip_on=False)
        for first_col, *_ in spans[1:]:
            ax.axvline(first_col - 0.5, color=ink, lw=3.2, zorder=6)   # boundary between groups
        # Panel heading: left-aligned at the figure margin, just above the matrix.
        x_left = -(left_in - 0.45) / cell - 0.5
        step = 0.30 / cell                                      # one heading line, in cell units
        for i, (text, colour) in enumerate(reversed(lines)):
            ax.text(x_left, -0.62 - i * step, text, ha="left", va="bottom", fontsize=fs["panel_sub"],
                    color=colour, weight="bold" if colour == warn else "normal", clip_on=False)
        ax.text(x_left, -0.62 - len(lines) * step - 0.06, panel_title, ha="left", va="bottom",
                fontsize=fs["panel"], weight="bold", color=ink, clip_on=False)
        ax.text(n_cols - 0.3, -0.62, "Value", ha="left", va="bottom", fontsize=fs["value_head"],
                weight="bold", color=muted, clip_on=False)

        for r_idx, kpi in enumerate(kpis):
            broken = kpi in broken_ids
            ax.text(-0.72, r_idx, _kpi_label(model, kpi) + (" ⚠" if broken else ""), ha="right", va="center",
                    fontsize=fs["kpi"], color=LIMIT_COLOR if broken else "#242A33",
                    weight="bold" if broken else "normal", clip_on=False)
            ax.text(n_cols - 0.3, r_idx, _kpi_value_text(model, kpi, res.values.get(kpi)),
                    ha="left", va="center", fontsize=fs["value"], weight="bold",
                    color=LIMIT_COLOR if broken else "#242A33", clip_on=False)
            sign = -1.0 if kpi in INVERTED_KPIS else 1.0
            for c_idx, col in enumerate(cols):
                val = sign * float(matrix.loc[kpi, col])
                if math.isfinite(val) and abs(val) < 0.005:      # effectively zero: no fill, quiet label
                    ax.text(c_idx, r_idx, "0", ha="center", va="center", color="#B3B9C2",
                            fontsize=fs["cell"] - 2, zorder=4)
                    continue
                bg, cell_label, fg = _cell_style(val)
                if bg is not None:
                    ax.add_patch(Rectangle((c_idx - 0.47, r_idx - 0.47), 0.94, 0.94, facecolor=bg,
                                           linewidth=0, zorder=2))
                outlined = (r_idx, c_idx) in shifts or (idx, r_idx, c_idx) in boxed_cells
                ax.text(c_idx, r_idx, cell_label, ha="center", va="center", color=fg,
                        fontsize=fs["tiny"] if "e" in cell_label else fs["cell"],
                        weight="bold" if outlined else "normal", zorder=4)
                if outlined:
                    ax.add_patch(Rectangle((c_idx - 0.485, r_idx - 0.485), 0.97, 0.97, fill=False,
                                           edgecolor=SHIFT_COLOR, linewidth=2.2, zorder=5))
        for boundary in range(n_rows + 1):
            ax.axhline(boundary - 0.5, color="#DADDE2", lw=0.7, zorder=3)
        for boundary in range(n_cols + 1):
            ax.axvline(boundary - 0.5, color="#DADDE2", lw=0.7, zorder=3)

    if bare:
        return fig
    margin = 0.45 / width
    fig.text(margin, from_top(0.5), title, fontsize=fs["title"],
             weight="bold", color=ink, va="center")
    fig.text(margin, from_top(0.98), "Cell = total sensitivity e: % change of the KPI (row) for a 1 % rise of the "
             "input (column), all paths and feedback loops included.", fontsize=fs["sub"], color=muted, va="center")
    for idx, (text, colour, weight) in enumerate(notes):
        fig.text(margin, from_top(1.4 + 0.38 * idx), text, fontsize=fs["note"], color=colour, weight=weight,
                 va="center")

    handles = [
        Patch(color=COLORS["spatial"], label="KPI improves (e > 0)"),
        Patch(color=NEG_COLOR, label="KPI gets worse (e < 0)"),
    ]
    if shifts or (not single and shift_threshold is not None):
        handles.append(Patch(facecolor="white", edgecolor=SHIFT_COLOR, linewidth=2.2,
                             label=f"Differs strongly between the designs (|Δe| ≥ {shift_threshold:g})"))
    fig.legend(handles=handles, loc="lower left", bbox_to_anchor=(margin, 0.78 / height), ncol=len(handles),
               frameon=False, fontsize=fs["legend"], handlelength=1.3, columnspacing=2.0)
    hidden = len(comparison.E_interactive.columns) - n_cols
    footer = ("Energy and cost are shown as tokens per joule and tokens per euro (1 / energy per token, "
              "1 / cost per token), so in every row higher is better.")
    if hidden > 0 and columns is not None:
        footer += f" {hidden} other inputs are not shown."
    elif hidden > 0 and min_abs_e > 0:
        where = "" if single else " in both designs"
        footer += (f" Inputs outside the chiplet level with |e| < {min_abs_e:g}{where} are left out "
                   f"({hidden} of {len(comparison.E_interactive.columns) - n_chg}).")
    fig.text(margin, 0.35 / height, footer, fontsize=fs["footer"], color=muted, va="center")
    return fig


def save_mode_comparison(
    comparison: ModeComparison,
    directory: Path | str,
    *,
    min_abs_e: float = 0.20,
    sort: str = "workbook",
    shift_threshold: float | None = 0.50,
) -> Path:
    """Export mode_comparison.png, .svg, and CSV tables into `directory`."""
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    fig = plot_mode_comparison(
        comparison,
        min_abs_e=min_abs_e,
        sort=sort,
        shift_threshold=shift_threshold,
    )
    fig.savefig(directory / "mode_comparison.png", dpi=180, facecolor="white", bbox_inches="tight", pad_inches=0.2)
    fig.savefig(directory / "mode_comparison.svg", facecolor="white", bbox_inches="tight", pad_inches=0.2)
    plt.close(fig)
    comparison.kpi_table.to_csv(directory / "mode_comparison_kpis.csv", sep=";", encoding="utf-8")
    comparison.sensitivity_table.to_csv(directory / "mode_comparison_sensitivities.csv", sep=";", encoding="utf-8")
    designs = ({"workbook": comparison.interactive} if comparison.single else
               {"interactive": comparison.interactive, "throughput": comparison.throughput})
    regimes = pd.concat({name: regime_table(operating_regime(res)) for name, res in designs.items()}, axis=1)
    regimes.columns = [name for name, _ in regimes.columns]
    regimes.to_csv(directory / "mode_comparison_regimes.csv", sep=";", encoding="utf-8")
    return directory


def main():
    folder = Path(__file__).resolve().parent
    parser = argparse.ArgumentParser(description="KPI DSM of the Craftwerk workbook design (inputs -> KPIs).")
    parser.add_argument("--parameters", type=Path, default=folder / "inputs" / "craftwerk_parameters_updated_new.xlsx")
    parser.add_argument("--dependencies", type=Path, default=folder / "inputs" / "craftwerk_dependencies_updated.xlsx")
    parser.add_argument("--min-abs-e", type=float, default=0.20, help="Hide inputs with max |e| below this threshold (0 = show all).")
    parser.add_argument("--sort", choices=["workbook", "max_e"], default="workbook",
                        help="workbook: fixed column order (default); max_e: rank by |e| (order follows the values).")
    parser.add_argument("--output", type=Path, default=folder / "outputs")
    args = parser.parse_args()

    model = DSMModel.from_excel(args.parameters, args.dependencies)
    comparison = compare_modes(model)
    save_mode_comparison(comparison, args.output, min_abs_e=args.min_abs_e, sort=args.sort)

    print("Workbook design:")
    for kind, text in describe_regime(operating_regime(comparison.interactive)):
        print(("  WARNING: " if kind == "warning" else "  ") + text)
    print("KPIs:")
    print(comparison.kpi_table[["name", "unit", "value"]].to_string())
    print("\nTop 10 inputs by max |e| on any KPI:")
    top = comparison.sensitivity_table.sort_values("max_abs_e", ascending=False).head(10)
    print(top[["name", "design_parameter_type", "max_abs_e"]].round(3).to_string())
    print(f"\nSaved mode_comparison.png/.svg and CSV summaries to {args.output}.")
    print("Interactive vs. throughput DESIGNS: python design_iteration.py")


if __name__ == "__main__":
    main()
