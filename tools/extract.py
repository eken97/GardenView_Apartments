"""Extract the Blackrock Villas first-floor plan (brochure PDF page 18) into SVG + JSON.

Usage (from the project root):
    python -I tools/extract.py

Outputs:
    data/overview.svg      the whole first-floor plan (PDF point coordinates)
    data/apt-<n>.svg       one close-up per apartment (neighbours faded via a mask)
    data/apartments.json   table data, floor polygons, scale and cross-check results

How it works
------------
* Each apartment floor is ONE coloured fill in the PDF (blue 2-bed, pink 1-bed,
  yellow 3-bed, green studio). Those fills are the apartment polygons.
* Apartment numbers are labels around the plan edge. They are matched to fills by
  nearest distance; MANUAL_FIXES overrides the result where that guess is wrong.
* Scale: sqrt(table m2 / fill area in pt2) gives metres per PDF point for each
  apartment. All units share one drawing, so the median is used as the global scale.
* Cross-check: kitchen counter depth (rectangle around the hob) vs. 600 mm.
"""
import json
import math
import os
import re
import statistics
import sys

import fitz  # PyMuPDF

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PDF = os.path.join(ROOT, "Blackrock Villas Brochure-3.pdf")
OUT = os.path.join(ROOT, "data")
PAGE = 17  # 0-based (PDF page 18)
PLAN_CLIP = fitz.Rect(100, 135, 480, 775)  # plan region on the page, in pt

TYPE_BY_FILL = {
    (0.69, 0.866, 0.902): "2-Bed",
    (0.969, 0.875, 0.926): "1-Bed",
    (0.997, 0.969, 0.731): "3-Bed",
    (0.735, 0.835, 0.735): "Studio",
}
WALL = (0.0, 0.086, 0.24)
HATCH = {(0.806, 0.864, 0.788), (0.531, 0.648, 0.48)}  # balcony hatching

# Fill index (order of coloured fills on the page) -> apartment number.
# Verified by eye against the rendered plan; used to correct the automatic match.
MANUAL_FIXES = {
    0: 11, 1: 12, 2: 10, 3: 9, 4: 8, 5: 13, 6: 14, 7: 17, 8: 15, 9: 16,
    10: 67, 11: 68, 12: 66, 13: 69, 14: 65, 15: 70, 16: 71, 17: 72, 18: 75,
    19: 61, 20: 62, 21: 63, 22: 64, 23: 74, 24: 73, 25: 150, 26: 151, 27: 149,
    28: 152, 29: 153, 30: 143, 31: 144, 32: 145, 33: 146, 34: 147, 35: 148,
}

COUNTER_DEPTH_M = 0.6
FLAG_TOLERANCE = 0.03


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


FLOOR_HEX = {rgb(c) for c in TYPE_BY_FILL}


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


def has_curve(dr):
    return any(it[0] == "c" for it in dr["items"])


def is_box(dr):
    """A rectangle-like path (re / qu / 4-5 line closed shape)."""
    ops = [it[0] for it in dr["items"]]
    return ops in (["re"], ["qu"]) or (set(ops) == {"l"} and 3 <= len(ops) <= 5)


