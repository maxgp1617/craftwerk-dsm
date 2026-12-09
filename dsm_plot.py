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
LIMIT_COLOR = "#E60000"  # calculated value outside its Excel min/max
REGIME_WARNING = "#B35900"  # more users requested than fit in memory (regimes.py)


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


def _outline_blocks(ax, spans, column_spans=None):
    """Outline coupled blocks; with folded rows the column start differs from the row start."""
    for (start, size), (column, _) in zip(spans, column_spans or spans):
        ax.add_patch(Rectangle((column - 0.5, start - 0.5), size, size,
                               fill=False, edgecolor="#DC6B20", linewidth=2.2, zorder=5))


def _input_columns(ids, folded):
    """Number of leading columns that are folded inputs (they come first in sequence order)."""
    count = 0
    for key in ids:
        if key not in folded:
            break
        count += 1
    return count


def foldable_inputs(model, status=None, dependencies=None):
    """Design inputs whose DSM row is empty: no equation inputs and no incoming dependency.

    Their rows can be left out of the figure (the lecturers allow this): an input
    depends on nothing, so its row holds no information. Its column stays, so its
    influence on other parameters remains visible. Inputs that are still unfinished
    (missing or invalid value) keep their row, as in the HTML viewer.
    """
    incoming = set()
    if dependencies is not None:
        incoming = {row["target"] for row in dependencies.to_dict("records") if row["exists"] != 0}
    return {key for key in model.ids
            if model.meta[key]["role"] == "design" and not model.parents[key] and key not in incoming
            and (status is None or status.get(key, "available") == "available")}


def plot_structural_dsm(model, sequence=None, fold_inputs=False):
    """Show parsed equation inputs before values or sensitivities are calculated.

    fold_inputs: leave out the empty rows of design inputs (columns are kept).
    """
    from matplotlib.colors import ListedColormap

    sequence = model.sequence if sequence is None else sequence
    ids = _display_order(model, sequence.order)
    folded = foldable_inputs(model) if fold_inputs else set()
    rows = [key for key in ids if key not in folded]
    spans = _feedback_spans(rows, sequence.feedback_blocks)
    column_spans = _feedback_spans(ids, sequence.feedback_blocks)
    width, height = max(6, 0.30 * len(ids)), max(3, 0.30 * len(rows))
    fig, ax = plt.subplots(figsize=(width + 2, height + 2), layout="constrained")
    if not ids:
        ax.axis("off")
        ax.text(0.5, 0.5, "No parameters entered yet.", ha="center", va="center")
        return fig
    ax.imshow(sequence.matrix().loc[rows, ids].to_numpy(), cmap=ListedColormap(["white", "#245DA8"]),
              vmin=0, vmax=1, interpolation="none")
    ax.set_xticks(range(len(ids)), ids, rotation=90, fontsize=8)
    ax.set_yticks(range(len(rows)), rows, fontsize=8)
    ax.tick_params(top=True, labeltop=True, bottom=False, labelbottom=False, length=0)
    for boundary in range(len(rows) + 1):
        ax.axhline(boundary - 0.5, color="#DADDE2", lw=0.4)
    for boundary in range(len(ids) + 1):
        ax.axvline(boundary - 0.5, color="#DADDE2", lw=0.4)
    _outline_blocks(ax, spans, column_spans)
    if folded and _input_columns(ids, folded):
        ax.axvline(_input_columns(ids, folded) - 0.5, color="#525B68", lw=1.6, zorder=6)
    ax.set_title("Sequenced equation structure", loc="left", pad=15)
    folded_note = (f"\n{len(folded)} design-input rows left out: they are empty (inputs depend on nothing); "
                   "their columns are kept, left of the dark line." if folded else "")
    ax.set_xlabel("Blue = direct equation input; orange outline = coupled block. Row depends on column.\n"
                  "Parsed equations only: missing or invalid equations may hide dependencies." + folded_note,
                  labelpad=12)
    return fig


def e_label(value):
    if not math.isfinite(value):
        return "n/a"
    if value == 0:
        return "0.00"
    if abs(value) < 0.005 or abs(value) >= 100:
        return f"{value:+.1e}"
    return f"{value:+.2f}"


