# Synthetic Mapillary-shaped metadata fixture

These files contain **invented** IDs, contributors, camera positions and capture
times, plus one invented building near an arbitrary `[0,0]` map origin.
They are not real Mapillary content or coverage of any real place.
No photograph pixels exist and synthetic IDs never generate live image links.

Fixture data: **CC0-1.0**. Mapillary references identify the API schema being
tested, not the source or license of these made-up records.

```powershell
.\.venv\Scripts\python.exe -m tools.mapillary_discover --input examples\mapillary_fixture\metadata.json --fixture --map examples\mapillary_fixture\map.json --targets examples\mapillary_fixture\targets.json --output work\mapillary_fixture_demo
```

Expected: 8 normalized records; one building with two metadata-coherent review
groups (4 west-side and 3 front-side candidates). The panorama is marked as
requiring rectification. Every candidate remains unapproved for processing.
This tests code paths, not actual overlap, wall visibility, licensing or geometry.
