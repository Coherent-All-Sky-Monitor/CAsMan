"""Tests for the ``casman`` command line (casman.cli).

Each test runs the real command against fresh databases under ``tmp_path``.
Only things outside the process are replaced: the keyboard (``input``), the
web servers (Flask / Gunicorn ``run``), the child process
started by ``scan connect`` / ``scan disconnect``, and GitHub (``requests``).
"""

import json
import os
import sqlite3
import subprocess
import sys

import pytest

from casman import __version__
from casman.assembly.rules import live_connections
from casman.cli.main import main
from casman.database import actor
from casman.database.initialization import init_all_databases

PARTS = [
    ("ANT00001P1", "ANTENNA", "1"), ("ANT00001P2", "ANTENNA", "2"),
    ("LNA00001P1", "LNA", "1"), ("CXS00001P1", "COAXSHORT", "1"),
    ("CXL00001P1", "COAXLONG", "1"), ("BAC00101P1", "BACBOARD", "1"),
]
CHAIN = [
    ("ANT00001P1", "ANTENNA", "LNA00001P1", "LNA"),
    ("LNA00001P1", "LNA", "CXS00001P1", "COAXSHORT"),
]
CHAIN_PAIRS = sorted((link[0], link[2]) for link in CHAIN)


class Cli:
    """Runs ``casman <args>`` in a temporary folder and gives access to its databases."""

    def __init__(self, tmp_path, monkeypatch, capsys):
        self.tmp, self.monkeypatch, self.capsys = tmp_path, monkeypatch, capsys
        self.parts_db = tmp_path / "database" / "parts.db"
        self.assembled_db = tmp_path / "database" / "assembled_casm.db"

    def __call__(self, *args, inputs=()):
        """Run the command; returns (exit code or None, everything printed)."""
        answers = iter(inputs)
        self.monkeypatch.setattr(sys, "argv", ["casman"] + [str(a) for a in args])
        self.monkeypatch.setattr("builtins.input", lambda prompt="": next(answers))
        code = None
        try:
            main()
        except SystemExit as exit_:
            code = exit_.code
        return code, self.capsys.readouterr().out

    def sql(self, db, query, params=()):
        conn = sqlite3.connect(str(db))
        try:
            rows = conn.execute(query, params).fetchall()
            conn.commit()
            return rows
        finally:
            conn.close()

    def add_parts(self, parts=PARTS):
        for part in parts:
            self.sql(
                self.parts_db,
                "INSERT INTO parts (part_number, part_type, polarization, date_created, date_modified) "
                "VALUES (?, ?, ?, 't', 't')",
                part,
            )

    def connect(self, links=CHAIN):
        for link in links:
            self.sql(
                self.assembled_db,
                "INSERT INTO assembly (part_number, part_type, polarization, scan_time, connected_to, "
                "connected_to_type, connected_polarization, connected_scan_time, connection_status) "
                "VALUES (?, ?, '1', '2026-01-01 10:00:00', ?, ?, '1', '2026-01-01 10:00:00', 'connected')",
                link,
            )

    def part_numbers(self):
        return [r[0] for r in self.sql(self.parts_db, "SELECT part_number FROM parts ORDER BY part_number")]

    def live(self):
        return sorted(
            (c["part_number"], c["connected_to"]) for c in live_connections(db_path=str(self.assembled_db))
        )


@pytest.fixture
def cli(tmp_path, monkeypatch, capsys):
    """The command line, with empty databases in ``tmp_path/database`` and ``tmp_path`` as the working folder."""
    actor.set_actor(None)
    (tmp_path / "database").mkdir()
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("CASMAN_DATABASE_DIR", str(tmp_path / "database"))
    monkeypatch.setenv("CASMAN_PARTS_DB", str(tmp_path / "database" / "parts.db"))
    monkeypatch.setenv("CASMAN_ASSEMBLED_DB", str(tmp_path / "database" / "assembled_casm.db"))
    monkeypatch.setenv("COLUMNS", "200")
    init_all_databases()
    yield Cli(tmp_path, monkeypatch, capsys)
    actor.set_actor(None)


