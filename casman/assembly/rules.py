"""The rules for what may be connected to what, and what is connected now.

Everything that records a connection, on the web scanner or the command
line, asks this module first, so the rules are written once:

* both parts exist (a SNAP input is not in the parts table; it has to be a
  well-formed input name);
* the chain order is kept: each part type connects to the next one only
  (antenna -> LNA -> short coax -> long coax -> backboard -> SNAP);
* polarizations agree: P1 with P1 and P2 with P2, and into a SNAP input
  P1 on even ADC ports ("A" inputs), P2 on odd ADC ports ("B" inputs);
* a part feeds one part and is fed by one part.

The assembly table is a log of connect / disconnect events, so "connected
now" means: the latest event for that pair of parts says connected. Latest
is by ``scan_time`` and, within the same second, by ``id``.
:func:`live_connections` is the one place that works this out.
"""

import logging
import re
import sqlite3
from typing import Dict, List, Optional, Tuple

from casman.database.connection import get_database_path
from casman.parts.types import load_part_types

logger = logging.getLogger(__name__)

#: A SNAP input as CAsMan names it: SNAP<chassis 1-4><slot A-K><ADC 00-11>.
SNAP_PART = re.compile(r"^SNAP([1-4])([A-K])(0[0-9]|1[01])$")

_FIELDS = (
    "part_number", "part_type", "polarization", "connected_to",
    "connected_to_type", "connected_polarization", "scan_time",
    "connected_scan_time", "id", "connection_status",
)


def is_snap_part(part_number: str) -> bool:
    """True for a well-formed SNAP input name such as ``SNAP1A00``."""
    return bool(SNAP_PART.match(str(part_number)))


def chain_order() -> List[str]:
    """Part type names in the order they are connected, from the config."""
    return [name for _, (name, _) in sorted(load_part_types().items())]


def pol_of(value) -> Optional[int]:
    """A polarization written as 1, '1', 'P1' or 'A' (2, '2', 'P2', 'B') as 1 or 2."""
    text = str(value).strip().upper()
    if text in ("1", "P1", "A"):
        return 1
    if text in ("2", "P2", "B"):
        return 2
    return None


def live_connections(
    parts: Optional[Tuple[str, ...]] = None,
    *,
    db_dir: Optional[str] = None,
    db_path: Optional[str] = None,
    as_of: Optional[str] = None,
) -> List[dict]:
    """The connections that are live now, newest first.

    Each is a dict with ``part_number``, ``part_type``, ``polarization``,
    ``connected_to``, ``connected_to_type``, ``connected_polarization``,
    ``scan_time``, ``connected_scan_time`` and ``id`` (of the event row).

    ``parts`` limits the answer to connections touching any of those parts
    (in either direction). ``as_of`` ('YYYY-MM-DD HH:MM:SS') ignores events
    after that time. A missing or unreadable database gives an empty list.
    """
    if db_path is None:
        db_path = get_database_path("assembled_casm.db", db_dir)
    query = (
        f"SELECT {', '.join(_FIELDS)} FROM assembly "
        "WHERE part_number IS NOT NULL AND connected_to IS NOT NULL"
    )
    params: List[str] = []
    if parts:
        marks = ", ".join("?" for _ in parts)
        query += f" AND (part_number IN ({marks}) OR connected_to IN ({marks}))"
        params += list(parts) * 2
    if as_of:
        query += " AND scan_time <= ?"
        params.append(as_of)
    try:
        conn = sqlite3.connect(db_path)
        try:
            events = conn.execute(query + " ORDER BY scan_time, id", params).fetchall()
        finally:
            conn.close()
    except sqlite3.Error as e:
        logger.warning("Could not read connections from %s: %s", db_path, e)
        return []

    latest: Dict[Tuple[str, str], tuple] = {}
    for event in events:  # oldest first: the last one seen per pair is the latest
        a, b = event[0], event[3]
        latest[(a, b) if a < b else (b, a)] = event

    live = [dict(zip(_FIELDS[:-1], event[:-1])) for event in latest.values() if event[-1] == "connected"]
    live.sort(key=lambda c: c["scan_time"] or "", reverse=True)
    return live


