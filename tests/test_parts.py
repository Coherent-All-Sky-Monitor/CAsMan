"""Tests for casman.parts: part numbers, the Part class, search, generation and the prompts.

Everything runs against real temporary databases; the only thing faked is the keyboard.
"""

import sqlite3
from datetime import datetime

import pytest

import casman.config
from casman.database.initialization import init_all_databases
from casman.parts import interactive
from casman.parts.db import read_parts
from casman.parts.generation import generate_part_numbers, get_last_part_number
from casman.parts.part import Part, create_part
from casman.parts.types import load_part_types
from casman.parts.validation import (
    get_part_info,
    validate_part_number,
    validate_part_type,
    validate_polarization,
)

# Rows in the form the Part class accepts (polarization "P1"); see the xfail tests below.
SEARCHABLE = [
    ("ANT00001P1", "ANTENNA", "P1", "2026-01-01 10:00:00"),
    ("ANT00002P2", "ANTENNA", "P2", "2026-01-02 10:00:00"),
    ("LNA00001P1", "LNA", "P1", "2026-01-03 10:00:00"),
    ("BAC00001P1", "BACBOARD", "P1", "2026-01-04 10:00:00"),
]


def insert(db_file, rows):
    with sqlite3.connect(str(db_file)) as conn:
        conn.executemany(
            "INSERT INTO parts (part_number, part_type, polarization, date_created, date_modified) "
            "VALUES (?, ?, ?, ?, ?)",
            [(n, t, p, created, created) for n, t, p, created in rows],
        )


@pytest.fixture
def db(tmp_path, monkeypatch):
    """Empty temporary databases; returns a function that adds rows to parts."""
    monkeypatch.setenv("CASMAN_PARTS_DB", str(tmp_path / "parts.db"))
    monkeypatch.setenv("CASMAN_ASSEMBLED_DB", str(tmp_path / "assembled_casm.db"))
    init_all_databases()
    return lambda *rows: insert(tmp_path / "parts.db", rows)


@pytest.fixture
def typed(monkeypatch):
    """typed("1", "2") answers the next input() prompts in order."""

    def script(*answers):
        replies = iter(answers)
        monkeypatch.setattr("builtins.input", lambda prompt="": next(replies))

    return script


def stored(tmp_path, folder=None):
    path = (tmp_path / folder if folder else tmp_path) / "parts.db"
    with sqlite3.connect(str(path)) as conn:
        return conn.execute("SELECT part_number, part_type, polarization FROM parts ORDER BY id").fetchall()


def numbers(parts):
    return [p.part_number for p in parts]


class TestValidation:
    @pytest.mark.parametrize("value", ["ANT00001P1", "LNA00123P2", "BAC00001PV", "CXS00001P1", "SNP00042P12"])
    def test_part_number_accepted(self, value):
        assert validate_part_number(value) is True

    @pytest.mark.parametrize(
        "value",
        ["", "ANT0001P1", "ANT000001P1", "ant00001P1", "XYZ00001P1", "ANT00001", "ANT00001P123",
         "ANT-P1-00001", " ANT00001P1", None, 12345],
    )
    def test_part_number_rejected(self, value):
        assert validate_part_number(value) is False

    @pytest.mark.parametrize(
        "value, ok",
        [("ANTENNA", True), ("LNA", True), ("SNAP", True), ("ANT", False), ("antenna", False), ("", False), (None, False)],
    )
    def test_part_type_is_a_full_name_from_the_config(self, value, ok):
        assert validate_part_type(value) is ok

    @pytest.mark.parametrize(
        "value, ok",
        [("P1", True), ("P2", True), ("PV", True), ("PX9", True), ("1", False), ("p1", False), ("P", False),
         ("", False), (None, False)],
    )
    def test_polarization_is_p_followed_by_something(self, value, ok):
        assert validate_polarization(value) is ok

    def test_part_info_splits_a_part_number(self):
        assert get_part_info("LNA00123P2") == {
            "prefix": "LNA", "part_type": "LNA", "polarization": "P2", "number": "00123", "full_number": "LNA00123P2",
        }
        assert get_part_info("CXL00007PV")["part_type"] == "COAXLONG"
        assert get_part_info("NOPE") is None



