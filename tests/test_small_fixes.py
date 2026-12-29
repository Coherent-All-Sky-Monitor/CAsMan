"""Tests for: off-standard cabling shown honestly and the automatic
short-to-long coax link."""

import sqlite3

import pytest

from casman.database import actor
from casman.database.initialization import init_all_databases


@pytest.fixture
def client(tmp_path, monkeypatch):
    actor.set_actor(None)
    monkeypatch.setenv("CASMAN_PARTS_DB", str(tmp_path / "parts.db"))
    monkeypatch.setenv("CASMAN_ASSEMBLED_DB", str(tmp_path / "assembled_casm.db"))
    init_all_databases()
    parts = [
        ("ANT00001P1", "ANTENNA", "1"), ("LNA00001P1", "LNA", "1"), ("LNA00002P1", "LNA", "1"),
        ("CXS00001P1", "COAXSHORT", "1"), ("CXL00001P1", "COAXLONG", "1"),
        ("CXS00002P1", "COAXSHORT", "1"), ("CXL00002P1", "COAXLONG", "1"),
        ("CXS00003P1", "COAXSHORT", "1"),                       # no matching long coax in the parts list
        ("BAC00101P1", "BACBOARD", "1"),
    ]
    with sqlite3.connect(tmp_path / "parts.db") as conn:
        conn.executemany(
            "INSERT INTO parts (part_number, part_type, polarization, date_created, date_modified) VALUES (?, ?, ?, 't', 't')",
            parts,
        )
    from casman.web.app import create_app

    return create_app().test_client(), tmp_path


def links(tmp_path):
    with sqlite3.connect(tmp_path / "assembled_casm.db") as conn:
        return conn.execute("SELECT part_number, connected_to, connection_status FROM assembly ORDER BY id").fetchall()


def connect(c, a, a_type, b, b_type):
    return c.post("/scanner/api/record-connection", json={
        "part_number": a, "part_type": a_type, "polarization": "1",
        "connected_to": b, "connected_to_type": b_type, "connected_polarization": "1"}).get_json()


class TestAutomaticCoaxLink:
    def test_connecting_an_lna_to_a_short_coax_also_links_the_long_coax(self, client):
        c, tmp = client
        result = connect(c, "LNA00001P1", "LNA", "CXS00001P1", "COAXSHORT")
        assert result["success"] and result["also_connected"] == "CXL00001P1"
        assert "Also recorded CXS00001P1 → CXL00001P1" in result["message"]
        assert links(tmp) == [("LNA00001P1", "CXS00001P1", "connected"), ("CXS00001P1", "CXL00001P1", "connected")]
        with sqlite3.connect(tmp / "assembled_casm.db") as conn:
            row = conn.execute("SELECT part_type, polarization, connected_to_type, connected_polarization FROM assembly WHERE id = 2").fetchone()
        assert row == ("COAXSHORT", "1", "COAXLONG", "1")

    def test_nothing_extra_when_the_link_exists_or_cannot_be_made(self, client):
        c, tmp = client
        connect(c, "CXS00002P1", "COAXSHORT", "CXL00002P1", "COAXLONG")           # already scanned by hand
        assert connect(c, "LNA00002P1", "LNA", "CXS00002P1", "COAXSHORT")["also_connected"] is None
        assert connect(c, "ANT00001P1", "ANTENNA", "LNA00001P1", "LNA")["also_connected"] is None   # not a coax
        assert len(links(tmp)) == 3

    def test_no_link_when_the_long_coax_is_not_a_known_part(self, client):
        c, tmp = client
        from casman.assembly.connections import link_matching_long_coax

        assert link_matching_long_coax("CXS00003P1") is None
        assert link_matching_long_coax("LNA00001P1") is None
        assert links(tmp) == []

    def test_command_line_does_the_same(self, client, monkeypatch):
        _, tmp = client
        from casman.assembly import interactive

        answers = iter(["LNA00001P1", "CXS00001P1", "quit"])
        printed = []
        monkeypatch.setattr("builtins.input", lambda prompt="": next(answers))
        monkeypatch.setattr("builtins.print", lambda *a, **k: printed.append(" ".join(map(str, a))))
        interactive.scan_and_assemble_interactive()
        assert [l[:2] for l in links(tmp)] == [("LNA00001P1", "CXS00001P1"), ("CXS00001P1", "CXL00001P1")]
        assert any("Also recorded: CXS00001P1 --> CXL00001P1" in line for line in printed)


class TestOffStandardCabling:
    def test_standard_chain_gets_its_jumper_name(self):
        from casman.web.visualize import jumper_for_chain

        j = jumper_for_chain("SNAP1A00", "CN021E01", "P1")
        assert j["standard"] is True and (j["backboard_end"], j["snap_end"]) == ("N21,1A", "A1")
        assert jumper_for_chain("SNAP1A00", None, None)["standard"] is True       # position unknown: nothing to contradict

    def test_off_standard_chain_claims_no_jumper_name(self):
        from casman.web.visualize import jumper_for_chain

        j = jumper_for_chain("SNAP1J08", "CS019E01", "P1")       # input wired for N12 E5 P1
        assert j["standard"] is False
        assert j["backboard_end"] == "non-standard" and j["snap_end"] == "J9"
        assert j["wired_for"] == "CN012E05 P1" and j["length_in"] == 18
        spare = jumper_for_chain("SNAP4J08", "CS019E01", "P1")   # an input with no jumper defined
        assert spare["standard"] is False and spare["wired_for"] is None
        wrong_pol = jumper_for_chain("SNAP1A00", "CN021E01", "P2")
        assert wrong_pol["standard"] is False

    def test_pages_show_it(self, client):
        c, tmp = client
        with sqlite3.connect(tmp / "parts.db") as conn:
            conn.execute("INSERT INTO antenna_positions (antenna_number, array_id, row_offset, east_col, grid_code, assigned_at) "
                         "VALUES ('ANT00001', 'C', -19, 1, 'CS019E01', 't')")
        chain = [("ANT00001P1", "LNA00001P1"), ("LNA00001P1", "CXS00001P1"), ("CXS00001P1", "CXL00001P1"),
                 ("CXL00001P1", "BAC00101P1"), ("BAC00101P1", "SNAP1J08")]
        with sqlite3.connect(tmp / "assembled_casm.db") as conn:
            conn.executemany("INSERT INTO assembly (part_number, connected_to, scan_time, connected_scan_time, connection_status) "
                             "VALUES (?, ?, '2026-01-01 10:00:00', '2026-01-01 10:00:00', 'connected')", chain)
        grid = c.get("/visualize/grid?q=CS019E01").get_data(as_text=True)
        assert "off standard cabling: input J9 is wired for CN012E05 P1" in grid
        assert "jumper N12,5A" not in grid
        chains = c.get("/visualize/chains?part=ANT00001").get_data(as_text=True)
        assert 'data-jumper-near="non-standard" data-jumper-far="J9"' in chains
        ports = c.get("/visualize/snap-ports?port=SNAP1J08").get_data(as_text=True)
        assert "Off standard: the chain plugged in is from CS019E01 P1" in ports
