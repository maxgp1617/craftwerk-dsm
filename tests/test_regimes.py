"""Memory capacity vs memory bandwidth vs compute (regimes.py)."""
import math
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from compare_modes import evaluate_state  # noqa: E402
from dsm_model import DSMModel  # noqa: E402
from regimes import BANDWIDTH_BOUND, COMPUTE_BOUND, describe_regime, operating_regime, regime_table  # noqa: E402

MODEL = DSMModel.from_excel(ROOT / "inputs" / "craftwerk_parameters_updated_new.xlsx",
                            ROOT / "inputs" / "craftwerk_dependencies_updated.xlsx")


def _regime(users):
    result = evaluate_state(MODEL, {"EXT_users_req": users})
    return result, operating_regime(result)


def test_capacity_capped_only_when_more_users_requested_than_fit():
    result, one = _regime(1.0)
    assert not one["capacity_capped"] and one["users_served"] == 1.0
    assert not any(kind == "warning" for kind, _ in describe_regime(one))
    result, many = _regime(100.0)
    assert many["capacity_capped"]
    assert many["users_served"] == many["users_fit"] < 100.0
    assert many["whole_users_fit"] == math.floor(many["users_fit"])
    warnings = [text for kind, text in describe_regime(many) if kind == "warning"]
    assert len(warnings) == 1 and "100 users requested" in warnings[0]
    # capacity levers: what lets more users fit (total sensitivity of MEM_users_max)
    assert many["capacity_levers"] and all(abs(item["e"]) > 0 for item in many["capacity_levers"])


def test_bottleneck_follows_the_longer_step_time():
    for users in (1.0, 100.0):
        result, regime = _regime(users)
        t_mem, t_comp = result.values["MIF_time_read"], result.values["CMP_time_step"]
        assert regime["bottleneck"] == (BANDWIDTH_BOUND if t_mem >= t_comp else COMPUTE_BOUND)
        assert regime["bottleneck_ratio"] >= 1.0


def test_pace_levers_hold_the_user_count_fixed():
    # When capped, extra memory capacity would add users; that path must not appear as "faster step".
    _, regime = _regime(100.0)
    ids = [item["id"] for item in regime["pace_levers"]]
    assert "MEM_storage_density" not in ids and "MEM_layers" not in ids


def test_crossover_users_separates_the_two_bottlenecks():
    _, regime = _regime(1.0)
    knee = regime["crossover_users"]
    assert knee is not None and knee > 1.0
    below, _ = _regime(max(1.0, math.floor(knee) - 1.0))
    above, _ = _regime(math.ceil(knee) + 1.0)
    assert below.values["MIF_time_read"] > below.values["CMP_time_step"]
    assert above.values["CMP_time_step"] > above.values["MIF_time_read"]


def test_regime_reaches_csv_figure_and_explorer(tmp_path):
    from dsm_html import build_viewer_data
    from dsm_plot import plot_dsm
    result, regime = _regime(100.0)
    table = regime_table(regime)
    assert bool(table.loc["capacity_capped", "value"]) is True
    result.export(tmp_path)
    assert (tmp_path / "operating_regime.csv").exists()
    figure = plot_dsm(result, order=result.sequence.order, feedback_blocks=result.sequence.feedback_blocks,
                      fold_inputs=True)
    texts = " ".join(t.get_text() for t in figure.texts)
    assert "fit in memory" in texts and "per step" in texts and "capacity-capped" in texts
    matplotlib.pyplot.close(figure)
    data = build_viewer_data(result)
    assert any(line["kind"] == "warning" for line in data["regime"])
