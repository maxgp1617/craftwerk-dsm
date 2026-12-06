# Input rules for the Excel workbooks

Detailed rules for filling the two workbooks in `inputs/`, the equation syntax and how the
code treats unfinished information. For an overview and how to run the model, see the
[main README](../README.md).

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
- `minimum` / `maximum`: optional inclusive numerical bounds.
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

Completed equation chains calculate in dependency order. A circular equation
group is marked `coupled_solver_required`; downstream quantities are blocked.
A coupled solver has not been added. Unrelated equations continue normally.
Categorical input labels are accepted and validated, but automatic equation
switching by category is also a future extension. A declared categorical relation
or symbolic reference is marked `configuration_required`, not differentiated.

For each immediate dependency x -> y:

\[
e_{y,x}=\frac{x}{y}\frac{\partial f_y}{\partial x}.
\]

The partial derivative is symbolic; numerical values are substituted afterwards,
holding the other immediate inputs fixed. No total propagation calculation or
clustering is performed. Integer and binary e-values use a continuous relaxation;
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

Exports in `outputs/` include `parameter_values.csv` with `calculation_status` and
`reason`, `dependencies_evaluated.csv` with derivative/e-status, `model_issues.csv`,
the three matrices, input vector used and PNG/SVG/interactive HTML figures.
Categorical selections are retained in `parameter_values.csv`. The HTML includes
Plotly and can be opened offline once generated.

## Original CSV/Python mode

Set `INPUT_MODE = "csv"` in the notebook, or run `python run_model.py --mode csv`.
This mode uses `example/data/parameters.csv`, `example/data/dependencies.csv`, `example/data/design_vector.csv`
and `example/equations.py`, with its existing strict complete-model validation. It does
not read either Excel workbook. Its original unlisted-pair convention is absent.

Excel mode uses equations in the workbook and generic bounds; it does not execute
the example-specific `validate_state()` function from `example/equations.py`. Add suitable
physical limits to your inventory and equations as the model develops.

## Commands and checks

```bash
python run_model.py                         # Excel working sheets (combined workbooks)
python run_model.py --examples              # Explicit example-sheet demonstration
python run_model.py --mode csv              # Original numerical model
python -m pip install -r requirements-dev.txt
python -m pytest -q
python tests/execute_notebook.py
```

The test suite checks the original numerical model plus the actual Excel
templates, partial calculations, workbook reloads, missing information, dropdown
values, parser restrictions, unknown/absent distinctions and exports. See
[`validation.md`](validation.md) for the performed checks and their limitations.
