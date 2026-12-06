"""Labelled Craftwerk DSM and the teacher's native RaGraph interactive view."""
from __future__ import annotations

import math
from pathlib import Path

import matplotlib.pyplot as plt
from matplotlib.patches import Patch, Rectangle
from matplotlib.textpath import TextPath

COLORS = {
    "thermal": "#B84B2F",
    "spatial": "#245DA8",
    "cost": "#7754A6",
    "power": "#9E6B0F",
    "data": "#168263",
    "unknown": "#707C8D",
    "unresolved": "#707C8D",
}
ROLE_LETTERS = {"design": "C", "derived": "D", "performance": "P"}


def e_label(value):
    if not math.isfinite(value):
        return "n/a"
    if value == 0:
        return "0.00"
    if abs(value) < 0.005 or abs(value) >= 100:
        return f"{value:+.1e}"
    return f"{value:+.2f}"


def plot_dsm(result):
    """Plot the RaGraph edges: typed cells, signed e-values and role diagonal.

    Input-vector order and display order both follow parameters.csv.
    Component names are metadata; no clustering is implied by the display.
    """
    ids = result.model.ids
    excel_mode = getattr(result.model, "mode", "csv") == "excel"
    if not ids:
        fig, ax = plt.subplots(figsize=(11, 5), facecolor="white")
        ax.axis("off")
        ax.text(0.05, 0.85, "Craftwerk parameter DSM", transform=ax.transAxes,
                fontsize=19, weight="bold", color="#1B283B")
        ax.text(0.05, 0.59, "No parameters entered yet.", transform=ax.transAxes, fontsize=14)
        ax.text(0.05, 0.42, "Fill the Parameters and Dependencies sheets in inputs/, save, and rerun.",
                transform=ax.transAxes, fontsize=11, color="#566173")
        return fig
    index = {key: i for i, key in enumerate(ids)}
    count = len(ids)
    side = max(5.5, 0.60 * count)
    longest = max(TextPath((0, 0), f"{result.model.meta[k]['name']} ({k})", size=9)
                  .get_extents().width / 72 for k in ids)
    height = side + 1.8 + max(2.5, longest + 0.6)
    fig = plt.figure(figsize=(side + 6.0, height), facecolor="white")
    ax = fig.add_axes([5.6 / (side + 6), 1.8 / height,
                       side / (side + 6), side / height])
    ax.set(xlim=(-0.5, count - 0.5), ylim=(count - 0.5, -0.5))
    ax.set_aspect("equal")
    ax.set_xticks([])
    ax.set_yticks([])

    for i, key in enumerate(ids):
        meta = result.model.meta[key]
        ax.add_patch(Rectangle((i - 0.5, i - 0.5), 1, 1, facecolor="#B9B8B3", zorder=1))
        ax.text(i, i, ROLE_LETTERS.get(meta["role"], "?"), ha="center", va="center",
                color="white", fontsize=12, weight="bold", zorder=4)
        ax.text(-3.25, i, f"{meta['name']}  ({key})", ha="right", va="center",
                fontsize=10, color="#242A33", clip_on=False)
        ax.text(-0.75, i, meta["component"], ha="right", va="center",
                fontsize=8.5, color="#707784", fontstyle="italic", clip_on=False)
        ax.text(i, -0.73, f"{meta['name']} ({key})", rotation=90,
                ha="left", va="bottom", fontsize=9, color="#242A33", clip_on=False)

    for edge in result.graph.edges:
        column, row = index[edge.source.name], index[edge.target.name]
        ax.add_patch(Rectangle((column - 0.46, row - 0.46), 0.92, 0.92,
                               facecolor=COLORS.get(edge.kind, COLORS["unknown"]),
                               hatch="//" if edge.kind == "unresolved" else None,
                               edgecolor="#D4D9DF", linewidth=0, zorder=2))
        label = e_label(edge.weights.get("e", math.nan))
        if excel_mode and edge.annotations.get("e_status", "") not in {
                "ok", "undefined_zero_reference", "nondifferentiable_point"}:
            label = "?"
        ax.text(column, row, label,
                ha="center", va="center", color="white", fontsize=11, zorder=4)
    if excel_mode:
        for row in result.dependencies.to_dict("records"):
            if row["exists"] == 0:
                ax.text(index[row["source"]], index[row["target"]], "×", ha="center", va="center",
                        color="#9AA2AD", fontsize=13)
    for boundary in range(count + 1):
        p = boundary - 0.5
        ax.axhline(p, color="#DADDE2", lw=0.65, zorder=3)
        ax.axvline(p, color="#DADDE2", lw=0.65, zorder=3)
    for spine in ax.spines.values():
        spine.set(color="#525B68", linewidth=0.9)

    fig.text(0.055, 0.965, "Craftwerk parameter DSM", fontsize=19, weight="bold", color="#1B283B")
    fig.text(0.055, 0.928, "Parameter DSM | direct normalised partial sensitivities",
             fontsize=11, color="#566173")
    if excel_mode:
        available = int((result.parameters["calculation_status"] == "available").sum())
        inputs = f"{available} of {count} parameter values available; {count-available} pending or blocked"
    else:
        inputs = "   ·   ".join(f"{key} = {result.values[key]:g}" for key in result.model.design_ids)
    fig.text(0.055, 0.89, inputs, fontsize=11, color="#245DA8")
    handles = [Patch(color=color, label=kind.capitalize()) for kind, color in COLORS.items()
               if kind not in {"unknown", "unresolved"}]
    if excel_mode:
        handles.append(Patch(color=COLORS["unknown"], label="Type pending"))
    fig.legend(handles=handles, loc="lower center", bbox_to_anchor=(0.54, 1.05 / height),
               ncol=6 if excel_mode else 5, frameon=False, fontsize=10, handlelength=1.0, columnspacing=1.4)
    fig.text(0.055, 0.71 / height,
             "Read: row depends on column. Cell number = direct e, with other equation inputs held fixed.",
             fontsize=9, color="#566173")
    fig.text(0.055, 0.47 / height,
             ("C = design/input, D = derived, P = performance. ? = pending; × = declared absent; blank = unlisted."
              if excel_mode else "Diagonal: C = design choice/input, D = derived, P = performance. Blank cell = no dependency."),
             fontsize=9, color="#566173")
    fig.text(0.055, 0.225 / height,
             "Integer/binary e-values use a continuous relaxation. Hatched cells have unresolved existence.",
             fontsize=8.5, color="#707784")
    return fig


