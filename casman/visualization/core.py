"""
The assembly chains as text, for ``casman visualize chains``.
"""

import logging
from typing import Dict, List, Optional, Tuple

from casman.assembly.chains import build_connection_chains, chain_lines

logger = logging.getLogger(__name__)


def format_ascii_chains(db_dir: Optional[str] = None) -> str:
    """
    Format assembly chains as ASCII text.

    Parameters
    ----------
    db_dir : str, optional
        Custom database directory. If not provided, uses the project root's database directory.

    Returns
    -------
    str
        Formatted ASCII representation of assembly chains.
    """
    chains = build_connection_chains(db_dir)

    if not chains:
        return "No assembly connections found."

    output_lines = []
    output_lines.append("CASM Assembly Connections:")
    output_lines.append("-" * 88)

    output_lines.extend(chain_lines(chains))

    output_lines.append("-" * 88)

    # Add duplicate connections information
    duplicates = get_duplicate_connections(db_dir)
    if duplicates:
        output_lines.append("")
        output_lines.append("DUPLICATE CONNECTIONS DETECTED:")
        output_lines.append("-" * 88)
        for part, entries in duplicates.items():
            output_lines.append(f"Part {part} has {len(entries)} database entries:")
            for i, (connected_to, scan_time, connected_scan_time) in enumerate(
                entries, 1
            ):
                output_lines.append(
                    f"  {i}. FRM: {scan_time}, NXT: {connected_scan_time}, connects to: {connected_to}"
                )
        output_lines.append("-" * 88)

    return "\n".join(output_lines)


def get_duplicate_connections(
    db_dir: Optional[str] = None,
) -> Dict[str, List[Tuple[str, str, str]]]:
    """
    Get information about duplicate connections in the database.

    Returns
    -------
    Dict[str, List[Tuple[str, str, str]]]
        Dictionary mapping part numbers to list of (connected_to, scan_time, connected_scan_time) tuples
        for parts that appear multiple times in the database.
    """
    from casman.assembly.rules import live_connections

    records = [
        (c["part_number"], c["connected_to"], c["scan_time"], c["connected_scan_time"])
        for c in sorted(live_connections(db_dir=db_dir), key=lambda c: (c["scan_time"] or "", c["id"]))
    ]

    # Group connections by part number
    part_connections: Dict[str, List[Tuple[str, str, str]]] = {}
    for part_number, connected_to, scan_time, connected_scan_time in records:
        if part_number not in part_connections:
            part_connections[part_number] = []
        part_connections[part_number].append(
            (connected_to or "None", scan_time or "None", connected_scan_time or "None")
        )

    # Return only parts with duplicates
    duplicates = {}
    for part_number, entries in part_connections.items():
        if len(entries) > 1:
            duplicates[part_number] = entries

    return duplicates
