"""Compare Craftwerk Interactive vs. Throughput operating modes (Goals 1 & 2).

Evaluates the same Craftwerk DSM at two serving modes (low-batch Interactive
vs. high-batch Throughput), computes exact total input-to-KPI sensitivities
including indirect paths and the electro-thermal feedback loop, and exports
a dsm.png-styled comparison figure alongside SVG and CSV summaries.
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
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

SHIFT_COLOR = "#000000"  # black outline highlighting strong regime shifts
NEG_COLOR = "#D62828"    # crisp red for negative sensitivities (e < 0)


@dataclass(frozen=True)
class ModeComparison:
    """Evaluated results and total input-to-KPI sensitivities for two modes."""

    interactive: ModelResult
    throughput: ModelResult
    E_interactive: pd.DataFrame
    E_throughput: pd.DataFrame
    kpi_table: pd.DataFrame
    sensitivity_table: pd.DataFrame
    interactive_users: float
    throughput_users: float
    user_param: str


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
    """Identify memory-bound vs. compute-bound regime when step timings exist."""
    t_mem = result.values.get("MIF_time_read")
    t_comp = result.values.get("CMP_time_step")
    if t_mem is None or t_comp is None:
        return ""
    if not (math.isfinite(float(t_mem)) and math.isfinite(float(t_comp))):
        return ""
    return "memory-bound" if float(t_mem) >= float(t_comp) else "compute-bound"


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
    interactive_users: float = 1.0,
    throughput_users: float = 100.0,
    user_param: str = "EXT_users_req",
) -> ModeComparison:
    """Run Interactive and Throughput operating points and build comparison tables."""
    interactive = evaluate_state(model, {user_param: interactive_users})
    throughput = evaluate_state(model, {user_param: throughput_users})
    e_int = total_kpi_matrix(interactive)
    e_thr = total_kpi_matrix(throughput)

    kpi_rows = []
    for kpi in e_int.index:
        meta = model.meta[kpi]
        v_int = float(interactive.values.get(kpi, math.nan))
        v_thr = float(throughput.values.get(kpi, math.nan))
        ratio = v_thr / v_int if math.isfinite(v_int) and math.isfinite(v_thr) and v_int != 0 else math.nan
        change_pct = 100.0 * (ratio - 1.0) if math.isfinite(ratio) else math.nan
        kpi_rows.append(
            dict(
                id=kpi,
                name=meta["name"],
                unit=meta.get("unit", ""),
                interactive=v_int,
                throughput=v_thr,
                ratio_thr_over_int=ratio,
                change_pct=change_pct,
            )
        )
    kpi_table = pd.DataFrame(kpi_rows).set_index("id") if kpi_rows else pd.DataFrame()

    sens_rows = []
    for source in e_int.columns:
        meta = model.meta[source]
        s_int = e_int[source]
        s_thr = e_thr[source]
        delta = s_thr - s_int
        combined_abs = pd.concat([s_int.abs(), s_thr.abs()]).dropna()
        max_abs_e = float(combined_abs.max()) if not combined_abs.empty else 0.0
        delta_abs = delta.abs().dropna()
        max_abs_delta = float(delta_abs.max()) if not delta_abs.empty else 0.0
        row = dict(
            id=source,
            name=meta["name"],
            component=meta.get("component", ""),
            value_status=meta.get("value_status", ""),
            max_abs_e=max_abs_e,
            max_abs_delta=max_abs_delta,
        )
        for kpi in e_int.index:
            row[f"{kpi}_interactive"] = float(s_int.loc[kpi])
            row[f"{kpi}_throughput"] = float(s_thr.loc[kpi])
            row[f"{kpi}_delta"] = float(delta.loc[kpi])
        sens_rows.append(row)
    sensitivity_table = (
        pd.DataFrame(sens_rows).set_index("id").sort_values(["max_abs_e", "max_abs_delta"], ascending=False)
        if sens_rows
        else pd.DataFrame()
    )

    return ModeComparison(
        interactive=interactive,
        throughput=throughput,
        E_interactive=e_int,
        E_throughput=e_thr,
        kpi_table=kpi_table,
        sensitivity_table=sensitivity_table,
        interactive_users=float(interactive_users),
        throughput_users=float(throughput_users),
        user_param=user_param,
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
    return _blend_hex(base, t), e_label(v), text_color


def _select_columns(
    comparison: ModeComparison,
    min_abs_e: float,
    sort: str,
) -> list[str]:
    """Filter and order design-input columns for display."""
    e_int, e_thr = comparison.E_interactive, comparison.E_throughput
    all_cols = list(e_int.columns)
    if not all_cols:
        return []
    max_abs = {}
    for col in all_cols:
        vals = pd.concat([e_int[col].abs(), e_thr[col].abs()]).dropna()
        max_abs[col] = float(vals.max()) if not vals.empty else 0.0
    if min_abs_e > 0:
        kept = [col for col in all_cols if max_abs[col] >= min_abs_e]
        if not kept:
            kept = [max(all_cols, key=max_abs.get)]
    else:
        kept = all_cols
    if sort == "max_e":
        kept.sort(key=lambda c: (-max_abs[c], all_cols.index(c)))
    elif sort != "workbook":
        raise ValueError(f"Unsupported sort mode: {sort!r}. Use 'max_e' or 'workbook'.")
    return kept


def _mode_caption(prefix: str, result: ModelResult, user_param: str, users_req: float) -> str:
    """Build a concise section header for one operating-mode panel."""
    parts = [f"{user_param} = {users_req:g}"]
    u_eff = result.values.get("EXT_users")
    if u_eff is not None and math.isfinite(float(u_eff)):
        parts.append(f"U = {float(u_eff):.3g}")
    regime = _bottleneck_note(result)
    if regime:
        parts.append(regime)
    return f"{prefix} ({', '.join(parts)})"


def plot_mode_comparison(
    comparison: ModeComparison,
    *,
    min_abs_e: float = 0.20,
    sort: str = "max_e",
    shift_threshold: float = 0.50,
):
    """Plot stacked Interactive vs. Throughput total-sensitivity matrices styled like dsm.png."""
    model = comparison.interactive.model
    kpis = list(comparison.E_interactive.index)
    cols = _select_columns(comparison, min_abs_e=min_abs_e, sort=sort)
    n_rows, n_cols = len(kpis), len(cols)

    if n_rows == 0 or n_cols == 0:
        fig, ax = plt.subplots(figsize=(10, 4), facecolor="white")
        ax.axis("off")
        ax.text(0.05, 0.7, "Craftwerk mode comparison", fontsize=19, weight="bold", color="#1B283B")
        ax.text(0.05, 0.45, "No KPIs or design inputs available to compare.", fontsize=12, color="#566173")
        return fig

    e_int = comparison.E_interactive.loc[kpis, cols]
    e_thr = comparison.E_throughput.loc[kpis, cols]

    exc_int = {item["id"]: item for item in exceeded_limits(comparison.interactive)}
    exc_thr = {item["id"]: item for item in exceeded_limits(comparison.throughput)}
    all_exceeded = [("Interactive", item) for item in exc_int.values()] + [
        ("Throughput", item) for item in exc_thr.values()
    ]

    def _panel_text(prefix_regime: str, goal: str, result: ModelResult, users_req: float) -> tuple[str, str]:
        regime = _bottleneck_note(result) or prefix_regime
        u_eff = result.values.get("EXT_users")
        if prefix_regime == "memory-bound":
            u_count = "1 user" if users_req == 1 else f"{users_req:g} users"
            title = f"Reference state q with {u_count}"
        else:
            title = "Reference state q with maximal possible amount of users"
        u_str = f", U = {float(u_eff):.3g}" if u_eff is not None and math.isfinite(float(u_eff)) else ""
        sub = f"→ {regime} working state\nwith {goal} ({comparison.user_param} = {users_req:g}{u_str})"
        return title, sub

    top_title, top_sub = _panel_text("memory-bound", "highest possible interactivity", comparison.interactive, comparison.interactive_users)
    bot_title, bot_sub = _panel_text("compute-bound", "highest possible throughput", comparison.throughput, comparison.throughput_users)

    # Measure text extents in inches (same TextPath strategy as dsm_plot.py).
    longest_col = max(
        TextPath((0, 0), f"{model.meta[k]['name']} ({k})", size=9).get_extents().width / 72
        for k in cols
    )
    longest_kpi = max(
        TextPath((0, 0), f"{model.meta[k]['name']}  ({k})", size=10).get_extents().width / 72
        for k in kpis
    )
    longest_hdr = max(
        TextPath((0, 0), top_title, size=11.5).get_extents().width / 72,
        TextPath((0, 0), bot_title, size=11.5).get_extents().width / 72,
        *(TextPath((0, 0), line, size=9).get_extents().width / 72 for line in top_sub.splitlines()),
        *(TextPath((0, 0), line, size=9).get_extents().width / 72 for line in bot_sub.splitlines()),
    )

    cell = 0.50
    matrix_w = max(5.5, cell * n_cols)
    panel_h = max(2.2, cell * n_rows)

    left_in = max(3.5, longest_kpi + 1.35, longest_hdr + 1.25)
    right_in = 1.65
    footer_in = 1.65
    gap_in = 0.72
    col_label_in = max(1.0, longest_col + 0.25)
    header_in = 1.35 + (0.28 * len(all_exceeded) if all_exceeded else 0.0)

    width = left_in + matrix_w + right_in
    height = footer_in + panel_h + gap_in + panel_h + col_label_in + header_in

    fig = plt.figure(figsize=(width, height), facecolor="white")
    bot_y = footer_in / height
    top_y = (footer_in + panel_h + gap_in) / height

    ax_top = fig.add_axes([left_in / width, top_y, matrix_w / width, panel_h / height])
    ax_bot = fig.add_axes([left_in / width, bot_y, matrix_w / width, panel_h / height])

    # Identify cells with strong regime shifts between the two modes.
    shifts = set()
    for r_idx, kpi in enumerate(kpis):
        for c_idx, col in enumerate(cols):
            v1, v2 = float(e_int.loc[kpi, col]), float(e_thr.loc[kpi, col])
            if math.isfinite(v1) and math.isfinite(v2) and abs(v2 - v1) >= shift_threshold:
                shifts.add((r_idx, c_idx))

    panels = [
        (ax_top, comparison.interactive, e_int, exc_int, True),
        (ax_bot, comparison.throughput, e_thr, exc_thr, False),
    ]
    for ax, res, matrix, exceeded, show_col_labels in panels:
        ax.set(xlim=(-0.5, n_cols - 0.5), ylim=(n_rows - 0.5, -0.5))
        ax.set_aspect("equal")
        ax.set_xticks([])
        ax.set_yticks([])

        if show_col_labels:
            for c_idx, key in enumerate(cols):
                meta = model.meta[key]
                ax.text(
                    c_idx,
                    -0.72,
                    f"{meta['name']} ({key})",
                    rotation=90,
                    ha="left",
                    va="bottom",
                    fontsize=9,
                    color="#242A33",
                    clip_on=False,
                )

        # Right-side column header for KPI values.
        ax.text(
            n_cols - 0.15,
            -0.68,
            "Value",
            ha="left",
            va="bottom",
            fontsize=9,
            weight="bold",
            color="#566173",
            clip_on=False,
        )

        for r_idx, kpi in enumerate(kpis):
            meta = model.meta[kpi]
            broken = kpi in exceeded
            # Grey "P" badge mirroring the diagonal P cell in dsm.png.
            ax.add_patch(
                Rectangle(
                    (-1.45, r_idx - 0.44),
                    0.82,
                    0.88,
                    facecolor=LIMIT_COLOR if broken else "#B9B8B3",
                    zorder=2,
                    clip_on=False,
                )
            )
            ax.text(
                -1.04,
                r_idx,
                ROLE_LETTERS.get(meta["role"], "P") + ("!" if broken else ""),
                ha="center",
                va="center",
                color="white",
                fontsize=11,
                weight="bold",
                zorder=4,
                clip_on=False,
            )
            ax.text(
                -1.65,
                r_idx,
                f"{meta['name']}  ({kpi})",
                ha="right",
                va="center",
                fontsize=10,
                color=LIMIT_COLOR if broken else "#242A33",
                weight="bold" if broken else "normal",
                clip_on=False,
            )

            val_str = _format_kpi_value(res.values.get(kpi), meta.get("unit", ""))
            ax.text(
                n_cols - 0.15,
                r_idx,
                val_str,
                ha="left",
                va="center",
                fontsize=9.5,
                weight="bold",
                color=LIMIT_COLOR if broken else "#242A33",
                clip_on=False,
            )

            for c_idx, col in enumerate(cols):
                val = float(matrix.loc[kpi, col])
                bg, label, fg = _cell_style(val)
                if bg is not None:
                    ax.add_patch(
                        Rectangle(
                            (c_idx - 0.46, r_idx - 0.46),
                            0.92,
                            0.92,
                            facecolor=bg,
                            linewidth=0,
                            zorder=2,
                        )
                    )
                ax.text(
                    c_idx,
                    r_idx,
                    label,
                    ha="center",
                    va="center",
                    color=fg,
                    fontsize=7.5 if "e" in label else 9.5,
                    weight="bold" if (r_idx, c_idx) in shifts else "normal",
                    zorder=4,
                )
                if (r_idx, c_idx) in shifts:
                    ax.add_patch(
                        Rectangle(
                            (c_idx - 0.48, r_idx - 0.48),
                            0.96,
                            0.96,
                            fill=False,
                            edgecolor=SHIFT_COLOR,
                            linewidth=1.8,
                            zorder=5,
                        )
                    )

        for b in range(n_rows + 1):
            ax.axhline(b - 0.5, color="#DADDE2", lw=0.65, zorder=3)
        for b in range(n_cols + 1):
            ax.axvline(b - 0.5, color="#DADDE2", lw=0.65, zorder=3)
        for spine in ax.spines.values():
            spine.set(color="#525B68", linewidth=0.9)

    # Panel headings: Interactive sits cleanly in the left margin just above top rows
    # (clear of rotated column labels); Throughput sits directly above bottom panel.
    def from_top(inches: float) -> float:
        return 1.0 - inches / height

    def from_bottom(inches: float) -> float:
        return inches / height

    left_x = 0.45 / width
    for ax_panel, title, cap in [
        (ax_top, top_title, top_sub),
        (ax_bot, bot_title, bot_sub),
    ]:
        ax_panel.text(
            -1.65,
            -1.15,
            title,
            ha="right",
            va="bottom",
            fontsize=11.5,
            weight="bold",
            color="#1B283B",
            clip_on=False,
        )
        ax_panel.text(
            -1.65,
            -0.58,
            cap,
            ha="right",
            va="bottom",
            fontsize=9,
            color="#245DA8",
            linespacing=1.25,
            clip_on=False,
        )

    fig.text(
        left_x,
        from_top(0.42),
        "Craftwerk mode comparison — Inputs → KPIs",
        fontsize=19,
        weight="bold",
        color="#1B283B",
        va="center",
    )
    fig.text(
        left_x,
        from_top(0.80),
        "Total normalised sensitivities (all direct, indirect and feedback-loop paths) | Interactive vs. Throughput",
        fontsize=11,
        color="#566173",
        va="center",
    )
    order_note = "sorted by max |e|" if sort == "max_e" else "workbook order"
    filter_note = f"max |e| ≥ {min_abs_e:g}" if min_abs_e > 0 else "all inputs"
    fig.text(
        left_x,
        from_top(1.12),
        f"Only {comparison.user_param} varies between modes (all other {len(comparison.E_interactive.columns) - 1} design inputs identical)  ·  "
        f"Showing {n_cols} of {len(comparison.E_interactive.columns)} inputs ({filter_note}, {order_note})  ·  "
        f"{len(shifts)} cells with regime shift |Δe| ≥ {shift_threshold:g}",
        fontsize=10.5,
        color="#245DA8",
        va="center",
    )
    for idx, (mode_name, item) in enumerate(all_exceeded):
        fig.text(
            left_x,
            from_top(1.44 + 0.28 * idx),
            f"⚠ {mode_name} limit exceeded: " + describe(item),
            fontsize=10.5,
            color=LIMIT_COLOR,
            weight="bold",
            va="center",
        )

    handles = [
        Patch(color=COLORS["spatial"], label="KPI rises (e > 0)"),
        Patch(color=NEG_COLOR, label="KPI falls (e < 0)"),
        Patch(facecolor="white", edgecolor="#DADDE2", linewidth=1, label="Zero / inactive at state"),
        Patch(facecolor="white", edgecolor=SHIFT_COLOR, linewidth=2, label=f"Regime shift (|Δe| ≥ {shift_threshold:g})"),
    ]
    fig.legend(
        handles=handles,
        loc="lower left",
        bbox_to_anchor=(left_x, from_bottom(1.10)),
        ncol=4,
        frameon=False,
        fontsize=10.5,
        handlelength=1.1,
        columnspacing=1.6,
    )
    fig.text(
        left_x,
        from_bottom(0.75),
        "Read: KPI row responds to design-input column. Cell number = total local sensitivity e = (% change in KPI) / (% change in input), including loop passes.",
        fontsize=10.5,
        color="#566173",
    )
    fig.text(
        left_x,
        from_bottom(0.49),
        "Direction: e > 0 improves Interactivity, Throughput and Model coverage, whereas e < 0 improves Energy/token and Cost/token.",
        fontsize=10.5,
        color="#566173",
    )
    fig.text(
        left_x,
        from_bottom(0.23),
        "Black outline highlights parameters whose sensitivity shifts strongly between memory-bound Interactive and compute-bound Throughput modes.",
        fontsize=10,
        color="#707784",
    )
    return fig


def save_mode_comparison(
    comparison: ModeComparison,
    directory: Path | str,
    *,
    min_abs_e: float = 0.20,
    sort: str = "max_e",
    shift_threshold: float = 0.50,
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
    return directory


def main():
    folder = Path(__file__).resolve().parent
    parser = argparse.ArgumentParser(description="Compare Craftwerk Interactive vs. Throughput modes.")
    parser.add_argument("--parameters", type=Path, default=folder / "inputs" / "craftwerk_parameters_named.xlsx")
    parser.add_argument("--dependencies", type=Path, default=folder / "inputs" / "craftwerk_dependencies_named.xlsx")
    parser.add_argument("--interactive-users", type=float, default=1.0)
    parser.add_argument("--throughput-users", type=float, default=100.0)
    parser.add_argument("--min-abs-e", type=float, default=0.20, help="Hide inputs with max |e| below this threshold (0 = show all).")
    parser.add_argument("--sort", choices=["max_e", "workbook"], default="max_e")
    parser.add_argument("--shift-threshold", type=float, default=0.50, help="Highlight cells with |e_thr - e_int| >= threshold.")
    parser.add_argument("--output", type=Path, default=folder / "outputs")
    args = parser.parse_args()

    model = DSMModel.from_excel(args.parameters, args.dependencies)
    comparison = compare_modes(
        model,
        interactive_users=args.interactive_users,
        throughput_users=args.throughput_users,
    )
    save_mode_comparison(
        comparison,
        args.output,
        min_abs_e=args.min_abs_e,
        sort=args.sort,
        shift_threshold=args.shift_threshold,
    )

    print("KPI comparison (Interactive vs. Throughput):")
    print(comparison.kpi_table[["name", "unit", "interactive", "throughput", "change_pct"]].to_string())
    print("\nTop 10 inputs by regime shift |e_thr - e_int|:")
    top_shifts = comparison.sensitivity_table.sort_values("max_abs_delta", ascending=False).head(10)
    print(top_shifts[["name", "component", "max_abs_e", "max_abs_delta"]].round(3).to_string())
    print(f"\nSaved mode_comparison.png/.svg and CSV summaries to {args.output}.")


if __name__ == "__main__":
    main()
