"""The one rule for where the databases are (casman.database.connection)."""

from pathlib import Path

import pytest

from casman.database import connection


@pytest.fixture
def clean_env(monkeypatch):
    for name in ("CASMAN_PARTS_DB", "CASMAN_ASSEMBLED_DB", "XDG_DATA_HOME"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(connection, "get_config", lambda key, default=None: default)
    return monkeypatch


def test_a_folder_given_by_the_caller_wins(clean_env, tmp_path):
    clean_env.setenv("CASMAN_PARTS_DB", "/elsewhere/parts.db")
    assert connection.get_database_path("parts.db", str(tmp_path)) == str(tmp_path / "parts.db")


def test_environment_setting_is_used_as_given(clean_env, tmp_path):
    clean_env.setenv("CASMAN_ASSEMBLED_DB", str(tmp_path / "a.db"))
    assert connection.get_database_path("assembled_casm.db") == str(tmp_path / "a.db")


def test_relative_config_path_is_taken_from_the_config_folder_not_the_current_folder(clean_env, tmp_path):
    clean_env.setattr(
        connection, "get_config",
        lambda key, default=None: "database/parts.db" if key == "CASMAN_PARTS_DB" else default,
    )
    clean_env.setattr(connection, "get_config_dir", lambda: "/srv/casman")
    clean_env.chdir(tmp_path)          # e.g. a command run from inside database/
    assert connection.get_database_path("parts.db") == "/srv/casman/database/parts.db"
    assert connection.database_dir() == Path("/srv/casman/database")


def test_checkout_uses_its_own_database_folder_even_if_a_per_user_copy_exists(clean_env, tmp_path):
    stale = tmp_path / "casman" / "databases"
    stale.mkdir(parents=True)
    (stale / "parts.db").write_bytes(b"old copy")
    clean_env.setenv("XDG_DATA_HOME", str(tmp_path))
    root = connection.project_root()
    assert root is not None            # the tests run from a checkout
    assert connection.get_database_path("parts.db") == str(root / "database" / "parts.db")


def test_installed_package_uses_the_per_user_folder(clean_env, tmp_path):
    clean_env.setattr(connection, "project_root", lambda: None)
    clean_env.setenv("XDG_DATA_HOME", str(tmp_path))
    assert connection.database_dir() == tmp_path / "casman" / "databases"
    clean_env.delenv("XDG_DATA_HOME")
    assert connection.database_dir() == Path.home() / ".local" / "share" / "casman" / "databases"


def test_sync_uses_the_same_folder(clean_env, tmp_path):
    from casman.database.github_sync import GitHubSyncManager

    clean_env.setattr(connection, "project_root", lambda: None)
    clean_env.setenv("XDG_DATA_HOME", str(tmp_path))
    manager = GitHubSyncManager(repo_owner="o", repo_name="r")
    assert manager.local_db_dir == connection.database_dir()
