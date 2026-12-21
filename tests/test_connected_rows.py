"""Tests for how the visualization pages decide which connections are live."""

import sqlite3

import pytest

from casman.database.initialization import init_all_databases
from casman.web import visualize


@pytest.fixture
def log(tmp_path, monkeypatch):
    monkeypatch.setenv("CASMAN_PARTS_DB", str(tmp_path / "parts.db"))
    monkeypatch.setenv("CASMAN_ASSEMBLED_DB", str(tmp_path / "assembled_casm.db"))
    init_all_databases()

    def add(*events):
        with sqlite3.connect(tmp_path / "assembled_casm.db") as conn:
            conn.executemany(
                "INSERT INTO assembly (part_number, connected_to, scan_time, connected_scan_time, connection_status) "
                "VALUES (?, ?, ?, ?, ?)",
                [(s, d, t, t, status) for s, d, t, status in events],
            )

    return add


def live():
    return sorted((row[0], row[1]) for row in visualize._connected_rows())


def test_latest_event_per_pair_decides(log):
    log(
        ("ANT00001P1", "LNA00001P1", "2026-01-01 10:00:00", "connected"),
        ("LNA00001P1", "CXS00001P1", "2026-01-01 10:00:01", "connected"),
        ("LNA00001P1", "CXS00001P1", "2026-01-02 09:00:00", "disconnected"),
        ("ANT00002P1", "LNA00002P1", "2026-01-01 11:00:00", "disconnected"),
        ("ANT00002P1", "LNA00002P1", "2026-01-03 11:00:00", "connected"),
    )
    assert live() == [("ANT00001P1", "LNA00001P1"), ("ANT00002P1", "LNA00002P1")]


def test_a_disconnect_recorded_from_the_other_end_counts(log):
    log(
        ("ANT00001P1", "LNA00001P1", "2026-01-01 10:00:00", "connected"),
        ("LNA00001P1", "ANT00001P1", "2026-01-02 10:00:00", "disconnected"),
    )
    assert live() == []


def test_same_second_goes_to_the_event_recorded_last(log):
    log(
        ("ANT00001P1", "LNA00001P1", "2026-01-01 10:00:00", "connected"),
        ("ANT00001P1", "LNA00001P1", "2026-01-01 10:00:00", "disconnected"),
        ("ANT00002P1", "LNA00002P1", "2026-01-01 10:00:00", "disconnected"),
        ("ANT00002P1", "LNA00002P1", "2026-01-01 10:00:00", "connected"),
    )
    assert live() == [("ANT00002P1", "LNA00002P1")]


def test_an_older_event_added_later_does_not_win(log):
    # a restored old scan gets a new id but keeps its old time
    log(
        ("ANT00001P1", "LNA00001P1", "2026-03-01 10:00:00", "disconnected"),
        ("ANT00001P1", "LNA00001P1", "2026-01-01 10:00:00", "connected"),
    )
    assert live() == []


def test_chains_and_duplicates_follow(log):
    log(
        ("ANT00001P1", "LNA00001P1", "2026-01-01 10:00:00", "connected"),
        ("LNA00001P1", "CXS00001P1", "2026-01-01 10:00:01", "connected"),
        ("LNA00009P1", "CXS00001P1", "2026-01-01 10:00:02", "connected"),
    )
    chains, connections = visualize.get_all_chains()
    assert ["ANT00001P1", "LNA00001P1", "CXS00001P1"] in chains
    assert connections["ANT00001P1"][0] == "LNA00001P1"
    assert {k: sorted(v) for k, v in visualize.get_duplicate_info().items()} == {
        "CXS00001P1": ["LNA00001P1", "LNA00009P1"]
    }


def test_empty_log(log):
    assert visualize.get_all_chains() == ([], {})
    assert visualize.get_duplicate_info() == {}
