"""
Diagram Schema — Pydantic JSON models for swimlane and flowchart diagrams.

These models are the canonical, serializable representation of a diagram. They
bridge the internal dataclass-based DiagramSpec / LayoutGrid into a JSON form
that drives Visio file generation and can be stored, validated, or transmitted
independently of the rendering pipeline.

Pipeline position:
    LayoutGrid / DiagramSpec → diagram_schema → renderer_visio (VSDX + PNG)
"""
from __future__ import annotations

from enum import Enum
from typing import TYPE_CHECKING

from pydantic import BaseModel, Field

if TYPE_CHECKING:
    from .layout_engine import LayoutGrid
    from .procedure_parser import DiagramSpec


# ── Shape type literal ─────────────────────────────────────────────────────────

class NodeType(str, Enum):
    START    = "start"
    PROCESS  = "process"
    DECISION = "decision"
    END      = "end"


# ── Node and edge models ───────────────────────────────────────────────────────

class DiagramNodeSpec(BaseModel):
    """One node in a diagram — carries geometry already resolved from LayoutGrid."""
    node_id:   str
    step_no:   str
    title:     str          # truncated action text (≤220 chars)
    node_type: NodeType
    phase_idx: int          # column index (0-based)
    role_idx:  int          # row index (0-based)
    slot_idx:  int          # vertical stack slot within cell (0-based)
    # Visio-ready geometry (inches, bottom-left origin — Visio native)
    pin_x:  float           # centre x from left edge
    pin_y:  float           # centre y from bottom edge
    width:  float           # full bounding-box width  (= hw * 2)
    height: float           # full bounding-box height (= hh * 2)


class DiagramEdgeSpec(BaseModel):
    """Directed edge between two nodes."""
    from_id:   str
    to_id:     str
    condition: str = ""     # "" | "Yes" | "No"


# ── Swimlane diagram spec ──────────────────────────────────────────────────────

class SwimlaneDiagramSpec(BaseModel):
    """
    Complete specification for a horizontal swimlane diagram
    (roles as rows, phases as columns).

    All dimensions are in inches to match the Visio coordinate system.
    The page origin is bottom-left; Y increases upward.
    """
    title:       str
    part_no:     int = 1
    total_parts: int = 1

    phases:      list[str]          # ordered phase names (columns)
    roles:       list[str]          # ordered role names (rows)
    nodes:       list[DiagramNodeSpec]
    edges:       list[DiagramEdgeSpec]

    # Page / grid geometry (all inches)
    page_width:    float            # total figure width
    page_height:   float            # total figure height
    label_w:       float            # role-label column width
    phase_w:       float            # per-phase column width
    title_h:       float            # title bar height
    hdr_h:         float            # phase-header band height
    lane_heights:  list[float]      # per-role lane height (may vary)
    lane_y:        list[float]      # y of bottom edge of each lane (bottom-up)

    class Config:
        use_enum_values = True

    def to_json(self, **kw) -> str:
        return self.model_dump_json(**kw)

    @classmethod
    def from_json(cls, s: str) -> "SwimlaneDiagramSpec":
        return cls.model_validate_json(s)


# ── Flowchart spec ─────────────────────────────────────────────────────────────

class FlowchartSpec(BaseModel):
    """
    Complete specification for a top-down vertical flowchart.

    Nodes are ordered by (phase_idx, slot_idx) and laid out sequentially
    top-to-bottom. Phase header banners separate phase groups.
    """
    title:       str
    part_no:     int = 1
    total_parts: int = 1

    phases:      list[str]          # ordered phase names
    nodes:       list[DiagramNodeSpec]
    edges:       list[DiagramEdgeSpec]

    # Page geometry (inches)
    page_width:  float = 8.5
    page_height: float = 11.0       # computed from node heights after layout

    class Config:
        use_enum_values = True

    def to_json(self, **kw) -> str:
        return self.model_dump_json(**kw)

    @classmethod
    def from_json(cls, s: str) -> "FlowchartSpec":
        return cls.model_validate_json(s)


# ── DiagramBundle — both specs for one procedure ───────────────────────────────

class DiagramBundle(BaseModel):
    """
    Holds swimlane + flowchart specs for a single procedure diagram part.
    Useful for serialisation / storage alongside the DOCX artefact.
    """
    swimlane:  SwimlaneDiagramSpec | None = None
    flowchart: FlowchartSpec       | None = None

    def to_json(self, **kw) -> str:
        return self.model_dump_json(**kw)


# ── Conversion helpers ─────────────────────────────────────────────────────────

