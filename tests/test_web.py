"""Tests for the web application: the app itself, the scanner endpoints, the pages and the servers.

Every test talks to the real Flask app over real temporary databases and
checks both the reply and what ended up in the database. Elsewhere: rules
and disconnection (test_rules.py), Replace / Remove (test_replace_remove.py),
who scanned it (test_actor.py), the automatic coax link (test_small_fixes.py).
"""

import os
import sqlite3
import sys
from contextlib import closing

import flask
import pytest

from casman.antenna.grid import load_core_layout
from casman.assembly import rules
from casman.database import actor
from casman.database.initialization import init_all_databases
from casman.web import app as web_app
from casman.web import diagnostics, scanner, server
from casman.web.app import create_app

TYPES = {"ANT": "ANTENNA", "LNA": "LNA", "CXS": "COAXSHORT", "CXL": "COAXLONG", "BAC": "BACBOARD", "SNA": "SNAP"}
PARTS = [
    "ANT00001P1", "ANT00001P2", "ANT00002P1", "LNA00001P1", "LNA00001P2", "LNA00002P1",
    "CXS00001P1", "CXL00001P1", "BAC00101P1", "BAC00102P1", "BAC00101P2",
]
# One whole P1 chain. Grid position CN021E01 is cable number 1 and SNAP input 1A00.
CHAIN = ["ANT00001P1", "LNA00001P1", "CXS00001P1", "CXL00001P1", "BAC00101P1", "SNAP1A00"]
LONG_AGO = "2020-01-01 10:00:00"


def query(path, sql, rows=None):
    """Run one statement (or one per row) on a database file and return what it selects."""
    with closing(sqlite3.connect(str(path))) as conn, conn:
        return (conn.executemany(sql, rows) if rows is not None else conn.execute(sql)).fetchall()


class Site:
    """The web app over one test's own databases."""

    def __init__(self, tmp_path):
        self.parts_db, self.assembled_db = tmp_path / "parts.db", tmp_path / "assembled_casm.db"
        self.client = create_app().test_client()

    def post(self, endpoint, **body):
        return self.client.post("/scanner/api/" + endpoint, json=body).get_json()

    def page(self, url):
        reply = self.client.get(url)
        assert reply.status_code == 200, url
        return reply.get_data(as_text=True)

    def link(self, *parts, **options):
        """Log each part as connected (or ``status``) to the one after it."""
        when, status = options.get("when", LONG_AGO), options.get("status", "connected")
        pol_of = lambda part: "N/A" if part.startswith("SNAP") else part[-1]  # noqa: E731
        query(
            self.assembled_db,
            "INSERT INTO assembly (part_number, part_type, polarization, scan_time, connected_to, "
            "connected_to_type, connected_polarization, connected_scan_time, connection_status) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [(a, TYPES[a[:3]], pol_of(a), when, b, TYPES[b[:3]], pol_of(b), when, status) for a, b in zip(parts, parts[1:])],
        )

    def events(self, columns="part_number, connected_to, connection_status"):
        return query(self.assembled_db, "SELECT %s FROM assembly ORDER BY id" % columns)

    def live(self):
        return sorted((c["part_number"], c["connected_to"]) for c in rules.live_connections())

    def parts(self, sql="SELECT part_number FROM parts ORDER BY part_number"):
        return query(self.parts_db, sql)


@pytest.fixture
def site(tmp_path, monkeypatch):
    actor.set_actor(None)
    diagnostics._reset_for_tests()
    monkeypatch.setenv("CASMAN_PARTS_DB", str(tmp_path / "parts.db"))
    monkeypatch.setenv("CASMAN_ASSEMBLED_DB", str(tmp_path / "assembled_casm.db"))
    init_all_databases()
    query(
        tmp_path / "parts.db",
        "INSERT INTO parts (part_number, part_type, polarization, date_created, date_modified) VALUES (?, ?, ?, 't', 't')",
        [(p, TYPES[p[:3]], p[-1]) for p in PARTS],
    )
    return Site(tmp_path)


# ---- The app ----

def test_home_lists_every_interface_when_both_are_enabled(site):
    home = site.page("/")
    assert all(link in home for link in ('"/scanner"', '"/visualize"', '"/visualize/admin"')) and "CAsMan v" in home


