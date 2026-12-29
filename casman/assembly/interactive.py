"""
Interactive assembly operations for CAsMan.

This module provides interactive command-line interfaces for scanning
and assembling parts.
"""

import logging
import re
import sqlite3
from datetime import datetime
from typing import List, Tuple

from casman.assembly.jumper import (
    cable_number_for_position,
    jumper_for_backboard_label,
    jumper_for_snap_port,
    pol_number,
)
from casman.config import get_config
from casman.parts.types import load_part_types

logger = logging.getLogger(__name__)

# Load part types from config to build connection chain
PART_TYPES = load_part_types()

# Build the valid connection chain sequence from config (ordered by key)
VALID_CONNECTION_CHAIN = [name for _, (name, _) in sorted(PART_TYPES.items())]

# Create mapping for valid next connections dynamically
VALID_NEXT_CONNECTIONS = {}
for i, part_type in enumerate(VALID_CONNECTION_CHAIN):
    if i < len(VALID_CONNECTION_CHAIN) - 1:
        VALID_NEXT_CONNECTIONS[part_type] = [VALID_CONNECTION_CHAIN[i + 1]]
    else:
        VALID_NEXT_CONNECTIONS[part_type] = []  # Terminal - no outgoing connections


def validate_connection_rules(
    first_part: str, first_type: str, connected_part: str, connected_type: str
) -> Tuple[bool, str]:
    """
    Validate that the connection follows the defined chain rules.

    Args:
        first_part (str): The part making the connection
        first_type (str): The type of the first part
        connected_part (str): The part being connected to
        connected_type (str): The type of the connected part

    Returns:
        tuple[bool, str]: (is_valid, error_message)
    """
    # Check if the connection sequence is valid
    valid_next = VALID_NEXT_CONNECTIONS.get(first_type, [])
    if connected_type not in valid_next:
        return (
            False,
            f"'{first_type}' can only connect to {', '.join(valid_next) if valid_next else 'no other parts'}, not '{connected_type}'",
        )

    return True, ""


def validate_chain_directionality(
    part_type: str, connection_direction: str
) -> Tuple[bool, str]:
    """
    Validate that parts follow proper chain directionality rules.

    Args:
        part_type (str): The type of the part (ANTENNA, LNA, etc.)
        connection_direction (str): Either 'outgoing' or 'incoming'

    Returns:
        tuple[bool, str]: (is_valid, error_message)
    """
    # First part type (ANTENNA) can only have outgoing connections
    if part_type == "ANTENNA" and connection_direction == "incoming":
        return (
            False,
            "ANTENNA parts can only make outgoing connections. They cannot receive incoming connections.",
        )

    # Final part type (SNAP) can only have incoming connections
    if part_type == "SNAP" and connection_direction == "outgoing":
        return (
            False,
            "SNAP parts can only receive incoming connections. They cannot make outgoing connections.",
        )

    return True, ""


def check_existing_connections(part_number: str) -> Tuple[bool, str, List]:
    """
    Check if a part already has existing connections to prevent duplicates/branches.

    Args:
        part_number (str): The part number to check

    Returns:
        tuple[bool, str, list]: (can_connect, error_message, existing_connections)
    """
    try:
        db_path = get_config("CASMAN_ASSEMBLED_DB", "database/assembled_casm.db")
        if db_path is None:
            raise ValueError("Database path for assembled_casm.db is not set.")

        conn = sqlite3.connect(db_path)
        c = conn.cursor()

        # Check outgoing connections (this part connects to others)
        c.execute(
            "SELECT connected_to, connected_to_type FROM assembly WHERE part_number = ? AND connection_status = 'connected'",
            (part_number,),
        )
        outgoing_connections = c.fetchall()

        # Check incoming connections (other parts connect to this part)
        c.execute(
            "SELECT part_number, part_type FROM assembly WHERE connected_to = ? AND connection_status = 'connected'",
            (part_number,),
        )
        incoming_connections = c.fetchall()

        conn.close()

        # Rules:
        # 1. Each part can only have ONE outgoing connection (no branching)
        # 2. Each part (including SNAP) can only have ONE incoming connection (no multiple inputs)

        if outgoing_connections:
            existing_target = outgoing_connections[0][0]
            return (
                False,
                f"Part {part_number} already connects to {existing_target}. Remove existing connection first.",
                outgoing_connections,
            )

        # ALL parts (including SNAP) can only have one incoming connection
        if incoming_connections:
            existing_source = incoming_connections[0][0]
            return (
                False,
                f"Part {part_number} already has an incoming connection from {existing_source}. Each part can only have one input.",
                incoming_connections,
            )

        return True, "", []

    except (sqlite3.Error, OSError, IOError, ValueError) as e:
        logger.error("Error checking existing connections for %s: %s", part_number, e)
        return False, f"Database error: {e}", []


