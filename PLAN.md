# Blackrock Villas – First Floor Planner (PLAN)

## Goal
Static website on GitHub Pages (no server, no build). The user picks an apartment from the first-floor plan, sees a close-up drawn to real scale, and furnishes it.

## Source
- File: `Blackrock Villas Brochure-3.pdf` (in this folder). Use **PDF page 18** (0-based index 17), titled "BLACKROCK VILLAS – GARDEN VIEW – First Floor".
- (`1st Floor.pdf` is empty, 0 bytes. Ignore it.)
- Page size: 1190.55 x 841.89 pt. The plan is on the left half (about x 240–670 px at 110 dpi, y 210–1150).
- The page is **vector**: about 19,742 drawing objects, no raster images. Export as SVG is possible.
- Python 3.14 and PyMuPDF (`fitz`) 1.28 are installed. `pdftoppm` is NOT installed. Run Python with `-I`.

## Data on the page
- 34 apartments: 8–17, 61–75, 143–153. Apartment numbers are text labels placed around the plan edge (not inside the units).
- A table lists, for each apartment: Name, Apt No, Type, SQ.M, SQ.FT (text is extractable with `page.get_text()`).
- Unit types and colors: 1-Bed pink, 2-Bed blue, 3-Bed yellow, Studio green.
- Sample areas: apt 8 = 48.4 m2 (Drake, 1-bed), apt 14 = 96.9 m2 (Kingfisher, 3-bed), apt 144 = 38 m2 (Wren, studio).
- **No scale and no printed room dimensions.** The brochure says: "Plans and dimensions are indicative only".

## Decisions (agreed with user)
- Auto-crop each apartment from the vector data. Fix by hand where needed.
- Furniture tool: drag, rotate, delete. Save in the browser (localStorage). Export PNG.
- Standard furniture set (beds, sofas, tables, chairs, wardrobes, kitchen units, bath items) with real sizes. Plus a custom polygon/rectangle tool where the user enters the size.

## Steps
1. `tools/extract.py` (PyMuPDF): read page 18 drawings and labels. Group walls and fills by apartment. Use the label positions as seeds. Export `data/overview.svg` and `data/apt-<n>.svg`.
2. Scale from area: for each apartment, compare the floor-fill area (PDF units) with the table area (m2). This gives meters per unit. Write `data/apartments.json` (number, name, type, m2, ft2, scale, bbox).
2b. **Scale cross-check (user idea):** kitchen counters are drawn in every apartment. Standard counter depth = 600 mm. Measure the counter depth in PDF units. scale = 0.6 m / depth. Compare with the area-based scale. If they differ by more than about 3%, flag the apartment for manual review. All plans share one drawing, so one global scale is expected. Use the counter scale as the master if it is consistent.
3. Web app (plain HTML/JS/SVG): `index.html`, `app.js`, `style.css`.
   - Overview: clickable apartments, colored by type.
   - Close-up: scaled SVG, grid, scale bar.
   - Furniture: drag, rotate, delete. Custom polygon item.
   - Save per apartment in localStorage. Export PNG.
4. Disclaimer on the page: "Plans are indicative only".
5. Publish: `git init`, push to GitHub, enable GitHub Pages.

## Verification
- Render the overview and 3 sample apartments (1-bed, 2-bed, 3-bed) in the browser pane.
- Check each polygon's computed area against the table (within about 3%).
- Test drag, rotate, save, reload, and PNG export.
- Local test: `python -m http.server`.

## Risks
- Auto-crop may merge or split shapes at shared walls. Mitigation: label seeds, then manual fixes.
- Scale accuracy is about 2–3% (area-based). The counter check should improve it.
- Brochure content belongs to Glenveagh Homes. Check usage rights before a public publish.

## Phase 2: Convent View (added 2026-12-06)
- Source: `Blackrock_Villas_Brochure_phase1.pdf`, PDF page 18, "Convent View – First Floor": 15 units (5–19).
- Differences: black walls, other fill colours, ~2.4x larger drawing (shape thresholds scaled), one wing at 55°,
  labels with dotted leader lines (used for matching), table rows with several units and an area range.
- Decisions (agreed with user): both plans side by side on the start page; units labelled "Convent View · Apt 12";
  layouts saved per building (`gv-apt-<n>`, `cv-apt-<n>`); old Garden View layouts migrated.
- Data now per building in `data/gv/` and `data/cv/`, listed in `data/buildings.json`.