def test_an_app_serves_only_the_interfaces_it_was_created_with(site):
    scanner_only = create_app(enable_scanner=True, enable_visualization=False).test_client()
    home = scanner_only.get("/")
    assert home.status_code == 302 and home.location.endswith("/scanner")      # one interface: go straight to it
    assert scanner_only.get("/scanner/").status_code == 200 and scanner_only.get("/visualize/chains").status_code == 404
    pages_only = create_app(enable_scanner=False, enable_visualization=True).test_client()
    home = pages_only.get("/").get_data(as_text=True)
    assert '"/visualize"' in home and '"/visualize/admin"' in home and '"/scanner"' not in home
    assert pages_only.get("/visualize/chains").status_code == 200 and pages_only.get("/scanner/").status_code == 404


def test_other_origins_may_call_the_app_only_when_cors_is_installed(site, monkeypatch):
    asking = {"Origin": "http://phone.example"}
    assert site.client.get("/", headers=asking).headers.get("Access-Control-Allow-Origin")
    monkeypatch.setattr(web_app, "HAS_CORS", False)          # as if flask-cors were not installed
    plain = create_app().test_client().get("/", headers=asking)
    assert plain.status_code == 200 and "Access-Control-Allow-Origin" not in plain.headers


def test_scanner_page_hands_the_chain_to_its_script_and_versions_its_files(site):
    page = site.page("/scanner/")
    assert '"ANTENNA": "LNA"' in page and '"BACBOARD": "SNAP"' in page       # connectionChain
    assert '"COAXSHORT": "CXS"' in page and 'terminalType: "SNAP"' in page
    script = os.path.join(os.path.dirname(scanner.__file__), "..", "static", "scanner", "scanner.js")
    assert "/static/scanner/scanner.js?v=%d" % int(os.path.getmtime(script)) in page
    assert site.client.get("/static/scanner/scanner.js").status_code == 200


# ---- Scanner: looking parts up ----

@pytest.mark.parametrize("endpoint, body, reason", [
    ("validate-part", {}, "Part number is required"),
    ("validate-part", {"part_number": "  "}, "Part number is required"),
    ("get-connections", {}, "Part number is required"),
    ("check-snap-ports", {"chassis": 1}, "Chassis and slot are required"),
    ("format-snap", {"chassis": 1, "slot": "A"}, "Chassis, slot, and port are required"),
    ("record-connection", {"part_number": "ANT00001P1"}, "Both part numbers are required"),
    ("record-disconnection", {"part_number": "ANT00001P1"}, "Both part numbers are required"),
    ("remove-part", {}, "Part number is required"),
    ("replace-part", {"old_part": "LNA00001P1"}, "Both the old and the new part number are required"),
    ("add-parts", {"count": 1, "polarization": "1"}, "Part type is required"),
    ("part-history", {}, "Part number is required"),
    ("add-note", {"note": "bent pin"}, "Part number is required"),
    ("add-note", {"part_number": "LNA00001P1", "note": " "}, "Note text is required"),
    ("get-notes", {}, "Part number is required"),
    ("check-position", {}, "Grid code required"),
    ("assign-position", {"grid_code": "CN021E01"}, "Antenna number required"),
    ("assign-position", {"antenna_number": "ANT00001"}, "Grid code required"),
    ("get-antenna-position", {}, "Antenna number required"),
])
def test_a_request_missing_something_is_refused_and_writes_nothing(site, endpoint, body, reason):
    reply = site.post(endpoint, **body)
    assert reply["success"] is False and reason in reply["error"]
    assert site.events() == []
    assert len(site.parts()) == len(PARTS)
    assert site.parts("SELECT * FROM part_notes") == [] and site.parts("SELECT * FROM antenna_positions") == []


