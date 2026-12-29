"""Tests for the per-chain antenna map: both polarizations, cable delays,
east/north/up, lookup by packet index, as-of time and file export."""

import csv
import json
import sqlite3

import numpy as np
import pytest

import casman.antenna.sync as antenna_sync
from casman.antenna import get_array_index_map, get_snap_port_mapping
from casman.antenna import inputs
from casman.database.initialization import init_all_databases

C = 299792458.0


@pytest.fixture
def array_db(tmp_path, monkeypatch):
    """Two antennas: CN021E01 complete on both polarizations (P2 off the
    standard cabling), CN004E03 with an incomplete P1 chain."""
    monkeypatch.setattr(antenna_sync, "sync_databases", lambda quiet=True: True)
    db = str(tmp_path)
    init_all_databases(db)
    with sqlite3.connect(tmp_path / "parts.db") as conn:
        conn.executemany(
            "INSERT INTO antenna_positions (antenna_number, array_id, row_offset, east_col, grid_code, assigned_at) "
            "VALUES (?, 'C', ?, ?, ?, ?)",
            [("ANT00291", 21, 1, "CN021E01", "2026-12-21T16:17:19Z"), ("ANT00020", 4, 3, "CN004E03", "2026-07-20T18:00:00Z")],
        )
        conn.executemany(
            "INSERT INTO grid_positions (grid_code, latitude, longitude, height, coordinate_system) VALUES (?, ?, ?, ?, 'WGS84')",
            [("CC000E01", 37.2342852, -118.2834150, 1183.80), ("CN021E01", 37.2343801, -118.2834160, 1183.81)],
        )
        conn.executemany(
            "INSERT INTO snap_boards (chassis, slot, serial_number, mac_address, ip_address, feng_id, date_added) "
            "VALUES (?, ?, ?, ?, ?, ?, 't')",
            [(1, "A", "152", "00:00:00:00:00:01", "10.0.0.1", 0), (1, "J", "160", "00:00:00:00:00:02", "10.0.0.2", 10)],
        )
    events = [
        ("ANT00291P1", "LNA00337P1"), ("LNA00337P1", "CXS00001P1"), ("CXS00001P1", "CXL00001P1"),
        ("CXL00001P1", "BAC00101P1"), ("BAC00101P1", "SNAP1A00"),
        ("ANT00291P2", "LNA00248P2"), ("LNA00248P2", "CXS00001P2"), ("CXS00001P2", "CXL00001P2"),
        ("CXL00001P2", "BAC00001P2"), ("BAC00001P2", "SNAP1J09"),          # not the input it is wired for
        ("ANT00020P1", "LNA00301P1"),
    ]
    with sqlite3.connect(tmp_path / "assembled_casm.db") as conn:
        conn.executemany(
            "INSERT INTO assembly (part_number, connected_to, scan_time, connection_status) "
            "VALUES (?, ?, '2026-12-21 16:25:49', 'connected')",
            events,
        )
    return db


def test_existing_arrays_keep_their_meaning(array_db):
    m = get_array_index_map(db_dir=array_db)
    assert m.shape == (43, 6)
    assert m.kernel_indices[0, 0] == 0 and m.kernel_indices[42, 5] == -1
    assert m.grid_codes[0, 0] == "CN021E01" and m.antenna_numbers[0, 0] == "ANT00291"
    assert m.snap_ports[0, 0] == (1, "A", 0)                 # P1, as before
    assert m.packet_indices[0, 0] == 0 and m.full_signal_chains[0, 0]
    assert m.snap_board_info[0, 0]["adc_input"] == 0
    assert m.coordinates[0, 0, 0] == pytest.approx(37.2343801)
    old = m.get_by_grid_code("CN021E01")
    assert old["kernel_index"] == 0 and old["snap_port"] == (1, "A", 0) and old["ns"] == 0


