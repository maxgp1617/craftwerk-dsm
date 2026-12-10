"""Read the parameter/dependency workbooks as a partially defined model.

Excel is read only. Equations are parsed by a restricted AST interpreter:
no eval, attribute access, imports, spreadsheet formulas or arbitrary functions.
Unknown metadata/values/relations are explicit states, never numeric defaults.
"""
from __future__ import annotations

import ast
import keyword
import math
import re
from pathlib import Path

import numpy as np
import pandas as pd
import sympy as sp
from openpyxl import load_workbook
from ragraph.edge import Edge
from ragraph.graph import Graph
from ragraph.node import Node

from dsm_model import DEPENDENCY_TYPES, ModelError, ModelResult, numerical
from sequencing import sequence_dependencies, sequence_model
from coupled_solver import solve_coupled_block

PARAMETER_COLUMNS = (
    "id name component role data_type unit numeric_value choice_value category_list "
    "equation value_status equation_status minimum maximum source notes"
).split()
DEPENDENCY_COLUMNS = "source_id target_id exists type status source notes".split()
# Optional parameter columns: read when the workbook has them, blank otherwise.
OPTIONAL_PARAMETER_COLUMNS = ["design_parameter_type"]
FUNCTIONS = {k: getattr(sp, k) for k in ("sqrt", "exp", "log", "Abs", "Min", "Max", "sin", "cos", "tan")}
VALUE_STATES = {"known", "estimated", "unknown", "not_applicable"}


def text(value):
    return "" if value is None else str(value).strip()


def read_sheet(path, sheet_name, columns, optional=()):
    """Find the header (row 7 in the supplied files), ignoring guide/example tabs.

    `optional` columns are read when present exactly once; rows are kept or skipped on the
    required columns only.
    """
    path = Path(path).resolve()
    if not path.is_file():
        raise ModelError(f"Workbook not found: {path.name}. Put it in inputs/ or change its path.")
    try:
        wb = load_workbook(path, read_only=False, data_only=False)
    except Exception as exc:
        raise ModelError(f"Cannot open workbook {path.name}: {exc}") from exc
    try:
        if sheet_name not in wb.sheetnames:
            raise ModelError(f"{path.name}: sheet {sheet_name!r} is missing.")
        sheet = wb[sheet_name]
        header = None
        for row in sheet.iter_rows(min_row=1, max_row=min(50, sheet.max_row)):
            names = [text(c.value).lower() for c in row]
            if set(columns).issubset(names):
                if any(names.count(c) != 1 for c in columns):
                    raise ModelError(f"{sheet_name}: duplicate column headers.")
                header = row[0].row
                mapping = {name: names.index(name) for name in columns}
                mapping.update({name: names.index(name) for name in optional if names.count(name) == 1})
                break
        if header is None:
            raise ModelError(f"{sheet_name}: required headers not found. Use the supplied template.")
        records = []
        for row in sheet.iter_rows(min_row=header + 1):
            values = {name: row[index].value for name, index in mapping.items()}
            if all(values[name] is None or text(values[name]) == "" for name in columns):
                continue
            values["_row"] = row[0].row
            values["_formulas"] = {name for name, index in mapping.items() if row[index].data_type == "f"}
            records.append(values)
        choices = {}
        for name, defined in wb.defined_names.items():
            try:
                cells = []
                for tab, address in defined.destinations:
                    for row in wb[tab][address]:
                        for cell in row:
                            if cell.value is not None:
                                cells.append(cell.value)
                choices[name] = cells
            except (TypeError, ValueError, KeyError, AttributeError):
                continue
        return records, choices
    finally:
        wb.close()