def test_validate_part_describes_the_part_and_what_it_is_connected_to(site):
    site.link(*CHAIN)
    board = site.post("validate-part", part_number=" BAC00101P1 ")
    assert (board["success"], board["part_number"], board["part_type"], board["polarization"]) == (True, "BAC00101P1", "BACBOARD", "1")
    links = {(c["part_number"], c["connected_to"]): c for c in board["existing_connections"]}
    assert set(links) == {("CXL00001P1", "BAC00101P1"), ("BAC00101P1", "SNAP1A00")}
    jumper = links[("BAC00101P1", "SNAP1A00")]["jumper"]                    # worked out from the SNAP input
    assert (jumper["backboard_end"], jumper["snap_end"], jumper["grid_code"]) == ("N21,1A", "A1", "CN021E01")
    assert "jumper" not in links[("CXL00001P1", "BAC00101P1")]
    snap = site.post("validate-part", part_number="SNAP1A00")
    assert (snap["success"], snap["part_type"], snap["polarization"]) == (True, "SNAP", "N/A")
    assert [c["part_number"] for c in snap["existing_connections"]] == ["BAC00101P1"]
    assert site.post("validate-part", part_number="SNAP4K11")["existing_connections"] == []


@pytest.mark.parametrize("part, reason", [
    ("SNAP5A00", "Invalid SNAP format"), ("SNAP1Z00", "Invalid SNAP format"), ("SNAP1A12", "Invalid SNAP format"),
    ("SNAP1", "Invalid SNAP format"), ("ANT09999P1", "Part ANT09999P1 not found in database"),
])
def test_validate_part_refuses_bad_snap_names_and_unknown_parts(site, part, reason):
    reply = site.post("validate-part", part_number=part)
    assert reply["success"] is False and reason in reply["error"]
    assert site.client.post("/scanner/api/validate-part").status_code in (400, 415)       # no JSON body at all


def test_get_connections_follows_the_log(site):
    site.link(*CHAIN)
    before = site.post("get-connections", part_number="LNA00001P1")
    assert before["count"] == 2 and sorted(c["connected_to"] for c in before["connections"]) == ["CXS00001P1", "LNA00001P1"]
    site.link("LNA00001P1", "CXS00001P1", when="2020-01-02 10:00:00", status="disconnected")
    after = site.post("get-connections", part_number="LNA00001P1")
    assert after["count"] == 1 and after["connections"][0]["part_number"] == "ANT00001P1"
    assert site.post("get-connections", part_number="ANT00002P1") == {"success": True, "connections": [], "count": 0}


def test_check_snap_ports_says_which_inputs_of_a_board_are_taken_and_by_what(site):
    site.link("BAC00101P1", "SNAP1A00")
    site.link("BAC00101P2", "SNAP1A01")
    site.link("BAC00102P1", "SNAP2B04")
    taken = site.post("check-snap-ports", chassis=1, slot="a")
    assert taken["occupied_ports"] == {
        "0": {"snap_part": "SNAP1A00", "connected_to": "BAC00101P1"},
        "1": {"snap_part": "SNAP1A01", "connected_to": "BAC00101P2"},
    }
    assert site.post("check-snap-ports", chassis=1, slot="B")["occupied_ports"] == {}


def test_format_snap_names_a_free_input_and_refuses_a_taken_one_unless_disconnecting(site):
    assert site.post("format-snap", chassis="1", slot="a", port=5) == {
        "success": True, "snap_part": "SNAP1A05", "part_type": "SNAP", "polarization": "N/A"}
    assert site.post("format-snap", chassis=4, slot="K", port="11")["snap_part"] == "SNAP4K11"
    assert site.post("format-snap", chassis=1, slot="A", port=0)["snap_part"] == "SNAP1A00"      # port 0 is not "missing"
    site.link("BAC00101P1", "SNAP1A00")
    connecting = site.post("format-snap", chassis=1, slot="A", port=0)
    assert connecting["success"] is False and connecting["error"] == "Port already connected to BAC00101P1"
    disconnecting = site.post("format-snap", chassis=1, slot="A", port=0, action="disconnect")
    assert (disconnecting["success"], disconnecting["snap_part"], disconnecting["connected_to"]) == (True, "SNAP1A00", "BAC00101P1")


@pytest.mark.parametrize("chassis, slot, port, reason", [
    (5, "A", 0, "Chassis must be between 1 and 4"), ("x", "A", 0, "Invalid chassis number"),
    (1, "L", 0, "Slot must be A through K"), (1, "A", 12, "Port must be between 0 and 11"),
    (1, "A", -1, "Port must be between 0 and 11"), (1, "A", "x", "Invalid port number"),
])
def test_format_snap_refuses_inputs_that_do_not_exist(site, chassis, slot, port, reason):
    assert site.post("format-snap", chassis=chassis, slot=slot, port=port) == {"success": False, "error": reason}


