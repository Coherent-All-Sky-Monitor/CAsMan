"""One row per analog chain: everything known about each grid position's
two polarizations, read from the databases in a single pass.

This is what the other mapping functions in :mod:`casman.antenna` are built
from. For every grid position and polarization it gives the antenna, the
scanned chain, the SNAP input and packet index the chain reaches, the three
cables with their lengths and delays, and the position's coordinates.

Cable delays
------------
Each chain has three cable sections, always given in this order::

    (short coax, long coax, jumper)

The short and long coax together run from the LNA to the backboard; the
jumper runs from the backboard to the SNAP input. A section's delay is its
length divided by the speed of light times the cable's velocity factor.

Cable types and velocity factors come from ``config.yaml`` and can be
changed there::

    cables:
      types:               # which cable each section is made of
        short_coax: LMR100
        long_coax: LMR195
        jumper: RD316
      velocity_factor:     # fraction of the speed of light
        LMR100: 0.66
        LMR195: 0.80
        RD316: 0.695
      exceptions:          # individual cables made of something else
        CXS00105P1: LMR195

The defaults below are the manufacturers' nominal figures.
"""

import math
import sqlite3
from typing import Dict, List, Optional, Sequence, Tuple, Union

from casman.antenna.cables import (
    INCH_M,
    _layout,
    long_coax_length_m,
    short_coax_length_m,
)
from casman.config import get_config

SPEED_OF_LIGHT_M_S = 299792458.0
SECTIONS = ("short_coax", "long_coax", "jumper")

DEFAULT_CABLE_TYPES = {"short_coax": "LMR100", "long_coax": "LMR195", "jumper": "RD316"}
DEFAULT_VELOCITY_FACTORS = {"LMR100": 0.66, "LMR195": 0.80, "RD316": 0.695}

LONG_JUMPER_SLOTS = "DEFGH"
SNAP_SLOTS = "ABCDEFGHIJK"
PORTS_PER_BOARD = 12


# --------------------------------------------------------------------------
# cables
# --------------------------------------------------------------------------

def cable_type(section: str, part_number: Optional[str] = None) -> str:
    """Cable type of a section ('short_coax', 'long_coax' or 'jumper').

    ``part_number`` lets an individual cable listed under
    ``cables.exceptions`` in the config override the default for its section.
    """
    exceptions = get_config("cables.exceptions", None) or {}
    if part_number and part_number in exceptions:
        return str(exceptions[part_number])
    return str(get_config(f"cables.types.{section}", DEFAULT_CABLE_TYPES[section]))


def velocity_factor(cable: str) -> Optional[float]:
    """Velocity factor of a cable type, from the config or the defaults."""
    value = get_config(f"cables.velocity_factor.{cable}", DEFAULT_VELOCITY_FACTORS.get(cable))
    try:
        value = float(value)
    except (TypeError, ValueError):
        return None
    return value if 0.0 < value <= 1.0 else None


def cable_delay_ns(length_m: Optional[float], cable: str) -> Optional[float]:
    """Delay in nanoseconds of ``length_m`` metres of a cable type."""
    factor = velocity_factor(cable)
    if length_m is None or factor is None:
        return None
    return round(length_m / (SPEED_OF_LIGHT_M_S * factor) * 1e9, 4)


def jumper_length_m(slot: str) -> float:
    """Length of the jumper on a SNAP slot: 24 in on D-H, 18 in elsewhere."""
    return round((24 if str(slot).upper() in LONG_JUMPER_SLOTS else 18) * INCH_M, 4)


# --------------------------------------------------------------------------
# coordinates
# --------------------------------------------------------------------------

_WGS84_A = 6378137.0
_WGS84_E2 = 6.69437999014e-3


def _ecef(lat_deg: float, lon_deg: float, height_m: float) -> Tuple[float, float, float]:
    lat, lon = math.radians(lat_deg), math.radians(lon_deg)
    n = _WGS84_A / math.sqrt(1.0 - _WGS84_E2 * math.sin(lat) ** 2)
    return (
        (n + height_m) * math.cos(lat) * math.cos(lon),
        (n + height_m) * math.cos(lat) * math.sin(lon),
        (n * (1.0 - _WGS84_E2) + height_m) * math.sin(lat),
    )