class TestPartTypes:
    def test_keys_are_ints_and_values_are_name_abbreviation_pairs(self):
        types = load_part_types()
        assert types[1] == ("ANTENNA", "ANT")
        assert all(isinstance(k, int) and len(v) == 2 for k, v in types.items())

    def test_a_string_from_the_environment_is_parsed(self, monkeypatch):
        monkeypatch.setenv("PART_TYPES", "{'1': ['ANTENNA', 'ANT'], 2: ['LNA', 'LNA']}")
        assert load_part_types() == {1: ("ANTENNA", "ANT"), 2: ("LNA", "LNA")}

    def test_missing_from_the_config_is_an_error(self, monkeypatch):
        monkeypatch.delitem(casman.config._CONFIG, "PART_TYPES")
        with pytest.raises(RuntimeError, match="PART_TYPES not defined"):
            load_part_types()


class TestPart:
    def test_type_polarization_and_number_come_from_the_part_number(self):
        part = Part("ANT00001P1")
        assert (part.part_type, part.polarization, part.prefix, part.number) == ("ANTENNA", "P1", "ANT", "00001")
        assert part.is_valid()
        assert str(part) == "Part(ANT00001P1, ANTENNA, P1)"
        assert repr(part) == (
            "Part(part_number='ANT00001P1', part_type='ANTENNA', polarization='P1', "
            "date_created='%s')" % part.date_created
        )
        assert part.date_created == part.date_modified
        datetime.strptime(part.date_created, "%Y-%m-%d %H:%M:%S")

    def test_matching_explicit_values_and_timestamps_are_kept(self):
        part = create_part(
            "LNA00123P2", part_type="LNA", polarization="P2",
            date_created="2024-01-01 10:00:00", date_modified="2024-01-02 15:30:00",
        )
        assert (part.part_type, part.polarization) == ("LNA", "P2")
        assert (part.date_created, part.date_modified) == ("2024-01-01 10:00:00", "2024-01-02 15:30:00")

    @pytest.mark.parametrize(
        "kwargs, message",
        [
            ({"part_number": "INVALID"}, "Invalid part number format"),
            ({"part_number": "ANT00001P1", "part_type": "WIDGET"}, "Invalid part type"),
            ({"part_number": "ANT00001P1", "part_type": "LNA"}, "doesn't match part number"),
            ({"part_number": "ANT00001P1", "polarization": "1"}, "Invalid polarization"),
            ({"part_number": "ANT00001P1", "polarization": "P2"}, "doesn't match part number"),
        ],
    )
    def test_bad_or_contradictory_values_are_refused(self, kwargs, message):
        with pytest.raises(ValueError, match=message):
            Part(**kwargs)

    def test_parts_are_equal_and_hash_alike_when_the_part_number_is_the_same(self):
        a = Part("ANT00001P1", date_created="2024-01-01 00:00:00")
        b = Part("ANT00001P1", date_created="2025-01-01 00:00:00")
        other = Part("ANT00002P1")
        assert a == b and a != other
        assert a != "ANT00001P1"
        assert {a, b, other} == {a, other}

    def test_dict_round_trip(self):
        part = Part("BAC00007P2", date_created="2024-01-01 10:00:00", date_modified="2024-01-02 10:00:00")
        data = part.to_dict()
        assert data == {
            "part_number": "BAC00007P2", "part_type": "BACBOARD", "polarization": "P2", "prefix": "BAC",
            "number": "00007", "date_created": "2024-01-01 10:00:00", "date_modified": "2024-01-02 10:00:00",
        }
        assert Part.from_dict(data).to_dict() == data
        assert Part.from_dict({"part_number": "ANT00001P1"}).part_type == "ANTENNA"

    def test_update_modified_time_sets_now_and_leaves_created_alone(self):
        part = Part("ANT00001P1", date_created="2000-01-01 00:00:00", date_modified="2000-01-01 00:00:00")
        before = datetime.now().replace(microsecond=0)
        part.update_modified_time()
        assert before <= datetime.strptime(part.date_modified, "%Y-%m-%d %H:%M:%S") <= datetime.now()
        assert part.date_created == "2000-01-01 00:00:00"