# ---- Scanner: recording ----

def test_record_connection_writes_one_event_describing_both_parts_and_nothing_when_refused(site):
    body = dict(part_number="ANT00001P1", part_type="ANTENNA", polarization="1",
                connected_to="SNAP1A00", connected_to_type="SNAP", connected_polarization="N/A")
    refused = site.post("record-connection", **body)
    assert refused["success"] is False and "ANTENNA can only connect to LNA, not SNAP" in refused["error"]
    assert site.events() == []
    reply = site.post("record-connection", **dict(body, connected_to="LNA00001P1", connected_to_type="LNA", connected_polarization="1"))
    assert reply["success"] and "ANT00001P1" in reply["message"] and "LNA00001P1" in reply["message"]
    rows = site.events("part_number, part_type, polarization, connected_to, connected_to_type, connected_polarization, "
                       "connection_status, scan_time = connected_scan_time, length(scan_time)")
    assert rows == [("ANT00001P1", "ANTENNA", "1", "LNA00001P1", "LNA", "1", "connected", 1, 19)]
    assert site.post("get-connections", part_number="LNA00001P1")["count"] == 1


def test_record_connection_takes_types_and_polarizations_from_the_parts_table_not_from_the_page(site):
    reply = site.post("record-connection", part_number="ANT00001P1", part_type="BANANA", polarization="7",
                      connected_to="LNA00001P1", connected_to_type="X", connected_polarization="9")
    assert reply["success"]
    assert site.events("part_type, polarization, connected_to_type, connected_polarization") == [("ANTENNA", "1", "LNA", "1")]
    assert site.post("record-connection", part_number="LNA00001P1", connected_to="CXS00001P1")["success"]   # nothing else needed


def test_backboard_plan_works_everything_out_from_the_position_and_records_nothing(site):
    plan = site.post("backboard-plan", part_number="bac00101p1", grid_code="cn021e01", pol="A")
    assert plan["success"] and not plan["nothing_to_do"] and plan["disconnects"] == []
    assert (plan["snap_part"], plan["chassis"], plan["slot"], plan["port"]) == ("SNAP1A00", 1, "A", 0)
    assert (plan["long_coax"], plan["long_coax_known"]) == ("CXL00001P1", True)
    assert (plan["jumper"]["backboard_end"], plan["jumper"]["snap_end"]) == ("N21,1A", "A1")
    assert [(c["part_number"], c["connected_to"]) for c in plan["connects"]] == [
        ("CXL00001P1", "BAC00101P1"), ("BAC00101P1", "SNAP1A00")]
    assert site.events() == []
    # east column 2 is cable 2, which is not in the parts list: only the SNAP link is planned
    second = site.post("backboard-plan", part_number="BAC00101P2", grid_code="CN021E02", pol="B")
    assert (second["snap_part"], second["long_coax"], second["long_coax_known"]) == ("SNAP1A03", "CXL00002P2", False)
    assert [(c["part_number"], c["connected_to"]) for c in second["connects"]] == [("BAC00101P2", "SNAP1A03")]


@pytest.mark.parametrize("part, grid_code, pol, reason", [
    ("BAC09999P1", "CN021E01", "A", "Part BAC09999P1 not found in database"),
        ("LNA00001P1", "CN021E01", "A", "LNA00001P1 is a LNA, not a BACBOARD"),
    ("BAC00101P1", "CN021E01", "", "Choose input A (P1) or B (P2)"),
    ("BAC00101P1", "CN021E01", "B", "Polarization mismatch: BAC00101P1 is P1"),
    ("BAC00101P1", "CN099E01", "A", "No SNAP input is defined for CN099E01"),
    ("BAC00101P1", "CS021E06", "A", "No SNAP input is defined for CS021E06"),     # past the last wired position
])
def test_connect_backboard_refuses_what_cannot_be_placed(site, part, grid_code, pol, reason):
    reply = site.post("connect-backboard", part_number=part, grid_code=grid_code, pol=pol)
    assert reply["success"] is False and reason in reply["error"]
    assert site.events() == []


