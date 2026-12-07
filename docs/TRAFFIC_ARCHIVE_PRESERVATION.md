# Historical traffic archives through expansion

`archived_traffic_preservation_v1` is a bounded preservation adapter, not traffic
simulation, source-authority merging or a new control-placement stage.
It runs in the generic offline assembler/coordinator with explicit
`--preserve-reviewed`, on both generator-owned and eligible source-backed
static-import parents.

## Keep source roles separate

The active base archive owns geometry generation. A manifest's `traffic_data`
report can point to a separate historical snapshot owning mapped lane/direction
facts and control-node associations.

The adapter requires the report, adjacent source layout and source manifest to
be hashed, licensed, within 64 MiB each and within a complete 100,000-feature
scan. It replays the same mapped-fact and association implementation used by
`tools.city_traffic_data`, rather than duplicating that recipe.

Original matched/missing road IDs, report counts, lane/direction facts, control
tags, horizontal anchors and exported-road memberships must replay. The bounded
preservation check uses 0.0001 m horizontal tolerance; it does not increase the
original enrichment tolerance. Unknown/unlinked controls remain unknown; no
nearest-road association is inferred.

The original report remains immutable and explicitly historical. Its counts do
not pretend to cover added geography. New mapped controls are owned by the
active base archive and accounted for separately.

## Capture carry-over is not a source refresh

A new base capture may include already-owned controls that were absent from the
initial base archive. Preflight recognizes them only by exact archived stable
identity and source evidence (apart from the existing source metadata-only
tags). It records `retained_traffic_controls` and does not misclassify those
unchanged points as new additions inside the protected source area.

Changed evidence, unknown new points in the old area, and moving an archived
control into new geography still require review. No old row is relocated or
overwritten. New road continuations conflicting with the historical snapshot's
mapped facts also block: this adapter never silently chooses an authoritative
source or copies old rules over new geography.

Constrained geometry replay compares every original profile/property field
exactly. Frozen traffic fields covered by the separately validated historical
inventory may be excluded from comparison with the older base-layout recipe.
The original traffic fields are still kept verbatim and checked independently;
roads marked missing in the old traffic report are not reclassified as
archive-backed facts.

## Historical diagnostics

One older lane parser warned when directional counts did not sum to a total
even though both-way lanes were unknown. The current parser preserves that
unknown rather than assuming a missing lane.

The adapter can retain that exact conservative historical warning only when
all other mapped facts exactly replay and the source has the specific
unknown-both-way-lanes pattern. It records affected road IDs and pins their
original fact hashes. It neither removes the warning nor completes the lane
count; arbitrary warning changes remain unsupported.

## Verification and explicit limits

The hashed expansion report carries `traffic_preservation`: archive bindings,
complete counts, original road scope, historical/base control IDs, exact row
hashes and retained diagnostic IDs. Native preservation regenerates it, keeps
all source bytes and original control/road prefixes, and rejects missing or
coherently rehashed forged proofs. Current native inherited-render artifacts
are mandatory even for a parent without separate layers.

Control heights remain frozen baseline data, **not newly verified vertical
support**. No new signs, lights, collision, controllers, legal access, simulation
approval or unrelated finish migration is introduced. Native import, inherited
rendering/collision, ordinary and seam driving, bridge checks when applicable,
matched captures and reviewed selection remain separate requirements.

```powershell
# Generator-owned at-grade fixture with a later traffic archive:
.\.venv\Scripts\python.exe -m tests.export_constrained_expansion_fixture `
  --traffic-archive at-grade --suffix NEW_SUFFIX
# Standalone two-water/two-bridge parent with the same archive contract:
.\.venv\Scripts\python.exe -m tests.export_constrained_expansion_fixture `
  --source-baseline constrained --traffic-archive constrained --suffix OTHER_SUFFIX
```

Both fixtures preserve two linked controls plus one unresolved control, carry
them into the expanded base snapshot and add a separate mapped base control.
No download, paid inference, real-map selection or automatic promotion occurs.