def parse_equation(source, symbols):
    """RHS-only grammar shared with the equation guide in the workbook."""
    if source.startswith("="):
        raise ModelError("Enter RHS text without a leading '=' or Excel cell references.")
    if len(source) > 5000:
        raise ModelError("Equation exceeds the supported 5000-character limit.")
    try:
        tree = ast.parse(source, mode="eval")
    except (SyntaxError, RecursionError) as exc:
        raise ModelError("Invalid equation syntax. Use an RHS expression such as A*n.") from exc
    if sum(1 for _ in ast.walk(tree)) > 1000:
        raise ModelError("Equation is too complex; split it into intermediate parameters.")

    def visit(node):
        if isinstance(node, ast.Constant) and type(node.value) in (int, float):
            if isinstance(node.value, float) and not math.isfinite(node.value):
                raise ModelError("Equation constants must be finite.")
            return sp.Rational(str(node.value))
        if isinstance(node, ast.Name):
            if node.id in symbols:
                return symbols[node.id]
            if node.id == "pi":
                return sp.pi
            raise ModelError(f"Unknown parameter ID {node.id!r}; add it to the inventory or correct the equation.")
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
            return visit(node.operand) * (-1 if isinstance(node.op, ast.USub) else 1)
        if isinstance(node, ast.BinOp):
            a, b = visit(node.left), visit(node.right)
            if isinstance(node.op, ast.Add): return a + b
            if isinstance(node.op, ast.Sub): return a - b
            if isinstance(node.op, ast.Mult): return a * b
            if isinstance(node.op, ast.Div): return a / b
            if isinstance(node.op, ast.Pow): return a ** b
            raise ModelError("Supported operators are +, -, *, / and **. Use ** instead of ^.")
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            if node.func.id not in FUNCTIONS or node.keywords:
                raise ModelError("Supported functions: " + ", ".join(FUNCTIONS))
            return FUNCTIONS[node.func.id](*(visit(a) for a in node.args))
        raise ModelError("Only parameter IDs, numbers, arithmetic and documented mathematical functions are allowed.")
    try:
        return sp.sympify(visit(tree.body))
    except ModelError:
        raise
    except (TypeError, ValueError, ZeroDivisionError, RecursionError) as exc:
        raise ModelError(f"Could not form a symbolic equation: {exc}") from exc


def cyclic_nodes(parents):
    """Return only cycle members, excluding downstream blocked parameters."""
    return {key for block in sequence_dependencies(parents, parents).feedback_blocks for key in block}


