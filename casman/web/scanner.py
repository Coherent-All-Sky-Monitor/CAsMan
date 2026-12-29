"""
Scanner Blueprint for CAsMan Web Application

Provides web interface for scanning, connecting, and disconnecting parts.
"""

import logging
import os
import re
import sqlite3
from datetime import datetime
from typing import Dict, List, Optional, Tuple

from flask import Blueprint, jsonify, render_template, request

from casman.assembly.connections import (
    get_current_connections,
    link_matching_long_coax,
    record_assembly_connection,
    record_assembly_disconnection,
    record_assembly_events,
)
from casman.assembly.jumper import (
    cable_number_for_position,
    jumper_for_snap_port,
    pol_number,
    snap_port_for_position,
)
from casman.database.actor import actor_from_headers, get_actor, set_actor
from casman.database.connection import get_database_path
from casman.database.operations import add_part_note, get_part_notes
from casman.database.antenna_positions import (
    assign_antenna_position,
    get_antenna_at_position,
    get_antenna_position,
)
from casman.antenna.grid import (
    load_core_layout,
    load_array_layout,
    parse_grid_code,
)
from casman.config import get_config
from casman.parts.types import load_part_types

logger = logging.getLogger(__name__)

# Load part types
PART_TYPES = load_part_types()
ALL_PART_TYPES: List[str] = [name for _, (name, _) in sorted(PART_TYPES.items())]

# Create scanner blueprint
scanner_bp = Blueprint(
    "scanner",
    __name__,
    url_prefix="/scanner",
    template_folder=os.path.join(
        os.path.dirname(__file__), "..", "templates", "scanner"
    ),
)


# ============================================================================
# HELPER FUNCTIONS
# ============================================================================


def get_part_details(part_number: str) -> Optional[Tuple[str, str]]:
    """Get part details from the database."""
    try:
        db_path = get_database_path("parts.db", None)
        with sqlite3.connect(db_path) as conn:
            cursor = conn.cursor()
            cursor.execute(
                "SELECT part_type, polarization FROM parts WHERE part_number = ?",
                (part_number,),
            )
            result = cursor.fetchone()
            if result:
                return result
    except sqlite3.Error as e:
        logger.error("Database error getting part details: %s", e)
    return None


def validate_snap_part(part_number: str) -> bool:
    """Validate SNAP part number format (SNAP<chassis><slot><port>)."""
    import re

    # Format: SNAP<chassis 1-4><slot A-K><port 00-11>
    pattern = r"^SNAP[1-4][A-K](0[0-9]|1[01])$"
    return bool(re.match(pattern, part_number))


def validate_connection_sequence(first_type: str, second_type: str) -> Tuple[bool, str]:
    """Validate that connection follows the proper chain sequence."""
    # Build valid chain from config (sorted by key order)
    VALID_CHAIN = [name for _, (name, _) in sorted(PART_TYPES.items())]

    try:
        first_idx = VALID_CHAIN.index(first_type)
        second_idx = VALID_CHAIN.index(second_type)

        # Second part must be exactly the next in chain
        if second_idx != first_idx + 1:
            valid_next = (
                VALID_CHAIN[first_idx + 1]
                if first_idx < len(VALID_CHAIN) - 1
                else "none"
            )
            return (
                False,
                f"{first_type} can only connect to {valid_next}, not {second_type}",
            )

        return True, ""
    except ValueError:
        return False, f"Invalid part type in connection: {first_type} or {second_type}"


def format_snap_part(chassis: int, slot: str, port: int) -> str:
    """Format SNAP part number from chassis, slot, and port.

    Args:
        chassis: Chassis number (1-4)
        slot: SNAP slot letter (A-K)
        port: Port number (0-11)

    Returns:
        Formatted SNAP part number (e.g., SNAP1A00)
    """
    return f"SNAP{chassis}{slot}{str(port).zfill(2)}"


def snap_polarization_error(part_number: str, polarization, snap_part: str) -> Optional[str]:
    """Why a part of this polarization may not plug into this SNAP input, or None.

    Even ADC ports (0, 2, ...) are the P1 / "A" inputs and odd ports the
    P2 / "B" inputs. A P1 part must never be recorded on a P2 input or the
    reverse.
    """
    pol = pol_number(polarization)
    match = re.match(r"^SNAP[1-4][A-K](\d{2})$", str(snap_part))
    if pol is None or not match:
        return None
    port = int(match.group(1))
    input_pol = port % 2 + 1
    if input_pol != pol:
        return (
            f"Polarization mismatch: {part_number} is P{pol} but {snap_part} "
            f"(ADC {port}) is a P{input_pol} input. P1 parts use even ADC ports "
            f"(A inputs), P2 parts use odd ADC ports (B inputs)."
        )
    return None


