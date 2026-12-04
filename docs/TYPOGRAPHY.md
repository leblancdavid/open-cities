# Readable sign and UI typography

The hand-drawn monoline alphabet is replaced by bundled, unmodified Barlow
fonts from The Barlow Project, under **SIL Open Font License 1.1**.
See `assets/fonts/README.md` and `assets/fonts/OFL.txt`.

* **Barlow Regular:** shared HUD, city information, controls and attribution.
* **Barlow Semi Condensed SemiBold:** HUD heading and physical sign lettering.

Physical lettering now has real curved outlines, consistent weight,
proportional widths, kerning and modest tracking. Counters/holes are preserved.
Labels are centered by their visible outlines and uniformly scaled, if needed,
to fit existing boards without squeezing the font horizontally.

## Local update

Selected package: `cities/reno_typography_v1/`, based on
`cities/reno_riverfront_grounding_v4/`. Six visual assets / ten labels are updated:

* Street-name blades and civic/parking plaques.
* STOP lettering.
* MARKET, OFFICES and RESIDENCES entrance labels.

Only the letter primitives change. Sign wording, boards, poles, backing panels,
mounting positions, doors, canopies and all other detail geometry remain intact.
Riverfront planting, paving, buildings, traffic-signal state and collision are
preserved. Earlier packages remain untouched.

## Shared implementation

`tools/sign_lettering.py` reads the real TrueType outlines with **fontTools**,
flattens curves offline, preserves glyph holes, and exports the existing capped
mesh format. Pillow supplies font advances/kerning. The offline dependency is
pinned in `requirements.txt`; gameplay does not run Python or download fonts.

`tools/city_typography.py` updates supported existing lettering layers in a
new package. It measures existing board widths, rewrites only named letter
primitives, preserves layer transforms and updates the associated reports.
All inherited files are retained byte-identically. The new assets include
font attribution, the OFL text and the source font SHA256.

```powershell
.\.venv\Scripts\python.exe -m tools.city_typography `
  --city cities\my_city\city.json --output cities\my_typography_city
```

Existing/nonseparate outputs and repeat typography passes are rejected.
Future wayfinding, intersection and building-detail generation uses the same
font and includes its credit/license automatically.

`game/ui_theme.tres` supplies the UI font through the project theme. The HUD
heading explicitly uses the semibold face. The HUD remains hidden by default;
**H** shows it.

## Verification

* **325 Python tests pass**, including seven typography tests covering real
  outlines, proportional metrics, fit, preserved non-letter geometry, placement,
  all three supported sign types, licensing and repeat/output safeguards.
* Existing glyph topology and two-sided readability tests pass with the font.
* Godot UI smoke confirms every label resolves to Barlow, including accented
  credit text and punctuation; a rendered HUD capture was reviewed.
* Final package passes Godot integration and the full 705.71 m driven loop:
  all four bridge sections, zero airborne/off-road frames, no loop failures.
* All **127 inherited assets** and **29 non-letter meshes** inside updated
  assemblies remain unchanged. All 50 building colliders remain.

Local evidence: `work/typography_v1/` contains identical-camera sign comparisons,
`comparison.jpg`, a rendered HUD under `ui/`, test logs and preservation results.