def check_target_connections(connected_part: str) -> Tuple[bool, str]:
    """
    Check if the target part can accept a new connection.

    Args:
        connected_part (str): The part that will be connected to

    Returns:
        tuple[bool, str]: (can_accept, error_message)
    """
    try:
        db_path = get_config("CASMAN_ASSEMBLED_DB", "database/assembled_casm.db")
        if db_path is None:
            raise ValueError("Database path for assembled_casm.db is not set.")

        conn = sqlite3.connect(db_path)
        c = conn.cursor()

        # Check how many parts already connect to this target
        c.execute(
            "SELECT part_number FROM assembly WHERE connected_to = ?", (connected_part,)
        )
        incoming_parts = c.fetchall()
        conn.close()

        # ALL parts (including SNAP) can only have one incoming connection
        if incoming_parts:
            existing_source = incoming_parts[0][0]
            return (
                False,
                f"Part {connected_part} already has an incoming connection from {existing_source}. Each part can only have one input.",
            )

        return True, ""

    except (sqlite3.Error, OSError, IOError, ValueError) as e:
        logger.error("Error checking target connections for %s: %s", connected_part, e)
        return False, f"Database error: {e}"


def validate_part_in_database(part_number: str) -> Tuple[bool, str, str]:
    """
    Validate if a part exists in the parts database or SNAP mapping.

    Args:
        part_number (str): The part number to validate

    Returns:
        tuple[bool, str, str]: (is_valid, part_type, polarization)
    """
    try:
        # Check if this is a SNAP part
        if part_number.startswith("SNAP") and "_ADC" in part_number:
            return validate_snap_part(part_number)

        # For non-SNAP parts, check the regular parts database
        db_path = get_config("CASMAN_PARTS_DB", "database/parts.db")
        if db_path is None:
            raise ValueError("Database path for parts.db is not set.")

        conn = sqlite3.connect(db_path)
        c = conn.cursor()
        c.execute(
            "SELECT part_type, polarization FROM parts WHERE part_number = ?",
            (part_number,),
        )
        result = c.fetchone()
        conn.close()

        if result:
            part_type, polarization = result
            return True, part_type or "UNKNOWN", polarization or "X"
        else:
            return False, "", ""
    except (sqlite3.Error, OSError, IOError, ValueError) as e:
        logger.error("Error validating part %s: %s", part_number, e)
        return False, "", ""


def validate_snap_part(part_number: str) -> Tuple[bool, str, str]:
    """
    Validate a SNAP part format (SNAP<chassis><slot><port>).

    Args:
        part_number (str): The SNAP part number to validate (e.g., SNAP1A00)

    Returns:
        tuple[bool, str, str]: (is_valid, part_type, polarization)
    """
    try:
        import re

        # Format: SNAP<chassis 1-4><slot A-K><port 00-11>
        pattern = r"^SNAP[1-4][A-K](0[0-9]|1[01])$"

        if re.match(pattern, part_number):
            return True, "SNAP", "N/A"  # SNAP parts don't have traditional polarization
        else:
            return False, "", ""

    except Exception as e:
        logger.error("Error validating SNAP part %s: %s", part_number, e)
        return False, "", ""


def connection_conflict(first_part: str, connected_part: str) -> str:
    """Why ``first_part -> connected_part`` may not be recorded, or ''.

    Each part has at most one outgoing and one incoming connection. This
    looks at the connections that are live now (the latest event per pair),
    so a part that was disconnected is free again.
    """
    from . import connections

    for link in connections.get_current_connections(first_part):
        if link["part_number"] == first_part:
            if link["connected_to"] == connected_part:
                return f"{first_part} is already connected to {connected_part}."
            return (
                f"{first_part} is already connected to {link['connected_to']}. "
                "Disconnect it first (casman scan disconnect)."
            )
    for link in connections.get_current_connections(connected_part):
        if link["connected_to"] == connected_part and link["part_number"] != first_part:
            return (
                f"{connected_part} already has {link['part_number']} connected to it. "
                "Disconnect that first (casman scan disconnect)."
            )
    return ""