def test_connect_backboard_records_the_coax_and_snap_links_once(site):
    reply = site.post("connect-backboard", part_number="BAC00101P1", grid_code="CN021E01", pol="A")
    assert reply["success"] and reply["message"] == "Connected BAC00101P1 at CN021E01: jumper N21,1A to SNAP chassis 1 slot A ADC 0"
    assert site.live() == [("BAC00101P1", "SNAP1A00"), ("CXL00001P1", "BAC00101P1")]
    described = site.events("part_type, polarization, connected_to_type, connected_polarization")
    assert described == [("COAXLONG", "1", "BACBOARD", "1"), ("BACBOARD", "1", "SNAP", "N/A")]
    again = site.post("connect-backboard", part_number="BAC00101P1", grid_code="CN021E01", pol="A")
    assert again["success"] and "already connected at CN021E01" in again["message"] and len(site.events()) == 2


def test_connect_backboard_replaces_what_is_in_the_way_only_when_told_to(site):
    site.link("CXL00001P1", "BAC00102P1", "SNAP1A00")            # another backboard holds the position
    asked = site.post("connect-backboard", part_number="BAC00101P1", grid_code="CN021E01", pol="A")
    assert asked["success"] is False and asked["needs_replace"] is True
    assert sorted((d["part_number"], d["connected_to"]) for d in asked["disconnects"]) == [
    ("BAC00102P1", "SNAP1A00"), ("CXL00001P1", "BAC00102P1")]
    assert len(site.events()) == 2 and site.live() == [("BAC00102P1", "SNAP1A00"), ("CXL00001P1", "BAC00102P1")]

    assert site.post("connect-backboard", part_number="BAC00101P1", grid_code="CN021E01", pol="A", replace=True)["success"]
    assert site.live() == [("BAC00101P1", "SNAP1A00"), ("CXL00001P1", "BAC00101P1")]
    assert sorted(site.events()[2:]) == [
    ("BAC00101P1", "SNAP1A00", "connected"), ("BAC00102P1", "SNAP1A00", "disconnected"),
        ("CXL00001P1", "BAC00101P1", "connected"), ("CXL00001P1", "BAC00102P1", "disconnected")]


# ---- Scanner: new parts, history and notes ----

def test_add_parts_continues_the_numbering_of_that_type_and_polarization(site):
    reply = site.post("add-parts", part_type="LNA", count=2, polarization="1")
    assert reply == {"success": True, "parts": ["LNA00003P1", "LNA00004P1"], "count": 2,
                     "part_type": "LNA", "polarization": "1"}
    assert site.post("add-parts", part_type="BACBOARD", count=1, polarization="2")["parts"] == ["BAC00102P2"]
    stored = site.parts("SELECT part_number, part_type, polarization FROM parts WHERE date_created != 't' ORDER BY part_number")
    assert stored == [("BAC00102P2", "BACBOARD", "2"), ("LNA00003P1", "LNA", "1"), ("LNA00004P1", "LNA", "1")]
    assert site.post("validate-part", part_number="LNA00004P1")["success"]


@pytest.mark.parametrize("body, reason", [
    ({"part_type": "LNA", "count": 0, "polarization": "1"}, "Count must be greater than 0"),
    ({"part_type": "LNA", "count": -2, "polarization": "1"}, "Count must be greater than 0"),
    ({"part_type": "LNA", "count": 1, "polarization": "3"}, "Polarization must be 1 or 2"),
    ({"part_type": "WIDGET", "count": 1, "polarization": "1"}, "Unknown part type: WIDGET"),
])
def test_add_parts_refuses_a_bad_count_polarization_or_type(site, body, reason):
    reply = site.post("add-parts", **body)
    assert reply["success"] is False and reason in reply["error"]
    assert len(site.parts()) == len(PARTS)


