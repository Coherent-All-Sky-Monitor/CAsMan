"""Tests for casman.assembly: recording connections, reading them back, and the
command-line scanners. Everything runs against real databases under tmp_path;
only the keyboard (builtins.input) and sys.argv are faked."""

import gc
import sqlite3

import pytest

from casman.assembly import connections, interactive
from casman.assembly.chains import build_connection_chains, print_assembly_chains
from casman.assembly.data import get_assembly_connections
from casman.database import actor
from casman.database.initialization import init_all_databases, init_assembled_db

KIND = {"ANT": "ANTENNA", "LNA": "LNA", "CXS": "COAXSHORT", "CXL": "COAXLONG", "BAC": "BACBOARD", "SNA": "SNAP"}
PARTS = [
    "ANT00001P1", "ANT00002P1", "LNA00001P1", "LNA00002P1", "CXS00001P1", "CXS00003P1",
    "CXL00001P1", "CXL00002P1", "BAC00001P1", "BAC00002P1",
]
T1, T2, T3 = "2024-01-01 10:00:00", "2024-01-01 10:05:00", "2024-01-01 10:10:00"
ANT_LNA = ("ANT00001P1", "LNA00001P1", T1, "connected")
LNA_CXS = ("LNA00001P1", "CXS00001P1", T2, "connected")
# Jumper N21,1A / A1 serves grid position CN021E01 (cable number 1) and SNAP input SNAP1A00.


class Db:
    """The temporary databases of one test."""

    def __init__(self, folder):
        self.folder = folder

    def log(self, *events, folder=None):
        """Add (part_number, connected_to, scan_time, status) events to the assembly log."""
        with sqlite3.connect(str((folder or self.folder) / "assembled_casm.db")) as conn:
            conn.executemany(
                "INSERT INTO assembly (part_number, part_type, polarization, scan_time, connected_to, "
                "connected_to_type, connected_polarization, connected_scan_time, connection_status) "
                "VALUES (?, ?, '1', ?, ?, ?, '1', ?, ?)",
                [(s, KIND[s[:3]], t, d, KIND[d[:3]], t, status) for s, d, t, status in events],
            )

    def rows(self, columns="part_number, connected_to, connection_status"):
        with sqlite3.connect(str(self.folder / "assembled_casm.db")) as conn:
            return conn.execute(f"SELECT {columns} FROM assembly ORDER BY id").fetchall()

    def live(self):
        return [c[:2] for c in get_assembly_connections()]

    def refuse_writes(self, when="1"):
        """Make the database itself reject new events (all, or those matching ``when``)."""
        with sqlite3.connect(str(self.folder / "assembled_casm.db")) as conn:
            conn.execute(
                f"CREATE TRIGGER refuse BEFORE INSERT ON assembly WHEN {when} "
                "BEGIN SELECT RAISE(ABORT, 'database or disk is full'); END"
            )


@pytest.fixture
def db(tmp_path, monkeypatch):
    actor.set_actor(None)
    monkeypatch.setenv("CASMAN_PARTS_DB", str(tmp_path / "parts.db"))
    monkeypatch.setenv("CASMAN_ASSEMBLED_DB", str(tmp_path / "assembled_casm.db"))
    init_all_databases()
    with sqlite3.connect(str(tmp_path / "parts.db")) as conn:
        conn.executemany(
            "INSERT INTO parts (part_number, part_type, polarization, date_created, date_modified) "
            "VALUES (?, ?, '1', 't', 't')",
            [(p, KIND[p[:3]]) for p in PARTS],
        )
    yield Db(tmp_path)
    actor.set_actor(None)
    gc.collect()   # connections left open by a failed write are closed here, not during a later test


@pytest.fixture
def typed(monkeypatch):
    """typed("a", "b", ...) scripts what the user types; an exception in the list is raised."""

    def script(*answers):
        replies = iter(answers)

        def fake_input(prompt=""):
            reply = next(replies, None)
            if reply is None:
                pytest.fail(f"no scripted answer left for prompt {prompt!r}")
            if isinstance(reply, BaseException):
                raise reply
            return reply

        monkeypatch.setattr("builtins.input", fake_input)

    return script