# --------------------------------------------------------------------------- casman (top level)


def test_version_flag_prints_the_package_version(cli):
    assert cli("--version") == (0, f"CAsMan version {__version__}\n")


def test_list_commands_names_every_command(cli):
    code, out = cli("--list-commands")
    assert code == 0
    for command in ("parts", "scan", "database", "visualize", "web", "completion"):
        assert f"\n  {command} " in out


def test_no_command_shows_help_and_fails(cli):
    code, out = cli()
    assert code == 1
    assert "Available Commands:" in out and "casman completion" in out


def test_unknown_command_is_named_and_fails(cli):
    code, out = cli("frobnicate")
    assert code == 1
    assert "Unknown command: frobnicate" in out and "Available Commands:" in out


@pytest.mark.parametrize("args", [["completion"], ["completion", "--help"]])
def test_completion_prints_setup_instructions(cli, args):
    code, out = cli(*args)
    assert code == 0
    assert "register-python-argcomplete casman" in out


@pytest.mark.parametrize(
    "args, expected",
    [
        (["--help"], "CAsMan - CASM Assembly Manager"),
        (["-h"], "CAsMan - CASM Assembly Manager"),
        (["parts"], "CAsMan Parts Database Management"),
        (["parts", "--help"], "--part-type"),
        (["parts", "list", "--help"], "--polarization"),
        (["scan"], "CAsMan Interactive Scanning and Assembly Management"),
        (["scan", "-h"], "disconnection"),
        (["scan", "connect", "--help"], "remove"),
        (["visualize"], "CAsMan Assembly Chain Visualization Tools"),
        (["visualize", "--help"], "chains"),
        (["web", "--help"], "--scanner-only"),
        (["database"], "CAsMan Database Management"),
        (["database", "--help"], "load-snap-boards"),
        (["database", "clear", "--help"], "--assembled"),
        (["database", "print", "--help"], "formatted tables"),
        (["database", "load-coordinates", "--help"], "--csv"),
        (["database", "restore", "--help"], "--latest"),
    ],
)
def test_help_is_shown_without_doing_anything(cli, args, expected):
    cli.add_parts()
    code, out = cli(*args)
    assert code in (None, 0)
    assert expected in out and "usage:" in out
    assert len(cli.part_numbers()) == len(PARTS)


@pytest.mark.parametrize("args", [["scan", "dance"], ["parts", "dance"], ["database", "dance"]])
def test_an_action_that_does_not_exist_is_refused(cli, args):
    assert cli(*args)[0] == 2


# --------------------------------------------------------------------------- casman parts


def test_parts_list_all_prints_every_part_as_a_table(cli):
    cli.add_parts()
    code, out = cli("parts", "list", "--all")
    assert code is None
    assert "| Part Number" in out and out.count("+----+") == 3
    for number, part_type, _ in PARTS:
        assert f"| {number:<11} | {part_type:<9} |" in out


def test_parts_list_all_falls_back_to_a_flat_list_on_a_narrow_terminal(cli, monkeypatch):
    cli.add_parts()
    monkeypatch.setenv("COLUMNS", "30")
    out = cli("parts", "list", "--all")[1]
    assert "Part Number: ANT00001P1\nPart Type: ANTENNA\nPolarization: 1\n" in out
    assert "+--" not in out


def test_parts_list_all_says_so_when_there_are_no_parts(cli):
    assert cli("parts", "list", "--all") == (None, "No parts found in the database.\n")


@pytest.mark.parametrize(
    "filters, shown",
    [
        (["--type", "ANTENNA"], ["ANT00001P1", "ANT00001P2"]),
        (["--polarization", "2"], ["ANT00001P2"]),
        (["--type", "ANTENNA", "--polarization", "1"], ["ANT00001P1"]),
        (["--type", "LNA", "--polarization", "2"], []),
    ],
)
def test_parts_list_filters_by_type_and_polarization(cli, filters, shown):
    cli.add_parts()
    out = cli("parts", "list", *filters)[1]
    listed = [line.split(": ")[1] for line in out.splitlines() if line.startswith("Part Number: ")]
    assert listed == shown
    assert (f"Found {len(shown)} part(s):" if shown else "No parts found matching the criteria.") in out


