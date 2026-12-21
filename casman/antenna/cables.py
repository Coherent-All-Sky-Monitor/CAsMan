"""Cable lengths along the analog chain.

Every analog chain runs antenna -> LNA -> short coax -> long coax ->
backboard -> jumper cable -> SNAP input. The three cables have lengths that
are fixed by where the chain sits on the grid, so they are worked out here
by rule rather than stored per cable:

* **Short coax (CXS)**: set by the east position on the plank.
  E01 1 m, E02 1.25 m, E03 1.75 m, E04 2.25 m, E05 2.75 m, E06 3.25 m.
  (The site drawing labels these positions E00-E05; CAsMan numbers them
  E01-E06, one higher.)
* **Long coax (CXL)**: set by the plank, the same north and south of the
  center: 5.5 m on C00 rising to 17.6 m on N21 / S21 (see
  :data:`LONG_COAX_LENGTH_M`).
* **Jumper cable**: 24 inches on SNAP slots D-H, 18 inches on the others
  (see :mod:`casman.assembly.jumper`).

Both polarizations of a position use the same lengths.

Coax cables are numbered along the grid (cable 1 is the first east position
of the northernmost plank), so a coax part number gives its length on its
own: :func:`coax_length_m`.

``database/coax_lengths.csv`` is a human-readable record of the same rule.
"""

import re
import sqlite3
from typing import Dict, List, Optional

from casman.antenna.grid import parse_grid_code
from casman.config import get_config

INCH_M = 0.0254

#: Short coax (CXS) length in metres by east column (E01 = 1).
SHORT_COAX_LENGTH_M: Dict[int, float] = {
    1: 1.0, 2: 1.25, 3: 1.75, 4: 2.25, 5: 2.75, 6: 3.25,
}

#: Long coax (CXL) length in metres by plank number (0 = C00; N and S alike).
LONG_COAX_LENGTH_M: Dict[int, float] = {
    0: 5.5,
    1: 6.6, 2: 6.6,
    3: 7.7, 4: 7.7,
    5: 8.8, 6: 8.8,
    7: 9.9, 8: 9.9,
    9: 11.0, 10: 11.0,
    11: 12.0, 12: 12.0,
    13: 13.2, 14: 13.2,
    15: 14.3, 16: 14.3,
    17: 15.4, 18: 15.4,
    19: 16.5, 20: 16.5,
    21: 17.6,
}

_COAX = re.compile(r"^(CXS|CXL)(\d{5})P([12])$")
_POL = {"1": 1, "P1": 1, "A": 1, "2": 2, "P2": 2, "B": 2}


def _layout(array_name: str = "core"):
    """(array_id, north_rows, south_rows, east_columns), with the core defaults."""
    return (
        str(get_config(f"grid.{array_name}.array_id", "C")),
        int(get_config(f"grid.{array_name}.north_rows", 21)),
        int(get_config(f"grid.{array_name}.south_rows", 21)),
        int(get_config(f"grid.{array_name}.east_columns", 6)),
    )


def _pol(pol) -> Optional[int]:
    return _POL.get(str(pol).strip().upper())


def short_coax_length_m(east_col: int) -> Optional[float]:
    """Length of the short coax at an east column (1-6), in metres."""
    return SHORT_COAX_LENGTH_M.get(int(east_col))


def long_coax_length_m(plank: int) -> Optional[float]:
    """Length of the long coax on a plank, in metres.

    ``plank`` is the plank number north or south of center (N4 and S4 are
    both 4; C00 is 0). A signed row offset works too.
    """
    return LONG_COAX_LENGTH_M.get(abs(int(plank)))


def cable_number_for_grid_code(grid_code: str) -> Optional[int]:
    """Number of the coax cables at a grid position (1 at the first east
    position of the northernmost plank, counting along the grid)."""
    try:
        position = parse_grid_code(grid_code, enforce_bounds=False)
    except (ValueError, TypeError):
        return None
    array_id, north_rows, south_rows, east_columns = _layout()
    if position.array_id != array_id:
        return None
    if not -south_rows <= position.row_offset <= north_rows:
        return None
    if not 1 <= position.east_col <= east_columns:
        return None
    return (north_rows - position.row_offset) * east_columns + position.east_col