def record(function=connections.record_assembly_connection, source="ANT00001P1", **kwargs):
    return function(source, "ANTENNA", "P1", T1, "LNA00001P1", "LNA", "P1", T2, **kwargs)


class TestRecording:
    def test_connection_is_written_as_one_event_with_who_made_it(self, db):
        actor.set_actor("tester")
        assert record() is True
        assert db.rows("*") == [
            (1, "ANT00001P1", "ANTENNA", "P1", T1, "LNA00001P1", "LNA", "P1", T2, "connected", "tester")
        ]

    def test_disconnection_ends_the_connection(self, db):
        record()
        assert record(connections.record_assembly_disconnection) is True
        assert [r[2] for r in db.rows()] == ["connected", "disconnected"]
        assert db.live() == []

    def test_false_when_the_database_refuses_the_write(self, db):
        db.refuse_writes()
        assert record() is False
        assert db.rows() == []

    def test_false_for_a_value_sqlite_cannot_store(self, db):
        assert record(source="ANT\udcff") is False
        assert db.rows() == []

    def test_events_are_recorded_all_or_none(self, db):
        def event(target, status="connected"):
            return {
                "part_number": "ANT00001P1", "part_type": "ANTENNA", "polarization": "1", "connected_to": target,
                "connected_to_type": "LNA", "connected_polarization": "1", "scan_time": T1, "connection_status": status,
            }

        assert connections.record_assembly_events([]) is True
        db.refuse_writes("NEW.connected_to = 'LNA00002P1'")
        assert connections.record_assembly_events([event("LNA00001P1"), event("LNA00002P1")]) is False
        assert connections.record_assembly_events([event("LNA00001P1"), {"part_number": "ANT00002P1"}]) is False
        assert db.rows() == []
        assert connections.record_assembly_events([event("LNA00001P1"), event("LNA00001P1", "disconnected")]) is True
        assert [r[2] for r in db.rows()] == ["connected", "disconnected"]

    def test_current_connections_of_a_part_in_either_direction(self, db):
        db.log(ANT_LNA, LNA_CXS, ("ANT00002P1", "LNA00002P1", T1, "connected"))
        current = connections.get_current_connections("LNA00001P1")
        assert [(c["part_number"], c["connected_to"]) for c in current] == [LNA_CXS[:2], ANT_LNA[:2]]
        assert current[0] == {
            "part_number": "LNA00001P1", "part_type": "LNA", "polarization": "1", "connected_to": "CXS00001P1",
            "connected_to_type": "COAXSHORT", "connected_polarization": "1", "scan_time": T2,
        }

    def test_short_coax_is_linked_to_the_long_coax_of_the_same_number_once(self, db):
        assert connections.link_matching_long_coax("CXS00001P1") == "CXL00001P1"
        assert db.rows("part_number, part_type, connected_to, connected_to_type, connection_status") == [
            ("CXS00001P1", "COAXSHORT", "CXL00001P1", "COAXLONG", "connected")
        ]
        assert connections.link_matching_long_coax("CXS00001P1") is None   # already goes somewhere
        assert len(db.rows()) == 1

    def test_no_link_when_there_is_no_free_matching_long_coax(self, db):
        db.log(("CXS00003P1", "CXL00001P1", T1, "connected"))
        assert connections.link_matching_long_coax("CXS00001P1") is None   # CXL00001P1 is already fed
        assert connections.link_matching_long_coax("CXS00003P1") is None   # there is no CXL00003P1
        assert connections.link_matching_long_coax("LNA00001P1") is None   # not a short coax
        db.log(("CXS00003P1", "CXL00001P1", T2, "disconnected"))
        (db.folder / "parts.db").write_text("this is not a database")
        assert connections.link_matching_long_coax("CXS00001P1") is None   # the parts cannot be looked up
        assert len(db.rows()) == 2