def plot_dsm(result, order=None, feedback_blocks=(), subset=None, fold_inputs=False):
    """Plot signed sensitivities in the chosen order, outlining coupled blocks.

    subset: optional parameter IDs to show as a readable excerpt (same order and
    values; rows and columns outside the subset are left out).
    fold_inputs: leave out the empty rows of design inputs; every column is kept,
    so the matrix becomes rectangular (inputs as columns only).
    """
    ids = _display_order(result.model, order)
    total = len(ids)
    if subset is not None:
        keep = set(subset)
        ids = [key for key in ids if key in keep]
        feedback_blocks = [part for part in ([k for k in block if k in keep] for block in feedback_blocks)
                           if len(part) > 1]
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
    status = (dict(result.parameters["calculation_status"]) if "calculation_status" in result.parameters else None)
    folded = (foldable_inputs(result.model, status, getattr(result, "dependencies", None)) & set(ids)
              if fold_inputs else set())
    rows = [key for key in ids if key not in folded]
    index = {key: i for i, key in enumerate(ids)}          # column positions
    row_index = {key: i for i, key in enumerate(rows)}     # row positions
    count, row_count = len(ids), len(rows)
    column_spans = spans
    spans = _feedback_spans(rows, feedback_blocks)
    exceeded = {}
    if excel_mode:
        from limits import describe, exceeded_limits
        exceeded = {item["id"]: item for item in exceeded_limits(result) if item["id"] in row_index}
    side = max(5.5, 0.60 * count)
    side_rows = max(3.0, 0.60 * row_count)
    longest = max(TextPath((0, 0), f"{result.model.meta[k]['name']} ({k})", size=9)
                  .get_extents().width / 72 for k in ids)
    # Vertical layout in inches: footer | matrix | column labels | header text.
    header_lines = []                                   # (text, colour, bold) below the title and subtitle
    if subset is not None:
        header_lines.append((f"Excerpt: {count} of {total} parameters; the other rows and columns are left out.",
                             "#245DA8", False))
    elif excel_mode:
        pending = int((result.parameters["calculation_status"] != "available").sum())
        if pending:
            header_lines.append((f"{pending} of {count} parameter values pending or blocked.", "#245DA8", False))
        # Memory capacity vs requested users, and memory bandwidth vs compute (regimes.py), one compact line
        from regimes import compact_regime_lines, operating_regime
        header_lines += [(text, REGIME_WARNING if kind == "warning" else "#245DA8", kind == "warning")
                         for kind, text in compact_regime_lines(operating_regime(result, with_levers=False))]
    elif subset is None:
        header_lines.append(("   ·   ".join(f"{key} = {result.values[key]:g}" for key in result.model.design_ids),
                             "#245DA8", False))
    header_lines += [("⚠ Limit exceeded: " + describe(item) + "; the KPIs belong to a design that breaks it.",
                      LIMIT_COLOR, True) for item in exceeded.values()]
    header = 1.35 + 0.42 * len(header_lines)
    footer = 1.45 + (0.4 if exceeded else 0)
    height = footer + side_rows + max(1.0, longest + 0.3) + header
    width = side + 6.0 + (4.5 if exceeded else 0)
    fig = plt.figure(figsize=(width, height), facecolor="white")
    ax = fig.add_axes([5.6 / width, footer / height, side / width, side_rows / height])
    ax.set(xlim=(-0.5, count - 0.5), ylim=(row_count - 0.5, -0.5))
    ax.set_aspect("equal")
    ax.set_xticks([])
    ax.set_yticks([])

    for c, key in enumerate(ids):
        meta = result.model.meta[key]
        ax.text(c, -0.73, f"{meta['name']} ({key})", rotation=90,
                ha="left", va="bottom", fontsize=9, color=LIMIT_COLOR if key in exceeded else "#242A33",
                weight="bold" if key in exceeded else "normal", clip_on=False)
    for i, key in enumerate(rows):
        meta = result.model.meta[key]
        broken = key in exceeded
        c = index[key]  # the diagonal cell: own row, own column
        ax.add_patch(Rectangle((c - 0.5, i - 0.5), 1, 1, facecolor=LIMIT_COLOR if broken else "#B9B8B3", zorder=1))
        ax.text(c, i, ROLE_LETTERS.get(meta["role"], "?") + ("!" if broken else ""), ha="center", va="center",
                color="white", fontsize=12, weight="bold", zorder=4)
        ax.text(-3.25, i, f"{meta['name']}  ({key})", ha="right", va="center",
                fontsize=10, color=LIMIT_COLOR if broken else "#242A33",
                weight="bold" if broken else "normal", clip_on=False)
        ax.text(-0.75, i, meta["component"], ha="right", va="center",
                fontsize=8.5, color="#707784", fontstyle="italic", clip_on=False)
        if broken:
            # Whole row tinted, the breach written next to it, and its direct causes outlined.
            ax.add_patch(Rectangle((-0.5, i - 0.5), count, 1, facecolor=LIMIT_COLOR, alpha=0.08, linewidth=0, zorder=0))
            ax.text(count - 0.2, i, "◀ LIMIT EXCEEDED: " + describe(exceeded[key]), ha="left", va="center",
                    fontsize=10, color=LIMIT_COLOR, weight="bold", clip_on=False)
            for source in result.model.parents[key] & set(index):
                ax.add_patch(Rectangle((index[source] - 0.5, i - 0.5), 1, 1, fill=False,
                                       edgecolor=LIMIT_COLOR, linewidth=4.0, zorder=6))

    shown = set()                                       # '?', 'x', 'hatch': markers used in this figure
    for edge in result.graph.edges:
        if edge.source.name not in index or edge.target.name not in row_index:
            continue
        column, row = index[edge.source.name], row_index[edge.target.name]
        ax.add_patch(Rectangle((column - 0.46, row - 0.46), 0.92, 0.92,
                               facecolor=COLORS.get(edge.kind, COLORS["unknown"]),
                               hatch="//" if edge.kind == "unresolved" else None,
                               edgecolor="#D4D9DF", linewidth=0, zorder=2))
        label = e_label(edge.weights.get("e", math.nan))
        if excel_mode and edge.annotations.get("e_status", "") not in {
                "ok", "undefined_zero_reference", "nondifferentiable_point"}:
            label = "?"; shown.add("?")
        ax.text(column, row, label, ha="center", va="center", color="white",
                fontsize=8 if "e" in label else 11, zorder=4)  # powers of ten need a smaller font to fit
    if excel_mode:
        for row in result.dependencies.to_dict("records"):
            if row["exists"] == 0 and row["source"] in index and row["target"] in row_index:
                shown.add("x")
                ax.text(index[row["source"]], row_index[row["target"]], "×", ha="center", va="center",
                        color="#9AA2AD", fontsize=13)
    for boundary in range(row_count + 1):
        ax.axhline(boundary - 0.5, color="#DADDE2", lw=0.65, zorder=3)
    for boundary in range(count + 1):
        ax.axvline(boundary - 0.5, color="#DADDE2", lw=0.65, zorder=3)
    _outline_blocks(ax, spans, column_spans)
    if folded and _input_columns(ids, folded):
        # Left of this line: input columns only (inputs -> calculated parameters).
        ax.axvline(_input_columns(ids, folded) - 0.5, color="#525B68", lw=2.4, zorder=5)
    for spine in ax.spines.values():
        spine.set(color="#525B68", linewidth=0.9)

    def from_top(inches):
        return 1 - inches / height

    def from_bottom(inches):
        return inches / height

    if any(edge.kind == "unresolved" for edge in result.graph.edges):
        shown.add("hatch")
    fig.text(0.055, from_top(0.5), "Craftwerk parameter DSM", fontsize=26, weight="bold", color="#1B283B", va="center")
    subtitle = "Row depends on column · cell = direct sensitivity e"
    if order is not None and spans:
        subtitle += " · orange box = coupled equations (feedback loop)"
    fig.text(0.055, from_top(1.0), subtitle, fontsize=15, color="#566173", va="center")
    for line, (text, colour, bold) in enumerate(header_lines):
        fig.text(0.055, from_top(1.45 + 0.42 * line), text, fontsize=15, color=colour,
                 weight="bold" if bold else "normal", va="center")
    handles = [Patch(color=color, label=kind.capitalize()) for kind, color in COLORS.items()
               if kind not in {"unknown", "unresolved"}]
    if excel_mode and any(edge.kind in {"unknown", "unresolved"} for edge in result.graph.edges):
        handles.append(Patch(color=COLORS["unknown"], label="Type pending"))
    if exceeded:
        handles.append(Patch(facecolor="white", edgecolor=LIMIT_COLOR, linewidth=2, label="Direct cause of exceeded limit"))
    shift = footer - 1.45
    fig.legend(handles=handles, loc="lower left", bbox_to_anchor=(0.05, from_bottom(0.75 + shift)),
               ncol=len(handles), frameon=False, fontsize=15, handlelength=1.2, columnspacing=1.8)
    notes = ["Diagonal: C input, D calculated, P KPI."]
    if folded:
        notes.append(f"{len(folded)} empty input rows folded: inputs keep only their columns, left of the dark line.")
    if "?" in shown:
        notes.append("? = pending.")
    if "x" in shown:
        notes.append("× = declared absent.")
    if "hatch" in shown:
        notes.append("Hatched = existence not yet decided.")
    fig.text(0.055, from_bottom(0.4 + shift), "  ".join(notes), fontsize=14, color="#566173", va="center")
    if exceeded:
        fig.text(0.055, from_bottom(0.4), "Red row = limit exceeded; red outline = its direct causes "
                 "(root causes and the change needed: limit_traceback.csv and the explorer).",
                 fontsize=14, color=LIMIT_COLOR, va="center")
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


