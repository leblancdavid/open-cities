# Verification record

## Current target: Godot 4.6.3

Updated the documented engine/download commands to **Godot 4.6.3 Standard**.
Preserved the editor's Godot 4.6 project settings. Reverified using
`4.6.3.stable.official.7d41c59c4`:

* Headless editor import succeeded.
* All **11 Godot integration assertions passed**, including scale/orientation,
  driving around the corner, road support, building collision and reset.
* All **12 Python tests passed**.
* Non-headless OpenGL render-preview test succeeded on the RTX 4070.

The initial verification record below used Godot 4.5.1; the current supported
and documented target is 4.6.3.

## Initial milestone verification

Workspace initially contained only `.git`; no existing project or imagery was
overwritten. Runs used Windows PowerShell, CPython 3.12.10, and Godot
4.5.1.stable.official.f62fdbde1 Standard. Python 3.14 was the system default;
the stale Python launcher entry for 3.12 did not initially resolve. Installing
3.12 with the Python install manager allowed an isolated `.venv`.

## Executed successfully

* Core NumPy 1.26.4 and Pillow 11.3.0 CPython 3.12 Windows binary wheels installed.
* Analytic four-view fixture generated, with noisy depth, calibrated poses,
  opaque-wall masks and synthetic colors. **No AI inference produces this map.**
* Masked backprojection, shared-world plane fitting, orientation, metric
  reference scaling, color sampling, embedded glTF export and provenance saved.
  Fixture building: nominal 14 x 12 x 9 m; fitted height ~8.83 m (98th percentile).
* **12 Python tests passed**: dimensions/right-handed orientation, plane quality,
  glTF binary ranges/alignment, provenance, scale change, unresolved scale,
  pixel-endpoint scaling including resized images, source permission/path
  validation, mask validation, camera validation, missing
  face rejection, and controlled synthetic geometry/color sensitivity.
* Godot headless editor actually imported the generated glTF, without final
  import/script errors. An initial scan also saw upstream Git LFS placeholder
  imagery; `.gdignore` files now exclude offline working/dependency folders.
* **11 Godot integration assertions passed** (`GODOT_SMOKE: 0 failures`):
  PackedScene import, named façade, +Y height, ~14 m width, Z=0 front face,
  driving/steering around corner, collision-free route, grounded car,
  building contact, blocked movement instead of tunneling, and reset.
* Non-headless game launched for 120 frames with OpenGL 3.3 on RTX 4070,
  NVIDIA driver 617.42; no game/runtime errors. This is not a claim of a human
  WASD playtest; driving/collision verification used automated controls inside
  the actual Godot physics loop.
* Rendered a non-headless overview screenshot and inspected it: the two
  flat-color faces, roof, road, car and synthetic-fixture HUD are visible.
  Local preview: `.tools/fixture_preview.png`.

## Not demonstrated

* **Real-photo image-to-mesh and real-photo input sensitivity:** no local
  rights-cleared street photos exist. Supply the capture described in `INPUT.md`.
  Synthetic sensitivity tests are not evidence of real reconstruction quality.
* Recognition of a real street corner, photographic color accuracy, reliable
  real-world scale from noisy model depths, and real-capture plane quality.
* CPU inference, other GPUs, larger batches, automatic segmentation, calibrated
  camera conditioning on a real capture, and a KartaView adapter.

## Executed model/runtime check

DA3-SMALL's pinned real pretrained checkpoint was downloaded and successfully
ran on the four analytic **RGB images**, not on the analytic depth fixture.
The offline rerun also succeeded. The actual pipeline adapter returned depth,
confidence, intrinsics, world-to-camera poses, resized RGB and aligned index
masks, and wrote an independent NPZ under `.tools/model_smoke/`.

* PyTorch **2.8.0+cu128**, torchvision **0.23.0+cu128**, CUDA **12.8**.
* Native PyTorch attention, ray-pose head, no xformers, no CUDA source compilation.
* Batch **4 x 252 x 336**, finite positive depth, correct camera/mask shapes.
* Peak allocated GPU tensors **1,465.34 MiB**; not total driver/process VRAM.
* Exact latest result: `model_smoke_result.json`.
* Tested dependency resolution captured in `config/windows-py312-constraints.txt`.
  MoviePy 1.0.3 and antlr runtime 4.9.3 built pure-Python wheels successfully.
  Upstream metadata still lists intentionally uninstalled full-app dependencies;
  this is a validated inference-only subset, not a complete upstream installation.

This demonstrates pretrained inference and adapter compatibility on Windows,
**not a real location reconstruction**. No model-produced mesh was substituted
for the bundled analytic fixture, and no real-image input-change test is claimed.
