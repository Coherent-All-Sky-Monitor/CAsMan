"""Comprehensive tests for CAsMan assembly functionality."""

import sqlite3
from unittest.mock import MagicMock, patch

from casman.assembly import main
from casman.assembly.chains import build_connection_chains, print_assembly_chains
from casman.assembly.connections import (
    record_assembly_connection,
    record_assembly_disconnection,
)
from casman.assembly.data import get_assembly_connections
from casman.assembly.interactive import (
    scan_and_assemble_interactive,
    scan_and_disassemble_interactive,
    validate_part_in_database,
    validate_snap_part,
)


def _event_log(db_dir, events):
    """A real assembly database in ``db_dir`` holding the given events.

    Each event is (part_number, connected_to, scan_time, status).
    """
    from casman.database.initialization import init_assembled_db

    init_assembled_db(str(db_dir))
    types = {"ANT": "ANTENNA", "LNA": "LNA", "CXS": "COAXSHORT", "CXL": "COAXLONG", "BAC": "BACBOARD", "SNA": "SNAP"}
    with sqlite3.connect(f"{db_dir}/assembled_casm.db") as conn:
        conn.executemany(
            "INSERT INTO assembly (part_number, part_type, polarization, scan_time, connected_to, "
            "connected_to_type, connected_polarization, connected_scan_time, connection_status) "
            "VALUES (?, ?, '1', ?, ?, ?, '1', ?, ?)",
            [(s, types.get(s[:3], "X"), t, d, types.get(d[:3], "X"), t, status) for s, d, t, status in events],
        )


def _disconnect_session(tmp_path, monkeypatch, events, answers):
    """Run the command-line disconnect on a real database; return (printed text, rows)."""
    _event_log(tmp_path, events)
    monkeypatch.setenv("CASMAN_ASSEMBLED_DB", f"{tmp_path}/assembled_casm.db")
    replies = iter(answers)
    printed = []
    monkeypatch.setattr("builtins.input", lambda prompt="": next(replies))
    monkeypatch.setattr("builtins.print", lambda *a, **k: printed.append(" ".join(map(str, a))))
    scan_and_disassemble_interactive()
    with sqlite3.connect(f"{tmp_path}/assembled_casm.db") as conn:
        rows = conn.execute(
            "SELECT part_number, connected_to, connection_status FROM assembly ORDER BY id"
        ).fetchall()
    return "\n".join(printed), rows


class TestAssemblyConnections:
    """Test assembly connection recording functions."""

    @patch("casman.assembly.connections.get_database_path")
    @patch("casman.assembly.connections.init_assembled_db")
    @patch("casman.assembly.connections.sqlite3.connect")
    def test_record_assembly_connection_success(
        self, mock_connect, mock_init, mock_get_path
    ):
        """Test successful assembly connection recording."""
        mock_get_path.return_value = "test.db"
        mock_conn = MagicMock()
        mock_cursor = MagicMock()
        mock_conn.cursor.return_value = mock_cursor
        mock_connect.return_value.__enter__.return_value = mock_conn
        mock_connect.return_value.__exit__.return_value = None

        result = record_assembly_connection(
            "ANT-P1-00001",
            "ANTENNA",
            "P1",
            "2024-01-01 10:00:00",
            "LNA-P1-00001",
            "LNA",
            "P1",
            "2024-01-01 10:05:00",
        )

        assert result is True
        mock_init.assert_called_once()
        mock_cursor.execute.assert_called_once()
        mock_conn.commit.assert_called_once()

    @patch("casman.assembly.connections.get_database_path")
    @patch("casman.assembly.connections.init_assembled_db")
    @patch("casman.assembly.connections.sqlite3.connect")
    def test_record_assembly_connection_with_status(
        self, mock_connect, _mock_init, mock_get_path
    ):
        """Test recording connection with custom status."""
        mock_get_path.return_value = "test.db"
        mock_conn = MagicMock()
        mock_cursor = MagicMock()
        mock_conn.cursor.return_value = mock_cursor
        mock_connect.return_value.__enter__.return_value = mock_conn
        mock_connect.return_value.__exit__.return_value = None

        result = record_assembly_connection(
            "ANT00001P1",
            "ANTENNA",
            "P1",
            "2024-01-01 10:00:00",
            "LNA00001P1",
            "LNA",
            "P1",
            "2024-01-01 10:05:00",
            connection_status="disconnected",
        )

        assert result is True
        # Verify the status was passed correctly
        call_args = mock_cursor.execute.call_args[0]
        assert "disconnected" in call_args[1]

    @patch("casman.assembly.connections.get_database_path")
    @patch("casman.assembly.connections.init_assembled_db")
    @patch("casman.assembly.connections.sqlite3.connect")
    def test_record_assembly_connection_database_error(
        self, mock_connect, _mock_init, mock_get_path
    ):
        """Test handling of database errors."""
        mock_get_path.return_value = "test.db"
        mock_connect.side_effect = sqlite3.Error("Database error")

        result = record_assembly_connection(
            "ANT00001P1",
            "ANTENNA",
            "P1",
            "2024-01-01 10:00:00",
            "LNA00001P1",
            "LNA",
            "P1",
            "2024-01-01 10:05:00",
        )

        assert result is False

    @patch("casman.assembly.connections.record_assembly_connection")
    def test_record_assembly_disconnection(self, mock_record):
        """Test assembly disconnection recording."""
        mock_record.return_value = True

        result = record_assembly_disconnection(
            "ANT00001P1",
            "ANTENNA",
            "P1",
            "2024-01-01 10:00:00",
            "LNA00001P1",
            "LNA",
            "P1",
            "2024-01-01 10:10:00",
        )

        assert result is True
        mock_record.assert_called_once()
        # Verify it was called with disconnected status
        call_kwargs = mock_record.call_args[1]
        assert call_kwargs["connection_status"] == "disconnected"

    @patch("casman.assembly.connections.get_database_path")
    @patch("casman.assembly.connections.init_assembled_db")
    @patch("casman.assembly.connections.sqlite3.connect")
    def test_record_assembly_connection_value_error(
        self, mock_connect, _mock_init, mock_get_path
    ):
        """Test handling of value errors."""
        mock_get_path.return_value = "test.db"
        mock_connect.side_effect = ValueError("Invalid value")

        result = record_assembly_connection(
            "ANT00001P1",
            "ANTENNA",
            "P1",
            "2024-01-01 10:00:00",
            "LNA00001P1",
            "LNA",
            "P1",
            "2024-01-01 10:05:00",
        )

        assert result is False


