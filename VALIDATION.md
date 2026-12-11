# Validation — 11 December 2026 (SRAM weight residency and idle power workbooks)

- New workbooks from Max (SRAM and powered-on idle extension, 13 parameters, see the Model update
  guide sheet) copied into `inputs/` under the existing names. They were based on the 5fb74eb
  workbooks, so the 8a175e6 checks were missing; re-applied unchanged: `CMP_freq_ratio` (+2
  dependency rows, ID naming guide row) and `CMP_util_area` maximum 0.5 (note updated: SRAM now
  grows the die instead of taking tile area).
- 148 parameters (73 inputs: 12 chiplet level, 18 higher level, 43 external), 223 dependencies,
  130 blocks, one loop of 19 solved in 14 sweeps; every value and e-value available, no issues,
  no limit exceeded at the workbook design.
- SRAM set to 512 MB with 90 % for weights (was 64 MB, 50 %) so SRAM is a visible lever while every
  iteration stays below the 858 mm² reticle limit. Workbook design: users 19.6378, interactivity
  809.6151 /s, throughput 15,899.05 /s unchanged (compute-bound); energy/token 13.5457 →
  14.8954 mJ (idle power at 50 % utilisation), cost/token 2.28956 → 2.38486 n€ (die 712 mm²).
- Code: `regimes.py` and the KPI DSM bottleneck note use `STK_time_memory` (DRAM + SRAM) with a
  fallback to `MIF_time_read` for older workbooks; the crossover now uses KV per user /
  bandwidth, which is exact with or without SRAM residency (same 6.2 users).
- Tests: pinned counts updated; new `tests/test_sram_idle.py` (residency removes DRAM bytes and
  adds SRAM time/power, fraction 0 restores the old read; SRAM ×4 grows `LOG_area_total` and die
  cost but not `CMP_util_area` or users; energy and cost per token from average power and average
  throughput; audit checks kept). 119 tests pass. `DSM.ipynb` executed in order (14 cells, no
  errors) so its saved outputs are current again.
- Design iterations: throughput step 1 is now tiles ×2 and MACs per tile ×1.375 (compute ×2.75,
  area use 0.494) instead of ×1.5 (0.539, red), so no iteration exceeds any limit. Throughput
  step 2 (die area ×1.1): 26.5 users, 40,213 /s (×2.5), cost/token −48 %, die 772 mm². Interactive
  steps unchanged (step 1: 2,149 /s, step 2: 4,963 /s).
- Finite differences: the test suite's +0.01 % re-solve checks pass, and a central-difference check
  of the KPI DSM (chiplet level, SRAM and utilisation inputs on all five iteration designs, 375
  cells) gives 0 mismatches and no unavailable cells.
- SRAM 512 MB / 90 % vs 64 MB / 50 % on the same designs: interactivity and throughput +2.2 % and
  +1.3 % in the two memory-bound designs (0 elsewhere), energy/token −0.4 to −1.9 %, cost/token
  +0.3 to +2.1 % (larger die), users unchanged.

# Validation — 11 December 2026 (clock check, tile-area limit; from the model audit)

- New derived check `CMP_freq_ratio` = CMP_freq / CMP_freq_max, max 1 (2 dependency rows): a
  requested clock above the voltage-limited clock is no longer clipped silently. 0.65 V gives
  ratio 1.109 (1.2 GHz capped at 1.08 GHz, throughput −9.4 %), 2.4 GHz gives 1.846; both red.
- `CMP_util_area` maximum 1 → 0.5 (assumption from Euclyd 2.1 reference densities, Q36).
  Compute ×3 (tiles ×2, MACs ×1.5) now exceeds it (0.539); with die area ×1.1 it is 0.488.
- Workbook design unchanged to every printed digit (19.6378 users, 809.6151 /s, 15,899.05 /s,
  13.5457 mJ, 2.28956 n€). 135 parameters, 201 dependencies, 119 blocks.
- `design_iteration.py`: throughput step 2 is now die area ×1.1 (largest throughput e at
  iteration 1, +3.07, and it relieves the area limit) instead of memory layers 4 → 5: 26.5 users,
  43,346 /s, cost/token −50 %. Interactive path unchanged.
- All e-values were checked against finite differences in the audit before this change (476 cells,
  0 mismatches); see notes/2026-12-11-model-audit.md.

# Validation — 11 December 2026 (users = users that fit; design iterations)

- Both workbooks edited in place: `EXT_users_req`, `EXT_users`, `MEM_users_max` and
  `STK_model_coverage` removed; new `MEM_bytes_kv_user` (KV cache per user) and KPI
  `STK_users` (users that fit, minimum 1); seven equations now use `STK_users`. Dependency
  sheet rewritten to match the equations (199 rows, none inferred, none inconsistent); ID
  naming guide, model update guides and the dependency guide example updated. 134 parameters,
  69 inputs, one loop of 17 solved in 14 sweeps, every value and e-value calculated.
