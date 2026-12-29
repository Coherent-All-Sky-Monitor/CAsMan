"""Tests that Replace Part and Remove Part are recorded all together or not at all."""

import sqlite3

import pytest

from casman.database import actor
from casman.database.initialization import init_all_databases
from casman.web import scanner


@pytest.fixture
def client(tmp_path, monkeypatch):
    actor.set_actor(None)
    monkeypatch.setenv("CASMAN_PARTS_DB", str(tmp_path / "parts.db"))
    monkeypatch.setenv("CASMAN_ASSEMBLED_DB", str(tmp_path / "assembled_casm.db"))
    init_all_databases()
    parts = [
        ("ANT00001P1", "ANTENNA", "1"), ("LNA00001P1", "LNA", "1"), ("LNA00002P1", "LNA", "1"),
        ("LNA00003P1", "LNA", "1"), ("LNA00001P2", "LNA", "2"), ("CXS00001P1", "COAXSHORT", "1"),
        ("CXS00002P1", "COAXSHORT", "1"), ("CXL00001P1", "COAXLONG", "1"),
        ("BAC00101P1", "BACBOARD", "1"), ("BAC00102P1", "BACBOARD", "1"),
    ]
    with sqlite3.connect(tmp_path / "parts.db") as conn:
        conn.executemany(
            "INSERT INTO parts (part_number, part_type, polarization, date_created, date_modified) VALUES (?, ?, ?, 't', 't')",
            parts,
        )
    links = [
        ("ANT00001P1", "ANTENNA", "LNA00001P1", "LNA"), ("LNA00001P1", "LNA", "CXS00001P1", "COAXSHORT"),
        ("CXL00001P1", "COAXLONG", "BAC00101P1", "BACBOARD"), ("BAC00101P1", "BACBOARD", "SNAP1A00", "SNAP"),
    ]
    with sqlite3.connect(tmp_path / "assembled_casm.db") as conn:
        conn.executemany(
            "INSERT INTO assembly (part_number, part_type, polarization, scan_time, connected_to, connected_to_type, "
            "connected_polarization, connected_scan_time, connection_status) "
            "VALUES (?, ?, '1', '2026-01-01 10:00:00', ?, ?, '1', '2026-01-01 10:00:00', 'connected')",
            links,
        )
    from casman.web.app import create_app

    return create_app().test_client(), tmp_path


def live(tmp_path):
    with sqlite3.connect(tmp_path / "assembled_casm.db") as conn:
        latest = {}
        for s, d, status in conn.execute("SELECT part_number, connected_to, connection_status FROM assembly ORDER BY scan_time, id"):
            latest[tuple(sorted((s, d)))] = (s, d, status)
    return sorted((s, d) for s, d, status in latest.values() if status == "connected")


def count(tmp_path):
    with sqlite3.connect(tmp_path / "assembled_casm.db") as conn:
        return conn.execute("SELECT COUNT(*) FROM assembly").fetchone()[0]


def test_replace_moves_every_connection_to_the_new_part(client):
    c, tmp = client
    result = c.post("/scanner/api/replace-part", headers={"Cf-Access-Authenticated-User-Email": "jane@example.org"},
                    json={"old_part": "LNA00001P1", "new_part": "LNA00002P1", "note": "bent pin"}).get_json()
    assert result["success"] and len(result["transferred"]) == 2 and not result["note_failed"]
    assert live(tmp) == [
        ("ANT00001P1", "LNA00002P1"), ("BAC00101P1", "SNAP1A00"),
        ("CXL00001P1", "BAC00101P1"), ("LNA00002P1", "CXS00001P1"),
    ]
    with sqlite3.connect(tmp / "assembled_casm.db") as conn:
        assert {r[0] for r in conn.execute("SELECT scanned_by FROM assembly WHERE id > 4")} == {"jane"}
    with sqlite3.connect(tmp / "parts.db") as conn:
        notes = dict(conn.execute("SELECT part_number, note FROM part_notes"))
    assert notes == {"LNA00001P1": "Replaced by LNA00002P1: bent pin", "LNA00002P1": "Replacing LNA00001P1: bent pin"}


