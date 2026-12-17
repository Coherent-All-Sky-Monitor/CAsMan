"""SNAP jumper cables and the fixed grid-position to SNAP-input mapping.

Between each backboard and its SNAP input there is a short jumper cable
("JMP"). The jumpers carry no serial number or barcode, only two printed
names, and they never move: which jumper goes to which SNAP input is fixed
by the core grid. So a jumper is not stored as a part. Everything about it
is worked out here from the grid position, or equally from the SNAP port.

The rule (from "CASM snap cable lengths & labels"):

* Each grid row feeds one SNAP board, north to south. The northernmost row
  is chassis 1 slot A, the next row slot B, and so on through slot K, then
  chassis 2 slot A, etc. With 43 rows that fills chassis 1-3 and chassis 4
  slots A-J.
* Within a board, the east column and polarization pick the input:
  E1 P1 is input 1, E1 P2 is input 2, E2 P1 is input 3, ... E6 P2 is 12.
* The printed input number runs 1-12; the ADC port used everywhere else in
  CAsMan runs 0-11, so ``port = input - 1``. Even ports are P1 ("A"), odd
  ports are P2 ("B").
* A jumper is 24 inches long on slots D-H and 18 inches on the others.

Printed names: ``N21,1A`` on the backboard end (row, east column, A/B) and
``A1`` on the SNAP end (slot, input number).
"""

import re
from typing import Optional

from casman.antenna.grid import (
    direction_from_row,
    format_grid_code,
    load_core_layout,
    parse_grid_code,
)
from casman.config import get_config

SNAP_SLOTS = "ABCDEFGHIJK"
PORTS_PER_BOARD = 12
LONG_JUMPER_SLOTS = "DEFGH"
POL_LETTER = {1: "A", 2: "B"}

_SNAP_PART = re.compile(r"^SNAP([1-9])([A-K])(\d{2})$")
# Backboard-end name as printed, e.g. "N21,1A"; also "n21 1a", "N21,E01A", "C,3B"
_BACKBOARD_END = re.compile(r"^([NCS])(\d{1,3})?[\s,]*E?0*([1-9])([AB])$")


def _max_position_index() -> int:
    """Highest row-major position index that is wired (the kernel index limit)."""
    return int(get_config("grid.core.kernel_index.max_index", 255))


def pol_number(pol) -> Optional[int]:
    """Normalise a polarization (1, '1', 'P1', 'A', 2, '2', 'P2', 'B') to 1 or 2."""
    text = str(pol).strip().upper()
    if text in ("1", "P1", "A"):
        return 1
    if text in ("2", "P2", "B"):
        return 2
    return None


def format_snap_part(chassis: int, slot: str, port: int) -> str:
    return f"SNAP{chassis}{slot}{port:02d}"


def snap_port_for_position(grid_code: str, pol) -> Optional[dict]:
    """SNAP input that a grid position's polarization is cabled to.

    Returns ``{"chassis", "slot", "port", "snap_part"}`` or None when the
    position is outside the core array or is not wired (for example the last
    two columns of the southernmost row).
    """
    pol_n = pol_number(pol)
    if pol_n is None:
        return None
    try:
        array_id, north_rows, south_rows, east_columns, _ = load_core_layout()
        position = parse_grid_code(grid_code, enforce_bounds=False)
    except (ValueError, TypeError):
        return None
    if position.array_id != array_id:
        return None
    if not (-south_rows <= position.row_offset <= north_rows):
        return None
    if not (1 <= position.east_col <= east_columns):
        return None
    if 2 * east_columns > PORTS_PER_BOARD:
        return None  # the rule assumes one board per row

    row_index = north_rows - position.row_offset
    if row_index * east_columns + (position.east_col - 1) > _max_position_index():
        return None

    chassis = row_index // len(SNAP_SLOTS) + 1
    slot = SNAP_SLOTS[row_index % len(SNAP_SLOTS)]
    port = 2 * (position.east_col - 1) + (pol_n - 1)
    return {
        "chassis": chassis,
        "slot": slot,
        "port": port,
        "snap_part": format_snap_part(chassis, slot, port),
    }


