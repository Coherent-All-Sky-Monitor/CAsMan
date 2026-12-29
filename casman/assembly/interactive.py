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
from casman.assembly.rules import check_connection, live_connections
from casman.config import get_config

logger = logging.getLogger(__name__)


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
    from casman.assembly.rules import is_snap_part

    if is_snap_part(part_number):
        return True, "SNAP", "N/A"  # SNAP parts don't have traditional polarization
    return False, "", ""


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

            # The same rules as the web scanner (casman.assembly.rules): both
            # parts exist, chain order, polarization, one connection out and in.
            problem = check_connection(first_part, connected_part)
            if problem:
                print(f"Error: {problem}")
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

                # What this part is connected to now (casman.assembly.rules)
                connections = [
                    (c["part_number"], c["part_type"], c["polarization"],
                     c["connected_to"], c["connected_to_type"], c["connected_polarization"],
                     c["scan_time"])
                    for c in live_connections((first_part,), db_path=db_path)
                ]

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
