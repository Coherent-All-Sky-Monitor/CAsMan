"""
Where the CAsMan databases live.

There is one rule, and everything (the web app, the command line,
``casman.antenna``, the GitHub sync) follows it through this module:

1. A folder passed in by the caller (``db_dir``), as tests do.
2. ``CASMAN_PARTS_DB`` / ``CASMAN_ASSEMBLED_DB``, from the environment or
   from ``config.yaml``. A relative path in ``config.yaml`` is taken from
   the folder ``config.yaml`` is in (the checkout), never from the folder
   the command happens to be run in.
3. In a CAsMan checkout (the code runs from a folder that has
   ``pyproject.toml`` and ``database/``): that ``database/`` folder.
4. Otherwise (``casman`` installed as a package, for ``casman.antenna``):
   the per-user folder ``~/.local/share/casman/databases/`` (or under
   ``$XDG_DATA_HOME``), which the GitHub sync fills.
"""

import os
from pathlib import Path
from typing import Optional

from casman.config import get_config

_SETTINGS = {"parts.db": "CASMAN_PARTS_DB", "assembled_casm.db": "CASMAN_ASSEMBLED_DB"}


def project_root() -> Optional[Path]:
    """The CAsMan checkout this code runs from, or None for an installed package."""
    root = Path(__file__).resolve().parent.parent.parent
    if (root / "pyproject.toml").exists() and (root / "database").is_dir():
        return root
    return None


def user_database_dir() -> Path:
    """The per-user database folder used outside a checkout."""
    base = os.environ.get("XDG_DATA_HOME")
    return (Path(base) if base else Path.home() / ".local" / "share") / "casman" / "databases"


def _configured_path(db_name: str) -> Optional[Path]:
    """Rule 2: the path set for this database in the environment or config.yaml."""
    setting = _SETTINGS.get(db_name)
    if setting is None:
        return None
    if os.environ.get(setting):
        return Path(os.environ[setting])
    value = get_config(setting)
    if not value:
        return None
    path = Path(str(value))
    if not path.is_absolute():
        path = Path(get_config_dir()) / path
    return path


def get_config_dir() -> str:
    """Folder that ``config.yaml`` is read from."""
    from casman.config import _CONFIG_PATH

    return os.path.dirname(os.path.abspath(_CONFIG_PATH))


def database_dir() -> Path:
    """The folder the databases are in when the caller names none (rules 2-4)."""
    configured = _configured_path("parts.db")
    if configured is not None:
        return configured.parent
    root = project_root()
    return root / "database" if root is not None else user_database_dir()


def get_database_path(db_name: str, db_dir: Optional[str] = None) -> str:
    """Full path of a database file, by the rule in the module docstring.

    Parameters
    ----------
    db_name : str
        ``parts.db`` or ``assembled_casm.db``.
    db_dir : str, optional
        Folder to use instead of the configured one.
    """
    if db_dir is not None:
        return os.path.join(db_dir, db_name)
    configured = _configured_path(db_name)
    if configured is not None:
        return str(configured)
    return str(database_dir() / db_name)
