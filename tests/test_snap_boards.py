"""Tests for SNAP board configuration, including the switch port (swp) column."""

import sqlite3

import pytest

from casman.database.snap_boards import (
    get_all_snap_boards,
    init_snap_boards_table,
    load_snap_boards_from_csv,
)

HEADER = "chassis,slot,sn,mac,ip,feng_id,swp,notes\n"


def _write_csv(tmp_path, body, header=HEADER):
    path = tmp_path / "snap_boards.csv"
    path.write_text(header + body)
    return str(path)


def _columns(db_path):
    with sqlite3.connect(db_path) as conn:
        return [row[1] for row in conn.execute("PRAGMA table_info(snap_boards)")]


@pytest.fixture
def parts_db(tmp_path, monkeypatch):
    db_path = str(tmp_path / "parts.db")
    monkeypatch.setenv("CASMAN_PARTS_DB", db_path)
    return db_path


class TestSwitchPortColumn:
    def test_new_table_has_swp(self, parts_db):
        init_snap_boards_table()
        assert "swp" in _columns(parts_db)

    def test_migration_adds_swp_and_keeps_rows(self, parts_db):
        """A table created before the swp column gains it without losing data."""
        with sqlite3.connect(parts_db) as conn:
            conn.execute(
                """CREATE TABLE snap_boards (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    chassis INTEGER NOT NULL, slot TEXT NOT NULL,
                    serial_number TEXT UNIQUE NOT NULL, mac_address TEXT UNIQUE NOT NULL,
                    ip_address TEXT UNIQUE NOT NULL, feng_id INTEGER UNIQUE NOT NULL,
                    notes TEXT, date_added TEXT NOT NULL, date_modified TEXT,
                    UNIQUE(chassis, slot))"""
            )
            conn.execute(
                "INSERT INTO snap_boards (chassis, slot, serial_number, mac_address, "
                "ip_address, feng_id, date_added) VALUES (1, 'A', '152', 'm', 'i', 0, 't')"
            )
        assert "swp" not in _columns(parts_db)

        init_snap_boards_table()
        init_snap_boards_table()  # safe to repeat

        assert "swp" in _columns(parts_db)
        boards = get_all_snap_boards()
        assert len(boards) == 1
        assert boards[0]["serial_number"] == "152"
        assert boards[0]["swp"] is None

    def test_reads_table_without_swp_column(self, parts_db):
        """An older database (no swp column) can still be read."""
        with sqlite3.connect(parts_db) as conn:
            conn.execute(
                """CREATE TABLE snap_boards (
                    chassis INTEGER, slot TEXT, serial_number TEXT, mac_address TEXT,
                    ip_address TEXT, feng_id INTEGER, notes TEXT)"""
            )
            conn.execute("INSERT INTO snap_boards VALUES (1, 'A', '152', 'm', 'i', 0, '')")
        boards = get_all_snap_boards()
        assert boards[0]["swp"] is None


class TestLoadSwitchPort:
    def test_loads_swp_values(self, parts_db, tmp_path):
        csv_path = _write_csv(
            tmp_path,
            "1,A,152,aa,10.0.0.1,0,12,first\n"
            "1,B,148,bb,10.0.0.2,1,swp7,with prefix\n"
            "1,C,166,cc,10.0.0.3,2,,not known yet\n",
        )
        stats = load_snap_boards_from_csv(csv_path)
        assert stats["loaded"] == 3 and stats["errors"] == 0
        swp = {b["slot"]: b["swp"] for b in get_all_snap_boards()}
        assert swp == {"A": 12, "B": 7, "C": None}

    def test_csv_without_swp_column_still_loads(self, parts_db, tmp_path):
        csv_path = _write_csv(
            tmp_path,
            "1,A,152,aa,10.0.0.1,0,note\n",
            header="chassis,slot,sn,mac,ip,feng_id,notes\n",
        )
        stats = load_snap_boards_from_csv(csv_path)
        assert stats["loaded"] == 1 and stats["errors"] == 0
        assert get_all_snap_boards()[0]["swp"] is None

    def test_changing_swp_updates_the_board(self, parts_db, tmp_path):
        load_snap_boards_from_csv(_write_csv(tmp_path, "1,A,152,aa,10.0.0.1,0,,\n"))
        stats = load_snap_boards_from_csv(_write_csv(tmp_path, "1,A,152,aa,10.0.0.1,0,5,\n"))
        assert stats["updated"] == 1
        assert get_all_snap_boards()[0]["swp"] == 5
        # loading the same file again changes nothing
        stats = load_snap_boards_from_csv(_write_csv(tmp_path, "1,A,152,aa,10.0.0.1,0,5,\n"))
        assert stats["updated"] == 0 and stats["skipped"] == 1

    def test_duplicate_swp_is_rejected(self, parts_db, tmp_path):
        csv_path = _write_csv(
            tmp_path,
            "1,A,152,aa,10.0.0.1,0,4,\n"
            "1,B,148,bb,10.0.0.2,1,4,\n",
        )
        stats = load_snap_boards_from_csv(csv_path)
        assert stats["loaded"] == 1 and stats["errors"] == 1
        assert [b["slot"] for b in get_all_snap_boards()] == ["A"]

    def test_bad_swp_is_rejected(self, parts_db, tmp_path):
        csv_path = _write_csv(
            tmp_path,
            "1,A,152,aa,10.0.0.1,0,zero,\n"
            "1,B,148,bb,10.0.0.2,1,0,\n",
        )
        stats = load_snap_boards_from_csv(csv_path)
        assert stats["loaded"] == 0 and stats["errors"] == 2
