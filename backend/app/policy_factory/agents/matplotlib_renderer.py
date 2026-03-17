"""
Matplotlib Renderer — renders a LayoutGrid into a Visio-style PNG swimlane diagram.

No LLM. Fully deterministic from the LayoutGrid.

Pipeline position:
    LayoutGrid → MatplotlibRenderer → PNG bytes
"""
from __future__ import annotations

import io
import textwrap

from .layout_engine import LayoutGrid, LABEL_W, PHASE_W, TITLE_H, HDR_H, LINE_H


# ── Visio-accurate colour palette ─────────────────────────────────────────────
C_TITLE    = "#1F3864"   # title bar — dark navy
C_HDR_BG   = "#4472C4"   # phase column headers — Visio standard blue
C_LANE_A   = "#BDD7EE"   # lane label (even rows)
C_LANE_B   = "#DEEAF1"   # lane label (odd rows)
C_CELL_A   = "#EBF3FB"   # grid cell fill (even rows)
C_CELL_B   = "#F7FBFF"   # grid cell fill (odd rows)
C_PROCESS  = "#DEEAF1"   # process box fill
C_DECISION = "#FFF2CC"   # decision diamond fill
C_STARTEND = "#C5D9EE"   # start/end oval fill
C_BORDER   = "#2E75B6"   # node border — Visio medium blue
C_BADGE    = "#4472C4"   # step-number badge fill
C_GRID     = "#BDD7EE"   # cell grid lines
C_ARROW    = "#404040"   # connector colour
C_WHITE    = "#FFFFFF"
C_NAVY     = "#1F3864"   # label text on lane headers
C_SEP      = "#9DB8D2"   # dashed column separator
C_TEXT     = "#1A1A2E"   # node label text