class TestAssemblyData:
    """Test assembly data retrieval functions."""

    def test_get_assembly_connections_success(self, tmp_path):
        """Live connections come back oldest first, as (part, target, time, type, pol)."""
        _event_log(tmp_path, [
            ("ANT00001P1", "LNA00001P1", "2024-01-01 10:00:00", "connected"),
            ("LNA00001P1", "CXS00001P1", "2024-01-01 10:05:00", "connected"),
        ])

        connections = get_assembly_connections(str(tmp_path))

        assert len(connections) == 2
        assert connections[0] == ("ANT00001P1", "LNA00001P1", "2024-01-01 10:00:00", "ANTENNA", "1")
        assert connections[1][0] == "LNA00001P1"

    def test_get_assembly_connections_empty(self, tmp_path):
        """An empty log gives no connections."""
        _event_log(tmp_path, [])

        assert get_assembly_connections(str(tmp_path)) == []

    def test_get_assembly_connections_database_error(self, tmp_path):
        """A file that is not a database gives no connections instead of an error."""
        (tmp_path / "assembled_casm.db").write_text("this is not a database")

        assert get_assembly_connections(str(tmp_path)) == []

    def test_get_assembly_connections_with_custom_dir(self, tmp_path):
        """The named folder is the one read, and disconnected pairs are left out."""
        custom = tmp_path / "custom"
        custom.mkdir()
        _event_log(custom, [
            ("ANT00001P1", "LNA00001P1", "2024-01-01 10:00:00", "connected"),
            ("ANT00002P1", "LNA00002P1", "2024-01-01 10:00:00", "connected"),
            ("ANT00002P1", "LNA00002P1", "2024-01-02 10:00:00", "disconnected"),
        ])

        connections = get_assembly_connections(str(custom))

        assert [c[:2] for c in connections] == [("ANT00001P1", "LNA00001P1")]


