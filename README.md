# Craftwerk parameter DSM

Read Excel equations, sequence their dependencies, evaluate available values,
then calculate direct sensitivities. Unknown information blocks only affected
chains. RaGraph supplies the interactive DSM; SymPy supplies the derivatives.

## Start in Jupyter

`DSM.ipynb` runs the whole workflow: calculation, feedback reporting, the generic
clustering example and the three-tab HTML explorer. Results go to `outputs/`.

1. Open `DSM.ipynb` and select the project's `.venv` kernel (Python 3.11+).
2. Run `%pip install -r requirements.txt` once if needed, then restart the kernel.
3. Check the two paths in the setup cell and choose **Run → Run All Cells**.

The notebook, `run_model.py`, `compare_modes.py` and the tests all read the same two
workbooks in `inputs/`: `craftwerk_parameters_updated_new.xlsx` and
`craftwerk_dependencies_updated.xlsx` (the v3 model, updated 2026-12-09 with the
frequency-voltage model and interconnect cost; the parameter workbook got the
`design_parameter_type` column on 2026-12-10, and the SRAM weight residency and
powered-on idle extension on 2026-12-11, see *SRAM weights and idle power* below). Edit only
these two files. This inventory has 148 valid IDs and 223 dependencies. They follow the naming convention in the
workbook's **ID naming guide** sheet: `GROUP_description`, with a three-letter group
for the component (EXT outside the stack, LOG logic die, CMP compute block, SRM SRAM
buffers, NOC on-chip network, MIF memory connection, MEM main memory, STK chiplet
stack), e.g. `MEM_temp_max`, `STK_power`, `CMP_freq`. Use the same IDs in equations
and in both dependency columns.
Change the paths explicitly to select another pair; inputs are never merged.

Normal mode reads **Parameters** and **Dependencies** only. `USE_EXAMPLES = True`
selects **Examples** instead, for demonstration. Save Excel changes before
rerunning; Python reloads the files and never writes back to them.

**When upgrading an existing folder:** keep copies of your edited input files and
plot settings. Merge the new code into it; use your filled workbooks in `inputs/`
rather than overwriting them with the included blank templates.

## Files

| File | Purpose |
| --- | --- |
| `inputs/craftwerk_parameters_template.xlsx` | Parameter metadata, numerical/choice inputs and equation text |
| `inputs/craftwerk_dependencies_template.xlsx` | Existence, physical type and evidence for each directed pair |
| `DSM.ipynb` | Input controls, calculations, status reports, figures, HTML explorer and export |
| `excel_input.py` | Excel reader, restricted equation parser and partial-model evaluator |
| `sequencing.py` | Structural SCC blocks and deterministic calculation sequence |
| `clustering.py` | RaGraph MCL for complete numerical sensitivity matrices |
| `dsm_html.py` | Three-tab HTML export and input-to-KPI sensitivity projection |
| `templates/dsm_viewer.html` | Offline viewer layout, folding and tab controls |
| `dsm_model.py` | Common results/export and original complete CSV/Python mode |
| `dsm_plot.py` | Labelled matrix and native interactive RaGraph view |
| `run_model.py` | Terminal entry point using the same functions |
| `outputs/` | Latest results: values/statuses, matrices, issue report and figures. Stored in git and overwritten on every run, so commit it after a rerun to share new figures |

## Fill the parameter workbook

Keep the column headers unchanged. Each row needs a unique `id` for that
parameter. IDs are case-sensitive ASCII names starting with a letter and using
letters, digits and underscores. Python keywords, `pi` and the documented
function names are reserved.

- `role`: design, derived, performance or unknown.
- `data_type`: continuous, integer, binary, categorical or unknown.
- `numeric_value`: numerical continuous/integer design inputs.
- `choice_value`: binary 0/1 and categorical selections. For categorical values,
  also choose a `category_list`; choices are checked against the named list in
  the workbook. Labels edited in the Lists sheet are read on the next run.
- `equation`: RHS text for a derived/performance quantity, using immediate input
  IDs. Leave it blank if unknown. Keep calculated numerical values blank.
