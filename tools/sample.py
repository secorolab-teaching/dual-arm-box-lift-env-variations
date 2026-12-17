# SPDX-License-Identifier: MPL-2.0
"""Sample variations of the dual-arm box-lift scene, one instance folder per sample.

    python tools/sample.py --list
    python tools/sample.py --vary box_mass box_l --n 20 [--method lhs] [--seed 7] [--name NAME]
    python tools/sample.py --vary all --method oat --per-param 3
    python tools/sample.py --suite lhs_50

--vary takes variation points (a file in scenario/variations/, e.g. box_size) or single
parameters (e.g. box_l), or `all`; whatever is not varied stays at its nominal value.

Writes build/<name>/samples.csv, build/<name>/suite.toml (what was run, reusable as a suite) and
build/<name>/inst_XXXX/ (the concrete scene files). An earlier build/<name>/ is replaced.

scenario/scenario.toml may state [derived] values and [constraints], both Python expressions over
the parameters and the derived values above them. Every sample written satisfies every constraint.
"""
import argparse
import csv
import json
import math
import shutil
import sys
import tomllib
from pathlib import Path
from string import Template

import numpy as np
from instantiate import instantiate
from scipy.stats import qmc

ROOT = Path(__file__).resolve().parent.parent
SCENARIO = ROOT / "scenario"
BUILD = ROOT / "build"
METHODS = ("lhs", "oat", "nominal")
MAX_REDRAWS = 100_000
# What expressions may use beside the parameters.
EXPR_NAMES = {
    "__builtins__": {}, "abs": abs, "max": max, "min": min, "pi": math.pi,
    "sqrt": math.sqrt, "hypot": math.hypot, "sin": math.sin, "cos": math.cos,
    "atan2": math.atan2, "degrees": math.degrees, "radians": math.radians, "round": round,
}


class UsageError(Exception):
    """A request this scenario cannot serve; the message says what to change."""


def load_scenario() -> dict:
    return tomllib.loads((SCENARIO / "scenario.toml").read_text())


def variation_points(scn: dict) -> dict[str, list[dict]]:
    """Every variation point (a file in scenario/variations/) and its parameters, in file order."""
    points = {}
    for path in sorted((SCENARIO / "variations").glob("*.toml")):
        params = tomllib.loads(path.read_text())["param"]
        for p in params:
            if p["name"] not in scn["nominal"]:
                raise UsageError(f"{path.name}: '{p['name']}' has no value in [nominal]")
            if p["dist"] != "uniform":
                raise UsageError(f"{path.name}: '{p['name']}' has unsupported dist {p['dist']!r}")
        points[path.stem] = params
    return points


def resolve(names: list[str], points: dict[str, list[dict]]) -> list[dict]:
    """The parameters the names stand for, in the order of `points` (so the order the names are
    given in does not change the samples)."""
    by_param = {p["name"]: p for params in points.values() for p in params}
    wanted = set()
    for name in names:
        if name == "all":
            wanted |= set(by_param)
        elif name in points:
            wanted |= {p["name"] for p in points[name]}
        elif name in by_param:
            wanted.add(name)
        else:
            raise UsageError(
                f"'{name}' is no variation point or parameter; choose from: all, "
                f"{', '.join(points)}, {', '.join(by_param)} (see --list)"
            )
    return [p for p in by_param.values() if p["name"] in wanted]


def scale(u: float, p: dict) -> float:
    return p["low"] + u * (p["high"] - p["low"])


def complete(row: dict, scn: dict) -> dict:
    """The row as it is written: values at 6 significant digits, then the derived ones. Adding
    0.0 turns -0.0 into 0.0, so no file gets a "-0"."""
    out = {name: float(f"{value:.6g}") + 0.0 for name, value in row.items()}
    for name, expr in scn.get("derived", {}).items():
        out[name] = float(f"{eval(expr, EXPR_NAMES, out):.6g}") + 0.0
    return out


def broken(row: dict, scn: dict) -> list[str]:
    """The names of the constraints a completed row does not satisfy."""
    return [n for n, expr in scn.get("constraints", {}).items() if not eval(expr, EXPR_NAMES, row)]


def scene_names(scn: dict) -> set[str]:
    """The ${name} placeholders the templated files use."""
    names = set()
    for file in scn["templated"]:
        for match in Template.pattern.finditer((SCENARIO / file).read_text()):
            if name := match.group("named") or match.group("braced"):
                names.add(name)
    return names


