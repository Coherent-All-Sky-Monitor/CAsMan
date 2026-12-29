"""Tests that database sync cannot silently replace local records.

Covers the failure that lost scans on the server: a push did not record
itself, so the next sync downloaded the pushed snapshot back over newer data.
"""

import sqlite3
from datetime import datetime, timezone

import pytest

from casman.database import github_sync
from casman.database.github_sync import GitHubSyncManager
from casman.database.initialization import init_all_databases

TAG = "database-snapshot-20260101-000000"


def add_scan(db, part, target, when):
    with sqlite3.connect(db) as conn:
        conn.execute(
            "INSERT INTO assembly (part_number, connected_to, scan_time, connection_status) "
            "VALUES (?, ?, ?, 'connected')",
            (part, target, when),
        )


def scans(db):
    with sqlite3.connect(db) as conn:
        return conn.execute("SELECT COUNT(*) FROM assembly").fetchone()[0]


class FakeGitHub:
    """Stands in for the GitHub API: serves one snapshot, accepts uploads."""

    def __init__(self, monkeypatch):
        self.files = {}          # asset name -> bytes of the snapshot on "GitHub"
        self.uploaded = {}
        self.downloads = 0
        monkeypatch.setattr(github_sync.requests, "get", self.get)
        monkeypatch.setattr(github_sync.requests, "post", self.post)

    def snapshot_from(self, folder):
        self.files = {p.name: p.read_bytes() for p in folder.glob("*.db")}

    class Response:
        def __init__(self, payload=None, content=b""):
            self._payload, self.content, self.status_code = payload, content, 200

        def raise_for_status(self):
            pass

        def json(self):
            return self._payload

    def _release(self, tag):
        return {
            "tag_name": tag, "html_url": f"https://example.invalid/{tag}", "body": "",
            "upload_url": "https://example.invalid/upload{?name,label}",
            "assets": [
                {"name": n, "size": len(b), "browser_download_url": f"https://example.invalid/dl/{n}"}
                for n, b in self.files.items()
            ],
        }

    def get(self, url, headers=None, timeout=None):
        if "/dl/" in url:
            self.downloads += 1
            return self.Response(content=self.files[url.rsplit("/", 1)[1]])
        if url.endswith("/releases"):
            return self.Response([self._release(self.tag)] if self.files else [])
        return self.Response(self._release(url.rsplit("/", 1)[1]))

    tag = TAG

    def post(self, url, headers=None, json=None, data=None, timeout=None):
        if json is not None:                      # create release
            self.tag = json["tag_name"]
            self.files = {}
            return self.Response(self._release(self.tag))
        name = url.split("name=")[1]              # upload asset
        self.files[name] = data.read()
        return self.Response({})


@pytest.fixture
def setup(tmp_path, monkeypatch):
    local = tmp_path / "local"
    remote = tmp_path / "remote"
    for folder in (local, remote):
        folder.mkdir()
        init_all_databases(str(folder))
        add_scan(folder / "assembled_casm.db", "ANT00001P1", "LNA00001P1", "2026-01-01 10:00:00")
    github = FakeGitHub(monkeypatch)
    github.snapshot_from(remote)
    manager = GitHubSyncManager("owner", "repo", github_token="t", local_db_dir=local)
    return manager, github, local, remote


def test_pull_refuses_to_replace_scans_the_snapshot_lacks(setup):
    manager, github, local, _ = setup
    add_scan(local / "assembled_casm.db", "LNA00001P1", "CXS00001P1", "2026-01-02 09:00:00")
    before = (local / "assembled_casm.db").read_bytes()

    assert manager.download_databases() is False
    assert "1 in assembled_casm.db (assembly)" in manager.last_refusal
    assert (local / "assembled_casm.db").read_bytes() == before      # untouched
    assert (local / "parts.db").exists() and not list(local.glob("*.bak"))
    assert scans(local / "assembled_casm.db") == 2


def test_force_replaces_but_keeps_a_backup(setup):
    manager, github, local, _ = setup
    add_scan(local / "assembled_casm.db", "LNA00001P1", "CXS00001P1", "2026-01-02 09:00:00")

    assert manager.download_databases(force=True) is True
    assert scans(local / "assembled_casm.db") == 1
    backups = list(local.glob("assembled_casm.db.*.bak"))
    assert len(backups) == 1 and scans(backups[0]) == 2