class ExcelDSMModel:
    mode = "excel"

    def __init__(self, parameters_path, dependencies_path, *,
                 parameters_sheet="Parameters", dependencies_sheet="Dependencies"):
        self.folder = Path(parameters_path).resolve().parent
        self.input_paths = [str(Path(p).resolve()) for p in (parameters_path, dependencies_path)]
        self._issues = []
        rows, self.choices = read_sheet(parameters_path, parameters_sheet, PARAMETER_COLUMNS,
                                        optional=OPTIONAL_PARAMETER_COLUMNS)
        dependencies, _ = read_sheet(dependencies_path, dependencies_sheet, DEPENDENCY_COLUMNS)
        self.parameter_rows, self.meta = [], {}
        for source in rows:
            row = {k: text(source.get(k)) for k in PARAMETER_COLUMNS + OPTIONAL_PARAMETER_COLUMNS}
            row.update({"_row": source["_row"], "_formulas": source["_formulas"]})
            key = row["id"]
            if not key:
                self.issue("warning", f"parameter row {row['_row']}", "missing_id", "Row ignored because its parameter ID is blank.")
                continue
            if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*", key) or keyword.iskeyword(key) or key in {*FUNCTIONS, "pi"}:
                raise ModelError(f"Parameter ID {key!r}: use a unique ASCII name starting with a letter; avoid function names and Python keywords.")
            if key in self.meta:
                raise ModelError(f"Duplicate parameter ID {key!r}. IDs must be unique.")
            row["name"] = row["name"] or key
            for field, permitted, default in [
                ("role", {"design", "derived", "performance", "unknown"}, "unknown"),
                ("data_type", {"continuous", "integer", "binary", "categorical", "unknown"}, "unknown"),
            ]:
                row[field] = row[field].lower() or default
                if row[field] not in permitted:
                    raise ModelError(f"{key}: invalid {field} {row[field]!r}. Use the template dropdown.")
            for field, content in [("value_status", row["numeric_value"] or row["choice_value"]), ("equation_status", row["equation"])]:
                row[field] = row[field].lower()
                if not row[field]:
                    row[field] = "estimated" if content else "unknown"
                    if content:
                        self.issue("warning", key, "status_inferred", f"Blank {field} interpreted as estimated; set it explicitly in Excel.")
                if row[field] not in VALUE_STATES:
                    raise ModelError(f"{key}: invalid {field} {row[field]!r}.")
            row["domain"] = "real"
            row["integer"] = str(int(row["data_type"] in {"integer", "binary"}))
            self.parameter_rows.append(row); self.meta[key] = row
        self.ids = list(self.meta)
        self.symbols = {key: sp.Symbol(key, real=True) for key in self.ids}
        self.design_ids = [k for k in self.ids if self.meta[k]["role"] == "design" and self.meta[k]["data_type"] in {"continuous", "integer", "binary"}]
        self.equations, self.parents, self.definition_errors = {}, {k: set() for k in self.ids}, {}
        for key in self.ids:
            row = self.meta[key]
            if row["unit"].lower() in {"c", "°c", "degc", "celsius", "degrees celsius"}:
                self.definition_errors[key] = ("invalid_unit", "Use kelvin (K) for absolute temperatures; convert the equation and input value together.")
            for bound in ("minimum", "maximum"):
                if row[bound]:
                    try: row[bound] = self.number(row[bound], f"{key} {bound}")
                    except ModelError as exc: self.definition_errors[key] = ("invalid_bounds", str(exc))
            if isinstance(row["minimum"], float) and isinstance(row["maximum"], float) and row["minimum"] > row["maximum"]:
                self.definition_errors[key] = ("invalid_bounds", "minimum exceeds maximum.")
            if row["equation"]:
                if row["role"] == "design":
                    self.definition_errors[key] = ("equation_on_design", "Design inputs are independent. Change the role if this quantity must be calculated.")
                else:
                    try:
                        self.equations[key] = parse_equation(row["equation"], self.symbols)
                        self.parents[key] = {str(s) for s in self.equations[key].free_symbols}
                    except ModelError as exc:
                        self.definition_errors[key] = ("invalid_equation", str(exc))
        self.dependency_rows = self._dependencies(dependencies)
        self.sequence = sequence_model(self)
        self.evaluation_order = []
        self.partials = {(x, y): sp.diff(expr, self.symbols[x])
                         for y, expr in self.equations.items() for x in self.parents[y]
                         if self.meta[x]["data_type"] != "categorical"}

    def issue(self, severity, item, code, message):
        self._issues.append(dict(severity=severity, item=item, code=code, message=message))

    @staticmethod
    def number(value, name):
        try:
            number = float(value)
        except (ValueError, TypeError) as exc:
            raise ModelError(f"{name}: enter a number using a decimal point, or leave it blank.") from exc
        if not math.isfinite(number): raise ModelError(f"{name} must be finite.")
        return number

    def _dependencies(self, records):
        pairs = {}
        for original in records:
            x, y = text(original["source_id"]), text(original["target_id"])
            if x not in self.meta or y not in self.meta:
                self.issue("error", f"dependency row {original['_row']}", "unknown_endpoint", f"Unrecognised or missing ID in {x!r} -> {y!r}; row omitted from the graph.")
                continue
            pair = (x, y)
            if pair in pairs: raise ModelError(f"Duplicate dependency {x} -> {y}. Use one type per directed pair.")
            exists = text(original["exists"]).lower()
            if exists in {"1", "1.0", "yes", "true"}: exists = 1.0
            elif exists in {"0", "0.0", "no", "false"}: exists = 0.0
            elif exists in {"", "unknown"}: exists = math.nan
            else: raise ModelError(f"{x} -> {y}: exists must be 1, 0 or unknown.")
            kind = text(original["type"]).lower() or "unknown"
            if kind not in {*DEPENDENCY_TYPES, "unknown"}: raise ModelError(f"{x} -> {y}: invalid dependency type {kind!r}.")
            status = text(original["status"]).lower() or "unknown"
            if status not in {"confirmed", "assumed", "unknown"}: raise ModelError(f"{x} -> {y}: invalid evidence status {status!r}.")
            pairs[pair] = dict(source=x, target=y, exists=exists, type=kind, status=status,
                               note=text(original["notes"]), evidence_source=text(original["source"]),
                               origin="declared", _row=original["_row"])
        for y in self.ids:
            for x in sorted(self.parents[y]):
                pair = (x, y)
                if pair not in pairs:
                    pairs[pair] = dict(source=x, target=y, exists=1.0, type="unknown", status="assumed",
                                       note="Direct input inferred from equation; assign a dependency type in Excel.",
                                       evidence_source="equation", origin="inferred", _row="")
                    self.issue("warning", f"{x} -> {y}", "dependency_inferred", "Equation contains this direct input; added to the evaluated DSM with type unknown.")
                elif pairs[pair]["exists"] == 0:
                    self.definition_errors[y] = ("inconsistent_dependency", f"Equation uses {x}, but its direct dependency is explicitly marked absent.")
                elif math.isnan(pairs[pair]["exists"]):
                    pairs[pair]["exists"] = 1.0
                    pairs[pair]["origin"] = "inferred_from_unresolved"
                    self.issue("warning", f"{x} -> {y}", "existence_inferred", "Equation establishes this direct dependence; evaluated existence is 1. Workbook was not changed.")
        for (x, y), row in pairs.items():
            if row["exists"] == 1:
                if self.meta[y]["role"] == "design":
                    self.definition_errors[y] = ("incoming_design_dependency", f"Independent input {y} has a declared incoming dependency from {x}.")
                elif y in self.equations and x not in self.parents[y]:
                    code = "configuration_required" if self.meta[x]["data_type"] == "categorical" else "inconsistent_dependency"
                    self.definition_errors[y] = (code, f"Declared dependency {x} -> {y} is not represented in its equation. Complete the relation or configuration first.")
        return list(pairs.values())

    def _check(self, key, value, limits=True):
        """Reject impossible values. Input limits are hard; calculated limits are reported by _limit."""
        row = self.meta[key]
        if row["data_type"] in {"integer", "binary"} and not float(value).is_integer():
            raise ModelError(f"{key} must have an integer value.")
        if row["data_type"] == "binary" and value not in (0, 1): raise ModelError(f"{key} must be 0 or 1.")
        if row["unit"].lower() in {"k", "kelvin"} and value <= 0: raise ModelError(f"{key}: absolute temperature must be greater than 0 K.")
        if limits and isinstance(row["minimum"], float) and value < row["minimum"]: raise ModelError(f"{key} is below its minimum {row['minimum']}.")
        if limits and isinstance(row["maximum"], float) and value > row["maximum"]: raise ModelError(f"{key} is above its maximum {row['maximum']}.")

    def _limit(self, key, value):
        """Return the exceeded limit of a calculated value, or None. The value itself is kept."""
        row = self.meta[key]
        for bound, side, exceeded in (("maximum", "above", value > row["maximum"] if isinstance(row["maximum"], float) else False),
                                      ("minimum", "below", value < row["minimum"] if isinstance(row["minimum"], float) else False)):
            if exceeded:
                limit = row[bound]
                unit = f" {row['unit']}" if row["unit"] not in {"", "-"} else ""
                relative = f" ({value / limit - 1:+.1%})" if limit != 0 else ""
                message = (f"{key} = {value:.6g}{unit} is {side} its {bound} {limit:.6g}{unit} "
                           f"by {abs(value - limit):.4g}{unit}{relative}. Calculation continues; see limit_traceback.csv.")
                return dict(bound=bound, limit=limit, status=f"{side} {bound}", message=message)
        return None

    def read_design_vector(self):
        values = []
        for key in self.design_ids:
            row = self.meta[key]
            raw = row["choice_value"] if row["data_type"] == "binary" else row["numeric_value"]
            try: value = self.number(raw, key) if raw and row["value_status"] in {"known", "estimated"} else math.nan
            except ModelError: value = math.nan
            values.append(value)
        return np.array([values], dtype=float)

    def evaluate(self, design_vector=None):
        issues = list(self._issues)
        values = {key: math.nan for key in self.ids}
        status, reasons = {}, {}
        override = {}
        if design_vector is not None:
            vector = np.asarray(design_vector, dtype=float)
            if vector.shape != (1, len(self.design_ids)) or np.isinf(vector).any():
                raise ModelError(f"Design vector must have shape (1, {len(self.design_ids)}); use NaN for pending numerical inputs.")
            override = dict(zip(self.design_ids, vector[0]))
        limit_status = {}
        def mark(key, state, reason, severity="pending"):
            status[key], reasons[key] = state, reason
            issues.append(dict(severity=severity, item=key, code=state, message=reason))
        def flag_limit(key):
            # A calculated value outside its Excel min/max is kept and labelled, so its
            # sensitivities and the downstream KPIs stay available for the traceback.
            exceeded = self._limit(key, values[key])
            limit_status[key] = exceeded["status"] if exceeded else "within limits"
            if exceeded:
                reasons[key] = ("Limit exceeded: " + exceeded["message"] + (" " + reasons[key] if reasons[key] else "")).strip()
                issues.append(dict(severity="warning", item=key, code="limit_exceeded", message=exceeded["message"]))
        for key in self.ids:
            row = self.meta[key]
            if key in self.definition_errors:
                code, reason = self.definition_errors[key]; mark(key, code, reason, "error"); continue
            if row["role"] == "unknown": mark(key, "missing_role", "Choose a parameter role."); continue
            if row["data_type"] == "unknown": mark(key, "missing_data_type", "Choose a data type."); continue
            if row["role"] != "design":
                if key not in self.equations or row["equation_status"] not in {"known", "estimated"}:
                    mark(key, "missing_equation", "Supply an equation and mark it known or estimated.")
                elif row["data_type"] == "categorical":
                    mark(key, "configuration_required", "Categorical calculated quantities require explicit configuration logic.")
                elif any(self.meta[p]["data_type"] == "categorical" for p in self.parents[key]):
                    mark(key, "configuration_required", "Equation references a category label. Implement the category's configuration first.")
                continue
            dtype = row["data_type"]
            if key in override:
                raw = override[key]
                missing = math.isnan(raw)
            else:
                raw = row["choice_value"] if dtype in {"binary", "categorical"} else row["numeric_value"]
                missing = raw == "" or row["value_status"] not in {"known", "estimated"}
            if missing:
                mark(key, "missing_value", "Supply an input value and mark it known or estimated."); continue
            try:
                if ({"choice_value", "numeric_value"} & row["_formulas"]) and key not in override:
                    raise ModelError("Input cells must contain literal values, not Excel formulas.")
                if dtype == "categorical":
                    options = self.choices.get(row["category_list"])
                    if options is None or text(raw) not in {text(v) for v in options}:
                        raise ModelError("Select a valid category_list and a choice_value from that list.")
                    value = text(raw)
                else:
                    value = self.number(raw, key); self._check(key, value)
                values[key] = value; status[key] = "available"; reasons[key] = ""
            except ModelError as exc:
                mark(key, "invalid_value", str(exc), "error")
        # Remove inactive equations from execution, retaining their display structure.
        active_parents = {k: self.parents[k] if k in self.equations and k not in status else set() for k in self.ids}
        execution = sequence_dependencies(self.ids, active_parents)
        self.evaluation_order = []
        for block in execution.blocks:
            if block in execution.feedback_blocks:
                # Feedback loop: these parameters need each other, so they are
                # calculated together by repeated substitution (coupled_solver.py).
                outside = sorted({p for k in block for p in self.parents[k]} - set(block), key=self.ids.index)
                pending = [p for p in outside if status.get(p) != "available"]
                if pending:
                    for key in block:
                        mark(key, "blocked", "Feedback loop waiting for: " + ", ".join(pending))
                    continue
                try:
                    solved, sweeps, step = solve_coupled_block(block, self.equations, self.symbols,
                                                               {p: values[p] for p in outside})
                except ValueError as exc:
                    for key in block:
                        mark(key, "loop_not_solved", f"Feedback loop not solved: {exc}", "error")
                    continue
                for key in block:
                    try:
                        self._check(key, solved[key], limits=False)
                        values[key] = solved[key]; status[key] = "available"
                        reasons[key] = f"Solved together with its feedback loop ({len(block)} parameters, {sweeps} sweeps, step {step:g})."
                        flag_limit(key)
                    except ModelError as exc:
                        mark(key, "invalid_result", str(exc), "error")
                    self.evaluation_order.append(key)
                issues.append(dict(severity="info", item="feedback loop: " + ", ".join(block), code="loop_solved",
                                   message=f"{len(block)} parameters solved together in {sweeps} sweeps (step {step:g})."))
                continue
            key = block[0]
            if key in status:
                continue
            pending = [p for p in self.ids if p in self.parents[key] and status.get(p) != "available"]
            if pending:
                mark(key, "blocked", "Waiting for: " + ", ".join(pending))
                continue
            try:
                numeric = {k: v for k, v in values.items() if isinstance(v, (int, float)) and math.isfinite(v)}
                value = numerical(self.equations[key], numeric, self.symbols, f"Equation for {key}")
                self._check(key, value, limits=False)
                values[key] = value; status[key] = "available"; reasons[key] = ""
                flag_limit(key)
            except ModelError as exc:
                mark(key, "invalid_result", str(exc), "error")
            self.evaluation_order.append(key)
        vector = np.array([[values[k] if status[k] == "available" else math.nan for k in self.design_ids]], dtype=float)
        parameter_rows = [{k: v for k, v in row.items() if not k.startswith("_")} for row in self.parameter_rows]
        parameters = pd.DataFrame(parameter_rows, columns=PARAMETER_COLUMNS).set_index("id")
        parameters["value"] = pd.Series(values, dtype=object)
        parameters["calculation_status"] = pd.Series(status, dtype=str)
        parameters["reason"] = pd.Series(reasons, dtype=str)
        parameters["limit_status"] = pd.Series(limit_status, dtype=str).reindex(parameters.index).fillna("")
        E = pd.DataFrame(math.nan, index=self.ids, columns=self.ids)
        existence = E.copy(); types = pd.DataFrame("unknown", index=self.ids, columns=self.ids)
        for key in self.ids: E.loc[key, key] = 0; existence.loc[key, key] = 0; types.loc[key, key] = ""
        records = []
        numeric = {k: v for k, v in values.items() if isinstance(v, (int, float)) and math.isfinite(v)}
        for row in self.dependency_rows:
            x, y, exists = row["source"], row["target"], row["exists"]
            derivative, raw, e = "", math.nan, math.nan
            state = "unknown_existence" if math.isnan(exists) else "absent" if exists == 0 else "pending_equation"
            if exists == 0: E.loc[y, x] = 0
            elif exists == 1:
                partial = self.partials.get((x, y))
                if partial is not None:
                    derivative = str(partial)
                    try: raw = numerical(partial, numeric, self.symbols, f"Partial {x} -> {y}")
                    except ModelError: pass
                if self.meta[x]["data_type"] == "categorical": state = "categorical_configuration"
                elif y in self.definition_errors: state = self.definition_errors[y][0]
                elif status.get(y) != "available" or status.get(x) != "available": state = "pending_values" if partial is not None else state
                elif partial is not None:
                    if values[x] == 0 or values[y] == 0: state = "undefined_zero_reference"
                    elif self._nonsmooth(self.equations[y], numeric): state = "nondifferentiable_point"
                    elif not math.isfinite(raw): state = "derivative_unavailable"
                    else:
                        e = values[x] / values[y] * raw
                        if math.isfinite(e): state = "ok"
                        else: e, state = math.nan, "derivative_unavailable"
                E.loc[y, x] = e
            existence.loc[y, x] = exists
            types.loc[y, x] = row["type"]
            records.append({**{k: v for k, v in row.items() if not k.startswith("_")},
                            "partial_symbolic": derivative, "partial_value": raw, "e": e, "e_status": state})
            if math.isnan(exists):
                issues.append(dict(severity="pending", item=f"{x} -> {y}", code="unknown_existence", message="Whether this direct relationship exists is unresolved."))
            if exists == 1 and row["type"] == "unknown":
                issues.append(dict(severity="pending", item=f"{x} -> {y}", code="unknown_type", message="Assign thermal, spatial, cost, power or data when the mechanism is established."))
            if exists == 1 and state != "ok":
                issues.append(dict(severity="pending", item=f"{x} -> {y}", code=state, message="Numerical e-value unavailable; see parameter status and equation."))
        dependencies = pd.DataFrame(records, columns=["source", "target", "exists", "type", "status", "note", "evidence_source", "origin", "partial_symbolic", "partial_value", "e", "e_status"])
        for table in (E, existence, types):
            table.index.name = "dependent_parameter"; table.columns.name = "influencing_parameter"
        graph = self._graph(values, status, dependencies)
        if not self.ids:
            issues.append(dict(severity="info", item="workbook", code="empty_inventory", message="No parameter rows entered. Fill the Parameters sheet from row 8 onward, save, and rerun."))
        issue_table = pd.DataFrame(issues, columns=["severity", "item", "code", "message"]).drop_duplicates(ignore_index=True)
        return ModelResult(self, values, vector, graph, parameters, dependencies, E, existence, types, issue_table)

    def _nonsmooth(self, expr, numeric):
        for term in expr.atoms(sp.Abs, sp.Min, sp.Max):
            try: args = [numerical(a, numeric, self.symbols, "Branch") for a in term.args]
            except ModelError: return False
            if term.func == sp.Abs and args[0] == 0: return True
            if term.func in (sp.Min, sp.Max):
                active = min(args) if term.func == sp.Min else max(args)
                if args.count(active) > 1: return True
        return False

    def _graph(self, values, status, dependencies):
        graph = Graph(name="Craftwerk parameter DSM")
        for key in self.ids:
            row = self.meta[key]; value = values[key]
            weights = {"value": float(value)} if isinstance(value, (int, float)) and math.isfinite(value) else {}
            graph.add_node(Node(key, kind="parameter", labels=[row["role"]], weights=weights,
                                annotations={"display_name": row["name"], "role": row["role"], "component": row["component"], "unit": row["unit"], "value": str(value), "calculation_status": status[key]}))
        for row in dependencies.to_dict("records"):
            if row["exists"] == 0: continue
            weights = {}
            for field in ("exists", "e", "partial_value"):
                if math.isfinite(row[field]): weights["partial" if field == "partial_value" else field] = float(row[field])
            kind = row["type"] if row["exists"] == 1 else "unresolved"
            graph.add_edge(Edge(graph[row["source"]], graph[row["target"]], kind=kind, labels=[kind], weights=weights,
                                annotations={"e_status": row["e_status"], "partial_symbolic": row["partial_symbolic"], "note": row["note"], "origin": row["origin"]}))
        return graph