def fixture_ids(drs):
    """Built-in fixtures that come with the apartment (kitchen counters with sink/hob,
    bath, shower tray, WC, basin, pipe boxing). Returns a set of id(drawing).
    Loose furniture (beds, sofas, tables, chairs, wardrobes) is everything else."""
    small = [d for d in drs if ((d["rect"].width < 14 and d["rect"].height < 14)
                                or (min(d["rect"].width, d["rect"].height) < 4.5 and max(d["rect"].width, d["rect"].height) < 30))
             and key_color(d.get("fill")) != WALL and not (d["rect"].width < 1.4 and d["rect"].height < 1.4
                                                         and d["type"] == "f")]
    # spatial grid (cell 8 pt) so lookups only check nearby shapes
    grid = {}
    for d in small:
        r = d["rect"]
        for gx in range(int(r.x0 // 8), int(r.x1 // 8) + 1):
            for gy in range(int(r.y0 // 8), int(r.y1 // 8) + 1):
                grid.setdefault((gx, gy), []).append(d)

    def near(r):
        seen, out = set(), []
        for gx in range(int((r.x0 - 1) // 8), int((r.x1 + 1) // 8) + 1):
            for gy in range(int((r.y0 - 1) // 8), int((r.y1 + 1) // 8) + 1):
                for d in grid.get((gx, gy), ()):
                    if id(d) not in seen:
                        seen.add(id(d))
                        out.append(d)
        return out
    zones = []
    for d in small:
        r = d["rect"]
        short, long_ = sorted((r.width, r.height))
        if d["type"] == "fs" and has_curve(d) and short < 4 and not (long_ > 7 and short < 2):
            zones.append(r)  # WC, basin, bath tub (curved white shapes); pillows excluded
        elif d["type"] == "fs" and 2.6 < short and long_ < 4 and not has_curve(d) and len(d["items"]) <= 4:
            zones.append(r)  # hob
    for d in small:  # kitchen counters: long thin box holding sink / hob line work
        r = d["rect"]
        short, long_ = sorted((r.width, r.height))
        if is_box(d) and 2.9 < short < 4.0 and long_ >= 2.5 * short:
            inner = sum(1 for e in near(r) if e is not d and e["type"] == "fs" and (r + (-0.2, -0.2, 0.2, 0.2)).contains(e["rect"]))
            if inner >= 2:
                zones.append(r)
        # shower tray / bath drawn as a box with a slightly smaller box inside
        if is_box(d) and 3.3 < short < 5 and 4 < long_ < 10:
            for e in near(r):
                q = e["rect"]
                if e is not d and is_box(e) and 0.15 < q.x0 - r.x0 < 0.6 and 0.15 < r.x1 - q.x1 < 0.6                         and 0.15 < q.y0 - r.y0 < 0.6 and 0.15 < r.y1 - q.y1 < 0.6:
                    zones.append(r)
                    break
    # grow each zone to the smallest box that contains it (counter around a hob, vanity around a basin)
    grown = []
    for z in zones:
        best = None
        for d in near(z):
            r = d["rect"]
            if is_box(d) and r != z and (r + (-0.3, -0.3, 0.3, 0.3)).contains(z) and max(r.width, r.height) < 30:
                if min(r.width, r.height) < 4.5 and (best is None or r.width * r.height < best.width * best.height):
                    best = r
        grown.append(fitz.Rect(best) if best else fitz.Rect(z))
    out = set()
    for z in grown:
        zz = z + (-0.3, -0.3, 0.3, 0.3)
        for d in near(z):
            if zz.contains(d["rect"]):
                out.add(id(d))
    # thin pipe boxing next to bathroom fixtures
    for d in small:
        r = d["rect"]
        short, long_ = sorted((r.width, r.height))
        if is_box(d) and short < 1.7 and 5 < long_ < 10 and any(
                (z + (-0.2, -0.2, 0.2, 0.2)).intersects(r) for z in grown if abs(z.x0 - r.x0) < 20 and abs(z.y0 - r.y0) < 20):
            out.add(id(d))
    return out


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
             if key_color(d.get("fill")) in HATCH and d["rect"].x0 < 480 and d["rect"] in PLAN_CLIP]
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


def read_table(page):
    """Rows of the apartment table: Name | Apt No | Type | SQ.M | SQ.FT."""
    words = page.get_text("words")
    cells_all = sorted(
        ((w[1] + w[3]) / 2, w[0], w[4]) for w in words if w[0] >= 680 and 88 <= w[1] <= 770
    )
    rows = []
    for cy, x0, t in cells_all:  # cluster by row centre (cells in a row differ < 2 pt)
        if rows and cy - rows[-1][0] < 4:
            rows[-1][1].append((x0, t))
        else:
            rows.append((cy, [(x0, t)]))
    table = {}
    for _, cells in rows:
        cells.sort()
        if len(cells) < 5:
            continue
        name, no, typ, m2, ft2 = [c[1] for c in cells[:5]]
        table[int(no)] = {
            "name": name, "type": typ, "m2": float(m2), "ft2": int(ft2.replace(",", "")),
        }
    return table, words


def plan_labels(words):
    labels = {}
    for w in words:
        x0, y0, x1, y1, t = w[:5]
        if t.isdigit() and PLAN_CLIP.contains(fitz.Point(x0, y0)) and x0 < 480:
            labels[int(t)] = ((x0 + x1) / 2, (y0 + y1) / 2, w)
    return labels


def counter_depth(drs, poly, bbox):
    """Depth (pt) of the kitchen counter that holds the hob, inside this apartment.
    Hob = small near-square white shape (2.6-4 pt). Counter = the smallest stroked
    rectangle/quad around it that is long and thin (long side >= 2.5 x short side)."""
    inside = [d for d in drs if d["rect"] in bbox and d["rect"].width < 40 and d["rect"].height < 40]
    hobs = [d["rect"] for d in inside if d["type"] == "fs"
            and 2.6 < d["rect"].width < 4.0 and 2.6 < d["rect"].height < 4.0]
    best = None
    for hob in hobs:
        cands = []
        for d in inside:
            r = d["rect"]
            if not any(it[0] in ("re", "qu") for it in d["items"]):
                continue
            if (r + (-0.3, -0.3, 0.3, 0.3)).contains(hob) and r != hob:
                short, long_ = sorted((r.width, r.height))
                if long_ >= 2.5 * short and 2.5 < short < 6:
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


def main():
    doc = fitz.open(PDF)
    page = doc[PAGE]
    drs = page.get_drawings()
    table, words = read_table(page)
    labels = plan_labels(words)
    os.makedirs(OUT, exist_ok=True)

    # 1. Coloured apartment fills
    fills = []
    for i, dr in enumerate(drs):
        f = key_color(dr.get("fill"))
        if f in TYPE_BY_FILL and dr["rect"].x0 < 480:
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

    # 2. Label -> fill: greedy nearest pairs, then manual fixes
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
    fixed = [fi for fi in range(len(fills)) if MANUAL_FIXES.get(fi) != auto.get(fi)]
    print(f"auto label match: {len(fills) - len(fixed)}/{len(fills)} correct; manual fixes for fills {fixed}")
    for fi, f in enumerate(fills):
        f["apt"] = MANUAL_FIXES[fi]

    # 3. Scale from area
    for f in fills:
        t = table[f["apt"]]
        f["scaleArea"] = math.sqrt(t["m2"] / f["area"])  # metres per pt
        if t["type"] != f["typeColor"]:
            print(f"  WARNING apt {f['apt']}: table type {t['type']} but fill colour says {f['typeColor']}")
    global_scale = statistics.median(f["scaleArea"] for f in fills)

    # 3b. Counter cross-check
    for f in fills:
        c = counter_depth(drs, f["poly"], f["rect"] + (-0.5, -0.5, 0.5, 0.5))
        f["counter"] = c
        f["scaleCounter"] = COUNTER_DEPTH_M / c["depthPt"] if c else None
    sc = [f["scaleCounter"] for f in fills if f["scaleCounter"]]
    counter_scale = statistics.median(sc) if sc else None
    counter_spread = (max(sc) - min(sc)) / counter_scale if sc else None

    # 4. Apartments JSON + SVGs
    plan_drs = [d for d in drs if d["rect"].intersects(PLAN_CLIP) and d["rect"].x0 < 480]
    fixtures = fixture_ids(plan_drs)
    print(f"built-in fixture shapes: {len(fixtures)}")
    apartments = []
    for f in sorted(fills, key=lambda f: f["apt"]):
        n, t = f["apt"], table[f["apt"]]
        dev_area = f["scaleArea"] / global_scale - 1
        dev_counter = (f["scaleCounter"] / global_scale - 1) if f["scaleCounter"] else None
        flags = []
        if abs(dev_area) > FLAG_TOLERANCE:
            flags.append(f"area scale deviates {dev_area:+.1%} from global")
        if dev_counter is not None and abs(dev_counter) > FLAG_TOLERANCE:
            flags.append(f"counter scale deviates {dev_counter:+.1%} from area scale")
        if f["counter"] is None:
            flags.append("no kitchen counter found")
        r = f["rect"]
        apartments.append({
            "apt": n, "name": t["name"], "type": t["type"], "m2": t["m2"], "ft2": t["ft2"],
            "poly": [[round(x, 2), round(y, 2)] for x, y in f["poly"]],
            "bbox": [round(r.x0, 2), round(r.y0, 2), round(r.x1, 2), round(r.y1, 2)],
            "areaPt2": round(f["area"], 2),
            "balconies": [[round(v, 2) for v in b] for b in f["balconies"]],
            "areaAtGlobalScale": round(f["area"] * global_scale ** 2, 2),
            "scaleArea": round(f["scaleArea"], 5),
            "counterDepthPt": f["counter"]["depthPt"] if f["counter"] else None,
            "counterDepthM": round(f["counter"]["depthPt"] * global_scale, 3) if f["counter"] else None,
            "scaleCounter": round(f["scaleCounter"], 5) if f["scaleCounter"] else None,
            "flags": flags,
            "svg": f"data/apt-{n}.svg",
        })

        # close-up SVG: everything around the unit, neighbours faded with a mask
        m = 7
        box = fitz.Rect(r.x0 - m, r.y0 - m, r.x1 + m, r.y1 + m)
        sub = [d for d in plan_drs if d["rect"].intersects(box)]
        pts = " ".join(f"{r2(x)},{r2(y)}" for x, y in f["poly"])
        vb = f"{r2(box.x0)} {r2(box.y0)} {r2(box.width)} {r2(box.height)}"
        svg = (
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{vb}" data-apt="{n}">\n'
            f'<defs>{HATCH_PATTERN}<mask id="m{n}" maskUnits="userSpaceOnUse" x="{r2(box.x0)}" y="{r2(box.y0)}" '
            f'width="{r2(box.width)}" height="{r2(box.height)}">'
            f'<rect x="{r2(box.x0)}" y="{r2(box.y0)}" width="{r2(box.width)}" height="{r2(box.height)}" fill="#404040"/>'
            f'<polygon points="{pts}" fill="#fff" stroke="#fff" stroke-width="3.2" stroke-linejoin="miter"/></mask>'
            f'<clipPath id="c{n}"><rect x="{r2(box.x0)}" y="{r2(box.y0)}" width="{r2(box.width)}" height="{r2(box.height)}"/></clipPath></defs>\n'
            f'<g clip-path="url(#c{n})"><g mask="url(#m{n})">\n{drawings_to_svg(sub, balconies, fixtures)}\n</g></g>\n'
            f'<polygon class="outline" points="{pts}" fill="none" stroke="#e4572e" stroke-width="1.6" vector-effect="non-scaling-stroke" stroke-dasharray="7 4" pointer-events="none"/>\n'
            f"</svg>\n"
        )
        with open(os.path.join(OUT, f"apt-{n}.svg"), "w", encoding="utf-8") as fh:
            fh.write(svg)

    # overview SVG
    ob = fitz.Rect()
    for d in plan_drs:
        ob |= d["rect"]
    ob = ob & PLAN_CLIP
    txt = []
    for n, (cx, cy, w) in sorted(labels.items()):
        txt.append(f'<text x="{r2(cx)}" y="{r2(w[3] - 2.2)}" text-anchor="middle">{n}</text>')
    vb = f"{r2(ob.x0 - 4)} {r2(ob.y0 - 4)} {r2(ob.width + 8)} {r2(ob.height + 8)}"
    with open(os.path.join(OUT, "overview.svg"), "w", encoding="utf-8") as fh:
        fh.write(
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{vb}">\n'
            f"<defs>{HATCH_PATTERN}</defs>\n{drawings_to_svg(plan_drs, balconies, fixtures)}\n"
            f'<g class="labels" font-family="Helvetica, Arial, sans-serif" font-size="7" fill="#00163d">\n'
            + "\n".join(txt) + "\n</g>\n</svg>\n"
        )

    meta = {
        "source": "Blackrock Villas Brochure-3.pdf, page 18 (Garden View - First Floor)",
        "disclaimer": "Plans and dimensions are indicative only and subject to change.",
        "units": "Polygons and SVGs use PDF points; multiply by metersPerUnit for metres.",
        "metersPerUnit": round(global_scale, 5),
        "scaleMethod": "median of sqrt(table m2 / floor-fill area) over all apartments",
        "areaScaleSpread": round((max(f["scaleArea"] for f in fills) - min(f["scaleArea"] for f in fills)) / global_scale, 4),
        "counterCheck": {
            "assumedDepthM": COUNTER_DEPTH_M,
            "found": len(sc),
            "medianScale": round(counter_scale, 5) if counter_scale else None,
            "spread": round(counter_spread, 4) if counter_spread is not None else None,
            "deviationFromAreaScale": round(counter_scale / global_scale - 1, 4) if counter_scale else None,
            "medianDepthAtAreaScaleM": round(COUNTER_DEPTH_M / counter_scale * global_scale, 3) if counter_scale else None,
        },
        "planViewBox": [round(ob.x0 - 4, 2), round(ob.y0 - 4, 2), round(ob.width + 8, 2), round(ob.height + 8, 2)],
        "apartments": apartments,
    }
    with open(os.path.join(OUT, "apartments.json"), "w", encoding="utf-8") as fh:
        json.dump(meta, fh, indent=1)

    # report
    print(f"global scale: {global_scale:.5f} m/pt  (1 m = {1 / global_scale:.2f} pt)")
    print(f"area-scale spread across apartments: {meta['areaScaleSpread']:.1%}")
    cc = meta["counterCheck"]
    print(f"counters found: {cc['found']}/{len(fills)}; counter scale {cc['medianScale']} "
          f"({cc['deviationFromAreaScale']:+.1%} vs area scale, spread {cc['spread']:.1%}); "
          f"counters measure {cc['medianDepthAtAreaScaleM']} m deep at area scale")
    print(f"{'apt':>4} {'type':7} {'m2':>6} {'area@g':>7} {'dArea':>7} {'ctr m':>6}  flags")
    for a in apartments:
        print(f"{a['apt']:>4} {a['type']:7} {a['m2']:>6} {a['areaAtGlobalScale']:>7} "
              f"{a['areaAtGlobalScale'] / a['m2'] - 1:>+7.1%} {a['counterDepthM'] or '-':>6}  {'; '.join(a['flags'])}")


if __name__ == "__main__":
    sys.exit(main())