def plot_teacher_dsm(result):
    """Native RaGraph/Plotly view, using the same API as the workshops.

    Colours distinguish dependency types; signed e is available on hover.
    'equal' avoids interpreting a negative sensitivity as a negative pie area.
    """
    from ragraph import plot

    if not result.graph.edges:
        import plotly.graph_objects as go
        fig = go.Figure()
        fig.add_annotation(text="No dependencies available yet. Fill the Excel input sheets and rerun.",
                           x=0.5, y=0.5, xref="paper", yref="paper", showarrow=False)
        fig.update_layout(title="Craftwerk parameter DSM", height=300,
                          xaxis={"visible": False}, yaxis={"visible": False})
        return fig

    return plot.dsm(
        leafs=[result.graph[key] for key in result.model.ids],
        edges=result.graph.edges,
        style=plot.Style(
            piemap=dict(display="kinds", mode="equal"),
        ),
    )


def save_figures(result, directory):
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    figure = plot_dsm(result)
    figure.savefig(directory / "dsm.png", dpi=180, facecolor="white", bbox_inches="tight", pad_inches=0.2)
    figure.savefig(directory / "dsm.svg", facecolor="white", bbox_inches="tight", pad_inches=0.2)
    plt.close(figure)
    teacher = plot_teacher_dsm(result)
    # Self-contained HTML: no CDN or internet required to open it.
    teacher.write_html(directory / "dsm_interactive.html", include_plotlyjs=True, full_html=True)
    return directory
