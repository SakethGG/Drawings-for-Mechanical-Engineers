"""Write a Sheet as SVG, PDF or DXF, and rasterise PDF pages for previews."""
from __future__ import annotations

import base64
import io
import math
from functools import lru_cache
from html import escape

from reportlab.lib.colors import HexColor
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas

from . import canvas as cv
from .standards import LAYERS

MM = 72 / 25.4


def _style(layer, wide):
    f, dash, col, aci, lt = LAYERS[layer]
    return f * wide, dash, col


# ---------------------------------------------------------------------- SVG
@lru_cache(1)
def _font64():
    return base64.b64encode(cv.FONT_PATH.read_bytes()).decode()


def _n(v):
    return f"{v:.3f}".rstrip("0").rstrip(".")


def svg_style(wide, scope=""):
    """Line widths and dashes of the layers. scope: selector that they are limited to, for a sheet inside of a web page."""
    out = [f"{scope}text{{font-family:{cv.FONT},sans-serif;fill:#000;white-space:pre}}{scope}path,{scope}circle{{fill:none;stroke-linecap:round;stroke-linejoin:round}}"]
    for k in LAYERS:
        w, dash, col = _style(k, wide)
        out.append(f"{scope}.{k}{{stroke:{col};stroke-width:{_n(w)}" + (f";stroke-dasharray:{' '.join(map(str, dash))};stroke-linecap:butt" if dash else "") + "}")
    return out


def svg_shapes(prims, H):
    """SVG elements for these primitives on a sheet of height H."""
    n, out = _n, []
    for q in prims:
        for p in (cv.split_symbols(q) if isinstance(q, cv.Text) else [q]):
            if isinstance(p, cv.Line):
                own = f' style="stroke-dasharray:{" ".join(map(n, p.dash))}"' if p.dash else ""
                out.append(f'<path class="{p.layer}"{own} d="M{n(p.x1)} {n(H - p.y1)}L{n(p.x2)} {n(H - p.y2)}"/>')
            elif isinstance(p, cv.Poly):
                d = "M" + "L".join(f"{n(x)} {n(H - y)}" for x, y in p.pts) + ("Z" if p.closed else "")
                fill = f' style="fill:{p.fill}"' if p.fill else ""
                out.append(f'<path class="{p.layer}"{fill} d="{d}"/>')
            elif isinstance(p, cv.Arc):
                fill = f' style="fill:{p.fill}"' if p.fill else ""
                if p.a1 - p.a0 >= 359.99:
                    out.append(f'<circle class="{p.layer}"{fill} cx="{n(p.cx)}" cy="{n(H - p.cy)}" r="{n(p.r)}"/>')
                else:
                    a, b = math.radians(p.a0), math.radians(p.a1)
                    big = 1 if p.a1 - p.a0 > 180 else 0
                    out.append(f'<path class="{p.layer}"{fill} d="M{n(p.cx + p.r * math.cos(a))} {n(H - p.cy - p.r * math.sin(a))}'
                               f'A{n(p.r)} {n(p.r)} 0 {big} 0 {n(p.cx + p.r * math.cos(b))} {n(H - p.cy - p.r * math.sin(b))}"/>')
            elif isinstance(p, cv.Text):
                rot = f' transform="rotate({n(-p.rot)} {n(p.x)} {n(H - p.y)})"' if p.rot else ""
                out.append(f'<text x="{n(p.x)}" y="{n(H - p.y)}" font-size="{n(p.h / cv.cap_ratio())}" text-anchor="{p.anchor}"{rot}>{escape(p.s)}</text>')
            elif isinstance(p, cv.Image):
                out.append(f'<image x="{n(p.x)}" y="{n(H - p.y - p.h)}" width="{n(p.w)}" height="{n(p.h)}" preserveAspectRatio="none" '
                           f'href="data:image/png;base64,{base64.b64encode(p.png).decode()}"/>')
    return out


def to_svg(sh: cv.Sheet, embed_font=True) -> str:
    (W, H), n = sh.size, _n
    font = [f"@font-face{{font-family:{cv.FONT};src:url(data:font/ttf;base64,{_font64()})}}"] if embed_font else []
    return "\n".join([f'<svg xmlns="http://www.w3.org/2000/svg" width="{n(W)}mm" height="{n(H)}mm" viewBox="0 0 {n(W)} {n(H)}">',
                      f"<title>{escape(sh.number)} {escape(sh.title)}</title><style>", *font, *svg_style(sh.wide),
                      f'</style><rect width="{n(W)}" height="{n(H)}" fill="#fff"/>', *svg_shapes(sh.prims, H), "</svg>"])