class TestReadingBack:
    def test_live_connections_oldest_first_without_disconnected_pairs(self, db):
        db.log(LNA_CXS, ANT_LNA, ("ANT00002P1", "LNA00002P1", T1, "connected"),
               ("ANT00002P1", "LNA00002P1", T3, "disconnected"))
        assert get_assembly_connections() == [
            ("ANT00001P1", "LNA00001P1", T1, "ANTENNA", "1"),
            ("LNA00001P1", "CXS00001P1", T2, "LNA", "1"),
        ]

    def test_nothing_from_an_empty_log_or_a_file_that_is_not_a_database(self, db, capsys):
        assert get_assembly_connections() == []
        assert build_connection_chains() == {}
        print_assembly_chains()
        assert capsys.readouterr().out == "No assembly connections found.\n"
        (db.folder / "assembled_casm.db").write_text("this is not a database")
        assert get_assembly_connections() == []

    def test_chains_map_each_part_to_what_it_feeds(self, db):
        db.log(ANT_LNA, LNA_CXS, ("ANT00001P1", "LNA00002P1", T3, "connected"))
        assert build_connection_chains() == {
            "ANT00001P1": ["LNA00001P1", "LNA00002P1"], "LNA00001P1": ["CXS00001P1"],
        }

    def test_each_chain_is_printed_from_its_first_part_to_its_last(self, db, capsys):
        db.log(ANT_LNA, LNA_CXS, ("ANT00002P1", "LNA00002P1", T3, "connected"))
        print_assembly_chains()
        lines = capsys.readouterr().out.splitlines()
        assert lines[0] == "Assembly Chains:"
        assert lines[2:-1] == ["ANT00001P1 ---> LNA00001P1 ---> CXS00001P1", "ANT00002P1 ---> LNA00002P1"]

    def test_a_part_feeding_two_parts_gives_a_line_for_each_branch(self, db, capsys):
        db.log(ANT_LNA, LNA_CXS, ("ANT00001P1", "LNA00002P1", T3, "connected"))
        print_assembly_chains()
        assert capsys.readouterr().out.splitlines()[2:-1] == [
            "ANT00001P1 ---> LNA00001P1 ---> CXS00001P1", "ANT00001P1 ---> LNA00002P1",
        ]

    def test_a_part_fed_by_two_parts_is_on_both_lines(self, db, capsys):
        db.log(ANT_LNA, LNA_CXS, ("ANT00002P1", "LNA00001P1", T3, "connected"))
        print_assembly_chains()
        assert capsys.readouterr().out.splitlines()[2:-1] == [
            "ANT00001P1 ---> LNA00001P1 ---> CXS00001P1", "ANT00002P1 ---> LNA00001P1 ---> CXS00001P1",
        ]

    def test_a_loop_of_connections_is_printed_once_round_and_marked(self, db, capsys):
        db.log(ANT_LNA, LNA_CXS, ("CXS00001P1", "ANT00001P1", T3, "connected"),
               ("ANT00002P1", "LNA00002P1", T3, "connected"))
        print_assembly_chains()
        assert capsys.readouterr().out.splitlines()[2:-1] == [
            "ANT00002P1 ---> LNA00002P1",
            "ANT00001P1 ---> LNA00001P1 ---> CXS00001P1 ---> ANT00001P1 (loop)",
        ]

    def test_a_named_folder_is_read_instead_of_the_configured_database(self, db, capsys):
        other = db.folder / "other"
        other.mkdir()
        init_assembled_db(str(other))
        db.log(ANT_LNA)
        db.log(LNA_CXS, folder=other)
        assert [c[:2] for c in get_assembly_connections(str(other))] == [LNA_CXS[:2]]
        assert build_connection_chains(db_dir=str(other)) == {"LNA00001P1": ["CXS00001P1"]}
        print_assembly_chains(db_dir=str(other))
        out = capsys.readouterr().out
        assert "LNA00001P1 ---> CXS00001P1" in out and "ANT00001P1" not in out


