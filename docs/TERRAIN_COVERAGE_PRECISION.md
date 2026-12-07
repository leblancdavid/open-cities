# Terrain coverage at native storage precision

`native_float32_terrain_coverage_v1` is a read-only whole-inventory assessment
inside constrained expansion, not a mesh-repair stage or a tolerance override.
The shared implementation is `tools.map_terrain_coverage`.

Authored ground collision triangles, water triangles and the declared envelope
are assessed first. Existing strict parents keep their original inventory and
assembly path. If authored coverage fails, a bounded second assessment converts
horizontal coordinates to the same float32 storage used by native Godot
`Vector3` collision points. It does not round, weld, replace or write any
inherited coordinate.

Acceptance requires:

* complete land/water discovery within 500,000 faces; no sampled/partial pass;
* at most 0.0001 m of coordinate conversion displacement;
* the **unchanged 0.001 m²** symmetric-difference and land/water overlap budgets
  at native precision;
* discrepancies localized to existing envelope, shoreline or land-join edges,
  with no more than the original area budget outside the rounding band.

Wider physical holes, overlaps, arbitrary boundary offsets and excessive
coordinate magnitudes remain review cases. Native zero-projected-area face
counts are reported honestly; no inherited face is deleted. Passing this
assessment is not a declaration of zero gaps, structural approval or survey
accuracy.

## Preserve the footprint, not just a passing number

The hashed `constrained_preservation.coverage_precision` report pins original
geometry, complete counts, both measurements and the bounded policy. Native
preservation regenerates the report; a coherently rehashed fabricated proof
still fails.

Expansion reserves the union of authored and native inherited envelopes and
footprints before clipping added ground. It checks appended ground for overlap
in both representations. Expanded **metadata** may retain a bounded native
boundary fringe in its envelope; it may not discard that fringe or shrink real
terrain. No geometry is generated to fill an inherited discrepancy.

The shared clipper omits a newly generated terrain/road sliver when its
horizontal float32 support area is degenerate at the existing 1e-9 cross-product
threshold. A nonzero 3-D normal alone can
otherwise retain a vertical shard that is not a ground surface. This rule
does not filter old collision prefixes or change reviewed assets.

Repeated expansion assesses inherited join boundaries too: an authored
sub-ULP seam can be physically closed after native conversion. Real native
holes still fail the same area budget.

## Pipeline and verification

The generic assembler and resumable coordinator use the same assessment
automatically; no per-city list or exception is installed. Unsupported coverage
appears in assembly preflight with its detailed assessment. This does not adopt
generator ownership, migrate unsupported finish/controller contracts, replace
legacy enclosed roofs or extend constrained sources across a boundary.

```powershell
.\.venv\Scripts\python.exe -m tests.export_constrained_expansion_fixture `
  --archived-support --native-precision --suffix NEW_SUFFIX
```

This exports an invented two-water/two-bridge parent/candidate pair. The source
has a bounded descriptor-rounding difference, but original scenes and collision
arrays stay unchanged. Verify against the exact parent with the usual native
import, inherited-render, bridge, ordinary-drive, seam-drive and matched-camera
gates. Review and selection remain separate.