def test_pull_goes_ahead_when_nothing_local_would_be_lost(setup):
    manager, github, local, remote = setup
    add_scan(remote / "assembled_casm.db", "LNA00001P1", "CXS00001P1", "2026-01-02 09:00:00")
    github.snapshot_from(remote)

    assert manager.download_databases() is True
    assert manager.last_refusal == ""
    assert scans(local / "assembled_casm.db") == 2
    assert manager._is_local_up_to_date(manager.get_latest_release())


def test_local_notes_and_positions_are_protected_too(setup):
    manager, github, local, _ = setup
    with sqlite3.connect(local / "parts.db") as conn:
        conn.execute("INSERT INTO part_notes (part_number, note, timestamp) VALUES ('LNA00001P1', 'n', 't')")
        conn.execute(
            "INSERT INTO antenna_positions (antenna_number, array_id, row_offset, east_col, grid_code, assigned_at) "
            "VALUES ('ANT00001', 'C', 21, 1, 'CN021E01', 't')"
        )
    assert manager.download_databases() is False
    assert "parts.db (part_notes)" in manager.last_refusal
    assert "parts.db (antenna_positions)" in manager.last_refusal


def test_a_bad_file_in_the_snapshot_replaces_nothing(setup):
    manager, github, local, _ = setup
    github.files["parts.db"] = b"this is not a database"
    before = {p.name: p.read_bytes() for p in local.glob("*.db")}

    assert manager.download_databases() is False
    assert {p.name: p.read_bytes() for p in local.glob("*.db")} == before
    assert not list(local.glob("*.bak"))


def test_push_records_itself_so_the_next_sync_downloads_nothing(setup):
    manager, github, local, _ = setup
    add_scan(local / "assembled_casm.db", "LNA00001P1", "CXS00001P1", "2026-01-02 09:00:00")

    tag = manager.create_release([local / "parts.db", local / "assembled_casm.db"])
    assert tag and tag.startswith("database-snapshot-")
    latest = manager.get_latest_release()
    assert latest.release_name == tag
    assert manager._is_local_up_to_date(latest)

    # a scan made after the push must survive the next sync
    add_scan(local / "assembled_casm.db", "CXS00001P1", "CXL00001P1", "2026-01-03 09:00:00")
    assert manager.download_databases() is True       # "already up to date"
    assert github.downloads == 0
    assert scans(local / "assembled_casm.db") == 3


def test_even_without_the_record_the_guard_saves_new_scans(setup):
    manager, github, local, _ = setup
    manager.create_release([local / "parts.db", local / "assembled_casm.db"])
    manager.metadata_file.unlink()                     # as if the push had not recorded itself
    add_scan(local / "assembled_casm.db", "CXS00001P1", "CXL00001P1", "2026-01-03 09:00:00")

    assert manager.download_databases() is False
    assert scans(local / "assembled_casm.db") == 2


def test_cleanup_never_deletes_a_snapshot_marked_keep(monkeypatch, tmp_path):
    releases = [
        {"id": n, "tag_name": f"database-snapshot-202601{n:02d}-000000", "name": f"Database Snapshot {n}", "body": ""}
        for n in range(1, 8)
    ]
    releases[0]["name"] += " [KEEP] before the December update"     # oldest, marked in the title
    releases[1]["body"] = "state before restore\n[keep]"            # second oldest, marked in the description
    releases.append({"id": 99, "tag_name": "v1.5.1", "name": "code release", "body": ""})
    deleted = []

    class Response:
        status_code = 204

        def __init__(self, payload=None):
            self._payload = payload

        def raise_for_status(self):
            pass

        def json(self):
            return self._payload

    monkeypatch.setattr(github_sync.requests, "get", lambda url, headers=None, timeout=None: Response(releases))
    monkeypatch.setattr(
        github_sync.requests, "delete",
        lambda url, headers=None, timeout=None: deleted.append(int(url.rsplit("/", 1)[1])) or Response(),
    )
    manager = GitHubSyncManager("owner", "repo", github_token="t", local_db_dir=tmp_path)

    assert manager.cleanup_old_releases(keep_count=3) == 2
    assert sorted(deleted) == [3, 4]          # the two oldest unmarked ones; 1 and 2 are kept, v1.5.1 untouched