class MatplotlibRenderer:
    """
    Renders a LayoutGrid as a Visio-style horizontal swimlane PNG.

    Shape legend:
        start / end  → filled oval
        decision     → yellow diamond
        process      → rounded rectangle, text centred
    """

    def render(self, grid: LayoutGrid) -> bytes | None:
        try:
            return self._render(grid)
        except Exception as exc:
            import traceback
            print(f"[MatplotlibRenderer] Render failed: {exc}")
            traceback.print_exc()
            return None

    # ── Core renderer ──────────────────────────────────────────────────────────

    def _render(self, grid: LayoutGrid) -> bytes | None:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        import matplotlib.patches as mpatches
        from matplotlib.patches import FancyBboxPatch

        spec     = grid.spec
        n_phases = len(spec.phases)
        n_roles  = len(spec.roles)
        col_w    = grid.col_w    # = PHASE_W from layout engine
        node_w   = col_w * 0.82
        chars    = max(10, int(node_w / 0.054))

        fig, ax = plt.subplots(figsize=(grid.fig_w, grid.fig_h), dpi=150)
        ax.set_xlim(0, grid.fig_w)
        ax.set_ylim(0, grid.fig_h)
        ax.axis("off")
        fig.patch.set_facecolor("white")
        fig.subplots_adjust(left=0, right=1, top=1, bottom=0)

        # ── Drawing helpers ────────────────────────────────────────────────────

        def _rect(x, y, w, h, fc=C_PROCESS, ec=C_BORDER, lw=0.8, z=1, alpha=1.0):
            ax.add_patch(mpatches.Rectangle(
                (x, y), w, h, fc=fc, ec=ec, lw=lw, zorder=z,
                alpha=alpha, clip_on=False))

        def _txt(x, y, s, sz=7, bold=False, color="#000",
                 ha="center", va="center", z=4):
            ax.text(x, y, s, ha=ha, va=va, fontsize=sz, color=color, zorder=z,
                    fontweight="bold" if bold else "normal", clip_on=False)

        def _wrap(s: str, w: int) -> list[str]:
            # No line cap — allow full text to wrap however many lines it needs
            lines = textwrap.wrap(s, width=max(6, w), break_long_words=False)
            return lines or [s[:w]]

        def _multi(cx, cy, lines, sz, lh, color="#000", bold=False, z=5):
            n   = len(lines)
            top = cy + (n - 1) * lh / 2
            for i, line in enumerate(lines):
                _txt(cx, top - i * lh, line, sz=sz, color=color, bold=bold, z=z)

        def _trunc(s, n): return s[: n - 1] + "\u2026" if len(s) > n else s

        # ── Title bar ──────────────────────────────────────────────────────────
        ty = grid.fig_h - TITLE_H
        _rect(0, ty, grid.fig_w, TITLE_H, fc=C_TITLE, ec=C_TITLE, lw=0, z=2)
        _txt(grid.fig_w / 2, ty + TITLE_H / 2,
             _trunc(spec.title, 90), sz=9, bold=True, color=C_WHITE, z=5)

        # ── Phase column headers ───────────────────────────────────────────────
        hy      = ty - HDR_H
        hdr_chars = max(8, int(col_w * 0.88 / 0.058))
        _rect(0, hy, LABEL_W, HDR_H, fc=C_HDR_BG, ec=C_HDR_BG, lw=0, z=2)
        for pi, ph_name in enumerate(spec.phases):
            px = LABEL_W + pi * col_w
            _rect(px, hy, col_w, HDR_H, fc=C_HDR_BG, ec=C_WHITE, lw=1.2, z=2)
            ph_lines = _wrap(ph_name, hdr_chars)
            _multi(px + col_w / 2, hy + HDR_H / 2, ph_lines,
                   sz=8, lh=0.14, color=C_WHITE, bold=True, z=5)

        # ── Role lanes ────────────────────────────────────────────────────────
        lbl_chars = max(6, int(LABEL_W * 0.72 / 0.060))
        for ri, role in enumerate(spec.roles):
            ry = grid.lane_y[ri]
            lh = grid.lane_heights[ri]
            lane_fc = C_LANE_A if ri % 2 == 0 else C_LANE_B
            _rect(0, ry, LABEL_W, lh, fc=lane_fc, ec=C_BORDER, lw=1.4, z=2)
            rl = _wrap(role, lbl_chars)
            _multi(LABEL_W / 2, ry + lh / 2, rl,
                   sz=7.5, lh=0.155, color=C_NAVY, bold=True, z=5)
            for pi in range(n_phases):
                cell_fc = C_CELL_A if ri % 2 == 0 else C_CELL_B
                _rect(LABEL_W + pi * col_w, ry, col_w, lh,
                      fc=cell_fc, ec=C_GRID, lw=0.5, z=1)

        # Dashed column separators
        for pi in range(1, n_phases):
            sx = LABEL_W + pi * col_w
            ax.plot([sx, sx], [0, hy], ls="--", color=C_SEP, lw=0.6, zorder=3)

        # ── Draw nodes ─────────────────────────────────────────────────────────
        # node_id → (cx, cy, hw, hh) for edge routing
        bbox: dict[str, tuple[float, float, float, float]] = {}

        # Build lookup: node_id → DiagramNode
        node_map = {n.node_id: n for n in spec.nodes}

        for node in spec.nodes:
            geo = grid.positions.get(node.node_id)
            if not geo:
                continue
            cx, cy, hw, hh = geo.cx, geo.cy, geo.hw, geo.hh

            label = node.title
            lines = _wrap(label, chars)

            if node.node_type in ("start", "end"):
                ew, eh = hw * 2, hh * 2
                ax.add_patch(mpatches.Ellipse(
                    (cx, cy), ew, eh,
                    fc=C_STARTEND, ec=C_BORDER, lw=1.0, zorder=4, clip_on=False))
                # Usable text width inside oval ≈ 80% of ellipse width
                oval_chars = max(8, int(ew * 0.80 / 0.056))
                oval_lines = _wrap(label, oval_chars)
                _multi(cx, cy, oval_lines, sz=7, lh=LINE_H, color=C_NAVY, bold=True, z=6)

            elif node.node_type == "decision":
                dw, dh = hw * 2, hh * 2
                ax.add_patch(plt.Polygon(
                    [[cx, cy + dh / 2], [cx + dw / 2, cy],
                     [cx, cy - dh / 2], [cx - dw / 2, cy]],
                    closed=True, fc=C_DECISION, ec=C_BORDER, lw=1.0,
                    zorder=4, clip_on=False))
                # Usable width inside diamond ≈ 68% of full diamond width
                d_chars = max(8, int(dw * 0.68 / 0.056))
                d_lines = _wrap(label, d_chars)
                _multi(cx, cy, d_lines, sz=6.5, lh=LINE_H, color=C_NAVY, z=6)

            else:  # process — no badge, text centred
                bw, bh = hw * 2, hh * 2
                ax.add_patch(FancyBboxPatch(
                    (cx - bw / 2, cy - bh / 2), bw, bh,
                    boxstyle="round,pad=0.015",
                    fc=C_PROCESS, ec=C_BORDER, lw=0.9, zorder=4, clip_on=False))
                # Text centred in the box — no badge offset
                _multi(cx, cy, lines, sz=7, lh=LINE_H, color=C_TEXT, z=6)

            bbox[node.node_id] = (cx, cy, hw, hh)

        # ── Draw edges (orthogonal routing) ────────────────────────────────────
        AP = dict(arrowstyle="->", color=C_ARROW, lw=0.8,
                  mutation_scale=8, shrinkA=0, shrinkB=0)

        def _seg(*pts, z=3):
            xs = [p[0] for p in pts]
            ys = [p[1] for p in pts]
            ax.plot(xs, ys, color=C_ARROW, lw=0.8,
                    solid_capstyle="round", solid_joinstyle="round", zorder=z)

        def _arrow_to(xy, xytext):
            ax.annotate("", xy=xy, xytext=xytext,
                        arrowprops={**AP, "connectionstyle": "arc3,rad=0.0"},
                        zorder=3, clip_on=False)

        def _lbl_edge(x, y, text):
            ax.text(x, y, text, fontsize=5.5, ha="center", va="bottom",
                    color="#333", zorder=9,
                    bbox=dict(fc="white", ec="none", pad=0.4))

        for edge in spec.edges:
            if edge.from_id not in bbox or edge.to_id not in bbox:
                continue
            if edge.from_id == edge.to_id:
                continue

            from_node = node_map.get(edge.from_id)
            to_node   = node_map.get(edge.to_id)
            if not from_node or not to_node:
                continue

            x1, y1, hw1, hh1 = bbox[edge.from_id]
            x2, y2, hw2, hh2 = bbox[edge.to_id]

            ci_from = from_node.phase_idx
            ci_to   = to_node.phase_idx
            ri_from = from_node.role_idx
            ri_to   = to_node.role_idx

            same_lane = (ri_from == ri_to)
            same_col  = (ci_from == ci_to)

            if same_lane and same_col:
                # ── Same lane AND same column: straight vertical arrow ─────────
                # Nodes are stacked in the same cell — no gutter needed
                going_down = y2 < y1
                if going_down:
                    _arrow_to((x2, y2 + hh2), (x1, y1 - hh1))
                else:
                    _arrow_to((x2, y2 - hh2), (x1, y1 + hh1))
                if edge.condition:
                    _lbl_edge(x1 + hw1 * 0.4, (y1 + y2) / 2, edge.condition)

            elif same_lane and not same_col:
                # ── Same lane, different columns: horizontal stair-step ────────
                forward = ci_to > ci_from
                if forward:
                    ex,  ey  = x1 + hw1, y1
                    enx, eny = x2 - hw2, y2
                    bnd_x = LABEL_W + (ci_from + 1) * col_w
                    if abs(ey - eny) < 0.015:
                        _arrow_to((enx, eny), (ex, ey))
                    else:
                        _seg((ex, ey), (bnd_x, ey), (bnd_x, eny))
                        _arrow_to((enx, eny), (bnd_x, eny))
                    if edge.condition:
                        _lbl_edge(bnd_x + (enx - bnd_x) * 0.5, eny + 0.06, edge.condition)
                else:
                    # Backward loop — arc above the lane
                    ex,  ey  = x1 - hw1, y1
                    enx, eny = x2 + hw2, y2
                    ax.annotate("", xy=(enx, eny), xytext=(ex, ey),
                                arrowprops={**AP, "connectionstyle": "arc3,rad=-0.30"},
                                zorder=3, clip_on=False)
                    if edge.condition:
                        _lbl_edge((ex + enx) * 0.5, max(ey, eny) + 0.12, edge.condition)

            else:
                # ── Cross-lane (different rows) ────────────────────────────────
                going_down = y2 < y1
                if going_down:
                    ex,  ey  = x1, y1 - hh1
                    enx, eny = x2, y2 + hh2
                else:
                    ex,  ey  = x1, y1 + hh1
                    enx, eny = x2, y2 - hh2

                right_gutter = LABEL_W + (ci_from + 1) * col_w - 0.05
                left_gutter  = LABEL_W + ci_from * col_w + 0.05

                if same_col:
                    # Cross-lane, same column: vertical via right gutter
                    if ci_from < n_phases - 1:
                        gx = right_gutter
                        gex, gey   = x1 + hw1, y1
                        genx, geny = x2 + hw2, y2
                    else:
                        gx = left_gutter
                        gex, gey   = x1 - hw1, y1
                        genx, geny = x2 - hw2, y2
                    _seg((gex, gey), (gx, gey), (gx, geny))
                    _arrow_to((genx, geny), (gx, geny))
                    if edge.condition:
                        off = 0.09 if ci_from < n_phases - 1 else -0.09
                        _lbl_edge(gx + off, (gey + geny) * 0.5, edge.condition)
                else:
                    # Cross-lane + different column — 4-point L-shaped path
                    if going_down:
                        channel_y = grid.lane_y[ri_to] + grid.lane_heights[ri_to] - 0.12
                    else:
                        channel_y = grid.lane_y[ri_to] + 0.12
                    route_x = (right_gutter if ci_to >= ci_from else left_gutter)
                    _seg((ex, ey), (route_x, ey), (route_x, channel_y), (enx, channel_y))
                    _arrow_to((enx, eny), (enx, channel_y))
                    if edge.condition:
                        _lbl_edge((route_x + enx) * 0.5, channel_y + 0.06, edge.condition)

        # ── Export ─────────────────────────────────────────────────────────────
        buf = io.BytesIO()
        fig.savefig(buf, format="png", dpi=150,
                    bbox_inches="tight", facecolor="white", pad_inches=0.05)
        plt.close(fig)
        buf.seek(0)
        data = buf.read()
        return data if data[:4] == b"\x89PNG" else None
