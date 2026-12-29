"""Tests for the SNAP jumper mapping and the Connect Backboard workflow."""

import csv
import sqlite3
from pathlib import Path

import pytest

from casman.assembly.jumper import (
    cable_number_for_position,
    jumper_for_backboard_label,
    jumper_for_position,
    jumper_for_snap_port,
    position_for_snap_port,
    snap_port_for_position,
)
from casman.database.initialization import init_all_databases

REPO = Path(__file__).resolve().parent.parent


class TestMapping:
    @pytest.mark.parametrize(
        "grid_code, pol, snap_part, near, far, length",
        [
            ("CN021E01", "A", "SNAP1A00", "N21,1A", "A1", 18),   # first input of the first board
            ("CN021E01", "B", "SNAP1A01", "N21,1B", "A2", 18),
            ("CN021E02", 1, "SNAP1A02", "N21,2A", "A3", 18),
            ("CN021E06", 2, "SNAP1A11", "N21,6B", "A12", 18),
            ("CN018E01", 1, "SNAP1D00", "N18,1A", "D1", 24),     # slots D-H use the long jumper
            ("CN011E06", "P2", "SNAP1K11", "N11,6B", "K12", 18),
            ("CN010E01", 1, "SNAP2A00", "N10,1A", "A1", 18),     # second chassis starts at N10
            ("CC000E03", 2, "SNAP2K05", "C0,3B", "K6", 18),
            ("CS001E01", 1, "SNAP3A00", "S1,1A", "A1", 18),
            ("CS012E01", 1, "SNAP4A00", "S12,1A", "A1", 18),
            ("CS021E04", 2, "SNAP4J07", "S21,4B", "J8", 18),     # last wired input
        ],
    )
    def test_position_to_snap_input(self, grid_code, pol, snap_part, near, far, length):
        assert snap_port_for_position(grid_code, pol)["snap_part"] == snap_part
        jumper = jumper_for_position(grid_code, pol)
        assert (jumper["backboard_end"], jumper["snap_end"], jumper["length_in"]) == (near, far, length)

    def test_round_trip_for_every_wired_input(self):
        seen = set()
        for chassis in range(1, 5):
            for slot in "ABCDEFGHIJK":
                for port in range(12):
                    position = position_for_snap_port(chassis, slot, port)
                    if position is None:
                        continue
                    back = snap_port_for_position(position["grid_code"], position["pol"])
                    assert (back["chassis"], back["slot"], back["port"]) == (chassis, slot, port)
                    assert position["pol"] == port % 2 + 1  # even ADC = P1, odd ADC = P2
                    seen.add((chassis, slot, port))
        assert len(seen) == 512  # 256 antennas x 2 polarizations

    def test_unwired_positions(self):
        assert snap_port_for_position("CS021E05", 1) is None   # beyond the 256-antenna limit
        assert snap_port_for_position("CN022E01", 1) is None   # outside the grid
        assert snap_port_for_position("ON001E01", 1) is None   # not the core array
        assert snap_port_for_position("CN021E01", "X") is None
        assert position_for_snap_port(4, "K", 0) is None       # unused slot
        assert jumper_for_snap_port("SNAP4K00") is None
        assert jumper_for_snap_port("not a port") is None

    def test_cable_numbers_follow_the_grid(self):
        assert cable_number_for_position("CN021E01") == 1
        assert cable_number_for_position("CN021E06") == 6
        assert cable_number_for_position("CN020E01") == 7

    def test_record_csv_matches_the_rule(self):
        """database/jumper_cables.csv is a record of the rule; they must agree."""
        with open(REPO / "database" / "jumper_cables.csv", newline="") as f:
            rows = list(csv.DictReader(f))
        assert len(rows) == 512
        for row in rows:
            grid_code, pol = row["position"].split("/")
            jumper = jumper_for_position(grid_code, pol)
            assert jumper is not None, row
            assert jumper["backboard_end"] == row["jumper_backboard_end"]
            assert jumper["snap_end"] == row["jumper_snap_end"]
            assert jumper["snap_part"] == row["snap_port"]
            assert str(jumper["length_in"]) == row["length_in"]
            assert int(row["adc"]) == int(row["jumper_snap_end"][1:]) - 1


