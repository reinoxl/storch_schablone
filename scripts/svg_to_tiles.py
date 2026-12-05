#!/usr/bin/env python3
"""
svg_to_tiles.py - scale an SVG to a real-world size and split it into
printable pages (A5, A4, A3 or A2) that you can stick together (a "poster" /
tiling print). Works with any SVG, not only the stork.

Install once:
    pip install -r requirements.txt

Examples:
    python scripts/svg_to_tiles.py svg/stork.svg --length 120
        -> stork 120 cm long, split onto A4 pages -> svg/stork_120cm_A4.pdf

    python scripts/svg_to_tiles.py svg/stork.svg --length 60 80 100 --paper A3 --outdir pdf/A3
        -> three PDFs (60, 80 and 100 cm) on A3 pages

Useful options:
    --length 120 [...]    wanted horizontal length of the drawing in cm (one or more)
    --height 60 [...]     ...or give the height in cm instead
    --paper A4            A5 | A4 | A3 | A2 (default A4)
    --margin 10           blank border on every page in mm (printers can't print to the edge)
    --overlap 15          overlap between neighbouring pages in mm (for gluing)
    --orientation auto    portrait | landscape | auto (fewest pages)
    --cut 0.6 --engrave 0.35 --guides 0.2
                          fixed line widths in mm on paper for the SVG layers
                          <g id="cut">, <g id="engrave">, <g id="color_guides">
                          (other SVGs without these layers are drawn as they are)
    --keep-empty          also print pages that contain no lines
    -o out.pdf            output file name (only with a single size)
    --outdir DIR          folder for the PDFs (default: next to the SVG)

IMPORTANT when printing: choose "Actual size" / "100 %" / "No scaling".
Page 1 has a 10 cm test bar - measure it to check the printer did not scale.
"""

import argparse
import io
import math
import os
import re
import sys

try:
    from reportlab.graphics import renderPDF
    from reportlab.graphics.shapes import Circle, Ellipse, Group, Line, Path, Polygon, PolyLine, Rect
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A2, A3, A4, A5, landscape, portrait
    from reportlab.lib.units import mm
    from reportlab.pdfgen import canvas
    from svglib.svglib import svg2rlg
except ImportError:
    sys.exit("Missing libraries. Run:  pip install -r requirements.txt")

PAPERS = {"A5": A5, "A4": A4, "A3": A3, "A2": A2}
SLIVER = 3 * mm  # see layout(): line pieces this close to another page don't need their own page


# ---------------------------------------------------------------- helpers
def fix_line_widths(svg_text, widths):
    """Give each layer (<g id="cut"> etc.) a fixed stroke width in *SVG units*."""
    for gid, w in widths.items():
        if w is None:
            continue
        pattern = rf'(<g id="{re.escape(gid)}"[^>]*?stroke-width=")[^"]*(")'
        svg_text = re.sub(pattern, rf"\g<1>{w:.6f}\g<2>", svg_text)
    return svg_text


def collect_points(node, xf=(1, 0, 0, 1, 0, 0), out=None):
    """All (x, y) points of every drawn shape, in drawing coordinates (for empty-page detection)."""
    if out is None:
        out = []

    def mul(a, b):
        return (
            a[0] * b[0] + a[2] * b[1],
            a[1] * b[0] + a[3] * b[1],
            a[0] * b[2] + a[2] * b[3],
            a[1] * b[2] + a[3] * b[3],
            a[0] * b[4] + a[2] * b[5] + a[4],
            a[1] * b[4] + a[3] * b[5] + a[5],
        )

    def app(p):
        return (xf[0] * p[0] + xf[2] * p[1] + xf[4], xf[1] * p[0] + xf[3] * p[1] + xf[5])

    if isinstance(node, Group):
        t = mul(xf, tuple(node.transform)) if getattr(node, "transform", None) else xf
        for c in node.contents:
            collect_points(c, t, out)
        return out
    pts = []
    if isinstance(node, (Path, PolyLine, Polygon)):
        P = node.points
        pts = [(P[i], P[i + 1]) for i in range(0, len(P) - 1, 2)]
    elif isinstance(node, Line):
        pts = [(node.x1, node.y1), (node.x2, node.y2)]
    elif isinstance(node, Rect):
        pts = [(node.x, node.y), (node.x + node.width, node.y + node.height)]
    elif isinstance(node, (Circle, Ellipse)):
        r = getattr(node, "r", None) or max(getattr(node, "rx", 0), getattr(node, "ry", 0))
        pts = [(node.cx - r, node.cy - r), (node.cx + r, node.cy + r)]
    pts = [app(p) for p in pts]
    # densify so long straight pieces still "touch" the pages they cross
    for a, b in zip(pts[:-1], pts[1:]):
        n = max(1, int(math.hypot(b[0] - a[0], b[1] - a[1]) / 2))
        for k in range(n):
            out.append((a[0] + (b[0] - a[0]) * k / n, a[1] + (b[1] - a[1]) * k / n))
    if pts:
        out.append(pts[-1])
    return out


