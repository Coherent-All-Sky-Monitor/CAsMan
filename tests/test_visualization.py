"""Text chain view (casman.visualization), and the parts of the Chains / Core Grid / SNAP pages
(casman.web.visualize) no other test file covers: placing by cable number, search, filters."""

import os
import re
import sqlite3

import pytest

from casman.database.initialization import init_all_databases, init_assembled_db
from casman.visualization import core
from casman.web import visualize

T = "2026-01-01 10:00:00"
INSERT = ("INSERT INTO assembly (part_number, connected_to, scan_time, connected_scan_time, connection_status) "
          "VALUES (?, ?, ?, ?, ?)")


@pytest.fixture
def log(tmp_path, monkeypatch):
    monkeypatch.setenv("CASMAN_PARTS_DB", str(tmp_path / "parts.db"))
    monkeypatch.setenv("CASMAN_ASSEMBLED_DB", str(tmp_path / "assembled_casm.db"))
    init_all_databases()

    def add(*links, status="connected", nxt=T):
        with sqlite3.connect(tmp_path / "assembled_casm.db") as conn:
            conn.executemany(INSERT, [(a, b, T, nxt, status) for a, b in links])

    return add


def chain(*parts):   # links joining the parts in order: chain(a, b, c) -> (a, b), (b, c)
    return list(zip(parts, parts[1:]))


def place(antenna, grid_code, row_offset, east_col):
    with sqlite3.connect(os.environ["CASMAN_PARTS_DB"]) as conn:
        conn.execute("INSERT INTO antenna_positions (antenna_number, array_id, row_offset, east_col, grid_code, "
                     "assigned_at) VALUES (?, 'C', ?, ?, ?, 't')", (antenna, row_offset, east_col, grid_code))


class TestTextChains:
    def test_empty_log(self, log):
        assert core.format_ascii_chains() == "No assembly connections found."
        assert core.get_duplicate_connections() == {}

    def test_each_live_chain_is_one_line_from_its_head_and_is_counted(self, log):
        log(*chain("ANT00001P1", "LNA00001P1", "CXS00001P1", "CXL00001P1"))
        log(("ANT00002P1", "LNA00002P1"), ("ANT00003P1", "LNA00003P1"))
        log(("ANT00003P1", "LNA00003P1"), status="disconnected")
        lines = core.format_ascii_chains().splitlines()
        assert lines[0] == "CASM Assembly Connections:"
        assert "ANT00001P1 ---> LNA00001P1 ---> CXS00001P1 ---> CXL00001P1" in lines
        assert "ANT00002P1 ---> LNA00002P1" in lines
        assert not any("ANT00003P1" in line for line in lines)
        assert "DUPLICATE CONNECTIONS DETECTED:" not in lines

    def test_part_connected_twice_is_listed_as_a_duplicate(self, log):
        log(("ANT00001P1", "LNA00001P1"), ("ANT00001P1", "LNA00002P1"), ("ANT00002P1", "LNA00003P1"), nxt=None)
        assert core.get_duplicate_connections() == {"ANT00001P1": [("LNA00001P1", T, "None"), ("LNA00002P1", T, "None")]}
        text = core.format_ascii_chains()
        assert "ANT00001P1 ---> LNA00001P1" in text and "ANT00001P1 ---> LNA00002P1" in text
        assert f"Part ANT00001P1 has 2 database entries:\n  1. FRM: {T}, NXT: None, connects to: LNA00001P1" in text

    def test_part_reached_by_two_routes_is_on_both_lines(self, log):
        log(("ANT00001P1", "LNA00001P1"), ("ANT00001P1", "LNA00002P1"),
            ("LNA00001P1", "CXS00001P1"), ("LNA00002P1", "CXS00001P1"))
        lines = core.format_ascii_chains().splitlines()
        assert [line for line in lines if "CXS00001P1" in line] == [
            "ANT00001P1 ---> LNA00001P1 ---> CXS00001P1", "ANT00001P1 ---> LNA00002P1 ---> CXS00001P1",
        ]

    def test_a_loop_of_connections_is_printed_once_round_and_marked(self, log):
        log(*chain("ANT00001P1", "LNA00001P1", "CXS00001P1", "ANT00001P1"))
        assert "ANT00001P1 ---> LNA00001P1 ---> CXS00001P1 ---> ANT00001P1 (loop)" in core.format_ascii_chains().splitlines()

    def test_named_folder_is_read_and_an_unreadable_one_is_empty(self, log, tmp_path):
        other = tmp_path / "other"
        other.mkdir()
        init_assembled_db(str(other))
        with sqlite3.connect(other / "assembled_casm.db") as conn:
            conn.executemany(INSERT, [("ANT00007P1", lna, T, T, "connected") for lna in ("LNA00007P1", "LNA00008P1")])
        assert "ANT00007P1 ---> LNA00007P1" in core.format_ascii_chains(db_dir=str(other))
        assert list(core.get_duplicate_connections(str(other))) == ["ANT00007P1"]
        assert core.format_ascii_chains() == "No assembly connections found."   # the configured one is untouched
        missing = str(tmp_path / "no-such-folder")
        assert core.get_duplicate_connections(missing) == {}
        assert core.format_ascii_chains(missing) == "No assembly connections found."