class TestReadParts:
    def test_rows_newest_first_filtered_by_type_and_polarization(self, db):
        db(
            ("ANT00001P1", "ANTENNA", "1", "2026-01-01 10:00:00"),
            ("ANT00001P2", "ANTENNA", "2", "2026-01-02 10:00:00"),
            ("LNA00001P1", "LNA", "1", "2026-01-03 10:00:00"),
        )
        assert read_parts()[0] == (3, "LNA00001P1", "LNA", "1", "2026-01-03 10:00:00", "2026-01-03 10:00:00")
        assert [row[1] for row in read_parts()] == ["LNA00001P1", "ANT00001P2", "ANT00001P1"]
        assert [row[1] for row in read_parts(part_type="ANTENNA")] == ["ANT00001P2", "ANT00001P1"]
        assert [row[1] for row in read_parts(polarization="1")] == ["LNA00001P1", "ANT00001P1"]
        assert [row[1] for row in read_parts("ANTENNA", "2")] == ["ANT00001P2"]


class TestGeneration:
    def test_first_parts_start_at_one_and_get_a_row_each_and_nothing_else_is_written(self, db, tmp_path):
        before = sorted(p.name for p in tmp_path.iterdir())
        assert generate_part_numbers("ANTENNA", 2, "1") == ["ANT00001P1", "ANT00002P1"]
        assert stored(tmp_path) == [("ANT00001P1", "ANTENNA", "1"), ("ANT00002P1", "ANTENNA", "1")]
        assert sorted(p.name for p in tmp_path.iterdir()) == before      # no label images

    def test_numbering_continues_per_type_and_polarization(self, db):
        db(("ANT00011P1", "ANTENNA", "1", "t"), ("ANT00003P2", "ANTENNA", "2", "t"), ("LNA00050P1", "LNA", "1", "t"))
        assert generate_part_numbers("ANTENNA", 2, "1") == ["ANT00012P1", "ANT00013P1"]
        assert generate_part_numbers("ANTENNA", 1, "2") == ["ANT00004P2"]
        assert generate_part_numbers("BACBOARD", 1, "1") == ["BAC00001P1"]

    @pytest.mark.parametrize("unreadable", ["ANTxxxxxP1", "legacy-7"])
    def test_numbering_restarts_at_one_when_the_last_number_cannot_be_read(self, db, unreadable):
        db((unreadable, "ANTENNA", "1", "t"))
        assert generate_part_numbers("ANTENNA", 1, "1") == ["ANT00001P1"]

    def test_unknown_part_type_is_refused(self, db, tmp_path):
        with pytest.raises(ValueError, match="Unknown part type: WIDGET"):
            generate_part_numbers("WIDGET", 1, "1")
        assert stored(tmp_path) == []

    def test_db_dir_creates_and_fills_a_database_in_that_folder(self, db, tmp_path):
        other = str(tmp_path / "elsewhere")
        assert generate_part_numbers("LNA", 1, "2", db_dir=other) == ["LNA00001P2"]
        assert stored(tmp_path, "elsewhere") == [("LNA00001P2", "LNA", "2")]
        assert stored(tmp_path) == []

    def test_last_part_number_is_the_latest_row_of_that_type(self, db):
        assert get_last_part_number("ANTENNA") is None
        db(("ANT00001P1", "ANTENNA", "1", "t"), ("LNA00009P1", "LNA", "1", "t"), ("ANT00002P2", "ANTENNA", "2", "t"))
        assert get_last_part_number("ANTENNA") == "ANT00002P2"
        assert get_last_part_number("LNA") == "LNA00009P1"
        assert get_last_part_number("BACBOARD") is None


