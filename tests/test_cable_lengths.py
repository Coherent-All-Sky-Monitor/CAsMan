"""Tests for the coax and jumper cable length rule in casman.antenna.cables."""

import csv
import sqlite3
from pathlib import Path

import pytest

from casman.antenna import cables
from casman.antenna.cables import (
    cable_lengths_for_position,
    coax_length_m,
    format_chain_cable_lengths,
    get_chain_cable_lengths,
    long_coax_length_m,
    short_coax_length_m,
)
from casman.database.initialization import init_all_databases

REPO = Path(__file__).resolve().parent.parent


class TestRule:
    @pytest.mark.parametrize(
        "east, metres",
        [(1, 1.0), (2, 1.25), (3, 1.75), (4, 2.25), (5, 2.75), (6, 3.25)],
    )
    def test_short_coax_by_east_position(self, east, metres):
        assert short_coax_length_m(east) == metres

    @pytest.mark.parametrize(
        "plank, metres",
        [(0, 5.5), (1, 6.6), (2, 6.6), (3, 7.7), (4, 7.7), (10, 11.0), (11, 12.0),
         (12, 12.0), (13, 13.2), (16, 14.3), (20, 16.5), (21, 17.6), (-21, 17.6), (-4, 7.7)],
    )
    def test_long_coax_by_plank(self, plank, metres):
        assert long_coax_length_m(plank) == metres

    def test_every_plank_and_column_has_a_length(self):
        assert sorted(cables.LONG_COAX_LENGTH_M) == list(range(22))
        assert sorted(cables.SHORT_COAX_LENGTH_M) == [1, 2, 3, 4, 5, 6]
        assert short_coax_length_m(7) is None and long_coax_length_m(22) is None

    @pytest.mark.parametrize(
        "part, metres",
        [
            ("CXS00001P1", 1.0), ("CXS00006P2", 3.25), ("CXS00105P1", 1.75),   # N4 E3
            ("CXL00001P1", 17.6), ("CXL00007P2", 16.5),                         # N21, N20
            ("CXL00127P1", 5.5), ("CXL00133P1", 6.6), ("CXL00256P2", 17.6),     # C00, S1, S21
            ("cxs00003p1", 1.75),
        ],
    )
    def test_length_from_part_number(self, part, metres):
        assert coax_length_m(part) == metres

    def test_parts_that_are_not_array_coax(self):
        for part in ("LNA00001P1", "CXS00259P1", "CXL00000P1", "nonsense", ""):
            assert coax_length_m(part) is None

    def test_position_gives_all_three_cables(self):
        r = cable_lengths_for_position("CN021E03", "P1")
        assert (r["short_coax"], r["short_coax_m"]) == ("CXS00003P1", 1.75)
        assert (r["long_coax"], r["long_coax_m"]) == ("CXL00003P1", 17.6)
        assert (r["jumper"], r["jumper_in"], r["snap_part"]) == ("N21,3A -> A5", 18, "SNAP1A04")
        assert r["total_m"] == pytest.approx(1.75 + 17.6 + 18 * 0.0254, abs=1e-3)
        long_jumper = cable_lengths_for_position("CN018E01", 2)   # SNAP slot D: 24 inch jumper
        assert long_jumper["jumper_in"] == 24
        assert cable_lengths_for_position("CS004E01", "B")["long_coax_m"] == 7.7

    def test_positions_outside_the_array(self):
        assert cable_lengths_for_position("CN022E01", 1) is None
        assert cable_lengths_for_position("CN021E07", 1) is None
        assert cable_lengths_for_position("CN021E01", "X") is None
        unwired = cable_lengths_for_position("CS021E06", 1)       # no SNAP input there
        assert unwired["jumper"] is None and unwired["total_m"] == pytest.approx(3.25 + 17.6)

    def test_record_csv_matches_the_rule(self):
        """database/coax_lengths.csv is a record of the rule; they must agree."""
        with open(REPO / "database" / "coax_lengths.csv", newline="") as f:
            rows = list(csv.DictReader(f))
        assert len(rows) == 512
        for row in rows:
            grid_code, pol = row["position"].split("/")
            r = cable_lengths_for_position(grid_code, pol)
            assert r["short_coax"] == row["short_coax"] and r["long_coax"] == row["long_coax"]
            assert float(row["short_coax_m"]) == r["short_coax_m"]
            assert float(row["long_coax_m"]) == r["long_coax_m"]
            assert row["jumper"] == r["jumper"] and int(row["jumper_in"]) == r["jumper_in"]
            assert float(row["total_m"]) == r["total_m"]
            assert coax_length_m(row["short_coax"]) == r["short_coax_m"]
            assert coax_length_m(row["long_coax"]) == r["long_coax_m"]