# ---------------------------------------------------------------- one PDF
def make_pdf(svg_text, size_cm, by_height, a, out):
    # 1) measure the drawing at its original size
    d0 = svg2rlg(io.StringIO(svg_text))
    x0, y0, x1, y1 = d0.getBounds()
    w0, h0 = x1 - x0, y1 - y0
    scale = size_cm * 10 * mm / (h0 if by_height else w0)

    # 2) fixed line widths on paper (convert mm -> SVG units at this scale), then reload
    widths = {"cut": a.cut, "engrave": a.engrave, "color_guides": a.guides}
    svg_text = fix_line_widths(svg_text, {k: (v * mm / scale if v else None) for k, v in widths.items()})
    d = svg2rlg(io.StringIO(svg_text))
    x0, y0, x1, y1 = d.getBounds()
    W, H = (x1 - x0) * scale, (y1 - y0) * scale  # final size in points

    # 3) choose page orientation and grid
    M, OV = a.margin * mm, a.overlap * mm
    paper = PAPERS[a.paper]
    options = {"portrait": portrait(paper), "landscape": landscape(paper)}
    raw_pts = collect_points(d)

    def layout(pagesize):
        pw, ph = pagesize
        aw, ah = pw - 2 * M, ph - 2 * M  # printable area
        sx, sy = aw - OV, ah - OV  # step between pages
        nx = max(1, math.ceil((W - OV) / sx)) if aw < W else 1
        ny = max(1, math.ceil((H - OV) / sy)) if ah < H else 1
        GW, GH = sx * (nx - 1) + aw, sy * (ny - 1) + ah
        offx, offy = (GW - W) / 2, (GH - H) / 2  # centre the drawing on the whole grid
        pts = [((px - x0) * scale + offx, (py - y0) * scale + offy) for px, py in raw_pts]

        def inside(cx, cy, pts, pad):
            return [
                i
                for i, (px, py) in enumerate(pts)
                if cx - pad <= px <= cx + aw + pad and cy - pad <= py <= cy + ah + pad
            ]

        cells = [(r, c, c * sx, (ny - 1 - r) * sy) for r in range(ny) for c in range(nx)]  # r = 0 is the top row
        if a.keep_empty:
            return dict(nx=nx, ny=ny, aw=aw, ah=ah, GW=GW, GH=GH, offx=offx, offy=offy, tiles=cells)
        # pages with any line on them ...
        hits = {t: set(inside(t[2], t[3], pts, 1)) for t in cells}
        keep = {t for t in cells if hits[t]}
        # ... then drop pages whose lines are all printed on other kept pages too, e.g. a page that
        # only holds a sliver inside the overlap strip of its neighbour. Up to SLIVER may be missing
        # at a page corner: a whole sheet for a few mm of line is not worth it, just connect it by hand.
        safe = {t: set(inside(t[2], t[3], pts, SLIVER)) for t in cells}
        cover = {}
        for t in keep:
            for i in safe[t]:
                cover[i] = cover.get(i, 0) + 1
        for t in sorted(keep, key=lambda t: len(hits[t])):
            if all(cover.get(i, 0) - (i in safe[t]) >= 1 for i in hits[t]):
                keep.discard(t)
                for i in safe[t]:
                    cover[i] -= 1
        tiles = [t for t in cells if t in keep]
        return dict(nx=nx, ny=ny, aw=aw, ah=ah, GW=GW, GH=GH, offx=offx, offy=offy, tiles=tiles)

    if a.orientation == "auto":
        L = {k: layout(v) for k, v in options.items()}
        name = min(L, key=lambda k: (len(L[k]["tiles"]), k != "landscape"))
    else:
        name = a.orientation
    pagesize = options[name]
    lay = layout(pagesize)
    nx, ny, aw, ah, GW, GH, offx, offy, tiles = (
        lay[k] for k in ("nx", "ny", "aw", "ah", "GW", "GH", "offx", "offy", "tiles")
    )
    present = {(r, c) for r, c, _, _ in tiles}

    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    # invariant = no timestamps in the PDF, so the same input gives the same file
    cv = canvas.Canvas(out, pagesize=pagesize, invariant=1)
    cv.setTitle(os.path.splitext(os.path.basename(out))[0])
    cv.setAuthor("")
    pw, ph = pagesize

    def label(r, c):  # rows A, B, C ... columns 1, 2, 3 ...
        return f"{chr(65 + r)}{c + 1}"

    red = colors.Color(0.85, 0.2, 0.15)

    # ---- page 1: overview + test bar
    cv.setFont("Helvetica-Bold", 13)
    cv.drawString(M, ph - M - 13, f"Overview - {W / mm / 10:.1f} x {H / mm / 10:.1f} cm")
    cv.setFont("Helvetica", 8)
    cv.drawString(
        M,
        ph - M - 26,
        f"{len(tiles)} pages {a.paper} {name}, overlap {a.overlap:g} mm. Dashed line = edge of the neighbouring page.",
    )
    cv.drawString(M, ph - M - 37, "Print at 100 % / 'Actual size' (no 'fit to page'). Check the 10 cm bar below.")
    box_w, box_h = pw - 2 * M, ph - 2 * M - 100
    k = min(box_w / GW, box_h / GH)
    bx, by = M + (box_w - GW * k) / 2, M + 55 + (box_h - GH * k) / 2
    cv.saveState()
    cv.translate(bx + offx * k, by + offy * k)
    cv.scale(k * scale, k * scale)
    cv.translate(-x0, -y0)
    renderPDF.draw(d, cv, 0, 0)
    cv.restoreState()
    cv.setLineWidth(0.6)
    cv.setStrokeColor(red)
    cv.setFont("Helvetica-Bold", 8)
    cv.setFillColor(red)
    for r, c, cx, cy in tiles:
        cv.rect(bx + cx * k, by + cy * k, aw * k, ah * k)
        cv.drawString(bx + cx * k + 2, by + (cy + ah) * k - 9, label(r, c))
    cv.setFillColor(colors.black)
    cv.setStrokeColor(colors.black)
    cv.setLineWidth(1)
    cv.line(M, M + 20, M + 100 * mm, M + 20)
    for t in range(11):
        cv.line(M + t * 10 * mm, M + 20, M + t * 10 * mm, M + (26 if t % 5 == 0 else 23))
    cv.setFont("Helvetica", 9)
    cv.drawString(M, M + 6, "10 cm test bar - must measure exactly 10 cm")
    cv.showPage()

    # ---- the tiles
    grey = colors.Color(0.55, 0.55, 0.55)
    for i, (r, c, cx, cy) in enumerate(tiles, 1):
        cv.saveState()
        p = cv.beginPath()
        p.rect(M, M, aw, ah)
        cv.clipPath(p, stroke=0, fill=0)
        cv.translate(M - cx + offx, M - cy + offy)
        cv.scale(scale, scale)
        cv.translate(-x0, -y0)
        renderPDF.draw(d, cv, 0, 0)
        cv.restoreState()
        # frame of the printable tile + overlap zones (dashed) for aligning
        cv.setStrokeColor(grey)
        cv.setLineWidth(0.3)
        cv.rect(M, M, aw, ah)
        cv.setDash(3, 3)
        if c > 0:
            cv.line(M + OV, M, M + OV, M + ah)  # overlaps left neighbour
        if c < nx - 1:
            cv.line(M + aw - OV, M, M + aw - OV, M + ah)  # overlaps right neighbour
        if r > 0:
            cv.line(M, M + ah - OV, M + aw, M + ah - OV)  # overlaps page above
        if r < ny - 1:
            cv.line(M, M + OV, M + aw, M + OV)  # overlaps page below
        cv.setDash()
        # alignment crosses at the overlap corners
        for xx in ([M + OV] if c > 0 else []) + ([M + aw - OV] if c < nx - 1 else []):
            for yy in ([M + OV] if r < ny - 1 else []) + ([M + ah - OV] if r > 0 else []):
                cv.line(xx - 4 * mm, yy, xx + 4 * mm, yy)
                cv.line(xx, yy - 4 * mm, xx, yy + 4 * mm)
        # labels in the margin
        cv.setFillColor(grey)
        cv.setFont("Helvetica-Bold", 10)
        cv.drawString(M, ph - M + 3, f"{label(r, c)}   ({i}/{len(tiles)})")
        cv.setFont("Helvetica", 7)
        nb = [
            f"{word}: {label(rr, cc)}"
            for rr, cc, word in ((r - 1, c, "above"), (r + 1, c, "below"), (r, c - 1, "left"), (r, c + 1, "right"))
            if (rr, cc) in present
        ]
        cv.drawRightString(pw - M, ph - M + 3, "   ".join(nb))
        cv.setFillColor(colors.black)
        cv.setStrokeColor(colors.black)
        cv.showPage()
    cv.save()
    print(
        f"{W / mm / 10:.1f} x {H / mm / 10:.1f} cm: {len(tiles)} pages + overview "
        f"({nx} x {ny} grid, {a.paper} {name}) -> {out}"
    )