def test_part_history_lists_every_event_of_a_part_newest_first_with_its_notes(site):
    site.link("ANT00001P1", "LNA00001P1")
    site.link("LNA00001P1", "CXS00001P1", when="2020-01-15 10:00:00")
    site.link("LNA00001P1", "CXS00001P1", when="2020-02-01 10:00:00", status="disconnected")
    site.link("ANT00002P1", "LNA00002P1")                                    # another part's history...
    site.link("LNA00002P1", "ANT00002P1")                                    # ...with one scan written from both ends
    assert site.post("add-note", part_number="LNA00001P1", note="  bent pin  ") == {"success": True, "part_number": "LNA00001P1"}
    reply = site.post("part-history", part_number="LNA00001P1")
    assert [(h["part_number"], h["connected_to"], h["status"], h["timestamp"]) for h in reply["history"]] == [
        ("LNA00001P1", "CXS00001P1", "disconnected", "2020-02-01 10:00:00"),
        ("LNA00001P1", "CXS00001P1", "connected", "2020-01-15 10:00:00"),
        ("ANT00001P1", "LNA00001P1", "connected", LONG_AGO),
    ]
    assert (reply["history"][0]["part_type"], reply["history"][0]["connected_to_type"]) == ("LNA", "COAXSHORT")
    assert [n["note"] for n in reply["notes"]] == ["bent pin"]
    assert reply["bench_test"] == {"part_number": "LNA00001P1", "tested": False}   # tests never reach the commissioning site
    antenna = site.post("part-history", part_number="ANT00002P1")
    assert len(antenna["history"]) == 1 and antenna["notes"] == [] and antenna["bench_test"] is None       # not a tested type


def test_notes_are_kept_per_part_and_only_for_parts_that_exist(site):
    assert site.post("add-note", part_number="LNA00001P1", note="first")["success"]
    assert site.post("add-note", part_number="LNA00001P1", note="second")["success"]
    unknown = site.post("add-note", part_number="LNA09999P1", note="lost")
    assert unknown == {"success": False, "error": "Part LNA09999P1 not found in database"}
    notes = site.post("get-notes", part_number="LNA00001P1")
    assert notes["success"] and [n["note"] for n in notes["notes"]] == ["second", "first"]
    assert all(n["timestamp"] for n in notes["notes"])
    assert site.post("get-notes", part_number="LNA00002P1")["notes"] == []
    assert site.parts("SELECT part_number, note FROM part_notes ORDER BY id") == [("LNA00001P1", "first"), ("LNA00001P1", "second")]


# ---- Scanner: antenna grid positions ----

def test_grid_config_gives_the_page_the_core_layout(site):
    reply = site.client.get("/scanner/api/grid-config").get_json()
    array_id, north_rows, south_rows, east_columns, allow_expansion = load_core_layout()
    assert reply["success"] and reply["arrays"]["core"] == {
        "array_id": array_id, "north_rows": north_rows, "south_rows": south_rows,
        "east_columns": east_columns, "allow_expansion": allow_expansion}


def test_assigning_a_position_stores_it_and_the_lookups_find_it(site):
    assert site.post("check-position", grid_code="cn021e01") == {"success": True, "occupied": False, "grid_code": "CN021E01"}
    assert site.post("get-antenna-position", antenna_number="ANT00001P1")["found"] is False
    reply = site.post("assign-position", antenna_number="ant00001p1", grid_code="cn021e01", notes=" by the gate ")
    assert (reply["success"], reply["antenna"], reply["grid_code"]) == (True, "ANT00001", "CN021E01")
    assert site.parts("SELECT antenna_number, grid_code, array_id, row_offset, east_col, notes FROM antenna_positions") == [
        ("ANT00001", "CN021E01", "C", 21, 1, "by the gate")]
    assert site.post("check-position", grid_code="CN021E01") == {
        "success": True, "occupied": True, "antenna": "ANT00001", "grid_code": "CN021E01"}
    found = site.post("get-antenna-position", antenna_number="ANT00001P2")           # either polarization finds it
    assert (found["found"], found["grid_code"], found["row_offset"], found["east_col"]) == (True, "CN021E01", 21, 1)
    # the antenna number without a polarization is accepted too
    assert site.post("assign-position", antenna_number="ANT00002", grid_code="CS001E03")["success"]