def sample_nominal(scn: dict) -> list[dict]:
    row = complete(scn["nominal"], scn)
    if names := broken(row, scn):
        raise UsageError(f"the nominal values break {', '.join(names)}")
    return [row]


def sample_oat(scn: dict, params: list[dict], per_param: int) -> list[dict]:
    """Each parameter alone over `per_param` evenly spaced values, the others at nominal.

    A sample that gives the same scene as an earlier one is dropped: a parameter at its nominal
    value, or one that changes nothing while another stays nominal (a load's position, with no
    load), would otherwise fill the set with copies. Scenes compare by the values the templated
    files use, since nothing else reaches them."""
    used = sorted(scene_names(scn))
    rows, seen = [], set()
    for p in params:
        copies = 0
        for u in np.linspace(0, 1, per_param) if per_param > 1 else [0.5]:
            row = complete({**scn["nominal"], p["name"]: scale(float(u), p)}, scn)
            if names := broken(row, scn):
                print(f"dropped {p['name']} = {row[p['name']]:.6g}: breaks {', '.join(names)}")
                continue
            scene = tuple(row.get(name) for name in used)
            if scene in seen:
                copies += 1
                continue
            seen.add(scene)
            rows.append(row)
        if copies:
            print(f"dropped {copies} {p['name']} sample(s): the same scene as an earlier sample")
    return rows


def sample_lhs(
    scn: dict, params: list[dict], redrawn: list[dict], n: int, seed: int
) -> list[dict]:
    """A Latin hypercube over `params`; a sample that breaks a constraint has `redrawn` drawn
    again, uniformly, until it holds."""
    rng = np.random.default_rng(seed)
    unit = qmc.LatinHypercube(d=len(params), seed=seed).random(n)
    rows, n_redrawn = [], 0
    for i, r in enumerate(unit):
        values = {**scn["nominal"], **{p["name"]: scale(float(x), p) for p, x in zip(params, r)}}
        row = complete(values, scn)
        tries = 0
        while names := broken(row, scn):
            if tries == MAX_REDRAWS:
                raise UsageError(
                    f"sample {i} still breaks {', '.join(names)} after {tries} redraws of "
                    f"{', '.join(p['name'] for p in redrawn)}; vary more, or other, parameters"
                )
            values.update({p["name"]: scale(rng.random(), p) for p in redrawn})
            row = complete(values, scn)
            tries += 1
        n_redrawn += tries > 0
        rows.append(row)
    if n_redrawn:
        names = ", ".join(p["name"] for p in redrawn)
        print(f"redrew {names} in {n_redrawn} of {n} samples to meet the constraints")
    return rows


def suite_toml(method: str, vary: list[str], n, seed, per_param) -> str:
    lines = [f'method = "{method}"', f"vary = {json.dumps(vary)}"]  # a JSON list is TOML too
    if method == "lhs":
        lines += [f"n = {n}", f"seed = {seed}"]
    elif method == "oat":
        lines.append(f"per_param = {per_param}")
    return "\n".join(lines) + "\n"


