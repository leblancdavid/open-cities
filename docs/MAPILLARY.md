# Mapillary coverage discovery (metadata only)

**Authenticated Reno metadata discovery succeeded.** It returned 2,000 real image
metadata records, hitting the response cap. This confirms nearby imagery records,
not exhaustive coverage, visible façades, overlap or approved processing rights.
The selected eight images have since been downloaded for private local review,
but have not been reconstructed or used to change the playable scene.

No new dependencies are needed beyond `requirements.txt`. Python 3.12 on Windows
was used to test planning, ranking, cache replay and mocked HTTP behavior.

## Current live result

* One metadata-only GET succeeded against the official API, with the documented
  fields and header authentication.
* All 2,000 returned records normalized successfully. The result is marked
  potentially truncated; no paging URLs were followed.
* 28 existing OSM buildings have metadata-based review groups, not visually
  confirmed façade coverage.
* First shortlist: **Reno Masonic Lodge #13**, OSM way **386061225**,
  **40 West 1st Street**. An eight-frame **perspective** sequence dated
  **2022-03-30**, about **34.6 m** baseline, has matching **1920 x 1080**
  dimensions and EXIF orientation 1. No panorama rectification is indicated by
  the initial metadata. Subsequent image review found substantial lens distortion,
  despite the `perspective` label; this is not an undistorted pinhole capture.
* Newer panoramic candidates also exist but require rectification for the
  current pinhole-style reconstruction workflow.
* Local outputs: `work/mapillary_reno/metadata.json`, `discovery.json`, `review.md`
  and `first_building_review.json`. Keep the full discovery cache local pending
  review. A nonsecret summary is in
  [mapillary_live_discovery_result.json](mapillary_live_discovery_result.json).
* Literal and URL-encoded credential leakage checks passed for the saved
  discovery files. The token was not printed or exported.
* Existing verified map/mesh/gameplay hashes remain unchanged.

## Follow-up: actual pixels reviewed, reconstruction blocked

`tools.mapillary_capture` now provides a bounded **2–8-image private review
download**, using official image-ID metadata and `thumb_2048_url`. It does not
turn the metadata shortlist into a reconstruction manifest or approve processing.
It requires `--allow-network`, the local token, a new/empty folder, consistent
creator/sequence metadata and a non-panoramic perspective label.

```powershell
.\.venv\Scripts\python.exe -m tools.mapillary_capture --selection work\mapillary_reno\first_building_review.json --output work\mapillary_lodge_review_new --allow-network
```