def test_a_taken_position_or_a_placed_antenna_moves_only_with_overwrite(site):
    assert site.post("assign-position", antenna_number="ANT00001", grid_code="CN021E01")["success"]
    taken = site.post("assign-position", antenna_number="ANT00002", grid_code="CN021E01")
    assert taken["success"] is False and "CN021E01 already occupied by ANT00001" in taken["error"]
    placed = site.post("assign-position", antenna_number="ANT00001", grid_code="CN020E01")
    assert placed["success"] is False and "ANT00001 already assigned to CN021E01" in placed["error"]
    assert site.parts("SELECT antenna_number, grid_code FROM antenna_positions") == [("ANT00001", "CN021E01")]

    assert site.post("assign-position", antenna_number="ANT00002", grid_code="CN021E01", allow_overwrite=True)["success"]
    assert site.parts("SELECT antenna_number, grid_code FROM antenna_positions") == [("ANT00002", "CN021E01")]


@pytest.mark.parametrize("endpoint, body, reason", [
    ("assign-position", {"antenna_number": "ANT09999", "grid_code": "CN021E01"}, "Antenna ANT09999 not found in database"),
    ("assign-position", {"antenna_number": "ANT00001", "grid_code": "nowhere"}, "Invalid grid code"),
    ("check-position", {"grid_code": "nowhere"}, "Invalid grid code"),
])
def test_positions_refuse_unknown_antennas_and_bad_grid_codes(site, endpoint, body, reason):
    reply = site.post(endpoint, **body)
    assert reply["success"] is False and reason in reply["error"]
    assert site.parts("SELECT * FROM antenna_positions") == []


# ---- Pages ----

@pytest.fixture
def built(site):
    """One whole chain at CN021E01 into a SNAP board that is in the database, and one loose pair."""
    site.link(*CHAIN)
    site.link("ANT00002P1", "LNA00002P1", when="2020-03-01 12:00:00")
    assert site.post("assign-position", antenna_number="ANT00001", grid_code="CN021E01")["success"]
    query(site.parts_db, "INSERT INTO snap_boards (chassis, slot, serial_number, mac_address, ip_address, feng_id, date_added) "
                         "VALUES (1, 'A', 'SN-0042', '00:11:22:33:44:55', '10.0.0.7', 3, 't')")
    return site


def test_chains_page_draws_each_chain_with_its_position_board_and_last_scan(built):
    for url in ("/visualize/", "/visualize/chains"):
        page = built.page(url)
        assert all("View history for %s" % part in page for part in CHAIN + ["ANT00002P1", "LNA00002P1"])
        assert "/visualize/grid?grid=CN021E01" in page
        assert 'data-jumper-near="N21,1A" data-jumper-far="A1"' in page
        assert "SN: SN-0042" in page and "FENG: 3 | PKT: 36" in page and "IP: 10.0.0.7" in page
        assert "Last Part scanned on 2020-03-01 12:00:00" in page
        assert "DUPLICATE CONNECTIONS DETECTED" not in page


def test_chains_page_search_keeps_only_what_matches(built):
    by_link = built.page("/visualize/chains?part=lna00002p1")
    assert "Search match: LNA00002P1" in by_link
    assert "View history for ANT00002P1" in by_link and "View history for BAC00101P1" not in by_link
    by_form = built.client.post("/visualize/chains", data={"search_part": "CN021E01"}).get_data(as_text=True)
    assert "View history for BAC00101P1" in by_form and "View history for LNA00002P1" not in by_form
    assert "No connected chain, antenna or grid position matches" in built.page("/visualize/chains?part=LNA00001P2")


def test_chains_page_says_when_nothing_is_scanned_and_flags_a_part_fed_by_two_others(site):
    assert "No records found in the assembled database." in site.page("/visualize/chains")
    site.link("ANT00001P1", "LNA00001P1")
    site.link("ANT00002P1", "LNA00001P1")
    page = site.page("/visualize/chains")
    assert "DUPLICATE CONNECTIONS DETECTED" in page and "Part LNA00001P1 has 2 parts connected into it" in page
    assert "ANT00001P1 → LNA00001P1" in page and "ANT00002P1 → LNA00001P1" in page
    assert "color: red; border-color: red;" in page