def test_parts_list_without_filters_asks_which_parts_to_show(cli):
    cli.add_parts()
    out = cli("parts", "list", inputs=["ANT", "2"])[1]
    assert "Found 1 part(s):" in out
    assert "ANT00001P2" in out and "ANT00001P1" not in out


def test_parts_add_with_all_options_creates_numbered_parts(cli):
    cli.add_parts()
    code, out = cli("parts", "add", "--part-type", "ANTENNA", "--count", "2", "--polarization", "1")
    assert code is None
    assert "Successfully added 2 part(s):\n  - ANT00002P1\n  - ANT00003P1\n" in out
    assert cli.part_numbers().count("ANT00003P1") == 1 and len(cli.part_numbers()) == len(PARTS) + 2


def test_parts_add_refuses_an_unknown_part_type(cli):
    out = cli("parts", "add", "--part-type", "WIDGET", "--count", "1", "--polarization", "1")[1]
    assert "Error adding parts: Unknown part type: WIDGET" in out
    assert cli.part_numbers() == []


@pytest.mark.parametrize("options, warned", [([], False), (["--count", "5"], True)])
def test_parts_add_without_all_options_asks_for_them(cli, options, warned):
    out = cli("parts", "add", *options, inputs=["LNA", "2", "2"])[1]
    assert ("you must provide --part-type, --count, AND --polarization" in out) is warned
    assert cli.part_numbers() == ["LNA00001P2", "LNA00002P2"]


# --------------------------------------------------------------------------- casman scan


def test_scan_connection_records_a_scanned_pair_under_the_cli_user(cli):
    cli.add_parts()
    code, out = cli("scan", "connection", inputs=["ANT00001P1", "LNA00001P1", "quit"])
    assert code is None
    assert "Connection recorded: ANT00001P1 --> LNA00001P1" in out
    assert cli.live() == [("ANT00001P1", "LNA00001P1")]
    (who,) = cli.sql(cli.assembled_db, "SELECT scanned_by FROM assembly")[0]
    assert who.startswith("cli:")


def test_scan_connection_refuses_a_pair_that_breaks_the_chain_order(cli):
    cli.add_parts()
    out = cli("scan", "connection", inputs=["ANT00001P1", "CXS00001P1", "nosuchpart", "quit"])[1]
    assert "Error:" in out and "Part 'nosuchpart' not found in parts database." in out
    assert cli.live() == []


def test_scan_disconnection_ends_the_chosen_connection(cli):
    cli.add_parts()
    cli.connect()
    code, out = cli("scan", "disconnection", inputs=["XYZ1", "LNA00001P1", "9", "LNA00001P1", "1", "quit"])
    assert code is None
    assert "Part 'XYZ1' is not connected to anything." in out
    assert "Found 2 connection(s) for LNA00001P1" in out and "Invalid selection." in out
    (still_connected,) = cli.live()
    (gone,) = set(CHAIN_PAIRS) - {still_connected}
    other = gone[0] if gone[1] == "LNA00001P1" else gone[1]
    assert f"Disconnection recorded: LNA00001P1 -X-> {other}" in out