def _ask(prompt: str):
    """Read one answer; None means the user typed 'quit'."""
    answer = input(prompt).strip()
    return None if answer.lower() == "quit" else answer


def connect_backboard_interactive(backboard: str, polarization: str) -> bool:
    """Connect a backboard to its SNAP input by way of the jumper cable.

    The jumper cable between a backboard and the SNAP has no barcode, only a
    printed name at each end, and it fixes which SNAP input is used. So the
    two steps are asked for by those names:

    1. backboard -> jumper: the name on the backboard end (``N21,1A``)
    2. jumper -> SNAP: the name on the SNAP end (``A1``)

    The jumper is not stored; what is recorded is backboard -> SNAP input.
    A P1 backboard is only accepted on an "A" jumper and a P2 on a "B".

    Returns False if the user typed 'quit', True otherwise (whether or not a
    connection was recorded).
    """
    from . import connections

    backboard_pol = pol_number(polarization)
    current = connections.get_current_connections(backboard)

    onward = [c for c in current if c["part_number"] == backboard]
    if onward:
        print(
            f"Error: {backboard} is already connected to {onward[0]['connected_to']}. "
            "Disconnect it first (casman scan disconnect)."
        )
        return True

    feeding = [c for c in current if c["connected_to"] == backboard]
    if feeding:
        print(f"Long coax on this backboard: {feeding[0]['part_number']}")
    else:
        print("Note: no long coax is recorded on this backboard yet.")

    # Step 1: backboard -> jumper
    print("Step 1 of 2: backboard -> jumper cable")
    while True:
        label = _ask("Jumper name at the backboard end (e.g. N21,1A): ")
        if label is None:
            return False
        jumper = jumper_for_backboard_label(label)
        if jumper is None:
            print(
                f"'{label}' is not a jumper name. Expected plank, East column "
                "and A or B, like N21,1A or S3,4B (C0,2A for the center plank)."
            )
            continue
        if backboard_pol and jumper["pol"] != backboard_pol:
            print(
                f"Error: Polarization mismatch: {backboard} is P{backboard_pol}, which "
                f"takes {'an A' if backboard_pol == 1 else 'a B'} jumper, but "
                f"{jumper['backboard_end']} is {'an A' if jumper['pol'] == 1 else 'a B'} "
                f"(P{jumper['pol']}) jumper."
            )
            continue
        break

    grid_code = jumper["grid_code"]
    cable_number = cable_number_for_position(grid_code)
    print(
        f"  {backboard} -> jumper {jumper['backboard_end']} "
        f"({jumper['length_in']} in), grid position {grid_code} P{jumper['pol']}"
    )
    if feeding:
        digits = re.search(r"(\d+)P[12]$", feeding[0]["part_number"])
        if digits and cable_number and int(digits.group(1)) != cable_number:
            print(
                f"Error: {backboard} is fed by {feeding[0]['part_number']}, but "
                f"{grid_code} is cable number {cable_number}. The long coax and the "
                "jumper do not belong to the same position. Nothing recorded."
            )
            return True
    elif cable_number:
        print(f"  (the long coax for {grid_code} is cable number {cable_number})")

    # Step 2: jumper -> SNAP
    snap_part = jumper["snap_part"]
    chassis, slot, port = snap_part[4], snap_part[5], int(snap_part[6:])
    print("Step 2 of 2: jumper cable -> SNAP")
    print(
        f"  Jumper {jumper['backboard_end']} goes to SNAP chassis {chassis}, "
        f"slot {slot}, input {port + 1} (ADC {port})"
    )
    while True:
        far = _ask(f"Jumper name at the SNAP end (should read {jumper['snap_end']}): ")
        if far is None:
            return False
        if far.replace(" ", "").upper() == jumper["snap_end"]:
            break
        print(
            f"That does not match: the SNAP end of jumper {jumper['backboard_end']} "
            f"is labelled {jumper['snap_end']}. Check the cable."
        )

    occupied = [
        c for c in connections.get_current_connections(snap_part)
        if c["connected_to"] == snap_part and c["part_number"] != backboard
    ]
    if occupied:
        print(
            f"Error: {snap_part} already has {occupied[0]['part_number']} connected. "
            "Disconnect it first (casman scan disconnect). Nothing recorded."
        )
        return True

    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    try:
        success = connections.record_assembly_connection(
            part_number=backboard,
            part_type="BACBOARD",
            polarization=polarization,
            scan_time=now,
            connected_to=snap_part,
            connected_to_type="SNAP",
            connected_polarization="N/A",
            connected_scan_time=now,
        )
    except (sqlite3.Error, OSError, IOError) as e:
        logger.error("Error recording connection: %s", e)
        success = False
    if success:
        print(
            f"Connection recorded: {backboard} --> {snap_part} "
            f"(jumper {jumper['backboard_end']} -> {jumper['snap_end']})"
        )
    else:
        print("Failed to record connection to database")
    return True