class TestValidation:
    def test_part_in_the_parts_table_is_valid_with_its_type_and_polarization(self, db):
        assert interactive.validate_part_in_database("ANT00001P1") == (True, "ANTENNA", "1")
        assert interactive.validate_part_in_database("ANT99999P1") == (False, "", "")

    def test_unreadable_parts_database_makes_every_part_invalid(self, db):
        (db.folder / "parts.db").write_text("this is not a database")
        assert interactive.validate_part_in_database("ANT00001P1") == (False, "", "")

    @pytest.mark.parametrize("name", ["SNAP1A00", "SNAP4K11", "SNAP2E05"])
    def test_snap_input_names_are_valid(self, name):
        assert interactive.validate_snap_part(name) == (True, "SNAP", "N/A")

    @pytest.mark.parametrize("name", ["SNAP0A00", "SNAP5A00", "SNAP1L00", "SNAP1A12", "SNAP_1A00", "snap1a00", "SNAP1A00_ADC0"])
    def test_other_snap_names_are_not(self, name):
        assert interactive.validate_snap_part(name) == (False, "", "")


class TestConnectScanner:
    def test_two_scans_record_a_connection_under_the_command_line_user(self, db, typed, capsys):
        typed("ANT00001P1", "LNA00001P1", "quit")
        interactive.scan_and_assemble_interactive()
        out = capsys.readouterr().out
        assert "Valid part: ANT00001P1 (ANTENNA, 1)" in out
        assert "Connection recorded: ANT00001P1 --> LNA00001P1" in out and out.endswith("Goodbye!\n")
        (row,) = db.rows("part_number, part_type, connected_to, connected_to_type, connection_status, scanned_by")
        assert row[:5] == ("ANT00001P1", "ANTENNA", "LNA00001P1", "LNA", "connected")
        assert row[5].startswith("cli")

    def test_connecting_a_short_coax_also_records_its_long_coax(self, db, typed, capsys):
        typed("LNA00001P1", "CXS00001P1", "quit")
        interactive.scan_and_assemble_interactive()
        assert "Also recorded: CXS00001P1 --> CXL00001P1 (same cable number)" in capsys.readouterr().out
        assert db.live() == [("LNA00001P1", "CXS00001P1"), ("CXS00001P1", "CXL00001P1")]

    @pytest.mark.parametrize(
        "answers, message",
        [
            ([""], "Please enter a part number."),
            (["ANT99999P1"], "Error: Part 'ANT99999P1' not found in parts database."),
            (["SNAP1A00_ADC0"], "Error: Invalid SNAP part format 'SNAP1A00_ADC0'"),
            (["ANT00001P1", ""], "Please enter a connected part number."),
            (["ANT00001P1", "LNA99999P1"], "Error: Part 'LNA99999P1' not found in parts database."),
            (["ANT00001P1", "SNAP1A00_ADC0"], "Error: Invalid SNAP part format 'SNAP1A00_ADC0'"),
            (["ANT00001P1", "CXS00001P1"], "Error: ANTENNA can only connect to LNA, not COAXSHORT"),
            (["ANT00001P1"], "Valid part: ANT00001P1"),   # quit at the second prompt
        ],
    )
    def test_a_refused_scan_records_nothing_and_asks_again(self, db, typed, capsys, answers, message):
        typed(*(answers + ["quit"]))
        interactive.scan_and_assemble_interactive()
        out = capsys.readouterr().out
        assert message in out and out.endswith("Goodbye!\n")
        assert db.rows() == []

    def test_backboard_is_connected_to_the_snap_input_its_jumper_names(self, db, typed, capsys):
        db.log(("CXL00001P1", "BAC00001P1", T1, "connected"))
        typed("BAC00001P1", "n21 1a", "a1", "quit")
        interactive.scan_and_assemble_interactive()
        out = capsys.readouterr().out
        assert "Long coax on this backboard: CXL00001P1" in out
        assert "SNAP chassis 1, slot A, input 1 (ADC 0)" in out
        assert "Connection recorded: BAC00001P1 --> SNAP1A00 (jumper N21,1A -> A1)" in out
        assert db.rows("part_number, part_type, connected_to, connected_to_type, connection_status")[-1] == (
            "BAC00001P1", "BACBOARD", "SNAP1A00", "SNAP", "connected"
        )

    def test_wrong_jumper_names_are_asked_for_again(self, db, typed, capsys):
        typed("BAC00001P1", "junk", "N21,1B", "N21,1A", "B7", "A1", "quit")
        interactive.scan_and_assemble_interactive()
        out = capsys.readouterr().out
        assert "Note: no long coax is recorded on this backboard yet." in out
        assert "'junk' is not a jumper name" in out
        assert "Polarization mismatch: BAC00001P1 is P1, which takes an A jumper, but N21,1B is a B (P2) jumper" in out
        assert "(the long coax for CN021E01 is cable number 1)" in out
        assert "the SNAP end of jumper N21,1A is labelled A1" in out
        assert db.rows() == [("BAC00001P1", "SNAP1A00", "connected")]

    @pytest.mark.parametrize(
        "event, answers, message",
        [
            (("BAC00001P1", "SNAP1A00"), [], "Error: BAC00001P1 is already connected to SNAP1A00"),
            (("CXL00002P1", "BAC00001P1"), ["N21,1A"], "CN021E01 is cable number 1. The long coax and the jumper do not"),
            (("BAC00002P1", "SNAP1A00"), ["N21,1A", "A1"], "Error: SNAP1A00 already has BAC00002P1 connected"),
            (("ANT00001P1", "LNA00001P1"), ["quit"], "Step 1 of 2"),
            (("ANT00001P1", "LNA00001P1"), ["N21,1A", "quit"], "Step 2 of 2"),
        ],
    )
    def test_a_backboard_that_cannot_be_connected_records_nothing(self, db, typed, capsys, event, answers, message):
        db.log(event + (T1, "connected"))
        typed(*(["BAC00001P1"] + answers + ["quit"]))
        interactive.scan_and_assemble_interactive()
        out = capsys.readouterr().out
        assert message in out and out.endswith("Goodbye!\n")
        assert db.rows() == [event + ("connected",)]

    @pytest.mark.parametrize("answers", [["ANT00001P1", "LNA00001P1"], ["BAC00001P1", "N21,1A", "A1"]])
    def test_a_write_the_database_refuses_is_reported(self, db, typed, capsys, answers):
        db.refuse_writes()
        typed(*(answers + ["quit"]))
        interactive.scan_and_assemble_interactive()
        out = capsys.readouterr().out
        assert "Failed to record connection to database" in out and "Connection recorded" not in out

    @pytest.mark.parametrize(
        "answers, message",
        [
            (["ANT00001P1", "LNA00001P1"], "Error recording connection:"),
            (["BAC00001P1", "N21,1A", "A1"], "Failed to record connection to database"),
        ],
    )
    def test_a_database_folder_that_cannot_be_made_is_reported(self, db, typed, capsys, monkeypatch, answers, message):
        (db.folder / "a_file").write_text("in the way")
        monkeypatch.setenv("CASMAN_ASSEMBLED_DB", str(db.folder / "a_file" / "sub" / "assembled_casm.db"))
        typed(*(answers + ["quit"]))
        interactive.scan_and_assemble_interactive()
        out = capsys.readouterr().out
        assert message in out and "Connection recorded" not in out and out.endswith("Goodbye!\n")


