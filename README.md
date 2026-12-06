# Blackrock Villas – First Floor Planner

A static website (no server, no build) for furnishing the first-floor apartments of
Blackrock Villas, in two buildings: **Garden View** (36 units) and **Convent View**
(15 units, Phase 1). Pick a unit on either floor plan, see a close-up drawn to real
scale, and place furniture.

**Plans are indicative only.** The developer's brochure gives no scale and no room sizes, so
sizes are estimated from the brochure floor areas (see *Scale* below).

## Use

```
python -m http.server
```

Open <http://localhost:8000>. On GitHub Pages it works as is (serve the repository root).

- Overview: both plans side by side (stacked on narrow screens). Click a unit in either
  plan or in the list, which is grouped by building (filter by type with the legend).
  Links look like `#gv-12` / `#cv-12`; old `#apt-12` links open Garden View 12.
- Close-up: add furniture from the list, a custom item (rectangle, L-shape, U-shape or
  round, sizes in cm; *Mirror* / `F` flips L-shapes left-right), or *Draw shape* for any
  outline. *Fade brochure furniture* (on by default) lightens the brochure's loose
  furniture; built-in kitchen and bathroom fittings stay clear. Drag to move (5 cm snap, Alt = free), drag the round
  handle to rotate (15° steps, Shift = free), `R` rotate 90°, arrows nudge 1 cm
  (Shift 10 cm), `Ctrl+D` duplicate, `Del` delete. *Measure* shows distances.
- Layouts are saved per building and apartment in the browser (localStorage). Layouts saved
  before Convent View was added are moved to Garden View automatically. *Export PNG* saves an image.

## Files

| Path | What |
|---|---|
| `index.html`, `style.css`, `app.js` | the web app |
| `data/buildings.json` | the buildings shown on the start page |
| `data/<b>/apartments.json` | per building (`gv`, `cv`): name, type, m², ft², floor polygon, bbox, scale checks |
| `data/<b>/overview.svg`, `data/<b>/apt-<n>.svg` | vector drawings taken from the brochure |
| `tools/extract.py` | makes the `data/` files from the brochure PDFs (settings per building in `BUILDINGS`) |

Rebuild the data (needs PyMuPDF and the brochures in the root, which are not in the
repository): `Blackrock Villas Brochure-3.pdf` (Garden View, page 18) and
`Blackrock_Villas_Brochure_phase1.pdf` (Convent View, page 18).

```
python -I tools/extract.py        # both buildings
python -I tools/extract.py cv     # one building
```

## Scale

Each building has its own drawing scale. Every unit's floor is one coloured shape in the PDF. Comparing its area with the
brochure's m² gives metres per PDF unit. Recessed balconies inside the shape are subtracted.
Garden View: the median over all 36 units is used, **1 m = 5.56 PDF points**. The units agree with each
other within ±2% (33 of 36 within 3% of the table area).

Cross-check with kitchen counters (standard depth 600 mm): 25 counters found, median depth
0.61 m at this scale (‑1.6%). Single counters vary from 0.58 to 0.75 m, so the counters
confirm the scale but are not precise enough to replace it. The drawn double beds come out
at 1.35 m wide, the standard size.

Convent View: **1 m = 13.45 PDF points**, the median over the 10 units that have their own
area in the brochure table. The units agree within ±2% of each other. Units 8, 9 and 13, 18,
19 share one area range in the table (38.4–38.9 m² and 49.6–50 m²); for them the app shows
the measured area, kept inside that range, marked "≈". Kitchen counters: 7 found, median
0.60 m deep at this scale (+0.2%). One wing is drawn at 55°; fixtures and counters there are
found by turning the drawing before the shape tests. In the planner the units of that wing (12–19) are
turned about 35° so their walls line up with the screen; layouts saved before that are moved
along with them. Unit numbers are matched to floors by
following the dotted leader lines (15/15). Room names from the brochure are kept on the plan.

## Rights

The floor plans come from the Blackrock Villas sales brochures (Glenveagh Homes). Check you
may use them before publishing this site publicly.