def plan_backboard_connection(part_number: str, grid_code: str, pol_letter: str) -> Dict:
    """Work out everything that connecting a backboard at a grid position involves.

    The position and polarization fix the long coax feeding the backboard,
    the jumper cable and the SNAP input, so nothing else has to be chosen.

    Returns a dict with ``success``. On success it also carries the backboard,
    long coax, jumper and SNAP input, the ``connects`` still to be recorded
    and the ``disconnects`` (existing connections in the way) that have to be
    undone first.
    """
    sorted_types = [name for _, (name, _) in sorted(PART_TYPES.items())]
    abbrev = {name: ab for _, (name, ab) in PART_TYPES.items()}
    backboard_type = sorted_types[-2]
    coax_type = sorted_types[-3]

    part_number = (part_number or "").strip().upper()
    grid_code = (grid_code or "").strip().upper()
    details = get_part_details(part_number)
    if not details:
        return {"success": False, "error": f"Part {part_number} not found in database"}
    part_type, part_pol = details
    if part_type != backboard_type:
        return {"success": False, "error": f"{part_number} is a {part_type}, not a {backboard_type}"}

    chosen = pol_number(pol_letter)
    actual = pol_number(part_pol)
    if chosen is None:
        return {"success": False, "error": "Choose input A (P1) or B (P2)"}
    if chosen != actual:
        letters = {1: "A", 2: "B"}
        return {
            "success": False,
            "error": (
                f"Polarization mismatch: {part_number} is P{actual}, which goes to "
                f"{'an A' if actual == 1 else 'a B'} input, but {letters[chosen]} was selected."
            ),
        }

    snap = snap_port_for_position(grid_code, chosen)
    if not snap:
        return {"success": False, "error": f"No SNAP input is defined for {grid_code}"}
    snap_part = snap["snap_part"]
    jumper = jumper_for_snap_port(snap_part)

    cable_number = cable_number_for_position(grid_code)
    coax_part = f"{abbrev[coax_type]}{cable_number:05d}P{chosen}"
    coax_known = get_part_details(coax_part) is not None

    wanted = [(part_number, snap_part, backboard_type, "SNAP")]
    if coax_known:
        wanted.insert(0, (coax_part, part_number, coax_type, backboard_type))

    def link_key(conn: Dict) -> Tuple[str, str]:
        return (conn["part_number"], conn["connected_to"])

    current: Dict[Tuple[str, str], Dict] = {}
    for part in (part_number, snap_part, coax_part):
        for conn in get_existing_connections(part):
            current[link_key(conn)] = conn

    wanted_keys = {(a, b) for a, b, _, _ in wanted}
    disconnects = []
    for (source, dest), conn in current.items():
        if (source, dest) in wanted_keys:
            continue
        clashes = (
            dest == snap_part                 # another part is on this SNAP input
            or source == part_number          # the backboard is on another SNAP input
            or dest == part_number            # another cable feeds this backboard
            or source == coax_part            # this long coax feeds another backboard
        )
        if clashes:
            disconnects.append({
                "part_number": source,
                "part_type": conn["part_type"],
                "polarization": conn["polarization"],
                "connected_to": dest,
                "connected_to_type": conn["connected_to_type"],
                "connected_polarization": conn["connected_polarization"],
            })

    pol_text = str(chosen)
    connects = []
    for source, dest, source_type, dest_type in wanted:
        if (source, dest) in current:
            continue
        connects.append({
            "part_number": source,
            "part_type": source_type,
            "polarization": pol_text,
            "connected_to": dest,
            "connected_to_type": dest_type,
            "connected_polarization": "N/A" if dest_type == "SNAP" else pol_text,
        })

    return {
        "success": True,
        "backboard": part_number,
        "polarization": chosen,
        "grid_code": grid_code,
        "long_coax": coax_part,
        "long_coax_known": coax_known,
        "jumper": jumper,
        "snap_part": snap_part,
        "chassis": snap["chassis"],
        "slot": snap["slot"],
        "port": snap["port"],
        "connects": connects,
        "disconnects": disconnects,
        "nothing_to_do": not connects and not disconnects,
    }


def get_existing_connections(part_number: str) -> List[Dict]:
    """Get all existing connections for a part where latest status is 'connected'.

    A connection into a SNAP input also carries ``jumper``: the jumper cable
    on that input (see :mod:`casman.assembly.jumper`).
    """
    connections = get_current_connections(
        part_number, db_path=get_database_path("assembled_casm.db", None)
    )
    for conn in connections:
        if str(conn["connected_to"]).startswith("SNAP"):
            conn["jumper"] = jumper_for_snap_port(conn["connected_to"])
    return connections


