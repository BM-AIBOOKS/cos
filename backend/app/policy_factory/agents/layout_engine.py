"""
Layout Engine — computes deterministic pixel positions for all diagram nodes.

No LLM. Pure grid arithmetic from the DiagramSpec.

Pipeline position:
    DiagramSpec → LayoutEngine → LayoutGrid
"""
from __future__ import annotations

from dataclasses import dataclass, field
from collections import defaultdict

from .procedure_parser import DiagramSpec, DiagramNode


# ── Grid constants (all in figure-inches, rendered @150 DPI) ──────────────────
# The figure width expands with the number of phases (same as the original
# Visio-style renderer). Word inserts it at width=Inches(6.5) which scales
# the image appropriately — wider native size = sharper text at any column count.

INSERTION_W = 6.50   # Word insertion width (used only for min-width guard)
LABEL_W     = 1.80   # role-label column width  (wider = more readable role names)
PHASE_W     = 2.60   # per-phase column width
TITLE_H     = 0.44   # title bar height
HDR_H       = 0.38   # phase header row height
LINE_H      = 0.155  # text line height (slightly looser for readability)
BOX_PAD     = 0.28   # vertical padding inside node box
CELL_GAP    = 0.22   # gap between vertically stacked nodes in the same cell
LANE_PAD_V  = 0.30   # padding above and below the node stack within a lane


# ── Data model ─────────────────────────────────────────────────────────────────

@dataclass
class NodeGeometry:
    node_id:   str
    cx:        float     # centre x (figure inches)
    cy:        float     # centre y (figure inches)
    hw:        float     # half-width of bounding box
    hh:        float     # half-height of bounding box
    phase_idx: int
    role_idx:  int


@dataclass
class LayoutGrid:
    """Fully computed, deterministic layout for one DiagramSpec."""
    spec:        DiagramSpec
    # Derived constants
    col_w:       float             # phase column width
    row_h:       float             # uniform row height (per-lane max occupancy)
    lane_heights: list[float]      # per-role lane height (may vary)
    lane_y:      list[float]       # y-offset of bottom of each lane (bottom-up)
    positions:   dict[str, NodeGeometry]
    fig_w:       float
    fig_h:       float
    # Pass-through constants
    label_w:     float = LABEL_W
    title_h:     float = TITLE_H
    hdr_h:       float = HDR_H


