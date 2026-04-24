"""
Visio Renderer — generates native .vsdx files for swimlane and flowchart diagrams,
then exports them to PNG via LibreOffice headless (falls back to matplotlib).

Pipeline:
    SwimlaneDiagramSpec / FlowchartSpec
        → VisioPageBuilder   (constructs Visio XML shapes)
        → _pack_vsdx()       (assembles .vsdx ZIP from XML strings)
        → vsdx_to_png()      (LibreOffice subprocess → PNG bytes)

No LLM. Fully deterministic. The .vsdx ZIP is constructed directly from Python's
stdlib zipfile module, bypassing the vsdx library's limited "create from scratch"
API while remaining fully compatible with it for read operations.

LibreOffice installation (Mac M2):
    brew install --cask libreoffice

LibreOffice installation (Ubuntu/Debian):
    apt-get install libreoffice

The renderer degrades gracefully if LibreOffice is absent — callers should fall
back to the matplotlib renderer in that case (handled by DiagramGenerator).
"""
from __future__ import annotations

import io
import os
import shutil
import subprocess
import tempfile
import textwrap
import threading
import zipfile
from typing import Optional

from .diagram_schema import SwimlaneDiagramSpec, FlowchartSpec, DiagramNodeSpec

# ── LibreOffice subprocess lock (prevents concurrent headless instances) ───────
_LO_LOCK = threading.Lock()

# ── Visio colour palette (matches matplotlib_renderer.py) ─────────────────────
_C_TITLE    = "#1F3864"
_C_HDR_BG   = "#4472C4"
_C_HDR_FG   = "#FFFFFF"
_C_LANE_A   = "#BDD7EE"
_C_LANE_B   = "#DEEAF1"
_C_CELL_A   = "#EBF3FB"
_C_CELL_B   = "#F7FBFF"
_C_PROCESS  = "#DEEAF1"
_C_DECISION = "#FFF2CC"
_C_STARTEND = "#C5D9EE"
_C_BORDER   = "#2E75B6"
_C_ARROW    = "#404040"
_C_WHITE    = "#FFFFFF"
_C_NAVY     = "#1F3864"
_C_TEXT     = "#1A1A2E"
_C_SEP      = "#9DB8D2"

# ── Visio font size conversion: pt → inches ────────────────────────────────────
def _pt(pt: float) -> float:
    return round(pt / 72.0, 4)


# ══════════════════════════════════════════════════════════════════════════════
# VSDX Static XML Templates
# ══════════════════════════════════════════════════════════════════════════════

_CONTENT_TYPES_XML = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
  <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
  <Default Extension="xml"  ContentType="application/xml"/>
  <Override PartName="/visio/document.xml"
    ContentType="application/vnd.ms-visio.drawing.main+xml"/>
  <Override PartName="/visio/pages/page1.xml"
    ContentType="application/vnd.ms-visio.page+xml"/>
</Types>"""

_ROOT_RELS_XML = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1"
    Type="http://schemas.microsoft.com/visio/2010/relationships/document"
    Target="visio/document.xml"/>
</Relationships>"""

_DOC_RELS_XML = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1"
    Type="http://schemas.microsoft.com/visio/2010/relationships/page"
    Target="pages/page1.xml"/>
</Relationships>"""

_PAGE_RELS_XML = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"/>"""


def _document_xml(title: str, page_w: float, page_h: float) -> str:
    t = title.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    return f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<VisioDocument xmlns="http://schemas.microsoft.com/office/visio/2012/main"
               xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"
               xml:space="preserve">
  <DocumentProperties>
    <Title>{t}</Title>
    <Creator>PwC Controls Intelligence Hub</Creator>
  </DocumentProperties>
  <DocumentSheet>
    <PageProps>
      <PageWidth>{page_w}</PageWidth>
      <PageHeight>{page_h}</PageHeight>
      <PageScale>1</PageScale>
      <DrawingScale>1</DrawingScale>
    </PageProps>
  </DocumentSheet>
  <StyleSheets/>
  <Masters/>
  <Pages>
    <Page ID="1" NameU="Page-1" IsCustomName="0" IsCustomNameU="0">
      <PageSheet>
        <PageProps>
          <PageWidth>{page_w}</PageWidth>
          <PageHeight>{page_h}</PageHeight>
          <PageScale>1</PageScale>
          <DrawingScale>1</DrawingScale>
        </PageProps>
      </PageSheet>
      <Rel r:id="rId1"/>
    </Page>
  </Pages>