def test_replacing_a_backboard_keeps_its_long_coax_and_snap_input(client):
    c, tmp = client
    assert c.post("/scanner/api/replace-part", json={"old_part": "BAC00101P1", "new_part": "BAC00102P1"}).get_json()["success"]
    assert ("CXL00001P1", "BAC00102P1") in live(tmp) and ("BAC00102P1", "SNAP1A00") in live(tmp)
    assert not any("BAC00101P1" in link for link in live(tmp))


@pytest.mark.parametrize(
    "new_part, reason",
    [
        ("LNA00001P1", "different"), ("CXS00002P1", "same type"), ("LNA00001P2", "same polarization"),
        ("LNA09999P1", "not found"),
    ],
)
def test_replace_refuses_an_unsuitable_part(client, new_part, reason):
    c, tmp = client
    before = count(tmp)
    result = c.post("/scanner/api/replace-part", json={"old_part": "LNA00001P1", "new_part": new_part}).get_json()
    assert result["success"] is False and reason in result["error"]
    assert count(tmp) == before


def test_replace_refuses_a_part_that_is_in_use_or_an_old_part_with_nothing(client):
    c, tmp = client
    c.post("/scanner/api/record-connection", json={
        "part_number": "LNA00003P1", "part_type": "LNA", "polarization": "1",
        "connected_to": "CXS00002P1", "connected_to_type": "COAXSHORT", "connected_polarization": "1"})
    before = count(tmp)
    busy = c.post("/scanner/api/replace-part", json={"old_part": "LNA00001P1", "new_part": "LNA00003P1"}).get_json()
    assert busy["success"] is False and "already connected to CXS00002P1" in busy["error"]
    idle = c.post("/scanner/api/replace-part", json={"old_part": "LNA00002P1", "new_part": "LNA00001P2"}).get_json()
    assert idle["success"] is False
    assert count(tmp) == before


def test_a_failure_while_recording_changes_nothing(client, monkeypatch):
    c, tmp = client
    before_live, before = live(tmp), count(tmp)

    real = sqlite3.connect

    class Failing:
        def __init__(self, conn):
            self._conn = conn

        def __getattr__(self, name):
            return getattr(self._conn, name)

        def __enter__(self):
            return self._conn.__enter__()

        def __exit__(self, *args):
            return self._conn.__exit__(*args)

        def executemany(self, sql, rows):
            rows = list(rows)
            self._conn.executemany(sql, rows[:1])          # half the work lands...
            raise sqlite3.OperationalError("disk I/O error")  # ...then it fails

    from casman.assembly import connections

    monkeypatch.setattr(connections.sqlite3, "connect", lambda *a, **k: Failing(real(*a, **k)))
    replace = c.post("/scanner/api/replace-part", json={"old_part": "LNA00001P1", "new_part": "LNA00002P1"}).get_json()
    remove = c.post("/scanner/api/remove-part", json={"part_number": "LNA00001P1"}).get_json()
    monkeypatch.undo()

    assert replace["success"] is False and "Nothing was changed" in replace["error"]
    assert remove["success"] is False and "Nothing was changed" in remove["error"]
    assert live(tmp) == before_live and count(tmp) == before


def test_remove_disconnects_everything_at_once_with_real_values(client):
    c, tmp = client
    result = c.post("/scanner/api/remove-part", json={"part_number": "lna00001p1"}).get_json()
    assert result["success"] and len(result["disconnected"]) == 2
    assert live(tmp) == [("BAC00101P1", "SNAP1A00"), ("CXL00001P1", "BAC00101P1")]
    with sqlite3.connect(tmp / "assembled_casm.db") as conn:
        rows = conn.execute("SELECT part_type, polarization, connected_polarization FROM assembly WHERE connection_status = 'disconnected'").fetchall()
    assert all(r[1] == "1" and r[2] == "1" and r[0] for r in rows)        # not the old 'X' placeholders

    again = c.post("/scanner/api/remove-part", json={"part_number": "LNA00001P1"}).get_json()
    assert again["success"] and again["disconnected"] == []