The current eight images are already saved privately in
`work/mapillary_lodge_review/`, with `review_capture.json`, `ATTRIBUTION.md` and
`contact_sheet.jpg`. Their contributor is **marker_geo**. The license basis is
the ordinary-user-imagery default **CC BY-SA 4.0** in Terms 3(b), corroborated by
[Mapillary's licensing help](https://help.mapillary.com/hc/en-us/articles/115001770409-CC-BY-SA-license-for-open-data).
No organization was reported for these images. This is a documented basis for
local review, **not an independently verified per-image license** or clearance of
all third-party rights. Special-dataset exceptions remain possible. Do not publish
images or derived game assets without reviewing the applicable attribution,
share-alike, service and third-party-rights obligations.

Actual inspection found:

* Overlapping portions of the Masonic Building/Brüka Theatre street-facing wall,
  not a verified pair of adjacent exterior façades.
* Rooflines/upper building extents outside the frame; vehicles obscure early views,
  with trees and poles in later views.
* Strong curvature/lens distortion in architectural lines and the curb.
  API camera parameters include radial coefficients near `k1=-0.32`, `k2=0.085`.
  `perspective` does **not** mean distortion-free. These require validated
  undistortion, not panorama reprojection or blind pinhole backprojection.

**Decision: do not run the corner reconstruction pipeline on this raw set.**
No semantic masks, measured metric scale or calibrated/rectified capture exists.
No DA3 inference, mesh generation or map replacement has been performed on these
images. `permission_to_process` remains false.
Verification summary: [mapillary_image_review_result.json](mapillary_image_review_result.json).

Next: validate camera-model undistortion, then select views showing the actual
corner and roofline (potentially a different capture sequence). Only then prepare
occluder-excluding masks and an explicit local-processing rights record.

**Subsequent experiment:** the user authorized a private offline undistortion
trial. Three metadata-corrected frames now show visibly reduced curvature;
one curb-trace RMS improved from 8.964 to 2.991 pixels. This is encouraging,
not full camera-calibration validation or reconstruction approval.
See [UNDISTORTION.md](UNDISTORTION.md) for outputs, exact commands, intrinsics,
remaining coverage issues and the limited processing scope. The earlier
source capture's processing flags remain unchanged.

**Further follow-up:** a separately authorized, offline **two-view DA3 depth
feasibility trial** has now run on corrected images. This is real pretrained
inference, not fixture output, but not calibrated or game-ready reconstruction.
Focal estimates disagree with rectification metadata by 24–36%; there is no
independent metric scale or verified pose/alignment. See
[FACADE_DEPTH.md](FACADE_DEPTH.md). Source gates remain unchanged; only the limited
private inference experiment was authorized. No mesh/map replacement occurred.

**Geometry follow-up:** [FEATURE_POSE.md](FEATURE_POSE.md) records independent
feature matching on corrected photos. The original depth pair had insufficient
static matches; a closer pair has a plausible metadata-conditioned relative
pose, but focal alternatives remain ambiguous. No new imagery requests or model
runs were made; all pose estimates remain arbitrary-scale and unapproved for
game integration.

API credentials are sent only to `graph.mapillary.com`, never to image CDNs.
CDN URLs must be HTTPS under `.fbcdn.net` or `.fbsbx.com`; redirects are refused.
Signed URLs are used in memory and never copied to saved reports. Downloads are
bounded to 16 MiB/image, 12 million decoded pixels/image, 30 seconds/request, no
retries. Partial failed runs remain marked incomplete and cannot be overwritten.
The output stays ignored under `work/`; no pixels are added to Git.

The original assistant process had not inherited the newly saved Windows
environment variable. The successful request loaded only that named User/Machine
variable into a short-lived discovery subprocess; its process copy was then
removed. The saved Windows variable was not deleted.

## 1. Offline plan for the current Reno loop

```powershell
.\.venv\Scripts\python.exe -m tools.mapillary_discover --plan --output work\mapillary_plan
```

This reads `generated/map.json` and `generated/enrichment_targets.json`, selects
buildings within 50 m of the reference loop, and plans a bounded metadata query.
The current scene selects **28 buildings**. It writes only `query_plan.json`,
with `PLANNED_NOT_QUERIED` and `coverage_known: false`, not an empty coverage
report that could be mistaken for a real search.

All output folders must be new/empty. Use a different folder to rerun a command;
the adapter never overwrites an existing cache or the generated map.

## 2. Configure a token locally and query metadata

Register an application and obtain a **client access token** at:
https://www.mapillary.com/dashboard/developers

Review the developer/commercial-use terms for the intended application.
Use a client token, **not a client secret**, account password or unrelated Meta
credential. Do not paste the token into chat or commit it. `.env` files are
ignored as a precaution, but this adapter does **not** load `.env` files.

Run these together in your own PowerShell session, from the project root:

```powershell
$secureToken = Read-Host "Mapillary client access token" -AsSecureString
$credential = [PSCredential]::new("mapillary", $secureToken)
try {
    $env:MAPILLARY_ACCESS_TOKEN = $credential.GetNetworkCredential().Password
    $Output = "work\mapillary_reno_" + (Get-Date -Format "yyyyMMdd_HHmmss")
    .\.venv\Scripts\python.exe -m tools.mapillary_discover --allow-network --output $Output
} finally {
    Remove-Item Env:\MAPILLARY_ACCESS_TOKEN -ErrorAction SilentlyContinue
    Remove-Variable credential, secureToken -ErrorAction SilentlyContinue
}
```

The secret is entered at a masked prompt rather than embedded in command history.
The environment variable is plaintext process-local state, not an encrypted
vault; use a trusted machine. Setting it in a separate terminal will not update
an already-running assistant process. Running the query in that same PowerShell
session avoids needing to share the token with the assistant.

If you saved a **Windows User environment variable**, open a new terminal or
fully restart OpenCode. To load it into an already-open PowerShell session
without displaying it:

```powershell
$env:MAPILLARY_ACCESS_TOKEN = [Environment]::GetEnvironmentVariable("MAPILLARY_ACCESS_TOKEN", "User")
[bool]$env:MAPILLARY_ACCESS_TOKEN
```

Use `"Machine"` instead of `"User"` only if you set a Machine variable.
Then run the metadata command with a new output folder. Removing the process
copy via `Remove-Item Env:\MAPILLARY_ACCESS_TOKEN` does not delete the saved
User/Machine setting.

Live mode sends **one GET** to `https://graph.mapillary.com/images`, authenticated
using `Authorization: OAuth …`. The token is never a query parameter.
The request asks only for image metadata—no thumbnails, pixels or point clouds.
Requests use a 30-second timeout and an 8 MiB response cap by default.

The bbox must be smaller than 0.01 degrees square (Mapillary's current constraint)
and no more than 1 km in either dimension (our additional milestone limit).
`request_limit` is capped at the API's 2,000 images.

Redirects are blocked to avoid forwarding authentication. Paging URLs and raw
error bodies are not logged or cached. HTTP errors, connection errors and API
error payloads yield safe diagnostics. There are no automatic retries.

The current API documentation says bbox pagination is not generally supported
without a creator filter. This adapter **does not follow pagination**. A full
response limit or any paging indicator marks `truncation_suspected: true`.
An empty result means no metadata in that response, not proof that the area has
no imagery. This is not a city-wide crawler or an exhaustive coverage inventory.

## 3. Review the results

Files under the chosen output folder:

* `metadata.json`: allowlisted, sanitized metadata with IDs, locations, capture
  times, contributors, sequence IDs, headings, quality and projection hints.
* `discovery.json`: candidates grouped under the existing stable OSM building
  IDs, scoring details, flags and suggested groups for **manual review**.
* `review.md`: a concise top-10-building review list and links to the actual
  Mapillary image pages (never links carrying API tokens).
* `query_plan.json`: the query parameters/scope, without credentials.

The query does not download previews. Open source links manually on Mapillary
to check whether opaque walls, both façades, the base and roofline are visible.
Do not infer visibility from location markers alone.

Ranking considers distance to the actual footprint, rough heading toward the
building, and available quality metadata. It favors short subsets with:

* The same sequence and contributor.
* Several capture-time-ordered views, small time/spatial gaps, and actual
  position changes rather than multiple views from one stationary location.
* A useful baseline and camera-to-building bearing spread.

These are **metadata heuristics**, not proof of overlap, original sequence
adjacency, accurate poses, two visible façades, or unoccluded wall pixels.
Computed Mapillary locations are preferred where present but can still be wrong.
No Mapillary heading is converted into a calibrated DA3/Godot camera pose.

Panoramas/fisheye images are flagged for perspective rectification before the
existing DA3 pipeline; a raw 360° panorama must not be treated as a pinhole photo.
Missing camera, contributor, heading or quality metadata remains unknown/flagged.
All thresholds are editable in `config/mapillary.json`.

You can narrow a new query to one known building:

```powershell
.\.venv\Scripts\python.exe -m tools.mapillary_discover --allow-network --building-id "osm/way/220514175" --output work\mapillary_one_building
```

That command needs the token configured in the same process, as above.

## 4. Rights are a separate review gate

The current documented image metadata API has no per-image license field.
The adapter does not invent one. It preserves any unverified reported license
from an imported cache separately, and always emits:

```json
{"license": null, "rights_status": "NOT_REVIEWED", "permission_to_process": false}
```

Mapillary's terms generally put ordinary user imagery under CC BY-SA unless
otherwise specified; special datasets can have different terms. Check the actual
source, attribution requirements, service terms and intended redistribution of
derived game assets. Register the app properly and do not re-identify/unblur
people or license plates. Metadata caches are not a blanket license grant.
Keep real discovery outputs local until their reuse/distribution terms are clear.

**Not implemented here:** general approved-image ingestion, blanket approval of
processing rights, panorama reprojection, automatic segmentation, calibrated
map/photo alignment or
façade/material replacement. A recommended building is a review suggestion,
not permission to process its imagery.

## Offline replay and fixture verification

Rerank a sanitized cache without a token or network:

```powershell
.\.venv\Scripts\python.exe -m tools.mapillary_discover --input work\mapillary_reno\metadata.json --output work\mapillary_reranked
```

Raw cached `{"data": [...]}` API responses are also accepted, but raw pages,
signed URLs, unknown fields and any credentials are not copied into outputs.
Imported metadata is explicitly labeled user-supplied/cached, not a live query.
Truncation warnings survive sanitized cache replay.

An entirely **synthetic** API-shaped fixture is supplied for an end-to-end local
test. It is an invented building near an arbitrary `[0,0]` origin, not Reno
coverage. No photo pixels or real Mapillary IDs/contributors are present:

```powershell
.\.venv\Scripts\python.exe -m tools.mapillary_discover --input examples\mapillary_fixture\metadata.json --fixture --map examples\mapillary_fixture\map.json --targets examples\mapillary_fixture\targets.json --output work\mapillary_fixture_demo
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

Synthetic inputs require both an explicit marker and `--fixture`. Their output
is labeled `SYNTHETIC_DISCOVERY_FIXTURE_NOT_REAL_COVERAGE`, with no live image
links. Live API queries are refused for synthetic maps.

The discovery tool does not overwrite `generated/enrichment_targets.json`,
`generated/map.json`, meshes, collision or gameplay. Regenerating the OSM map
does not erase discovery caches under `work/`, but moving/changing footprints
requires a fresh ranking/visual alignment check.

## References checked

* API fields, header authentication, bbox limits and pagination:
  https://www.mapillary.com/developer/api-documentation
* App registration, licensing, developer and commercial-use requirements:
  https://www.mapillary.com/terms
* Token dashboard: https://www.mapillary.com/dashboard/developers
