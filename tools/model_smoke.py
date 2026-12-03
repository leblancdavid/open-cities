"""Runtime-only DA3 test on SYNTHETIC images. Does not export a reconstruction."""
import argparse
import json
from pathlib import Path
import time

import numpy as np

from tools.reconstruct import ROOT, infer, load_manifest, read_json, write_json


def main():
    import torch

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixture", type=Path, default=Path("work/fixture"))
    parser.add_argument("--allow-download", action="store_true")
    args = parser.parse_args()
    cfg = read_json(ROOT / "config/corner.json")
    torch.cuda.reset_peak_memory_stats()
    start = time.perf_counter()
    manifest = load_manifest(args.fixture)
    if manifest["source_type"] != "synthetic_fixture":
        raise ValueError("This test is explicitly synthetic; use reconstruct for real captures.")
    output = ROOT / ".tools/model_smoke"
    output.mkdir(parents=True, exist_ok=True)
    arrays, provenance = infer(args.fixture, manifest, cfg, output, args.allow_download)
    count = len(manifest["images"])
    assert arrays["depth"].shape[0] == count
    assert arrays["extrinsics"].shape == (count, 3, 4)
    assert arrays["intrinsics"].shape == (count, 3, 3)
    assert np.isfinite(arrays["extrinsics"]).all()
    assert np.isfinite(arrays["intrinsics"]).all()
    assert arrays["confidence"].shape == arrays["depth"].shape
    assert np.isfinite(arrays["depth"]).all() and (arrays["depth"] > 0).all()
    assert arrays["labels"].shape == arrays["depth"].shape
    assert set(np.unique(arrays["labels"])) == {0, 1, 2, 3}
    assert arrays["rgb"].shape == (*arrays["depth"].shape, 3)
    report = dict(kind="MODEL_RUNTIME_SMOKE_ON_SYNTHETIC_IMAGES_NOT_REAL_RECONSTRUCTION",
                  checkpoint=cfg["model"], revision=cfg["model_revision"],
                  torch=torch.__version__, cuda=torch.version.cuda,
                  gpu=torch.cuda.get_device_name(), depth_shape=list(arrays["depth"].shape),
                  process_res=cfg["process_res"], use_ray_pose=True,
                  elapsed_seconds=time.perf_counter() - start,
                  peak_allocated_mib=torch.cuda.max_memory_allocated() / 1024**2,
                  finite_positive_depth=True, adapter_mask_contract_passed=True,
                  inference_provenance=provenance)
    write_json(ROOT / "docs/model_smoke_result.json", report)
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