# ============================================================================
# ROUTES
# ============================================================================


@scanner_bp.before_request
def _note_who_is_signed_in():
    """Remember the signed-in person, so what they record carries their name."""
    set_actor(actor_from_headers(request.headers))


@scanner_bp.route("/api/whoami", methods=["GET"])
def whoami():
    """The name scans will be recorded under (None when not signed in)."""
    return jsonify({"success": True, "user": get_actor()})


@scanner_bp.route("/")
def scanner_index():
    """Render the scanner interface."""
    # Build connection chain (part type -> next part type)
    sorted_types = [name for _, (name, _) in sorted(PART_TYPES.items())]
    connection_chain = {
        sorted_types[i]: sorted_types[i + 1] for i in range(len(sorted_types) - 1)
    }

    # Build prefix mapping (part type -> abbreviation)
    part_prefixes = {name: abbrev for _, (name, abbrev) in PART_TYPES.items()}

    # Identify coax types (contain 'COAX' in name) and terminal type (last in chain)
    coax_types = [name for name in sorted_types if "COAX" in name.upper()]
    terminal_type = sorted_types[-1] if sorted_types else None

    return render_template(
        "scanner.html",
        part_types=ALL_PART_TYPES,
        all_part_types=ALL_PART_TYPES,
        connection_chain=connection_chain,
        part_prefixes=part_prefixes,
        coax_types=coax_types,
        terminal_type=terminal_type,
    )


@scanner_bp.route("/api/validate-part", methods=["POST"])
def validate_part():
    """Validate a scanned or entered part number and return existing connections."""
    data = request.json
    part_number = data.get("part_number", "").strip()

    if not part_number:
        return jsonify({"success": False, "error": "Part number is required"})

    # Get existing connections for this part
    existing = get_existing_connections(part_number)
    logger.info(
        "Validating part %s, found %d active connections", part_number, len(existing)
    )

    if part_number.startswith("SNAP"):
        if validate_snap_part(part_number):
            return jsonify(
                {
                    "success": True,
                    "part_type": "SNAP",
                    "polarization": "N/A",
                    "part_number": part_number,
                    "existing_connections": existing,
                }
            )
        else:
            return jsonify(
                {
                    "success": False,
                    "error": "Invalid SNAP format. Expected SNAP<chassis 1-4><slot A-K><port 00-11>",
                }
            )

    part_details = get_part_details(part_number)
    if part_details:
        part_type, polarization = part_details
        logger.info("Valid part: %s (%s, pol=%s)", part_number, part_type, polarization)
        return jsonify(
            {
                "success": True,
                "part_type": part_type,
                "polarization": polarization,
                "part_number": part_number,
                "existing_connections": existing,
            }
        )
    else:
        logger.warning("Part validation failed: %s not found in database", part_number)
        return jsonify(
            {"success": False, "error": f"Part {part_number} not found in database"}
        )


@scanner_bp.route("/api/get-connections", methods=["POST"])
def get_connections():
    """Get all active connections for a part."""
    data = request.json
    part_number = data.get("part_number", "").strip()

    if not part_number:
        return jsonify({"success": False, "error": "Part number is required"})

    connections = get_existing_connections(part_number)

    return jsonify(
        {"success": True, "connections": connections, "count": len(connections)}
    )


@scanner_bp.route("/api/check-snap-ports", methods=["POST"])
def check_snap_ports():
    """Check which SNAP ports are already connected for a given chassis and slot."""
    data = request.json
    chassis = data.get("chassis")
    slot = data.get("slot", "").strip().upper()

    if not chassis or not slot:
        return jsonify({"success": False, "error": "Chassis and slot are required"})

    # Check all 12 ports (0-11) for this chassis/slot combination
    occupied_ports = {}
    for port in range(12):
        snap_part = format_snap_part(chassis, slot, port)
        existing = get_existing_connections(snap_part)

        if existing:
            # Find what BACBOARD is connected
            connected_bacboard = None
            for conn in existing:
                if conn["part_number"] != snap_part:
                    connected_bacboard = conn["part_number"]
                    break
                elif conn["connected_to"] != snap_part:
                    connected_bacboard = conn["connected_to"]
                    break

            occupied_ports[port] = {
                "snap_part": snap_part,
                "connected_to": connected_bacboard or "unknown",
            }

    return jsonify({"success": True, "occupied_ports": occupied_ports})