def test_grid_page_finds_a_position_by_kernel_index_antenna_or_grid_code(built):
    for query in ("0", "ant1", "ANT00001P2", "n21e1"):
        page = built.page("/visualize/grid?q=" + query)
        assert "kernel index 0" in page and "/visualize/chains?part=CN021E01" in page, query
        assert all("View history for %s" % part in page for part in CHAIN), query
        assert "jumper N21,1A" in page and "packet index 36" in page and "board serial SN-0042" in page, query
    assert '<td class="fill-p1 ' in built.page("/visualize/grid")                     # the P1 chain reaches its SNAP input
    assert "Nothing found for" in built.page("/visualize/grid?q=ANT00077")
    empty = built.page("/visualize/grid?grid=CS001E01")
    assert "No antenna assigned" in empty and "View history for" not in empty


def test_snap_ports_page_shows_what_feeds_an_input(built):
    page = built.page("/visualize/snap-ports?port=snap1a00&chassis=1&slot=a")
    assert "Chassis 1 &middot; Slot A &middot; ADC 0" in page and "CN021E01 P1" in page
    assert "N21,1A &rarr; A1" in page and "Off standard" not in page
    assert "<td>36</td>" in page and "SN-0042" in page                      # packet index = F-engine ID * 12 + ADC
    assert all("View history for %s" % part in page for part in CHAIN[:-1])
    assert 'chassis-title">Chassis 2' not in page                           # the chassis filter is applied
    everything = built.page("/visualize/snap-ports?port=nonsense&chassis=9")
    assert all('chassis-title">Chassis %d' % n in everything for n in (1, 2, 3, 4))
    assert "Slot A &middot; ADC" not in everything                          # nothing is selected


def test_admin_page_and_the_shared_fonts_are_served(site):
    assert "/visualize/admin/load-grid-positions" in site.page("/visualize/admin")
    font = site.client.get("/visualize/static/fonts/NationalPark-Regular.woff")
    assert font.status_code == 200 and len(font.data) > 1000
    assert site.client.get("/visualize/static/fonts/missing.woff").status_code == 404


# ---- Servers (the only thing replaced is the call that would start listening) ----
MODES = [
    (True, True, "Visualization interface: /visualize", {"scanner", "visualize"}),
    (True, False, "Scanner interface only", {"scanner"}),
    (False, True, "Visualization interface only", {"visualize"}),
]


@pytest.fixture
def fresh(tmp_path, monkeypatch):      # database paths under tmp_path, nothing created yet
    monkeypatch.setenv("CASMAN_PARTS_DB", str(tmp_path / "db" / "parts.db"))
    monkeypatch.setenv("CASMAN_ASSEMBLED_DB", str(tmp_path / "db" / "assembled_casm.db"))
    return tmp_path / "db"


@pytest.mark.parametrize("production", [False, True])
@pytest.mark.parametrize("with_scanner, with_pages, announced, blueprints", MODES)
def test_a_server_creates_the_databases_and_serves_what_was_asked(
    fresh, monkeypatch, capsys, production, with_scanner, with_pages, announced, blueprints
):
    import gunicorn.app.base

    started = []
    monkeypatch.setattr(flask.Flask, "run", lambda app, **options: started.append((app, options)))
    monkeypatch.setattr(gunicorn.app.base.BaseApplication, "run", lambda runner: started.append(
        (runner.load(), {"bind": runner.cfg.bind, "workers": runner.cfg.workers, "worker_class": runner.cfg.worker_class_str})))
    if production:
        server.run_production_server("127.0.0.1", 8123, 2, with_scanner, with_pages)
        expected = {"bind": ["127.0.0.1:8123"], "workers": 2, "worker_class": "sync"}
    else:
        server.run_dev_server("127.0.0.1", 8123, with_scanner, with_pages)
        expected = {"host": "127.0.0.1", "port": 8123, "debug": True}
    (app, options), = started
    assert options == expected and set(app.blueprints) == blueprints
    assert announced in capsys.readouterr().out
    assert query(fresh / "parts.db", "SELECT COUNT(*) FROM parts") == [(0,)]
    assert query(fresh / "assembled_casm.db", "SELECT COUNT(*) FROM assembly") == [(0,)]


def test_production_server_stops_when_gunicorn_is_not_installed(fresh, monkeypatch):
    monkeypatch.setitem(sys.modules, "gunicorn.app.base", None)          # makes the import fail
    with pytest.raises(SystemExit) as stopped:
        server.run_production_server()
    assert stopped.value.code == 1
    assert not fresh.exists()