class TestAssemblyChains:
    """Test assembly chain building and printing functions."""

    @patch("casman.assembly.chains.get_assembly_connections")
    def test_build_connection_chains_simple(self, mock_get_connections):
        """Test building simple connection chains."""
        mock_get_connections.return_value = [
            ("ANT00001P1", "LNA00001P1", "2024-01-01 10:00:00", "ANTENNA", "P1"),
            ("LNA00001P1", "CXS00001P1", "2024-01-01 10:05:00", "LNA", "P1"),
        ]

        chains = build_connection_chains()

        assert "ANT00001P1" in chains
        assert "LNA00001P1" in chains
        assert "LNA00001P1" in chains["ANT00001P1"]
        assert "CXS00001P1" in chains["LNA00001P1"]

    @patch("casman.assembly.chains.get_assembly_connections")
    def test_build_connection_chains_empty(self, mock_get_connections):
        """Test building chains with no connections."""
        mock_get_connections.return_value = []

        chains = build_connection_chains()

        assert chains == {}

    @patch("casman.assembly.chains.get_assembly_connections")
    def test_build_connection_chains_no_duplicates(self, mock_get_connections):
        """Test that duplicate connections are not added."""
        mock_get_connections.return_value = [
            ("ANT00001P1", "LNA00001P1", "2024-01-01 10:00:00", "ANTENNA", "P1"),
            ("ANT00001P1", "LNA00001P1", "2024-01-01 10:05:00", "ANTENNA", "P1"),
        ]

        chains = build_connection_chains()

        assert len(chains["ANT00001P1"]) == 1

    @patch("casman.assembly.chains.build_connection_chains")
    @patch("builtins.print")
    def test_print_assembly_chains_with_connections(self, mock_print, mock_build):
        """Test printing assembly chains."""
        mock_build.return_value = {
            "ANT00001P1": ["LNA00001P1"],
            "LNA00001P1": ["CXS00001P1"],
        }

        print_assembly_chains()

        # Verify print was called
        assert mock_print.call_count > 0
        # Check that header was printed
        calls = [str(call) for call in mock_print.call_args_list]
        assert any("Assembly Chains:" in str(call) for call in calls)

    @patch("casman.assembly.chains.build_connection_chains")
    @patch("builtins.print")
    def test_print_assembly_chains_empty(self, mock_print, mock_build):
        """Test printing with no chains."""
        mock_build.return_value = {}

        print_assembly_chains()

        # Should print "No assembly connections found."
        calls = [str(call) for call in mock_print.call_args_list]
        assert any("No assembly connections found" in str(call) for call in calls)

    @patch("casman.assembly.chains.build_connection_chains")
    @patch("builtins.print")
    def test_print_assembly_chains_multiple_chains(self, mock_print, mock_build):
        """Test printing multiple independent chains."""
        mock_build.return_value = {
            "ANT00001P1": ["LNA00001P1"],
            "ANT00002P1": ["LNA00002P1"],
        }

        print_assembly_chains()

        assert mock_print.call_count > 0

    @patch("casman.assembly.chains.build_connection_chains")
    @patch("builtins.print")
    def test_print_assembly_chains_circular_reference(self, mock_print, mock_build):
        """Test printing chains with circular references."""
        mock_build.return_value = {
            "ANT00001P1": ["LNA00001P1"],
            "LNA00001P1": ["ANT00001P1"],  # Circular reference
        }

        print_assembly_chains()

        assert mock_print.call_count > 0

    @patch("casman.assembly.chains.build_connection_chains")
    @patch("builtins.print")
    def test_print_assembly_chains_with_custom_db_dir(self, mock_print, mock_build):
        """Test printing chains with custom database directory."""
        mock_build.return_value = {
            "ANT00001P1": ["LNA00001P1"],
        }

        print_assembly_chains(db_dir="/custom/path")

        assert mock_print.call_count > 0
        mock_build.assert_called_once_with("/custom/path")

    @patch("casman.assembly.chains.get_assembly_connections")
    def test_build_connection_chains_with_custom_db_dir(self, mock_get_connections):
        """Test building chains with custom database directory."""
        mock_get_connections.return_value = [
            ("ANT00001P1", "LNA00001P1", "2024-01-01 10:00:00", "ANTENNA", "P1"),
        ]

        chains = build_connection_chains(db_dir="/custom/path")

        assert "ANT00001P1" in chains
        mock_get_connections.assert_called_once_with("/custom/path")