@pytest.mark.parametrize(
    "action, script, failure_text",
    [
        ("connect", "scan_and_assemble.py", "Scanning process exited with code 3"),
        ("disconnect", "scan_and_disassemble.py", "Disconnection process exited with code 3"),
    ],
)
@pytest.mark.parametrize("outcome", [0, 3, KeyboardInterrupt(), OSError("no python")])
def test_scan_connect_and_disconnect_run_their_script_and_pass_on_its_result(
    cli, monkeypatch, action, script, failure_text, outcome
):
    started = []

    def fake_run(command, check=False):
        started.append(command)
        if isinstance(outcome, BaseException):
            raise outcome
        return subprocess.CompletedProcess(command, outcome)

    monkeypatch.setattr(subprocess, "run", fake_run)
    code, out = cli("scan", action)

    ((python, path),) = started
    assert python == sys.executable
    assert os.path.basename(path) == script and os.path.isfile(path)
    if outcome == 0:
        assert code is None and "exited with code" not in out
    elif outcome == 3:
        assert code == 3 and failure_text in out
    elif isinstance(outcome, KeyboardInterrupt):
        assert code == 0 and "interrupted by user" in out
    else:
        assert code == 1 and "no python" in out


def test_scan_remove_disconnects_everything_on_the_part(cli):
    cli.add_parts()
    cli.connect()
    code, out = cli("scan", "remove", inputs=["LNA00001P1", "yes"])
    assert code == 0
    assert "Found 2 active connection(s):" in out and "SUCCESS: All 2 connection(s) removed" in out
    assert cli.live() == []
    assert cli.sql(cli.assembled_db, "SELECT COUNT(*) FROM assembly") == [(4,)]  # history is kept


def test_scan_remove_of_a_backboard_also_ends_the_link_from_its_long_coax(cli):
    cli.add_parts()
    cli.connect([("CXL00001P1", "COAXLONG", "BAC00101P1", "BACBOARD"), ("BAC00101P1", "BACBOARD", "SNAP1A00", "SNAP")])
    code, out = cli("scan", "remove", inputs=["BAC00101P1", "yes"])
    assert code == 0 and "SUCCESS: All 2 connection(s) removed" in out
    assert cli.live() == []


def test_scan_remove_changes_nothing_when_not_confirmed(cli):
    cli.connect()
    code, out = cli("scan", "remove", inputs=["LNA00001P1", "no"])
    assert code == 0 and "Removal cancelled" in out
    assert cli.live() == CHAIN_PAIRS


@pytest.mark.parametrize(
    "part, part_type",
    [
        ("SNAP1A00", "SNAP"), ("ANT00009P1", "ANTENNA"), ("LNA00009P1", "LNA"), ("CXS00009P1", "COAXSHORT"),
        ("CXL00009P1", "COAXLONG"), ("BAC00009P1", "BACBOARD"), ("XYZ1", "UNKNOWN"),
    ],
)
def test_scan_remove_of_an_unconnected_part_reports_nothing_to_remove(cli, part, part_type):
    cli.connect()
    code, out = cli("scan", "remove", inputs=[part])
    assert code == 0
    assert f"Searching for: {part_type} {part}" in out and f"No active connections found for {part}" in out
    assert cli.live() == CHAIN_PAIRS


def test_scan_remove_needs_a_part_number(cli):
    code, out = cli("scan", "remove", inputs=["  "])
    assert code == 1 and "Part number cannot be empty" in out


# --------------------------------------------------------------------------- casman visualize


def test_visualize_chains_draws_the_connected_chain(cli):
    cli.add_parts()
    cli.connect()
    code, out = cli("visualize", "chains")
    assert code is None
    assert "CASM Assembly Connections:" in out
    (chain_line,) = [line for line in out.splitlines() if "ANT00001P1" in line]
    assert chain_line.index("ANT00001P1") < chain_line.index("LNA00001P1") < chain_line.index("CXS00001P1")


def test_visualize_chains_says_so_when_nothing_is_connected(cli):
    assert cli("visualize", "chains") == (None, "No assembly connections found.\n")


# --------------------------------------------------------------------------- casman web


@pytest.fixture
def servers(monkeypatch):
    """Stand-ins for starting Flask and Gunicorn; records what would have been served."""
    import flask
    import gunicorn.app.base

    started = []

    def flask_run(app, host=None, port=None, **_):
        started.append({"server": "flask", "host": host, "port": port, "pages": sorted(app.blueprints)})

    def gunicorn_run(server):
        host, port = server.options["bind"].rsplit(":", 1)
        started.append({
            "server": "gunicorn", "host": host, "port": int(port), "workers": server.options["workers"],
            "pages": sorted(server.application.blueprints),
        })

    monkeypatch.setattr(flask.Flask, "run", flask_run)
    monkeypatch.setattr(gunicorn.app.base.BaseApplication, "run", gunicorn_run)
    return started