- The workbook design gives exactly the former 100-users-requested state (19.6 users,
  interactivity 809.6 /s, throughput 15,899 /s, energy 13.55 mJ, cost 2.29 n€ per token).
- Model coverage removed because with users = users that fit it reduces algebraically to the
  model weight count (EXT_weights), whatever the design.
- KPI DSM (`compare_modes.py`): one panel for one design, two for an interactive and a
  throughput design; energy and cost drawn as tokens per joule / per euro (e sign flipped) so
  blue = better in every row. Finite-difference check (+0.01 %) of the total e on four inputs
  in both a bandwidth-bound and a compute-bound design (`tests/test_compare_modes.py`).
- `design_iteration.py`: two DSM-guided steps per design, all limits respected, results and
  DSM reasons in the README; `tests/test_design_iteration.py` checks every claim.

# Validation — 10 December 2026 (design parameter types, fixed column order)

- Parameter workbook replaced by `inputs/craftwerk_parameters_updated_new.xlsx`: the only
  difference with `craftwerk_parameters_updated.xlsx` is the last column, now
  `design_parameter_type` (12 chiplet level, 18 higher level, 40 external effects; the
  old, unused `effect_level` values are gone). Values, equations and dependencies are
  unchanged; the old file is removed (in git history). The 12 chiplet level inputs are the
  same 12 that the `[C]` note tags marked; the code no longer reads the note tags.
- KPI DSM (`compare_modes.py`): columns in fixed group order (chiplet level, higher level,
  external), workbook order inside each group. Before, columns were ranked by |e| and
  reshuffled when inputs changed (e.g. `MEM_layers` 8 or users 4/50 moved clock frequency
  and supply voltage). `tests/test_compare_modes.py` checks that the order is identical for
  four different input states.

# Validation — 10 December 2026 (one workbook pair)

- Notebook, `run_model.py`, `compare_modes.py` and tests now all use
  `inputs/craftwerk_*_updated.xlsx` (Sebert's update of 9 December: 136 parameters,
  208 dependencies, one loop of 17, every value and e-value calculated). The
  `craftwerk_*_named.xlsx` copies were byte-identical and are removed (in git history).

# Validation — 8 December 2026 (named workbooks)

