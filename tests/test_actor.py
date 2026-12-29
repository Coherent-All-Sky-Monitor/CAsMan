"""Tests that every scan and note records who made it."""

import base64
import json
import sqlite3

import pytest

from casman.database import actor
from casman.database.initialization import init_all_databases


@pytest.fixture(autouse=True)
def nobody():
    actor.set_actor(None)
    yield
    actor.set_actor(None)


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("CASMAN_PARTS_DB", str(tmp_path / "parts.db"))
    monkeypatch.setenv("CASMAN_ASSEMBLED_DB", str(tmp_path / "assembled_casm.db"))
    init_all_databases()
    with sqlite3.connect(tmp_path / "parts.db") as conn:
        conn.executemany(
            "INSERT INTO parts (part_number, part_type, polarization, date_created, date_modified) VALUES (?, ?, '1', 't', 't')",
            [("ANT00001P1", "ANTENNA"), ("LNA00001P1", "LNA"), ("CXL00001P1", "COAXLONG"), ("BAC00101P1", "BACBOARD")],
        )
    from casman.web.app import create_app

    return create_app().test_client(), tmp_path


def token_for(email):
    body = base64.urlsafe_b64encode(json.dumps({"email": email, "aud": ["x"]}).encode()).decode().rstrip("=")
    return f"header.{body}.signature"


def scans(tmp_path):
    with sqlite3.connect(tmp_path / "assembled_casm.db") as conn:
        return conn.execute("SELECT part_number, connected_to, connection_status, scanned_by FROM assembly ORDER BY id").fetchall()


CONNECT = {"part_number": "ANT00001P1", "part_type": "ANTENNA", "polarization": "1",
           "connected_to": "LNA00001P1", "connected_to_type": "LNA", "connected_polarization": "1"}


def test_name_comes_from_the_cloudflare_email_header():
    assert actor.actor_from_headers({"Cf-Access-Authenticated-User-Email": "Jane.Doe@example.org"}) == "Jane.Doe"
    assert actor.actor_from_headers({}) is None


def test_name_comes_from_the_cloudflare_token_when_there_is_no_email_header():
    assert actor.actor_from_headers({"Cf-Access-Jwt-Assertion": token_for("sam@example.org")}) == "sam"
    assert actor.actor_from_headers({"Cf-Access-Jwt-Assertion": "not a token"}) is None


def test_config_can_map_an_email_to_a_name(monkeypatch):
    monkeypatch.setattr(actor, "get_config", lambda key, default=None: {"sam@example.org": "Sam P"} if key == "users" else default)
    assert actor.display_name("SAM@example.org") == "Sam P"
    assert actor.display_name("other@example.org") == "other"


def test_web_scans_carry_the_signed_in_name(client):
    c, tmp = client
    who = {"Cf-Access-Authenticated-User-Email": "jane@example.org"}
    assert c.get("/scanner/api/whoami", headers=who).get_json()["user"] == "jane"
    assert c.post("/scanner/api/record-connection", json=CONNECT, headers=who).get_json()["success"]
    assert c.post("/scanner/api/record-disconnection", json=CONNECT,
                  headers={"Cf-Access-Jwt-Assertion": token_for("sam@example.org")}).get_json()["success"]
    assert scans(tmp) == [
        ("ANT00001P1", "LNA00001P1", "connected", "jane"),
        ("ANT00001P1", "LNA00001P1", "disconnected", "sam"),
    ]


def test_backboard_workflow_and_notes_carry_the_name(client):
    c, tmp = client
    who = {"Cf-Access-Authenticated-User-Email": "jane@example.org"}
    result = c.post("/scanner/api/connect-backboard", headers=who,
                    json={"part_number": "BAC00101P1", "grid_code": "CN021E01", "pol": "A"}).get_json()
    assert result["success"]
    assert {row[3] for row in scans(tmp)} == {"jane"}
    assert c.post("/scanner/api/add-note", headers=who, json={"part_number": "LNA00001P1", "note": "bent pin"}).get_json()["success"]
    history = c.post("/scanner/api/part-history", json={"part_number": "BAC00101P1"}).get_json()
    assert {h["scanned_by"] for h in history["history"]} == {"jane"}
    notes = c.post("/scanner/api/part-history", json={"part_number": "LNA00001P1"}).get_json()["notes"]
    assert notes[0]["author"] == "jane" and notes[0]["note"] == "bent pin"


def test_no_sign_in_records_no_name_and_does_not_leak_between_requests(client):
    c, tmp = client
    c.get("/scanner/api/whoami", headers={"Cf-Access-Authenticated-User-Email": "jane@example.org"})
    assert c.get("/scanner/api/whoami").get_json()["user"] is None
    assert c.post("/scanner/api/record-connection", json=CONNECT).get_json()["success"]
    assert scans(tmp) == [("ANT00001P1", "LNA00001P1", "connected", None)]


def test_an_older_database_gains_the_columns(tmp_path, monkeypatch):
    monkeypatch.setenv("CASMAN_PARTS_DB", str(tmp_path / "parts.db"))
    monkeypatch.setenv("CASMAN_ASSEMBLED_DB", str(tmp_path / "assembled_casm.db"))
    with sqlite3.connect(tmp_path / "assembled_casm.db") as conn:
        conn.execute("CREATE TABLE assembly (id INTEGER PRIMARY KEY, part_number TEXT, part_type TEXT, polarization TEXT, "
                     "scan_time TEXT, connected_to TEXT, connected_to_type TEXT, connected_polarization TEXT, "
                     "connected_scan_time TEXT, connection_status TEXT DEFAULT 'connected')")
        conn.execute("INSERT INTO assembly (part_number, connected_to, scan_time) VALUES ('A', 'B', '2026-01-01 00:00:00')")
    with sqlite3.connect(tmp_path / "parts.db") as conn:
        conn.execute("CREATE TABLE parts (id INTEGER PRIMARY KEY, part_number TEXT UNIQUE, part_type TEXT, polarization TEXT, date_created TEXT, date_modified TEXT)")
        conn.execute("CREATE TABLE part_notes (id INTEGER PRIMARY KEY AUTOINCREMENT, part_number TEXT NOT NULL, note TEXT NOT NULL, timestamp TEXT NOT NULL)")
        conn.execute("INSERT INTO part_notes (part_number, note, timestamp) VALUES ('A', 'old note', 't')")
    from casman.database.initialization import ensure_schema_migrations
    from casman.database.operations import get_part_notes

    ensure_schema_migrations()
    ensure_schema_migrations()                                   # safe to repeat
    with sqlite3.connect(tmp_path / "assembled_casm.db") as conn:
        assert conn.execute("SELECT part_number, scanned_by FROM assembly").fetchall() == [("A", None)]
    assert get_part_notes("A", with_author=True) == [("old note", "t", None)]
    assert get_part_notes("A") == [("old note", "t")]


def test_command_line_scans_are_named(client, monkeypatch):
    _, tmp = client
    from casman.assembly import interactive

    answers = iter(["ANT00001P1", "LNA00001P1", "quit"])
    monkeypatch.setattr("builtins.input", lambda prompt="": next(answers))
    monkeypatch.setattr("builtins.print", lambda *a, **k: None)
    interactive.scan_and_assemble_interactive()
    (row,) = scans(tmp)
    assert row[:3] == ("ANT00001P1", "LNA00001P1", "connected") and row[3].startswith("cli:")
