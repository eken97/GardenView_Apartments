"""Extract first-floor plans from the Blackrock Villas brochures into SVG + JSON.

Usage (from the project root):
    python -I tools/extract.py          # all buildings
    python -I tools/extract.py cv       # one building (gv = Garden View, cv = Convent View)

Outputs (per building <b>):
    data/<b>/overview.svg      the whole first-floor plan (PDF point coordinates)
    data/<b>/apt-<n>.svg       one close-up per apartment (neighbours faded via a mask)
    data/<b>/apartments.json   table data, floor polygons, scale and cross-check results
    data/buildings.json        list of buildings for the web app

How it works
------------
* Each apartment floor is ONE coloured fill in the PDF (blue 2-bed, pink 1-bed,
  yellow 3-bed, green studio). Those fills are the apartment polygons.
* Apartment numbers are labels around the plan edge. They are matched to fills by
  nearest distance, or by following the dotted leader line where the plan has them;
  MANUAL_FIXES overrides the result where that guess is wrong.
* Scale: sqrt(table m2 / fill area in pt2) gives metres per PDF point for each
  apartment. All units share one drawing, so the median is used as the global scale.
  Table rows that give an area range for several units are left out of the median.
* Cross-check: kitchen counter depth (rectangle around the hob) vs. 600 mm.
* Some plans have a wing drawn at an angle. Shape tests (fixtures, counters) are run
  in each listed drawing angle, so rotated kitchens and bathrooms are found too.
"""
import json
import math
import os
import re
import statistics
import sys

import fitz  # PyMuPDF

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data")
REF_M_PER_PT = 0.17993  # Garden View scale; shape-size thresholds below are tuned for it

BUILDINGS = {
    "gv": {
        "name": "Garden View", "floor": "First Floor",
        "pdf": "Blackrock Villas Brochure-3.pdf", "page": 17,
        "clip": (100, 135, 480, 775), "xmax": 480, "exclude": [],
        "table": (680, 65, 2000, 770),
        "typeByFill": {
            (0.69, 0.866, 0.902): "2-Bed",
            (0.969, 0.875, 0.926): "1-Bed",
            (0.997, 0.969, 0.731): "3-Bed",
            (0.735, 0.835, 0.735): "Studio",
        },
        "wall": (0.0, 0.086, 0.24),
        "hatch": {(0.806, 0.864, 0.788), (0.531, 0.648, 0.48)},  # balcony hatching
        "leader": None, "angles": (0,), "unit": 1.0, "labelMinH": 0, "roomText": False,
        # Fill index (order of coloured fills on the page) -> apartment number.
        "manualFixes": {
            0: 11, 1: 12, 2: 10, 3: 9, 4: 8, 5: 13, 6: 14, 7: 17, 8: 15, 9: 16,
            10: 67, 11: 68, 12: 66, 13: 69, 14: 65, 15: 70, 16: 71, 17: 72, 18: 75,
            19: 61, 20: 62, 21: 63, 22: 64, 23: 74, 24: 73, 25: 150, 26: 151, 27: 149,
            28: 152, 29: 153, 30: 143, 31: 144, 32: 145, 33: 146, 34: 147, 35: 148,
        },
    },
    "cv": {
        "name": "Convent View", "floor": "First Floor",
        "pdf": "Blackrock_Villas_Brochure_phase1.pdf", "page": 17,
        "clip": (20, 200, 925, 815), "xmax": 925,
        "exclude": [(640, 0, 1190, 400), (0, 790, 70, 842)],  # table, page numbers
        "table": (680, 95, 1100, 390),
        "typeByFill": {
            (0.62, 0.838, 0.866): "2-Bed",
            (0.96, 0.841, 0.896): "1-Bed",
            (0.677, 0.819, 0.716): "Studio",
        },
        "wall": (0.0, 0.0, 0.0),
        "hatch": set(),
        "leader": (0.0, 0.086, 0.24), "angles": (0, 55), "unit": "auto", "labelMinH": 10, "roomText": True,
        "manualFixes": None,  # leader lines give the match; checked by eye
    },
}

COUNTER_DEPTH_M = 0.6
FLAG_TOLERANCE = 0.03

# ---- per-building settings, set by configure() ----
CFG = None
PLAN_CLIP = None
TYPE_BY_FILL = WALL = HATCH = FLOOR_HEX = None
U = 1.0  # size multiplier for shape thresholds (1 = Garden View drawing scale)


def configure(cfg):
    global CFG, PLAN_CLIP, TYPE_BY_FILL, WALL, HATCH, FLOOR_HEX, U
    CFG = cfg
    PLAN_CLIP = fitz.Rect(cfg["clip"])
    TYPE_BY_FILL = cfg["typeByFill"]
    WALL = cfg["wall"]
    HATCH = cfg["hatch"]
    FLOOR_HEX = {rgb(c) for c in TYPE_BY_FILL}
    U = 1.0


def in_plan(r):
    """Shape rect r belongs to the plan (not the table, title or page numbers)."""
    if not r.intersects(PLAN_CLIP) or r.x0 >= CFG["xmax"]:
        return False
    return not any(fitz.Rect(e).contains(r) for e in CFG["exclude"])


def r2(v):
    s = f"{v:.2f}".rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


def rgb(c):
    if c is None:
        return "none"
    return "#%02x%02x%02x" % tuple(round(max(0, min(1, v)) * 255) for v in c[:3])


def key_color(c):
    return tuple(round(v, 3) for v in c) if c else None


