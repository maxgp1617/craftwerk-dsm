"""CSV -> symbolic equations -> evaluated RaGraph parameter DSM.

Convention: E.loc[y, x] = (x/y) * partial(f_y)/partial(x).
No total derivatives, clustering or change propagation are computed here.
"""
from __future__ import annotations

import csv
import math
import warnings
from dataclasses import dataclass, field
from pathlib import Path
from types import ModuleType

import numpy as np
import pandas as pd
import sympy as sp
from ragraph.edge import Edge
from ragraph.graph import Graph
from ragraph.node import Node

from sequencing import sequence_model

DEPENDENCY_TYPES = ("thermal", "spatial", "cost", "power", "data")
ROLES = ("design", "derived", "performance")


class ModelError(ValueError):
    """An actionable model-definition or input error."""


def read_table(path, required):
    """Semicolon CSV, like the workshops; fail on malformed rows."""
    path = Path(path)
    with path.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle, delimiter=";")
        if not reader.fieldnames or len(reader.fieldnames) != len(set(reader.fieldnames)):
            raise ModelError(f"{path.name}: missing or duplicate column headers.")
        missing = set(required) - set(reader.fieldnames)
        if missing:
            raise ModelError(f"{path.name}: missing columns {sorted(missing)}.")
        rows = []
        for line, row in enumerate(reader, 2):
            if None in row or any(value is None for value in row.values()):
                raise ModelError(f"{path.name}, line {line}: wrong number of cells.")
            rows.append({key: value.strip() for key, value in row.items()})
    return rows


def numerical(expression, values, symbols, description):
    """Evaluate only after substitution and reject complex/non-finite results."""
    try:
        # Substitute exact representations of the numerical input floats first.
        # evalf(subs=...) alone can leave a tiny nonzero residue for exact
        # cancellation, hiding zero-reference or stationary-point cases.
        substituted = expression.subs(
            {symbols[k]: sp.Rational(v) for k, v in values.items()}, simultaneous=True
        )
        number = float(substituted.evalf(17))
    except (TypeError, ValueError, ZeroDivisionError, OverflowError) as exc:
        raise ModelError(f"{description}: could not evaluate to a finite real number.") from exc
    if not math.isfinite(number):
        raise ModelError(f"{description}: result is not finite.")
    return number


@dataclass
class ModelResult:
    model: "DSMModel"
    values: dict[str, float]
    design_vector: np.ndarray
    graph: Graph
    parameters: pd.DataFrame
    dependencies: pd.DataFrame
    E: pd.DataFrame
    existence: pd.DataFrame
    types: pd.DataFrame
    issues: pd.DataFrame = field(default_factory=lambda: pd.DataFrame(
        columns=["severity", "item", "code", "message"]))

    @property
    def sequence(self):
        return self.model.sequence

    def export(self, directory):
        """Export results without changing the editable model definition."""
        directory = Path(directory)
        directory.mkdir(parents=True, exist_ok=True)
        tables = {
            "parameter_values.csv": self.parameters,
            "dependencies_evaluated.csv": self.dependencies,
            "E_direct.csv": self.E,
            "dependency_exists.csv": self.existence,
            "dependency_types.csv": self.types,
            "model_issues.csv": self.issues,
        }
        sequence = self.sequence.table().set_index("id")
        if "calculation_status" in self.parameters:
            sequence = sequence.join(self.parameters[["calculation_status", "reason"]])
        tables["calculation_sequence.csv"] = sequence
        tables["feedback_blocks.csv"] = sequence.loc[sequence["coupled"].astype(bool)]
        cycles = [dict(block=self.sequence.blocks.index(block) + 1,
                       example_cycle=" -> ".join(cycle))
                  for block, cycle in zip(self.sequence.feedback_blocks, self.sequence.cycle_examples())]
        tables["feedback_cycles.csv"] = pd.DataFrame(cycles, columns=["block", "example_cycle"])
        tables["equation_structure_sequenced.csv"] = self.sequence.matrix()
        if "limit_status" in self.parameters:
            # Always written (empty when nothing is exceeded) so no stale traceback remains.
            from limits import limit_traceback
            tables["limit_traceback.csv"] = limit_traceback(self).set_index("limited_parameter")
            # Memory capacity vs requested users, memory bandwidth vs compute (empty if IDs are absent).
            from regimes import operating_regime, regime_table
            tables["operating_regime.csv"] = regime_table(operating_regime(self))
        for name, matrix in [("E_sequenced.csv", self.E),
                             ("dependency_exists_sequenced.csv", self.existence),
                             ("dependency_types_sequenced.csv", self.types)]:
            tables[name] = matrix.loc[list(self.sequence.order), list(self.sequence.order)]
        for name, table in tables.items():
            table.to_csv(directory / name, sep=";", index=True, encoding="utf-8")
        pd.DataFrame(self.design_vector, columns=self.model.design_ids).to_csv(
            directory / "design_vector_used.csv", sep=";", index=False
        )
        return directory