</VisioDocument>"""


# ══════════════════════════════════════════════════════════════════════════════
# VisioPageBuilder — constructs Visio page XML strings
# ══════════════════════════════════════════════════════════════════════════════

class VisioPageBuilder:
    """
    Builds the shapes and connects XML for a Visio page (page1.xml).

    All coordinates are in inches, bottom-left origin (Visio native):
        PinX = centre x from left edge
        PinY = centre y from bottom edge
        Width, Height = full bounding box

    Shape IDs start at 1 and auto-increment.
    """

    def __init__(self) -> None:
        self._shapes:   list[str]            = []
        self._connects: list[str]            = []
        self._id:       int                  = 1
        self._shape_id: dict[str, int]       = {}   # node_id → Visio shape ID

    # ── ID management ─────────────────────────────────────────────────────────

    def _next_id(self) -> int:
        i = self._id
        self._id += 1
        return i

    # ── XML escaping ──────────────────────────────────────────────────────────

    @staticmethod
    def _esc(s: str) -> str:
        return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")

    # ── Text / char / para XML fragments ──────────────────────────────────────

    def _text_block(
        self,
        label: str,
        font_pt: float = 7,
        bold: bool = False,
        color: str = _C_TEXT,
        h_align: int = 1,      # 0=left 1=center 2=right
        v_align: int = 1,      # 0=top  1=middle 2=bottom
    ) -> str:
        style_val = 1 if bold else 0
        return (
            f"<Text>{self._esc(label)}</Text>"
            f"<Char IX='0'><Size>{_pt(font_pt)}</Size>"
            f"<Color>{color}</Color><Style>{style_val}</Style></Char>"
            f"<Para IX='0'><HorzAlign>{h_align}</HorzAlign></Para>"
            f"<TextBlock><VerticalAlign>{v_align}</VerticalAlign>"
            f"<TextBkgnd>#FFFFFF00</TextBkgnd></TextBlock>"
        )

    # ── Shape builders ────────────────────────────────────────────────────────

    def _shape_header(
        self,
        sid: int,
        cx: float, cy: float,
        w: float,  h: float,
        fill: str, border: str,
        lw: float = 0.01,
        border_pattern: int = 1,
    ) -> str:
        return (
            f"<Shape ID='{sid}' Type='Shape' LineStyle='0' FillStyle='0' TextStyle='0'>"
            f"<XForm>"
            f"<PinX>{cx:.4f}</PinX><PinY>{cy:.4f}</PinY>"
            f"<Width>{w:.4f}</Width><Height>{h:.4f}</Height>"
            f"<LocPinX F='Width*0.5'>0</LocPinX><LocPinY F='Height*0.5'>0</LocPinY>"
            f"<Angle>0</Angle><FlipX>0</FlipX><FlipY>0</FlipY>"
            f"</XForm>"
            f"<Fill><FillForegnd>{fill}</FillForegnd><FillPattern>1</FillPattern></Fill>"
            f"<Line><LineWeight>{lw}</LineWeight><LineColor>{border}</LineColor>"
            f"<LinePattern>{border_pattern}</LinePattern></Line>"
        )

    def add_rect(
        self,
        cx: float, cy: float,
        w: float,  h: float,
        fill: str  = _C_PROCESS,
        border: str = _C_BORDER,
        label: str  = "",
        font_pt: float = 7,
        bold: bool = False,
        color: str  = _C_TEXT,
        rounding: float = 0.0,
        lw: float = 0.01,
        h_align: int = 1,
    ) -> int:
        """Add a rectangle or rounded-rectangle. Returns shape ID."""
        sid = self._next_id()
        rnd = f"<Rounding>{rounding:.3f}</Rounding>" if rounding > 0 else ""
        geom = (
            "<Geom IX='0'>"
            "<MoveTo IX='1'><X F='Width*0'>0</X><Y F='Height*0'>0</Y></MoveTo>"
            "<LineTo IX='2'><X F='Width*1'>0</X><Y F='Height*0'>0</Y></LineTo>"
            "<LineTo IX='3'><X F='Width*1'>0</X><Y F='Height*1'>0</Y></LineTo>"
            "<LineTo IX='4'><X F='Width*0'>0</X><Y F='Height*1'>0</Y></LineTo>"
            "<LineTo IX='5'><X F='Width*0'>0</X><Y F='Height*0'>0</Y></LineTo>"
            "</Geom>"
        )
        txt = self._text_block(label, font_pt, bold, color, h_align=h_align) if label else ""
        xml = (
            self._shape_header(sid, cx, cy, w, h, fill, border, lw=lw)
            + (f"<Line><LineWeight>{lw}</LineWeight><LineColor>{border}</LineColor>"
               f"<LinePattern>1</LinePattern>{rnd}</Line>"
               if rounding > 0 else "")
            + geom
            + txt
            + "</Shape>"
        )
        # Re-build cleanly (header already has Line element; avoid duplication for rounding)
        xml = (
            f"<Shape ID='{sid}' Type='Shape' LineStyle='0' FillStyle='0' TextStyle='0'>"
            f"<XForm>"
            f"<PinX>{cx:.4f}</PinX><PinY>{cy:.4f}</PinY>"
            f"<Width>{w:.4f}</Width><Height>{h:.4f}</Height>"
            f"<LocPinX F='Width*0.5'>0</LocPinX><LocPinY F='Height*0.5'>0</LocPinY>"
            f"<Angle>0</Angle><FlipX>0</FlipX><FlipY>0</FlipY>"
            f"</XForm>"
            f"<Fill><FillForegnd>{fill}</FillForegnd><FillPattern>1</FillPattern></Fill>"
            f"<Line><LineWeight>{lw}</LineWeight><LineColor>{border}</LineColor>"
            f"<LinePattern>1</LinePattern>{rnd}</Line>"
            + geom
            + txt
            + "</Shape>"
        )
        self._shapes.append(xml)
        return sid

    def add_ellipse(
        self,
        cx: float, cy: float,
        w: float,  h: float,
        fill: str  = _C_STARTEND,
        border: str = _C_BORDER,
        label: str  = "",
        font_pt: float = 7,
        bold: bool = True,
        color: str  = _C_NAVY,
    ) -> int:
        """Add an oval/ellipse shape. Returns shape ID."""
        sid = self._next_id()
        geom = (
            "<Geom IX='0'>"
            "<Ellipse IX='1'>"
            "<X F='Width*0.5'>0</X><Y F='Height*0.5'>0</Y>"
            "<A F='Width*0.5'>0</A><B F='Height*0'>0</B>"
            "<C F='Width*0'>0</C><D F='Height*0.5'>0</D>"
            "</Ellipse>"
            "</Geom>"
        )
        txt = self._text_block(label, font_pt, bold, color) if label else ""
        xml = (
            f"<Shape ID='{sid}' Type='Shape' LineStyle='0' FillStyle='0' TextStyle='0'>"
            f"<XForm>"
            f"<PinX>{cx:.4f}</PinX><PinY>{cy:.4f}</PinY>"
            f"<Width>{w:.4f}</Width><Height>{h:.4f}</Height>"
            f"<LocPinX F='Width*0.5'>0</LocPinX><LocPinY F='Height*0.5'>0</LocPinY>"
            f"<Angle>0</Angle><FlipX>0</FlipX><FlipY>0</FlipY>"
            f"</XForm>"
            f"<Fill><FillForegnd>{fill}</FillForegnd><FillPattern>1</FillPattern></Fill>"
            f"<Line><LineWeight>0.01</LineWeight><LineColor>{border}</LineColor>"
            f"<LinePattern>1</LinePattern></Line>"
            + geom + txt
            + "</Shape>"
        )
        self._shapes.append(xml)
        return sid

    def add_diamond(
        self,
        cx: float, cy: float,
        w: float,  h: float,
        fill: str  = _C_DECISION,
        border: str = _C_BORDER,
        label: str  = "",
        font_pt: float = 6.5,
        color: str  = _C_NAVY,
    ) -> int:
        """Add a diamond (decision) shape. Returns shape ID."""
        sid = self._next_id()
        geom = (
            "<Geom IX='0'>"
            "<MoveTo IX='1'><X F='Width*0.5'>0</X><Y F='Height*0'>0</Y></MoveTo>"
            "<LineTo IX='2'><X F='Width*1'>0</X><Y F='Height*0.5'>0</Y></LineTo>"
            "<LineTo IX='3'><X F='Width*0.5'>0</X><Y F='Height*1'>0</Y></LineTo>"
            "<LineTo IX='4'><X F='Width*0'>0</X><Y F='Height*0.5'>0</Y></LineTo>"
            "<LineTo IX='5'><X F='Width*0.5'>0</X><Y F='Height*0'>0</Y></LineTo>"
            "</Geom>"
        )
        txt = self._text_block(label, font_pt, False, color) if label else ""
        xml = (
            f"<Shape ID='{sid}' Type='Shape' LineStyle='0' FillStyle='0' TextStyle='0'>"
            f"<XForm>"
            f"<PinX>{cx:.4f}</PinX><PinY>{cy:.4f}</PinY>"
            f"<Width>{w:.4f}</Width><Height>{h:.4f}</Height>"
            f"<LocPinX F='Width*0.5'>0</LocPinX><LocPinY F='Height*0.5'>0</LocPinY>"
            f"<Angle>0</Angle><FlipX>0</FlipX><FlipY>0</FlipY>"
            f"</XForm>"
            f"<Fill><FillForegnd>{fill}</FillForegnd><FillPattern>1</FillPattern></Fill>"
            f"<Line><LineWeight>0.01</LineWeight><LineColor>{border}</LineColor>"
            f"<LinePattern>1</LinePattern></Line>"
            + geom + txt
            + "</Shape>"
        )
        self._shapes.append(xml)
        return sid

    def add_line(
        self,
        bx: float, by: float,
        ex: float, ey: float,
        waypoints: Optional[list[tuple[float, float]]] = None,
        color: str = _C_ARROW,
        label: str = "",
        lw: float = 0.01,
    ) -> int:
        """
        Add a polyline connector (1D shape) with optional waypoints.
        The line includes an arrowhead at the end point.

        waypoints — list of (x, y) intermediate points inserted between begin and end.
        """
        sid = self._next_id()

        # Build Geom with all points (begin → waypoints → end)
        all_pts = [(bx, by)] + (waypoints or []) + [(ex, ey)]
        moves = [f"<MoveTo IX='1'><X>{all_pts[0][0]:.4f}</X><Y>{all_pts[0][1]:.4f}</Y></MoveTo>"]
        for i, (px, py) in enumerate(all_pts[1:], start=2):
            moves.append(f"<LineTo IX='{i}'><X>{px:.4f}</X><Y>{py:.4f}</Y></LineTo>")
        geom_xml = "<Geom IX='0'>" + "".join(moves) + "</Geom>"

        label_xml = ""
        if label:
            label_xml = self._text_block(label, 5.5, False, "#444444")

        xml = (
            f"<Shape ID='{sid}' Type='Edge'>"
            f"<XForm1D>"
            f"<BeginX>{bx:.4f}</BeginX><BeginY>{by:.4f}</BeginY>"
            f"<EndX>{ex:.4f}</EndX><EndY>{ey:.4f}</EndY>"
            f"</XForm1D>"
            f"<Line><LineWeight>{lw}</LineWeight><LineColor>{color}</LineColor>"
            f"<LinePattern>1</LinePattern>"
            f"<EndArrow>13</EndArrow><EndArrowSize>2</EndArrowSize></Line>"
            + geom_xml + label_xml
            + "</Shape>"
        )
        self._shapes.append(xml)
        return sid

    # ── Page assembly ──────────────────────────────────────────────────────────

    def build_page_xml(self, page_w: float, page_h: float) -> str:
        shapes_block   = "\n".join(self._shapes)
        connects_block = "\n".join(self._connects)
        return (
            "<?xml version='1.0' encoding='UTF-8' standalone='yes'?>\n"
            "<PageContents "
            "xmlns='http://schemas.microsoft.com/office/visio/2012/main' "
            "xmlns:r='http://schemas.openxmlformats.org/officeDocument/2006/relationships' "
            "xml:space='preserve'>\n"
            f"<Shapes>\n{shapes_block}\n</Shapes>\n"
            f"<Connects>\n{connects_block}\n</Connects>\n"
            "</PageContents>"
        )


# ══════════════════════════════════════════════════════════════════════════════
# VSDX ZIP assembly
# ══════════════════════════════════════════════════════════════════════════════

def _pack_vsdx(title: str, page_w: float, page_h: float, page_xml: str) -> bytes:
    """Assemble a valid .vsdx ZIP from XML strings. No external dependencies."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml",            _CONTENT_TYPES_XML.strip())
        zf.writestr("_rels/.rels",                    _ROOT_RELS_XML.strip())
        zf.writestr("visio/document.xml",             _document_xml(title, page_w, page_h))
        zf.writestr("visio/_rels/document.xml.rels",  _DOC_RELS_XML.strip())
        zf.writestr("visio/pages/page1.xml",          page_xml)
        zf.writestr("visio/pages/_rels/page1.xml.rels", _PAGE_RELS_XML.strip())
    buf.seek(0)
    return buf.read()


