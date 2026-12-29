"""Tests for casman.assembly.rules: what is connected now, and what may be connected."""

import sqlite3

import pytest

from casman.assembly import rules
from casman.database import actor
from casman.database.initialization import init_all_databases

PARTS = [
    ("ANT00001P1", "ANTENNA", "1"), ("ANT00002P1", "ANTENNA", "1"), ("ANT00001P2", "ANTENNA", "2"),
    ("LNA00001P1", "LNA", "1"), ("LNA00002P1", "LNA", "1"), ("LNA00001P2", "LNA", "2"),
    ("CXS00001P1", "COAXSHORT", "1"), ("CXL00001P1", "COAXLONG", "1"),
    ("BAC00101P1", "BACBOARD", "1"), ("BAC00001P2", "BACBOARD", "2"),
]


@pytest.fixture
def db(tmp_path, monkeypatch):
    actor.set_actor(None)
    monkeypatch.setenv("CASMAN_PARTS_DB", str(tmp_path / "parts.db"))
    monkeypatch.setenv("CASMAN_ASSEMBLED_DB", str(tmp_path / "assembled_casm.db"))
    init_all_databases()
    with sqlite3.connect(tmp_path / "parts.db") as conn:
        conn.executemany(
            "INSERT INTO parts (part_number, part_type, polarization, date_created, date_modified) VALUES (?, ?, ?, 't', 't')",
            PARTS,
        )

    def log(*events):
        with sqlite3.connect(tmp_path / "assembled_casm.db") as conn:
            conn.executemany(
                "INSERT INTO assembly (part_number, connected_to, scan_time, connected_scan_time, connection_status) "
                "VALUES (?, ?, ?, ?, ?)",
                [(s, d, t, t, status) for s, d, t, status in events],
            )

    return log


def pairs(**kwargs):
    return sorted((c["part_number"], c["connected_to"]) for c in rules.live_connections(**kwargs))


class TestLiveConnections:
    def test_latest_event_per_pair_in_either_direction(self, db):
        db(
            ("ANT00001P1", "LNA00001P1", "2026-01-01 10:00:00", "connected"),
            ("LNA00001P1", "CXS00001P1", "2026-01-01 10:00:01", "connected"),
            ("CXS00001P1", "LNA00001P1", "2026-01-02 10:00:00", "disconnected"),   # recorded from the other end
        )
        assert pairs() == [("ANT00001P1", "LNA00001P1")]

    def test_same_second_goes_to_the_later_row_and_old_rows_added_late_do_not_win(self, db):
        db(
            ("ANT00001P1", "LNA00001P1", "2026-01-01 10:00:00", "connected"),
            ("ANT00001P1", "LNA00001P1", "2026-01-01 10:00:00", "disconnected"),
            ("ANT00002P1", "LNA00002P1", "2026-03-01 10:00:00", "disconnected"),
            ("ANT00002P1", "LNA00002P1", "2026-01-01 10:00:00", "connected"),     # restored old scan
        )
        assert pairs() == []

    def test_limit_to_parts_and_as_of(self, db):
        db(
            ("ANT00001P1", "LNA00001P1", "2026-01-01 10:00:00", "connected"),
            ("ANT00002P1", "LNA00002P1", "2026-01-01 10:00:00", "connected"),
            ("ANT00002P1", "LNA00002P1", "2026-02-01 10:00:00", "disconnected"),
        )
        assert pairs(parts=("LNA00001P1",)) == [("ANT00001P1", "LNA00001P1")]
        assert pairs(as_of="2026-01-15 00:00:00") == [("ANT00001P1", "LNA00001P1"), ("ANT00002P1", "LNA00002P1")]
        assert pairs() == [("ANT00001P1", "LNA00001P1")]

    def test_fields_and_newest_first(self, db):
        db(
            ("ANT00001P1", "LNA00001P1", "2026-01-01 10:00:00", "connected"),
            ("LNA00001P1", "CXS00001P1", "2026-01-02 10:00:00", "connected"),
        )
        live = rules.live_connections()
        assert [c["part_number"] for c in live] == ["LNA00001P1", "ANT00001P1"]
        assert set(live[0]) >= {"part_number", "part_type", "polarization", "connected_to", "connected_to_type",
                                "connected_polarization", "scan_time", "connected_scan_time", "id"}

    def test_missing_database_is_empty(self, tmp_path):
        assert rules.live_connections(db_path=str(tmp_path / "nothing.db")) == []