def test_web_starts_the_development_server_on_the_given_address(cli, servers):
    code, _ = cli("web", "--host", "127.0.0.1", "--port", "8080", "--no-scanner")
    assert code is None
    assert servers == [{"server": "flask", "host": "127.0.0.1", "port": 8080, "pages": ["visualize"]}]


def test_web_prod_mode_starts_gunicorn_with_the_given_workers(cli, servers):
    code, _ = cli("web", "--mode", "prod", "--host", "127.0.0.1", "--port", "9000", "--workers", "8")
    assert code is None
    (server,) = servers
    assert (server["server"], server["host"], server["port"], server["workers"]) == ("gunicorn", "127.0.0.1", 9000, 8)


@pytest.mark.parametrize(
    "flags, pages",
    [
        (["--scanner-only"], ["scanner"]),
        (["--visualize-only"], ["visualize"]),
        (["--no-visualization"], ["scanner"]),
        (["--no-scanner"], ["visualize"]),
    ],
)
@pytest.mark.parametrize("mode", ["dev", "prod"])
def test_web_serves_only_the_interfaces_asked_for(cli, servers, mode, flags, pages):
    cli("web", "--mode", mode, "--port", "8080", *flags)
    assert [s["pages"] for s in servers] == [pages]


def test_web_refuses_to_start_with_both_interfaces_disabled(cli, servers):
    code, out = cli("web", "--no-scanner", "--no-visualization")
    assert code == 1 and "At least one interface must be enabled" in out
    assert servers == []


def test_web_stopped_with_ctrl_c_exits_quietly_and_a_server_error_fails(cli, monkeypatch):
    import flask

    def stopped(app, **_):
        raise KeyboardInterrupt()

    monkeypatch.setattr(flask.Flask, "run", stopped)
    assert cli("web", "--port", "8080")[0] is None

    def port_taken(app, **_):
        raise OSError("Address already in use")

    monkeypatch.setattr(flask.Flask, "run", port_taken)
    code, out = cli("web", "--port", "8080")
    assert code == 1 and "Error: Address already in use" in out


# --------------------------------------------------------------------------- casman database


@pytest.mark.parametrize(
    "flags, parts_left, links_left",
    [([], 0, 0), (["--parts"], 0, 2), (["--assembled"], len(PARTS), 0), (["--parts", "--assembled"], 0, 0)],
)
def test_database_clear_empties_the_chosen_databases_after_two_confirmations(cli, flags, parts_left, links_left):
    cli.add_parts()
    cli.connect()
    code, out = cli("database", "clear", *flags, inputs=["yes", " YES "] * 2)
    assert code is None
    assert ("All records deleted from parts database." in out) is (parts_left == 0)
    assert ("All records deleted from assembled_casm database." in out) is (links_left == 0)
    assert len(cli.part_numbers()) == parts_left
    assert len(cli.live()) == links_left


@pytest.mark.parametrize("answers", [["no", "no"], ["yes", "no", "yes", "no"], ["", ""], ["y", "y"]])
def test_database_clear_deletes_nothing_unless_yes_is_typed_twice(cli, answers):
    cli.add_parts()
    cli.connect()
    code, out = cli("database", "clear", inputs=answers)
    assert code is None and out.count("Aborted.") == 2
    assert len(cli.part_numbers()) == len(PARTS) and cli.live() == CHAIN_PAIRS


def test_database_clear_parts_when_there_is_no_parts_database(cli):
    cli.parts_db.unlink()
    code, out = cli("database", "clear", "--parts")
    assert code is None and "Nothing to clear." in out
    assert not cli.parts_db.exists()