@pytest.fixture
def site(log):
    """ANT00001 at CN021E01 with a full P1 chain and a short P2 chain, an
    antenna with no position, a fragment with coax cable 7 and one without coax."""
    place("ANT00001", "CN021E01", 21, 1)
    log(*chain("ANT00001P1", "LNA00001P1", "CXS00001P1", "CXL00001P1", "BAC00001P1", "SNAP1A00"))
    log(("ANT00001P2", "LNA00001P2"), ("ANT00002P1", "LNA00002P1"))
    log(*chain("CXS00007P2", "CXL00007P2", "BAC00007P2", "SNAP1B01"))
    log(("BAC00009P1", "SNAP2A00"))
    with sqlite3.connect(os.environ["CASMAN_PARTS_DB"]) as conn:
        conn.execute("INSERT INTO snap_boards (chassis, slot, serial_number, mac_address, ip_address, feng_id, "
                     "date_added) VALUES (1, 'B', 'SN-B', '00:11:22:33:44:55', '10.0.0.7', 3, 't')")
    from casman.web.app import create_app

    return create_app().test_client()


def page(client, url):
    response = client.get(url)
    assert response.status_code == 200
    return response.get_data(as_text=True)


class TestPlacingByCableNumber:
    @pytest.mark.parametrize("part, grid_code", [
        ("CXS00001P1", "CN021E01"), ("CXL00007P2", "CN020E01"),   # six to a row, from the north-west corner
        ("CXS00127P1", "CC000E01"), ("CXL00258P1", "CS021E06"),
        ("CXS00259P1", None), ("CXS00000P1", None), ("LNA00001P1", None),   # off the grid, or not a coax cable
    ])
    def test_cable_number_gives_the_grid_position(self, part, grid_code):
        assert visualize.cable_grid_code(part, ["CXS", "CXL"]) == grid_code

    def test_fragment_joins_the_block_of_its_cable_number(self, site):
        blocks, unplaced, n_cols = visualize.build_chain_blocks(visualize.get_all_chains()[0])
        assert n_cols == 5 and unplaced == [["BAC00009P1", "SNAP2A00"]]
        assert [(b["grid_code"], b["antenna"]) for b in blocks] == [
            ("CN021E01", "ANT00001"), ("CN020E01", None), (None, "ANT00002")]
        p1, p2 = blocks[1]["pols"]
        assert not p1["connected"] and p1["cells"] == []
        assert [(c["part"], c["fragment"]) for c in p2["cells"]] == [
            ("CXS00007P2", True), ("CXL00007P2", True), ("BAC00007P2", True), ("SNAP1B01", True)]
        assert p2["cells"][0]["from"] is None                 # no arrow from the antenna box

    def test_grid_status_tells_scanned_from_placed(self, site):
        status, _ = visualize.build_grid_status(visualize.get_all_chains()[0])
        assert status["CN021E01"]["P1"] == {"stages": ["on"] * 5, "summary": "reaches SNAP1A00"}
        assert status["CN021E01"]["P2"] == {"stages": ["on"] + ["off"] * 4, "summary": "stops at LNA00001P2"}
        assert status["CN020E01"]["P2"] == {"stages": ["off"] + ["frag"] * 4,
                                            "summary": "nothing scanned; 4 part(s) placed by cable number"}
        assert "CN019E01" not in status


