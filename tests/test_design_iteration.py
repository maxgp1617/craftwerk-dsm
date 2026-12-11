"""The KPI-DSM-guided design iterations (design_iteration.py) do what the slides claim."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from compare_modes import DESIGN_PARAMETER_TYPES, design_parameter_type
from design_iteration import STEPS, design_after, iteration_tables, run_iterations
from dsm_model import DSMModel
from limits import exceeded_limits
from regimes import BANDWIDTH_BOUND, COMPUTE_BOUND, operating_regime

MODEL = DSMModel.from_excel(ROOT / "inputs" / "craftwerk_parameters_updated_new.xlsx",
                            ROOT / "inputs" / "craftwerk_dependencies_updated.xlsx")
CHIPLET = [k for k in MODEL.design_ids if design_parameter_type(MODEL, k) == DESIGN_PARAMETER_TYPES[0]]


def test_steps_change_only_chiplet_level_inputs():
    for steps in STEPS.values():
        assert all(key in CHIPLET for step in steps for key in step)
    assert design_after(MODEL, "interactive", 2) == {"MEM_layers": 3.0, "MIF_rate_conn": 1.25e9}
    t2 = design_after(MODEL, "throughput", 2)
    assert t2["CMP_tiles"] == 512.0 and t2["CMP_macs_tile"] == 1408.0 and abs(t2["LOG_area"] - 6.6e-4) < 1e-12


def test_each_step_follows_the_dsm_and_moves_the_bottleneck_within_limits():
    its = run_iterations(MODEL)
    assert its[0].single and not its[1].single
    bottleneck = lambda result: operating_regime(result, with_levers=False)["bottleneck"]
    expected = [(COMPUTE_BOUND, COMPUTE_BOUND), (BANDWIDTH_BOUND, BANDWIDTH_BOUND), (COMPUTE_BOUND, COMPUTE_BOUND)]
    exceeded = lambda result: [item["id"] for item in exceeded_limits(result)]
    for i, (comp, (b_int, b_thr)) in enumerate(zip(its, expected)):
        assert bottleneck(comp.interactive) == b_int and bottleneck(comp.throughput) == b_thr
        assert exceeded(comp.interactive) == []
        # no step breaks a limit; throughput step 1 (compute x2.75) stays just inside the 50 % tile area
        assert exceeded(comp.throughput) == []
    assert 0.48 < its[1].throughput.values["CMP_util_area"] <= 0.5

    # Step 1 is read from the workbook KPI DSM
    E0 = its[0].E_interactive
    assert E0.loc["STK_interactivity", CHIPLET].idxmin() in ("MEM_layers", "LOG_area")     # fewer users: faster
    assert E0.loc["STK_interactivity", "MEM_layers"] < -3.0
    assert min(E0.loc["STK_throughput", ["CMP_tiles", "CMP_macs_tile"]]) > 0.9
    assert max(E0.loc["STK_cost_token", ["CMP_tiles", "CMP_macs_tile"]]) < -0.7          # and cheaper per token
    # Step 2 is read from the iteration-1 KPI DSM of each design
    E1i, E1t = its[1].E_interactive, its[1].E_throughput
    assert E1i.loc["STK_interactivity", "MIF_rate_conn"] > 0.9
    assert abs(E1i.loc["STK_users", "MIF_rate_conn"]) < 1e-3 < -E1i.loc["STK_users", "MIF_conn_density"]
    assert E1t.loc["STK_throughput", CHIPLET].idxmax() == "LOG_area" and E1t.loc["STK_throughput", "LOG_area"] > 3.0

    w = its[0].interactive.values
    i2, t2 = its[2].interactive.values, its[2].throughput.values
    assert i2["STK_interactivity"] > 6 * w["STK_interactivity"]
    assert abs(i2["STK_throughput"] / w["STK_throughput"] - 1) < 0.02          # same total throughput
    assert t2["STK_throughput"] > 2.5 * w["STK_throughput"]
    assert t2["STK_cost_token"] < 0.6 * w["STK_cost_token"] and t2["STK_energy_token"] < w["STK_energy_token"]
    assert round(i2["STK_users"], 2) == 3.16 and round(t2["STK_users"], 1) == 26.5

    inputs, kpis, cells = iteration_tables(MODEL, its)
    assert set(kpis["design"]) == {"interactive", "throughput"} and set(kpis["iteration"]) == {0, 1, 2}
    assert len(cells) == 2 * 2 * len(E0.index) * len(MODEL.design_ids)
    shown = cells[(cells.design == "throughput") & (cells.iteration == 1) & (cells.input_id == "CMP_voltage")]
    energy = shown[shown.kpi_as_shown == "Tokens per joule"].iloc[0]
    assert energy.e_before == -E0.loc["STK_energy_token", "CMP_voltage"]       # signs as in the figure