def test_database_print_shows_the_scans(cli):
    cli.add_parts()
    cli.connect()
    code, out = cli("database", "print")
    assert code is None
    for a, b in cli.live():
        assert a in out and b in out


def test_database_print_of_an_empty_database_says_there_are_no_entries(cli):
    code, out = cli("database", "print")
    assert code is None
    assert out.startswith("Assembly Database Contents:\n" + "=" * 50) and "(No entries in this table)" in out


COORDINATES_CSV = (
    "grid_code,latitude,longitude,height,coordinate_system,notes\n"
    "CN001E01,37.2339,-118.2821,1222.5,WGS84,surveyed\n"
    "cn001e02,37.2340,-118.2822,1222.6,WGS84,\n"
    "CN001E03,,,,WGS84,not surveyed yet\n"
)


def test_database_load_coordinates_stores_the_surveyed_positions(cli, tmp_path):
    csv = tmp_path / "survey.csv"
    csv.write_text(COORDINATES_CSV)
    code, out = cli("database", "load-coordinates", "--csv", csv)
    assert code is None
    assert "Loaded:  2 position(s)" in out and "Skipped: 1 position(s)" in out
    assert "Coordinate data loaded successfully" in out
    rows = cli.sql(cli.parts_db, "SELECT grid_code, latitude, longitude, height FROM grid_positions ORDER BY grid_code")
    assert rows == [("CN001E01", 37.2339, -118.2821, 1222.5), ("CN001E02", 37.2340, -118.2822, 1222.6)]


def test_database_load_coordinates_reports_a_missing_file(cli, tmp_path):
    code, out = cli("database", "load-coordinates", "--csv", tmp_path / "missing.csv")
    assert "CSV file not found" in out and "No positions were loaded" in out
    assert cli.sql(cli.parts_db, "SELECT COUNT(*) FROM grid_positions") == [(0,)]


SNAP_BOARDS_CSV = (
    "chassis,slot,sn,mac,ip,feng_id,swp,notes\n"
    "1,A,SN001,00:11:22:33:44:55,10.0.0.1,0,swp1,\n"
    "1,B,SN002,00:11:22:33:44:56,10.0.0.2,1,2,spare\n"
    "1,C,SN003,,10.0.0.3,2,,no mac\n"
)


def test_database_load_snap_boards_stores_the_boards_and_is_repeatable(cli, tmp_path):
    csv = tmp_path / "boards.csv"
    csv.write_text(SNAP_BOARDS_CSV)
    code, out = cli("database", "load-snap-boards", "--csv", csv)
    assert code is None
    assert "Loaded:  2 new board(s)" in out and "Errors:  1 board(s) failed" in out
    assert "SNAP board data loaded successfully" in out
    boards = cli.sql(cli.parts_db, "SELECT chassis, slot, serial_number, ip_address, feng_id, swp FROM snap_boards ORDER BY slot")
    assert boards == [(1, "A", "SN001", "10.0.0.1", 0, 1), (1, "B", "SN002", "10.0.0.2", 1, 2)]

    out = cli("database", "load-snap-boards", "--csv", csv)[1]
    assert "Loaded:  0 new board(s)" in out and "Skipped: 2 board(s)" in out
    assert "No boards were loaded or updated" in out
    assert cli.sql(cli.parts_db, "SELECT COUNT(*) FROM snap_boards") == [(2,)]


def test_database_load_snap_boards_fails_on_a_missing_file(cli, tmp_path):
    code, out = cli("database", "load-snap-boards", "--csv", tmp_path / "missing.csv")
    assert code == 1 and "CSV file not found" in out


