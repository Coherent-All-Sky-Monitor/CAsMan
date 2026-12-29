"""
Assembly connection recording functionality.

This module handles the recording of assembly connections between parts
in the assembled database.
"""

import logging
import sqlite3
from typing import List, Optional

from casman.database.actor import get_actor
from casman.database.connection import get_database_path
from casman.database.initialization import init_assembled_db

logger = logging.getLogger(__name__)


def record_assembly_connection(
    part_number: str,
    part_type: str,
    polarization: str,
    scan_time: str,
    connected_to: str,
    connected_to_type: str,
    connected_polarization: str,
    connected_scan_time: str,
    db_dir: Optional[str] = None,
    connection_status: str = "connected",
) -> bool:
    """
    Record an assembly connection or disconnection in the database with explicit timestamps.

    Parameters
    ----------
    part_number : str
        The part number being scanned.
    part_type : str
        The type of the part being scanned.
    polarization : str
        The polarization of the part being scanned.
    scan_time : str
        The timestamp when the part was scanned (YYYY-MM-DD HH:MM:SS).
    connected_to : str
        The part number this part is connected to.
    connected_to_type : str
        The type of the connected part.
    connected_polarization : str
        The polarization of the connected part.
    connected_scan_time : str
        The timestamp when the connection was made (YYYY-MM-DD HH:MM:SS).
    db_dir : Optional[str]
        Custom database directory. If not provided, uses the project root's database directory.
    connection_status : str, optional
        Status of the connection: 'connected' or 'disconnected'. Defaults to 'connected'.

    Returns
    -------
    bool
        True if the connection was recorded successfully, False otherwise.

    Notes
    -----
    This function explicitly takes all connection parameters with timestamps,
    making it suitable for both live scanning and batch recording operations.
    The connection_status parameter allows tracking both connections and disconnections.

    Examples
    --------
    >>> success = record_assembly_connection(
    ...     "ANT00001P1", "ANTENNA", "P1", "2024-01-01 10:00:00",
    ...     "LNA00001P1", "LNA", "P1", "2024-01-01 10:05:00"
    ... )
    >>> print(success)
    True
    >>> success = record_assembly_connection(
    ...     "ANT00001P1", "ANTENNA", "P1", "2024-01-01 10:00:00",
    ...     "LNA00001P1", "LNA", "P1", "2024-01-01 10:10:00",
    ...     connection_status="disconnected"
    ... )
    """
    try:
        init_assembled_db(db_dir)
        db_path = get_database_path("assembled_casm.db", db_dir)

        with sqlite3.connect(db_path) as conn:
            cursor = conn.cursor()

            # Insert the assembly connection record
            cursor.execute(
                """
                INSERT INTO assembly
                (part_number, part_type, polarization, scan_time,
                 connected_to, connected_to_type, connected_polarization, connected_scan_time,
                 connection_status, scanned_by)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
                (
                    part_number,
                    part_type,
                    polarization,
                    scan_time,
                    connected_to,
                    connected_to_type,
                    connected_polarization,
                    connected_scan_time,
                    connection_status,
                    get_actor(),  # who made this scan, if known
                ),
            )

            conn.commit()
            logger.info(
                "Recorded assembly %s: %s -> %s",
                connection_status,
                part_number,
                connected_to,
            )
            
        return True

    except sqlite3.Error as e:
        logger.error("Database error recording assembly %s: %s", part_number, e)
        return False
    except (ValueError, TypeError) as e:
        logger.error("Error recording assembly %s: %s", part_number, e)
        return False


def record_assembly_disconnection(
    part_number: str,
    part_type: str,
    polarization: str,
    scan_time: str,
    connected_to: str,
    connected_to_type: str,
    connected_polarization: str,
    connected_scan_time: str,
    db_dir: Optional[str] = None,
) -> bool:
    """
    Record an assembly disconnection in the database.

    This is a convenience wrapper around record_assembly_connection that sets
    the connection_status to 'disconnected'.

    Parameters
    ----------
    part_number : str
        The part number being disconnected.
    part_type : str
        The type of the part being disconnected.
    polarization : str
        The polarization of the part being disconnected.
    scan_time : str
        The timestamp when the part was scanned (YYYY-MM-DD HH:MM:SS).
    connected_to : str
        The part number this part was connected to.
    connected_to_type : str
        The type of the connected part.
    connected_polarization : str
        The polarization of the connected part.
    connected_scan_time : str
        The timestamp when the disconnection was made (YYYY-MM-DD HH:MM:SS).
    db_dir : Optional[str]
        Custom database directory. If not provided, uses the project root's database directory.

    Returns
    -------
    bool
        True if the disconnection was recorded successfully, False otherwise.

    Examples
    --------
    >>> success = record_assembly_disconnection(
    ...     "ANT00001P1", "ANTENNA", "P1", "2024-01-01 10:00:00",
    ...     "LNA00001P1", "LNA", "P1", "2024-01-01 10:10:00"
    ... )
    >>> print(success)
    True
    """
    return record_assembly_connection(
        part_number,
        part_type,
        polarization,
        scan_time,
        connected_to,
        connected_to_type,
        connected_polarization,
        connected_scan_time,
        db_dir,
        connection_status="disconnected",
    )


def record_assembly_events(events: List[dict], db_dir: Optional[str] = None) -> bool:
    """Record several connection / disconnection events as one unit.

    Either every event is written or none is, so a workflow that has to
    disconnect one thing and connect another cannot be left half done.

    Parameters
    ----------
    events : list of dict
        Each with the keys ``part_number``, ``part_type``, ``polarization``,
        ``connected_to``, ``connected_to_type``, ``connected_polarization``,
        ``scan_time`` and ``connection_status`` ('connected' or 'disconnected').
    db_dir : str, optional
        Custom database directory for testing.

    Returns
    -------
    bool
        True if all events were recorded, False if none were.
    """
    if not events:
        return True
    try:
        init_assembled_db(db_dir)
        db_path = get_database_path("assembled_casm.db", db_dir)
        conn = sqlite3.connect(db_path)
        try:
            with conn:  # one transaction: commit on success, roll back on error
                conn.executemany(
                    """
                    INSERT INTO assembly
                    (part_number, part_type, polarization, scan_time,
                     connected_to, connected_to_type, connected_polarization,
                     connected_scan_time, connection_status, scanned_by)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    [
                        (
                            e["part_number"], e["part_type"], e["polarization"],
                            e["scan_time"], e["connected_to"], e["connected_to_type"],
                            e["connected_polarization"], e["scan_time"],
                            e["connection_status"], get_actor(),
                        )
                        for e in events
                    ],
                )
        finally:
            conn.close()
        for e in events:
            logger.info(
                "Recorded assembly %s: %s -> %s",
                e["connection_status"], e["part_number"], e["connected_to"],
            )
        return True
    except (sqlite3.Error, KeyError, TypeError) as e:
        logger.error("Error recording assembly events, nothing written: %s", e)
        return False