@scanner_bp.route("/api/format-snap", methods=["POST"])
def format_snap_part_route():
    """Format SNAP part number from chassis, slot, and port."""
    data = request.json
    chassis = data.get("chassis")
    slot = data.get("slot", "").strip().upper()
    port = data.get("port")
    action = data.get("action", "connect")  # Default to connect mode

    if not chassis or not slot or port is None:
        return jsonify(
            {"success": False, "error": "Chassis, slot, and port are required"}
        )

    # Validate chassis (1-4)
    try:
        chassis = int(chassis)
        if chassis < 1 or chassis > 4:
            return jsonify(
                {"success": False, "error": "Chassis must be between 1 and 4"}
            )
    except ValueError:
        return jsonify({"success": False, "error": "Invalid chassis number"})

    # Validate slot (A-K)
    if slot not in ["A", "B", "C", "D", "E", "F", "G", "H", "I", "J", "K"]:
        return jsonify({"success": False, "error": "Slot must be A through K"})

    # Validate port (0-11)
    try:
        port = int(port)
        if port < 0 or port > 11:
            return jsonify({"success": False, "error": "Port must be between 0 and 11"})
    except ValueError:
        return jsonify({"success": False, "error": "Invalid port number"})

    # Format SNAP part number
    snap_part = format_snap_part(chassis, slot, port)

    # Check if this SNAP port already has a connection
    # In disconnect mode, we want to show what's connected (not an error)
    # In connect mode, we want to prevent duplicate connections
    existing = get_existing_connections(snap_part)
    if existing:
        # Find the BACBOARD connected to this SNAP port
        connected_bacboard = None
        for conn in existing:
            if conn["part_number"] != snap_part:
                connected_bacboard = conn["part_number"]
            elif conn["connected_to"] != snap_part:
                connected_bacboard = conn["connected_to"]

        # In connect mode, existing connection is an error
        # In disconnect mode, existing connection is expected
        if action == "connect":
            return jsonify(
                {
                    "success": False,
                    "error": f"Port already connected to {connected_bacboard if connected_bacboard else 'another part'}",
                    "snap_part": snap_part,
                    "connected_to": connected_bacboard,
                }
            )
        # In disconnect mode, return success with connection info
        else:
            return jsonify(
                {
                    "success": True,
                    "snap_part": snap_part,
                    "part_type": "SNAP",
                    "polarization": "N/A",
                    "connected_to": connected_bacboard,
                }
            )

    return jsonify(
        {
            "success": True,
            "snap_part": snap_part,
            "part_type": "SNAP",
            "polarization": "N/A",
        }
    )


@scanner_bp.route("/api/record-connection", methods=["POST"])
def record_connection():
    """Record a new connection between two parts, preventing duplicates."""
    data = request.json

    try:
        part_number = data["part_number"]
        part_type = data["part_type"]
        polarization = data["polarization"]
        connected_to = data["connected_to"]
        connected_to_type = data["connected_to_type"]
        connected_polarization = data["connected_polarization"]

        # Validate polarization match (SNAP excluded as it's N/A)
        if part_type != "SNAP" and connected_to_type != "SNAP":
            if polarization != connected_polarization:
                return jsonify(
                    {
                        "success": False,
                        "error": f"Polarization mismatch: {part_type} is P{polarization} but {connected_to_type} is P{connected_polarization}. Parts must have matching polarization.",
                    }
                )

        # SNAP inputs are polarization-specific: even ADC ports carry P1
        # ("A" inputs), odd ADC ports carry P2 ("B" inputs).
        if connected_to_type == "SNAP":
            snap_error = snap_polarization_error(part_number, polarization, connected_to)
            if snap_error:
                return jsonify({"success": False, "error": snap_error})

        # Validate connection sequence (e.g., BACBOARD must connect to SNAP)
        is_valid_seq, seq_error = validate_connection_sequence(
            part_type, connected_to_type
        )
        if not is_valid_seq:
            return jsonify({"success": False, "error": seq_error})

        # Check if this exact connection already exists
        existing = get_existing_connections(part_number)
        for conn in existing:
            # Check if part_number is already connected to this specific part
            if (
                conn["part_number"] == part_number
                and conn["connected_to"] == connected_to
            ):
                return jsonify(
                    {
                        "success": False,
                        "error": f"{part_number} is already connected to {connected_to}",
                    }
                )
            # Check if the connected_to part is already connected to part_number (reverse)
            if (
                conn["part_number"] == connected_to
                and conn["connected_to"] == part_number
            ):
                return jsonify(
                    {
                        "success": False,
                        "error": f"{connected_to} is already connected to {part_number}",
                    }
                )

        current_time = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        success = record_assembly_connection(
            part_number=data["part_number"],
            part_type=data["part_type"],
            polarization=data["polarization"],
            scan_time=current_time,
            connected_to=data["connected_to"],
            connected_to_type=data["connected_to_type"],
            connected_polarization=data["connected_polarization"],
            connected_scan_time=current_time,
        )

        if success:
            logger.info(
                "Connection recorded: %s → %s",
                data["part_number"],
                data["connected_to"],
            )
            message = f"Successfully connected {data['part_number']} → {data['connected_to']}"
            # A short coax always runs to the long coax of the same number,
            # so that link is recorded with it instead of being scanned.
            long_coax = link_matching_long_coax(data["connected_to"])
            if long_coax:
                message += f". Also recorded {data['connected_to']} → {long_coax} (same cable number)"
            return jsonify({"success": True, "message": message, "also_connected": long_coax})
        else:
            logger.error(
                "Failed to record connection: %s → %s",
                data["part_number"],
                data["connected_to"],
            )
            return jsonify({"success": False, "error": "Failed to record connection"})

    except Exception as e:
        logger.error("Error recording connection: %s", e)
        return jsonify({"success": False, "error": str(e)})