def _validate_vsdx(data: bytes) -> bool:
    """Quick structural validation of a VSDX ZIP."""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            required = {
                "[Content_Types].xml", "_rels/.rels",
                "visio/document.xml", "visio/pages/page1.xml",
            }
            return required.issubset(set(zf.namelist()))
    except Exception:
        return False


# ══════════════════════════════════════════════════════════════════════════════
# PNG export via LibreOffice
# ══════════════════════════════════════════════════════════════════════════════

_SOFFICE_CANDIDATES = [
    "soffice",
    "libreoffice",
    "/Applications/LibreOffice.app/Contents/MacOS/soffice",
    "/usr/bin/libreoffice",
    "/usr/bin/soffice",
]


def vsdx_to_png(vsdx_bytes: bytes) -> bytes | None:
    """
    Convert .vsdx bytes → PNG bytes using LibreOffice headless.

    Returns PNG bytes on success; None if LibreOffice is unavailable or
    conversion fails — the caller should fall back to matplotlib.

    A threading lock prevents concurrent LibreOffice instances from corrupting
    each other's temp directories.
    """
    soffice = next((s for s in _SOFFICE_CANDIDATES if shutil.which(s)), None)
    if not soffice:
        # Try hard-coded Mac path even if not in PATH
        mac_path = "/Applications/LibreOffice.app/Contents/MacOS/soffice"
        if os.path.isfile(mac_path):
            soffice = mac_path
    if not soffice:
        return None

    with _LO_LOCK:
        with tempfile.TemporaryDirectory(prefix="vciso_vsdx_") as tmpdir:
            vsdx_path = os.path.join(tmpdir, "diagram.vsdx")
            png_path  = os.path.join(tmpdir, "diagram.png")

            with open(vsdx_path, "wb") as f:
                f.write(vsdx_bytes)

            try:
                result = subprocess.run(
                    [soffice, "--headless", "--convert-to", "png",
                     "--outdir", tmpdir, vsdx_path],
                    capture_output=True,
                    timeout=90,
                    check=False,
                )
            except FileNotFoundError:
                print(f"[vsdx_to_png] soffice not found at {soffice!r}.")
                return None
            except subprocess.TimeoutExpired:
                print("[vsdx_to_png] LibreOffice timed out (90 s).")
                return None
            except Exception as exc:
                print(f"[vsdx_to_png] Subprocess error: {exc}")
                return None

            if result.returncode != 0:
                stderr = (result.stderr or b"").decode(errors="replace")[:300]
                print(f"[vsdx_to_png] soffice exit {result.returncode}: {stderr}")
                return None

            if not os.path.exists(png_path):
                # LibreOffice may emit <basename>.png or <basename>.PNG
                found = [
                    f for f in os.listdir(tmpdir)
                    if f.lower().endswith(".png") and f != "diagram.vsdx"
                ]
                png_path = os.path.join(tmpdir, found[0]) if found else ""

            if png_path and os.path.exists(png_path):
                with open(png_path, "rb") as f:
                    data = f.read()
                if data[:4] == b"\x89PNG":
                    print(f"[vsdx_to_png] LibreOffice OK — {len(data):,} bytes.")
                    return data
                print("[vsdx_to_png] Output is not a valid PNG.")

    return None