class TestAssemblyInteractive:
    """Test interactive assembly validation functions."""


    @patch("casman.assembly.interactive.validate_snap_part")
    @patch("casman.assembly.interactive.get_config")
    @patch("casman.assembly.interactive.sqlite3.connect")
    def test_validate_part_in_database_regular_part(
        self, mock_connect, mock_config, _mock_snap
    ):
        """Test validating regular part in database."""
        mock_config.return_value = "test.db"
        mock_conn = MagicMock()
        mock_cursor = MagicMock()
        mock_cursor.fetchone.return_value = ("ANTENNA", "P1")
        mock_conn.cursor.return_value = mock_cursor
        mock_connect.return_value = mock_conn

        is_valid, part_type, polarization = validate_part_in_database("ANT00001P1")

        assert is_valid is True
        assert part_type == "ANTENNA"
        assert polarization == "P1"

    @patch("casman.assembly.interactive.validate_snap_part")
    @patch("casman.assembly.interactive.get_config")
    @patch("casman.assembly.interactive.sqlite3.connect")
    def test_validate_part_in_database_snap_part(
        self, _mock_connect, _mock_config, mock_snap
    ):
        """Test validating SNAP part."""
        mock_snap.return_value = (True, "SNAP", "ADC0")

        is_valid, part_type, _ = validate_part_in_database("SNAP1A00_ADC0")

        assert is_valid is True
        assert part_type == "SNAP"
        mock_snap.assert_called_once_with("SNAP1A00_ADC0")

    @patch("casman.assembly.interactive.validate_snap_part")
    @patch("casman.assembly.interactive.get_config")
    @patch("casman.assembly.interactive.sqlite3.connect")
    def test_validate_part_in_database_not_found(
        self, mock_connect, mock_config, mock_snap
    ):
        """Test validating non-existent part."""
        mock_snap.return_value = (False, None, None)
        mock_config.return_value = "test.db"
        mock_conn = MagicMock()
        mock_cursor = MagicMock()
        mock_cursor.fetchone.return_value = None
        mock_conn.cursor.return_value = mock_cursor
        mock_connect.return_value = mock_conn

        is_valid, part_type, _ = validate_part_in_database("INVALID-00001")

        assert is_valid is False
        assert part_type == ""

    def test_validate_snap_part_valid(self):
        """Test validating valid SNAP part."""
        # Valid format: SNAP<chassis 1-4><slot A-K><port 00-11>
        is_valid, part_type, polarization = validate_snap_part("SNAP1A00")

        assert is_valid is True
        assert part_type == "SNAP"
        assert polarization == "N/A"

    def test_validate_snap_part_invalid_format(self):
        """Test SNAP part with invalid format."""
        is_valid, _, _ = validate_snap_part("INVALID")

        assert is_valid is False

    def test_validate_snap_part_not_in_valid_format(self):
        """Test SNAP part not in valid format."""
        # Invalid chassis number (5 > 4)
        is_valid, _, _ = validate_snap_part("SNAP5A00")

        assert is_valid is False

    def test_validate_snap_part_with_adc_suffix(self):
        """Test SNAP part with _ADC suffix."""
        # This should fail pattern match since _ADC is not in the pattern
        is_valid, _, _ = validate_snap_part("SNAP1A00_ADC0")

        assert is_valid is False

    def test_validate_snap_part_edge_cases(self):
        """Test SNAP part edge cases."""
        # Valid edge cases
        assert validate_snap_part("SNAP4K11")[0] is True  # Max values
        assert validate_snap_part("SNAP1A00")[0] is True  # Min values

        # Invalid edge cases
        assert validate_snap_part("SNAP0A00")[0] is False  # Crate 0
        assert validate_snap_part("SNAP1L00")[0] is False  # Slot L
        assert validate_snap_part("SNAP1A12")[0] is False  # Port 12

    @patch("casman.assembly.interactive.get_config")
    @patch("casman.assembly.interactive.sqlite3.connect")
    def test_validate_part_in_database_with_snap_adc_suffix(
        self, mock_connect, mock_config
    ):
        """Test validating SNAP part with _ADC suffix."""
        mock_config.return_value = "test.db"
        mock_conn = MagicMock()
        mock_cursor = MagicMock()
        mock_conn.cursor.return_value = mock_cursor
        mock_connect.return_value = mock_conn

        # SNAP parts with _ADC suffix should use validate_snap_part
        is_valid, _, _ = validate_part_in_database("SNAP1A00_ADC0")

        # This should fail because the suffix doesn't match the pattern
        assert is_valid is False

    @patch("casman.assembly.interactive.get_config")
    @patch("casman.assembly.interactive.sqlite3.connect")
    def test_validate_part_in_database_error_handling(self, mock_connect, mock_config):
        """Test error handling in validate_part_in_database."""
        mock_config.return_value = "test.db"
        mock_connect.side_effect = sqlite3.Error("Connection failed")

        is_valid, part_type, polarization = validate_part_in_database("ANT00001P1")

        assert is_valid is False
        assert part_type == ""
        assert polarization == ""

    def test_validate_snap_part_exception_handling(self):
        """Test exception handling in validate_snap_part."""
        # Valid input shouldn't raise exceptions
        is_valid, _, _ = validate_snap_part("SNAP1A00")
        assert is_valid is True

        # Invalid input should be handled gracefully
        is_valid, _, _ = validate_snap_part("INVALID")
        assert is_valid is False


    def test_validate_snap_part_various_valid_formats(self):
        """Test various valid SNAP part formats."""
        # Test different valid combinations
        valid_parts = [
            "SNAP1A00",  # Min values
            "SNAP4K11",  # Max values
            "SNAP2E05",  # Middle values
            "SNAP3B10",  # Another valid combo
        ]

        for part in valid_parts:
            is_valid, part_type, _ = validate_snap_part(part)
            assert is_valid is True, f"Expected {part} to be valid"
            assert part_type == "SNAP"

    def test_validate_snap_part_various_invalid_formats(self):
        """Test various invalid SNAP part formats."""
        invalid_parts = [
            "SNAP0A00",  # Crate 0 (too low)
            "SNAP5A00",  # Crate 5 (too high)
            "SNAP1Z00",  # Slot Z (too high)
            "SNAP1A12",  # Port 12 (too high)
            "SNAP1A99",  # Port 99 (way too high)
            "SNAP_1A00",  # Underscore
            "snap1a00",  # Lowercase
        ]

        for part in invalid_parts:
            is_valid, _, _ = validate_snap_part(part)
            assert is_valid is False, f"Expected {part} to be invalid"