class TestDisplayPrompt:
    ROWS = [
        ("ANT00001P1", "ANTENNA", "1", "2026-01-01 10:00:00"),
        ("ANT00001P2", "ANTENNA", "2", "2026-01-02 10:00:00"),
        ("LNA00001P1", "LNA", "1", "2026-01-03 10:00:00"),
    ]

    @pytest.mark.parametrize(
        "answers, shown",
        [
            (("0", ""), ["ANT00001P1", "ANT00001P2", "LNA00001P1"]),   # all types
            (("1", ""), ["ANT00001P1", "ANT00001P2"]),                 # by number
            (("lna", ""), ["LNA00001P1"]),                             # by alias, any case
            (("ANT", "2"), ["ANT00001P2"]),                            # one polarization
        ],
    )
    def test_table_lists_the_parts_asked_for(self, db, typed, capsys, answers, shown):
        db(*self.ROWS)
        typed(*answers)
        interactive.display_parts_interactive()
        out = capsys.readouterr().out
        assert "1: ANTENNA (alias: ANT)" in out and "SNAP" not in out      # the menu leaves out the last type
        assert "Found %d part(s):" % len(shown) in out
        assert "│ Part Number │" in out
        assert [n for n in ("ANT00001P1", "ANT00001P2", "LNA00001P1") if n in out] == shown

    @pytest.mark.parametrize(
        "answers, message",
        [
            (("0", ""), "No parts found in the database."),
            (("5", ""), "No parts found matching part type 'BACBOARD'."),
            (("LNA", "2"), "No parts found matching part type 'LNA' and polarization '2'."),
            (("6",), "Invalid selection. Please enter a valid number or alias."),      # SNAP is not offered
            (("widget",), "Invalid input. Please enter a valid number or alias."),
        ],
    )
    def test_nothing_to_show_or_a_bad_choice_says_so(self, db, typed, capsys, answers, message):
        if answers != ("0", ""):
            db(*self.ROWS)
        typed(*answers)
        interactive.display_parts_interactive()
        out = capsys.readouterr().out
        assert message in out and "Found" not in out


class TestAddPrompt:
    @pytest.mark.parametrize("choice", ["2", "lna"])
    def test_one_type_by_number_or_alias(self, db, typed, capsys, tmp_path, choice):
        typed(choice, "2", "1")
        interactive.add_parts_interactive()
        assert stored(tmp_path) == [("LNA00001P1", "LNA", "1"), ("LNA00002P1", "LNA", "1")]
        out = capsys.readouterr().out
        assert "Successfully created 2 new LNA part numbers:" in out
        assert "  LNA00001P1" in out and "  LNA00002P1" in out
        assert "Total:" not in out

    def test_zero_adds_every_type_but_the_last(self, db, typed, capsys, tmp_path):
        typed("0", "1", "2")
        interactive.add_parts_interactive()
        assert [n for n, _, _ in stored(tmp_path)] == ["ANT00001P2", "LNA00001P2", "CXS00001P2", "CXL00001P2", "BAC00001P2"]
        assert "Total: 5 parts created across 5 part types!" in capsys.readouterr().out

    @pytest.mark.parametrize(
        "answers, message",
        [
            (("6",), "Invalid selection. Please enter a valid number or alias."),
            (("widget",), "Invalid input. Please enter a valid number or alias."),
            (("1", "0"), "Number of parts must be greater than 0."),
            (("1", "-5"), "Number of parts must be greater than 0."),
            (("1", "many"), "Invalid input. Please enter a valid number."),
            (("1", "2", "3"), "Invalid polarization. Please enter 1 or 2."),
        ],
    )
    def test_a_bad_answer_stops_before_anything_is_created(self, db, typed, capsys, tmp_path, answers, message):
        typed(*answers)
        interactive.add_parts_interactive()
        assert message in capsys.readouterr().out
        assert stored(tmp_path) == []
        assert not list(tmp_path.rglob("*.png"))

    def test_a_database_error_is_reported_not_raised(self, db, typed, capsys, tmp_path):
        db(("ANT00001P1", "ANTENNA", "P1", "t"))        # same number, filed under another polarization
        typed("1", "1", "1")
        interactive.add_parts_interactive()
        assert "Error creating parts: UNIQUE constraint failed" in capsys.readouterr().out
        assert stored(tmp_path) == [("ANT00001P1", "ANTENNA", "P1")]


class TestMainMenu:
    def test_one_shows_parts_and_two_adds_them(self, db, typed, capsys, tmp_path):
        typed("2", "ANT", "1", "1")
        interactive.main()
        assert stored(tmp_path) == [("ANT00001P1", "ANTENNA", "1")]
        typed("1", "0", "")
        interactive.main()
        out = capsys.readouterr().out
        assert "CAsMan Parts Management" in out and "Found 1 part(s):" in out

    @pytest.mark.parametrize("answer, message", [("3", "Invalid choice."), ("x", "Invalid input. Please enter a valid number.")])
    def test_any_other_choice_is_refused(self, typed, capsys, answer, message):
        typed(answer)
        interactive.main()
        assert message in capsys.readouterr().out
