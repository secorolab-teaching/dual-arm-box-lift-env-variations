# dual-arm-box-lift-env-variations

The scenario involves two Kinova Gen3 arms without grippers mounted on a table to lift a box. `tools/sample.py` draws variations of
this scene, which includes where the arms are mounted, the box's size and mass. This is used to investigate whether a single set of motion specifications could work for all these variations.

## Setup

1. Set up a motion-spec workspace `ws` by following the
   [motion-spec setup guide](https://secoro.uni-bremen.de/motion-spec/setup.html).

2. Clone this repo into the workspace's `src/` and install its two Python packages. It must sit
   inside the workspace: the scenes load the arm and table models from `ws/src/mj_kdl_wrapper/`.

   ```zsh
   git clone https://github.com/secorolab-teaching/dual-arm-box-lift-env-variations.git ws/src/dual-arm-box-lift-env-variations
   pip install -r ws/src/dual-arm-box-lift-env-variations/requirements.txt
   ```

3. In every new shell, source the workspace and go to this repo. Run any of the following commands from here.

   ```zsh
   source ws/setup-motion-spec.zsh          # or .bash
   cd ws/src/dual-arm-box-lift-env-variations
   ```

## 1. Draw samples

```zsh
python tools/sample.py --list                                    # to view what can vary, and the saved suites
python tools/sample.py --vary all --n 100 --name lhs_100         # 100 samples, everything varied
python tools/sample.py --vary all --method oat --name oat_all    # each parameter one at a time
python tools/sample.py --suite nominal                           # the one nominal scene
```

Each sample becomes a scene folder `build/<name>/inst_XXXX/`, and `build/<name>/samples.csv` lists
every sample's values, one row per instance. A scene folder holds one file of its own,
`dual_arm_box.scenex`: where the two arms are mounted on the table, the box (size, mass, inertia,
friction), and the MuJoCo models of the arms and the table.

Two files are the same for every scene, so they exist only in `scenario/`:
`dual_arm_box.scene` (what the scene contains: the box, the table and the agents `arm1` and
`arm2`), which each scene folder only links to, and `robot.toml` (the joint configuration each
arm starts in).

The nominal scene is already drawn in `build/nominal/`.

Three ways to sample:

| Method | What it does | Use it to |
|---|---|---|
| `lhs` (default) | Latin hypercube sampling: `--n` samples, all chosen parameters varied at once and spread evenly over their ranges. | test across the whole family |
| `oat` | One at a time: each parameter swept alone over `--per-param` values (default 5), the rest nominal. | find which parameter breaks your controller, and at what value |
| `nominal` | The one scene with nothing varied. | develop |

- `--vary` takes variation points (`box_size`), single parameters (`box_l`) or `all`.
- `--n` sets the number of samples for `lhs`, and `--per-param` the values per parameter for
  `oat`, e.g. `--method oat --per-param 3`.
- `--seed` (default 7): the same options and seed always give the same samples.
- `--save` saves the options as a suite in `scenario/suites/<name>.toml`. `--suite <name>` redraws
  exactly the same samples. The repo comes with the suites `lhs_50`, `one_at_a_time` and `nominal`.
- A suite file takes the same options as keys (`method`, `vary`, `n`, `seed`, `per_param`), so you
  can also write or edit one by hand:

  ```toml
  method = "oat"
  vary = ["box_size", "box_mass"]
  per_param = 3
  ```

## 2. Run your motion specification

Write your motion specification in `motion_specification/box_lift.robmot` and `box_lift.fsm`.
The template there holds both arms still.

The task is to carry the box to the frame `<world_tree.table.box_goal>`, which every scene sets
(see [The goal](#the-goal)). The template already declares where the box is (`pose-box-base1`) and
where it should go (`pose-goal-base1`), both relative to arm1's base: motion-spec computes poses
only relative to an arm's base, not to the world or the table.

Run it with `tools/run.py`, giving a sample set and, optionally, scene numbers:

```zsh
python tools/run.py nominal                       # the nominal scene
python tools/run.py lhs_100 0042                  # one scene of build/lhs_100/
python tools/run.py lhs_100 0003 0042 0077        # several scenes
python tools/run.py lhs_100 --headless --quiet    # all scenes, headless, one line each
python tools/run.py lhs_100 0042 --view           # only look at the scene, run nothing
```

- **With the viewer (default):** the MuJoCo window opens. A run ends when the FSM reaches its end
  state or when you close the window.
- **Headless:** `--headless` runs without the window. Each run stops after `--steps` steps
  (default 20000, i.e. 20 s of simulated time), even if the FSM never reaches its end state.
- **Results:** at the end, `run.py` prints each scene's last FSM state and how many reached the end
  state. Each run's logs are saved under `ws/generations/<sample set>_inst_XXXX/`.
- **Other `motion-spec run` options** go after `--`, e.g. `python tools/run.py nominal -- --rtf 1`.

Each scene takes about 12 s to generate and build, plus its simulation time.

How it works:

- **Scene link:** the robmot imports its scene as `scene/dual_arm_box.scenex`, and
  `motion_specification/scene` is a link to one scene folder. `run.py` points the link at each
  scene in turn, and back afterwards. The link points at the nominal scene, so
  `motion-spec run motion_specification/box_lift.robmot` runs that one.
- **Refill first:** before running, `run.py` refills the sample set's scenes from the template
  `scenario/dual_arm_box.scenex`, keeping their sampled values. An edit to the template so
  reaches every scene.

## Variation points

Positions are in the table-top frame: origin at the table centre, table 1.6 m × 1.2 m. The box
always stands at the centre.

| Variation point | Parameters | Range (uniform) | Nominal |
|---|---|---|---|
| `arm1_mount` | `arm1_x`, `arm1_y` | x −0.7 to 0.7 m, y −0.5 to 0.5 m | (−0.7, 0) |
| `arm2_mount` | `arm2_x`, `arm2_y` | same | (0.7, 0) |
| `box_size` | `box_l`, `box_w`, `box_h` (full edge lengths) | 0.07 to 0.6 m each | 0.3 × 0.2 × 0.2 m |
| `box_mass` | `box_mass` | 0.2 to 8.9 kg | 0.5 kg |
| `box_goal` | `goal_angle_dev`, `goal_shift`, `goal_yaw_deg` | −20 to 20°, 0.15 to 0.25 m, −20 to 20° | 0°, 0.2 m, 0° |

- **Computed, not drawn:** each arm is turned to face the box. The box rests on the table, and
  its inertia is that of a uniform solid. The goal position follows from the mounts (below).
- **Constraints:** the two mounts are at least twice the box's longer base edge apart, and
  each mount is at least 6 cm from the box, both where it starts and at its goal.
- **On purpose:** about 10 % of masses exceed the 8 kg the two arms can carry together (column
  `payload_ratio` > 1).
- **Start pose:** both arms start folded upright above their bases (`scenario/robot.toml`).

### The goal

The box is to be carried to the frame `box_goal`: its centre (`box_origin`) there, and its axes
along the frame's axes.

- **Height:** the box's centre ends 0.5 m above the table top (`goal_z`, the same in every scene).
- **Turn:** the box ends turned `goal_yaw_deg` (0° nominal) about the vertical, from how it starts.
- **Sideways:** `goal_shift` (0.2 m nominal) from where the box starts, at 90° + `goal_angle_dev` to
  the line from arm1 to arm2.
- **Side:** of the two sides of that line, the one the midpoint between the mounts is on, so the
  goal is never harder to reach than the start. When the midpoint lies on the line, as in the
  nominal scene, it's the side 90° counter-clockwise from arm1→arm2: the nominal goal is
  (0, 0.2, 0.5), not turned.

`goal_x` and `goal_y` are in `samples.csv`.

## Changing the scenario

Everything lives in `scenario/`. `scenario/dual_arm_box.scenex` is a template: every `${name}` in
it is filled in from `samples.csv`, so open the scenes in `build/`, not the template.

- **A range:** edit `low`/`high` in `scenario/variations/<point>.toml`.
- **A new variation point:** add a file to `scenario/variations/`, give its parameters a value under
  `[nominal]` in `scenario/scenario.toml`, and use them as `${name}` in the template.
- **Computed values and constraints:** Python expressions under `[derived]` and `[constraints]`
  in `scenario/scenario.toml`.
- **After editing:**
  - **The template:** nothing to do; `run.py` refills the scenes. To refill without running, use
    `python tools/instantiate.py <name>`.
  - **Anything in `scenario.toml` or `variations/`:** the sampled values change, so draw again,
    including `python tools/sample.py --suite nominal`.
  - **Committing:** commit `build/nominal/` together with your change, since the repo ships it.

## License

[Mozilla Public License 2.0](LICENSE).
