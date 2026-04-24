"""
Diagram Generator — deterministic pipeline orchestrator.

Converts ProcedureDraftOutput into swimlane and flowchart diagrams as both
native Visio (.vsdx) files and PNG images.

Primary pipeline (Visio):
    ProcedureDraftOutput
        → ProcedureParser           (extract DiagramSpec — no LLM)
        → LayoutEngine              (compute positions — no LLM)
        → diagram_schema            (produce SwimlaneDiagramSpec JSON)
        → VisioSwimlaneRenderer     (build .vsdx ZIP from XML)
        → vsdx_to_png()             (LibreOffice subprocess → PNG)

Fallback pipeline (matplotlib):
    Any Visio stage failure → MatplotlibRenderer / MatplotlibFlowchartRenderer

The fallback is silent — callers receive PNG bytes either way.
"""
from __future__ import annotations

from ..models import ProcedureDraftOutput
from .procedure_parser import ProcedureParser, DiagramSpec
from .layout_engine import LayoutEngine, LayoutGrid
from .matplotlib_renderer import MatplotlibRenderer
from .renderer_plantuml import PlantUMLRenderer
from .renderer_matplotlib_flowchart import MatplotlibFlowchartRenderer


class DiagramGenerator:
    """
    Deterministic diagram generator for procedure documents.

    Primary output: native Visio .vsdx + PNG (via LibreOffice).
    Fallback:       matplotlib PNG (always available, no extra deps).

    Public API is backward-compatible with all existing callers in renderer.py.
    """

    def __init__(self) -> None:
        self._parser   = ProcedureParser()
        self._layout   = LayoutEngine()
        self._mpl      = MatplotlibRenderer()
        self._plantuml = PlantUMLRenderer()

    # ── Public API (backward-compatible) ──────────────────────────────────────

    def generate_swimlane(self, draft: ProcedureDraftOutput) -> list[bytes]:
        """
        Generate swimlane PNG(s) for a procedure draft.

        Tries the Visio pipeline (VSDX → LibreOffice PNG) first; falls back to
        matplotlib if Visio or LibreOffice is unavailable.

        Returns a list of PNG bytes — usually one item, multiple when the
        procedure exceeds MAX_PHASES complexity.
        """
        results: list[bytes] = []
        for spec in self._parser.parse(draft):
            grid = self._layout.compute(spec)
            png  = self._try_visio_swimlane(grid) or self._mpl.render(grid)
            if png:
                results.append(png)
                print(
                    f"[DiagramGenerator] Swimlane part {spec.part_no}/{spec.total_parts} "
                    f"— {len(spec.nodes)} nodes, {len(spec.edges)} edges, "
                    f"{len(png):,} bytes."
                )
        return results

    def generate_flowchart_code(self, draft: ProcedureDraftOutput) -> str:
        """
        Generate PlantUML activity diagram code for the procedure flowchart.

        Returns PlantUML string that can be:
          1. Rendered via plantuml.com API → PNG
          2. Embedded as a code block in the DOCX for manual rendering
        """
        specs = self._parser.parse(draft)
        if not specs:
            return ""
        code = self._plantuml.render(specs[0])
        print(f"[DiagramGenerator] Flowchart PlantUML: {len(code)} chars.")
        return code

    def generate_flowchart_png(self, draft: ProcedureDraftOutput) -> list[bytes]:
        """
        Render procedure flowchart(s) as PNG.

        Tries the Visio pipeline first; falls back to matplotlib.
        Returns one PNG per phase group (same split logic as swimlane).
        """
        results: list[bytes] = []
        for spec in self.get_specs(draft):
            png = self._try_visio_flowchart(spec)
            if png is None:
                png = MatplotlibFlowchartRenderer().render(spec)
            if png:
                results.append(png)
                print(
                    f"[DiagramGenerator] Flowchart part {spec.part_no}/{spec.total_parts} "
                    f"— {len(png):,} bytes."
                )
        return results

    def get_specs(self, draft: ProcedureDraftOutput) -> list[DiagramSpec]:
        """Return DiagramSpec(s) for inspection, testing, or alternative renderers."""
        return self._parser.parse(draft)

    # ── New: Visio export (VSDX bytes, no PNG conversion) ─────────────────────

    def generate_swimlane_vsdx(self, draft: ProcedureDraftOutput) -> list[bytes]:
        """
        Generate native .vsdx bytes for each swimlane part.

        Returns raw VSDX bytes (not PNG). The caller is responsible for saving
        or distributing the .vsdx file. Returns empty list if the Visio
        renderer fails.
        """
        from .diagram_schema import swimlane_spec_from_grid
        from .renderer_visio import VisioSwimlaneRenderer
        renderer = VisioSwimlaneRenderer()
        results: list[bytes] = []
        for spec in self._parser.parse(draft):
            grid        = self._layout.compute(spec)
            schema_spec = swimlane_spec_from_grid(grid)
            vsdx        = renderer.render(schema_spec)
            if vsdx:
                results.append(vsdx)
                print(
                    f"[DiagramGenerator] VSDX swimlane part {spec.part_no}/{spec.total_parts} "
                    f"— {len(vsdx):,} bytes."
                )
        return results

    def generate_flowchart_vsdx(self, draft: ProcedureDraftOutput) -> list[bytes]:
        """
        Generate native .vsdx bytes for each flowchart part.

        Returns raw VSDX bytes. Returns empty list on failure.
        """
        from .renderer_visio import VisioFlowchartRenderer
        renderer = VisioFlowchartRenderer()
        results: list[bytes] = []
        for spec in self.get_specs(draft):
            vsdx = renderer.render(spec)
            if vsdx:
                results.append(vsdx)
                print(
                    f"[DiagramGenerator] VSDX flowchart part {spec.part_no}/{spec.total_parts} "
                    f"— {len(vsdx):,} bytes."
                )
        return results

    def generate_diagram_json(self, draft: ProcedureDraftOutput) -> list[str]:
        """
        Return the swimlane JSON spec(s) for each diagram part.

        Useful for debugging, storage alongside DOCX artefacts, or driving
        alternative renderers. Each string is a valid JSON representation of a
        SwimlaneDiagramSpec Pydantic model.
        """
        from .diagram_schema import swimlane_spec_from_grid
        results: list[str] = []
        for spec in self._parser.parse(draft):
            grid        = self._layout.compute(spec)
            schema_spec = swimlane_spec_from_grid(grid)
            results.append(schema_spec.to_json(indent=2))
        return results

    # ── Private: Visio-first, matplotlib fallback ──────────────────────────────

    def _try_visio_swimlane(self, grid: LayoutGrid) -> bytes | None:
        """
        Attempt to render a swimlane via Visio pipeline.

        Steps:
          1. Convert LayoutGrid → SwimlaneDiagramSpec (JSON schema layer)
          2. Build .vsdx via VisioSwimlaneRenderer
          3. Convert .vsdx → PNG via LibreOffice subprocess

        Returns PNG bytes on success, None on any failure (triggers matplotlib
        fallback in the caller).
        """
        try:
            from .diagram_schema import swimlane_spec_from_grid
            from .renderer_visio import VisioSwimlaneRenderer, vsdx_to_png

            schema_spec = swimlane_spec_from_grid(grid)
            vsdx_bytes  = VisioSwimlaneRenderer().render(schema_spec)
            if not vsdx_bytes:
                return None

            png = vsdx_to_png(vsdx_bytes)
            if png:
                print("[DiagramGenerator] Visio swimlane pipeline succeeded.")
            return png
        except Exception as exc:
            print(f"[DiagramGenerator] Visio swimlane failed ({exc}); using matplotlib fallback.")
            return None

    def _try_visio_flowchart(self, spec: DiagramSpec) -> bytes | None:
        """
        Attempt to render a flowchart via Visio pipeline.

        Returns PNG bytes on success, None on any failure (triggers matplotlib
        fallback in the caller).
        """
        try:
            from .renderer_visio import VisioFlowchartRenderer, vsdx_to_png

            vsdx_bytes = VisioFlowchartRenderer().render(spec)
            if not vsdx_bytes:
                return None

            png = vsdx_to_png(vsdx_bytes)
            if png:
                print("[DiagramGenerator] Visio flowchart pipeline succeeded.")
            return png
        except Exception as exc:
            print(f"[DiagramGenerator] Visio flowchart failed ({exc}); using matplotlib fallback.")
            return None