- `value_status` / `equation_status`: known, estimated, unknown or not_applicable.
  An explicitly unknown item is not calculated, even if a stale value or draft
  equation is still present. A populated field with a blank status is treated as
  estimated and reported as a warning; setting the status explicitly is clearer.
- `minimum` / `maximum`: optional inclusive numerical bounds. For a design input a
  value outside them is an input error. For a calculated parameter (e.g. a maximum
  memory temperature) the value is kept and labelled: see Exceeded limits below.
- `unit`: descriptive units. All absolute temperatures must use K. Celsius unit
  labels are reported as invalid; values and equations are not converted silently.

Use literal input values. Excel formulas in numerical/choice input cells are
reported as invalid, rather than relying on possibly stale cached results.

Unknown role or data type keeps a row pending. Unknown input values and equations
block their own dependent chain while other completed chains still run. All
parameters remain visible in the parameter report and matrix.

## Equation syntax

Enter plain RHS text, **without a leading equals sign or left-hand assignment**:

| Target ID | Equation text |
| --- | --- |
| `Amem` | `A` |
| `C` | `0.02*n*Amem` |
| `U` | `(C-12.8)/(L*8e-6)` |
| `Theta` | `U*s` |

Use `+`, `-`, `*`, `/`, `**` and parentheses. Use decimal points and scientific
notation such as `8e-6`. Functions are `sqrt`, `exp`, `log`, `Abs`, `Min`, `Max`,
`sin`, `cos`, `tan`; `log` is natural logarithm. `pi` is available as a constant.
Commas separate function arguments. All parameter references need inventory IDs.
Units belong in the unit column, not inside the expression.

The parser interprets a restricted expression tree. It does not evaluate arbitrary
Python code, imports, attributes, indexing, spreadsheet cell references, `if/else`
or Excel formulas. Invalid equations are reported by parameter and block only
their affected calculations.

Keep intermediate symbols. For example, use `C` in the equation for `U`, rather
than substituting C's complete expression. This preserves the intended direct
dependency structure for later change propagation.

## Dependencies while the inventory is incomplete

Use exact parameter IDs in `source_id` and `target_id`:

- `exists = 1`: a direct relation exists; its equation or strength may be pending.
- `exists = 0`: the direct relation is explicitly absent.
- `exists = unknown` or blank: existence is unresolved.
- Unlisted pairs remain unreviewed in Excel mode. They are **not filled with
  false zero sensitivities**.
- Type is thermal, spatial, cost, power, data or unknown.
- Evidence status is confirmed, assumed or unknown. Source and notes are retained.

Equations establish their direct mathematical inputs. If an equation input is
missing from the dependency workbook, the evaluated report adds an inferred
dependency with existence 1 and type unknown, together with a warning. A declared
unknown existence is similarly resolved to 1 when the equation establishes it.
The source workbook is unchanged and the `origin` column records the inference.

If an equation uses a dependency explicitly marked absent, the target is blocked
and reported as inconsistent. A declared existing relation omitted from a supplied
equation also blocks that target until the equation or relation is completed.
Unknown endpoint IDs are reported and that dependency row is omitted from the
graph. Duplicate parameter IDs, duplicate dependency pairs, malformed headers or
invalid dropdown categories remain explicit structural errors.

## Evaluation and sensitivity states

The numerical design vector has shape `(1, n_numerical_design_inputs)` in workbook
row order. It includes binary inputs and NaN for pending numerical inputs.
Categorical selections are recorded in the parameter table, outside this vector.

Sequencing first builds arrows from each immediate equation input to its output.
NetworkX finds strongly connected components (SCCs), collapses them into blocks,
and topologically sorts those blocks. Workbook order breaks ties between blocks
at the same dependency level and within each block. Values and weights are not
used. `model.sequence` contains `order`, `blocks`, and `feedback_blocks`.

The structural view includes all parsed equations. Missing or invalid equations
may hide dependencies; an early position does not make a parameter a valid input.
Declared links not represented by parsed equations remain in the inventory DSM
but do not determine the equation sequence.