@scanner_bp.route("/api/record-disconnection", methods=["POST"])
def record_disconnection():
    """Record a disconnection between two parts."""
    data = request.json

    try:
        current_time = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        success = record_assembly_disconnection(
            part_number=data["part_number"],
            part_type=data["part_type"],
            polarization=data["polarization"],
            scan_time=current_time,
            connected_to=data["connected_to"],
            connected_to_type=data["connected_to_type"],
            connected_polarization=data["connected_polarization"],
            connected_scan_time=current_time,
        )

        if success:
            logger.info(
                "Disconnection recorded: %s -X-> %s",
                data["part_number"],
                data["connected_to"],
            )
            return jsonify(
                {
                    "success": True,
                    "message": f"Successfully disconnected {data['part_number']} -X-> {data['connected_to']}",
                }
            )
        else:
            logger.error(
                "Failed to record disconnection: %s -X-> %s",
                data["part_number"],
                data["connected_to"],
            )
            return jsonify(
                {"success": False, "error": "Failed to record disconnection"}
            )

    except Exception as e:
        logger.error("Error recording disconnection: %s", e)
        return jsonify({"success": False, "error": str(e)})


def _link_fields(conn: Dict) -> Dict:
    """The fields of a live connection that an event row needs."""
    return {
        key: conn[key]
        for key in ("part_number", "part_type", "polarization",
                    "connected_to", "connected_to_type", "connected_polarization")
    }


@scanner_bp.route("/api/remove-part", methods=["POST"])
def remove_part():
    """Disconnect a part from everything it is connected to, as one unit.

    Either every connection is disconnected or, if recording fails, none is.
    """
    data = request.json or {}
    part_number = (data.get("part_number") or "").strip().upper()
    if not part_number:
        return jsonify({"success": False, "error": "Part number is required"})

    links = get_existing_connections(part_number)
    if not links:
        return jsonify({"success": True, "part_number": part_number, "disconnected": [],
                        "message": f"{part_number} has no active connections. Nothing was changed."})

    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    events = [dict(_link_fields(c), scan_time=now, connection_status="disconnected") for c in links]
    if not record_assembly_events(events):
        return jsonify({"success": False, "error": "Failed to record the removal. Nothing was changed."})

    logger.info("Removed %s: %d connection(s) disconnected", part_number, len(events))
    return jsonify({
        "success": True,
        "part_number": part_number,
        "disconnected": [{"part_number": e["part_number"], "connected_to": e["connected_to"]} for e in events],
        "message": f"Disconnected {len(events)} connection(s) of {part_number}",
    })


