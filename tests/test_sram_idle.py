"""SRAM weight residency and powered-on idle power (workbook extension, 11 Dec 2026)."""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from compare_modes import evaluate_state  # noqa: E402
from dsm_model import DSMModel  # noqa: E402

MODEL = DSMModel.from_excel(ROOT / "inputs" / "craftwerk_parameters_updated_new.xlsx",
                            ROOT / "inputs" / "craftwerk_dependencies_updated.xlsx")


def _values(overrides=None):
    return evaluate_state(MODEL, overrides or {}).values


def test_weights_kept_in_sram_are_not_read_from_dram():
    v = _values()
    resident = min(v["SRM_fraction_weights"] * v["SRM_capacity"], v["MEM_bytes_weights"])
    assert v["SRM_bytes_resident"] == pytest.approx(resident)
    assert v["MEM_bytes_read_step"] == pytest.approx(v["MEM_bytes_weights"] - resident
                                                     + v["STK_users"] * v["MEM_bytes_kv_user"])
    assert v["SRM_time_read"] == pytest.approx(resident / v["SRM_bw"])
    # DRAM and SRAM transfers are added (serial, conservative), then the usual roofline
    assert v["STK_time_memory"] == pytest.approx(v["MIF_time_read"] + v["SRM_time_read"])
    assert v["STK_time_token"] == pytest.approx(max(v["STK_time_memory"], v["CMP_time_step"]) + v["STK_time_comm"])
    assert v["SRM_power_dynamic"] == pytest.approx(8 * resident * v["STK_interactivity"] * v["SRM_energy_bit"])
    # no residency: everything comes from DRAM again, SRAM adds no time and no read power
    off = _values({"SRM_fraction_weights": 0.0})
    assert off["MEM_bytes_read_step"] == pytest.approx(off["MEM_bytes_weights"] + off["STK_users"] * off["MEM_bytes_kv_user"])
    assert off["SRM_time_read"] == 0.0 and off["SRM_power_dynamic"] == 0.0
    assert off["MIF_time_read"] > v["MIF_time_read"]
    # users that fit count the full DRAM backing copy, so SRAM does not add users
    assert off["STK_users"] == pytest.approx(v["STK_users"])


def test_more_sram_grows_the_die_not_the_tile_limit():
    v = _values()
    assert v["LOG_area_active"] == pytest.approx(v["LOG_area"] - v["SRM_area_ref"])
    assert v["LOG_area_total"] == pytest.approx(v["LOG_area_active"] + v["SRM_area"])
    ref = _values({"SRM_capacity": v["SRM_area_ref"] * v["SRM_storage_density"]})
    assert ref["LOG_area_total"] == pytest.approx(ref["LOG_area"])     # reference SRAM (64 MB): 600 mm2
    big = _values({"SRM_capacity": 4 * v["SRM_capacity"]})
    assert big["LOG_area_total"] == pytest.approx(v["LOG_area_active"] + 4 * v["SRM_area"])
    assert big["LOG_area_active"] == pytest.approx(v["LOG_area_active"])
    assert big["CMP_util_area"] == pytest.approx(v["CMP_util_area"])     # SRAM no longer takes tile area
    assert big["MEM_area"] == pytest.approx(v["MEM_area"]) and big["STK_users"] == pytest.approx(v["STK_users"])
    assert big["LOG_cost_die"] > v["LOG_cost_die"]                       # the bigger die costs more


def test_energy_and_cost_per_token_include_idle_power():
    v = _values()
    u = v["EXT_util_system"]
    assert 0 < u < 1
    assert v["STK_power_idle"] == pytest.approx(v["LOG_power_leak_total"] + v["MEM_power_refresh"])
    assert v["EXT_power_facility_avg"] == pytest.approx(u * v["EXT_power_facility"] + (1 - u) * v["EXT_power_facility_idle"])
    assert v["STK_throughput_avg"] == pytest.approx(u * v["STK_throughput"])
    assert v["STK_energy_token"] == pytest.approx(v["EXT_power_facility_avg"] / v["STK_throughput_avg"])
    assert v["STK_cost_token"] == pytest.approx(v["STK_cost_hour"] / (3600 * v["STK_throughput_avg"]))
    # always serving: back to active facility power per token
    full = _values({"EXT_util_system": 1.0})
    assert full["STK_energy_token"] == pytest.approx(full["EXT_power_facility"] / full["STK_throughput"])
    assert v["STK_energy_token"] > full["STK_energy_token"]


def test_checks_from_the_audit_are_kept():
    assert MODEL.meta["CMP_freq_ratio"]["equation"] == "CMP_freq/CMP_freq_max"
    assert float(MODEL.meta["CMP_freq_ratio"]["maximum"]) == 1.0
    assert float(MODEL.meta["CMP_util_area"]["maximum"]) == 0.5