@pytest.fixture
def client(tmp_path, monkeypatch):
    """Scanner app on empty databases holding a few backboards and long coax cables."""
    monkeypatch.setenv("CASMAN_PARTS_DB", str(tmp_path / "parts.db"))
    monkeypatch.setenv("CASMAN_ASSEMBLED_DB", str(tmp_path / "assembled_casm.db"))
    init_all_databases()
    parts = [
        ("BAC00001P1", "BACBOARD", "1"), ("BAC00002P1", "BACBOARD", "1"),
        ("BAC00001P2", "BACBOARD", "2"), ("LNA00001P1", "LNA", "1"),
        ("CXL00001P1", "COAXLONG", "1"), ("CXL00001P2", "COAXLONG", "2"),
        ("CXL00007P1", "COAXLONG", "1"),
    ]
    with sqlite3.connect(tmp_path / "parts.db") as conn:
        conn.executemany(
            "INSERT INTO parts (part_number, part_type, polarization, date_created, date_modified) "
            "VALUES (?, ?, ?, 't', 't')",
            parts,
        )
    from casman.web.app import create_app

    app = create_app()
    app.config["TESTING"] = True
    return app.test_client(), tmp_path / "assembled_casm.db"


def _events(db_path):
    with sqlite3.connect(db_path) as conn:
        return conn.execute(
            "SELECT part_number, connected_to, connection_status FROM assembly ORDER BY id"
        ).fetchall()


class TestConnectBackboard:
    def test_connects_long_coax_and_snap_together(self, client):
        c, db = client
        result = c.post(
            "/scanner/api/connect-backboard",
            json={"part_number": "BAC00001P1", "grid_code": "CN021E01", "pol": "A"},
        ).get_json()
        assert result["success"] is True
        assert result["snap_part"] == "SNAP1A00"
        assert result["jumper"]["backboard_end"] == "N21,1A"
        assert _events(db) == [
            ("CXL00001P1", "BAC00001P1", "connected"),
            ("BAC00001P1", "SNAP1A00", "connected"),
        ]

    def test_polarization_mismatch_is_refused(self, client):
        c, db = client
        for part, pol in (("BAC00001P1", "B"), ("BAC00001P2", "A")):
            result = c.post(
                "/scanner/api/connect-backboard",
                json={"part_number": part, "grid_code": "CN021E01", "pol": pol},
            ).get_json()
            assert result["success"] is False
            assert "mismatch" in result["error"].lower()
        assert _events(db) == []

    def test_only_backboards_are_accepted(self, client):
        c, db = client
        result = c.post(
            "/scanner/api/connect-backboard",
            json={"part_number": "LNA00001P1", "grid_code": "CN021E01", "pol": "A"},
        ).get_json()
        assert result["success"] is False
        assert _events(db) == []

    def test_occupied_input_needs_replace_and_replace_is_one_unit(self, client):
        c, db = client
        first = {"part_number": "BAC00001P1", "grid_code": "CN021E01", "pol": "A"}
        second = {"part_number": "BAC00002P1", "grid_code": "CN021E01", "pol": "A"}
        assert c.post("/scanner/api/connect-backboard", json=first).get_json()["success"]

        refused = c.post("/scanner/api/connect-backboard", json=second).get_json()
        assert refused["success"] is False and refused["needs_replace"] is True
        assert len(_events(db)) == 2  # nothing written by the refused attempt

        replaced = c.post(
            "/scanner/api/connect-backboard", json=dict(second, replace=True)
        ).get_json()
        assert replaced["success"] is True
        assert sorted(_events(db)[2:]) == sorted([
            ("BAC00001P1", "SNAP1A00", "disconnected"),
            ("CXL00001P1", "BAC00001P1", "disconnected"),
            ("CXL00001P1", "BAC00002P1", "connected"),
            ("BAC00002P1", "SNAP1A00", "connected"),
        ])

    def test_moving_a_backboard_frees_its_old_input(self, client):
        c, db = client
        c.post("/scanner/api/connect-backboard",
               json={"part_number": "BAC00001P1", "grid_code": "CN021E01", "pol": "A"})
        moved = c.post(
            "/scanner/api/connect-backboard",
            json={"part_number": "BAC00001P1", "grid_code": "CN020E01", "pol": "A", "replace": True},
        ).get_json()
        assert moved["success"] is True and moved["snap_part"] == "SNAP1B00"
        events = _events(db)[2:]
        assert ("BAC00001P1", "SNAP1A00", "disconnected") in events
        assert ("CXL00001P1", "BAC00001P1", "disconnected") in events
        assert ("CXL00007P1", "BAC00001P1", "connected") in events
        assert ("BAC00001P1", "SNAP1B00", "connected") in events

    def test_repeating_a_connection_records_nothing(self, client):
        c, db = client
        body = {"part_number": "BAC00001P1", "grid_code": "CN021E01", "pol": "A"}
        c.post("/scanner/api/connect-backboard", json=body)
        again = c.post("/scanner/api/connect-backboard", json=body).get_json()
        assert again["success"] is True and again["nothing_to_do"] is True
        assert len(_events(db)) == 2

    def test_plan_records_nothing(self, client):
        c, db = client
        plan = c.post(
            "/scanner/api/backboard-plan",
            json={"part_number": "BAC00001P2", "grid_code": "CN021E01", "pol": "B"},
        ).get_json()
        assert plan["success"] is True and plan["snap_part"] == "SNAP1A01"
        assert plan["long_coax"] == "CXL00001P2"
        assert _events(db) == []