def save_limit_excerpts(result, directory):
    """Write one readable excerpt per exceeded limit: dsm_limit_<id>.png.

    The excerpt holds the parameter, its direct causes and its coupled block.
    Old excerpts are removed first so none is left from an earlier run.
    """
    directory = Path(directory)
    for old in directory.glob("dsm_limit_*.png"):
        old.unlink()
    if getattr(result.model, "mode", "csv") != "excel":
        return []
    from limits import exceeded_limits
    written = []
    for item in exceeded_limits(result):
        key = item["id"]
        block = next((b for b in result.sequence.feedback_blocks if key in b), [])
        subset = {key, *block, *result.model.parents[key]}
        excerpt = plot_dsm(result, order=result.sequence.order,
                           feedback_blocks=result.sequence.feedback_blocks, subset=subset,
                           fold_inputs=True)
        path = directory / f"dsm_limit_{key}.png"
        excerpt.savefig(path, dpi=200, facecolor="white", bbox_inches="tight", pad_inches=0.2)
        plt.close(excerpt)
        written.append(path)
    return written


def save_figures(result, directory, *, goal_demo=False):
    """Export the main figures, with the three-tab explorer only on request."""
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    structural = plot_structural_dsm(result.model, fold_inputs=True)
    structural.savefig(directory / "dsm_structural.png", dpi=140, facecolor="white", bbox_inches="tight")
    structural.savefig(directory / "dsm_structural.svg", facecolor="white", bbox_inches="tight")
    plt.close(structural)
    figure = plot_dsm(result, order=result.sequence.order, feedback_blocks=result.sequence.feedback_blocks,
                      fold_inputs=True)
    figure.savefig(directory / "dsm.png", dpi=180, facecolor="white", bbox_inches="tight", pad_inches=0.2)
    figure.savefig(directory / "dsm.svg", facecolor="white", bbox_inches="tight", pad_inches=0.2)
    plt.close(figure)
    save_limit_excerpts(result, directory)
    teacher = plot_teacher_dsm(result, order=result.sequence.order)
    # Self-contained HTML: no CDN or internet required to open it.
    teacher.write_html(directory / ("dsm_ragraph.html" if goal_demo else "dsm_interactive.html"),
                       include_plotlyjs=True, full_html=True)
    if goal_demo:
        from dsm_html import write_dsm_html
        write_dsm_html(result, directory / "dsm_interactive.html")
    return directory