class TestCheckConnection:
    def test_a_correct_connection_is_allowed(self, db):
        assert rules.check_connection("ANT00001P1", "LNA00001P1") is None
        assert rules.check_connection("BAC00101P1", "SNAP1A00") is None
        assert rules.check_connection("BAC00001P2", "SNAP1A01") is None

    @pytest.mark.parametrize(
        "source, target, reason",
        [
            ("ANT09999P1", "LNA00001P1", "Part ANT09999P1 not found"),
            ("ANT00001P1", "LNA09999P1", "Part LNA09999P1 not found"),
            ("BAC00101P1", "SNAP9Z99", "is not a SNAP input"),
            ("ANT00001P1", "ANT00001P1", "cannot be connected to itself"),
            ("ANT00001P1", "CXS00001P1", "ANTENNA can only connect to LNA, not COAXSHORT"),
            ("LNA00001P1", "ANT00001P1", "LNA can only connect to COAXSHORT, not ANTENNA"),
            ("ANT00001P1", "LNA00001P2", "Polarization mismatch: ANT00001P1 is P1 but LNA00001P2 is P2"),
            ("BAC00101P1", "SNAP1A01", "is a P2 input"),
            ("BAC00001P2", "SNAP1A00", "is a P1 input"),
        ],
    )
    def test_what_is_refused_and_why(self, db, source, target, reason):
        assert reason in rules.check_connection(source, target)

    def test_one_connection_out_and_one_in(self, db):
        db(("ANT00001P1", "LNA00001P1", "2026-01-01 10:00:00", "connected"))
        assert rules.check_connection("ANT00001P1", "LNA00001P1") == "ANT00001P1 is already connected to LNA00001P1"
        assert "ANT00001P1 is already connected to LNA00001P1. Disconnect it first." == rules.check_connection("ANT00001P1", "LNA00002P1")
        assert "LNA00001P1 already has ANT00001P1 connected to it" in rules.check_connection("ANT00002P1", "LNA00001P1")
        # the LNA's own onward connection is still free
        assert rules.check_connection("LNA00001P1", "CXS00001P1") is None

    def test_a_disconnected_part_is_free_again(self, db):
        db(
            ("ANT00001P1", "LNA00001P1", "2026-01-01 10:00:00", "connected"),
            ("ANT00001P1", "LNA00001P1", "2026-01-02 10:00:00", "disconnected"),
        )
        assert rules.check_connection("ANT00001P1", "LNA00002P1") is None
        assert rules.check_connection("ANT00002P1", "LNA00001P1") is None


class TestServerEnforcesTheRules:
    """The web scanner's server refuses these whatever the page sent."""

    def _post(self, source, target, source_type="ANTENNA", target_type="LNA"):
        from casman.web.app import create_app

        return create_app().test_client().post("/scanner/api/record-connection", json={
            "part_number": source, "part_type": source_type, "polarization": "1",
            "connected_to": target, "connected_to_type": target_type, "connected_polarization": "1",
        }).get_json()

    def _count(self, tmp_path):
        with sqlite3.connect(tmp_path / "assembled_casm.db") as conn:
            return conn.execute("SELECT COUNT(*) FROM assembly").fetchone()[0]

    def test_second_connection_on_either_end_is_refused(self, db, tmp_path):
        assert self._post("ANT00001P1", "LNA00001P1")["success"] is True
        second_out = self._post("ANT00001P1", "LNA00002P1")
        second_in = self._post("ANT00002P1", "LNA00001P1")
        assert second_out["success"] is False and "already connected to LNA00001P1" in second_out["error"]
        assert second_in["success"] is False and "already has ANT00001P1" in second_in["error"]
        assert self._count(tmp_path) == 1

    def test_unknown_part_and_false_claims_are_refused(self, db, tmp_path):
        assert self._post("ANT00001P1", "LNA09999P1")["success"] is False
        # the request claims matching types and polarizations; the parts table says otherwise
        wrong_pol = self._post("ANT00001P1", "LNA00001P2")
        wrong_order = self._post("ANT00001P1", "CXS00001P1", target_type="LNA")
        assert wrong_pol["success"] is False and "Polarization mismatch" in wrong_pol["error"]
        assert wrong_order["success"] is False and "can only connect to LNA" in wrong_order["error"]
        assert self._count(tmp_path) == 0