class TestSnapInputPolarization:
    """No way of recording a connection may put P1 on a P2 input or the reverse."""

    def _connect(self, c, part, pol, snap):
        return c.post(
            "/scanner/api/record-connection",
            json={
                "part_number": part, "part_type": "BACBOARD", "polarization": pol,
                "connected_to": snap, "connected_to_type": "SNAP",
                "connected_polarization": "N/A",
            },
        ).get_json()

    def test_generic_connect_refuses_wrong_input(self, client):
        c, db = client
        assert self._connect(c, "BAC00001P2", "2", "SNAP1A00")["success"] is False  # P2 on A
        assert self._connect(c, "BAC00001P1", "1", "SNAP1A01")["success"] is False  # P1 on B
        assert _events(db) == []

    def test_generic_connect_allows_matching_input(self, client):
        c, db = client
        assert self._connect(c, "BAC00001P1", "1", "SNAP1A00")["success"] is True
        assert self._connect(c, "BAC00001P2", "2", "SNAP1A01")["success"] is True


class TestJumperNames:
    @pytest.mark.parametrize(
        "label, snap_part",
        [
            ("N21,1A", "SNAP1A00"), ("n21 1a", "SNAP1A00"), ("N21,E01A", "SNAP1A00"),
            ("C0,3B", "SNAP2K05"), ("C,3B", "SNAP2K05"), ("S21,4B", "SNAP4J07"),
        ],
    )
    def test_backboard_end_name_finds_the_jumper(self, label, snap_part):
        assert jumper_for_backboard_label(label)["snap_part"] == snap_part

    @pytest.mark.parametrize("label", ["", "A1", "N0,1A", "C1,1A", "N22,1A", "N21,7A", "S21,5A", "N21,1C"])
    def test_names_that_are_not_jumpers(self, label):
        assert jumper_for_backboard_label(label) is None