def scan_and_assemble_interactive() -> None:
    """
    Interactive scanning and assembly function.

    Provides a command-line interface for scanning parts and recording
    their connections. Continues until the user types 'quit'.

    Returns
    -------
    None

    Examples
    --------
    >>> scan_and_assemble_interactive()  # doctest: +SKIP
    Interactive Assembly Scanner
    ============================
    Type 'quit' to exit.

    Scan first part: ANTP1-00001
    Scan connected part: LNA-P1-00001
    Connection recorded: ANTP1-00001 -> LNA-P1-00001

    Scan first part: quit
    Goodbye!
    """
    from casman.database.actor import command_line_actor, set_actor

    set_actor(command_line_actor())  # scans are recorded under this name
    print("Interactive Assembly Scanner")
    print("=" * 30)
    print("Type 'quit' to exit.")
    print()

    while True:
        try:
            # Get first part
            first_part = input("Scan first part: ").strip()
            if first_part.lower() == "quit":
                print("Goodbye!")
                break

            if not first_part:
                print("Please enter a part number.")
                continue

            # Validate first part in database
            is_valid_first, first_type, first_polarization = validate_part_in_database(
                first_part
            )
            if not is_valid_first:
                if first_part.startswith("SNAP"):
                    print(
                        f"Error: Invalid SNAP part format '{first_part}'. Expected format: SNAP<chassis><slot><port> (e.g., SNAP1A00)"
                    )
                else:
                    print(f"Error: Part '{first_part}' not found in parts database.")
                print("Please check the part number and try again.")
                continue

            print(f"Valid part: {first_part} ({first_type}, {first_polarization})")

            # A backboard goes to its SNAP input through a jumper cable. The
            # jumper fixes the input, so it is asked for by its printed names.
            if first_type == "BACBOARD":
                if not connect_backboard_interactive(first_part, first_polarization):
                    print("Goodbye!")
                    break
                print()
                continue

            connected_part = input("Scan connected part: ").strip()
            if connected_part.lower() == "quit":
                print("Goodbye!")
                break

            if not connected_part:
                print("Please enter a connected part number.")
                continue

            # Validate connected part in database
            is_valid_connected, connected_type, connected_polarization = (
                validate_part_in_database(connected_part)
            )
            if not is_valid_connected:
                if connected_part.startswith("SNAP"):
                    print(
                        f"Error: Invalid SNAP part format '{connected_part}'. Expected format: SNAP<chassis><slot><port> (e.g., SNAP1A00)"
                    )
                else:
                    print(
                        f"Error: Part '{connected_part}' not found in parts database."
                    )
                print("Please check the part number and try again.")
                continue

            print(
                f"Valid part: {connected_part} ({connected_type}, {connected_polarization})"
            )

            # Validate connection rules
            is_valid_rules, rules_error = validate_connection_rules(
                first_part, first_type, connected_part, connected_type
            )
            if not is_valid_rules:
                print(f"Error: {rules_error}")
                continue

            # The two ends of a connection must be the same polarization
            first_pol = pol_number(first_polarization)
            connected_pol = pol_number(connected_polarization)
            if first_pol and connected_pol and first_pol != connected_pol:
                print(
                    f"Error: Polarization mismatch: {first_part} is P{first_pol} "
                    f"but {connected_part} is P{connected_pol}."
                )
                continue

            # Validate chain directionality (first/final part restrictions)
            is_valid_outgoing, outgoing_error = validate_chain_directionality(
                first_type, "outgoing"
            )
            if not is_valid_outgoing:
                print(f"Error: {outgoing_error}")
                continue

            is_valid_incoming, incoming_error = validate_chain_directionality(
                connected_type, "incoming"
            )
            if not is_valid_incoming:
                print(f"Error: {incoming_error}")
                continue

            # A part feeds one part and is fed by one part. Refuse a second
            # connection on either end, judged on what is connected now.
            conflict = connection_conflict(first_part, connected_part)
            if conflict:
                print(f"Error: {conflict}")
                continue

            # Record the connection to the database
            try:
                from datetime import datetime

                from .connections import record_assembly_connection

                # Generate current timestamp
                current_time = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

                success = record_assembly_connection(
                    part_number=first_part,
                    part_type=first_type,
                    polarization=first_polarization,
                    scan_time=current_time,
                    connected_to=connected_part,
                    connected_to_type=connected_type,
                    connected_polarization=connected_polarization,
                    connected_scan_time=current_time,
                )

                if success:
                    print(f"Connection recorded: {first_part} --> {connected_part}")
                    # A short coax always runs to the long coax of the same number
                    from .connections import link_matching_long_coax

                    long_coax = link_matching_long_coax(connected_part)
                    if long_coax:
                        print(f"Also recorded: {connected_part} --> {long_coax} (same cable number)")
                else:
                    print("Failed to record connection to database")
                print()
            except ImportError as e:
                logger.error("Import error: %s", e)
                print(f"Error: Missing required module: {e}")
                print("Please try again.")
                print()
            except (sqlite3.Error, OSError, IOError) as e:
                logger.error("Error recording connection: %s", e)
                print(f"Error recording connection: {e}")
                print("Please try again.")
                print()

        except KeyboardInterrupt:
            print("\nGoodbye!")
            break
        except (OSError, IOError) as e:
            logger.error("Error in interactive scanning: %s", e)
            print(f"Error: {e}")
            print("Please try again.")


