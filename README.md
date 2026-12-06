# Blackrock Villas – First Floor Planner

A static website (no server, no build) for furnishing the first-floor apartments of
Blackrock Villas: pick a unit on the floor plan, see a close-up drawn to real scale, and
place furniture.

**Plans are indicative only.** The developer's brochure gives no scale and no room sizes, so
sizes are estimated from the brochure floor areas (see *Scale* below).

## Use

```
python -m http.server
```

Open <http://localhost:8000>. On GitHub Pages it works as is (serve the repository root).

- Overview: click a unit (filter by type with the legend).
- Close-up: add furniture from the list, a custom item (rectangle, L-shape, U-shape or
  round, sizes in cm; *Mirror* / `F` flips L-shapes left-right), or *Draw shape* for any
  outline. *Fade brochure furniture* (on by default) lightens the brochure's loose
  furniture; built-in kitchen and bathroom fittings stay clear. Drag to move (5 cm snap, Alt = free), drag the round
  handle to rotate (15° steps, Shift = free), `R` rotate 90°, arrows nudge 1 cm
  (Shift 10 cm), `Ctrl+D` duplicate, `Del` delete. *Measure* shows distances.
- Layouts are saved per apartment in the browser (localStorage). *Export PNG* saves an image.

## Files

| Path | What |
|---|---|
| `index.html`, `style.css`, `app.js` | the web app |
| `data/apartments.json` | 36 units: name, type, m², ft², floor polygon, bbox, scale checks |
| `data/overview.svg`, `data/apt-<n>.svg` | vector drawings taken from the brochure |
| `tools/extract.py` | makes the `data/` files from the brochure PDF |

Rebuild the data (needs PyMuPDF and `Blackrock Villas Brochure-3.pdf` in the root, which is
not in the repository):

```
python -I tools/extract.py
```

## Scale

Every unit's floor is one coloured shape in the PDF. Comparing its area with the
brochure's m² gives metres per PDF unit. Recessed balconies inside the shape are subtracted.
The median over all 36 units is used: **1 m = 5.56 PDF points**. The units agree with each
other within ±2% (33 of 36 within 3% of the table area).

Cross-check with kitchen counters (standard depth 600 mm): 25 counters found, median depth
0.61 m at this scale (‑1.6%). Single counters vary from 0.58 to 0.75 m, so the counters
confirm the scale but are not precise enough to replace it. The drawn double beds come out
at 1.35 m wide, the standard size.

## Rights

The floor plans come from the Blackrock Villas sales brochure (Glenveagh Homes). Check you
may use them before publishing this site publicly.
