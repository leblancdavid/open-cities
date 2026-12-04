"""Write synthetic native-render inputs; never read or select a city package.

Run: python -m tests.export_facade_relief_fixture
"""
from tools.building_templates import generate
from tools.reconstruct import ROOT, export_gltf, write_json


def main():
    output = ROOT / "work/facade_relief_review"
    output.mkdir(parents=True, exist_ok=True)
    building = dict(id="synthetic/relief", height_m=4.5, properties={},
                    footprint=[[0, 0, 0], [12, 0, 0], [12, 0, 8], [0, 0, 8]])
    for family, layout, roof in (("house", "residential", "gable"), ("shop", "shop", "flat")):
        for version in ("before", "after"):
            variant = dict(generator="lowrise", layout=layout, roof=roof)
            if version == "after":
                variant["facade_detail"] = "framed"
            surfaces, report = generate(building, variant, 0)
            export_gltf(surfaces, output / f"{family}_{version}.gltf",
                        batch_prefixes={role+"_": role for role in report["palette"]})
            write_json(output / f"{family}_{version}.json", report)
    print("Synthetic facade comparisons:", output)


if __name__ == "__main__":
    main()
