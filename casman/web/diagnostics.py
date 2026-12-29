"""Bench-test results for LNAs and backboards, read from the commissioning site.

Every LNA and backboard is characterised before it goes on the array. The
commissioning site (http://casm-telescope.com/commissioning/) publishes, per
part type, a log with the current draw and the S-parameters at 444 MHz, and
per part an S-parameter plot.

The log pages on that site are filled in by the browser from one small CSV
file each, so that file *is* the page's table. CAsMan reads the same file
when a page needs it and keeps the result in memory for a few minutes, so
the pages always show what the site currently shows and nobody has to load
or refresh anything. Nothing is stored in the database, and plots and
Touchstone files are never downloaded: CAsMan only links to them (the Part
History page shows the plot by pointing the browser at the site's image).

If the site cannot be reached the last values read are kept; before any
successful read the pages simply show no test data.
"""

import csv
import io
import logging
import os
import re
import threading
import time
from typing import Dict, Optional

from casman.config import get_config

logger = logging.getLogger(__name__)

DEFAULT_BASE_URL = "https://casm-telescope.com/commissioning"
MAX_AGE_SECONDS = 600       # re-read the site at most every 10 minutes
RETRY_SECONDS = 60          # after a failed read, wait this long before trying again
TIMEOUT_SECONDS = 4

#: part-number prefix -> (folder on the site, log file name)
SOURCES = {
    "LNA": ("LNA", "lna_diagnostic_log.csv"),
    "BAC": ("BB", "bac_diagnostic_log.csv"),
}
_PART = re.compile(r"^(LNA|BAC)\d{5}P[12]$")

_lock = threading.Lock()
_cache: Dict[str, dict] = {}
_next_read = 0.0


def base_url() -> str:
    """Root of the commissioning site (config key ``commissioning.base_url``)."""
    return str(get_config("commissioning.base_url", DEFAULT_BASE_URL)).rstrip("/")


def log_url(prefix: str) -> str:
    """Address of the log behind the site's table for 'LNA' or 'BAC'."""
    folder, name = SOURCES[prefix]
    return f"{base_url()}/{folder}/s_params/{name}"


def plot_url(part_number: str) -> Optional[str]:
    """Link to a part's S-parameter plot on the site (LNAs and backboards only)."""
    part = str(part_number).strip().upper()
    if not _PART.match(part):
        return None
    return f"{base_url()}/{SOURCES[part[:3]][0]}/s_params/plots/{part}.png"


def touchstone_url(part_number: str) -> Optional[str]:
    """Link to a part's Touchstone (.s2p) file on the site (LNAs and backboards only)."""
    part = str(part_number).strip().upper()
    if not _PART.match(part):
        return None
    return f"{base_url()}/{SOURCES[part[:3]][0]}/s_params/touchstone/{part}.s2p"


def _number(value) -> Optional[float]:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def parse_log(text: str) -> Dict[str, dict]:
    """The log's rows by part number, keeping the latest test of each part."""
    latest: Dict[str, dict] = {}
    for row in csv.DictReader(io.StringIO(text)):
        part = (row.get("part_number") or "").strip().upper()
        if not _PART.match(part):
            continue
        entry = {
            "part_number": part,
            "current_draw_ma": _number(row.get("current_draw_mA")),
            "s11_db": _number(row.get("S11_dB")),
            "s21_db": _number(row.get("S21_dB")),
            "s12_db": _number(row.get("S12_dB")),
            "s22_db": _number(row.get("S22_dB")),
            "measured_at": (row.get("timestamp") or "").strip(),
            "plot_url": plot_url(part),
            "s2p_url": touchstone_url(part),
        }
        if part not in latest or entry["measured_at"] >= latest[part]["measured_at"]:
            latest[part] = entry
    return latest


def _read_log(prefix: str) -> str:
    """Text of one log from the site. The only network access in this module."""
    if "PYTEST_CURRENT_TEST" in os.environ:
        raise RuntimeError("the commissioning site is not contacted from tests")
    import requests

    response = requests.get(log_url(prefix), timeout=TIMEOUT_SECONDS)
    response.raise_for_status()
    return response.text


def get_part_diagnostics() -> Dict[str, dict]:
    """Current bench-test results for every tested LNA and backboard.

    Keyed by part number; each value has ``current_draw_ma``, ``s11_db``,
    ``s21_db``, ``s12_db``, ``s22_db``, ``measured_at``, ``plot_url`` and
    ``s2p_url``.
    Read from the site when the copy in memory is older than
    ``MAX_AGE_SECONDS``; otherwise answered from memory.
    """
    global _cache, _next_read
    with _lock:
        if time.monotonic() < _next_read:
            return _cache
        try:
            fresh: Dict[str, dict] = {}
            for prefix in SOURCES:
                fresh.update(parse_log(_read_log(prefix)))
            _cache = fresh
            _next_read = time.monotonic() + MAX_AGE_SECONDS
        except Exception as e:  # site down, timeout, bad file: keep what we have
            logger.warning("Could not read the commissioning site: %s", e)
            _next_read = time.monotonic() + RETRY_SECONDS
        return _cache


def summary_for(part_number: str) -> Optional[dict]:
    """What the pages show for a tested LNA or backboard, or None.

    ``{"current_draw_ma", "plot_url", "title"}``: the current draw, the link
    to the S-parameter plot, and a tooltip with the values at 444 MHz.
    """
    record = get_part_diagnostics().get(part_number)
    if not record:
        return None
    values = ", ".join(
        f"{name} {record[key]:g} dB"
        for name, key in (("S11", "s11_db"), ("S21", "s21_db"), ("S12", "s12_db"), ("S22", "s22_db"))
        if record.get(key) is not None
    )
    return {
        "current_draw_ma": record["current_draw_ma"],
        "plot_url": record["plot_url"],
        "title": (
            f"Bench test {record['measured_at'][:10]}: {values} at 444 MHz. "
            "Opens the S-parameter plot on the commissioning site."
        ),
    }


def bench_test_for(part_number: str) -> Optional[dict]:
    """A part's bench test for the Part History page.

    None for part types that are not bench-tested (only LNAs and backboards
    are). Otherwise the part's record from :func:`get_part_diagnostics`
    with ``"tested": True``, or ``{"tested": False}`` when the site's log
    has no row for it.
    """
    part = str(part_number).strip().upper()
    if not _PART.match(part):
        return None
    record = get_part_diagnostics().get(part)
    return dict(record, tested=True) if record else {"part_number": part, "tested": False}


def _reset_for_tests() -> None:
    global _cache, _next_read
    with _lock:
        _cache, _next_read = {}, 0.0


__all__ = ["base_url", "log_url", "plot_url", "touchstone_url", "parse_log", "bench_test_for", "get_part_diagnostics", "summary_for"]
