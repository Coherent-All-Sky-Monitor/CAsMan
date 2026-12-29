"""
Keeping the local databases current for casman.antenna.

The antenna functions read the CAsMan databases. For people who install
only ``casman.antenna``, those databases are downloaded from the project's
GitHub Releases into the per-user data folder; in a full checkout they are
the project's own ``database/`` folder.

There are two ways the local copy gets updated, and only two:

* automatically, by :func:`sync_databases`, which the antenna functions
  call on first use; and
* by hand, with ``casman database pull``.

Both go through ``GitHubSyncManager.download_databases``, which never
replaces a local database that holds records the snapshot lacks.

GitHub allows 60 unauthenticated requests an hour, so the automatic check
contacts GitHub at most once every ``CHECK_INTERVAL_SECONDS`` per machine
(and once per process). If GitHub cannot be reached the local copy is used.
"""

import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Tuple

logger = logging.getLogger(__name__)

#: Minimum time between automatic checks for a newer snapshot.
CHECK_INTERVAL_SECONDS = 600

# One automatic check per process is enough.
_checked_this_process = False


def _check_local_databases(db_dir: Path) -> bool:
    """True if both databases exist in ``db_dir`` and open as SQLite files."""
    import sqlite3

    try:
        for name in ("parts.db", "assembled_casm.db"):
            path = db_dir / name
            if not path.exists() or path.stat().st_size == 0:
                return False
            conn = sqlite3.connect(str(path))
            try:
                conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
            finally:
                conn.close()
        return True
    except Exception:
        return False


def _checked_recently(sync_manager) -> bool:
    last = sync_manager.get_last_check_time()
    if last is None:
        return False
    if last.tzinfo is None:
        last = last.replace(tzinfo=timezone.utc)
    return (datetime.now(timezone.utc) - last).total_seconds() < CHECK_INTERVAL_SECONDS


def update_local_databases(force_check: bool = False) -> Tuple[bool, bool, str]:
    """Bring the local databases up to the latest snapshot if needed.

    Returns ``(usable, updated, message)``: whether there is a local copy to
    work with, whether a newer snapshot was downloaded just now, and what
    happened in words. ``force_check`` asks GitHub even if it was asked
    recently.
    """
    try:
        from casman.database.github_sync import get_github_sync_manager

        sync_manager = get_github_sync_manager()
        if sync_manager is None:
            return False, False, "GitHub sync is not configured"

        have_local = _check_local_databases(sync_manager.local_db_dir)
        if have_local and not force_check and _checked_recently(sync_manager):
            return True, False, "Local databases checked recently"

        latest = sync_manager.get_latest_release()
        if latest is None:
            if have_local:
                return True, False, "GitHub not reachable or no snapshots; using the local databases"
            return False, False, "No database snapshot available and no local copy"

        sync_manager._update_last_check()
        if have_local and sync_manager._is_local_up_to_date(latest):
            return True, False, "Local databases are up to date"

        if sync_manager.download_databases(snapshot=latest):
            return True, True, f"Downloaded {latest.release_name}"
        if sync_manager.last_refusal:
            return True, False, sync_manager.last_refusal
        if have_local:
            return True, False, "Download failed; using the local databases"
        return False, False, "Download failed and there is no local copy"

    except Exception as e:  # never let a sync problem stop the caller
        logger.warning("Database sync problem: %s", e)
        return False, False, f"Sync failed: {e}"


def sync_databases(quiet: bool = True) -> bool:
    """Make sure the local databases are current; called on first use.

    Checks at most once per process, and contacts GitHub at most once every
    ``CHECK_INTERVAL_SECONDS``. Returns True when there is a local copy to
    use (freshly downloaded or not), False otherwise.
    """
    global _checked_this_process
    if _checked_this_process:
        return True
    _checked_this_process = True

    usable, updated, message = update_local_databases()
    if updated or not usable:
        (logger.info if usable else logger.warning)(message)
    elif not quiet:
        logger.info(message)
    return usable


__all__ = ["CHECK_INTERVAL_SECONDS", "sync_databases", "update_local_databases"]