# ---------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser(description="Scale an SVG to a size in cm and split it into printable pages.")
    ap.add_argument("svg")
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--length", type=float, nargs="+", help="wanted horizontal length(s) of the drawing in cm")
    g.add_argument("--height", type=float, nargs="+", help="wanted vertical height(s) of the drawing in cm")
    ap.add_argument("--paper", type=str.upper, choices=list(PAPERS), default="A4", help="paper size (default A4)")
    ap.add_argument("--margin", type=float, default=10, help="blank border per page in mm (default 10)")
    ap.add_argument("--overlap", type=float, default=15, help="overlap between pages in mm (default 15)")
    ap.add_argument("--orientation", choices=["auto", "portrait", "landscape"], default="auto")
    ap.add_argument("--cut", type=float, default=0.6, help="outline width on paper in mm (default 0.6, 0 = keep SVG)")
    ap.add_argument("--engrave", type=float, default=0.35, help="engraving line width in mm (default 0.35)")
    ap.add_argument("--guides", type=float, default=0.2, help="colour guide line width in mm (default 0.2)")
    ap.add_argument("--keep-empty", action="store_true", help="also output pages with nothing on them")
    ap.add_argument("-o", "--out", help="output PDF (only with a single size)")
    ap.add_argument("--outdir", help="folder for the output PDFs (default: next to the SVG)")
    a = ap.parse_args()

    sizes, by_height = (a.height, True) if a.height else (a.length, False)
    if a.out and len(sizes) > 1:
        ap.error("-o/--out only works with a single size; use --outdir for several")

    with open(a.svg, encoding="utf-8") as f:
        svg_text = re.sub(r"^\s*<\?xml[^>]*\?>", "", f.read())
    base = os.path.splitext(os.path.basename(a.svg))[0]
    outdir = a.outdir or os.path.dirname(a.svg) or "."
    for s in sizes:
        out = a.out or os.path.join(outdir, f"{base}_{s:03g}cm_{a.paper}.pdf")
        make_pdf(svg_text, s, by_height, a, out)


if __name__ == "__main__":
    main()