@scanner_bp.route("/api/replace-part", methods=["POST"])
def replace_part():
    """Put a new part in an old part's place, as one unit.

    The old part is disconnected from everything and the new part is
    connected to the same parts. All of it is recorded together: if anything
    cannot be recorded, nothing changes, so a part is never left half moved.
    An optional ``note`` is added to both parts afterwards.
    """
    data = request.json or {}
    old_part = (data.get("old_part") or "").strip().upper()
    new_part = (data.get("new_part") or "").strip().upper()
    note = (data.get("note") or "").strip()

    if not old_part or not new_part:
        return jsonify({"success": False, "error": "Both the old and the new part number are required"})
    if old_part == new_part:
        return jsonify({"success": False, "error": "New part must be different from old part"})
    old_details, new_details = get_part_details(old_part), get_part_details(new_part)
    if not old_details:
        return jsonify({"success": False, "error": f"Part {old_part} not found in database"})
    if not new_details:
        return jsonify({"success": False, "error": f"Part {new_part} not found in database"})
    if new_details[0] != old_details[0]:
        return jsonify({"success": False, "error": f"New part must be same type ({old_details[0]}) as old part"})
    if pol_number(new_details[1]) != pol_number(old_details[1]):
        return jsonify({"success": False,
                        "error": f"New part must have same polarization (P{pol_number(old_details[1])}) as old part"})

    links = get_existing_connections(old_part)
    if not links:
        return jsonify({"success": False, "error": f"{old_part} has no active connections to hand over"})
    in_use = get_existing_connections(new_part)
    if in_use:
        other = in_use[0]["connected_to"] if in_use[0]["part_number"] == new_part else in_use[0]["part_number"]
        return jsonify({"success": False,
                        "error": f"{new_part} is already connected to {other}. Cannot use as replacement."})

    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    events, transferred = [], []
    for conn in links:
        fields = _link_fields(conn)
        events.append(dict(fields, scan_time=now, connection_status="disconnected"))
        moved = dict(fields)
        if moved["part_number"] == old_part:
            moved["part_number"] = new_part
        else:
            moved["connected_to"] = new_part
        if moved["connected_to"].startswith("SNAP"):
            problem = snap_polarization_error(moved["part_number"], moved["polarization"], moved["connected_to"])
            if problem:
                return jsonify({"success": False, "error": problem})
        transferred.append({"part_number": moved["part_number"], "connected_to": moved["connected_to"]})
        events.append(dict(moved, scan_time=now, connection_status="connected"))

    if not record_assembly_events(events):
        return jsonify({"success": False, "error": "Failed to record the replacement. Nothing was changed."})

    notes_added = []
    if note:
        for part, text in ((old_part, f"Replaced by {new_part}: {note}"), (new_part, f"Replacing {old_part}: {note}")):
            try:
                if add_part_note(part, text):
                    notes_added.append(part)
            except Exception as e:  # the replacement itself is already recorded
                logger.error("Replacement recorded but note on %s failed: %s", part, e)

    logger.info("Replaced %s with %s: %d connection(s) transferred", old_part, new_part, len(transferred))
    return jsonify({
        "success": True,
        "old_part": old_part,
        "new_part": new_part,
        "transferred": transferred,
        "notes_added": notes_added,
        "note_failed": bool(note) and len(notes_added) < 2,
        "message": f"{old_part} has been replaced with {new_part}",
    })


@scanner_bp.route("/api/backboard-plan", methods=["POST"])
def backboard_plan():
    """Preview connecting a backboard at a grid position (nothing is recorded)."""
    data = request.json or {}
    return jsonify(
        plan_backboard_connection(
            data.get("part_number", ""), data.get("grid_code", ""), data.get("pol", "")
        )
    )


@scanner_bp.route("/api/connect-backboard", methods=["POST"])
def connect_backboard():
    """Connect a backboard at a grid position.

    Records long coax -> backboard and backboard -> SNAP input. Connections in
    the way are only undone when ``replace`` is true, and then everything is
    written as one unit.
    """
    data = request.json or {}
    plan = plan_backboard_connection(
        data.get("part_number", ""), data.get("grid_code", ""), data.get("pol", "")
    )
    if not plan["success"]:
        return jsonify(plan)
    if plan["nothing_to_do"]:
        return jsonify(dict(plan, message=f"{plan['backboard']} is already connected at {plan['grid_code']}"))
    if plan["disconnects"] and not data.get("replace"):
        return jsonify(dict(plan, success=False, needs_replace=True,
                            error="Other connections are in the way. Confirm to replace them."))

    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    events = [dict(e, scan_time=now, connection_status="disconnected") for e in plan["disconnects"]]
    events += [dict(e, scan_time=now, connection_status="connected") for e in plan["connects"]]
    if not record_assembly_events(events):
        return jsonify({"success": False, "error": "Failed to record the connection. Nothing was changed."})

    jumper = plan["jumper"]
    logger.info(
        "Backboard %s connected at %s -> %s (jumper %s)",
        plan["backboard"], plan["grid_code"], plan["snap_part"],
        jumper["backboard_end"] if jumper else "?",
    )
    return jsonify(dict(
        plan,
        message=(
            f"Connected {plan['backboard']} at {plan['grid_code']}: "
            f"jumper {jumper['backboard_end']} to SNAP chassis {plan['chassis']} "
            f"slot {plan['slot']} ADC {plan['port']}"
        ),
    ))