class TestDisconnectScanner:
    def test_choosing_the_listed_connection_records_the_disconnection(self, db, typed, capsys):
        db.log(ANT_LNA)
        typed("ANT00001P1", "1", "quit")
        interactive.scan_and_disassemble_interactive()
        out = capsys.readouterr().out
        assert "Found 1 connection(s) for ANT00001P1" in out
        assert "1. ANT00001P1 --> LNA00001P1 (LNA) [Scanned: %s]" % T1 in out
        assert "Disconnection recorded: ANT00001P1 -X-> LNA00001P1" in out
        row = db.rows("part_number, part_type, connected_to, connected_to_type, connection_status, scanned_by")[-1]
        assert row[:5] == ("ANT00001P1", "ANTENNA", "LNA00001P1", "LNA", "disconnected")
        assert row[5].startswith("cli")
        assert db.live() == []

    def test_scanning_the_receiving_part_disconnects_it_too(self, db, typed):
        db.log(ANT_LNA)
        typed("LNA00001P1", "1", "quit")
        interactive.scan_and_disassemble_interactive()
        assert db.rows("part_number, part_type, connected_to, connected_to_type, connection_status")[-1] == (
            "LNA00001P1", "LNA", "ANT00001P1", "ANTENNA", "disconnected"
        )
        assert db.live() == []

    @pytest.mark.parametrize("choice, left", [("1", ANT_LNA[:2]), ("2", LNA_CXS[:2])])
    def test_of_several_connections_only_the_chosen_one_is_removed(self, db, typed, capsys, choice, left):
        db.log(ANT_LNA, LNA_CXS)   # listed newest first
        typed("LNA00001P1", choice, "quit")
        interactive.scan_and_disassemble_interactive()
        assert "Found 2 connection(s) for LNA00001P1" in capsys.readouterr().out
        assert db.live() == [left]

    def test_a_snap_connection_is_listed_with_its_jumper(self, db, typed, capsys):
        db.log(("BAC00001P1", "SNAP1A00", T1, "connected"))
        typed("BAC00001P1", "1", "quit")
        interactive.scan_and_disassemble_interactive()
        assert "1. BAC00001P1 --> jumper N21,1A -> A1 --> SNAP1A00 (SNAP)" in capsys.readouterr().out
        assert db.live() == []

    @pytest.mark.parametrize(
        "answers, message",
        [
            ([""], "Please enter a part number."),
            (["ANT00002P1"], "Error: Part 'ANT00002P1' is not connected to anything."),
            (["ANT00001P1", "0"], "Invalid selection. Please enter a number between 1 and 1."),
            (["ANT00001P1", "5"], "Invalid selection. Please enter a number between 1 and 1."),
            (["ANT00001P1", "abc"], "Invalid input. Please enter a number."),
            (["ANT00001P1"], "Found 1 connection(s) for ANT00001P1"),   # quit instead of choosing
        ],
    )
    def test_a_refused_answer_disconnects_nothing(self, db, typed, capsys, answers, message):
        db.log(ANT_LNA)
        typed(*(answers + ["quit"]))
        interactive.scan_and_disassemble_interactive()
        out = capsys.readouterr().out
        assert message in out and out.endswith("Goodbye!\n")
        assert db.rows() == [ANT_LNA[:2] + ("connected",)]

    def test_a_write_the_database_refuses_is_reported(self, db, typed, capsys):
        db.log(ANT_LNA)
        db.refuse_writes()
        typed("ANT00001P1", "1", "quit")
        interactive.scan_and_disassemble_interactive()
        assert "Failed to record disconnection to database" in capsys.readouterr().out
        assert db.live() == [ANT_LNA[:2]]


SCANNERS = [interactive.scan_and_assemble_interactive, interactive.scan_and_disassemble_interactive]


class TestKeyboardAndMenus:
    @pytest.mark.parametrize("scanner", SCANNERS)
    def test_ctrl_c_leaves_with_goodbye(self, db, typed, capsys, scanner):
        typed(KeyboardInterrupt())
        scanner()
        assert capsys.readouterr().out.endswith("\nGoodbye!\n")

    @pytest.mark.parametrize("scanner", SCANNERS)
    def test_a_failed_read_from_the_keyboard_is_reported_and_asked_again(self, db, typed, capsys, scanner):
        typed(OSError("input/output error"), "quit")
        scanner()
        out = capsys.readouterr().out
        assert "Error: input/output error\nPlease try again.\n" in out and out.endswith("Goodbye!\n")