# ---------------------------------------------------------------------- PDF
def write_pdf(sheets, path, title="Drawing set"):
    if cv.FONT not in pdfmetrics.getRegisteredFontNames():
        pdfmetrics.registerFont(TTFont(cv.FONT, str(cv.FONT_PATH)))
    c = Canvas(str(path), pageCompression=1)
    c.setTitle(title)
    c.setCreator("mechdraw")
    for sh in sheets:
        c.setPageSize((sh.size[0] * MM, sh.size[1] * MM))
        c.bookmarkPage(sh.number)
        c.addOutlineEntry(f"{sh.number}  {sh.title}", sh.number)
        c.saveState()
        c.scale(MM, MM)
        c.setLineCap(1)
        c.setLineJoin(1)
        cur = None
        for q in sh.prims:
            for p in (cv.split_symbols(q) if isinstance(q, cv.Text) else [q]):
                if isinstance(p, cv.Text):
                    size = p.h / cv.cap_ratio()
                    c.setFillColorRGB(0, 0, 0)
                    c.setFont(cv.FONT, size)
                    x, y = p.x, p.y
                    if p.rot:
                        c.saveState()
                        c.translate(x, y)
                        c.rotate(p.rot)
                        x = y = 0
                    {"start": c.drawString, "middle": c.drawCentredString, "end": c.drawRightString}[p.anchor](x, y, p.s)
                    if p.rot:
                        c.restoreState()
                    continue
                if isinstance(p, cv.Image):
                    c.drawImage(ImageReader(io.BytesIO(p.png)), p.x, p.y, p.w, p.h, mask="auto")
                    continue
                if p.layer != cur:
                    w, dash, col = _style(p.layer, sh.wide)
                    c.setLineWidth(w)
                    c.setStrokeColor(HexColor(col))
                    c.setDash(list(dash) if dash else [])
                    c.setLineCap(0 if dash else 1)
                    cur = p.layer
                if isinstance(p, cv.Line):
                    if p.dash:
                        c.setDash(list(p.dash))
                        cur = None                       # the next line sets the pattern of its layer again
                    c.line(p.x1, p.y1, p.x2, p.y2)
                    continue
                fill = getattr(p, "fill", None)
                if fill:
                    c.setFillColor(HexColor(fill))
                if isinstance(p, cv.Poly):
                    pt = c.beginPath()
                    pt.moveTo(*p.pts[0])
                    for x, y in p.pts[1:]:
                        pt.lineTo(x, y)
                    if p.closed:
                        pt.close()
                    c.drawPath(pt, stroke=1, fill=1 if fill else 0)
                elif p.a1 - p.a0 >= 359.99:
                    c.circle(p.cx, p.cy, p.r, stroke=1, fill=1 if fill else 0)
                else:
                    pt = c.beginPath()
                    pt.arc(p.cx - p.r, p.cy - p.r, p.cx + p.r, p.cy + p.r, p.a0, p.a1 - p.a0)
                    c.drawPath(pt, stroke=1, fill=1 if fill else 0)
        c.restoreState()
        c.showPage()
    c.save()


def pdf_to_png(path, dpi=110, pages=None):
    """Yield PNG bytes for each page."""
    import pypdfium2 as pdfium
    doc = pdfium.PdfDocument(str(path))
    for i in pages if pages is not None else range(len(doc)):
        im = doc[i].render(scale=dpi / 72).to_pil()
        b = io.BytesIO()
        im.save(b, "PNG")
        yield b.getvalue()


# ---------------------------------------------------------------------- DXF
def write_dxf(sh: cv.Sheet, path):
    import ezdxf
    from ezdxf.enums import TextEntityAlignment as TA
    d = ezdxf.new("R2010", setup=True)
    d.units = ezdxf.units.MM
    d.header["$LTSCALE"] = 1
    d.styles.new("DRAFT", dxfattribs={"font": "isocpeur.ttf"})
    for name, dash in (("DASHED", (2.4, 1.2)), ("CENTER", (7, 1.2, 1.2, 1.2)), ("PHANTOM", (7, 1.2, 1.2, 1.2, 1.2, 1.2))):
        pat = [sum(dash)] + [v if i % 2 == 0 else -v for i, v in enumerate(dash)]
        if name in d.linetypes:
            d.linetypes.remove(name)
        d.linetypes.add(name, pat, description=name)
    std = [0, 5, 9, 13, 15, 18, 20, 25, 30, 35, 40, 50, 53, 60, 70, 80, 90, 100, 106, 120, 140, 158, 200, 211]
    for k, (f, dash, col, aci, lt) in LAYERS.items():
        lw = min(std, key=lambda s: abs(s - f * sh.wide * 100))
        d.layers.add(k, color=aci, linetype=lt if lt != "CONTINUOUS" else "Continuous", lineweight=lw)
    m = d.modelspace()
    for q in sh.prims:
        for p in (cv.split_symbols(q) if isinstance(q, cv.Text) else [q]):
            if isinstance(p, cv.Line):
                m.add_line((p.x1, p.y1), (p.x2, p.y2), dxfattribs={"layer": p.layer})
            elif isinstance(p, cv.Poly):
                m.add_lwpolyline(p.pts, close=p.closed, dxfattribs={"layer": p.layer})
                if p.fill and p.fill.lower() != "#ffffff":
                    h = m.add_hatch(color=7, dxfattribs={"layer": p.layer})
                    h.paths.add_polyline_path(p.pts, is_closed=True)
            elif isinstance(p, cv.Arc):
                at = {"layer": p.layer}
                if p.a1 - p.a0 >= 359.99:
                    m.add_circle((p.cx, p.cy), p.r, dxfattribs=at)
                else:
                    m.add_arc((p.cx, p.cy), p.r, p.a0, p.a1, dxfattribs=at)
            elif isinstance(p, cv.Text):
                t = m.add_text(p.s, height=p.h, rotation=p.rot, dxfattribs={"layer": "TEXT", "style": "DRAFT"})
                t.set_placement((p.x, p.y), align={"start": TA.LEFT, "middle": TA.CENTER, "end": TA.RIGHT}[p.anchor])
    d.saveas(str(path))