def run(method: str, vary: list[str], n, seed, per_param, name: str, build: bool) -> Path:
    scn = load_scenario()
    points = variation_points(scn)
    params = resolve(vary, points)
    if method == "nominal":
        if params:
            raise UsageError("method 'nominal' varies nothing; leave out --vary")
        rows = sample_nominal(scn)
    elif not params:
        raise UsageError(f"method '{method}' needs something to vary: give --vary (see --list)")
    elif method == "oat":
        if per_param is None or per_param < 1:
            raise UsageError("method 'oat' needs --per-param of at least 1")
        rows = sample_oat(scn, params, per_param)
    else:
        if n is None or n < 1:
            raise UsageError("method 'lhs' needs --n, the number of samples, of at least 1")
        preferred = {p["name"] for p in resolve(scn["sampling"]["resample"], points)}
        redrawn = [p for p in params if p["name"] in preferred] or params
        rows = sample_lhs(scn, params, redrawn, n, seed)
    if not rows:
        raise UsageError("every sample broke a constraint; nothing written")

    out = BUILD / name
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    columns = [*scn["nominal"], *scn.get("derived", {})]
    with open(out / "samples.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["id", *columns])
        for i, r in enumerate(rows):
            w.writerow([f"inst_{i:04d}", *(f"{r[c]:.6g}" for c in columns)])
    (out / "suite.toml").write_text(suite_toml(method, vary, n, seed, per_param))
    varied = ", ".join(p["name"] for p in params) or "nothing"
    print(f"{len(rows)} samples varying {varied} -> {out / 'samples.csv'}")
    if build:
        print(f"{instantiate(name)} instances -> {out}/inst_XXXX/")
    return out


def print_list() -> None:
    scn = load_scenario()
    points = variation_points(scn)
    print("Variation points (give a point or a single parameter to --vary):")
    for point, params in points.items():
        for i, p in enumerate(params):
            label = point if i == 0 else ""
            rng = f"{p['low']:g} .. {p['high']:g}"
            print(
                f"  {label:<12} {p['name']:<9} [{p.get('unit', '-')}]  uniform {rng:<14}"
                f" nominal {scn['nominal'][p['name']]:g}"
            )
    varied = {p["name"] for params in points.values() for p in params}
    fixed = [f"{k} = {v:g}" for k, v in scn["nominal"].items() if k not in varied]
    if fixed:
        print(f"Always nominal: {', '.join(fixed)}")
    print(f"Derived per sample: {', '.join(scn.get('derived', {}))}")
    print("Constraints every sample meets:")
    for name, expr in scn.get("constraints", {}).items():
        print(f"  {name}: {expr}")
    suites = sorted(p.stem for p in (SCENARIO / "suites").glob("*.toml"))
    print(f"Suites (--suite): {', '.join(suites)}")


def main(argv: list[str]) -> None:
    ap = argparse.ArgumentParser(
        description="Sample variations of the dual-arm box-lift scene.",
        epilog="Example: python tools/sample.py --vary box_mass box_size --n 20",
    )
    ap.add_argument("--list", action="store_true", help="show the variation points and exit")
    ap.add_argument("--suite", help="run a saved suite: scenario/suites/<SUITE>.toml")
    ap.add_argument("--vary", nargs="+", metavar="POINT", help="variation points or parameters")
    ap.add_argument("--method", choices=METHODS, default="lhs", help="default: lhs")
    ap.add_argument("--n", type=int, help="number of samples (lhs)")
    ap.add_argument("--seed", type=int, default=7, help="random seed (lhs), default: 7")
    ap.add_argument("--per-param", type=int, default=5, help="values per parameter (oat)")
    ap.add_argument("--name", help="output folder build/<NAME>; default: built from the options")
    ap.add_argument("--save", action="store_true", help="also save the run as a suite")
    ap.add_argument("--no-instances", action="store_true", help="write only samples.csv")
    args = ap.parse_args(argv)

    if args.list:
        print_list()
        return
    if args.suite:
        if args.vary or args.n is not None or args.save:
            raise UsageError("--suite takes its settings from the suite file; drop --vary/--n/--save")
        path = SCENARIO / "suites" / f"{args.suite}.toml"
        if not path.exists():
            raise UsageError(f"no suite {path.relative_to(ROOT)} (see --list)")
        cfg = tomllib.loads(path.read_text())
        method, vary = cfg["method"], cfg.get("vary", [])
        n, seed, per_param = cfg.get("n"), cfg.get("seed", 7), cfg.get("per_param", 5)
        name = args.name or args.suite
    else:
        method, vary = args.method, args.vary or []
        n, seed, per_param = args.n, args.seed, args.per_param
        tag = "-".join(vary)
        default = {
            "lhs": f"lhs_n{n}_s{seed}_{tag}",
            "oat": f"oat_k{per_param}_{tag}",
            "nominal": "nominal",
        }[method]
        name = args.name or default
    if name in ("", ".", "..") or Path(name).name != name:
        raise UsageError(f"--name '{name}' must be a plain folder name, without '/'")

    out = run(method, vary, n, seed, per_param, name, build=not args.no_instances)

    if args.save:
        suite = SCENARIO / "suites" / f"{name}.toml"
        if suite.exists():
            raise UsageError(f"{suite.relative_to(ROOT)} exists; pick another --name")
        shutil.copy(out / "suite.toml", suite)
        print(f"saved as suite '{name}' -> {suite.relative_to(ROOT)}")


if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    except UsageError as e:
        sys.exit(f"error: {e}")
