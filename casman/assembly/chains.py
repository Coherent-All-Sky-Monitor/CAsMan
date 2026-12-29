"""
Assembly chains: which part feeds which, and the chains printed as text.
"""

import logging
from typing import Dict, List, Optional

from .data import get_assembly_connections

logger = logging.getLogger(__name__)


def build_connection_chains(db_dir: Optional[str] = None) -> Dict[str, List[str]]:
    """
    Build a dictionary mapping each part to the parts it is connected to.

    Examples
    --------
    >>> chains = build_connection_chains()
    >>> print(chains.get('ANT00001P1', []))
    ['LNA00001P1']
    """
    chains: Dict[str, List[str]] = {}
    for part_number, connected_to, _, _, _ in get_assembly_connections(db_dir):
        targets = chains.setdefault(part_number, [])
        if connected_to and connected_to not in targets:
            targets.append(connected_to)
    return chains


def chain_lines(chains: Dict[str, List[str]]) -> List[str]:
    """Every chain as one line of text, ``A ---> B ---> C``.

    A line starts at a part nothing feeds and follows the connections to a
    part that feeds nothing. Nothing recorded is left out:

    * a part that feeds two parts gives two lines, one per branch;
    * a part fed by two parts appears on both of their lines;
    * connections that run in a circle are printed once round, ending
      ``---> A (loop)``.

    Lines are in order of their starting part.
    """
    fed = {target for targets in chains.values() for target in targets}
    lines: List[str] = []
    seen = set()

    def follow(path: List[str]) -> None:
        seen.add(path[-1])
        targets = chains.get(path[-1], [])
        if not targets:
            lines.append(" ---> ".join(path))
        for target in targets:
            if target in path:      # back where we have been: a loop
                lines.append(" ---> ".join(path + [target]) + " (loop)")
            else:
                follow(path + [target])

    for start in sorted(part for part in chains if part not in fed):
        follow([start])
    for part in sorted(chains):     # what is left can only be loops with no start
        if part not in seen:
            follow([part])
    return lines


def print_assembly_chains(db_dir: Optional[str] = None) -> None:
    """
    Print all assembly chains, one per line.

    Examples
    --------
    >>> print_assembly_chains()
    Assembly Chains:
    ================
    ANT00001P1 ---> LNA00001P1 ---> CXS00001P1
    ANT00002P1 ---> LNA00002P1
    """
    chains = build_connection_chains(db_dir)
    if not chains:
        print("No assembly connections found.")
        return

    print("Assembly Chains:")
    print("=" * 88)
    for line in chain_lines(chains):
        print(line)
    print("-" * 88)