@pytest.fixture
def chain_db(tmp_path, monkeypatch):
    monkeypatch.setenv("CASMAN_PARTS_DB", str(tmp_path / "parts.db"))
    monkeypatch.setenv("CASMAN_ASSEMBLED_DB", str(tmp_path / "assembled_casm.db"))
    init_all_databases()
    with sqlite3.connect(tmp_path / "parts.db") as conn:
        conn.executemany(
            "INSERT INTO antenna_positions (antenna_number, array_id, row_offset, east_col, grid_code, assigned_at) "
            "VALUES (?, 'C', ?, ?, ?, 't')",
            [("ANT00291", 21, 1, "CN021E01"), ("ANT00020", 4, 3, "CN004E03")],
        )
    events = [
        ("ANT00291P1", "LNA00337P1", "2026-01-01 10:00:00", "connected"),
        ("LNA00337P1", "CXS00001P1", "2026-01-01 10:00:01", "connected"),
        ("CXS00001P1", "CXL00001P1", "2026-01-01 10:00:02", "connected"),
        ("CXL00001P1", "BAC00101P1", "2026-01-01 10:00:03", "connected"),
        ("BAC00101P1", "SNAP1A00", "2026-01-01 10:00:04", "connected"),
        ("ANT00020P1", "LNA00301P1", "2026-01-01 10:00:05", "connected"),
        # same second: the later row (disconnected) wins
        ("ANT00291P2", "LNA00248P2", "2026-01-01 10:00:06", "connected"),
        ("ANT00291P2", "LNA00248P2", "2026-01-01 10:00:06", "disconnected"),
    ]
    with sqlite3.connect(tmp_path / "assembled_casm.db") as conn:
        conn.executemany(
            "INSERT INTO assembly (part_number, connected_to, scan_time, connection_status) VALUES (?, ?, ?, ?)",
            events,
        )
    return tmp_path


class TestEveryChain:
    def test_one_row_per_antenna_polarization(self, chain_db):
        rows = get_chain_cable_lengths()
        assert [(r["grid_code"], r["pol"]) for r in rows] == [
            ("CN021E01", 1), ("CN021E01", 2), ("CN004E03", 1), ("CN004E03", 2),
        ]
        full, cut, broken, empty = rows
        assert full["antenna"] == "ANT00291" and full["complete"] is True
        assert full["chain"][-1] == "SNAP1A00" == full["snap_part"]
        assert full["short_coax_scanned"] and full["long_coax_scanned"]
        assert (full["short_coax_m"], full["long_coax_m"], full["jumper_in"]) == (1.0, 17.6, 18)
        assert cut["chain"] == ["ANT00291P2"]          # disconnected in the same second
        # lengths are known from the position even where the cable is not scanned
        assert broken["chain"] == ["ANT00020P1", "LNA00301P1"]
        assert broken["short_coax_scanned"] is False and broken["complete"] is False
        assert (broken["short_coax"], broken["short_coax_m"], broken["long_coax_m"]) == ("CXS00105P1", 1.75, 7.7)
        assert empty["chain"] == ["ANT00020P2"]

    def test_printable_table(self, chain_db):
        text = format_chain_cable_lengths()
        lines = text.splitlines()
        assert len(lines) == 2 + 4
        assert "CXS00001P1" in lines[2] and "17.6" in lines[2] and "SNAP1A00" in lines[2]
        assert "CXS00105P1*" in lines[4] and "(not reached)" in lines[4]