def part_details(part_number: str, db_dir: Optional[str] = None) -> Optional[Tuple[str, Optional[int]]]:
    """(type name, polarization 1/2) of a part, or None if it does not exist.

    A well-formed SNAP input is ("SNAP", None); it has no polarization of
    its own, the input number decides which one it takes.
    """
    if is_snap_part(part_number):
        return ("SNAP", None)
    try:
        conn = sqlite3.connect(get_database_path("parts.db", db_dir))
        try:
            row = conn.execute(
                "SELECT part_type, polarization FROM parts WHERE part_number = ?", (part_number,)
            ).fetchone()
        finally:
            conn.close()
    except sqlite3.Error as e:
        logger.warning("Could not look up part %s: %s", part_number, e)
        return None
    return (row[0], pol_of(row[1])) if row else None


def snap_input_polarization(snap_part: str) -> Optional[int]:
    """Polarization a SNAP input takes: even ADC ports P1, odd ADC ports P2."""
    match = SNAP_PART.match(str(snap_part))
    return int(match.group(3)) % 2 + 1 if match else None


def check_source(source: str, db_dir: Optional[str] = None) -> Optional[str]:
    """Why ``source`` may not start a new connection, or None if it may.

    The part has to exist, has to have a next part type in the chain, and
    must not already feed another part. :func:`check_connection` covers
    the same ground once the second part is known; this is the early
    answer after the first scan.
    """
    source = str(source).strip()
    if not source:
        return "Part number is required"
    info = part_details(source, db_dir)
    if info is None:
        return f"Part {source} not found in database"
    order = chain_order()
    if info[0] not in order:
        return f"Invalid part type in connection: {info[0]}"
    if order.index(info[0]) + 1 >= len(order):
        return f"{source} is the end of the chain; nothing is connected from it"
    for link in live_connections((source,), db_dir=db_dir):
        if link["part_number"] == source:
            return f"{source} is already connected to {link['connected_to']}. Disconnect it first."
    return None


def check_connection(source: str, target: str, db_dir: Optional[str] = None) -> Optional[str]:
    """Why ``source -> target`` may not be recorded, or None if it may.

    Applies every rule in the module docstring, judged on the parts table
    and on what is connected now.
    """
    source, target = str(source).strip(), str(target).strip()
    if not source or not target:
        return "Both part numbers are required"
    if source == target:
        return f"{source} cannot be connected to itself"

    source_info = part_details(source, db_dir)
    if source_info is None:
        return f"Part {source} not found in database"
    target_info = part_details(target, db_dir)
    if target_info is None:
        if target.upper().startswith("SNAP"):
            return f"{target} is not a SNAP input (expected SNAP<chassis 1-4><slot A-K><ADC 00-11>)"
        return f"Part {target} not found in database"
    source_type, source_pol = source_info
    target_type, target_pol = target_info

    # Chain order
    order = chain_order()
    if source_type not in order or target_type not in order:
        return f"Invalid part type in connection: {source_type} or {target_type}"
    position = order.index(source_type)
    next_type = order[position + 1] if position + 1 < len(order) else None
    if target_type != next_type:
        return f"{source_type} can only connect to {next_type or 'no other parts'}, not {target_type}"

    # Polarization
    if target_type == "SNAP":
        input_pol = snap_input_polarization(target)
        if source_pol and input_pol and source_pol != input_pol:
            port = int(target[6:])
            return (
                f"Polarization mismatch: {source} is P{source_pol} but {target} "
                f"(ADC {port}) is a P{input_pol} input. P1 parts use even ADC ports "
                f"(A inputs), P2 parts use odd ADC ports (B inputs)."
            )
    elif source_pol and target_pol and source_pol != target_pol:
        return f"Polarization mismatch: {source} is P{source_pol} but {target} is P{target_pol}"

    # One connection out, one in
    for link in live_connections((source, target), db_dir=db_dir):
        if link["part_number"] == source and link["connected_to"] == target:
            return f"{source} is already connected to {target}"
        if link["part_number"] == source:
            return f"{source} is already connected to {link['connected_to']}. Disconnect it first."
        if link["connected_to"] == target:
            return f"{target} already has {link['part_number']} connected to it. Disconnect that first."
    return None


__all__ = [
    "SNAP_PART",
    "is_snap_part",
    "chain_order",
    "pol_of",
    "live_connections",
    "part_details",
    "snap_input_polarization",
    "check_source",
    "check_connection",
]