Evaluation uses the same block algorithm with inactive equations excluded. Each
ready singleton is evaluated once. A circular group (coupled block) is solved as a
whole by `coupled_solver.py`; see *Feedback loop solver* below. If the block cannot
be solved, its members are marked `loop_not_solved` (or `blocked` when a value
outside the block is missing) and downstream quantities wait, while independent
chains continue.
Categorical input labels are accepted and validated, but automatic equation
switching by category is also a future extension. A declared categorical relation
or symbolic reference is marked `configuration_required`, not differentiated.

For each immediate dependency x -> y:

\[
e_{y,x}=\frac{x}{y}\frac{\partial f_y}{\partial x}.
\]

The partial derivative is symbolic; numerical values are substituted afterwards,
holding the other immediate inputs fixed. No total propagation calculation or
clustering of the Craftwerk model is performed. Integer and binary e-values use a continuous relaxation;
they do not predict exact jumps between valid designs.

Zero source/target references leave normalised e undefined, with the raw partial
retained. Branch ties in `Min`/`Max` and `Abs` at zero do not report a unique e.
Missing values or equations leave e pending. The issue report explains these
states. Numerical domain/bound errors leave the affected quantity unavailable.

## Read and export results

Rows are dependent targets, columns are influencing sources. In the labelled DSM:

- Typed coloured number: available direct e.
- Typed coloured `?`: established relation, numerical e still pending.
- Grey cell: dependency type pending.
- Hatched cell: existence unresolved.
- `×`: explicitly absent direct relation.
- Blank cell: unlisted pair, still unreviewed in Excel mode.
- Grey diagonal C/D/P: design/input, derived, performance; ? means role unknown.

`result.E`, `result.existence` and `result.types` share parameter ordering. NaN
means unavailable/unresolved, rather than zero. An existing zero e is kept as a
typed coloured zero and existence 1. The native RaGraph view provides hover
details. Empty inventories and inventories without edges display an instruction
panel instead of failing.

Exports in `outputs/` include values/statuses, evaluated dependencies, issues,
the original matrices and input vector. Sequencing adds:

| File | Meaning |
| --- | --- |
| `calculation_sequence.csv` | Parameter position, block, coupled flag and calculation status |
| `feedback_blocks.csv` | Members of the coupled blocks |
| `feedback_cycles.csv` | One example closed path per coupled block; not an enumeration of all loops |
| `equation_structure_sequenced.csv` | Binary dependencies from parsed equations |
| `E_sequenced.csv` | Signed sensitivities with both axes in sequence order |
| `dependency_exists_sequenced.csv` / `dependency_types_sequenced.csv` | Inventory matrices in the same order |
| `dsm_structural.png` / `.svg` | Sequenced equation structure; orange outlines mark feedback blocks; empty input rows folded |
| `dsm.png` / `.svg` | Sequenced weighted DSM with feedback outlines; empty input rows folded (see below) |
| `dsm_interactive.html` | Three-tab HTML explorer (from the notebook) |
| `dsm_ragraph.html` | Optional RaGraph view |

Sequencing changes display order only; parameter IDs, equations and input-vector
order are preserved. `plot_dsm(result)` still shows workbook order. To select a
sequence, pass `order=result.sequence.order` and
`feedback_blocks=result.sequence.feedback_blocks`.

## Generic clustering example

Notebook section 9 demonstrates RaGraph MCL on six parameters with hand-chosen
sensitivities. The algorithm uses absolute values and symmetrized connections;
the signed DSM is preserved. Strong groups `{A, B, C}` and `{D, E, F}` remain
connected by weak links. All six form one structural SCC, showing that weighted
clusters and feedback blocks answer different questions.

The example compares inflation 2, 3 and 4 and exports to `generic_clustering/`
inside the selected notebook's output folder. `cluster_sensitivities(E, inflation=3.0)` accepts a
complete numerical DSM with matching IDs on both axes. It rejects unavailable
weights instead of silently treating them as zero. Full Craftwerk clustering
still requires a complete numerical E (no `?` cells), which the workbook
inventory now gives, but has not been run on Craftwerk yet.

## Feedback loop solver