def test_one_kernel_index_two_chains(array_db):
    m = get_array_index_map(db_dir=array_db)
    assert m.packet_index.shape == (43, 6, 2)
    assert list(m.packet_index[0, 0]) == [0, 129]            # P1 on 1A ADC 0, P2 on 1J ADC 9
    assert m.snap_port[0, 0, 1] == (1, "J", 9)
    assert list(m.chain_complete[0, 0]) == [True, True]
    assert m.chain[0, 0, 0][-1] == "SNAP1A00"
    assert list(m.standard_cabling[0, 0]) == [True, False]
    # incomplete chain: no packet index, but the chain so far is kept
    assert list(m.packet_index[17, 2]) == [-1, -1]
    assert m.chain[17, 2, 0] == ["ANT00020P1", "LNA00301P1"] and not m.chain_complete[17, 2, 0]
    info = m.get_by_grid_code("CN021E01")
    assert info["p1"]["packet_index"] == 0 and info["p2"]["packet_index"] == 129
    assert info["p2"]["standard_cabling"] is False


def test_cable_lengths_and_delays_per_section(array_db):
    m = get_array_index_map(db_dir=array_db)
    assert m.CABLE_SECTIONS == ("short_coax", "long_coax", "jumper")
    lengths = m.cable_length_m[0, 0, 0]
    assert list(lengths) == pytest.approx([1.0, 17.6, 18 * 0.0254])
    expected = [1.0 / (C * 0.66) * 1e9, 17.6 / (C * 0.80) * 1e9, 18 * 0.0254 / (C * 0.695) * 1e9]
    assert list(m.cable_delay_ns[0, 0, 0]) == pytest.approx(expected, abs=1e-3)
    assert m.lna_to_backboard_delay_ns[0, 0, 0] == pytest.approx(expected[0] + expected[1], abs=1e-3)
    assert m.backboard_to_snap_delay_ns[0, 0, 0] == pytest.approx(expected[2], abs=1e-3)
    # off the standard cabling: jumper length is that of the slot it is in (J -> 18 in)
    assert m.cable_length_m[0, 0, 1, 2] == pytest.approx(18 * 0.0254)
    # a position with nothing scanned still has its lengths (N4 E3: 1.75 m, 7.7 m, slot G -> 24 in)
    assert list(m.cable_length_m[17, 2, 0]) == pytest.approx([1.75, 7.7, 24 * 0.0254])


def test_velocity_factors_and_types_come_from_config(array_db, monkeypatch):
    settings = {
        "cables.types.short_coax": "MYCABLE",
        "cables.velocity_factor.MYCABLE": 0.5,
        "cables.exceptions": {"CXL00001P1": "LMR100"},
    }
    real = inputs.get_config
    monkeypatch.setattr(inputs, "get_config", lambda key, default=None: settings.get(key, real(key, default)))
    m = get_array_index_map(db_dir=array_db)
    assert m.cable_delay_ns[0, 0, 0, 0] == pytest.approx(1.0 / (C * 0.5) * 1e9, abs=1e-3)
    assert m.cable_delay_ns[0, 0, 0, 1] == pytest.approx(17.6 / (C * 0.66) * 1e9, abs=1e-3)   # the exception
    assert m.cable_delay_ns[0, 0, 1, 1] == pytest.approx(17.6 / (C * 0.80) * 1e9, abs=1e-3)   # P2 cable unaffected
    assert m.get_by_grid_code("CN021E01")["p1"]["cable_type"] == ("MYCABLE", "LMR100", "RD316")