class TestAssemblyMain:
    """Test legacy main entry point function."""

    @patch("sys.argv", ["casman", "--help"])
    @patch("builtins.print")
    def test_main_help_flag(self, mock_print):
        """Test main function with help flag."""
        main()

        # Verify help text was printed
        calls = [str(call) for call in mock_print.call_args_list]
        assert any("Assembly Scanner" in str(call) for call in calls)

    @patch("sys.argv", ["casman", "-h"])
    @patch("builtins.print")
    def test_main_help_short_flag(self, mock_print):
        """Test main function with short help flag."""
        main()

        calls = [str(call) for call in mock_print.call_args_list]
        assert any("Assembly Scanner" in str(call) for call in calls)

    @patch("sys.argv", ["casman"])
    @patch("casman.assembly.scan_and_assemble_interactive")
    def test_main_launches_scanner(self, mock_scanner):
        """Test main function launches interactive scanner."""
        main()

        mock_scanner.assert_called_once()


class TestInteractiveAssemblyScanning:
    """Test interactive assembly scanning workflows."""


    @patch("casman.assembly.interactive.validate_part_in_database")
    @patch("builtins.input")
    @patch("builtins.print")
    def test_scan_and_assemble_empty_input(
        self, _mock_print, mock_input, _mock_validate
    ):
        """Test handling empty input."""
        mock_input.side_effect = ["", "quit"]

        scan_and_assemble_interactive()

        # Should ask again after empty input
        assert mock_input.call_count == 2

    @patch("casman.assembly.interactive.validate_part_in_database")
    @patch("builtins.input")
    @patch("builtins.print")
    def test_scan_and_assemble_invalid_part(
        self, mock_print, mock_input, mock_validate
    ):
        """Test handling invalid part number."""
        mock_validate.return_value = (False, "", "")
        mock_input.side_effect = ["INVALID-001", "quit"]

        scan_and_assemble_interactive()

        # Should print error message
        assert any("not found" in str(call) for call in mock_print.call_args_list)


class TestInteractiveDisassemblyScanning:
    """Test interactive disassembly scanning workflows."""

    @patch("builtins.input")
    @patch("builtins.print")
    def test_scan_and_disassemble_quit_immediately(self, _mock_print, mock_input):
        """Test quitting disassembly scanner immediately."""
        mock_input.side_effect = ["quit"]

        scan_and_disassemble_interactive()

        assert mock_input.call_count == 1

    @patch("casman.assembly.interactive.validate_part_in_database")
    @patch("builtins.input")
    @patch("builtins.print")
    def test_scan_and_disassemble_empty_input(
        self, _mock_print, mock_input, _mock_validate
    ):
        """Test handling empty input in disassembly."""
        mock_input.side_effect = ["", "quit"]

        scan_and_disassemble_interactive()

        assert mock_input.call_count == 2

    @patch("casman.assembly.interactive.get_config")
    @patch("casman.assembly.interactive.sqlite3.connect")
    @patch("casman.assembly.connections.record_assembly_disconnection")
    @patch("builtins.input")
    @patch("builtins.print")
    def test_scan_and_disassemble_invalid_part(
        self, _mock_print, mock_input, _mock_record, mock_connect, mock_config
    ):
        """Test handling part with no connections in disassembly."""
        mock_config.return_value = "test.db"
        mock_conn = MagicMock()
        mock_cursor = MagicMock()
        mock_cursor.fetchall.return_value = []  # No connections
        mock_conn.cursor.return_value = mock_cursor
        mock_connect.return_value = mock_conn

        mock_input.side_effect = ["INVALID-001", "quit"]

        # Should not crash when part has no connections
        scan_and_disassemble_interactive()

        # Verify database was queried
        mock_connect.assert_called()

    def test_scan_and_disassemble_no_connection(self, tmp_path, monkeypatch):
        """A part with nothing connected is reported and nothing is recorded."""
        out, rows = _disconnect_session(tmp_path, monkeypatch, [], ["ANT00001P1", "quit"])

        assert "is not connected to anything" in out
        assert rows == []

    def test_scan_and_disassemble_successful(self, tmp_path, monkeypatch):
        """Scanning a part and picking its connection records the disconnection."""
        out, rows = _disconnect_session(
            tmp_path, monkeypatch,
            [("ANT00001P1", "LNA00001P1", "2024-01-01 10:00:00", "connected")],
            ["ANT00001P1", "1", "quit"],
        )

        assert "Disconnection recorded: ANT00001P1 -X-> LNA00001P1" in out
        assert rows[-1] == ("ANT00001P1", "LNA00001P1", "disconnected")
        assert get_assembly_connections(str(tmp_path)) == []


