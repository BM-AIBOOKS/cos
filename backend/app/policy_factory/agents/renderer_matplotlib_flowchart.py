"""
MatplotlibFlowchartRenderer — top-down vertical flowchart from a DiagramSpec.
No LLM. No external dependencies. Pure matplotlib.

Pipeline position:
    DiagramSpec → MatplotlibFlowchartRenderer → PNG bytes
"""
from __future__ import annotations

import io
import textwrap

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.patches as mpatches
from matplotlib.patches import FancyBboxPatch

from .procedure_parser import DiagramSpec, DiagramNode

# ── Visio colour palette (matches swimlane) ────────────────────────────────────
C_TITLE    = "#1F3864"
C_HDR_BG   = "#4472C4"
C_HDR_FG   = "#FFFFFF"
C_PROCESS  = "#DEEAF1"
C_DECISION = "#FFF2CC"
C_STARTEND = "#C5D9EE"
C_BORDER   = "#2E75B6"
C_ARROW    = "#2F4F4F"
C_TEXT     = "#1A1A1A"

# ── Layout constants (all in inches) ─────────────────────────────────────────
FIG_W     = 8.0    # figure width
COL_X     = 4.0    # centre x of main column
NODE_W    = 5.4    # process / oval width
DEC_W     = 4.2    # decision diamond width
LINE_H    = 0.155  # one text line height
BOX_PAD   = 0.22   # vertical text padding inside boxes
Y_GAP     = 0.30   # vertical gap between consecutive nodes
PHASE_H   = 0.34   # phase-header bar height
PHASE_GAP = 0.20   # space above a phase-header bar


# ── Helpers ───────────────────────────────────────────────────────────────────

def _wrap(text: str, chars: int) -> list[str]:
    lines: list[str] = []
    for para in (text or "").split("\n"):
        if len(para) <= chars:
            lines.append(para)
        else:
            lines.extend(textwrap.wrap(para, chars) or [para])
    return lines or [""]


def _box_h(lines: list[str]) -> float:
    return max(0.45, len(lines) * LINE_H + 2 * BOX_PAD)


def _oval_h(lines: list[str]) -> float:
    return max(0.38, len(lines) * LINE_H + BOX_PAD * 1.2)


def _diamond_h(lines: list[str]) -> float:
    return max(0.70, len(lines) * LINE_H + 2 * BOX_PAD + 0.28)


def _text(ax, cx: float, cy: float, lines: list[str],
          sz: float = 7.5, lh: float = LINE_H,
          color: str = C_TEXT, z: int = 6) -> None:
    n = len(lines)
    for i, line in enumerate(lines):
        y = cy + (i - (n - 1) / 2) * lh
        ax.text(cx, y, line, fontsize=sz, ha="center", va="center",
                color=color, zorder=z, clip_on=False)


def _arrow(ax, x1: float, y1: float, x2: float, y2: float,
           label: str = "", z: int = 3) -> None:
    AP = dict(arrowstyle="->", color=C_ARROW, lw=0.8, mutation_scale=9,
              shrinkA=0, shrinkB=0)
    ax.annotate("", xy=(x2, y2), xytext=(x1, y1),
                arrowprops={**AP, "connectionstyle": "arc3,rad=0.0"},
                zorder=z, clip_on=False)
    if label:
        ax.text((x1 + x2) / 2 + 0.08, (y1 + y2) / 2, label,
                fontsize=5.5, color="#444", ha="left", va="center", zorder=7)


def _seg(ax, *pts, z: int = 3) -> None:
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    ax.plot(xs, ys, color=C_ARROW, lw=0.8,
            solid_capstyle="round", solid_joinstyle="round", zorder=z)


def _arrowhead(ax, x: float, y: float, direction: str = "down", z: int = 3) -> None:
    """Draw a small arrowhead."""
    sz = 0.08
    if direction == "down":
        ax.annotate("", xy=(x, y), xytext=(x, y - sz),
                    arrowprops=dict(arrowstyle="->", color=C_ARROW, lw=0.8,
                                   mutation_scale=9, shrinkA=0, shrinkB=0),
                    zorder=z, clip_on=False)
    elif direction == "left":
        ax.annotate("", xy=(x, y), xytext=(x + sz, y),
                    arrowprops=dict(arrowstyle="->", color=C_ARROW, lw=0.8,
                                   mutation_scale=9, shrinkA=0, shrinkB=0),
                    zorder=z, clip_on=False)