def geodetic_to_enu(
    lat_deg: float, lon_deg: float, height_m: float, reference: Sequence[float]
) -> Tuple[float, float, float]:
    """East, north, up in metres of a WGS84 point from a reference point.

    ``reference`` is (latitude, longitude, height) of the origin.
    """
    ref_lat, ref_lon, ref_h = reference
    x, y, z = _ecef(lat_deg, lon_deg, height_m)
    x0, y0, z0 = _ecef(ref_lat, ref_lon, ref_h)
    dx, dy, dz = x - x0, y - y0, z - z0
    lat, lon = math.radians(ref_lat), math.radians(ref_lon)
    east = -math.sin(lon) * dx + math.cos(lon) * dy
    north = -math.sin(lat) * math.cos(lon) * dx - math.sin(lat) * math.sin(lon) * dy + math.cos(lat) * dz
    up = math.cos(lat) * math.cos(lon) * dx + math.cos(lat) * math.sin(lon) * dy + math.sin(lat) * dz
    return (round(east, 4), round(north, 4), round(up, 4))


# --------------------------------------------------------------------------
# reading the databases
# --------------------------------------------------------------------------

def _db_path(name: str, db_dir: Optional[str]) -> str:
    if db_dir is not None:
        import os

        return os.path.join(db_dir, name)
    from casman.database.connection import get_database_path

    return get_database_path(name, None)


def normalize_as_of(as_of) -> Optional[str]:
    """``as_of`` as 'YYYY-MM-DD HH:MM:SS' (a bare date means the end of that day)."""
    if as_of is None:
        return None
    if hasattr(as_of, "strftime"):
        return as_of.strftime("%Y-%m-%d %H:%M:%S")
    text = str(as_of).strip().replace("T", " ")
    if len(text) == 10:
        text += " 23:59:59"
    return text[:19]


def _rows(db_path: str, query: str, params: tuple = ()) -> list:
    try:
        conn = sqlite3.connect(db_path)
        try:
            return conn.execute(query, params).fetchall()
        finally:
            conn.close()
    except sqlite3.Error:
        return []


def live_links(db_dir: Optional[str] = None, as_of=None) -> Tuple[Dict[str, str], Optional[str]]:
    """Connections that are live, as ``{source part: target part}``.

    A pair of parts is connected when its latest event (by time, then by id)
    says so. With ``as_of``, events after that time are ignored. Also returns
    the time of the latest event considered.
    """
    cutoff = normalize_as_of(as_of)
    query = (
        "SELECT part_number, connected_to, connection_status, scan_time FROM assembly "
        "WHERE part_number IS NOT NULL AND connected_to IS NOT NULL "
    )
    params: tuple = ()
    if cutoff:
        query += "AND scan_time <= ? "
        params = (cutoff,)
    latest: Dict[tuple, tuple] = {}
    last_time = None
    for source, target, status, when in _rows(_db_path("assembled_casm.db", db_dir), query + "ORDER BY scan_time, id", params):
        latest[(source, target) if source < target else (target, source)] = (source, target, status)
        last_time = when
    return {s: t for s, t, status in latest.values() if status == "connected"}, last_time


def resolve_reference(reference, coordinates: Dict[str, tuple]) -> Optional[Tuple[str, Tuple[float, float, float]]]:
    """Turn an east/north/up reference into (label, (lat, lon, height)).

    ``reference`` may be a grid code, a (lat, lon, height) sequence, or None
    for the configured default (``grid.core.enu_reference``, CC000E01 unless
    changed). Returns None if a grid code has no coordinates on record.
    """
    if reference is None:
        reference = get_config("grid.core.enu_reference", None)
        if reference is None:
            array_id = _layout()[0]
            reference = f"{array_id}C000E01"
    if isinstance(reference, str):
        code = reference.strip().upper()
        point = coordinates.get(code)
        return (code, point) if point else None
    lat, lon, height = (float(v) for v in reference)
    return (f"{lat:.9f},{lon:.9f},{height:.3f}", (lat, lon, height))