Some parameters form a loop, e.g. chip power (`STK_power`) -> memory temperature
(`MEM_temp_max`) -> DRAM refresh -> bandwidth -> token time -> speed -> compute power
-> chip power. None of them
can be calculated first, so `sequencing.py` groups them into one coupled block
and `coupled_solver.py` calculates the block as a whole:

1. Everything the loop uses from outside is calculated first and kept fixed.
2. Every loop parameter starts at 0.
3. One sweep recalculates each loop parameter once with its own equation, always
   using the newest values.
4. Sweeps repeat until no value changes by more than 1e-10 (relative). The
   values then satisfy all loop equations at once.

Near a thermal limit a full step can overshoot so far that the values blow up,
although a steady state exists. The solver then starts again from cold and moves
each value only part of the way: `value = old + step*(calculated - old)`, with
step 1/2, 1/4, 1/8, 1/16. That changes the speed, not the answer. If no step size
settles, there is no steady state to find (for example thermal runaway): the loop
parameters are marked `loop_not_solved`, everything downstream waits, and no
number is invented. After solving, the loop values are ordinary values, so the
e-values inside the loop are calculated like all others.

Where: `solve_coupled_block()` in `coupled_solver.py`, called from
`ExcelDSMModel.evaluate()` in `excel_input.py`. Each loop parameter's `reason`
column and `model_issues.csv` (code `loop_solved`) give the number of sweeps and the step size.

With the current workbooks the loop has 19 parameters (the SRAM read power and the combined
memory time joined it on 2026-12-11, because SRAM read power grows with the token rate) and
settles in 14 full-step sweeps. With the named (v3) workbooks the 17-parameter loop settled in 15 full-step sweeps
(`MEM_temp_max` = 338.8 K, `STK_power` = 247 W, refresh loss 0.8 %); the largest
eigenvalue of the loop's sensitivity block is about 0.52. Raising `EXT_temp_top`
shows the thermal limit of the model: a steady state exists up to about 415 K;
above that the refresh term runs away and the loop is reported as `loop_not_solved`.

## Exceeded limits

When a calculated value falls outside its `minimum`/`maximum`, the model keeps the
value and keeps calculating, so its sensitivities and the KPIs remain available.
The KPIs then describe a design that breaks the limit (`limits.py`).

- Labels: the row turns red with `D!` on the diagonal and the breach written next
  to it (`dsm.png`, the HTML explorer); its direct causes (the e-values in that row)
  are outlined. For each exceeded limit, `outputs/dsm_limit_<id>.png` shows a readable
  excerpt: the parameter, its direct causes and its coupled block.
  `parameter_values.csv` gets a `limit_status` column and
  `model_issues.csv` a `limit_exceeded` warning.
- Traceback (`limit_traceback.csv`, and the Traceback button in the explorer): every
  design input ranked by its total sensitivity on the exceeded parameter, including
  indirect paths and loops; the relative input change that would bring the value
  back to its limit (needed change / e_total, first order); and what that change
  does to each KPI. Changes above 20 % are labelled: rerun to check. Inputs with
  `value_status` known (material constants, standards) are labelled as fixed facts.

Example: give `MEM_temp_max` a maximum of 330 K (not in the workbook; the baseline
is 338.8 K, so an 85 °C limit would not be reached) and it is 8.84 K over. The
strongest lever is `EXT_temp_top` (e = +0.99, about −2.6 % or −8.8 K). The linear
estimate gives +0.48 % throughput and −1.86 % energy/token; a rerun with that change
gives 330.01 K, +0.36 % and −1.64 %, because refresh falls exponentially with
temperature. Quote rerun numbers, not estimates.

## Users that fit, memory bandwidth and compute

The number of users is not an input. Every user that fits in memory is served: the KPI
`STK_users` (users that fit) = (`MEM_capacity` − `MEM_bytes_weights`) / `MEM_bytes_kv_user`,
the memory left after the model weights divided by the KV cache every user needs
(`MEM_bytes_kv_user` = context length × KV bytes per token). It feeds the step time, power and
throughput (`STK_throughput` = `STK_users` × `STK_interactivity`). Minimum 1: at least one
user must fit. (Until 11 December 2026 the workbook had a "users required" input with
`Min(requested, fit)` and a model-coverage KPI; with users = users that fit, model coverage
would equal the model weight count, so it was removed.)

