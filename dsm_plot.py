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


def _display_order(model, order):
    ids = list(model.ids if order is None else order)
    if len(ids) != len(model.ids) or set(ids) != set(model.ids):
        raise ValueError("Display order must contain every parameter ID exactly once.")
    return ids


def _feedback_spans(ids, blocks):
    spans, seen = [], set()
    position = {key: i for i, key in enumerate(ids)}
    for block in blocks:
        if not block or set(block) - set(ids) or seen.intersection(block):
            raise ValueError("Feedback blocks must be nonempty, disjoint groups of known IDs.")
        indexes = sorted(position[key] for key in block)
        if indexes != list(range(indexes[0], indexes[0] + len(block))):
            raise ValueError("Each feedback block must be contiguous in the display order.")
        seen.update(block)
        spans.append((indexes[0], len(block)))
    return spans


def _outline_blocks(ax, spans):
    for start, size in spans:
        ax.add_patch(Rectangle((start - 0.5, start - 0.5), size, size,
                               fill=False, edgecolor="#DC6B20", linewidth=2.2, zorder=5))


def plot_structural_dsm(model, sequence=None):
    """Show parsed equation inputs before values or sensitivities are calculated."""
    from matplotlib.colors import ListedColormap

    sequence = model.sequence if sequence is None else sequence
    ids = _display_order(model, sequence.order)
    spans = _feedback_spans(ids, sequence.feedback_blocks)
    side = max(6, 0.30 * len(ids))
    fig, ax = plt.subplots(figsize=(side + 2, side + 2), layout="constrained")
    if not ids:
        ax.axis("off")
        ax.text(0.5, 0.5, "No parameters entered yet.", ha="center", va="center")
        return fig
    ax.imshow(sequence.matrix().to_numpy(), cmap=ListedColormap(["white", "#245DA8"]),
              vmin=0, vmax=1, interpolation="none")
    ax.set_xticks(range(len(ids)), ids, rotation=90, fontsize=8)
    ax.set_yticks(range(len(ids)), ids, fontsize=8)
    ax.tick_params(top=True, labeltop=True, bottom=False, labelbottom=False, length=0)
    for boundary in range(len(ids) + 1):
        ax.axhline(boundary - 0.5, color="#DADDE2", lw=0.4)
        ax.axvline(boundary - 0.5, color="#DADDE2", lw=0.4)
    _outline_blocks(ax, spans)
    ax.set_title("Sequenced equation structure", loc="left", pad=15)
    ax.set_xlabel("Blue = direct equation input; orange outline = coupled block. Row depends on column.\n"
                  "Parsed equations only: missing or invalid equations may hide dependencies.", labelpad=12)
    return fig


def e_label(value):
    if not math.isfinite(value):
        return "n/a"
    if value == 0:
        return "0.00"
    if abs(value) < 0.005 or abs(value) >= 100:
        return f"{value:+.1e}"
    return f"{value:+.2f}"


def plot_dsm(result, order=None, feedback_blocks=()):
    """Plot signed sensitivities in the chosen order, outlining coupled blocks."""
    ids = _display_order(result.model, order)
    spans = _feedback_spans(ids, feedback_blocks)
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
    _outline_blocks(ax, spans)
    for spine in ax.spines.values():
        spine.set(color="#525B68", linewidth=0.9)

    fig.text(0.055, 0.965, "Craftwerk parameter DSM", fontsize=19, weight="bold", color="#1B283B")
    subtitle = ("Sequenced DSM | direct sensitivities | orange outlines: coupled equations"
                if order is not None else "Parameter DSM | direct normalised partial sensitivities")
    fig.text(0.055, 0.928, subtitle,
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


def plot_teacher_dsm(result, order=None):
    """Native RaGraph/Plotly view, using the same API as the workshops.

    Colours distinguish dependency types; signed e is available on hover.
    'equal' avoids interpreting a negative sensitivity as a negative pie area.
    """
    from ragraph import plot

    ids = _display_order(result.model, order)

    if not result.graph.edges:
        import plotly.graph_objects as go
        fig = go.Figure()
        fig.add_annotation(text="No dependencies available yet. Fill the Excel input sheets and rerun.",
                           x=0.5, y=0.5, xref="paper", yref="paper", showarrow=False)
        fig.update_layout(title="Craftwerk parameter DSM", height=300,
                          xaxis={"visible": False}, yaxis={"visible": False})
        return fig

    return plot.dsm(
        leafs=[result.graph[key] for key in ids],
        edges=result.graph.edges,
        style=plot.Style(
            piemap=dict(display="kinds", mode="equal"),
        ),
    )


def plot_clustering_example(E, clustering):
    """Compare a complete signed DSM before and after weighted clustering."""
    import numpy as np

    fig, axes = plt.subplots(1, 2, figsize=(10, 5), layout="constrained")
    maximum = max(float(E.abs().to_numpy().max()), 1.0)
    for ax, order, title in zip(axes, [list(E.index), list(clustering.order)],
                                ["Original order", "MCL order"]):
        matrix = E.loc[order, order].to_numpy()
        ax.imshow(np.abs(matrix), cmap="Blues", vmin=0, vmax=maximum)
        ax.set_xticks(range(len(order)), order)
        ax.set_yticks(range(len(order)), order)
        ax.tick_params(top=True, labeltop=True, bottom=False, labelbottom=False, length=0)
        ax.set_xticks(np.arange(-0.5, len(order), 1), minor=True)
        ax.set_yticks(np.arange(-0.5, len(order), 1), minor=True)
        ax.grid(which="minor", color="#CDD5DF", linewidth=0.6)
        for row, column in zip(*np.nonzero(matrix)):
            color = "white" if abs(matrix[row, column]) > 0.6 * maximum else "#172A3A"
            ax.text(column, row, f"{matrix[row, column]:+.2f}", ha="center", va="center", color=color)
        ax.set_title(title, pad=15)
    start = 0
    for group in clustering.clusters:
        axes[1].add_patch(Rectangle((start - 0.5, start - 0.5), len(group), len(group),
                                    fill=False, edgecolor="#2B8A57", linewidth=2.5))
        start += len(group)
    fig.supxlabel("Illustrative sensitivities. Fill = |e|; text = signed e; green outlines = MCL clusters.\n"
                  "Rows depend on columns. Both views contain the same values.", fontsize=9)
    return fig


def save_figures(result, directory, *, goal_demo=False):
    """Export the main figures, with the three-tab explorer only on request."""
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    structural = plot_structural_dsm(result.model)
    structural.savefig(directory / "dsm_structural.png", dpi=140, facecolor="white", bbox_inches="tight")
    structural.savefig(directory / "dsm_structural.svg", facecolor="white", bbox_inches="tight")
    plt.close(structural)
    figure = plot_dsm(result, order=result.sequence.order, feedback_blocks=result.sequence.feedback_blocks)
    figure.savefig(directory / "dsm.png", dpi=180, facecolor="white", bbox_inches="tight", pad_inches=0.2)
    figure.savefig(directory / "dsm.svg", facecolor="white", bbox_inches="tight", pad_inches=0.2)
    plt.close(figure)
    teacher = plot_teacher_dsm(result, order=result.sequence.order)
    # Self-contained HTML: no CDN or internet required to open it.
    teacher.write_html(directory / ("dsm_ragraph.html" if goal_demo else "dsm_interactive.html"),
                       include_plotlyjs=True, full_html=True)
    if goal_demo:
        from dsm_html import write_dsm_html
        write_dsm_html(result, directory / "dsm_interactive.html")
    return directory