def swimlane_spec_from_grid(grid: "LayoutGrid") -> SwimlaneDiagramSpec:
    """
    Convert a LayoutGrid (computed by LayoutEngine) into a SwimlaneDiagramSpec.

    Coordinate mapping:
        Visio PinX = node.cx   (inches from left, unchanged)
        Visio PinY = node.cy   (inches from bottom — already bottom-up)
        Width      = hw * 2
        Height     = hh * 2

    No LLM. No rounding. Fully deterministic.
    """
    nodes: list[DiagramNodeSpec] = []
    for node in grid.spec.nodes:
        geo = grid.positions.get(node.node_id)
        if not geo:
            continue
        nodes.append(DiagramNodeSpec(
            node_id=node.node_id,
            step_no=node.step_no,
            title=node.title,
            node_type=NodeType(node.node_type),
            phase_idx=node.phase_idx,
            role_idx=node.role_idx,
            slot_idx=node.slot_idx,
            pin_x=geo.cx,
            pin_y=geo.cy,
            width=geo.hw * 2,
            height=geo.hh * 2,
        ))

    edges = [
        DiagramEdgeSpec(from_id=e.from_id, to_id=e.to_id, condition=e.condition)
        for e in grid.spec.edges
    ]

    return SwimlaneDiagramSpec(
        title=grid.spec.title,
        part_no=grid.spec.part_no,
        total_parts=grid.spec.total_parts,
        phases=grid.spec.phases,
        roles=grid.spec.roles,
        nodes=nodes,
        edges=edges,
        page_width=grid.fig_w,
        page_height=grid.fig_h,
        label_w=grid.label_w,
        phase_w=grid.col_w,
        title_h=grid.title_h,
        hdr_h=grid.hdr_h,
        lane_heights=grid.lane_heights,
        lane_y=grid.lane_y,
    )


def flowchart_spec_from_diagram_spec(
    spec: "DiagramSpec",
    page_w: float = 8.5,
) -> FlowchartSpec:
    """
    Build a FlowchartSpec from a DiagramSpec.

    The flowchart lays nodes out top-to-bottom in (phase_idx, slot_idx) order.
    Heights are estimated; the Visio renderer recomputes exact heights during
    layout using the same constants as MatplotlibFlowchartRenderer.
    """
    import textwrap

    # ── Layout constants (match renderer_matplotlib_flowchart.py) ─────────────
    FIG_W    = page_w
    NODE_W   = 5.4
    DEC_W    = 4.2
    LINE_H   = 0.155
    BOX_PAD  = 0.22
    Y_GAP    = 0.30
    PHASE_H  = 0.34
    PHASE_GAP = 0.20

    chars_proc = int(NODE_W / 0.056)
    chars_dec  = int(DEC_W * 0.68 / 0.056)
    chars_oval = int(NODE_W * 0.80 / 0.056)

    def _wrap(text: str, chars: int) -> list[str]:
        lines = []
        for para in (text or "").split("\n"):
            lines.extend(textwrap.wrap(para, chars) or [para])
        return lines or [""]

    def _box_h(lines):  return max(0.45, len(lines) * LINE_H + 2 * BOX_PAD)
    def _oval_h(lines): return max(0.38, len(lines) * LINE_H + BOX_PAD * 1.2)
    def _diam_h(lines): return max(0.70, len(lines) * LINE_H + 2 * BOX_PAD + 0.28)

    ordered = sorted(spec.nodes, key=lambda n: (n.phase_idx, n.slot_idx))

    nodes: list[DiagramNodeSpec] = []
    y_cursor  = 0.55
    prev_phase = -1
    # In flowchart, page height increases downward (matplotlib), but Visio is bottom-up.
    # We record matplotlib_y (top-down) and flip when building Visio shapes.
    # For the spec we store the matplotlib_y as pin_y (will be flipped in renderer).

    total_h = 0.55
    for node in ordered:
        if node.phase_idx != prev_phase:
            if prev_phase >= 0:
                y_cursor += PHASE_GAP
            y_cursor += PHASE_H + PHASE_GAP * 0.5
            prev_phase = node.phase_idx

        nt = node.node_type
        if nt in ("start", "end"):
            lines = _wrap(node.title, chars_oval)
            h = _oval_h(lines)
        elif nt == "decision":
            lines = _wrap(node.title, chars_dec)
            h = _diam_h(lines)
        else:
            lines = _wrap(node.title, chars_proc)
            h = _box_h(lines)

        cy_mpl = y_cursor + h / 2

        nodes.append(DiagramNodeSpec(
            node_id=node.node_id,
            step_no=node.step_no,
            title=node.title,
            node_type=NodeType(node.node_type),
            phase_idx=node.phase_idx,
            role_idx=node.role_idx,
            slot_idx=node.slot_idx,
            pin_x=FIG_W / 2,
            pin_y=cy_mpl,   # matplotlib top-down y; renderer will flip
            width=(NODE_W if nt not in ("decision",) else DEC_W),
            height=h,
        ))
        y_cursor = cy_mpl + h / 2 + Y_GAP
        total_h = y_cursor + 0.4

    edges = [
        DiagramEdgeSpec(from_id=e.from_id, to_id=e.to_id, condition=e.condition)
        for e in spec.edges
    ]

    return FlowchartSpec(
        title=spec.title,
        part_no=spec.part_no,
        total_parts=spec.total_parts,
        phases=spec.phases,
        nodes=nodes,
        edges=edges,
        page_width=page_w,
        page_height=total_h,
    )