class TestDisassemblyWorkflows:
    """Test scan_and_disassemble_interactive workflows."""

    def test_disassemble_multiple_connections_select_first(self, tmp_path, monkeypatch):
        """With two connections listed newest first, choosing 1 removes the newer one."""
        out, rows = _disconnect_session(
            tmp_path, monkeypatch,
            [("ANT00001P1", "LNA00001P1", "2024-01-01 10:00:00", "connected"),
             ("LNA00001P1", "CXS00001P1", "2024-01-01 10:05:00", "connected")],
            ["LNA00001P1", "1", "quit"],
        )

        assert "Found 2 connection(s) for LNA00001P1" in out
        assert rows[-1] == ("LNA00001P1", "CXS00001P1", "disconnected")
        assert [c[:2] for c in get_assembly_connections(str(tmp_path))] == [("ANT00001P1", "LNA00001P1")]

    def test_disassemble_multiple_connections_select_second(self, tmp_path, monkeypatch):
        """Choosing 2 removes the older connection and leaves the newer one."""
        out, rows = _disconnect_session(
            tmp_path, monkeypatch,
            [("ANT00001P1", "LNA00001P1", "2024-01-01 10:00:00", "connected"),
             ("LNA00001P1", "CXS00001P1", "2024-01-01 10:05:00", "connected")],
            ["LNA00001P1", "2", "quit"],
        )

        assert rows[-1][2] == "disconnected" and set(rows[-1][:2]) == {"ANT00001P1", "LNA00001P1"}
        assert [c[:2] for c in get_assembly_connections(str(tmp_path))] == [("LNA00001P1", "CXS00001P1")]

    @patch("casman.assembly.interactive.get_config")
    @patch("casman.assembly.interactive.sqlite3.connect")
    @patch("builtins.input")
    @patch("builtins.print")
    def test_disassemble_invalid_selection_number(
        self, _mock_print, mock_input, mock_connect, mock_config
    ):
        """Test disassembly with invalid selection number."""
        mock_config.return_value = "test.db"

        mock_conn = MagicMock()
        mock_cursor = MagicMock()
        mock_cursor.fetchall.return_value = [
            (
                "ANT-P1-00001",
                "ANTENNA",
                "P1",
                "LNA-P1-00001",
                "LNA",
                "P1",
                "2025-01-01 10:00:00",
            ),
        ]
        mock_conn.cursor.return_value = mock_cursor
        mock_connect.return_value = mock_conn

        # User enters part, invalid selection (0), then quits
        mock_input.side_effect = ["ANT-P1-00001", "0", "quit"]

        scan_and_disassemble_interactive()

        # Should ask for selection again
        assert mock_input.call_count == 3

    @patch("casman.assembly.interactive.get_config")
    @patch("casman.assembly.interactive.sqlite3.connect")
    @patch("builtins.input")
    @patch("builtins.print")
    def test_disassemble_selection_out_of_range(
        self, _mock_print, mock_input, mock_connect, mock_config
    ):
        """Test disassembly with selection out of range."""
        mock_config.return_value = "test.db"

        mock_conn = MagicMock()
        mock_cursor = MagicMock()
        mock_cursor.fetchall.return_value = [
            (
                "ANT-P1-00001",
                "ANTENNA",
                "P1",
                "LNA-P1-00001",
                "LNA",
                "P1",
                "2025-01-01 10:00:00",
            ),
        ]
        mock_conn.cursor.return_value = mock_cursor
        mock_connect.return_value = mock_conn

        # User enters part, selection 5 (out of range), then quits
        mock_input.side_effect = ["ANT-P1-00001", "5", "quit"]

        scan_and_disassemble_interactive()

        # Should handle out of range error
        assert mock_input.call_count == 3

    @patch("casman.assembly.interactive.get_config")
    @patch("casman.assembly.interactive.sqlite3.connect")
    @patch("builtins.input")
    @patch("builtins.print")
    def test_disassemble_non_numeric_selection(
        self, _mock_print, mock_input, mock_connect, mock_config
    ):
        """Test disassembly with non-numeric selection."""
        mock_config.return_value = "test.db"

        mock_conn = MagicMock()
        mock_cursor = MagicMock()
        mock_cursor.fetchall.return_value = [
            (
                "ANT-P1-00001",
                "ANTENNA",
                "P1",
                "LNA-P1-00001",
                "LNA",
                "P1",
                "2025-01-01 10:00:00",
            ),
        ]
        mock_conn.cursor.return_value = mock_cursor
        mock_connect.return_value = mock_conn

        # User enters part, non-numeric selection, then quits
        mock_input.side_effect = ["ANT-P1-00001", "abc", "quit"]

        scan_and_disassemble_interactive()

        # Should handle ValueError
        assert mock_input.call_count == 3

    @patch("casman.assembly.interactive.get_config")
    @patch("casman.assembly.interactive.sqlite3.connect")
    @patch("builtins.input")
    @patch("builtins.print")
    def test_disassemble_quit_during_selection(
        self, _mock_print, mock_input, mock_connect, mock_config
    ):
        """Test quitting during connection selection."""
        mock_config.return_value = "test.db"

        mock_conn = MagicMock()
        mock_cursor = MagicMock()
        mock_cursor.fetchall.return_value = [
            (
                "ANT-P1-00001",
                "ANTENNA",
                "P1",
                "LNA-P1-00001",
                "LNA",
                "P1",
                "2025-01-01 10:00:00",
            ),
        ]
        mock_conn.cursor.return_value = mock_cursor
        mock_connect.return_value = mock_conn

        # User enters part, then quits during selection
        mock_input.side_effect = ["ANT-P1-00001", "quit"]

        scan_and_disassemble_interactive()

        assert mock_input.call_count == 2

    def test_disassemble_record_fails(self, tmp_path, monkeypatch):
        """If the disconnection cannot be recorded, that is said and nothing changes."""
        monkeypatch.setattr("casman.assembly.connections.record_assembly_disconnection", lambda **kwargs: False)
        out, rows = _disconnect_session(
            tmp_path, monkeypatch,
            [("ANT00001P1", "LNA00001P1", "2024-01-01 10:00:00", "connected")],
            ["ANT00001P1", "1", "quit"],
        )

        assert "Failed to record disconnection" in out
        assert rows == [("ANT00001P1", "LNA00001P1", "connected")]

    @patch("casman.assembly.interactive.get_config")
    @patch("casman.assembly.interactive.sqlite3.connect")
    @patch("builtins.input")
    @patch("builtins.print")
    def test_disassemble_database_error(
        self, _mock_print, mock_input, mock_connect, mock_config
    ):
        """Test disassembly with database error."""
        mock_config.return_value = "test.db"
        mock_connect.side_effect = sqlite3.Error("Database error")

        # User enters part, then quits
        mock_input.side_effect = ["ANT-P1-00001", "quit"]

        # Should handle database error gracefully
        scan_and_disassemble_interactive()

        assert mock_input.call_count == 2

    def test_disassemble_connection_as_target(self, tmp_path, monkeypatch):
        """Scanning the part on the receiving end finds and removes the connection too."""
        out, rows = _disconnect_session(
            tmp_path, monkeypatch,
            [("ANT00001P1", "LNA00001P1", "2024-01-01 10:00:00", "connected")],
            ["LNA00001P1", "1", "quit"],
        )

        assert "Found 1 connection(s) for LNA00001P1" in out
        assert rows[-1][2] == "disconnected" and set(rows[-1][:2]) == {"ANT00001P1", "LNA00001P1"}
        assert get_assembly_connections(str(tmp_path)) == []