def build_input_table(
    array_name: str = "core",
    *,
    db_dir: Optional[str] = None,
    as_of=None,
    reference: Union[None, str, Sequence[float]] = None,
) -> Tuple[List[dict], dict]:
    """Everything known about every analog chain of an array.

    Returns ``(rows, info)``. ``rows`` has one dict per grid position and
    polarization, in grid order (north to south, east column 1 upward, P1
    before P2), including positions with no antenna. Keys:

    ``grid_code``, ``row``, ``col`` (indices into the grid arrays), ``pol``
    (1 or 2), ``kernel_index`` (None beyond the correlator's inputs),
    ``antenna``, ``latitude``, ``longitude``, ``height``, ``enu``
    (east, north, up in metres, or None), ``chain`` (parts as scanned,
    starting at the antenna), ``snap_port`` ((chassis, slot, adc) the chain
    reaches, or None), ``snap_part``, ``packet_index`` (feng_id * 12 + adc,
    or None), ``board`` (serial_number, mac_address, ip_address, feng_id of
    that SNAP board, or None), ``chain_complete``, ``standard_cabling``
    (False when the chain is on a SNAP input other than the one its position
    is wired for), ``rule_snap_part`` (the input the position is wired for),
    ``cable_part`` (short coax, long coax part numbers and the jumper's
    printed names), ``cable_type``, ``cable_length_m``, ``cable_delay_ns``
    (each a 3-tuple in SECTIONS order), ``lna_to_backboard_delay_ns`` and
    ``backboard_to_snap_delay_ns``.

    ``info`` describes the result: ``as_of``, ``last_event_time``,
    ``enu_reference`` (label) and ``enu_reference_point``.

    With ``as_of`` the connections are those live at that time. Antenna
    positions keep no history: positions assigned after ``as_of`` are left
    out, but an antenna that stood there earlier and was since replaced is
    not known.
    """
    cutoff = normalize_as_of(as_of)
    array_id = str(get_config(f"grid.{array_name}.array_id", "C"))
    north_rows = int(get_config(f"grid.{array_name}.north_rows", 21))
    south_rows = int(get_config(f"grid.{array_name}.south_rows", 21))
    east_columns = int(get_config(f"grid.{array_name}.east_columns", 6))
    max_index = int(get_config(f"grid.{array_name}.kernel_index.max_index", 255))

    parts_db = _db_path("parts.db", db_dir)
    coordinates = {
        code.upper(): (lat, lon, height)
        for code, lat, lon, height in _rows(parts_db, "SELECT grid_code, latitude, longitude, height FROM grid_positions")
    }
    antennas = {}
    for antenna, code, assigned_at in _rows(
        parts_db, "SELECT antenna_number, grid_code, assigned_at FROM antenna_positions WHERE array_id = ?", (array_id,)
    ):
        if cutoff and assigned_at and str(assigned_at)[:19].replace("T", " ") > cutoff:
            continue
        antennas[code.upper()] = antenna
    boards = {
        (int(chassis), slot): {"serial_number": sn, "mac_address": mac, "ip_address": ip, "feng_id": feng_id}
        for chassis, slot, sn, mac, ip, feng_id in _rows(
            parts_db, "SELECT chassis, slot, serial_number, mac_address, ip_address, feng_id FROM snap_boards"
        )
    }
    links, last_event_time = live_links(db_dir, cutoff)
    origin = resolve_reference(reference, coordinates)

    rows: List[dict] = []
    for row in range(north_rows + south_rows + 1):
        offset = north_rows - row
        direction = "N" if offset > 0 else ("S" if offset < 0 else "C")
        for col in range(east_columns):
            grid_code = f"{array_id}{direction}{abs(offset):03d}E{col + 1:02d}"
            index = row * east_columns + col
            kernel_index = index if index <= max_index else None
            cable_number = index + 1
            antenna = antennas.get(grid_code)
            point = coordinates.get(grid_code)
            enu = geodetic_to_enu(point[0], point[1], point[2], origin[1]) if point and origin else None

            # The SNAP input this position is wired for (one board per plank)
            rule_chassis = row // len(SNAP_SLOTS) + 1
            rule_slot = SNAP_SLOTS[row % len(SNAP_SLOTS)]
            wired = kernel_index is not None and 2 * east_columns <= PORTS_PER_BOARD

            for pol in (1, 2):
                rule_port = 2 * col + (pol - 1)
                rule_snap_part = f"SNAP{rule_chassis}{rule_slot}{rule_port:02d}" if wired else None

                chain = [f"{antenna}P{pol}"] if antenna else []
                while chain and chain[-1] in links and len(chain) < 12:
                    chain.append(links[chain[-1]])

                snap_part = chain[-1] if chain and chain[-1].startswith("SNAP") else None
                snap_port = board = packet_index = None
                if snap_part:
                    try:
                        snap_port = (int(snap_part[4]), snap_part[5], int(snap_part[6:]))
                    except (ValueError, IndexError):
                        snap_part = None
                if snap_port:
                    board = boards.get((snap_port[0], snap_port[1]))
                    if board and board["feng_id"] is not None:
                        packet_index = int(board["feng_id"]) * PORTS_PER_BOARD + snap_port[2]

                short_part = f"CXS{cable_number:05d}P{pol}"
                long_part = f"CXL{cable_number:05d}P{pol}"
                jumper_slot = snap_port[1] if snap_port else (rule_slot if wired else None)
                jumper_port = snap_port[2] if snap_port else (rule_port if wired else None)
                jumper_name = None
                if wired and (snap_part is None or snap_part == rule_snap_part):
                    plank = f"{direction}{abs(offset)}"
                    jumper_name = f"{plank},{col + 1}{'AB'[pol - 1]} -> {rule_slot}{rule_port + 1}"
                elif jumper_slot is not None:
                    jumper_name = f"-> {jumper_slot}{jumper_port + 1}"

                lengths = (
                    short_coax_length_m(col + 1),
                    long_coax_length_m(offset),
                    jumper_length_m(jumper_slot) if jumper_slot else None,
                )
                types = (
                    cable_type("short_coax", short_part),
                    cable_type("long_coax", long_part),
                    cable_type("jumper"),
                )
                delays = tuple(cable_delay_ns(length, kind) for length, kind in zip(lengths, types))
                to_backboard = round(delays[0] + delays[1], 4) if None not in delays[:2] else None

                rows.append({
                    "grid_code": grid_code,
                    "row": row,
                    "col": col,
                    "pol": pol,
                    "kernel_index": kernel_index,
                    "antenna": antenna,
                    "latitude": point[0] if point else None,
                    "longitude": point[1] if point else None,
                    "height": point[2] if point else None,
                    "enu": enu,
                    "chain": chain,
                    "snap_port": snap_port,
                    "snap_part": snap_part,
                    "packet_index": packet_index,
                    "board": board,
                    "chain_complete": snap_part is not None,
                    "standard_cabling": snap_part is None or snap_part == rule_snap_part,
                    "rule_snap_part": rule_snap_part,
                    "cable_part": (short_part, long_part, jumper_name),
                    "cable_type": types,
                    "cable_length_m": lengths,
                    "cable_delay_ns": delays,
                    "lna_to_backboard_delay_ns": to_backboard,
                    "backboard_to_snap_delay_ns": delays[2],
                })

    info = {
        "array_name": array_name,
        "as_of": cutoff,
        "last_event_time": last_event_time,
        "enu_reference": origin[0] if origin else None,
        "enu_reference_point": origin[1] if origin else None,
    }
    return rows, info


__all__ = [
    "SECTIONS",
    "DEFAULT_CABLE_TYPES",
    "DEFAULT_VELOCITY_FACTORS",
    "cable_type",
    "velocity_factor",
    "cable_delay_ns",
    "jumper_length_m",
    "geodetic_to_enu",
    "live_links",
    "build_input_table",
]
