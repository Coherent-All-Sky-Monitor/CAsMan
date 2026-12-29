"""Tests for bench-test results read from the commissioning site (casman.web.diagnostics)."""

import pytest

from casman.web import diagnostics

LNA_LOG = """part_number,current_draw_mA,S11_dB,S21_dB,S12_dB,S22_dB,timestamp,cal_instance,cal_created,host
LNA00206P1,81.0,-12.558,34.488,-49.328,-12.046,2026-07-14T10:46:49,,,
LNA00337P1,80.0,-13.0,35.0,-49.0,-10.0,2026-07-14T11:00:00,,,
LNA00337P1,85.0,-13.867,35.178,-49.878,-10.023,2026-12-14T14:24:35,,,
not a part,1,2,3,4,5,2026-01-01T00:00:00,,,
LNA00400P2,,-13.1,35.0,-49.0,-10.0,2026-07-14T12:00:00,,,
"""
BAC_LOG = """part_number,current_draw_mA,S11_dB,S21_dB,S12_dB,S22_dB,timestamp,cal_instance,cal_created,host
BAC00019P1,59.0,-18.465,44.588,-49.388,-15.116,2026-10-27T14:49:24,BBtestOct27,2026-10-27T14:45,host
"""


@pytest.fixture
def site(monkeypatch):
    """A stand-in for the commissioning site; records what is read from it."""
    state = {"reads": [], "up": True, "lna": LNA_LOG}

    def read(prefix):
        state["reads"].append(diagnostics.log_url(prefix))
        if not state["up"]:
            raise OSError("site unreachable")
        return state["lna"] if prefix == "LNA" else BAC_LOG

    diagnostics._reset_for_tests()
    monkeypatch.setattr(diagnostics, "_read_log", read)
    yield state
    diagnostics._reset_for_tests()


def test_tests_never_reach_the_real_site():
    diagnostics._reset_for_tests()
    assert diagnostics.get_part_diagnostics() == {}     # the guarded read fails quietly
    diagnostics._reset_for_tests()


def test_plot_links():
    assert diagnostics.plot_url("lna00337p1") == "https://casm-telescope.com/commissioning/LNA/s_params/plots/LNA00337P1.png"
    assert diagnostics.plot_url("BAC00019P2") == "https://casm-telescope.com/commissioning/BB/s_params/plots/BAC00019P2.png"
    for part in ("ANT00001P1", "CXS00001P1", "SNAP1A00", "LNA1P1", ""):
        assert diagnostics.plot_url(part) is None


def test_latest_test_of_each_part_is_kept(site):
    records = diagnostics.get_part_diagnostics()
    assert sorted(records) == ["BAC00019P1", "LNA00206P1", "LNA00337P1", "LNA00400P2"]
    assert records["LNA00337P1"]["current_draw_ma"] == 85.0
    assert records["LNA00400P2"]["current_draw_ma"] is None      # blank on the site
    assert records["BAC00019P1"]["plot_url"].endswith("/BB/s_params/plots/BAC00019P1.png")


def test_only_the_two_logs_are_read_and_then_reused(site):
    diagnostics.get_part_diagnostics()
    diagnostics.get_part_diagnostics()
    diagnostics.summary_for("LNA00337P1")
    assert site["reads"] == [
        "https://casm-telescope.com/commissioning/LNA/s_params/lna_diagnostic_log.csv",
        "https://casm-telescope.com/commissioning/BB/s_params/bac_diagnostic_log.csv",
    ]


def test_site_changes_show_up_after_the_copy_ages(site, monkeypatch):
    assert diagnostics.summary_for("LNA00206P1")["current_draw_ma"] == 81.0
    site["lna"] = LNA_LOG.replace("LNA00206P1,81.0", "LNA00206P1,90.0") + "LNA00500P1,70.0,-1,2,-3,-4,2026-12-20T00:00:00,,,\n"
    assert diagnostics.summary_for("LNA00206P1")["current_draw_ma"] == 81.0   # still fresh
    monkeypatch.setattr(diagnostics, "_next_read", 0.0)                        # copy has aged
    assert diagnostics.summary_for("LNA00206P1")["current_draw_ma"] == 90.0
    assert diagnostics.summary_for("LNA00500P1")["current_draw_ma"] == 70.0


def test_site_down_keeps_the_last_values(site, monkeypatch):
    assert diagnostics.summary_for("BAC00019P1")["current_draw_ma"] == 59.0
    site["up"] = False
    monkeypatch.setattr(diagnostics, "_next_read", 0.0)
    assert diagnostics.summary_for("BAC00019P1")["current_draw_ma"] == 59.0
    reads = len(site["reads"])
    diagnostics.summary_for("BAC00019P1")            # waits before trying again
    assert len(site["reads"]) == reads


def test_part_box_shows_current_draw_and_a_link(site):
    from casman.web.visualize import format_display_data

    html = format_display_data("LNA00337P1", {}, {})
    assert "85 mA" in html and "S21 35.178 dB" in html
    assert "href='https://casm-telescope.com/commissioning/LNA/s_params/plots/LNA00337P1.png'" in html
    untested = format_display_data("LNA00001P1", {}, {})
    assert "mA" not in untested and "S-params" not in untested
    coax = format_display_data("CXS00003P1", {}, {})
    assert "S-params" not in coax and "1.75 m" in coax


def test_part_history_carries_the_bench_test(monkeypatch):
    """LNAs and backboards get their test record with plot and .s2p links; other parts get nothing."""
    record = diagnostics.parse_log(
        "part_number,current_draw_mA,S11_dB,S21_dB,S12_dB,S22_dB,timestamp\n"
        "LNA00371P1,71.2,-12.1,38.4,-55.0,-14.2,2026-11-02T10:00:00\n"
    )
    monkeypatch.setattr(diagnostics, "get_part_diagnostics", lambda: record)
    test = diagnostics.bench_test_for("lna00371p1")
    assert test["tested"] and test["current_draw_ma"] == 71.2
    assert test["plot_url"].endswith("/LNA/s_params/plots/LNA00371P1.png")
    assert test["s2p_url"].endswith("/LNA/s_params/touchstone/LNA00371P1.s2p")
    assert diagnostics.bench_test_for("BAC00119P1") == {"part_number": "BAC00119P1", "tested": False}
    assert diagnostics.bench_test_for("ANT00001P1") is None
    assert diagnostics.touchstone_url("CXS00001P1") is None