@pytest.mark.parametrize(
    "flags, parts_restored, assembled_restored",
    [([], True, True), (["--parts"], True, False), (["--assembled"], False, True)],
)
def test_database_restore_puts_back_the_newest_backup_and_keeps_the_current_file(
    cli, flags, parts_restored, assembled_restored
):
    for db in (cli.parts_db, cli.assembled_db):
        for stamp in ("20260101-000000", "20260301-120000", "20260201-000000", "not-a-date"):
            db.with_name(f"{db.name}.{stamp}.bak").write_text(f"backup {stamp}")
        db.write_text("current")

    code, out = cli("database", "restore", "--latest", *flags)

    assert code is None and "Restore operation completed" in out
    for db, restored in ((cli.parts_db, parts_restored), (cli.assembled_db, assembled_restored)):
        assert db.read_text() == ("backup 20260301-120000" if restored else "current")
        saved = [p.read_text() for p in db.parent.glob(f"{db.name}.pre-restore-*.bak")]
        assert saved == (["current"] if restored else [])
        assert (f"Restored {db.name} from {db.name}.20260301-120000.bak" in out) is restored


def test_database_restore_without_backups_leaves_the_databases_alone(cli):
    cli.add_parts()
    cli.connect()
    cli("database", "restore")
    assert len(cli.part_numbers()) == len(PARTS) and cli.live() == CHAIN_PAIRS


# --------------------------------------------------------------------------- casman database push / pull / status


class GitHub:
    """A stand-in for the GitHub API reached through ``requests``."""

    def __init__(self, releases):
        self.releases = releases
        self.calls = []

    def request(self, method, url, **kwargs):
        import requests

        self.calls.append((method, url))
        response = requests.Response()
        response.status_code = 200
        response._content = json.dumps(self.releases).encode()
        return response


RELEASE = {
    "tag_name": "database-snapshot-20260301-120000",
    "html_url": "https://example.invalid/release",
    "body": "",
    "assets": [
        {"name": "parts.db", "size": 1048576, "browser_download_url": "https://example.invalid/parts.db"},
        {"name": "assembled_casm.db", "size": 2097152, "browser_download_url": "https://example.invalid/a.db"},
    ],
}


@pytest.fixture
def github(monkeypatch):
    """Route every ``requests`` call to a fake GitHub; no token unless a test sets one."""
    import requests

    fake = GitHub([RELEASE])
    for method in ("get", "post", "delete"):
        monkeypatch.setattr(requests, method, lambda url, _m=method, **kw: fake.request(_m, url, **kw))
    monkeypatch.setenv("database.sync.github_token", "")  # overrides any token in a local config.yaml
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    return fake


def test_database_status_shows_the_latest_release_and_the_local_files(cli, github):
    code, out = cli("database", "status")
    assert code is None
    assert "GitHub Token: [ERROR] Not set" in out
    assert "Name:      database-snapshot-20260301-120000" in out
    assert "Size:      3.00 MB" in out and "Assets:    parts.db, assembled_casm.db" in out
    assert f"({cli.parts_db})" in out and f"({cli.assembled_db})" in out
    assert "Last sync check: Never" in out


def test_database_status_without_releases_or_local_files(cli, github):
    github.releases = []
    cli.parts_db.unlink()
    out = cli("database", "status")[1]
    assert "No releases found on GitHub" in out
    assert "parts.db" in out and "Not found" in out


def test_database_pull_does_nothing_when_local_databases_are_as_new_as_the_release(cli, github):
    cli.add_parts()
    (cli.parts_db.parent / ".sync_metadata.json").write_text('{"timestamp": "2026-03-01T12:00:00+00:00"}')
    code, out = cli("database", "pull")
    assert code is None
    assert "Latest release: database-snapshot-20260301-120000" in out
    assert "Local databases are already up-to-date" in out
    assert len(cli.part_numbers()) == len(PARTS)
    assert [method for method, _ in github.calls] == ["get"]


def test_database_pull_fails_when_github_has_no_snapshot(cli, github):
    github.releases = []
    code, out = cli("database", "pull")
    assert code == 1 and "No database snapshots found on GitHub Releases" in out


def test_database_push_needs_a_token_and_uploads_nothing_without_one(cli, github):
    code, out = cli("database", "push")
    assert code == 1 and "GitHub token required for uploads" in out
    assert github.calls == []