"Memory-bound" can mean two different things, so `regimes.py` reports them separately
(DSM figure header, explorer, `run_model.py`, `operating_regime.csv`, KPI DSM):

- **Memory capacity**: how many users fit, with the inputs that let more fit.
- **Time per decode step**: memory read time (`STK_time_memory` = DRAM read `MIF_time_read`
  + SRAM read `SRM_time_read`, bandwidth) against compute time (`CMP_time_step`). The longer one sets the pace: **memory-bandwidth-bound** or
  **compute-bound**, with the inputs that shorten it at a fixed user count.
- **Crossover user count**: memory read and compute take equally long at about U* users
  (linear estimate at the current state). Up to U* more users raise throughput almost
  one-for-one; above it throughput levels off and interactivity falls. Workbook design:
  U* ≈ 6.2 while 19.6 users fit, so it is compute-bound and every extra user that fits slows
  the others (interactivity e = −3.30 on memory layers).

## KPI DSM: inputs → KPIs (`compare_modes.py`)

`python compare_modes.py` draws the total sensitivity of every KPI to every design input of
the workbook design (`outputs/mode_comparison.png`, CSVs `mode_comparison_*.csv`). Because the
number of users follows from the design, an interactive and a throughput configuration are two
DESIGNS: `compare_modes(model, interactive_overrides=..., throughput_overrides=...)` evaluates
both and the figure then has two panels (interactive design on top), as used by
`design_iteration.py`. `plot_mode_comparison(..., columns=...)` fixes the columns so figures line up. For slides: `bare=True` (no title, notes,
legend or footer), `panel_labels=(...)` and `boxed=((panel, KPI id, input id), ...)` (black boxes).

Colours: blue = the KPI improves (e > 0), red = it gets worse. Energy and cost are drawn as
**tokens per joule** and **tokens per euro** (1 / energy per token, 1 / cost per token; the
sign of e flips exactly), so in every row higher is better. The CSVs keep the model KPIs.

The columns are grouped by the last column of the parameter workbook,
`design_parameter_type`, in this order, with a thick line between the groups:

1. **Chiplet level design parameters** (12): the engineer's own choices; in bold and always shown.
2. **Higher level design parameters** (18): workload and system around the chiplet.
3. **External effects** (43): technology values and boundary conditions.

Groups 2 and 3 show the inputs with |e| ≥ 0.2 in either design (`--min-abs-e 0` shows all).
Within a group the columns keep workbook order, so they stay in the same place when input
values change; only the cell values change (`--sort max_e` ranks them by |e| instead).
`mode_comparison_sensitivities.csv` lists every input in the same order, with its
`design_parameter_type`. A blank or unknown type goes to a last group, "Not classified".

## Design iterations: interactive vs. throughput design (`design_iteration.py`)

`python design_iteration.py` shows how the KPI DSM guides the design. Iteration 0 is the
workbook design (19.6 users fit, compute-bound). Each step changes only the chiplet level
inputs that the KPI DSM of the current design ranks highest for that mode's KPI, sized just
large enough to move the bottleneck, and reruns the full model (all limits checked again):

| Design | Step | Read from the DSM | Change | Result (vs. workbook) |
|---|---|---|---|---|
| Interactive | 1 | workbook: interactivity e = −3.30 on memory layers (each user that fits slows the others) | memory layers 4 → 3 | 3.2 users fit, interactivity 2,149 /s (×2.65), throughput −57 %; now memory-bandwidth-bound |
| Interactive | 2 | iteration 1: interactivity e = +0.96 on data rate, no effect on users, cost/token e = −0.69 | data rate per connection ×2.5 | interactivity 4,963 /s (×6.1) at the same throughput (15,686 /s, −1 %); cost/token +23 %, energy/token ×2.6; compute-bound |
| Throughput | 1 | workbook: throughput e = +0.95 on tiles and MACs, cost/token e = −0.79 | tiles 256 → 512, MACs per tile 1,024 → 1,408 (compute ×2.75) | throughput 38,019 /s (×2.4), cost/token −48 %; now memory-bandwidth-bound; tiles take 49 % of the non-SRAM logic area, just inside the 50 % limit (×3 compute would break it) |
| Throughput | 2 | iteration 1: throughput e = +3.04 on die area (more users fit) | die area ×1.1 (reference 600 → 660 mm², physical die 712 → 772 mm²) | 26.5 users fit, throughput 40,213 /s (×2.5), cost/token −48 %, energy/token −18 %, interactivity 1,518 /s, area use 0.45; compute-bound |