def path_d(dr):
    parts = []
    cur = None
    for it in dr["items"]:
        op = it[0]
        if op == "l":
            a, b = it[1], it[2]
            if cur is None or abs(cur.x - a.x) > 1e-3 or abs(cur.y - a.y) > 1e-3:
                parts.append(f"M{r2(a.x)} {r2(a.y)}")
            parts.append(f"L{r2(b.x)} {r2(b.y)}")
            cur = b
        elif op == "c":
            a, c1, c2, b = it[1], it[2], it[3], it[4]
            if cur is None or abs(cur.x - a.x) > 1e-3 or abs(cur.y - a.y) > 1e-3:
                parts.append(f"M{r2(a.x)} {r2(a.y)}")
            parts.append(f"C{r2(c1.x)} {r2(c1.y)} {r2(c2.x)} {r2(c2.y)} {r2(b.x)} {r2(b.y)}")
            cur = b
        elif op == "re":
            r = it[1]
            parts.append(f"M{r2(r.x0)} {r2(r.y0)}H{r2(r.x1)}V{r2(r.y1)}H{r2(r.x0)}Z")
            cur = None
        elif op == "qu":
            q = it[1]
            parts.append(
                f"M{r2(q.ul.x)} {r2(q.ul.y)}L{r2(q.ur.x)} {r2(q.ur.y)}"
                f"L{r2(q.lr.x)} {r2(q.lr.y)}L{r2(q.ll.x)} {r2(q.ll.y)}Z"
            )
            cur = None
    if dr.get("closePath") and parts and not parts[-1].endswith("Z"):
        parts.append("Z")
    return "".join(parts)


def style_key(dr):
    fill = dr.get("fill") if "f" in dr["type"] else None
    stroke = dr.get("color") if "s" in dr["type"] else None
    width = round(dr.get("width") or 0, 2) if stroke else 0
    dashes = (dr.get("dashes") or "").strip()
    if dashes in ("[] 0", "[]0", "[] 0.0"):
        dashes = ""
    return (
        rgb(fill), rgb(stroke), width,
        bool(dr.get("even_odd")) and fill is not None,
        round(dr.get("fill_opacity") or 1, 2) if fill else 1,
        round(dr.get("stroke_opacity") or 1, 2) if stroke else 1,
        dashes,
        1 if stroke and (dr.get("lineCap") or (0,))[0] == 1 else 0,
    )


def style_attrs(k):
    fill, stroke, width, evenodd, fo, so, dashes, roundcap = k
    a = [f'fill="{fill}"']
    if evenodd:
        a.append('fill-rule="evenodd"')
    if fo != 1:
        a.append(f'fill-opacity="{fo}"')
    if stroke != "none":
        a.append(f'stroke="{stroke}" stroke-width="{width}"')
        if so != 1:
            a.append(f'stroke-opacity="{so}"')
        if roundcap:
            a.append('stroke-linecap="round"')
        m = re.match(r"\[([^\]]*)\]", dashes)
        if m and m.group(1).strip():
            a.append(f'stroke-dasharray="{m.group(1).strip()}"')
    return " ".join(a)


HATCH_PATTERN = (
    '<pattern id="hatch" patternUnits="userSpaceOnUse" width="2.12" height="2.12">'
    '<rect width="2.12" height="2.12" fill="#cedcc9"/>'
    '<rect width="1.06" height="1.06" fill="#88a57a"/>'
    '<rect x="1.06" y="1.06" width="1.06" height="1.06" fill="#fff"/></pattern>'
)


def is_hatch_cell(dr, clusters):
    """A tiny square of the balcony checker hatching (green or white)."""
    r = dr["rect"]
    if dr["type"] != "f" or r.width > 1.4 or r.height > 1.4:
        return False
    if key_color(dr.get("fill")) not in HATCH | {(1.0, 1.0, 1.0)}:
        return False
    return any(c.contains(r) for c in clusters)


def is_leader(dr):
    """Dotted line from an apartment number into its unit (and its end caps)."""
    return (CFG["leader"] is not None and "f" not in dr["type"]
            and key_color(dr.get("color")) == CFG["leader"])


def has_curve(dr):
    return any(it[0] == "c" for it in dr["items"])


def is_box(dr):
    """A rectangle-like path (re / qu / 4-5 line closed shape)."""
    ops = [it[0] for it in dr["items"]]
    return ops in (["re"], ["qu"]) or (set(ops) == {"l"} and 3 <= len(ops) <= 5)


def item_points(dr):
    pts = []
    for it in dr["items"]:
        if it[0] == "l":
            pts += [it[1], it[2]]
        elif it[0] == "c":
            pts += [it[1], it[2], it[3], it[4]]
        elif it[0] == "re":
            r = it[1]
            pts += [r.tl, r.tr, r.br, r.bl]
        elif it[0] == "qu":
            q = it[1]
            pts += [q.ul, q.ur, q.lr, q.ll]
    return pts


def rotated(drs, angle):
    """Proxies of the drawings whose "rect" is the bbox in a frame turned by -angle,
    so shapes drawn at that angle become axis-aligned. Angle 0 returns the originals."""
    if not angle:
        return list(drs)
    m = fitz.Matrix(-angle)
    out = []
    for d in drs:
        pts = [p * m for p in item_points(d)]
        if not pts:
            continue
        r = fitz.Rect(min(p.x for p in pts), min(p.y for p in pts), max(p.x for p in pts), max(p.y for p in pts))
        p = dict(d)
        p["rect"] = r
        p["_orig"] = d
        out.append(p)
    return out


def rot_rect(poly, angle):
    m = fitz.Matrix(-angle)
    pts = [fitz.Point(x, y) * m for x, y in poly]
    return fitz.Rect(min(p.x for p in pts), min(p.y for p in pts), max(p.x for p in pts), max(p.y for p in pts))