class TestChainsPageSearch:
    def blocks(self, search):
        blocks, unplaced, _ = visualize.build_chain_blocks(visualize.get_all_chains()[0], search)
        shown = [(b["grid_code"] or b["antenna"], [p["pol"] for p in b["pols"]], b["selected"]) for b in blocks]
        return shown, unplaced

    def test_part_number_keeps_only_its_chain(self, site):
        assert self.blocks("lna00001p2") == ([("CN021E01", ["P2"], False)], [])
        assert self.blocks("CXL00007P2") == ([("CN020E01", ["P2"], False)], [])
        assert self.blocks("SNAP2A00") == ([], [["BAC00009P1", "SNAP2A00"]])
        assert self.blocks("ANT00099") == ([], [])               # in no chain: nothing shown

    @pytest.mark.parametrize("search", ["ANT00001", "CN021E01"])
    def test_antenna_number_or_grid_code_keeps_the_whole_block(self, site, search):
        assert self.blocks(search) == ([("CN021E01", ["P1", "P2"], True)], [])

    def test_page_marks_fragments_and_snap_board_details(self, site):
        html = page(site, "/visualize/chains")
        assert "Not placed (no antenna and no cable number to place them by)" in html
        assert "SN: SN-B" in html and "FENG: 3 | PKT: 37" in html and "IP: 10.0.0.7" in html
        searched = site.post("/visualize/chains", data={"search_part": "ant00002p1"}).get_data(as_text=True)
        assert "LNA00002P1" in searched and "LNA00001P1" not in searched and "Not placed" not in searched


class TestCoreGridPage:
    @pytest.mark.parametrize("url", ["q=0", "q=n21e1", "q=CN021E01", "q=ant1", "q=ANT00001P2",
                                     "kernel=0", "grid=CN021E01", "antenna=ANT00001P1"])
    def test_search_by_kernel_index_grid_code_or_antenna(self, site, url):
        html = page(site, "/visualize/grid?" + url)
        assert '<div class="detail-code">CN021E01</div>' in html and "kernel index 0" in html

    def test_position_without_an_antenna_and_antenna_without_a_position(self, site):
        html = page(site, "/visualize/grid?q=6")
        assert '<div class="detail-code">CN020E01</div>' in html
        assert "No antenna assigned" in html and "CXS00007P2" in html
        html = page(site, "/visualize/grid?q=ANT00002")
        assert '<div class="detail-code">No position</div>' in html and "LNA00002P1" in html

    @pytest.mark.parametrize("url", ["q=ANT00099", "q=999", "grid=NOWHERE", "q=WHAT"])
    def test_search_that_finds_nothing_says_so(self, site, url):
        assert "Nothing found for" in page(site, "/visualize/grid?" + url)

    def test_cell_colour_follows_how_much_is_scanned(self, site, log):
        def colour(grid_code):
            cell = r'<td class="([^"]*)">\s*<a class="cell" href="/visualize/grid\?grid=' + grid_code
            return re.search(cell, page(site, "/visualize/grid")).group(1).strip()

        place("ANT00003", "CN021E03", 21, 3)
        assert colour("CN021E01") == "fill-p1"                 # P1 reaches a SNAP port, P2 does not
        assert colour("CN021E03") == "fill-low"                # assigned, nothing scanned
        assert colour("CN020E01") == "empty has-fragments"     # no antenna; parts placed by cable number
        assert colour("CN021E02") == "empty"
        log(*chain("LNA00001P2", "CXS00002P2", "CXL00002P2", "BAC00002P2", "SNAP1A01"))
        assert colour("CN021E01") == "fill-both"
        assert "10 of 10 connections scanned" in page(site, "/visualize/grid")


class TestSnapPortsPage:
    def test_selected_port_shows_its_board_and_chain(self, site):
        html = page(site, "/visualize/snap-ports?port=snap1b01")
        assert '<div class="detail-code">SNAP1B01</div>' in html
        assert "<th>Packet index</th><td>37</td>" in html and "<th>Board serial</th><td>SN-B</td>" in html
        assert "chain starts at CXS00007P2, no antenna scanned" in html      # tooltips on the port map
        assert "SNAP1A00 | ANT00001P1 at CN021E01 | kernel 0" in html

    def test_chassis_and_slot_filters(self, site):
        html = page(site, "/visualize/snap-ports?chassis=1&slot=b")
        assert "port=SNAP1B01&amp;chassis=1&amp;slot=B" in html   # the filter is kept when a port is picked
        assert "port=SNAP1A00" not in html and "port=SNAP2B01" not in html

    @pytest.mark.parametrize("url", ["chassis=9&slot=Z", "chassis=x", "port=SNAP9Z99", "port=LNA00001P1"])
    def test_bad_filter_or_port_shows_every_port_and_no_selection(self, site, url):
        html = page(site, "/visualize/snap-ports?" + url)
        assert "port=SNAP1A00" in html and "port=SNAP4K11" in html
        assert '<div class="detail-code">' not in html