def get_current_connections(
    part_number: str, db_dir: Optional[str] = None, db_path: Optional[str] = None
) -> List[dict]:
    """Connections a part is in right now, in either direction.

    The assembly table is a log of connect / disconnect events. A pair of
    parts is connected when the latest event for that pair says so.

    Returns a list of dicts with ``part_number``, ``part_type``,
    ``polarization``, ``connected_to``, ``connected_to_type``,
    ``connected_polarization`` and ``scan_time``; empty on a database error.
    """
    try:
        if db_path is None:
            db_path = get_database_path("assembled_casm.db", db_dir)
        with sqlite3.connect(db_path) as conn:
            cursor = conn.cursor()
            cursor.execute(
                """
                WITH normalized_pairs AS (
                    SELECT 
                        CASE WHEN part_number < connected_to 
                            THEN part_number ELSE connected_to END as part1,
                        CASE WHEN part_number < connected_to 
                            THEN connected_to ELSE part_number END as part2,
                        part_number,
                        part_type,
                        polarization,
                        connected_to,
                        connected_to_type,
                        connected_polarization,
                        connection_status,
                        scan_time
                    FROM assembly
                    WHERE part_number = ? OR connected_to = ?
                ),
                latest_per_pair AS (
                    SELECT part1, part2, MAX(scan_time) as max_time
                    FROM normalized_pairs
                    GROUP BY part1, part2
                )
                SELECT np.part_number, np.part_type, np.polarization, 
                       np.connected_to, np.connected_to_type, np.connected_polarization,
                       np.scan_time
                FROM normalized_pairs np
                INNER JOIN latest_per_pair lpp
                    ON np.part1 = lpp.part1 
                    AND np.part2 = lpp.part2 
                    AND np.scan_time = lpp.max_time
                WHERE np.connection_status = 'connected'
                ORDER BY np.scan_time DESC
                """,
                (part_number, part_number),
            )
            rows = cursor.fetchall()
            return [
                {
                    "part_number": row[0],
                    "part_type": row[1],
                    "polarization": row[2],
                    "connected_to": row[3],
                    "connected_to_type": row[4],
                    "connected_polarization": row[5],
                    "scan_time": row[6],
                }
                for row in rows
            ]
    except sqlite3.Error as e:
        logger.error("Database error getting connections: %s", e)
        return []


def link_matching_long_coax(short_coax: str, db_dir: Optional[str] = None) -> Optional[str]:
    """Record short coax -> long coax for a cable pair, if it is not there yet.

    The short and the long coax of a chain carry the same number and
    polarization (CXS00153P1 always goes to CXL00153P1), so that connection
    does not need scanning: it is recorded whenever something is connected
    to the short coax.

    Nothing is recorded unless ``short_coax`` is a short coax whose matching
    long coax exists, and neither cable already has a connection on that
    side. Returns the long coax part number when a link was recorded,
    otherwise None.
    """
    from datetime import datetime

    from casman.parts.types import load_part_types

    ordered = [pair for _, pair in sorted(load_part_types().items())]   # (name, abbreviation)
    for (name, abbrev), (next_name, next_abbrev) in zip(ordered, ordered[1:]):
        if "COAX" in name.upper() and "COAX" in next_name.upper() and short_coax.startswith(abbrev):
            break
    else:
        return None
    long_coax = next_abbrev + short_coax[len(abbrev):]

    try:
        with sqlite3.connect(get_database_path("parts.db", db_dir)) as conn:
            rows = conn.execute(
                "SELECT part_number, polarization FROM parts WHERE part_number IN (?, ?)",
                (short_coax, long_coax),
            ).fetchall()
    except sqlite3.Error:
        return None
    polarization = dict(rows)
    if short_coax not in polarization or long_coax not in polarization:
        return None

    if any(c["part_number"] == short_coax for c in get_current_connections(short_coax, db_dir)):
        return None  # the short coax already goes somewhere
    if any(c["connected_to"] == long_coax for c in get_current_connections(long_coax, db_dir)):
        return None  # the long coax is already fed by something

    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    recorded = record_assembly_connection(
        part_number=short_coax,
        part_type=name,
        polarization=str(polarization[short_coax]),
        scan_time=now,
        connected_to=long_coax,
        connected_to_type=next_name,
        connected_polarization=str(polarization[long_coax]),
        connected_scan_time=now,
        db_dir=db_dir,
    )
    return long_coax if recorded else None

