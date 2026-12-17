# SPDX-License-Identifier: MPL-2.0
"""Run the motion specification on sampled scenes, one after another.

    python tools/run.py nominal                       # the nominal scene, with the viewer
    python tools/run.py lhs_100 0042                  # one scene of build/lhs_100/
    python tools/run.py lhs_100 0003 0042 0077        # several
    python tools/run.py lhs_100 --headless --quiet    # all of them, one line each
    python tools/run.py lhs_100 0042 --view           # only look at the scene
    python tools/run.py nominal -- --rtf 1            # options after -- go to `motion-spec run`

First it refills the sample set's scenes from the template (as tools/instantiate.py does), so an
edit to scenario/ reaches them; the sampled values in samples.csv stay as they are.

The motion specification imports its scene as scene/dual_arm_box.scenex, through the link
scene/ next to it. For each scene this points the link there and runs `motion-spec run`; at the
end it puts the link back. Ends with one line per scene: the last FSM state it reached.
"""
import argparse
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

from instantiate import instantiate

ROOT = Path(__file__).resolve().parent.parent
BUILD = ROOT / "build"
ROBMOT = ROOT / "motion_specification" / "box_lift.robmot"
# The controller prints "[fsm] state   <IRI of the state>" on every state change.
FSM_STATE = re.compile(r"\[fsm\] state\s+\S*?([^/#\s]+)\s*$")
FSM_END = re.compile(r"\bend\s*:\s*<([^>]+)>")


def scenes(name: str, picks: list[str]) -> list[Path]:
    """The instance folders to run: those picked (0042, 42 or inst_0042), else all of them."""
    folder = BUILD / name
    if not folder.is_dir():
        sys.exit(f"error: no build/{name}/; draw it first with tools/sample.py")
    if not picks:
        found = sorted(folder.glob("inst_*"))
        if not found:
            sys.exit(f"error: build/{name}/ holds no scenes")
        return found
    out = []
    for pick in picks:
        try:
            inst = folder / (pick if pick.startswith("inst_") else f"inst_{int(pick):04d}")
        except ValueError:
            sys.exit(f"error: '{pick}' is not a scene number such as 0042")
        if not inst.is_dir():
            sys.exit(f"error: no build/{name}/{inst.name}/")
        out.append(inst)
    return out


def point(link: Path, target: str) -> None:
    """Point `link` at `target`, replacing what it pointed at."""
    if link.exists() and not link.is_symlink():
        sys.exit(f"error: {link.relative_to(ROOT)} is not a link; move it away first")
    tmp = link.with_name(link.name + ".tmp")
    tmp.unlink(missing_ok=True)
    tmp.symlink_to(target)
    tmp.replace(link)


def end_state(robmot: Path) -> str | None:
    """The end state named in the FSM next to the motion specification, if there is one."""
    for fsm in robmot.parent.glob("*.fsm"):
        match = FSM_END.search(fsm.read_text())
        if match:
            return match.group(1).split(".")[-1]
    return None


def stream(cmd: list[str], quiet: bool) -> tuple[int, str | None]:
    """Run `cmd`, echoing its output unless `quiet`; its exit code and last FSM state."""
    last = None
    with subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True) as proc:
        for line in proc.stdout:
            if not quiet:
                sys.stdout.write(line)
            match = FSM_STATE.search(line)
            if match:
                last = match.group(1)
    return proc.returncode, last


def main() -> int:
    argv = sys.argv[1:]
    passed = argv[argv.index("--") + 1 :] if "--" in argv else []
    argv = argv[: argv.index("--")] if "--" in argv else argv

    ap = argparse.ArgumentParser(
        description="Run the motion specification on sampled scenes, one after another.",
        epilog="Options after -- go to `motion-spec run` (or `motion-spec view`) unchanged.",
    )
    ap.add_argument("name", help="sample set: a folder in build/, e.g. nominal or lhs_100")
    ap.add_argument("scene", nargs="*", help="scene numbers, e.g. 0042; default: all")
    ap.add_argument("--headless", action="store_true", help="run without the viewer")
    ap.add_argument("--steps", type=int, default=20000,
                    help="headless only: stop each run after this many 1 ms steps (default 20000)")
    ap.add_argument("--quiet", action="store_true", help="print only one line per scene")
    ap.add_argument("--view", action="store_true", help="only open the scenes, run nothing")
    ap.add_argument("--robmot", type=Path, default=ROBMOT,
                    help="motion specification to run (default: motion_specification/box_lift.robmot)")
    args = ap.parse_args(argv)

    if shutil.which("motion-spec") is None:
        sys.exit("error: no motion-spec on PATH; source ws/setup-motion-spec.zsh first")
    if not (BUILD / args.name).is_dir():
        sys.exit(f"error: no build/{args.name}/; draw it first with tools/sample.py")
    instantiate(args.name)
    todo = scenes(args.name, args.scene)

    if args.view:
        for inst in todo:
            cmd = ["motion-spec", "view", *(["--headless"] if args.headless else []), *passed,
                   str(inst / "dual_arm_box.scenex"), "--config", str(ROOT / "scenario" / "robot.toml")]
            if subprocess.run(cmd, check=False).returncode != 0:
                return 1
        return 0

    robmot = args.robmot.resolve()
    link = robmot.parent / "scene"
    before = os.readlink(link) if link.is_symlink() else None
    end = end_state(robmot)
    results = []
    try:
        for i, inst in enumerate(todo, 1):
            print(f"=== [{i}/{len(todo)}] build/{args.name}/{inst.name}", flush=True)
            point(link, os.path.relpath(inst, link.parent))
            cmd = ["motion-spec", "run", "--name", f"{args.name}_{inst.name}"]
            if args.headless:
                cmd += ["--headless", "--steps", str(args.steps)]
            cmd += [*passed, str(robmot)]
            code, last = stream(cmd, args.quiet)
            results.append((inst, code, last))
            if args.quiet:
                print(f"    {last or '-'}" + ("" if code == 0 else f"  (exit {code})"), flush=True)
    except KeyboardInterrupt:
        print("\ninterrupted")
    finally:
        if before is not None:
            point(link, before)

    width = max(len("scene"), *(len(f"build/{args.name}/{inst.name}") for inst, _, _ in results))
    print(f"\n{'scene':<{width}}  {'last FSM state':<16} result")
    for inst, code, last in results:
        if code != 0:
            result = f"failed (exit {code})"
        elif end is None:
            result = "-"
        else:
            result = "reached end" if last == end else "did not reach end"
        print(f"{f'build/{args.name}/{inst.name}':<{width}}  {last or '-':<16} {result}")
    if end is not None:
        done = sum(1 for _, code, last in results if code == 0 and last == end)
        print(f"{done} of {len(results)} reached {end}")
    return 0 if all(code == 0 for _, code, _ in results) else 1


if __name__ == "__main__":
    sys.exit(main())
