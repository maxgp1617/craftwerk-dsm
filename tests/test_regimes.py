"""Users that fit (memory capacity) vs memory bandwidth vs compute (regimes.py)."""
import math
import sys
from pathlib import Path

import matplotlib
import pytest

matplotlib.use("Agg")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from compare_modes import evaluate_state  # noqa: E402
from dsm_model import DSMModel  # noqa: E402
from regimes import BANDWIDTH_BOUND, COMPUTE_BOUND, describe_regime, operating_regime, regime_table  # noqa: E402

MODEL = DSMModel.from_excel(ROOT / "inputs" / "craftwerk_parameters_updated_new.xlsx",
                            ROOT / "inputs" / "craftwerk_dependencies_updated.xlsx")


def _regime(overrides=None):
    result = evaluate_state(MODEL, overrides or {})
    return result, operating_regime(result)


def test_users_are_what_fits_in_memory():
    for key in ("EXT_users_req", "EXT_users", "MEM_users_max", "STK_model_coverage"):
        assert key not in MODEL.meta                      # no requested users any more
    assert MODEL.meta["STK_users"]["role"] == "performance"
    result, regime = _regime()
    v = result.values
    kv_user = v["EXT_context_length"] * v["MEM_bytes_kv_token"]
    assert v["MEM_bytes_kv_user"] == pytest.approx(kv_user)
    assert v["STK_users"] == pytest.approx((v["MEM_capacity"] - v["MEM_bytes_weights"]) / kv_user)
    assert regime["users"] == pytest.approx(v["STK_users"]) and regime["whole_users"] == math.floor(regime["users"])
    assert v["STK_throughput"] == pytest.approx(v["STK_users"] * v["STK_interactivity"])
    # weights kept in SRAM are not read from DRAM again (SRAM extension, 11 Dec 2026)
    assert v["MEM_bytes_read_step"] == pytest.approx(v["MEM_bytes_weights"] - v["SRM_bytes_resident"]
                                                     + v["STK_users"] * kv_user)
    # capacity levers: what lets more users fit (total sensitivity of STK_users)
    assert regime["capacity_levers"] and all(abs(item["e"]) > 0 for item in regime["capacity_levers"])
    assert not any(kind == "warning" for kind, _ in describe_regime(regime))


def test_bottleneck_follows_the_longer_step_time_and_the_crossover():
    for overrides in ({}, {"MEM_layers": 3}, {"MEM_layers": 5}):
        result, regime = _regime(overrides)
        t_mem, t_comp = result.values["STK_time_memory"], result.values["CMP_time_step"]
        assert regime["time_memory_read"] == pytest.approx(t_mem)       # DRAM + SRAM, not DRAM alone
        assert regime["bottleneck"] == (BANDWIDTH_BOUND if t_mem >= t_comp else COMPUTE_BOUND)
        assert regime["bottleneck_ratio"] >= 1.0
        # more users fit than the crossover <=> compute sets the pace
        assert (regime["users"] > regime["crossover_users"]) == (regime["bottleneck"] == COMPUTE_BOUND)


def test_pace_levers_hold_the_user_count_fixed():
    # Extra memory capacity would add users (slower step); that path must not appear as a pace lever.
    _, regime = _regime()
    assert regime["bottleneck"] == COMPUTE_BOUND
    ids = [item["id"] for item in regime["pace_levers"]]
    assert "MEM_storage_density" not in ids and "MEM_layers" not in ids and "LOG_area" not in ids


def test_regime_reaches_csv_figure_and_explorer(tmp_path):
    from dsm_html import build_viewer_data
    from dsm_plot import plot_dsm
    result, regime = _regime()
    table = regime_table(regime)
    assert float(table.loc["users", "value"]) == pytest.approx(result.values["STK_users"])
    result.export(tmp_path)
    assert (tmp_path / "operating_regime.csv").exists()
    figure = plot_dsm(result, order=result.sequence.order, feedback_blocks=result.sequence.feedback_blocks,
                      fold_inputs=True)
    texts = " ".join(t.get_text() for t in figure.texts)
    assert "fit in memory" in texts and "per step" in texts and "requested" not in texts
    matplotlib.pyplot.close(figure)
    data = build_viewer_data(result)
    assert data["regime"] and all(line["kind"] == "info" for line in data["regime"])


def test_clock_above_voltage_limit_and_tile_area_are_flagged():
    from limits import exceeded_limits
    flagged = lambda overrides: [item["id"] for item in exceeded_limits(evaluate_state(MODEL, overrides))]
    assert flagged({}) == []
    # 0.65 V cannot reach the requested 1.2 GHz: the clock is capped, and now a red row says so
    result = evaluate_state(MODEL, {"CMP_voltage": 0.65})
    assert result.values["CMP_freq_eff"] < result.values["CMP_freq"]
    assert flagged({"CMP_voltage": 0.65}) == ["CMP_freq_ratio"]
    assert flagged({"CMP_freq": 2.4e9}) == ["CMP_freq_ratio"]
    # compute tiles may use at most half of the non-SRAM logic area
    assert flagged({"CMP_tiles": 512.0, "CMP_macs_tile": 1536.0}) == ["CMP_util_area"]
    assert flagged({"CMP_tiles": 512.0, "CMP_macs_tile": 1536.0, "LOG_area": 6.6e-4}) == []