def scan_and_disassemble_interactive() -> None:
    """
    Interactive scanning and disassembly function.

    Provides a command-line interface for scanning parts and recording
    their disconnections. Continues until the user types 'quit'.

    Returns
    -------
    None

    Examples
    --------
    >>> scan_and_disassemble_interactive()  # doctest: +SKIP
    Interactive Disassembly Scanner
    ===============================
    Type 'quit' to exit.

    Scan first part: ANTP1-00001
    Scan disconnected part: LNA-P1-00001
    Disconnection recorded: ANTP1-00001 -X-> LNA-P1-00001

    Scan first part: quit
    Goodbye!
    """
    from casman.database.actor import command_line_actor, set_actor

    set_actor(command_line_actor())  # scans are recorded under this name
    print("Interactive Disassembly Scanner")
    print("=" * 32)
    print("Type 'quit' to exit.")
    print()

    while True:
        try:
            # Get first part
            first_part = input("Scan first part: ").strip()
            if first_part.lower() == "quit":
                print("Goodbye!")
                break

            if not first_part:
                print("Please enter a part number.")
                continue

            # For disconnection, we don't validate against parts database
            # We only check if there are existing connections to disconnect
            print(f"Looking for connections involving: {first_part}")

            # Check for existing connections
            try:
                db_path = get_config(
                    "CASMAN_ASSEMBLED_DB", "database/assembled_casm.db"
                )
                if db_path is None:
                    raise ValueError("Database path for assembled_casm.db is not set.")

                conn = sqlite3.connect(db_path)
                c = conn.cursor()

                # Get all connections for this part where latest status is 'connected'
                # Include part_type and polarization for the first_part
                c.execute(
                    """SELECT a.part_number, a.part_type, a.polarization, 
                              a.connected_to, a.connected_to_type, a.connected_polarization,
                              a.scan_time
                       FROM assembly a
                       INNER JOIN (
                           SELECT part_number, connected_to, MAX(scan_time) as max_time
                           FROM assembly
                           WHERE part_number = ? OR connected_to = ?
                           GROUP BY part_number, connected_to
                       ) latest
                       ON a.part_number = latest.part_number
                       AND a.connected_to = latest.connected_to
                       AND a.scan_time = latest.max_time
                       WHERE a.connection_status = 'connected'
                       AND (a.part_number = ? OR a.connected_to = ?)
                       ORDER BY a.scan_time DESC""",
                    (first_part, first_part, first_part, first_part),
                )
                connections = c.fetchall()
                conn.close()

                if not connections:
                    print(f"Error: Part '{first_part}' is not connected to anything.")
                    print("Cannot disconnect a part that has no connections.")
                    continue

                # Display connections and let user choose
                print(f"\nFound {len(connections)} connection(s) for {first_part}:")
                print("-" * 60)
                for idx, (
                    part_num,
                    part_type_db,
                    polarization_db,
                    connected,
                    conn_type,
                    conn_pol,
                    scan_time,
                ) in enumerate(connections, 1):
                    jumper = jumper_for_snap_port(connected)
                    if jumper:
                        # backboard -> jumper cable -> SNAP input (one recorded link)
                        print(
                            f"{idx}. {part_num} --> jumper {jumper['backboard_end']} -> "
                            f"{jumper['snap_end']} --> {connected} ({conn_type}) "
                            f"[Scanned: {scan_time}]"
                        )
                    else:
                        print(
                            f"{idx}. {part_num} --> {connected} ({conn_type}) [Scanned: {scan_time}]"
                        )
                print("-" * 60)

                try:
                    choice = input(
                        f"Select connection to disconnect (1-{len(connections)}) or 'quit': "
                    ).strip()
                    if choice.lower() == "quit":
                        print("Goodbye!")
                        break

                    choice_idx = int(choice) - 1
                    if not (0 <= choice_idx < len(connections)):
                        print(
                            f"Invalid selection. Please enter a number between 1 and {len(connections)}."
                        )
                        continue

                except ValueError:
                    print("Invalid input. Please enter a number.")
                    continue

                # Get the selected connection details
                selected_connection = connections[choice_idx]
                (
                    conn_part_num,
                    conn_part_type,
                    conn_part_pol,
                    conn_connected_to,
                    conn_connected_type,
                    conn_connected_pol,
                    _,
                ) = selected_connection

                # Determine which part is which: first_part should be source, other is target
                # The selected connection could have first_part as either source or target
                if conn_part_num == first_part:
                    # first_part is the source, connected_to is the target
                    first_type = conn_part_type
                    first_polarization = conn_part_pol
                    disconnected_part = conn_connected_to
                    disconnected_type = conn_connected_type
                    disconnected_polarization = conn_connected_pol
                else:
                    # first_part is the target, conn_part_num is the source
                    first_type = conn_connected_type
                    first_polarization = conn_connected_pol
                    disconnected_part = conn_part_num
                    disconnected_type = conn_part_type
                    disconnected_polarization = conn_part_pol

                print(f"Selected: {first_part} -X-> {disconnected_part}")

            except (sqlite3.Error, ValueError) as e:
                logger.error("Error checking connections: %s", e)
                print(f"Error checking connections: {e}")
                continue

            # Record the disconnection to the database
            try:
                from datetime import datetime

                from .connections import record_assembly_disconnection

                # Generate current timestamp
                current_time = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

                success = record_assembly_disconnection(
                    part_number=first_part,
                    part_type=first_type,
                    polarization=first_polarization,
                    scan_time=current_time,
                    connected_to=disconnected_part,
                    connected_to_type=disconnected_type,
                    connected_polarization=disconnected_polarization,
                    connected_scan_time=current_time,
                )

                if success:
                    print(
                        f"Disconnection recorded: {first_part} -X-> {disconnected_part}"
                    )
                else:
                    print("Failed to record disconnection to database")
                print()
            except ImportError as e:
                logger.error("Import error: %s", e)
                print(f"Error: Missing required module: {e}")
                print("Please try again.")
                print()
            except (sqlite3.Error, OSError, IOError) as e:
                logger.error("Error recording disconnection: %s", e)
                print(f"Error recording disconnection: {e}")
                print("Please try again.")
                print()

        except KeyboardInterrupt:
            print("\nGoodbye!")
            break
        except (OSError, IOError) as e:
            logger.error("Error in interactive scanning: %s", e)
            print(f"Error: {e}")
            print("Please try again.")


def main() -> None:
    """
    Main entry point for assembly scanning CLI.

    Provides interactive interface for assembly management operations.
    """
    print("CAsMan Assembly Management")
    print("=" * 25)
    print("1. Interactive scanning")
    print("2. Quit")

    while True:
        try:
            choice = input("\nSelect option (1-2): ").strip()

            if choice == "1":
                scan_and_assemble_interactive()
            elif choice == "2" or choice.lower() == "quit":
                print("Goodbye!")
                break
            else:
                print("Invalid option. Please select 1-2.")

        except KeyboardInterrupt:
            print("\nGoodbye!")
            break
        except Exception as e:
            print(f"Error: {e}")
            print("Please try again.")


if __name__ == "__main__":
    main()