class TestCommandLineBackboard:
    """casman scan connect: backboard -> jumper -> SNAP, asked for by jumper names."""

    def _run(self, monkeypatch, answers):
        from casman.assembly import interactive

        answers = iter(answers)
        printed = []
        monkeypatch.setattr("builtins.input", lambda prompt="": next(answers))
        monkeypatch.setattr("builtins.print", lambda *a, **k: printed.append(" ".join(map(str, a))))
        interactive.scan_and_assemble_interactive()
        return "\n".join(printed)

    def test_long_coax_then_jumper_then_snap(self, client, monkeypatch):
        _, db = client
        out = self._run(monkeypatch, [
            "CXL00001P1", "BAC00001P1",            # long coax -> backboard
            "BAC00001P1", "N21,1A", "A1",          # backboard -> jumper -> SNAP
            "quit",
        ])
        assert _events(db) == [
            ("CXL00001P1", "BAC00001P1", "connected"),
            ("BAC00001P1", "SNAP1A00", "connected"),
        ]
        assert "jumper N21,1A -> A1" in out

    def test_wrong_polarization_jumper_is_refused(self, client, monkeypatch):
        _, db = client
        out = self._run(monkeypatch, ["BAC00001P1", "N21,1B", "quit"])
        assert "Polarization mismatch" in out
        assert _events(db) == []

    def test_snap_end_name_must_match(self, client, monkeypatch):
        _, db = client
        out = self._run(monkeypatch, ["BAC00001P1", "N21,1A", "B1", "quit"])
        assert "does not match" in out
        assert _events(db) == []

    def test_long_coax_from_another_position_is_refused(self, client, monkeypatch):
        _, db = client
        out = self._run(monkeypatch, ["CXL00007P1", "BAC00001P1", "BAC00001P1", "N21,1A", "quit"])
        assert "do not belong to the same position" in out
        assert _events(db) == [("CXL00007P1", "BAC00001P1", "connected")]

    def test_occupied_snap_input_is_refused(self, client, monkeypatch):
        _, db = client
        out = self._run(monkeypatch, [
            "BAC00001P1", "N21,1A", "A1",
            "BAC00002P1", "N21,1A", "A1",
            "quit",
        ])
        assert "already has BAC00001P1 connected" in out
        assert _events(db) == [("BAC00001P1", "SNAP1A00", "connected")]

    def test_second_connection_on_a_part_is_refused(self, client, monkeypatch):
        _, db = client
        out = self._run(monkeypatch, [
            "CXL00001P1", "BAC00001P1",       # recorded
            "CXL00001P1", "BAC00002P1",       # the cable already feeds a backboard
            "CXL00007P1", "BAC00001P1",       # the backboard is already fed
            "CXL00001P1", "BAC00001P1",       # the same link again
            "quit",
        ])
        assert _events(db) == [("CXL00001P1", "BAC00001P1", "connected")]
        assert "CXL00001P1 is already connected to BAC00001P1. Disconnect it first" in out
        assert "BAC00001P1 already has CXL00001P1 connected to it" in out
        assert "is already connected to BAC00001P1." in out

    def test_a_disconnected_part_can_be_connected_again(self, client, monkeypatch):
        _, db = client
        self._run(monkeypatch, ["CXL00001P1", "BAC00001P1", "quit"])
        with sqlite3.connect(db) as conn:
            conn.execute(
                "INSERT INTO assembly (part_number, connected_to, scan_time, connection_status) "
                "VALUES ('CXL00001P1', 'BAC00001P1', '2099-01-01 00:00:00', 'disconnected')"
            )
        out = self._run(monkeypatch, ["CXL00001P1", "BAC00002P1", "quit"])
        assert "Connection recorded: CXL00001P1 --> BAC00002P1" in out

    def test_mixed_polarization_connection_is_refused(self, client, monkeypatch):
        _, db = client
        out = self._run(monkeypatch, ["CXL00001P2", "BAC00001P1", "quit"])
        assert "Polarization mismatch" in out
        assert _events(db) == []


class TestConnectionsCarryTheJumper:
    def test_snap_link_names_its_jumper(self, client):
        c, _ = client
        c.post("/scanner/api/connect-backboard",
               json={"part_number": "BAC00001P1", "grid_code": "CN021E01", "pol": "A"})
        conns = c.post("/scanner/api/get-connections", json={"part_number": "BAC00001P1"}).get_json()["connections"]
        by_target = {x["connected_to"]: x for x in conns}
        assert by_target["SNAP1A00"]["jumper"]["backboard_end"] == "N21,1A"
        assert by_target["SNAP1A00"]["jumper"]["snap_end"] == "A1"
        assert "jumper" not in by_target["BAC00001P1"]