# ══════════════════════════════════════════════════════════════════════════════
# VisioSwimlaneRenderer
# ══════════════════════════════════════════════════════════════════════════════

class VisioSwimlaneRenderer:
    """
    Renders a SwimlaneDiagramSpec into a .vsdx ZIP bytes object.

    Shape legend (matches matplotlib_renderer.py palette):
        start / end  → filled ellipse   (#C5D9EE, navy text)
        decision     → yellow diamond   (#FFF2CC, navy text)
        process      → rounded rect     (#DEEAF1, dark text)
        background   → lane bands, phase headers, title bar
    """

    def render(self, spec: SwimlaneDiagramSpec) -> bytes | None:
        try:
            vsdx = self._build_vsdx(spec)
        except Exception as exc:
            import traceback
            print(f"[VisioSwimlaneRenderer] Build failed: {exc}")
            traceback.print_exc()
            return None
        if not _validate_vsdx(vsdx):
            print("[VisioSwimlaneRenderer] VSDX validation failed — discarding.")
            return None
        print(f"[VisioSwimlaneRenderer] VSDX built — {len(vsdx):,} bytes.")
        return vsdx

    # ── Build ──────────────────────────────────────────────────────────────────

    def _build_vsdx(self, spec: SwimlaneDiagramSpec) -> bytes:
        b = VisioPageBuilder()
        node_shape_ids = self._draw_background(b, spec)
        node_shape_ids.update(self._draw_nodes(b, spec))
        self._draw_edges(b, spec, node_shape_ids)
        page_xml = b.build_page_xml(spec.page_width, spec.page_height)
        return _pack_vsdx(spec.title, spec.page_width, spec.page_height, page_xml)

    # ── Background layer ───────────────────────────────────────────────────────

    def _draw_background(
        self, b: VisioPageBuilder, spec: SwimlaneDiagramSpec
    ) -> dict[str, int]:
        pw = spec.page_width
        ph = spec.page_height
        lw = spec.label_w
        cw = spec.phase_w
        th = spec.title_h
        hh = spec.hdr_h
        n_phases = len(spec.phases)

        # ── Title bar (top of page) ────────────────────────────────────────────
        title_cy = ph - th / 2
        b.add_rect(
            cx=pw / 2, cy=title_cy,
            w=pw, h=th,
            fill=_C_TITLE, border=_C_TITLE, lw=0,
            label=spec.title[:90], font_pt=9, bold=True, color=_C_WHITE,
        )

        # ── Phase headers ──────────────────────────────────────────────────────
        hdr_cy = ph - th - hh / 2
        # Empty label column header
        b.add_rect(
            cx=lw / 2, cy=hdr_cy,
            w=lw, h=hh,
            fill=_C_HDR_BG, border=_C_HDR_BG, lw=0,
        )
        for pi, phase_name in enumerate(spec.phases):
            px = lw + pi * cw
            b.add_rect(
                cx=px + cw / 2, cy=hdr_cy,
                w=cw, h=hh,
                fill=_C_HDR_BG, border=_C_WHITE, lw=0.014,
                label=phase_name, font_pt=8, bold=True, color=_C_WHITE,
            )

        # ── Role lane labels + cell grid ───────────────────────────────────────
        for ri, role in enumerate(spec.roles):
            ry = spec.lane_y[ri]
            lh = spec.lane_heights[ri]
            lane_fill = _C_LANE_A if ri % 2 == 0 else _C_LANE_B
            # Lane label
            b.add_rect(
                cx=lw / 2, cy=ry + lh / 2,
                w=lw, h=lh,
                fill=lane_fill, border=_C_BORDER, lw=0.014,
                label=role, font_pt=7.5, bold=True, color=_C_NAVY,
            )
            # Phase cells
            for pi in range(n_phases):
                cell_fill = _C_CELL_A if ri % 2 == 0 else _C_CELL_B
                b.add_rect(
                    cx=lw + pi * cw + cw / 2, cy=ry + lh / 2,
                    w=cw, h=lh,
                    fill=cell_fill, border=_C_SEP, lw=0.007,
                )

        # Column separator lines (thin dashed — in VSDX use a narrow light rect)
        for pi in range(1, n_phases):
            sx = lw + pi * cw
            total_lane_h = sum(spec.lane_heights)
            sep_cy = total_lane_h / 2
            b.add_rect(
                cx=sx, cy=sep_cy,
                w=0.005, h=total_lane_h,
                fill=_C_SEP, border=_C_SEP, lw=0,
            )

        return {}

    # ── Node layer ─────────────────────────────────────────────────────────────

    def _draw_nodes(
        self, b: VisioPageBuilder, spec: SwimlaneDiagramSpec
    ) -> dict[str, int]:
        """Draw all nodes; return mapping node_id → shape_id."""
        id_map: dict[str, int] = {}
        for node in spec.nodes:
            cx, cy = node.pin_x, node.pin_y
            w,  h  = node.width, node.height
            nt     = node.node_type
            label  = node.title

            if nt in ("start", "end"):
                sid = b.add_ellipse(
                    cx=cx, cy=cy, w=w, h=h,
                    label=label, font_pt=7, bold=True, color=_C_NAVY,
                )
            elif nt == "decision":
                sid = b.add_diamond(
                    cx=cx, cy=cy, w=w, h=h,
                    label=label, font_pt=6.5, color=_C_NAVY,
                )
            else:  # process
                sid = b.add_rect(
                    cx=cx, cy=cy, w=w, h=h,
                    fill=_C_PROCESS, border=_C_BORDER, lw=0.01,
                    label=label, font_pt=7, color=_C_TEXT, rounding=0.05,
                )
            id_map[node.node_id] = sid
        return id_map

    # ── Edge layer ─────────────────────────────────────────────────────────────

    def _draw_edges(
        self,
        b: VisioPageBuilder,
        spec: SwimlaneDiagramSpec,
        node_ids: dict[str, int],
    ) -> None:
        """
        Draw connectors with orthogonal routing — mirrors matplotlib_renderer.py.

        Routing categories:
            1. Same lane + same col  → straight vertical
            2. Same lane + forward col → horizontal stair-step
            3. Same lane + backward col → arc via above-lane mid-point
            4. Cross-lane             → L-shaped elbow via column gutter
        """
        node_map: dict[str, DiagramNodeSpec] = {n.node_id: n for n in spec.nodes}
        lw   = spec.label_w
        cw   = spec.phase_w
        n_ph = len(spec.phases)

        for edge in spec.edges:
            src = node_map.get(edge.from_id)
            dst = node_map.get(edge.to_id)
            if not src or not dst or src.node_id == dst.node_id:
                continue

            sx, sy = src.pin_x, src.pin_y
            sw2, sh2 = src.width / 2, src.height / 2
            dx, dy = dst.pin_x, dst.pin_y
            dw2, dh2 = dst.width / 2, dst.height / 2

            ci_s, ci_d = src.phase_idx, dst.phase_idx
            ri_s, ri_d = src.role_idx,  dst.role_idx

            same_lane = (ri_s == ri_d)
            same_col  = (ci_s == ci_d)

            # ── 1. Same lane + same col: straight vertical ─────────────────────
            if same_lane and same_col:
                going_dn = dy < sy
                if going_dn:
                    bx_l, by_l = sx, sy - sh2
                    ex_l, ey_l = dx, dy + dh2
                else:
                    bx_l, by_l = sx, sy + sh2
                    ex_l, ey_l = dx, dy - dh2
                b.add_line(bx_l, by_l, ex_l, ey_l, label=edge.condition)

            # ── 2. Same lane + forward col: stair-step ─────────────────────────
            elif same_lane and ci_d > ci_s:
                bx_l, by_l = sx + sw2, sy
                ex_l, ey_l = dx - dw2, dy
                bnd_x = lw + (ci_s + 1) * cw
                if abs(by_l - ey_l) < 0.015:
                    b.add_line(bx_l, by_l, ex_l, ey_l, label=edge.condition)
                else:
                    b.add_line(bx_l, by_l, ex_l, ey_l,
                               waypoints=[(bnd_x, by_l), (bnd_x, ey_l)],
                               label=edge.condition)

            # ── 3. Same lane + backward col: arc above lane ────────────────────
            elif same_lane and ci_d < ci_s:
                bx_l, by_l = sx - sw2, sy
                ex_l, ey_l = dx + dw2, dy
                # Route above the current lane
                lane_top = spec.lane_y[ri_s] + spec.lane_heights[ri_s] + 0.12
                mid_x    = (sx + dx) / 2
                b.add_line(bx_l, by_l, ex_l, ey_l,
                           waypoints=[(bx_l - 0.1, lane_top), (ex_l + 0.1, lane_top)],
                           label=edge.condition)

            # ── 4. Cross-lane ──────────────────────────────────────────────────
            else:
                going_dn = dy < sy
                if going_dn:
                    bx_l, by_l = sx, sy - sh2
                    ex_l, ey_l = dx, dy + dh2
                else:
                    bx_l, by_l = sx, sy + sh2
                    ex_l, ey_l = dx, dy - dh2

                if same_col:
                    # Cross-lane, same col → route via right (or left) gutter
                    if ci_s < n_ph - 1:
                        gx  = lw + (ci_s + 1) * cw - 0.05
                        gbx, gby = sx + sw2, sy
                        gex, gey = dx + dw2, dy
                    else:
                        gx  = lw + ci_s * cw + 0.05
                        gbx, gby = sx - sw2, sy
                        gex, gey = dx - dw2, dy
                    b.add_line(gbx, gby, gex, gey,
                               waypoints=[(gx, gby), (gx, gey)],
                               label=edge.condition)
                else:
                    # Cross-lane + different col → 4-point L
                    channel_y = (
                        spec.lane_y[ri_d] + spec.lane_heights[ri_d] - 0.12
                        if going_dn
                        else spec.lane_y[ri_d] + 0.12
                    )
                    route_x = (
                        lw + (ci_s + 1) * cw - 0.05
                        if ci_d >= ci_s
                        else lw + ci_s * cw + 0.05
                    )
                    b.add_line(bx_l, by_l, ex_l, ey_l,
                               waypoints=[(route_x, by_l), (route_x, channel_y), (ex_l, channel_y)],
                               label=edge.condition)