def fixture_ids(drs):
    """Built-in fixtures, found in every drawing angle of the plan. Returns ids of the
    original drawings."""
    out = set()
    for ang in CFG["angles"]:
        prox = rotated(drs, ang)
        orig = {id(p): id(p.get("_orig", p)) for p in prox}
        out |= {orig[i] for i in fixture_ids_frame(prox)}
    return out


def fixture_ids_frame(drs):
    """Built-in fixtures that come with the apartment (kitchen counters with sink/hob,
    bath, shower tray, WC, basin, pipe boxing). Returns a set of id(drawing).
    Loose furniture (beds, sofas, tables, chairs, wardrobes) is everything else.
    Sizes are in Garden View points, times U for other drawing scales."""
    G = 8 * U  # grid cell
    small = [d for d in drs if ((d["rect"].width < 14 * U and d["rect"].height < 14 * U)
                                or (min(d["rect"].width, d["rect"].height) < 4.5 * U and max(d["rect"].width, d["rect"].height) < 30 * U))
             and key_color(d.get("fill")) != WALL and not (d["rect"].width < 1.4 and d["rect"].height < 1.4
                                                         and d["type"] == "f") and not is_leader(d)]
    # spatial grid so lookups only check nearby shapes
    grid = {}
    for d in small:
        r = d["rect"]
        for gx in range(int(r.x0 // G), int(r.x1 // G) + 1):
            for gy in range(int(r.y0 // G), int(r.y1 // G) + 1):
                grid.setdefault((gx, gy), []).append(d)

    def near(r):
        seen, out = set(), []
        for gx in range(int((r.x0 - 1 * U) // G), int((r.x1 + 1 * U) // G) + 1):
            for gy in range(int((r.y0 - 1 * U) // G), int((r.y1 + 1 * U) // G) + 1):
                for d in grid.get((gx, gy), ()):
                    if id(d) not in seen:
                        seen.add(id(d))
                        out.append(d)
        return out

    def grow(r, m):
        return r + (-m * U, -m * U, m * U, m * U)

    zones = []
    for d in small:
        r = d["rect"]
        short, long_ = sorted((r.width, r.height))
        if d["type"] == "fs" and has_curve(d) and short < 4 * U and not (long_ > 7 * U and short < 2 * U):
            zones.append(r)  # WC, basin, bath tub (curved white shapes); pillows excluded
        elif d["type"] == "fs" and 2.6 * U < short and long_ < 4 * U and not has_curve(d) and len(d["items"]) <= 4:
            zones.append(r)  # hob
    for d in small:  # kitchen counters: long thin box holding sink / hob line work
        r = d["rect"]
        short, long_ = sorted((r.width, r.height))
        if is_box(d) and 2.9 * U < short < 4.0 * U and long_ >= 2.5 * short:
            inner = sum(1 for e in near(r) if e is not d and e["type"] == "fs" and grow(r, 0.2).contains(e["rect"]))
            if inner >= 2:
                zones.append(r)
        # shower tray / bath drawn as a box with a slightly smaller box inside
        if is_box(d) and 3.3 * U < short < 5 * U and 4 * U < long_ < 10 * U:
            for e in near(r):
                q = e["rect"]
                lo, hi = 0.15 * U, 0.6 * U
                if e is not d and is_box(e) and lo < q.x0 - r.x0 < hi and lo < r.x1 - q.x1 < hi \
                        and lo < q.y0 - r.y0 < hi and lo < r.y1 - q.y1 < hi:
                    zones.append(r)
                    break
    # L-shaped outlines (kitchen counters that turn a corner); too big for the "small" list
    lshapes = []
    for d in drs:
        r = d["rect"]
        ops = [it[0] for it in d["items"]]
        if d["type"] == "fs" and set(ops) == {"l"} and 6 <= len(ops) <= 8 and max(r.width, r.height) < 30 * U \
                and min(r.width, r.height) > 4.5 * U and not is_leader(d):
            pl = max(polygons(d), key=shoelace)
            if shoelace(pl) < 0.6 * r.width * r.height:
                lshapes.append(d)
    # grow each zone to the smallest box that contains it (counter around a hob, vanity around a basin)
    grown = []
    out = set()
    for z in zones:
        best = None
        for d in near(z):
            r = d["rect"]
            if is_box(d) and r != z and grow(r, 0.3).contains(z) and max(r.width, r.height) < 30 * U:
                if min(r.width, r.height) < 4.5 * U and (best is None or r.width * r.height < best.width * best.height):
                    best = r
        if best is None:  # L-shaped kitchen counter around the hob / sink: keep the outline and its line work
            ls = [d for d in lshapes if grow(d["rect"], 0.3).contains(z)]
            if ls:
                d = min(ls, key=lambda d: d["rect"].width * d["rect"].height)
                out.add(id(d))
                best = d["rect"]
        grown.append(fitz.Rect(best) if best else fitz.Rect(z))
    for z in grown:
        zz = grow(z, 0.3)
        for d in near(z):
            if zz.contains(d["rect"]):
                out.add(id(d))
    # thin pipe boxing next to bathroom fixtures
    for d in small:
        r = d["rect"]
        short, long_ = sorted((r.width, r.height))
        if is_box(d) and short < 1.7 * U and 5 * U < long_ < 10 * U and any(
                grow(z, 0.2).intersects(r) for z in grown if abs(z.x0 - r.x0) < 20 * U and abs(z.y0 - r.y0) < 20 * U):
            out.add(id(d))
    return out


def room_text(page, box=None):
    """Room names printed on the plan (small text), as SVG <text> elements."""
    if not CFG["roomText"]:
        return ""
    out = []
    for b in page.get_text("dict")["blocks"]:
        for ln in b.get("lines", []):
            for s in ln["spans"]:
                r = fitz.Rect(s["bbox"])
                t = s["text"].strip()
                if not t or s["size"] > 6 or not in_plan(r) or (box is not None and not r.intersects(box)):
                    continue
                x, y = s["origin"]
                dx, dy = ln["dir"]
                rot = round(math.degrees(math.atan2(dy, dx)), 1)
                tr = f' transform="rotate({r2(rot)} {r2(x)} {r2(y)})"' if rot else ""
                t = t.replace("&", "&amp;").replace("<", "&lt;")
                out.append(f'<text x="{r2(x)}" y="{r2(y)}"{tr}>{t}</text>')
    if not out:
        return ""
    return ('<g class="rooms" font-family="Helvetica, Arial, sans-serif" font-size="2.3" fill="#626160">'
            + "".join(out) + "</g>")


def drawings_to_svg(drs, clusters=(), fixtures=frozenset()):
    """Merge consecutive drawings with the same style into one <path>; keeps paint order.
    Walls (dark fill) get class "w" so the app can tell them apart from the line work.
    Balcony checker cells are replaced by one patterned rect per balcony."""
    out = []
    last = None
    buf = []
    if clusters:
        cells = [d for d in drs if is_hatch_cell(d, clusters)]
        used = [c for c in clusters if any(c.contains(d["rect"]) for d in cells)]
        skip = {id(d) for d in cells}
        first = cells[0] if cells else None
    else:
        used, skip, first = [], set(), None

    def flush():
        if buf:
            if last[-1]:
                cls = "x"  # built-in fixture (kitchen, bathroom): stays visible when faded
            elif last[0] == rgb(WALL) and last[1] == "none":
                cls = "w"  # walls
            elif last[0] in FLOOR_HEX and last[1] == "none":
                cls = "f"  # coloured floor of a unit
            else:
                cls = "d"  # everything else: fixtures, furniture, doors, hatching
            out.append(f'<path class="{cls}" {style_attrs(last[:-1])} d="{"".join(buf)}"/>')

    for dr in drs:
        if dr is first:
            flush()
            buf, last = [], None
            out.append("".join(
                f'<rect class="d" x="{r2(c.x0)}" y="{r2(c.y0)}" width="{r2(c.width)}" height="{r2(c.height)}" fill="url(#hatch)"/>'
                for c in used))
        if id(dr) in skip:
            continue
        d = path_d(dr)
        if not d:
            continue
        k = style_key(dr) + (id(dr) in fixtures,)
        if k != last:
            flush()
            buf = []
            last = k
        buf.append(d)
    flush()
    return "\n".join(out)


def polygons(dr):
    """Polygons (list of (x, y)) of a filled path."""
    out, cur = [], []
    for it in dr["items"]:
        if it[0] == "l":
            a, b = it[1], it[2]
            if cur and (abs(cur[-1][0] - a.x) > 1e-3 or abs(cur[-1][1] - a.y) > 1e-3):
                out.append(cur)
                cur = []
            if not cur:
                cur.append((a.x, a.y))
            cur.append((b.x, b.y))
        elif it[0] == "re":
            r = it[1]
            out.append([(r.x0, r.y0), (r.x1, r.y0), (r.x1, r.y1), (r.x0, r.y1)])
        elif it[0] == "qu":
            q = it[1]
            out.append([(q.ul.x, q.ul.y), (q.ur.x, q.ur.y), (q.lr.x, q.lr.y), (q.ll.x, q.ll.y)])
    if cur:
        out.append(cur)
    cleaned = []
    for pl in out:
        if len(pl) > 2 and abs(pl[0][0] - pl[-1][0]) < 1e-3 and abs(pl[0][1] - pl[-1][1]) < 1e-3:
            pl = pl[:-1]
        cleaned.append(pl)
    return cleaned


def shoelace(pl):
    s = 0.0
    for i in range(len(pl)):
        x1, y1 = pl[i]
        x2, y2 = pl[(i + 1) % len(pl)]
        s += x1 * y2 - x2 * y1
    return abs(s) / 2


def wall_angle(pl):
    """Turn (degrees, SVG rotate() sense) that makes most of the outline's edges horizontal or
    vertical; smallest turn, in (-45, 45]. 0 for units drawn square to the page."""
    hist = {}
    for i in range(len(pl)):
        (x1, y1), (x2, y2) = pl[i - 1], pl[i]
        L = math.hypot(x2 - x1, y2 - y1)
        if L > 1e-6:
            phi = math.degrees(math.atan2(y2 - y1, x2 - x1)) % 90
            hist.setdefault(round(phi) % 90, []).append((phi, L))
    if not hist:
        return 0.0
    k = max(hist, key=lambda b: sum(L for _, L in hist[b]))
    # length-weighted mean of the winning direction (handle the 0/90 wrap)
    vals = [((phi - k + 45) % 90 - 45 + k, L) for b in hist for phi, L in hist[b] if min(abs(b - k), 90 - abs(b - k)) <= 1]
    phi = sum(v * L for v, L in vals) / sum(L for _, L in vals)
    a = (-phi) % 90
    if a > 45:
        a -= 90
    return 0.0 if abs(a) < 1 else round(a, 3)


def turn(x, y, a):
    """Rotate point (x, y) by a degrees, like SVG rotate(a)."""
    c, s = math.cos(math.radians(a)), math.sin(math.radians(a))
    return x * c - y * s, x * s + y * c


def point_in_poly(p, pl):
    x, y = p
    inside = False
    for i in range(len(pl)):
        x1, y1 = pl[i - 1]
        x2, y2 = pl[i]
        if (y1 > y) != (y2 > y) and x < x1 + (y - y1) * (x2 - x1) / (y2 - y1):
            inside = not inside
    return inside


def clip_poly_rect(pl, r):
    """Sutherland-Hodgman: clip polygon pl against axis-aligned rect r (x0, y0, x1, y1)."""
    x0, y0, x1, y1 = r
    edges = [(lambda p: p[0] >= x0, lambda a, b: (x0, a[1] + (b[1] - a[1]) * (x0 - a[0]) / (b[0] - a[0]))),
             (lambda p: p[0] <= x1, lambda a, b: (x1, a[1] + (b[1] - a[1]) * (x1 - a[0]) / (b[0] - a[0]))),
             (lambda p: p[1] >= y0, lambda a, b: (a[0] + (b[0] - a[0]) * (y0 - a[1]) / (b[1] - a[1]), y0)),
             (lambda p: p[1] <= y1, lambda a, b: (a[0] + (b[0] - a[0]) * (y1 - a[1]) / (b[1] - a[1]), y1))]
    out = list(pl)
    for inside, cut in edges:
        inp, out = out, []
        for i in range(len(inp)):
            a, b = inp[i - 1], inp[i]
            if inside(b):
                if not inside(a):
                    out.append(cut(a, b))
                out.append(b)
            elif inside(a):
                out.append(cut(a, b))
        if not out:
            return []
    return out


def balcony_clusters(drs):
    """Connected clusters of the green balcony hatching, as rects."""
    rects = [fitz.Rect(d["rect"]) for d in drs
             if key_color(d.get("fill")) in HATCH and in_plan(d["rect"]) and d["rect"] in PLAN_CLIP]
    rects.sort(key=lambda r: (r.x0, r.y0))
    clusters = []
    for r in rects:
        g = r + (-0.4, -0.4, 0.4, 0.4)
        hit = [c for c in clusters if c.intersects(g)]
        for c in hit:
            clusters.remove(c)
            r = r | c
        clusters.append(fitz.Rect(r))
    # merge until stable
    changed = True
    while changed:
        changed = False
        for i in range(len(clusters)):
            for j in range(i + 1, len(clusters)):
                if clusters[i].intersects(clusters[j] + (-0.4, -0.4, 0.4, 0.4)):
                    clusters[i] |= clusters.pop(j)
                    changed = True
                    break
            if changed:
                break
    return clusters


def point_seg_dist(p, a, b):
    ax, ay = a
    bx, by = b
    px, py = p
    dx, dy = bx - ax, by - ay
    L = dx * dx + dy * dy
    t = 0 if L == 0 else max(0, min(1, ((px - ax) * dx + (py - ay) * dy) / L))
    return math.hypot(px - ax - t * dx, py - ay - t * dy)


def point_poly_dist(p, pl):
    return min(point_seg_dist(p, pl[i], pl[(i + 1) % len(pl)]) for i in range(len(pl)))


def norm_type(t):
    t = t.strip()
    m = re.match(r"(\d)\s*-?\s*Bed", t, re.I)
    return f"{m.group(1)}-Bed" if m else t


def read_table(page):
    """Rows of the apartment table. Columns are found from the header words
    (Name, Apt No, Type, SQ.M, SQ.FT, in any order). A row may list several units
    ("13, 18, 19") with an area range ("49.6 - 50")."""
    x0, y0, x1, y1 = CFG["table"]
    words = page.get_text("words")
    tw = [w for w in words if x0 <= w[0] <= x1 and y0 <= w[1] <= y1]
    heads = {}
    for w in tw:
        t = w[4].lower().rstrip(".")
        for key, pat in (("name", "name"), ("type", "type"), ("no", "apt"), ("m2", "sq.m"), ("ft2", "sq.ft")):
            if t == pat and key not in heads:
                heads[key] = (w[0], w[3])
    cols = sorted((x, k) for k, (x, _) in heads.items())
    head_y = max(y for _, y in heads.values())
    rows = []
    for w in sorted(((w[1] + w[3]) / 2, w[0], w[4]) for w in tw if w[1] > head_y):
        cy, wx, t = w
        if rows and cy - rows[-1][0] < 4:
            rows[-1][1].append((wx, t))
        else:
            rows.append((cy, [(wx, t)]))
    table = {}
    for _, cells in rows:
        col = {}
        for wx, t in sorted(cells):
            k = max((c for c in cols if c[0] <= wx + 2), default=cols[0])[1]
            col.setdefault(k, []).append(t)
        if set(col) != {"name", "type", "no", "m2", "ft2"}:
            continue
        nos = [int(n) for n in re.findall(r"\d+", " ".join(col["no"]))]
        m2 = [float(v) for v in re.findall(r"\d+(?:\.\d+)?", " ".join(col["m2"]))]
        ft2 = [int(v.replace(",", "")) for v in re.findall(r"[\d,]+", " ".join(col["ft2"]))]
        for n in nos:
            table[n] = {
                "name": " ".join(col["name"]), "type": norm_type(" ".join(col["type"])),
                "m2": m2[0], "ft2": ft2[0],
                "range": (len(m2) > 1 or len(nos) > 1),
                "m2Range": [min(m2), max(m2)], "ft2Range": [min(ft2), max(ft2)],
                "shared": [x for x in nos if x != n],
            }
    return table, words


def plan_labels(words):
    labels = {}
    for w in words:
        x0, y0, x1, y1, t = w[:5]
        if t.isdigit() and PLAN_CLIP.contains(fitz.Point(x0, y0)) and in_plan(fitz.Rect(w[:4])) \
                and y1 - y0 >= CFG["labelMinH"]:
            labels[int(t)] = ((x0 + x1) / 2, (y0 + y1) / 2, w)
    return labels


def leader_match(drs, labels, fills):
    """Follow each label's dotted leader line to the unit it points into."""
    segs = []
    for d in drs:
        if is_leader(d) and (d.get("dashes") or "").strip() not in ("", "[] 0"):
            for it in d["items"]:
                if it[0] == "l":
                    segs.append((it[1], it[2]))
    out = {}
    for n, (cx, cy, w) in labels.items():
        lp = fitz.Point(cx, cy)
        best = min(segs, key=lambda s: min(abs(s[0] - lp), abs(s[1] - lp)))
        a, b = best
        far = b if abs(a - lp) < abs(b - lp) else a
        hit = [fi for fi, f in enumerate(fills) if point_in_poly((far.x, far.y), f["poly"])]
        if hit:
            out[hit[0]] = n
    return out


def counter_depth(drs, poly, bbox):
    """Depth (pt) of the kitchen counter that holds the hob, inside this apartment.
    Hob = small near-square white shape (2.6-4 pt). Counter = the smallest stroked
    rectangle/quad around it that is long and thin (long side >= 2.5 x short side).
    Tried in each drawing angle; the angle that fits the unit best wins."""
    frames = sorted(CFG["angles"], key=lambda a: rot_rect(poly, a).width * rot_rect(poly, a).height)
    for ang in frames:
        box = bbox if not ang else rot_rect(poly, ang) + (-0.5, -0.5, 0.5, 0.5)
        res = counter_depth_frame(rotated(drs, ang), box)
        if res:
            return res
    return None


def counter_depth_frame(drs, bbox):
    inside = [d for d in drs if d["rect"] in bbox and d["rect"].width < 40 * U and d["rect"].height < 40 * U]
    hobs = [d["rect"] for d in inside if d["type"] == "fs"
            and 2.6 * U < d["rect"].width < 4.0 * U and 2.6 * U < d["rect"].height < 4.0 * U]
    best = None
    for hob in hobs:
        cands = []
        for d in inside:
            r = d["rect"]
            if not (any(it[0] in ("re", "qu") for it in d["items"]) or is_box(d)):
                continue
            if (r + (-0.3 * U, -0.3 * U, 0.3 * U, 0.3 * U)).contains(hob) and r != hob:
                short, long_ = sorted((r.width, r.height))
                if long_ >= 2.5 * short and 2.5 * U < short < 6 * U:
                    cands.append((r.width * r.height, short, r))
        if cands:
            cands.sort(key=lambda c: c[0])
            area, short, r = cands[0]
            c = {"depthPt": round(short, 3), "counter": [round(v, 2) for v in r], "hob": [round(v, 2) for v in hob]}
            if best is None or area > best["_a"]:
                best = dict(c, _a=area)
    if best:
        best.pop("_a")
    return best


def build(bid):
    cfg = BUILDINGS[bid]
    configure(cfg)
    out_dir = os.path.join(DATA, bid)
    rel = f"data/{bid}"
    doc = fitz.open(os.path.join(ROOT, cfg["pdf"]))
    page = doc[cfg["page"]]
    drs = page.get_drawings()
    table, words = read_table(page)
    labels = plan_labels(words)
    os.makedirs(out_dir, exist_ok=True)
    print(f"== {bid}: {cfg['name']} – {cfg['floor']} ({cfg['pdf']}, page {cfg['page'] + 1})")

    # 1. Coloured apartment fills
    fills = []
    for i, dr in enumerate(drs):
        f = key_color(dr.get("fill"))
        if f in TYPE_BY_FILL and in_plan(dr["rect"]):
            pls = polygons(dr)
            pl = max(pls, key=shoelace)
            fills.append({"draw": i, "typeColor": TYPE_BY_FILL[f], "poly": pl, "area": shoelace(pl), "rect": dr["rect"]})
    # Recessed balconies are drawn on top of some fills; take them out of the floor area.
    balconies = balcony_clusters(drs)
    for f in fills:
        f["gross"] = f["area"]
        f["balconies"] = []
        for b in balconies:
            ov = shoelace(clip_poly_rect(f["poly"], (b.x0, b.y0, b.x1, b.y1)))
            if ov > 0.6 * b.width * b.height:
                f["balconies"].append(b)
                f["area"] -= ov
    print(f"apartment fills: {len(fills)}, table rows: {len(table)}, plan labels: {len(labels)}")

    # 2. Label -> fill
    if CFG["leader"]:
        auto = leader_match(drs, labels, fills)
        how = "leader lines"
    else:
        pairs = sorted(
            (point_poly_dist(labels[n][:2], f["poly"]), fi, n)
            for fi, f in enumerate(fills) for n in labels
        )
        auto, used_f, used_n = {}, set(), set()
        for dist, fi, n in pairs:
            if fi in used_f or n in used_n:
                continue
            auto[fi] = n
            used_f.add(fi)
            used_n.add(n)
        how = "nearest label"
    fixes = cfg["manualFixes"]
    if fixes is None:
        fixes = auto
    fixed = [fi for fi in range(len(fills)) if fixes.get(fi) != auto.get(fi)]
    print(f"auto label match ({how}): {len(fills) - len(fixed)}/{len(fills)} correct; manual fixes for fills {fixed}")
    for fi, f in enumerate(fills):
        f["apt"] = fixes[fi]
    assert len({f["apt"] for f in fills}) == len(fills), "two fills got the same apartment number"

    # 3. Scale from area (units with an area range are left out of the median)
    for f in fills:
        t = table[f["apt"]]
        m2 = sum(t["m2Range"]) / 2 if t["range"] else t["m2"]
        f["scaleArea"] = math.sqrt(m2 / f["area"])  # metres per pt
        if t["type"] != f["typeColor"]:
            print(f"  WARNING apt {f['apt']}: table type {t['type']} but fill colour says {f['typeColor']}")
    exact = [f["scaleArea"] for f in fills if not table[f["apt"]]["range"]]
    global_scale = statistics.median(exact)
    global U
    U = cfg["unit"] if cfg["unit"] != "auto" else REF_M_PER_PT / global_scale

    # 3b. Counter cross-check
    plan_drs = [d for d in drs if in_plan(d["rect"])]
    for f in fills:
        c = counter_depth(plan_drs, f["poly"], f["rect"] + (-0.5, -0.5, 0.5, 0.5))
        f["counter"] = c
        f["scaleCounter"] = COUNTER_DEPTH_M / c["depthPt"] if c else None
    sc = [f["scaleCounter"] for f in fills if f["scaleCounter"]]
    counter_scale = statistics.median(sc) if sc else None
    counter_spread = (max(sc) - min(sc)) / counter_scale if sc else None

    # 4. Apartments JSON + SVGs
    fixtures = fixture_ids(plan_drs)
    print(f"built-in fixture shapes: {len(fixtures)}")
    apartments = []
    for f in sorted(fills, key=lambda f: f["apt"]):
        n, t = f["apt"], table[f["apt"]]
        area_g = f["area"] * global_scale ** 2
        dev_area = f["scaleArea"] / global_scale - 1
        dev_counter = (f["scaleCounter"] / global_scale - 1) if f["scaleCounter"] else None
        flags = []
        if abs(dev_area) > FLAG_TOLERANCE:
            flags.append(f"area scale deviates {dev_area:+.1%} from global")
        if dev_counter is not None and abs(dev_counter) > FLAG_TOLERANCE:
            flags.append(f"counter scale deviates {dev_counter:+.1%} from area scale")
        if f["counter"] is None:
            flags.append("no kitchen counter found")
        if t["range"]:
            # the brochure gives one area range for several units: use the measured area, kept inside the range
            lo, hi = t["m2Range"]
            m2 = round(min(hi, max(lo, area_g)), 1)
            flo, fhi = t["ft2Range"]
            ft2 = int(min(fhi, max(flo, round(m2 * 10.7639))))
        else:
            m2, ft2 = t["m2"], t["ft2"]
        r = f["rect"]
        rec = {
            "apt": n, "name": t["name"], "type": t["type"], "m2": m2, "ft2": ft2,
            "poly": [[round(x, 2), round(y, 2)] for x, y in f["poly"]],
            "bbox": [round(r.x0, 2), round(r.y0, 2), round(r.x1, 2), round(r.y1, 2)],
            "areaPt2": round(f["area"], 2),
            "balconies": [[round(v, 2) for v in b] for b in f["balconies"]],
            "areaAtGlobalScale": round(area_g, 2),
            "scaleArea": round(f["scaleArea"], 5),
            "counterDepthPt": f["counter"]["depthPt"] if f["counter"] else None,
            "counterDepthM": round(f["counter"]["depthPt"] * global_scale, 3) if f["counter"] else None,
            "scaleCounter": round(f["scaleCounter"], 5) if f["scaleCounter"] else None,
            "flags": flags,
            "svg": f"{rel}/apt-{n}.svg",
        }
        rot = wall_angle(f["poly"])
        if rot:
            # drawn at an angle: the app turns the plan by "rot" so the walls are square to the screen;
            # "rbox" is the unit's bbox in that turned frame
            tp = [turn(x, y, rot) for x, y in f["poly"]]
            rb = fitz.Rect(min(p[0] for p in tp), min(p[1] for p in tp), max(p[0] for p in tp), max(p[1] for p in tp))
            rec["rot"] = rot
            rec["rbox"] = [round(rb.x0, 2), round(rb.y0, 2), round(rb.x1, 2), round(rb.y1, 2)]
        if t["range"]:
            rec["m2Range"] = t["m2Range"]
            rec["ft2Range"] = t["ft2Range"]
            rec["sharedWith"] = t["shared"]
        apartments.append(rec)

        # close-up SVG: everything around the unit, neighbours faded with a mask
        m = 7 * U
        if rot:
            # window around the unit, square in the turned frame (a tilted rectangle on the page)
            corners = [turn(x, y, -rot) for x, y in ((rb.x0 - m, rb.y0 - m), (rb.x1 + m, rb.y0 - m),
                                                     (rb.x1 + m, rb.y1 + m), (rb.x0 - m, rb.y1 + m))]
            box = fitz.Rect(min(p[0] for p in corners), min(p[1] for p in corners),
                            max(p[0] for p in corners), max(p[1] for p in corners))
            cpts = " ".join(f"{r2(x)},{r2(y)}" for x, y in corners)
            win = f'<polygon points="{cpts}"'
        else:
            box = fitz.Rect(r.x0 - m, r.y0 - m, r.x1 + m, r.y1 + m)
            win = f'<rect x="{r2(box.x0)}" y="{r2(box.y0)}" width="{r2(box.width)}" height="{r2(box.height)}"'
        sub =[d for d in plan_drs if d["rect"].intersects(box) and not is_leader(d)]
        pts = " ".join(f"{r2(x)},{r2(y)}" for x, y in f["poly"])
        vb = f"{r2(box.x0)} {r2(box.y0)} {r2(box.width)} {r2(box.height)}"
        sw = r2(3.2 * U)
        svg = (
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{vb}" data-apt="{n}">\n'
            f'<defs>{HATCH_PATTERN}<mask id="m{n}" maskUnits="userSpaceOnUse" x="{r2(box.x0)}" y="{r2(box.y0)}" '
            f'width="{r2(box.width)}" height="{r2(box.height)}">'
            f'{win} fill="#404040"/>'
            f'<polygon points="{pts}" fill="#fff" stroke="#fff" stroke-width="{sw}" stroke-linejoin="miter"/></mask>'
            f'<clipPath id="c{n}">{win}/></clipPath></defs>\n'
            f'<g clip-path="url(#c{n})"><g mask="url(#m{n})">\n{drawings_to_svg(sub, balconies, fixtures)}\n'
            + (room_text(page, box) + "\n" if CFG["roomText"] else "") +
            f'</g></g>\n'
            f'<polygon class="outline" points="{pts}" fill="none" stroke="#e4572e" stroke-width="1.6" vector-effect="non-scaling-stroke" stroke-dasharray="7 4" pointer-events="none"/>\n'
            f"</svg>\n"
        )
        with open(os.path.join(out_dir, f"apt-{n}.svg"), "w", encoding="utf-8") as fh:
            fh.write(svg)

    # overview SVG
    ob = fitz.Rect()
    for d in plan_drs:
        ob |= d["rect"]
    ob = ob & PLAN_CLIP
    if CFG["leader"]:  # labels sit at the end of leader lines, away from the plan: keep them in view
        for _, _, w in labels.values():
            ob |= fitz.Rect(w[:4])
    txt = []
    fs = 7 * (U if cfg["unit"] == "auto" else 1)
    for n, (cx, cy, w) in sorted(labels.items()):
        txt.append(f'<text x="{r2(cx)}" y="{r2(w[3] - 2.2 * (fs / 7))}" text-anchor="middle">{n}</text>')
    pad = 4 * (fs / 7)
    vb = f"{r2(ob.x0 - pad)} {r2(ob.y0 - pad)} {r2(ob.width + 2 * pad)} {r2(ob.height + 2 * pad)}"
    with open(os.path.join(out_dir, "overview.svg"), "w", encoding="utf-8") as fh:
        fh.write(
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{vb}">\n'
            f"<defs>{HATCH_PATTERN}</defs>\n{drawings_to_svg(plan_drs, balconies, fixtures)}\n"
            + (room_text(page) + "\n" if CFG["roomText"] else "") +
            f'<g class="labels" font-family="Helvetica, Arial, sans-serif" font-size="{r2(fs)}" fill="#00163d">\n'
            + "\n".join(txt) + "\n</g>\n</svg>\n"
        )

    meta = {
        "id": bid, "name": cfg["name"], "floor": cfg["floor"],
        "source": f"{cfg['pdf']}, page {cfg['page'] + 1} ({cfg['name']} - {cfg['floor']})",
        "disclaimer": "Plans and dimensions are indicative only and subject to change.",
        "units": "Polygons and SVGs use PDF points; multiply by metersPerUnit for metres.",
        "metersPerUnit": round(global_scale, 5),
        "scaleMethod": "median of sqrt(table m2 / floor-fill area) over all apartments"
                       + (" with a single table area" if len(exact) < len(fills) else ""),
        "areaScaleSpread": round((max(exact) - min(exact)) / global_scale, 4),
        "counterCheck": {
            "assumedDepthM": COUNTER_DEPTH_M,
            "found": len(sc),
            "medianScale": round(counter_scale, 5) if counter_scale else None,
            "spread": round(counter_spread, 4) if counter_spread is not None else None,
            "deviationFromAreaScale": round(counter_scale / global_scale - 1, 4) if counter_scale else None,
            "medianDepthAtAreaScaleM": round(COUNTER_DEPTH_M / counter_scale * global_scale, 3) if counter_scale else None,
        },
        "planViewBox": [round(v, 2) for v in map(float, vb.split())],
        "apartments": apartments,
    }
    with open(os.path.join(out_dir, "apartments.json"), "w", encoding="utf-8") as fh:
        json.dump(meta, fh, indent=1)

    # report
    print(f"global scale: {global_scale:.5f} m/pt  (1 m = {1 / global_scale:.2f} pt), shape-size factor {U:.3f}")
    print(f"area-scale spread across apartments: {meta['areaScaleSpread']:.1%}")
    cc = meta["counterCheck"]
    if cc["found"]:
        print(f"counters found: {cc['found']}/{len(fills)}; counter scale {cc['medianScale']} "
              f"({cc['deviationFromAreaScale']:+.1%} vs area scale, spread {cc['spread']:.1%}); "
              f"counters measure {cc['medianDepthAtAreaScaleM']} m deep at area scale")
    print(f"{'apt':>4} {'type':7} {'m2':>6} {'area@g':>7} {'dArea':>7} {'ctr m':>6}  flags")
    for a in apartments:
        print(f"{a['apt']:>4} {a['type']:7} {a['m2']:>6} {a['areaAtGlobalScale']:>7} "
              f"{a['areaAtGlobalScale'] / a['m2'] - 1:>+7.1%} {a['counterDepthM'] or '-':>6}  {'; '.join(a['flags'])}"
              + (f"  [brochure {a['m2Range'][0]}-{a['m2Range'][1]} m2, shared with {a['sharedWith']}]" if "m2Range" in a else ""))
    return {"id": bid, "name": cfg["name"], "floor": cfg["floor"], "source": meta["source"],
            "json": f"{rel}/apartments.json", "overview": f"{rel}/overview.svg"}


def main():
    ids = sys.argv[1:] or list(BUILDINGS)
    index_path = os.path.join(DATA, "buildings.json")
    index = {}
    if os.path.exists(index_path):
        with open(index_path, encoding="utf-8") as fh:
            index = {b["id"]: b for b in json.load(fh)}
    for bid in ids:
        index[bid] = build(bid)
        print()
    with open(index_path, "w", encoding="utf-8") as fh:
        json.dump([index[b] for b in BUILDINGS if b in index], fh, indent=1)


if __name__ == "__main__":
    sys.exit(main())
