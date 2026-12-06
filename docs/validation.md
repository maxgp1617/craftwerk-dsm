# Validation — 4 December 2026

## Automated checks

54 tests passed with `python -m pytest -q`: the 27 original mathematical and
workflow checks, plus 27 Excel-import and incomplete-model checks.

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

## Notebook and application checks

All ten code cells run in order without errors for the default blank Excel
inventory. Additional notebook runs in fresh temporary folders check explicit
example-sheet mode and original CSV mode. The terminal entry point also runs in
both example-sheet and CSV modes and generates their figures and result files.
The saved notebook is the default blank-template run, matching its input controls.

The labelled DSM was visually checked for pending, unresolved and absent marks.
The native RaGraph view exports self-contained interactive HTML. Both empty
inventories and inventories without edges have a non-error instruction display.

Cell execution uses a real in-process IPython kernel because this execution
environment blocks socket binding. Separate Jupyter kernel startup and browser
rendering on the user's server are not tested here. Reproduce the cell execution
check with `python tests/execute_notebook.py`.

## Interpretation limits

This verifies mathematical/software consistency, not physical accuracy. The
included example equations and coefficients are illustrative. Continuous
relaxations of integer/binary quantities do not predict exact discrete changes.
The current engine records category selections and coupled groups, but category
switching logic and a coupled numerical solver still require implementation.
Unlisted Excel dependencies remain unreviewed, rather than established absent.