class TestKeyboardInterruptHandling:
    """Test keyboard interrupt handling in interactive functions."""

    @patch("builtins.input")
    @patch("builtins.print")
    def test_scan_and_assemble_keyboard_interrupt(self, _mock_print, mock_input):
        """Test keyboard interrupt in scan_and_assemble_interactive."""
        mock_input.side_effect = KeyboardInterrupt()

        # Should handle KeyboardInterrupt gracefully
        scan_and_assemble_interactive()

        # Test passes if no exception propagates
        assert mock_input.called

    @patch("builtins.input")
    @patch("builtins.print")
    def test_scan_and_disassemble_keyboard_interrupt(self, _mock_print, mock_input):
        """Test keyboard interrupt in scan_and_disassemble_interactive."""
        mock_input.side_effect = KeyboardInterrupt()

        # Should handle KeyboardInterrupt gracefully
        scan_and_disassemble_interactive()

        # Test passes if no exception propagates
        assert mock_input.called

    @patch("builtins.input")
    @patch("builtins.print")
    def test_interactive_main_keyboard_interrupt(self, _mock_print, mock_input):
        """Test keyboard interrupt in main() function."""
        from casman.assembly.interactive import main

        mock_input.side_effect = KeyboardInterrupt()

        # Should handle KeyboardInterrupt gracefully
        main()

        # Test passes if no exception propagates
        assert mock_input.called