def position_for_snap_port(chassis: int, slot: str, port: int) -> Optional[dict]:
    """Grid position and polarization cabled to a SNAP input, or None.

    The inverse of :func:`snap_port_for_position`. Returns
    ``{"grid_code", "pol", "row_label", "east_col"}`` where ``pol`` is 1 or 2.
    """
    slot = str(slot).upper()
    if slot not in SNAP_SLOTS or not (0 <= port < PORTS_PER_BOARD) or chassis < 1:
        return None
    try:
        array_id, north_rows, south_rows, east_columns, _ = load_core_layout()
    except (ValueError, TypeError):
        return None

    row_index = (chassis - 1) * len(SNAP_SLOTS) + SNAP_SLOTS.index(slot)
    row_offset = north_rows - row_index
    east_col = port // 2 + 1
    if row_offset < -south_rows or east_col > east_columns:
        return None
    if row_index * east_columns + (east_col - 1) > _max_position_index():
        return None

    direction = direction_from_row(row_offset)
    return {
        "grid_code": format_grid_code(array_id, direction, abs(row_offset), east_col),
        "pol": port % 2 + 1,
        "row_label": f"{direction}{abs(row_offset)}",
        "east_col": east_col,
    }


def jumper_for_snap_port(snap_part: str) -> Optional[dict]:
    """The jumper cable plugged into a SNAP input, e.g. for ``SNAP1A00``.

    Returns its two printed names, its length and the grid position it
    serves, or None if no jumper is defined for that input:

        {"backboard_end": "N21,1A", "snap_end": "A1", "length_in": 18,
         "grid_code": "CN021E01", "pol": 1, "snap_part": "SNAP1A00"}
    """
    match = _SNAP_PART.match(str(snap_part).strip().upper())
    if not match:
        return None
    chassis, slot, port = int(match.group(1)), match.group(2), int(match.group(3))
    position = position_for_snap_port(chassis, slot, port)
    if position is None:
        return None
    letter = POL_LETTER[position["pol"]]
    return {
        "backboard_end": f"{position['row_label']},{position['east_col']}{letter}",
        "snap_end": f"{slot}{port + 1}",
        "length_in": 24 if slot in LONG_JUMPER_SLOTS else 18,
        "grid_code": position["grid_code"],
        "pol": position["pol"],
        "snap_part": format_snap_part(chassis, slot, port),
    }


def jumper_for_position(grid_code: str, pol) -> Optional[dict]:
    """The jumper cable for a grid position's polarization, or None."""
    snap = snap_port_for_position(grid_code, pol)
    return jumper_for_snap_port(snap["snap_part"]) if snap else None


def jumper_for_backboard_label(label: str) -> Optional[dict]:
    """The jumper whose backboard end is printed with this name, or None.

    Accepts the name as printed (``N21,1A``) and forgiving variants of it
    (lower case, a space instead of the comma, ``E01`` for the column).
    """
    match = _BACKBOARD_END.match(str(label).strip().upper())
    if not match:
        return None
    direction, row, east_col, letter = match.groups()
    row = int(row or 0)
    if (direction == "C") != (row == 0):
        return None
    try:
        array_id = load_core_layout()[0]
        grid_code = format_grid_code(array_id, direction, row, int(east_col))
    except (ValueError, TypeError):
        return None
    return jumper_for_position(grid_code, letter)


def cable_number_for_position(grid_code: str) -> Optional[int]:
    """Serial number of the coax cables that belong to a grid position.

    Coax cables are numbered along the grid in row-major order from the
    north-west corner: cable 1 is the first east column of the northernmost
    row.
    """
    try:
        array_id, north_rows, south_rows, east_columns, _ = load_core_layout()
        position = parse_grid_code(grid_code, enforce_bounds=False)
    except (ValueError, TypeError):
        return None
    if position.array_id != array_id:
        return None
    if not (-south_rows <= position.row_offset <= north_rows):
        return None
    if not (1 <= position.east_col <= east_columns):
        return None
    return (north_rows - position.row_offset) * east_columns + position.east_col


__all__ = [
    "SNAP_SLOTS",
    "pol_number",
    "format_snap_part",
    "snap_port_for_position",
    "position_for_snap_port",
    "jumper_for_snap_port",
    "jumper_for_position",
    "jumper_for_backboard_label",
    "cable_number_for_position",
]