@scanner_bp.route("/api/add-parts", methods=["POST"])
def add_parts():
    """Add new part numbers for a given part type."""
    data = request.json
    part_type = data.get("part_type", "").strip()
    count = data.get("count")
    polarization = data.get("polarization", "").strip()

    if not part_type:
        return jsonify({"success": False, "error": "Part type is required"})

    if not count or count <= 0:
        return jsonify({"success": False, "error": "Count must be greater than 0"})

    if polarization not in ["1", "2"]:
        return jsonify({"success": False, "error": "Polarization must be 1 or 2"})

    try:
        from casman.parts.generation import generate_part_numbers

        new_parts = generate_part_numbers(part_type, count, polarization)

        logger.info(
            "Created %d new %s parts with polarization %s",
            len(new_parts),
            part_type,
            polarization,
        )

        return jsonify(
            {
                "success": True,
                "parts": new_parts,
                "count": len(new_parts),
                "part_type": part_type,
                "polarization": polarization,
            }
        )

    except Exception as e:
        logger.error("Error creating parts: %s", e)
        return jsonify({"success": False, "error": str(e)})


@scanner_bp.route("/api/part-history", methods=["POST"])
def get_part_history():
    """Get complete connection/disconnection history and notes for a part."""
    data = request.json
    part_number = data.get("part_number", "").strip()

    if not part_number:
        return jsonify({"success": False, "error": "Part number is required"})

    try:
        db_path = get_database_path("assembled_casm.db", None)
        with sqlite3.connect(db_path) as conn:
            cursor = conn.cursor()

            # Get all records where this part appears, deduplicated by normalized pairs
            # This prevents showing duplicate entries for bidirectional connections
            cursor.execute(
                """
                WITH normalized AS (
                    SELECT 
                        id,
                        part_number,
                        part_type,
                        connected_to,
                        connected_to_type,
                        connection_status,
                        scan_time,
                        scanned_by,
                        CASE WHEN part_number < connected_to 
                            THEN part_number ELSE connected_to END as part1,
                        CASE WHEN part_number < connected_to 
                            THEN connected_to ELSE part_number END as part2
                    FROM assembly
                    WHERE part_number = ? OR connected_to = ?
                ),
                ranked AS (
                    SELECT *,
                        ROW_NUMBER() OVER (PARTITION BY part1, part2, scan_time, connection_status ORDER BY id) as rn
                    FROM normalized
                )
                SELECT 
                    id,
                    part_number,
                    part_type,
                    connected_to,
                    connected_to_type,
                    connection_status,
                    scan_time,
                    scanned_by
                FROM ranked
                WHERE rn = 1
                ORDER BY scan_time DESC
                """,
                (part_number, part_number),
            )

            rows = cursor.fetchall()

            history = []
            for row in rows:
                history.append(
                    {
                        "id": row[0],
                        "part_number": row[1],
                        "part_type": row[2],
                        "connected_to": row[3],
                        "connected_to_type": row[4],
                        "status": row[5],
                        "timestamp": row[6],
                        "scanned_by": row[7],
                    }
                )

            # Get notes for this part from the parts.db
            notes = get_part_notes(part_number, with_author=True)
            notes_list = [
                {"note": note, "timestamp": timestamp, "author": author}
                for note, timestamp, author in notes
            ]

            logger.info(
                "Retrieved %d history records and %d notes for part %s",
                len(history),
                len(notes_list),
                part_number,
            )
            return jsonify(
                {
                    "success": True,
                    "part_number": part_number,
                    "history": history,
                    "notes": notes_list,
                }
            )

    except sqlite3.Error as e:
        logger.error("Database error getting part history for %s: %s", part_number, e)
        return jsonify({"success": False, "error": str(e)})


@scanner_bp.route("/api/add-note", methods=["POST"])
def add_note():
    """Add a note to a part."""
    data = request.json
    part_number = data.get("part_number", "").strip()
    note = data.get("note", "").strip()

    if not part_number:
        return jsonify({"success": False, "error": "Part number is required"})
    
    if not note:
        return jsonify({"success": False, "error": "Note text is required"})

    # Verify part exists first
    part_details = get_part_details(part_number)
    if not part_details:
        return jsonify({"success": False, "error": f"Part {part_number} not found in database"})

    try:
        success = add_part_note(part_number, note)
        if success:
            logger.info("Added note to part %s: %s", part_number, note[:50])
            return jsonify({"success": True, "part_number": part_number})
        else:
            return jsonify({"success": False, "error": "Failed to add note"})
    except Exception as e:
        logger.error("Error adding note to part %s: %s", part_number, e)
        return jsonify({"success": False, "error": str(e)})