class TestErrorHandlingPaths:
    """Test error handling paths in validation functions."""

    @patch("casman.assembly.interactive.validate_snap_part")
    @patch("casman.assembly.interactive.get_config")
    def test_validate_part_in_database_config_none(self, mock_config, _mock_snap):
        """Test validate_part_in_database when config returns None."""
        _mock_snap.return_value = (False, "", "")
        mock_config.return_value = None

        is_valid, part_type, polarization = validate_part_in_database("ANT-P1-00001")

        assert is_valid is False
        assert part_type == ""
        assert polarization == ""


    @patch("casman.assembly.interactive.get_config")
    @patch("casman.assembly.interactive.sqlite3.connect")
    def test_validate_part_in_database_io_error(self, mock_connect, mock_config):
        """Test validate_part_in_database with IOError."""
        mock_config.return_value = "test.db"
        mock_connect.side_effect = IOError("I/O error")

        is_valid, part_type, polarization = validate_part_in_database("ANT-P1-00001")

        assert is_valid is False
        assert part_type == ""
        assert polarization == ""


    @patch("casman.assembly.interactive.get_config")
    @patch("casman.assembly.interactive.sqlite3.connect")
    @patch("builtins.input")
    @patch("builtins.print")
    def test_disassemble_value_error_in_connection_check(
        self, _mock_print, mock_input, mock_connect, mock_config
    ):
        """Test disassembly when ValueError occurs during connection check."""
        mock_config.return_value = "test.db"
        mock_connect.side_effect = ValueError("Invalid value")

        mock_input.side_effect = ["ANT-P1-00001", "quit"]

        # Should handle ValueError gracefully
        scan_and_disassemble_interactive()

        assert mock_input.call_count == 2

    @patch("casman.assembly.interactive.get_config")
    @patch("casman.assembly.interactive.sqlite3.connect")
    @patch("builtins.input")
    @patch("builtins.print")
    def test_scan_and_assemble_os_error(
        self, _mock_print, mock_input, mock_connect, mock_config
    ):
        """Test scan_and_assemble_interactive with OSError."""
        mock_config.return_value = "test.db"
        mock_connect.side_effect = OSError("File not found")

        mock_input.side_effect = ["ANT-P1-00001", "quit"]

        # Should handle OSError gracefully
        scan_and_assemble_interactive()

        # Test passes if function handles error without crashing
        assert mock_input.called

    @patch("casman.assembly.interactive.get_config")
    @patch("casman.assembly.interactive.sqlite3.connect")
    @patch("builtins.input")
    @patch("builtins.print")
    def test_scan_and_disassemble_os_error(
        self, _mock_print, mock_input, mock_connect, mock_config
    ):
        """Test scan_and_disassemble_interactive with OSError."""
        mock_config.return_value = "test.db"
        mock_connect.side_effect = OSError("File not found")

        mock_input.side_effect = ["ANT-P1-00001", "quit"]

        # Should handle OSError gracefully
        scan_and_disassemble_interactive()

        assert mock_input.called


class TestInteractiveMainFunction:
    """Test the main() function in interactive.py."""

    @patch("builtins.input")
    @patch("builtins.print")
    def test_main_option_2_quit(self, _mock_print, mock_input):
        """Test main function with option 2 (quit)."""
        from casman.assembly.interactive import main as interactive_main

        mock_input.side_effect = ["2"]

        interactive_main()

        assert mock_input.call_count == 1

    @patch("builtins.input")
    @patch("builtins.print")
    def test_main_option_quit_string(self, _mock_print, mock_input):
        """Test main function with 'quit' string."""
        from casman.assembly.interactive import main as interactive_main

        mock_input.side_effect = ["quit"]

        interactive_main()

        assert mock_input.call_count == 1

    @patch("casman.assembly.interactive.scan_and_assemble_interactive")
    @patch("builtins.input")
    @patch("builtins.print")
    def test_main_option_1_scan(self, _mock_print, mock_input, mock_scan):
        """Test main function with option 1 (scan)."""
        from casman.assembly.interactive import main as interactive_main

        # User selects option 1, then quits
        mock_input.side_effect = ["1", "2"]

        interactive_main()

        mock_scan.assert_called_once()

    @patch("builtins.input")
    @patch("builtins.print")
    def test_main_invalid_option(self, mock_print, mock_input):
        """Test main function with invalid option."""
        from casman.assembly.interactive import main as interactive_main

        # User enters invalid option, then quits
        mock_input.side_effect = ["99", "2"]

        interactive_main()

        # Should print error message for invalid option
        assert any("Invalid option" in str(call) for call in mock_print.call_args_list)

    @patch("builtins.input")
    @patch("builtins.print")
    def test_main_exception_handling(self, mock_print, mock_input):
        """Test main function exception handling."""
        from casman.assembly.interactive import main as interactive_main

        # Simulate exception by raising during input call
        def raise_then_quit(*_args):
            if mock_input.call_count == 1:
                raise RuntimeError("Test error")
            return "2"

        mock_input.side_effect = raise_then_quit

        interactive_main()

        # Should print error message
        assert any("Error" in str(call) for call in mock_print.call_args_list)
