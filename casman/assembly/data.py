"""
Assembly data retrieval and statistics functionality.

This module handles querying assembly connection data and generating
statistics from the assembled database.
"""

from typing import List, Optional, Tuple


def get_assembly_connections(
    db_dir: Optional[str] = None,
) -> List[Tuple[str, Optional[str], str, Optional[str], Optional[str]]]:
    """
    Get all assembly connections from the database.

    Only returns connections where the most recent status between any two parts
    (checking both directions) is 'connected'. This ensures disconnected pairs
    are properly filtered out even if only one direction was recorded.

    Parameters
    ----------
    db_dir : str, optional
        Custom database directory. If not provided, uses the project root's database directory.

    Returns
    -------
    List[Tuple[str, Optional[str], str, Optional[str], Optional[str]]]
        List of (part_number, connected_to, scan_time, part_type, polarization) tuples.

    Examples
    --------
    >>> connections = get_assembly_connections()
    >>> for part, connected, time, ptype, pol in connections:
    ...     print(f"{part} -> {connected} at {time}")
    ANTP1-00001 -> LNA-P1-00001 at 2024-01-01 10:00:00
    """
    from casman.assembly.rules import live_connections

    links = sorted(live_connections(db_dir=db_dir), key=lambda c: (c["scan_time"] or "", c["id"]))
    return [
        (c["part_number"], c["connected_to"], c["scan_time"], c["part_type"], c["polarization"])
        for c in links
    ]
