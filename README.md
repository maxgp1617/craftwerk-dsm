# Craftwerk parameter DSM (4CM70 Integrated System Design, TU/e)

This repository holds our group's parameter DSM of Euclyd's Craftwerk chiplet stack. It
models how design parameters (die area, memory layers, clock frequency, bond resistance, ...)
drive the four KPIs: interactivity [tokens/s per user], throughput [tokens/s], energy
[J/token] and cost [€/token]. Every cell of the matrix holds a number that says how strongly
one parameter moves another.

## How it works in one picture

```mermaid
flowchart LR
    A["Parameters workbook<br/>(one row per parameter:<br/>role, unit, value or equation)"] --> C
    B["Dependencies workbook<br/>(one row per arrow x → y:<br/>exists, type, source)"] --> C
    C["excel_input.py<br/>reads and checks both files,<br/>parses the equations"] --> D
    D["dsm_model.py<br/>1. calculates every parameter in order<br/>2. differentiates each equation<br/>3. fills the DSM with e-values"] --> E
    E["outputs/<br/>dsm.png, dsm_interactive.html,<br/>CSV tables, issue list"]
```

1. **Parameters workbook.** Each parameter is either a *design* input (we choose a number,
   e.g. die area = 200 mm²), a *derived* quantity, or a *performance* quantity (a KPI).
   Derived and performance rows have an equation written in terms of other parameter IDs,
   for example `C_m = rho_mem*n_layer*A_mem`.
2. **Dependencies workbook.** Each row says "x influences y", with a type (spatial, data,
   thermal, power, cost) and where the information came from. If an equation uses x, the
   code adds the arrow automatically, with a warning.
3. **Calculation.** The code sorts the equations so that every input is known before it is
   used, then calculates all values at the chosen design point.
4. **Sensitivities.** For every arrow x → y it takes the partial derivative of y's equation
   and scales it:

   e<sub>y,x</sub> = (x / y) · ∂f<sub>y</sub>/∂x

   so e means: *if x goes up by 1 %, y goes up by about e %* (other inputs held fixed).
   e = +1 is proportional, e = −1 inversely proportional, e = 0 no effect at this point.
5. **DSM.** Row = the parameter that depends, column = the parameter it depends on. The
   cell colour is the dependency type and the number is e.

## Worked example (9 parameters)

The small example from our project plan (Sec. 3.5) is in [`example/`](example/).
Design point: die area A = 200 mm², n = 8 memory layers, context length L = 32,768 tokens.

![9-parameter example DSM](docs/dsm_example_9_parameters.png)

Read the row **Users that fit (U)**. Its equation is U = (C − 12.8) / (L · 8·10⁻⁶): capacity
left after the 12.8 GB of model weights, divided by the memory one user needs.

- With C = 32 GB and L = 32,768: U = (32 − 12.8) / 0.262 = **73.2 users**.
- e<sub>U,C</sub> = (C / U) · ∂U/∂C = (32 / 73.2) · (1 / 0.262) = **+1.67**. One per cent more
  capacity gives 1.67 % more users, because the weights already fill 12.8 GB, so the extra
  capacity all goes to users.
- e<sub>U,L</sub> = **−1.00**. Twice the context per user means half the users.

The full model (89 parameters) is shown in [`docs/dsm_full_model.png`](docs/dsm_full_model.png).

## Run it yourself

**Mac, VS Code:** double-click `open_in_vscode.command`. The first time it builds the Python
environment (`.venv`), then it pulls the latest version from GitHub and opens the project.
In `DSM.ipynb` click *Run All*; if VS Code asks for a kernel, choose `.venv`.

**Any system, manual setup** (Python 3.11 or newer):

```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt -r requirements-dev.txt
```

Then either open `DSM.ipynb` (VS Code or Jupyter) and run all cells, or use the terminal:

```bash
python run_model.py              # full model (combined workbooks in inputs/)
python run_model.py --mode csv   # the 9-parameter example
python -m pytest -q              # tests
```

Results go to `outputs/` (created on the first run, not stored in git). Open
`outputs/dsm_interactive.html` in a browser to hover over cells; `outputs/model_issues.csv`
lists everything that is missing or inconsistent.

## How to read the full DSM

| Cell | Meaning |
| --- | --- |
| Coloured number | dependency exists, e calculated |
| Coloured `?` | dependency exists, e not yet available |
| Grey cell | dependency type not chosen yet |
| Hatched cell | not yet known whether the dependency exists |
| `×` | dependency explicitly absent |
| Blank | pair not reviewed |
| Diagonal C / D / P | design input / derived / performance |

A feedback loop (for example heat → DRAM refresh → bandwidth → power → heat) shows up as
marks on **both** sides of the diagonal.

## Current status (6 December 2026)

- Full model (`inputs/*combined_SI_henri.xlsx`): 89 parameters, 132 dependencies.
- The power model closes two loops: the heat–refresh loop and the logic leakage loop.
  **The code has no loop solver yet**, so the 17 parameters on these loops and all KPIs
  downstream of them (interactivity, throughput, energy/token, cost/token) are still `?`.
- Cost per token = `infcostperhour / (Theta*3600)`. The hourly infrastructure cost per
  chiplet stack still needs a value.
- Not yet implemented: total (indirect) sensitivities, sequencing, clustering.

## Saving and sharing changes

Get the latest version with `git pull` before you start. After editing a workbook or the
code, rerun the model, then:

```bash
git add -A
git commit -m "Short description of what changed"
git push
```

Excel files cannot be merged by git: agree who edits which workbook, and push soon after.

## Files

| Path | Contents |
| --- | --- |
| `DSM.ipynb` | notebook: load, calculate, equations, derivatives, DSM figure, export |
| `excel_input.py` | reads and checks the workbooks, parses equations |
| `dsm_model.py` | calculation, sensitivities, results and export |
| `dsm_plot.py` | DSM figure and interactive view |
| `run_model.py` | same model from the terminal |
| `inputs/` | the two working workbooks (`*combined_SI_henri.xlsx`) and two blank templates |
| `example/` | 9-parameter example as CSV + Python equations |
| `tests/` | automated checks |
| `docs/` | figures, [input rules](docs/input_rules.md), [validation](docs/validation.md) |