def test_east_north_up_and_choice_of_reference(array_db):
    m = get_array_index_map(db_dir=array_db)
    assert m.enu_reference == "CC000E01"
    assert list(m.enu[21, 0]) == pytest.approx([0, 0, 0], abs=1e-6)
    east, north, up = m.enu[0, 0]
    assert north == pytest.approx(10.53, abs=0.05) and abs(east) < 0.2 and up == pytest.approx(0.01, abs=0.01)
    assert np.isnan(m.enu[1, 0]).all()                       # no coordinates on record

    own = get_array_index_map(db_dir=array_db, reference="CN021E01")
    assert own.enu_reference == "CN021E01" and list(own.enu[0, 0]) == pytest.approx([0, 0, 0], abs=1e-6)
    point = get_array_index_map(db_dir=array_db, reference=(37.2343801, -118.2834160, 1183.81))
    assert list(point.enu[0, 0]) == pytest.approx([0, 0, 0], abs=1e-6)


def test_lookup_by_packet_index(array_db):
    m = get_array_index_map(db_dir=array_db)
    p2 = m.get_by_packet_index(129)
    assert (p2["antenna_number"], p2["polarization"], p2["grid_code"], p2["kernel_index"]) == ("ANT00291", "P2", "CN021E01", 0)
    assert p2["snap_port"] == (1, "J", 9) and p2["chain"][0] == "ANT00291P2"
    assert len(p2["cable_delay_ns"]) == 3
    assert m.get_by_packet_index(5) is None


def test_snap_input_to_antenna(array_db):
    found = get_snap_port_mapping(1, "A", 0, db_dir=array_db)
    assert (found["antenna"], found["polarization"], found["grid_code"], found["packet_index"]) == ("ANT00291", "P1", "CN021E01", 0)
    empty = get_snap_port_mapping(1, "A", 5, db_dir=array_db)
    assert empty["antenna"] is None and empty["packet_index"] == 5
    assert get_snap_port_mapping(3, "A", 0, db_dir=array_db) is None      # board not configured


def test_as_of_gives_the_earlier_state(array_db):
    with sqlite3.connect(f"{array_db}/assembled_casm.db") as conn:
        conn.execute(
            "INSERT INTO assembly (part_number, connected_to, scan_time, connection_status) "
            "VALUES ('BAC00101P1', 'SNAP1A00', '2026-12-25 09:00:00', 'disconnected')"
        )
    now = get_array_index_map(db_dir=array_db)
    assert not now.chain_complete[0, 0, 0] and now.packet_index[0, 0, 0] == -1
    assert now.last_event_time == "2026-12-25 09:00:00"
    before = get_array_index_map(db_dir=array_db, as_of="2026-12-22")
    assert before.chain_complete[0, 0, 0] and before.packet_index[0, 0, 0] == 0
    assert before.as_of == "2026-12-22 23:59:59" and before.last_event_time == "2026-12-21 16:25:49"
    earlier = get_array_index_map(db_dir=array_db, as_of="2026-08-01")
    assert earlier.antenna_numbers[0, 0] == ""               # assigned later
    assert earlier.antenna_numbers[17, 2] == "ANT00020"


def test_table_and_files(array_db, tmp_path):
    m = get_array_index_map(db_dir=array_db)
    table = m.to_input_table()
    assert len(table) == 43 * 6 * 2
    first = table[0]
    assert (first["packet_index"], first["grid_code"], first["polarization"], first["antenna"]) == (0, "CN021E01", "P1", "ANT00291")
    assert first["short_coax"] == "CXS00001P1" and first["long_coax_length_m"] == 17.6 and first["jumper"] == "N21,1A -> A1"

    saved = json.load(open(m.save(str(tmp_path / "inputs.json"))))
    assert saved["info"]["enu_reference"] == "CC000E01" and saved["info"]["cable_sections"] == ["short_coax", "long_coax", "jumper"]
    assert saved["inputs"][1]["packet_index"] == 129

    with open(m.save(str(tmp_path / "inputs.csv"))) as f:
        lines = f.readlines()
    assert lines[0].startswith("# as_of:")
    rows = list(csv.DictReader(line for line in lines if not line.startswith("#")))
    assert len(rows) == 516 and rows[0]["antenna"] == "ANT00291" and rows[0]["jumper_delay_ns"]
