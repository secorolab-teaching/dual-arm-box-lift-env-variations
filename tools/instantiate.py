# SPDX-License-Identifier: MPL-2.0
"""Fill the scene templates from build/<name>/samples.csv -> build/<name>/inst_XXXX/.

sample.py runs this itself. Run it alone after editing a file in scenario/, to refresh the
instances of a sample set without drawing new samples:

    python tools/instantiate.py <name>
"""
import csv
import os
import shutil
import sys
import tomllib
from pathlib import Path
from string import Template

ROOT = Path(__file__).resolve().parent.parent
SCENARIO = ROOT / "scenario"


def instantiate(name: str) -> int:
    scn = tomllib.loads((SCENARIO / "scenario.toml").read_text())
    out = ROOT / "build" / name
    samples = out / "samples.csv"
    if not samples.exists():
        sys.exit(f"error: no {samples.relative_to(ROOT)}; run tools/sample.py first")
    # Instances left from an earlier, larger sample set would otherwise stay next to the new ones.
    for old in out.glob("inst_*"):
        shutil.rmtree(old)
    count = 0
    with open(samples) as f:
        for row in csv.DictReader(f):
            inst = out / row.pop("id")
            inst.mkdir()
            for file in scn["templated"]:
                try:
                    text = Template((SCENARIO / file).read_text()).substitute(row)
                except KeyError as missing:
                    sys.exit(f"error: {file} uses ${{{missing.args[0]}}}, which no column gives")
                (inst / file).write_text(text)
            # A link, not a copy: an import through it resolves the same whether the instance is
            # opened here or through motion_specification/scene.
            for file in scn.get("linked", []):
                (inst / file).symlink_to(os.path.relpath(SCENARIO / file, inst))
            count += 1
    return count


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    print(instantiate(sys.argv[1]), "instances")