@scanner_bp.route("/api/get-notes", methods=["POST"])
def get_notes():
    """Get all notes for a part."""
    data = request.json
    part_number = data.get("part_number", "").strip()

    if not part_number:
        return jsonify({"success": False, "error": "Part number is required"})

    try:
        notes = get_part_notes(part_number)
        notes_list = [{"note": note, "timestamp": timestamp} for note, timestamp in notes]
        
        logger.info("Retrieved %d notes for part %s", len(notes_list), part_number)
        return jsonify({"success": True, "part_number": part_number, "notes": notes_list})
    except Exception as e:
        logger.error("Error getting notes for part %s: %s", part_number, e)
        return jsonify({"success": False, "error": str(e)})


# ============================================================================
# ANTENNA GRID POSITION ASSIGNMENT
# ============================================================================


@scanner_bp.route("/api/grid-config", methods=["GET"])
def get_grid_config():
    """Get grid configuration for UI - returns all available arrays."""
    try:
        grid_config = get_config("grid", {})
        arrays = {}
        
        for array_name, array_data in grid_config.items():
            if isinstance(array_data, dict) and "array_id" in array_data:
                arrays[array_name] = {
                    "array_id": array_data.get("array_id"),
                    "north_rows": array_data.get("north_rows"),
                    "south_rows": array_data.get("south_rows"),
                    "east_columns": array_data.get("east_columns"),
                    "allow_expansion": array_data.get("allow_expansion", True),
                }
        
        return jsonify(
            {
                "success": True,
                "arrays": arrays,
            }
        )
    except Exception as e:
        logger.error("Error loading grid config: %s", e)
        return jsonify({"success": False, "error": str(e)})


@scanner_bp.route("/api/check-position", methods=["POST"])
def check_position_status():
    """Check if a grid position is occupied."""
    try:
        data = request.get_json()
        grid_code = data.get("grid_code", "").strip().upper()

        if not grid_code:
            return jsonify({"success": False, "error": "Grid code required"})

        # Validate grid code
        try:
            parse_grid_code(grid_code)
        except ValueError as e:
            return jsonify({"success": False, "error": f"Invalid grid code: {e}"})

        # Check if position occupied
        antenna_info = get_antenna_at_position(grid_code)

        if antenna_info:
            return jsonify(
                {
                    "success": True,
                    "occupied": True,
                    "antenna": antenna_info["antenna_number"],
                    "grid_code": grid_code,
                }
            )
        else:
            return jsonify({"success": True, "occupied": False, "grid_code": grid_code})

    except Exception as e:
        logger.error("Error checking position status: %s", e)
        return jsonify({"success": False, "error": str(e)})


@scanner_bp.route("/api/assign-position", methods=["POST"])
def api_assign_position():
    """Assign an antenna to a grid position."""
    try:
        data = request.get_json()
        antenna_number = data.get("antenna_number", "").strip().upper()
        grid_code = data.get("grid_code", "").strip().upper()
        notes = data.get("notes", "").strip() or None
        allow_overwrite = data.get("allow_overwrite", False)

        if not antenna_number:
            return jsonify({"success": False, "error": "Antenna number required"})
        if not grid_code:
            return jsonify({"success": False, "error": "Grid code required"})

        # Validate antenna exists in parts database
        part_details = get_part_details(antenna_number)
        if not part_details:
            # Try without polarization
            from casman.database.antenna_positions import strip_polarization

            antenna_base = strip_polarization(antenna_number)
            part_details = get_part_details(f"{antenna_base}P1")
            if not part_details:
                return jsonify(
                    {
                        "success": False,
                        "error": f"Antenna {antenna_number} not found in database",
                    }
                )

        # Assign position
        result = assign_antenna_position(
            antenna_number, grid_code, notes=notes, allow_overwrite=allow_overwrite
        )

        logger.info("Assigned %s to %s", result["antenna"], result["grid_code"])
        return jsonify(result)

    except ValueError as e:
        logger.warning("Position assignment validation error: %s", e)
        return jsonify({"success": False, "error": str(e)})
    except Exception as e:
        logger.error("Error assigning position: %s", e)
        return jsonify({"success": False, "error": str(e)})


@scanner_bp.route("/api/get-antenna-position", methods=["POST"])
def api_get_antenna_position():
    """Get grid position for an antenna."""
    try:
        data = request.get_json()
        antenna_number = data.get("antenna_number", "").strip().upper()

        if not antenna_number:
            return jsonify({"success": False, "error": "Antenna number required"})

        position_info = get_antenna_position(antenna_number)

        if position_info:
            return jsonify({"success": True, "found": True, **position_info})
        else:
            return jsonify(
                {
                    "success": True,
                    "found": False,
                    "message": f"{antenna_number} not assigned to any position",
                }
            )

    except Exception as e:
        logger.error("Error getting antenna position: %s", e)
        return jsonify({"success": False, "error": str(e)})