class LayoutEngine:
    """
    Computes a LayoutGrid from a DiagramSpec.
    Identical inputs always produce identical outputs (fully deterministic).
    """

    def compute(self, spec: DiagramSpec) -> LayoutGrid:
        n_phases = len(spec.phases)
        n_roles  = len(spec.roles)

        # ── Column width — expands with phase count (native DPI, scaled by Word) ──
        col_w  = PHASE_W
        node_w = col_w * 0.82
        # Characters that fit across node_w at ~7pt font (~0.056" per char)
        chars_per_line = max(10, int(node_w / 0.056))

        import textwrap as _tw

        # ── Cell occupancy ─────────────────────────────────────────────────────
        cell_nodes: dict[tuple[int, int], list[DiagramNode]] = defaultdict(list)
        for node in spec.nodes:
            cell_nodes[(node.phase_idx, node.role_idx)].append(node)

        for k in cell_nodes:
            cell_nodes[k].sort(key=lambda n: n.slot_idx)

        # ── Node sizing — derived from actual wrapped text (no line cap) ────────

        def _line_count(node: DiagramNode) -> int:
            lines = _tw.wrap(node.title, width=max(6, chars_per_line),
                             break_long_words=False)
            return max(1, len(lines))

        def _oval_line_count(node: DiagramNode) -> int:
            """Line count when text is wrapped inside the oval's usable width."""
            ew = node_w * 0.48 * 2   # full oval width
            oval_chars = max(8, int(ew * 0.80 / 0.056))
            lines = _tw.wrap(node.title, width=oval_chars, break_long_words=False)
            return max(1, len(lines))

        def _box_h(node: DiagramNode) -> float:
            """Full rendered height of the node shape (inches)."""
            if node.node_type in ("start", "end"):
                n = _oval_line_count(node)
                raw = max(n * LINE_H + BOX_PAD * 0.7, 0.42)
                return raw / 0.55        # reverse the 0.55 factor used in _hw_hh
            n_lines = _line_count(node)
            if node.node_type == "decision":
                d_chars = max(8, int(node_w * 0.46 * 2 * 0.68 / 0.056))
                d_lines = _tw.wrap(node.title, width=d_chars, break_long_words=False)
                n_d = max(1, len(d_lines))
                raw = max(n_d * LINE_H + BOX_PAD, 0.55)
                return raw / 0.58        # reverse the 0.58 factor used in _hw_hh
            return max(n_lines * LINE_H + BOX_PAD, 0.50)

        def _hw_hh(node: DiagramNode) -> tuple[float, float]:
            """Half-width and half-height of the bounding box for edge routing."""
            bh = _box_h(node)
            if node.node_type in ("start", "end"):
                return node_w * 0.48, bh * 0.55
            if node.node_type == "decision":
                return node_w * 0.46, max(bh * 0.58, 0.34)
            return node_w / 2, bh / 2

        def _visual_h(node: DiagramNode) -> float:
            """Actual rendered pixel height = hh * 2."""
            _, hh = _hw_hh(node)
            return hh * 2

        # ── Per-role lane height — sized to fit the tallest cell stack ─────────
        def _cell_stack_h(pi: int, ri: int) -> float:
            nodes = cell_nodes.get((pi, ri), [])
            if not nodes:
                return 0.0
            total = sum(_visual_h(n) for n in nodes)
            total += CELL_GAP * max(0, len(nodes) - 1)
            return total

        def _lane_h(ri: int) -> float:
            max_stack = max(
                (_cell_stack_h(pi, ri) for pi in range(n_phases)),
                default=0.0,
            )
            return max(0.90, max_stack + 2 * LANE_PAD_V)

        lane_heights = [_lane_h(ri) for ri in range(n_roles)]
        total_lane_h = sum(lane_heights)

        # ── Lane y-offsets (bottom-up: role 0 is topmost visually) ────────────
        lane_y: list[float] = [0.0] * n_roles
        y_cur = 0.0
        for ri in range(n_roles - 1, -1, -1):
            lane_y[ri] = y_cur
            y_cur += lane_heights[ri]

        # ── Figure dimensions ──────────────────────────────────────────────────
        fig_w = max(INSERTION_W, LABEL_W + n_phases * PHASE_W)
        fig_h = TITLE_H + HDR_H + total_lane_h

        # ── Node pixel positions — stacked by actual heights ───────────────────
        positions: dict[str, NodeGeometry] = {}
        for (pi, ri), nodes in cell_nodes.items():
            cx_cell = LABEL_W + pi * col_w + col_w / 2
            ry      = lane_y[ri]
            lh      = lane_heights[ri]

            # Stack top-to-bottom (highest y first in matplotlib)
            stack_h = sum(_visual_h(n) for n in nodes)
            stack_h += CELL_GAP * max(0, len(nodes) - 1)
            # Centre the stack vertically in the lane
            y_top = ry + lh / 2 + stack_h / 2

            y_cursor = y_top
            for node in nodes:
                vh = _visual_h(node)
                cy = y_cursor - vh / 2
                hw, hh = _hw_hh(node)
                positions[node.node_id] = NodeGeometry(
                    node_id=node.node_id,
                    cx=cx_cell,
                    cy=cy,
                    hw=hw,
                    hh=hh,
                    phase_idx=pi,
                    role_idx=ri,
                )
                y_cursor = cy - vh / 2 - CELL_GAP

        row_h = max(lane_heights) if lane_heights else 0.90

        return LayoutGrid(
            spec=spec,
            col_w=col_w,
            row_h=row_h,
            lane_heights=lane_heights,
            lane_y=lane_y,
            positions=positions,
            fig_w=fig_w,
            fig_h=fig_h,
        )
