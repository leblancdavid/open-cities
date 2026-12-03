# Model selection and Windows compatibility

Evaluated Depth Anything 3 first from its upstream README, package metadata,
model card, API implementation and attention implementation.

* Selected **`depth-anything/DA3-SMALL`**, checkpoint revision
  `e08cab65ca0ec38e7826075418411ab90cab4da3`.
  Its specific model card declares **Apache-2.0**. Supports multi-view relative
  depth, camera poses and pose conditioning. Not a metric-depth checkpoint.
* Upstream lists Small as ~0.08B parameters; Hugging Face's stored tensor metadata
  reports 34,299,463 F32 parameters (~137 MB weights). These are upstream numbers,
  not a guaranteed peak-memory requirement.
* The larger Large/Giant/Nested checkpoints have **CC BY-NC 4.0** model licenses.
  Do not silently replace Small with those for a commercially usable project.
  Apache model licensing does not grant rights to input imagery.
* Upstream source revision:
  `3d835ec1a5802d64a8b8b15f817a1ab54809bfe4`.
  Python requirement is `>=3.9, <=3.13`; this project targets CPython **3.12 x64**,
  not the machine's default Python 3.14.
* Upstream's full install includes xformers, open3d and other export/UI packages.
  The inspected attention code uses PyTorch scaled-dot-product attention without
  xformers. This milestone uses a minimal **inference-only** dependency set and
  installs upstream with `--no-deps`. No upstream source modifications.
  Gaussian rendering/gsplat is not installed; its import warning is expected.
  Do not use this environment for upstream Gradio, Gaussian or COLMAP workflows.
* Target GPU: local NVIDIA RTX 4070, 12,282 MiB, driver 617.42.
  PyTorch 2.8.0 / torchvision 0.23.0 CUDA 12.8 have Windows CPython 3.12 wheels.
  The NVIDIA driver, not a local CUDA compiler toolkit, is needed for these wheels.
* Upstream does not publish a Windows support guarantee or a fixed minimum VRAM
  requirement for this exact checkpoint/input count. Limit the initial batch to
  4–10 photos at `process_res: 336`. Runtime smoke results, if present in
  `model_smoke_result.json`, are measurements for **four synthetic images only**,
  not a promise about a full street capture. On OOM reduce views/resolution.
  CPU inference has not been validated.

The actual Windows/CUDA test succeeded: four synthetic views, 336-pixel longest
side (252 x 336 processed), native PyTorch attention, ray-pose head, about
1,465 MiB peak allocated GPU memory on this RTX 4070. See the JSON record for
the exact latest run. That is allocated tensor memory, not total process VRAM.

Generation defaults to cached checkpoint files only. `--allow-download` is an
explicit opt-in to the initial Hugging Face checkpoint download. The photos stay
local; no image-upload service is used. `tools.model_smoke` runs model inference
on synthetic images as a compatibility test and never exports the playable map.
The map currently supplied is an analytic geometry fixture.

Sources checked:

* https://github.com/ByteDance-Seed/Depth-Anything-3
* https://github.com/ByteDance-Seed/Depth-Anything-3/blob/3d835ec1a5802d64a8b8b15f817a1ab54809bfe4/pyproject.toml
* https://huggingface.co/depth-anything/DA3-SMALL/tree/e08cab65ca0ec38e7826075418411ab90cab4da3
* https://huggingface.co/api/models/depth-anything/DA3-SMALL