No step breaks a limit. The step sizes are chosen for that: compute is raised only as far as the
tile-area limit allows, and the die stays below the 858 mm² reticle limit. The linear DSM estimate
is right while the bottleneck stays (×2.59 predicted, ×2.65 found for one layer fewer) and
overshoots when a step reaches the crossover (×2.61 vs ×2.39 for compute, ×1.34 vs ×1.06 for the
larger die): sensitivities are local, so the DSM is evaluated again after every step. The
interactive design keeps only about 0.8 GB of memory free after the weights, so its user count is
very sensitive (users e = +16 on die area): a few % less capacity and fewer than 1 user fits.
Outputs in `outputs/design_iteration/`: `kpi_dsm_iteration_0/1/2.png` with the same columns,
`design_iteration_inputs.csv`, `design_iteration_kpis.csv` and `design_iteration_delta_e.csv`
(every cell per step, signs as in the figures, sorted by |Δe|).

Checks added on 11 December 2026 (red row when exceeded, with a limit traceback):

- `CMP_freq_ratio` = requested clock / voltage-limited clock ≤ 1. Above 1 the model calculates with
  the capped clock (`CMP_freq_eff`), which used to happen silently (e.g. 0.65 V caps 1.2 GHz at
  1.08 GHz).
- `CMP_util_area` ≤ 0.5 (was 1): compute tiles take at most half of the non-SRAM logic area; the
  rest holds the NoC, control, memory-interface PHYs and I/O. Basis: Euclyd gives 2–4 TFLOP/s per
  mm² for tiles alone and 1.2–1.4 for whole GPU dies, so tiles fill roughly 30–70 % of a die. This
  is an assumption to confirm with Euclyd. More tiles now cost die area.

## SRAM weights and idle power (workbook extension, 11 December 2026)