def grid_code_for_cable_number(number: int) -> Optional[str]:
    """Grid position that coax cable ``number`` belongs to."""
    array_id, north_rows, south_rows, east_columns = _layout()
    if number < 1:
        return None
    row, col = divmod(int(number) - 1, east_columns)
    row_offset = north_rows - row
    if row_offset < -south_rows:
        return None
    direction = "N" if row_offset > 0 else ("S" if row_offset < 0 else "C")
    return f"{array_id}{direction}{abs(row_offset):03d}E{col + 1:02d}"


def coax_length_m(part_number: str) -> Optional[float]:
    """Length in metres of a coax cable from its part number.

    >>> coax_length_m("CXS00003P1")     # third east position
    1.75
    >>> coax_length_m("CXL00001P2")     # plank N21
    17.6
    """
    match = _COAX.match(str(part_number).strip().upper())
    if not match:
        return None
    grid_code = grid_code_for_cable_number(int(match.group(2)))
    if grid_code is None:
        return None
    position = parse_grid_code(grid_code, enforce_bounds=False)
    if match.group(1) == "CXS":
        return short_coax_length_m(position.east_col)
    return long_coax_length_m(position.offset)


def _jumper(grid_code: str, pol: int) -> Optional[dict]:
    try:
        from casman.assembly.jumper import jumper_for_position

        return jumper_for_position(grid_code, pol)
    except Exception:  # config not available: lengths still work without it
        return None


def cable_lengths_for_position(grid_code: str, pol=1) -> Optional[dict]:
    """Cables of the analog chain at a grid position, with their lengths.

    Everything here follows from the position; no database is read.

    Returns None for a position outside the array, otherwise::

        {"grid_code": "CN021E03", "pol": 1,
         "short_coax": "CXS00003P1", "short_coax_m": 1.75,
         "long_coax": "CXL00003P1", "long_coax_m": 17.6,
         "jumper": "N21,3A -> A5", "jumper_in": 18, "jumper_m": 0.457,
         "snap_part": "SNAP1A04",
         "total_m": 19.807}

    The jumper entries are None where no SNAP input is wired (and the total
    then covers the two coax cables only).
    """
    pol_n = _pol(pol)
    number = cable_number_for_grid_code(grid_code)
    if pol_n is None or number is None:
        return None
    position = parse_grid_code(grid_code, enforce_bounds=False)
    short_m = short_coax_length_m(position.east_col)
    long_m = long_coax_length_m(position.offset)
    if short_m is None or long_m is None:
        return None
    jumper = _jumper(position.grid_code, pol_n)
    jumper_m = round(jumper["length_in"] * INCH_M, 3) if jumper else None
    return {
        "grid_code": position.grid_code,
        "pol": pol_n,
        "short_coax": f"CXS{number:05d}P{pol_n}",
        "short_coax_m": short_m,
        "long_coax": f"CXL{number:05d}P{pol_n}",
        "long_coax_m": long_m,
        "jumper": f"{jumper['backboard_end']} -> {jumper['snap_end']}" if jumper else None,
        "jumper_in": jumper["length_in"] if jumper else None,
        "jumper_m": jumper_m,
        "snap_part": jumper["snap_part"] if jumper else None,
        "total_m": round(short_m + long_m + (jumper_m or 0.0), 3),
    }


def _live_links(db_path: str) -> Dict[str, str]:
    """Current connections as {source part: target part}, read in one pass.

    A pair is connected when its latest event (by time, then by id) says so.
    """
    latest: Dict[tuple, tuple] = {}
    with sqlite3.connect(db_path) as conn:
        for source, target, status in conn.execute(
            "SELECT part_number, connected_to, connection_status FROM assembly "
            "WHERE part_number IS NOT NULL AND connected_to IS NOT NULL "
            "ORDER BY scan_time, id"
        ):
            latest[tuple(sorted((source, target)))] = (source, target, status)
    return {s: t for s, t, status in latest.values() if status == "connected"}


def _db_path(name: str, db_dir: Optional[str]) -> str:
    from casman.database.connection import get_database_path

    return get_database_path(name, db_dir)