# ── Main renderer ─────────────────────────────────────────────────────────────

class MatplotlibFlowchartRenderer:
    """
    Renders a DiagramSpec as a top-down flowchart.

    Layout rules:
    - Nodes are drawn top-to-bottom in order (phase_idx, slot_idx).
    - Each phase gets a coloured header banner.
    - Decision nodes: "Yes" branch goes straight down;
      "No" branch arcs right → down → re-enters from the right side.
    - All connector lines are behind node shapes (zorder < 4).
    """

    def render(self, spec: DiagramSpec) -> bytes:
        nodes = sorted(spec.nodes, key=lambda n: (n.phase_idx, n.slot_idx))
        if not nodes:
            return b""

        # ── chars per line for each shape type ────────────────────────────
        chars_proc = int(NODE_W / 0.056)
        chars_dec  = int(DEC_W * 0.68 / 0.056)
        chars_oval = int(NODE_W * 0.80 / 0.056)

        # ── Pass 1: compute node heights + y positions ────────────────────
        NodeInfo = dict  # {lines, h, cy, node}
        info: dict[str, NodeInfo] = {}

        y_cursor = 0.55          # start below title
        prev_phase = -1

        for node in nodes:
            # Phase banner gap
            if node.phase_idx != prev_phase:
                if prev_phase >= 0:
                    y_cursor += PHASE_GAP
                y_cursor += PHASE_H + PHASE_GAP * 0.5
                prev_phase = node.phase_idx

            nt = node.node_type
            if nt in ("start", "end"):
                lines = _wrap(node.title, chars_oval)
                h     = _oval_h(lines)
            elif nt == "decision":
                lines = _wrap(node.title, chars_dec)
                h     = _diamond_h(lines)
            else:
                lines = _wrap(node.title, chars_proc)
                h     = _box_h(lines)

            cy = y_cursor + h / 2
            info[node.node_id] = {"lines": lines, "h": h, "cy": cy, "node": node}
            y_cursor = cy + h / 2 + Y_GAP

        fig_h = y_cursor + 0.4

        # ── Pass 2: figure + axes ─────────────────────────────────────────
        dpi = 180
        fig, ax = plt.subplots(figsize=(FIG_W, fig_h), dpi=dpi)
        ax.set_xlim(0, FIG_W)
        ax.set_ylim(fig_h, 0)     # y=0 at top, increases downward
        ax.axis("off")
        fig.patch.set_facecolor("white")
        ax.set_facecolor("white")

        # Title
        part_sfx = f" — Part {spec.part_no} of {spec.total_parts}" if spec.total_parts > 1 else ""
        ax.text(FIG_W / 2, 0.26,
                f"Flowchart: {spec.title}{part_sfx}",
                fontsize=9.5, fontweight="bold", ha="center", va="center",
                color=C_TITLE, zorder=10)

        # ── Phase banners ─────────────────────────────────────────────────
        # Recompute phase banner y positions from info dict
        phase_first: dict[int, str] = {}   # phase_idx → first node_id in that phase
        for node in nodes:
            if node.phase_idx not in phase_first:
                phase_first[node.phase_idx] = node.node_id

        drawn_phases: set[int] = set()
        for pi, nid in sorted(phase_first.items()):
            if pi in drawn_phases:
                continue
            drawn_phases.add(pi)
            n_info = info[nid]
            ph_top = n_info["cy"] - n_info["h"] / 2 - PHASE_GAP * 0.5 - PHASE_H
            ax.add_patch(plt.Rectangle(
                (0.15, ph_top), FIG_W - 0.30, PHASE_H,
                fc=C_HDR_BG, ec="none", zorder=2, clip_on=False))
            phase_label = nodes[next(
                i for i, n in enumerate(nodes) if n.phase_idx == pi
            )].phase or f"Phase {pi + 1}"
            ax.text(FIG_W / 2, ph_top + PHASE_H / 2, phase_label,
                    fontsize=8.5, fontweight="bold", ha="center", va="center",
                    color=C_HDR_FG, zorder=5)

        # ── Draw edges (behind nodes) ─────────────────────────────────────
        edge_map: dict[str, list[tuple[str, str]]] = {}
        for e in spec.edges:
            edge_map.setdefault(e.from_id, []).append((e.to_id, e.condition or ""))

        RIGHT_X = COL_X + NODE_W / 2 + 0.55   # x for the "No" detour path

        for edge in spec.edges:
            if edge.from_id not in info or edge.to_id not in info:
                continue
            if edge.from_id == edge.to_id:
                continue

            src_info = info[edge.from_id]
            dst_info = info[edge.to_id]
            src_node = src_info["node"]
            sh       = src_info["h"]
            dh       = dst_info["h"]
            sx, sy   = COL_X, src_info["cy"] + sh / 2   # bottom of source
            dx, dy   = COL_X, dst_info["cy"] - dh / 2   # top of dest
            cond_lc  = (edge.condition or "").strip().lower()

            is_decision_no = (
                src_node.node_type == "decision"
                and ("no" in cond_lc or "fail" in cond_lc or "else" in cond_lc)
            )

            if is_decision_no:
                # No branch: right vertex of diamond → right detour → dest right edge
                diamond_right_x = COL_X + DEC_W / 2
                diamond_mid_y   = src_info["cy"]
                dest_right_x    = COL_X + NODE_W / 2

                # Polyline: (diamond right, mid_y) → (RIGHT_X, mid_y) →
                #           (RIGHT_X, dst_cy) → (dest right, dst_cy)
                dst_cy = dst_info["cy"]
                _seg(ax,
                     (diamond_right_x, diamond_mid_y),
                     (RIGHT_X, diamond_mid_y),
                     (RIGHT_X, dst_cy),
                     z=3)
                # Arrowhead pointing left into the dest node's right side
                ax.annotate("", xy=(dest_right_x, dst_cy),
                            xytext=(RIGHT_X + 0.01, dst_cy),
                            arrowprops=dict(arrowstyle="->", color=C_ARROW, lw=0.8,
                                           mutation_scale=9, shrinkA=0, shrinkB=0),
                            zorder=3, clip_on=False)
                # Label
                ax.text(diamond_right_x + 0.06, diamond_mid_y - 0.06,
                        edge.condition or "No", fontsize=5.5, color="#444",
                        ha="left", va="bottom", zorder=7)
            else:
                # Straight vertical arrow
                # Decision "Yes": bottom of diamond to top of next node
                if src_node.node_type == "decision":
                    sy = src_info["cy"] + sh / 2  # bottom tip of diamond
                ax.annotate("", xy=(dx, dy), xytext=(sx, sy),
                            arrowprops=dict(arrowstyle="->", color=C_ARROW, lw=0.8,
                                           mutation_scale=9, shrinkA=0, shrinkB=0,
                                           connectionstyle="arc3,rad=0.0"),
                            zorder=3, clip_on=False)
                cond_label = edge.condition or ""
                if cond_label:
                    ax.text(sx + 0.1, (sy + dy) / 2, cond_label,
                            fontsize=5.5, color="#444", ha="left", va="center", zorder=7)

        # ── Draw nodes (on top of edges) ──────────────────────────────────
        for node in nodes:
            n_info = info[node.node_id]
            lines, h, cy = n_info["lines"], n_info["h"], n_info["cy"]
            nt = node.node_type

            if nt in ("start", "end"):
                el = mpatches.Ellipse(
                    (COL_X, cy), NODE_W, h,
                    fc=C_STARTEND, ec=C_BORDER, lw=1.0, zorder=4, clip_on=False)
                ax.add_patch(el)
                _text(ax, COL_X, cy, lines, sz=8.0, z=6)

            elif nt == "decision":
                dw, dh = DEC_W, h
                xs = [COL_X,           COL_X + dw / 2, COL_X,           COL_X - dw / 2, COL_X]
                ys = [cy - dh / 2,     cy,              cy + dh / 2,     cy,              cy - dh / 2]
                ax.fill(xs, ys, fc=C_DECISION, ec=C_BORDER, lw=0.9, zorder=4, clip_on=False)
                _text(ax, COL_X, cy, lines, sz=7.0, z=6)

            else:  # process
                bw, bh = NODE_W, h
                ax.add_patch(FancyBboxPatch(
                    (COL_X - bw / 2, cy - bh / 2), bw, bh,
                    boxstyle="round,pad=0.015",
                    fc=C_PROCESS, ec=C_BORDER, lw=0.9, zorder=4, clip_on=False))
                _text(ax, COL_X, cy, lines, sz=7.5, z=6)

        plt.tight_layout(pad=0.08)
        buf = io.BytesIO()
        fig.savefig(buf, format="png", dpi=dpi, bbox_inches="tight",
                    facecolor="white", edgecolor="none")
        plt.close(fig)
        buf.seek(0)
        return buf.read()