The workbooks of 11 December add two things (details in the workbook's **Model update guide**):

- **SRAM keeps part of the weights.** `SRM_bytes_resident` = Min(`SRM_fraction_weights` ×
  `SRM_capacity`, `MEM_bytes_weights`) is read from SRAM every decode step instead of DRAM, so
  `MEM_bytes_read_step` = weights − resident + users × KV. SRAM read time
  (`SRM_time_read` = resident / `SRM_bw`) is added to the DRAM read time (`STK_time_memory`,
  serial and so conservative) and SRAM read power (`SRM_power_dynamic`, 0.1 pJ/bit) to the logic
  power. DRAM keeps the full backing copy, so SRAM does not add users.
- **SRAM grows the die.** `LOG_area` is now the reference die area; the non-SRAM area
  `LOG_area_active` = `LOG_area` − `SRM_area_ref` (16 mm², fixed) and the physical die
  `LOG_area_total` = `LOG_area_active` + `SRM_area` (maximum 858 mm²) sets die cost, dies per
  wafer and current density. More SRAM makes a bigger, dearer die; it no longer takes area from
  the compute tiles (`CMP_util_area` is unchanged by SRAM). The DRAM footprint and the thermal
  path stay on `MEM_area` = `LOG_area`.
- **Idle power counts in energy and cost per token.** For the share 1 − `EXT_util_system` of the
  time the stack is on but not serving (`STK_power_idle` = leakage + DRAM refresh).
  `STK_energy_token` = `EXT_power_facility_avg` / `STK_throughput_avg` and `STK_cost_token` uses
  the same average throughput and average electricity. Interactivity and throughput keep their
  active meaning. At `EXT_util_system` = 1 energy/token is the old active value.

SRAM size (set 11 December 2026): 512 MB per logic die, 90 % of it holding weights (461 MB of
the 12.8 GB). This is the largest round size at which every design iteration stays below the
858 mm² reticle limit (physical die 712 mm² at the workbook design, 772 mm² after throughput
step 2), and it is above Euclyd's example range of 32–256 MB. Effect at the workbook design: users,
interactivity and throughput unchanged (compute-bound); energy/token 13.55 → 14.90 mJ (idle power
counted, SRAM saves a little DRAM energy), cost/token 2.290 → 2.385 n€ (+4 %, larger die). SRAM
stays a small lever because each step reads the whole DRAM (about 18 GB): e(SRAM capacity) is
+0.02 on interactivity and throughput in the memory-bound designs, 0 in compute-bound ones,
+0.025 on cost/token and −0.004 to −0.02 on energy/token. The SRAM coefficients (90 % for
weights, 100 TB/s, 0.1 pJ/bit) are estimates, not Craftwerk data.

## Folded input rows

A design input depends on nothing, so its DSM row is empty. As agreed with the
lecturers, the static figures (`dsm.png`, `dsm_structural.png` and the limit
excerpts) leave these rows out: with the current workbooks the DSM shows 75 rows
(calculated parameters and KPIs) by 148 columns (all parameters). Every input keeps
its column, left of the dark vertical line, so its effect on the calculated
parameters stays visible; right of the line is the square DSM of the calculated
parameters with the diagonal and the coupled block. An input that is still
unfinished (missing or invalid value) keeps its row. Nothing is removed from the
model or the CSV outputs, only from the figure; `plot_dsm(..., fold_inputs=False)`
and the HTML explorer's Expand button give the full square DSM.

## HTML explorer

Run `DSM.ipynb` and open `outputs/dsm_interactive.html`, or use
its section 7 link. The three tabs share one model snapshot:

- **Full DSM:** toggle structure/sensitivities, inspect cells and resize cells.
  Empty available input rows start collapsed; their source columns remain, so
  outgoing effects stay visible. Expand the rows for the full square DSM.
- **Inputs → KPIs:** show equation-path reachability or total local sensitivity.
  Totals solve the evaluated local system `(I - E_zz) T = E_zu` on each KPI's
  ancestors, which includes the effect of going round the loop. These totals
  match a brute-force re-solve with one input changed by 0.01 %.
- **Clustering example:** compare original/clustered order and inflation 2/3/4.
  Group membership suggests a coordination concept, not actual team assignments.

The input-values panel lists the state used for this snapshot. No server or
internet connection is needed. Edit Excel and rerun Python to refresh the data.

## Original CSV/Python mode

Set `INPUT_MODE = "csv"` in the notebook, or run `python run_model.py --mode csv`.
This mode uses `data/parameters.csv`, `data/dependencies.csv`, `data/design_vector.csv`
and `equations.py`, with its existing strict complete-model validation. It does
not read either Excel workbook. Its original unlisted-pair convention is absent.

Excel mode uses equations in the workbook and generic bounds; it does not execute
the example-specific `validate_state()` function from `equations.py`. Add suitable
physical limits to your inventory and equations as the model develops.

## Commands and checks

```bash
python run_model.py                         # Combined Excel workbooks
python run_model.py --examples              # Explicit example-sheet demonstration
python run_model.py --mode csv              # Original numerical model
python -m pip install -r requirements-dev.txt
python -m pytest -q
python tests/execute_notebook.py             # runs DSM.ipynb and saves its outputs (clear them before committing)
```

The tests cover numerical derivatives, Excel validation, partial calculations,
SCC sequencing, matrix permutations and exports. See `VALIDATION.md` for the
performed checks; `tests/test_coupled_solver.py` covers the loop solver and
`tests/test_limits.py` the exceeded-limit labels and traceback, `tests/test_regimes.py` the
capacity / bandwidth / compute report.
Full-model clustering remains a future step; no dependencies are torn or removed
by sequencing.