# ══════════════════════════════════════════════════════════════════════════════
# VisioFlowchartRenderer
# ══════════════════════════════════════════════════════════════════════════════

class VisioFlowchartRenderer:
    """
    Renders a DiagramSpec as a top-down vertical flowchart Visio file.

    Accepts a DiagramSpec directly (same input as MatplotlibFlowchartRenderer)
    and mirrors its layout logic exactly, but outputs VSDX instead of PNG.

    In Visio, y=0 is at the bottom; the matplotlib layout uses y=0 at the top.
    The renderer flips y: visio_y = page_h - mpl_y.
    """

    # ── Layout constants (match renderer_matplotlib_flowchart.py) ─────────────
    FIG_W     = 8.5
    COL_X     = 4.25
    NODE_W    = 5.4
    DEC_W     = 4.2
    LINE_H    = 0.155
    BOX_PAD   = 0.22
    Y_GAP     = 0.30
    PHASE_H   = 0.34
    PHASE_GAP = 0.20

    def render(self, spec) -> bytes | None:
        """
        spec — DiagramSpec (from procedure_parser) or FlowchartSpec.
        Returns .vsdx bytes or None on failure.
        """
        try:
            return self._build_vsdx(spec)
        except Exception as exc:
            import traceback
            print(f"[VisioFlowchartRenderer] Build failed: {exc}")
            traceback.print_exc()
            return None

    def _build_vsdx(self, spec) -> bytes:
        from .procedure_parser import DiagramSpec as _DS
        nodes = sorted(spec.nodes, key=lambda n: (n.phase_idx, n.slot_idx))

        chars_proc = int(self.NODE_W / 0.056)
        chars_dec  = int(self.DEC_W * 0.68 / 0.056)
        chars_oval = int(self.NODE_W * 0.80 / 0.056)

        def _wrap(text, chars):
            lines = []
            for para in (text or "").split("\n"):
                lines.extend(textwrap.wrap(para, chars) or [para])
            return lines or [""]

        def _bh(lines):  return max(0.45, len(lines) * self.LINE_H + 2 * self.BOX_PAD)
        def _oh(lines):  return max(0.38, len(lines) * self.LINE_H + self.BOX_PAD * 1.2)
        def _dh(lines):  return max(0.70, len(lines) * self.LINE_H + 2 * self.BOX_PAD + 0.28)

        # ── Pass 1: compute mpl-y (top-down) positions ─────────────────────────
        y_cur     = 0.55
        prev_ph   = -1
        mpl_info: dict[str, dict] = {}

        for node in nodes:
            nt = getattr(node, "node_type", "process")
            if isinstance(nt, object) and hasattr(nt, "value"):
                nt = nt.value
            title = getattr(node, "title", getattr(node, "action", ""))

            if node.phase_idx != prev_ph:
                if prev_ph >= 0:
                    y_cur += self.PHASE_GAP
                y_cur += self.PHASE_H + self.PHASE_GAP * 0.5
                prev_ph = node.phase_idx

            if nt in ("start", "end"):
                lines = _wrap(title, chars_oval)
                h = _oh(lines)
                w = self.NODE_W
            elif nt == "decision":
                lines = _wrap(title, chars_dec)
                h = _dh(lines)
                w = self.DEC_W
            else:
                lines = _wrap(title, chars_proc)
                h = _bh(lines)
                w = self.NODE_W

            cy_mpl = y_cur + h / 2
            mpl_info[node.node_id] = {"lines": lines, "h": h, "w": w, "cy": cy_mpl, "nt": nt, "title": title}
            y_cur = cy_mpl + h / 2 + self.Y_GAP

        page_h = y_cur + 0.4
        page_w = self.FIG_W

        # ── Pass 2: build Visio shapes (flip y: visio_y = page_h - mpl_y) ─────
        b = VisioPageBuilder()

        # Title
        title_mpl_y = 0.26
        title_vy    = page_h - title_mpl_y
        b.add_rect(
            cx=page_w / 2, cy=title_vy,
            w=page_w - 0.4, h=0.3,
            fill=_C_WHITE, border=_C_WHITE, lw=0,
            label=f"Flowchart: {spec.title}", font_pt=9.5, bold=True, color=_C_TITLE,
        )

        # Phase banners
        drawn_phases: set[int] = set()
        for node in nodes:
            pi = node.phase_idx
            if pi in drawn_phases:
                continue
            drawn_phases.add(pi)
            info = mpl_info[node.node_id]
            ph_top_mpl = info["cy"] - info["h"] / 2 - self.PHASE_GAP * 0.5 - self.PHASE_H
            ph_cy_mpl  = ph_top_mpl + self.PHASE_H / 2
            ph_cy_v    = page_h - ph_cy_mpl
            phase_name = spec.phases[pi] if pi < len(spec.phases) else f"Phase {pi+1}"
            b.add_rect(
                cx=page_w / 2, cy=ph_cy_v,
                w=page_w - 0.3, h=self.PHASE_H,
                fill=_C_HDR_BG, border=_C_HDR_BG, lw=0,
                label=phase_name, font_pt=8.5, bold=True, color=_C_HDR_FG,
            )

        # Nodes
        node_vpos: dict[str, dict] = {}
        for node in nodes:
            info = mpl_info[node.node_id]
            vy   = page_h - info["cy"]
            nt, w, h = info["nt"], info["w"], info["h"]
            title    = info["title"]

            if nt in ("start", "end"):
                b.add_ellipse(
                    cx=self.COL_X, cy=vy, w=w, h=h,
                    label=title, font_pt=8, bold=True, color=_C_NAVY,
                )
            elif nt == "decision":
                b.add_diamond(
                    cx=self.COL_X, cy=vy, w=w, h=h,
                    label=title, font_pt=7, color=_C_NAVY,
                )
            else:
                b.add_rect(
                    cx=self.COL_X, cy=vy, w=w, h=h,
                    fill=_C_PROCESS, border=_C_BORDER, lw=0.01,
                    label=title, font_pt=7.5, color=_C_TEXT, rounding=0.015,
                )

            node_vpos[node.node_id] = {"vy": vy, "h": h, "w": w, "nt": nt}

        # Edges
        right_x = self.COL_X + self.NODE_W / 2 + 0.55

        for edge in spec.edges:
            if edge.from_id not in node_vpos or edge.to_id not in node_vpos:
                continue
            if edge.from_id == edge.to_id:
                continue

            src = node_vpos[edge.from_id]
            dst = node_vpos[edge.to_id]
            cond_lc = (edge.condition or "").strip().lower()

            is_no = (
                src["nt"] == "decision"
                and any(w in cond_lc for w in ("no", "fail", "else"))
            )

            # In Visio (y↑): bottom of shape = cy - h/2, top = cy + h/2
            src_btm = src["vy"] + src["h"] / 2     # visio bottom of src = mpl top
            dst_top = dst["vy"] - dst["h"] / 2     # visio top of dst  = mpl bottom

            if is_no:
                # Right detour path
                dia_right = self.COL_X + self.DEC_W / 2
                dia_mid_v = src["vy"]
                dst_right = self.COL_X + self.NODE_W / 2
                b.add_line(
                    dia_right, dia_mid_v,
                    dst_right, dst["vy"],
                    waypoints=[(right_x, dia_mid_v), (right_x, dst["vy"])],
                    label=edge.condition or "No",
                )
            else:
                # Straight vertical (bottom of src → top of dst in visual space,
                # but in Visio y↑ that means from higher y to lower y for downward flow)
                b.add_line(
                    self.COL_X, src_btm,
                    self.COL_X, dst_top,
                    label=edge.condition or "",
                )

        page_xml = b.build_page_xml(page_w, page_h)
        vsdx = _pack_vsdx(spec.title, page_w, page_h, page_xml)

        if not _validate_vsdx(vsdx):
            print("[VisioFlowchartRenderer] VSDX validation failed.")
            return None

        print(f"[VisioFlowchartRenderer] VSDX built — {len(vsdx):,} bytes.")
        return vsdx