class DSMModel:
    @classmethod
    def from_excel(cls, parameters_path, dependencies_path, *,
                   parameters_sheet="Parameters", dependencies_sheet="Dependencies"):
        """Load the supplied Excel templates, allowing an incomplete inventory."""
        from excel_input import ExcelDSMModel
        return ExcelDSMModel(parameters_path, dependencies_path,
                             parameters_sheet=parameters_sheet,
                             dependencies_sheet=dependencies_sheet)

    def __init__(self, folder="."):
        self.folder = Path(folder).resolve()
        self.parameter_rows = read_table(
            self.folder / "data/parameters.csv",
            ["id", "name", "role", "component", "unit", "domain", "integer"],
        )
        self.ids = [row["id"] for row in self.parameter_rows]
        if not self.ids or len(set(self.ids)) != len(self.ids):
            raise ModelError("parameters.csv: parameter IDs must be nonempty and unique.")
        self.meta = {row["id"]: row for row in self.parameter_rows}
        for row in self.parameter_rows:
            key = row["id"]
            if not key.isidentifier():
                raise ModelError(f"Parameter ID {key!r} must be a Python identifier.")
            if row["role"] not in ROLES:
                raise ModelError(f"{key}: role must be one of {ROLES}.")
            if row["domain"] not in ("positive", "nonnegative", "real"):
                raise ModelError(f"{key}: domain must be positive, nonnegative or real.")
            if row["integer"] not in ("0", "1"):
                raise ModelError(f"{key}: integer must be 0 or 1.")
        self.design_ids = [k for k in self.ids if self.meta[k]["role"] == "design"]
        if not self.design_ids:
            raise ModelError("At least one design parameter is required.")
        self.symbols = {key: sp.Symbol(key, real=True) for key in self.ids}

        # Reload the developer file on every model load, including during Run All.
        # This is trusted Python source, not a user-entered expression or CSV eval.
        source = self.folder / "equations.py"
        self.equation_module = ModuleType("project_equations")
        self.equation_module.__file__ = str(source)
        exec(compile(source.read_text(encoding="utf-8"), str(source), "exec"),
             self.equation_module.__dict__)
        equations = self.equation_module.build_equations(self.symbols)
        expected = set(self.ids) - set(self.design_ids)
        if set(equations) != expected:
            raise ModelError(
                "Provide one equation for every derived/performance parameter and none "
                f"for design inputs. Missing: {sorted(expected - set(equations))}; "
                f"unexpected: {sorted(set(equations) - expected)}."
            )
        self.equations = {key: sp.sympify(expr) for key, expr in equations.items()}
        self.parents = {key: set() for key in self.ids}
        for key, expression in self.equations.items():
            unknown = expression.free_symbols - set(self.symbols.values())
            if unknown:
                raise ModelError(f"Equation for {key} has unknown symbols: {unknown}.")
            self.parents[key] = {str(symbol) for symbol in expression.free_symbols}
        self.sequence = sequence_model(self)
        self.evaluation_order = list(self.sequence.order)
        if self.sequence.feedback_blocks:
            raise ModelError(
                f"Circular equations detected in block: {', '.join(self.sequence.feedback_blocks[0])}. "
                "This first version evaluates acyclic equation chains; "
                "coupled feedback needs a separate solver."
            )

        self.dependency_rows = read_table(
            self.folder / "data/dependencies.csv", ["source", "target", "exists", "type"]
        )
        seen, declared = set(), set()
        for row in self.dependency_rows:
            x, y = row["source"], row["target"]
            pair = (x, y)
            if x not in self.meta or y not in self.meta:
                raise ModelError(f"Dependency {x} -> {y} references an unknown parameter.")
            if pair in seen:
                raise ModelError(f"Duplicate dependency {x} -> {y}.")
            seen.add(pair)
            if row["exists"] not in ("0", "1"):
                raise ModelError(f"{x} -> {y}: exists must be 0 or 1.")
            row["type"] = row["type"].lower()
            if row["type"] and row["type"] not in DEPENDENCY_TYPES:
                raise ModelError(f"{x} -> {y}: type must be one of {DEPENDENCY_TYPES}.")
            if row["exists"] == "1":
                if row["type"] not in DEPENDENCY_TYPES:
                    raise ModelError(f"{x} -> {y}: an existing dependency needs a type.")
                if y in self.design_ids:
                    raise ModelError(
                        f"{x} -> {y}: design inputs are independent. To calculate {y}, "
                        "change its role and supply an equation."
                    )
                declared.add(pair)
        mathematical = {(x, y) for y, inputs in self.parents.items() for x in inputs}
        if declared != mathematical:
            raise ModelError(
                "Dependency table and equations disagree. "
                f"Missing or disabled equation inputs: {sorted(mathematical - declared)}; "
                f"declared but unused inputs: {sorted(declared - mathematical)}. "
                "Update the table and equation together; do not hide an equation input."
            )
        self.partials = {
            (x, y): sp.diff(self.equations[y], self.symbols[x])
            for x, y in declared
        }

    def read_design_vector(self):
        path = self.folder / "data/design_vector.csv"
        with path.open(encoding="utf-8-sig", newline="") as handle:
            rows = list(csv.reader(handle, delimiter=";"))
        if len(rows) != 2 or [s.strip() for s in rows[0]] != self.design_ids:
            raise ModelError(
                "design_vector.csv must have a header in this exact order: "
                f"{';'.join(self.design_ids)}, followed by ONE numerical row."
            )
        return self._vector([rows[1]])

    def _vector(self, vector):
        try:
            vector = np.asarray(vector, dtype=float)
        except (TypeError, ValueError) as exc:
            raise ModelError("The design vector must contain numbers; use decimal points.") from exc
        expected = (1, len(self.design_ids))
        if vector.shape != expected:
            raise ModelError(f"Design vector must have shape {expected}, received {vector.shape}.")
        if not np.isfinite(vector).all():
            raise ModelError("Design vector contains NaN or infinity.")
        return vector.copy()

    def _check_value(self, key, value):
        row = self.meta[key]
        if not math.isfinite(value):
            raise ModelError(f"{key} must be finite.")
        if row["domain"] == "positive" and value <= 0:
            raise ModelError(f"{key} ({row['name']}) must be greater than zero; received {value}.")
        if row["domain"] == "nonnegative" and value < 0:
            raise ModelError(f"{key} ({row['name']}) must be nonnegative; received {value}.")
        if row["integer"] == "1" and not float(value).is_integer():
            raise ModelError(f"{key} ({row['name']}) must be an integer; received {value}.")

    def evaluate(self, design_vector=None):
        vector = self.read_design_vector() if design_vector is None else self._vector(design_vector)
        values = dict(zip(self.design_ids, map(float, vector[0])))
        for key, value in values.items():
            self._check_value(key, value)
        for key in self.evaluation_order:
            if key in self.equations:
                values[key] = numerical(
                    self.equations[key], values, self.symbols, f"Equation for {key}"
                )
                validator = getattr(self.equation_module, "validate_state", None)
                if validator:
                    try:
                        validator(values)
                    except ValueError as exc:
                        raise ModelError(str(exc)) from exc
                self._check_value(key, values[key])

        E = pd.DataFrame(0.0, index=self.ids, columns=self.ids)
        existence = pd.DataFrame(0, index=self.ids, columns=self.ids)
        types = pd.DataFrame("", index=self.ids, columns=self.ids)
        records = []
        for row in self.dependency_rows:
            x, y = row["source"], row["target"]
            exists = int(row["exists"])
            derivative, raw, e = "", math.nan, math.nan
            status = "absent"
            if exists:
                derivative = str(self.partials[(x, y)])
                raw = numerical(self.partials[(x, y)], values, self.symbols,
                                f"Partial derivative {x} -> {y}")
                status = "ok"
                if values[x] == 0 or values[y] == 0:
                    status = "undefined_zero_reference"
                    warnings.warn(
                        f"{x} -> {y}: relative sensitivity undefined at a zero reference; "
                        "the raw partial derivative is retained.", RuntimeWarning,
                    )
                else:
                    e = values[x] / values[y] * raw
                    if not math.isfinite(e):
                        raise ModelError(f"{x} -> {y}: normalised sensitivity is not finite.")
                E.loc[y, x] = e
                existence.loc[y, x] = 1
                types.loc[y, x] = row["type"]
            records.append({**row, "exists": exists, "partial_symbolic": derivative,
                            "partial_value": raw, "e": e, "e_status": status})
        for table in (E, existence, types):
            table.index.name = "dependent_parameter"
            table.columns.name = "influencing_parameter"
        dependencies = pd.DataFrame(records, columns=[
            "source", "target", "exists", "type", "note", "partial_symbolic",
            "partial_value", "e", "e_status",
        ])
        parameters = pd.DataFrame(self.parameter_rows).set_index("id")
        parameters["value"] = pd.Series(values)
        parameters["equation"] = pd.Series({k: str(v) for k, v in self.equations.items()})
        parameters["equation"] = parameters["equation"].fillna("user input")
        graph = self._graph(values, dependencies)
        return ModelResult(self, values, vector, graph, parameters, dependencies, E, existence, types)

    def _graph(self, values, dependencies):
        graph = Graph(name="Craftwerk parameter DSM")
        for key in self.ids:
            row = self.meta[key]
            graph.add_node(Node(
                key, kind="parameter", labels=[row["role"]], weights={"value": values[key]},
                annotations={"display_name": row["name"], "role": row["role"],
                             "component": row["component"], "unit": row["unit"]},
            ))
        for row in dependencies.to_dict("records"):
            if not row["exists"]:
                continue
            weights = {"exists": 1, "partial": row["partial_value"]}
            if math.isfinite(row["e"]):
                weights["e"] = float(row["e"])
            graph.add_edge(Edge(
                graph[row["source"]], graph[row["target"]], kind=row["type"],
                labels=[row["type"]], weights=weights,
                annotations={"partial_symbolic": row["partial_symbolic"],
                             "e_status": row["e_status"], "note": row["note"]},
            ))
        return graph
