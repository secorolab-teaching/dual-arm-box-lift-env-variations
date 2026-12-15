# dual-arm-box-lift-env-variations

Sampled variations of a dual-arm box-lift scene: two Kinova Gen3 arms (no grippers) on a table,
with one free box at the table centre. You choose which variation points to vary and how many
samples to draw. Each sample becomes a complete scene that `motion-spec` can open.

## Setup

- **Sampling** needs Python 3.11 or newer with `numpy` and `scipy` (`pip install -r requirements.txt`).
- **Viewing** a scene needs a motion-spec workspace, and this repo must sit inside it (anywhere
  under its `src/`). The scenes name their robot and table models workspace-relative
  (`src/mj_kdl_wrapper/assets/...`), and motion-spec finds them by searching upwards from the
  scene file. Source the workspace before you start:

  ```zsh
  source <workspace>/setup-motion-spec.zsh   # also activates the workspace's .venv
  ```

Run every command below from this repo's root.

## Quick start

```zsh
python tools/sample.py --list                          # what can vary
python tools/sample.py --vary box_mass box_size --n 20 # 20 samples -> build/lhs_n20_s7_box_mass-box_size/
cd build/lhs_n20_s7_box_mass-box_size/inst_0003
motion-spec view dual_arm_box.scenex --config robot.toml              # opens the MuJoCo viewer
motion-spec view dual_arm_box.scenex --config robot.toml --headless   # only composes and describes it
```

## Variation points

| Variation point | Parameters | Range (uniform) | Nominal |
|---|---|---|---|
| `arm1_mount` | `arm1_x`, `arm1_y` | x −0.7 to 0.7 m, y −0.5 to 0.5 m | (−0.7, 0) |
| `arm2_mount` | `arm2_x`, `arm2_y` | same | (0.7, 0) |
| `box_size` | `box_l`, `box_w`, `box_h` (full edge lengths) | 0.07 to 0.6 m each | 0.3 × 0.2 × 0.2 m |
| `box_mass` | `box_mass` | 0.2 to 8.9 kg | 0.5 kg |

- **Frame:** mounts are given in the table-top frame, with its origin at the table centre (the
  table is 1.6 m × 1.2 m).
- **Not varied:** anything you do not vary stays at its nominal value. `box_friction` (0.8) has
  no variation file, so it always stays nominal.
- **Mass range:** the two arms together carry 8 kg (2 × 4.0 kg, the Gen3's continuous payload at
  mid-range). About 10 % of uniform draws are heavier than that, on purpose. The `payload_ratio`
  column in `samples.csv` is above 1 for those samples.

Computed for each sample rather than drawn:

- **Arm yaw:** each arm is turned to face the box (`arm1_yaw_deg`, `arm2_yaw_deg`).
- **Box height:** the box rests on the table (`box_z`).
- **Box inertia:** the box is a solid of even density, because that is the only kind the
  simulation builds.

Every sample also meets these constraints:

- **Mounts apart:** the two mounts are at least twice the box's longer base edge apart.
- **Clear of the box:** each arm's base stands at least 6 cm from the box.

## Choosing what to vary and how many samples

```zsh
python tools/sample.py --vary <point or parameter>... --n <samples> [options]
```

| Option | Meaning |
|---|---|
| `--vary` | Variation points (`box_size`), single parameters (`box_l`), or `all`. The order does not matter. |
| `--n` | Number of samples (method `lhs`). |
| `--method` | `lhs` (default), `oat` or `nominal`; see below. |
| `--per-param` | Values per parameter for `oat` (default 5). |
| `--seed` | Random seed for `lhs` (default 7). The same options and seed always give the same samples. |
| `--name` | Output folder `build/<name>/`. By default the name is built from the options. |
| `--save` | Also save the run as `scenario/suites/<name>.toml`, to rerun it with `--suite <name>`. |
| `--suite` | Rerun a saved suite instead of giving options: `lhs_50`, `one_at_a_time`, `nominal`. |
| `--no-instances` | Write only `samples.csv`. |

The methods:

- **`lhs`, Latin hypercube:** draws `--n` samples that vary every chosen parameter at once,
  spread evenly over their ranges. Use it to see how a controller copes across the whole family,
  including combinations such as a large box with far-away arms. If a sample breaks a
  constraint, its arm mounts are redrawn until it holds (if no mount is varied, all of its
  varied parameters are), so box sizes and masses keep their even spread.
- **`oat`, one at a time:** sweeps each chosen parameter alone over `--per-param` evenly spaced
  values, from its low end to its high end, with everything else nominal. It produces
  `per-param × parameters` samples, minus any that break a constraint and any that repeat an
  earlier scene (both are dropped and reported). Use it to find which single parameter breaks
  a controller, and at what value.
- **`nominal`:** the one nominal scene.

Examples:

```zsh
python tools/sample.py --vary box_mass --n 10                       # only the mass varies
python tools/sample.py --vary arm1_mount arm2_mount --n 30 --seed 3 # only where the arms stand
python tools/sample.py --vary all --method oat --per-param 3        # 3-point sweep of each parameter
python tools/sample.py --vary box_l box_mass --n 25 --name my_run --save
python tools/sample.py --suite my_run                                # the same 25 samples again
```

## Output

```
build/<name>/
  samples.csv      one row per instance: its id, every parameter and every derived value
  suite.toml       exactly what was run; copy it into scenario/suites/ to keep it
  inst_0000/       a complete scene: dual_arm_box.scenex (open this), its imports, robot.toml
  inst_0001/ ...
```

- **Rerunning** with the same name replaces `build/<name>/`.
- **Picking an instance:** look through `samples.csv` and open the one you want. For example,
  this lists the five heaviest boxes (`box_mass` is column 9):

  ```zsh
  column -s, -t build/<name>/samples.csv | less -S
  sort -t, -k9 -gr build/<name>/samples.csv | head -5
  ```

- **Start pose:** both arms start folded upright above their bases (`robot.toml`), so no sampled
  mount or box starts in collision.

## Changing the scene

- **Templates:** `scenario/*.scenex` are templates, so don't open them directly. Every `${name}`
  in them is filled from a column of `samples.csv`.
- **After editing `scenario/`:** refill the instances of an existing sample set with
  `python tools/instantiate.py <name>`, or sample again.
- **Changing a range:** edit `low` and `high` in `scenario/variations/<point>.toml`.
- **Adding a variation point:**
  1. Add a file to `scenario/variations/` with one `[[param]]` per parameter (`name`, `unit`,
     `dist = "uniform"`, `low`, `high`).
  2. Give each parameter a value in `[nominal]` in `scenario/scenario.toml`.
  3. Use it as `${name}` in a template.

  For example, adding `box_friction.toml` would make the friction vary.
- **Derived values and constraints:** these are Python expressions in `scenario/scenario.toml`,
  under `[derived]` and `[constraints]`.

## License

[Mozilla Public License 2.0](LICENSE).