# ---- the automatic check used by casman.antenna ---------------------------

@pytest.fixture
def auto(setup, monkeypatch):
    """The automatic sync wired to the fake GitHub and a fresh process state."""
    from casman.antenna import sync as antenna_sync

    manager, github, local, remote = setup
    github.listings = 0
    real_get = github.get

    def counting_get(url, headers=None, timeout=None):
        if url.endswith("/releases"):
            github.listings += 1
        return real_get(url, headers=headers, timeout=timeout)

    monkeypatch.setattr(github_sync.requests, "get", counting_get)
    monkeypatch.setattr(github_sync, "get_github_sync_manager", lambda: manager)
    monkeypatch.setattr(antenna_sync, "_checked_this_process", False)
    return antenna_sync, manager, github, local, remote


def test_automatic_check_downloads_a_newer_snapshot(auto):
    antenna_sync, manager, github, local, remote = auto
    add_scan(remote / "assembled_casm.db", "LNA00001P1", "CXS00001P1", "2026-01-02 09:00:00")
    github.snapshot_from(remote)
    assert antenna_sync.sync_databases() is True
    assert scans(local / "assembled_casm.db") == 2


def test_automatic_check_asks_github_once_per_process_and_then_waits(auto, monkeypatch):
    antenna_sync, manager, github, local, remote = auto
    antenna_sync.sync_databases()
    antenna_sync.sync_databases()
    assert github.listings == 1                               # once per process

    monkeypatch.setattr(antenna_sync, "_checked_this_process", False)   # a new process, minutes later
    antenna_sync.sync_databases()
    assert github.listings == 1                               # checked recently: GitHub not asked again

    monkeypatch.setattr(antenna_sync, "_checked_this_process", False)
    monkeypatch.setattr(antenna_sync, "CHECK_INTERVAL_SECONDS", 0)      # the wait is over
    antenna_sync.sync_databases()
    assert github.listings == 2


def test_automatic_check_never_replaces_local_scans(auto):
    antenna_sync, manager, github, local, remote = auto
    add_scan(remote / "assembled_casm.db", "X", "Y", "2026-01-02 09:00:00")
    github.snapshot_from(remote)
    add_scan(local / "assembled_casm.db", "LNA00001P1", "CXS00001P1", "2026-01-03 09:00:00")
    usable, updated, message = antenna_sync.update_local_databases(force_check=True)
    assert usable and not updated and "Nothing was replaced" in message
    assert scans(local / "assembled_casm.db") == 2


def test_automatic_check_uses_the_local_copy_when_github_is_down(auto, monkeypatch):
    antenna_sync, manager, github, local, remote = auto
    monkeypatch.setattr(manager, "get_latest_release", lambda: None)
    assert antenna_sync.sync_databases() is True
    assert scans(local / "assembled_casm.db") == 1


def test_sync_database_wrapper_keeps_its_contract(auto, tmp_path):
    antenna_sync, manager, github, local, remote = auto
    from casman.antenna import sync_database

    add_scan(remote / "assembled_casm.db", "LNA00001P1", "CXS00001P1", "2026-01-02 09:00:00")
    github.snapshot_from(remote)

    same = sync_database("assembled_casm.db", str(local))           # the folder CAsMan itself uses
    assert same["success"] is True and same["synced"] is True and "message" in same

    elsewhere = tmp_path / "my_copy"
    result = sync_database("assembled_casm.db", str(elsewhere))     # copied for the caller
    assert result["success"] is True and scans(elsewhere / "assembled_casm.db") == 2

    add_scan(elsewhere / "assembled_casm.db", "MINE", "ONLY", "2026-01-05 09:00:00")
    kept = sync_database("assembled_casm.db", str(elsewhere))       # never clobbers the caller's records
    assert kept["success"] is True and "left alone" in kept["message"]
    assert scans(elsewhere / "assembled_casm.db") == 3


def test_importing_the_package_does_not_sync(monkeypatch):
    import importlib

    def boom():
        raise AssertionError("import must not contact GitHub")

    monkeypatch.setattr(github_sync, "get_github_sync_manager", boom)
    import casman
    import casman.antenna

    importlib.reload(casman)
    importlib.reload(casman.antenna)