def get_chain_cable_lengths(array_id: Optional[str] = None, *, db_dir: Optional[str] = None) -> List[dict]:
    """Cable lengths for every analog chain: one row per antenna polarization.

    Reads the local databases (it does not contact GitHub). Rows are in grid
    order, north to south, P1 before P2. Each row is the dict from
    :func:`cable_lengths_for_position` plus what is recorded for that chain::

        "antenna": "ANT00292",          # antenna assigned to the position
        "chain": ["ANT00292P1", "LNA00304P1", "CXS00003P1", ...],  # as scanned
        "short_coax_scanned": True,     # the expected short coax is in the chain
        "long_coax_scanned": True,
        "complete": True,               # the chain reaches its SNAP input

    The lengths come from the position, so they are filled in even where a
    cable has not been scanned yet.
    """
    if array_id is None:
        array_id = _layout()[0]
    with sqlite3.connect(_db_path("parts.db", db_dir)) as conn:
        positions = conn.execute(
            "SELECT antenna_number, grid_code FROM antenna_positions WHERE array_id = ? "
            "ORDER BY row_offset DESC, east_col ASC",
            (array_id,),
        ).fetchall()
    try:
        links = _live_links(_db_path("assembled_casm.db", db_dir))
    except sqlite3.Error:
        links = {}

    rows = []
    for antenna, grid_code in positions:
        for pol in (1, 2):
            row = cable_lengths_for_position(grid_code, pol)
            if row is None:
                continue
            chain = [f"{antenna}P{pol}"]
            while chain[-1] in links and len(chain) < 12:
                chain.append(links[chain[-1]])
            row.update(
                antenna=antenna,
                chain=chain,
                short_coax_scanned=row["short_coax"] in chain,
                long_coax_scanned=row["long_coax"] in chain,
                complete=chain[-1].startswith("SNAP"),
            )
            rows.append(row)
    return rows


def format_chain_cable_lengths(rows: Optional[List[dict]] = None, *, db_dir: Optional[str] = None) -> str:
    """The table from :func:`get_chain_cable_lengths` as text, ready to print.

    A ``*`` after a cable means it is expected at that position but is not in
    the scanned chain.
    """
    if rows is None:
        rows = get_chain_cable_lengths(db_dir=db_dir)
    header = (
        f"{'position':<9} {'pol':<3} {'antenna':<9} {'short coax':<11} {'m':>5}  "
        f"{'long coax':<11} {'m':>5}  {'jumper':<14} {'in':>3} {'m':>6}  {'total m':>8}  SNAP"
    )
    lines = [header, "-" * len(header)]
    for r in rows:
        short = r["short_coax"] + ("" if r.get("short_coax_scanned", True) else "*")
        long_ = r["long_coax"] + ("" if r.get("long_coax_scanned", True) else "*")
        jumper_in = "" if r["jumper_in"] is None else str(r["jumper_in"])
        jumper_m = "" if r["jumper_m"] is None else f"{r['jumper_m']:.3f}"
        snap = (r["snap_part"] or "") + ("" if r.get("complete", True) else " (not reached)")
        lines.append(
            f"{r['grid_code']:<9} P{r['pol']:<2} {r.get('antenna', ''):<9} {short:<11} {r['short_coax_m']:>5.2f}  "
            f"{long_:<11} {r['long_coax_m']:>5.1f}  {r['jumper'] or '':<14} {jumper_in:>3} {jumper_m:>6}  "
            f"{r['total_m']:>8.3f}  {snap}"
        )
    return "\n".join(lines)


def print_chain_cable_lengths(*, db_dir: Optional[str] = None) -> None:
    """Print the cable lengths of every analog chain."""
    print(format_chain_cable_lengths(db_dir=db_dir))


__all__ = [
    "SHORT_COAX_LENGTH_M",
    "LONG_COAX_LENGTH_M",
    "short_coax_length_m",
    "long_coax_length_m",
    "coax_length_m",
    "cable_number_for_grid_code",
    "grid_code_for_cable_number",
    "cable_lengths_for_position",
    "get_chain_cable_lengths",
    "format_chain_cable_lengths",
    "print_chain_cable_lengths",
]