- Notebook, `run_model.py` and tests now use `inputs/craftwerk_*_named.xlsx` (v3
  model, IDs per the workbook's ID naming guide). It gives the same values as
  Henri's v3 workbooks: 124 parameters, 191 dependencies, one loop of 17 solved in
  15 sweeps, every value and e-value calculated. The v2 and v3 workbooks were
  removed from `inputs/` (still in git history). 98 tests pass; all notebook code
  cells run.

# Validation — 8 December 2026 (exceeded limits)

- 98 tests pass (`python -m pytest -q`). `tests/test_limits.py` (8 tests) checks that a
  calculated value outside its min/max is kept and labelled while downstream values
  and e-values stay available; that input limits stay hard errors; the traceback
  against hand calculations (C = 0.02·n·A over a maximum of 20 needs −37.5 % on A or
  n; inside a loop, Amem = A/(1 − 0.02n) gives total e = 0.16/0.84 for n); the
  viewer data, the DSM labels and the excerpt figure.
- v2 workbooks with a temporary T_mem maximum of 358.15 K: T_mem = 366.27 K is
  labelled; the linear fix for T_top (−2.12 %) was checked by a rerun: T_mem
  358.27 K (estimate 358.15 K), tokens/s +2.0 % (estimate +2.7 %). Without the limit
  the outputs are unchanged apart from the new `limit_status` column and an empty
  `limit_traceback.csv`.

# Validation — 7 December 2026 (feedback loop solver, v2 workbooks)

- 90 tests pass (`python -m pytest -q`), including `tests/test_coupled_solver.py`
  (hand-checkable loops, overshoot needing smaller steps, thermal runaway) and two
  workbook loop tests in `tests/test_excel.py`.
- v2 workbooks: 108 parameters, 164 dependencies, one feedback loop of 17. It
  settles in 34 sweeps; afterwards the largest relative residual of the 17 loop
  equations is 1e-11. All 108 parameters and all 164 e-values are calculated.
- Total input -> KPI sensitivities (HTML "Inputs -> KPIs" tab) agree with a
  brute-force re-solve (each input +0.01 %) within 0.15 % for every input,
  e.g. A_die -> s: +0.8670 vs +0.8670; T_top -> s: -1.2558 vs -1.2576.
- Design range: T_top from 300 to 361 K solves (step 1/2 from about 356 K,
  1/8 at 361.5 K); from 363 K no steady state exists (checked separately: the
  loop always returns a hotter memory than it started with), reported as
  `loop_not_solved`. U_req up to 73 users and f x0.5 to x3 solve with full steps.

The section below is the earlier validation of the SI workbooks, kept for reference.

## Validation — 6 December 2026

## Automated checks

85 tests passed with `python -m pytest -q` in the review environment (Python 3.12).
These include 54 original, 11 sequencing, 11 clustering and 9 HTML/projection cases. The blank-inventory
fixture now clears its temporary working sheets; delivered workbooks are unchanged.

Sequencing checks cover shuffled chains, disconnected inputs, separate SCCs,
self-loops, invalid IDs, empty inventories, state-independent ordering, unchanged
matrices/input vectors, exports and plot ordering. The combined inventory gives
90 parameters, 74 blocks and one 17-parameter feedback block. Evaluation still
returns 66 available values and 64 available direct sensitivities. Inactive
equations do not create active feedback loops.

Feedback examples are closed paths made of real graph edges, including self-loops.
Clustering checks confirm two strong groups inside one structural SCC, stability
across inflation 2/3/4, preservation of signs and interface links, isolated nodes,
and explicit rejection of pending weights or ambiguous axes.

HTML checks cover path accumulation/cancellation, a completed coupled local
sensitivity system, singular and unfinished systems, safe embedded JSON and
fold eligibility. The combined model folds 45 available independent input rows;
all 90 source columns and 130 established dependencies remain in the view.

The new tests use temporary copies of the actual delivered workbook templates,
including their dropdown lists and examples. They verify:

- Blank working sheets load without silently importing the examples.
- Populated working sheets reproduce all nine original numerical values and
  eleven computed dependencies, while unfinished temperature rows stay pending.
- Workbook value edits update both outputs and e-values on a fresh load.
- Missing values, unknown statuses and missing equations block their own chains;
  independent equations still calculate.
- Binary zero remains a real value. Invalid integer/binary/category values,
  non-kelvin absolute-temperature labels and bound violations are reported.
- Unlisted, unresolved and explicitly absent dependencies remain distinguishable.
- Missing mathematical links are inferred with a warning and type unknown.
- Equation/table contradictions block the affected target.
- Cyclic equation groups stay pending without stopping unrelated calculations.
- Category labels are retained without invented numerical derivatives.
- Unsafe expression syntax, attributes, imports, indexing, leading equals signs,
  actual Excel formulas and unrecognised symbols are not executed as equations.
- Documented functions and exact decimal coefficients are parsed correctly.
- Minimum-function ties leave sensitivities undefined instead of reporting a
  unique derivative.
- Source workbook bytes remain unchanged; statuses and pending information
  survive CSV export. Design-vector overrides preserve categorical selections.

The original tests independently check symbolic partials against central numerical
differences and local chain-rule accumulation against derivatives of expanded
performance equations. They also cover zero references, input shape, domain
checks, equation reloading and matrix orientation.

## Application checks

Both `DSM_mart_update.ipynb` and `DSM_goal_version.ipynb` run all 14 code cells
without errors in the project's Python 3.13 `.venv`. Both saved notebooks contain
the combined-model outputs. The main notebook uses `outputs/` and its previous
RaGraph HTML; the goal demo uses `outputs_goal/` and the three-tab explorer.
Their parameter values, direct sensitivities and calculation sequences match.
CSV terminal runs pass for both the default main export and `--goal-demo`.
The generic example exports separately and returns `{A, B, C}` and `{D, E, F}`
at inflation 2, 3 and 4. Its sensitivities are hand-chosen test data, not physical
Craftwerk predictions.
The structural and weighted figures were visually checked for matching order,
readable labels and the outline around the 17-parameter feedback block. The HTML
was also checked in headless Edge: folding/expanding, zoom/reset, all three tabs,
cell details, input values, clustering settings and keyboard tab navigation pass
without script errors. Screenshots of all three views were visually reviewed.

Cell execution uses an in-process IPython kernel. Its internal local sockets
require execution outside the sandbox on this host. A separate live Jupyter
server is not covered. Reproduce the cell check with
`python tests/execute_notebook.py` for the main notebook, or add
`--notebook DSM_goal_version.ipynb` for the demo.

## Interpretation limits

This verifies mathematical/software consistency, not physical accuracy. The
included example equations and coefficients are illustrative. Continuous
relaxations of integer/binary quantities do not predict exact discrete changes.
The current engine records category selections and coupled groups, but category
switching logic and a coupled numerical solver still require implementation.
Unlisted Excel dependencies remain unreviewed, rather than established absent.
