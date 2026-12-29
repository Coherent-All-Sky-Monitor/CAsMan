"""
Visualization Blueprint for CAsMan Web Application

Provides web interface for viewing assembly chain connections.
"""

import logging
import os
import re
import sqlite3
from typing import Dict, List, Optional, Tuple

from flask import Blueprint, jsonify, render_template_string, request, send_from_directory

from casman.antenna.cables import coax_length_m
from casman.web.diagnostics import summary_for as part_diagnostics_summary
from casman.assembly.jumper import jumper_for_snap_port
from casman.config import get_config

logger = logging.getLogger(__name__)

# Create visualization blueprint
visualize_bp = Blueprint(
    "visualize",
    __name__,
    url_prefix="/visualize",
    template_folder=os.path.join(os.path.dirname(__file__), "..", "templates"),
    static_folder=os.path.join(
        os.path.dirname(__file__), "..", "..", "scripts", "static"
    ),
)


# ============================================================================
# HELPER FUNCTIONS
# ============================================================================


def load_viz_template() -> str:
    """Load the visualization HTML template from file."""
    template_path = os.path.join(
        os.path.dirname(__file__), "..", "templates", "analog_chains.html"
    )
    with open(template_path, "r", encoding="utf-8") as f:
        return f.read()


def get_all_parts() -> List[str]:
    """Fetch all unique part numbers from the assembled_casm.db database."""
    db_path = get_config("CASMAN_ASSEMBLED_DB", "database/assembled_casm.db")
    if db_path is None:
        raise ValueError("Database path for assembled_casm.db is not set.")
    conn = sqlite3.connect(db_path)
    c = conn.cursor()
    c.execute(
        "SELECT DISTINCT part_number FROM assembly UNION "
        "SELECT DISTINCT connected_to FROM assembly"
    )
    parts = [row[0] for row in c.fetchall()]
    conn.close()
    return parts


def _connected_rows() -> List[Tuple[str, str, Optional[str], Optional[str]]]:
    """Connections that are live now, newest first.

    The assembly table is a log of connect / disconnect events. A pair of
    parts (in either direction) is connected when its latest event says so;
    "latest" is by ``scan_time`` and, within the same second, by ``id``.

    The log is read once and the latest event per pair is picked here. (The
    same question asked in SQL joined the table to itself and took time that
    grew with the square of the number of events.)

    Returns (part_number, connected_to, scan_time, connected_scan_time) rows.
    """
    db_path = get_config("CASMAN_ASSEMBLED_DB", "database/assembled_casm.db")
    if db_path is None:
        raise ValueError("Database path for assembled_casm.db is not set.")

    conn = sqlite3.connect(db_path)
    try:
        events = conn.execute(
            "SELECT part_number, connected_to, scan_time, connected_scan_time, connection_status "
            "FROM assembly "
            "WHERE part_number IS NOT NULL AND connected_to IS NOT NULL "
            "ORDER BY scan_time, id"
        ).fetchall()
    finally:
        conn.close()

    latest: Dict[Tuple[str, str], tuple] = {}
    for event in events:  # oldest first, so the last one seen per pair is the latest
        source, target = event[0], event[1]
        latest[(source, target) if source < target else (target, source)] = event

    rows = [event[:4] for event in latest.values() if event[4] == "connected"]
    rows.sort(key=lambda row: row[2] or "", reverse=True)
    return rows


def get_all_chains(
    selected_part: Optional[str] = None,
) -> Tuple[
    List[List[str]], Dict[str, Tuple[Optional[str], Optional[str], Optional[str]]]
]:
    """Fetch all connection chains from the assembled_casm.db database."""
    rows = _connected_rows()

    if not rows:
        return [], {}

    connections: Dict[str, Tuple[Optional[str], Optional[str], Optional[str]]] = {}
    graph: Dict[str, List[str]] = {}
    reverse_graph: Dict[str, str] = {}

    for row in rows:
        part_number, connected_to, scan_time, connected_scan_time = row
        connections[part_number] = (connected_to, scan_time, connected_scan_time)

        if part_number not in graph:
            graph[part_number] = []
        graph[part_number].append(connected_to)
        reverse_graph[connected_to] = part_number

    start_parts = [p for p in graph.keys() if p not in reverse_graph]

    chains = []
    for start in start_parts:
        chain = [start]
        current = start
        while current in connections:
            next_part = connections[current][0]
            if next_part:
                chain.append(next_part)
                current = next_part
            else:
                break
        chains.append(chain)

    if selected_part:
        chains = [chain for chain in chains if selected_part in chain]

    return chains, connections


def get_duplicate_info() -> Dict[str, List[str]]:
    """Get information about duplicate connections.

    A part is a duplicate target when more than one part is connected into
    it. Returns ``{target: [sources]}`` for those.
    """
    sources: Dict[str, List[str]] = {}
    for part_number, connected_to, _, _ in _connected_rows():
        sources.setdefault(connected_to, []).append(part_number)
    return {target: parts for target, parts in sources.items() if len(parts) > 1}


def get_last_update() -> Optional[str]:
    """Get the latest timestamp from the database."""
    db_path = get_config("CASMAN_ASSEMBLED_DB", "database/assembled_casm.db")
    if db_path is None:
        raise ValueError("Database path for assembled_casm.db is not set.")
    conn = sqlite3.connect(db_path)
    c = conn.cursor()
    c.execute(
        "SELECT MAX(latest_time) FROM ("
        "SELECT scan_time AS latest_time FROM assembly "
        "UNION ALL "
        "SELECT connected_scan_time AS latest_time FROM assembly)"
    )
    last_update = c.fetchone()[0]
    conn.close()
    return str(last_update) if last_update is not None else None


def _part_timestamps(
    part: str,
    connections: Dict[str, Tuple[Optional[str], Optional[str], Optional[str]]],
) -> Tuple[Optional[str], Optional[str], Optional[str]]:
    """Return the (FRM, NOW, NXT) timestamps shown for a part."""
    frm_time: Optional[str] = None
    now_time: Optional[str] = None
    nxt_time: Optional[str] = None

    for src, (dest, _, _) in connections.items():
        if dest == part:
            frm_row = connections.get(src)
            if frm_row:
                frm_time = frm_row[2]
            break

    part_row: Optional[Tuple[Optional[str], Optional[str], Optional[str]]] = (
        connections.get(part)
    )
    if part_row is not None:
        now_time = part_row[1]
        nxt_time = part_row[2]

    return frm_time, now_time, nxt_time


def _timestamp_lines(
    part: str,
    connections: Dict[str, Tuple[Optional[str], Optional[str], Optional[str]]],
) -> List[str]:
    """Return the FRM / NOW / NXT lines (HTML) shown for a part."""
    frm_time, now_time, nxt_time = _part_timestamps(part, connections)
    ts_placeholder = "&nbsp;" * 19

    def ts(val: Optional[str]) -> str:
        return val if val else ts_placeholder

    return [
        f"<span class='monospace'>FRM: {ts(frm_time)}</span>",
        f"<span class='monospace'>NOW: {ts(now_time)}</span>",
        f"<span class='monospace'>NXT: {ts(nxt_time)}</span>",
    ]


def jumper_for_chain(snap_part: str, grid_code: Optional[str], pol_name: Optional[str]) -> Optional[dict]:
    """The jumper to show for a chain that ends at a SNAP input.

    Each SNAP input is wired for one grid position and polarization, and its
    jumper is named after that position. When the chain plugged in comes
    from that position (or its position is not known) this is that jumper,
    with ``standard`` True.

    When the chain comes from a different position, the named jumper is not
    the cable in use, so no jumper name is claimed: ``backboard_end`` reads
    "non-standard", ``snap_end`` is the input's own label, ``standard`` is
    False and ``wired_for`` says which position the input belongs to.
    """
    jumper = jumper_for_snap_port(snap_part)
    try:
        slot, port = snap_part[5], int(snap_part[6:])
    except (IndexError, ValueError):
        return None
    matches = jumper is not None and (
        not grid_code or (jumper["grid_code"] == grid_code and f"P{jumper['pol']}" == pol_name)
    )
    if matches:
        return dict(jumper, standard=True)
    if not grid_code:
        return None  # an input with no jumper defined and nothing to compare against
    return {
        "backboard_end": "non-standard",
        "snap_end": f"{slot}{port + 1}",
        "length_in": 24 if slot in "DEFGH" else 18,
        "standard": False,
        "wired_for": f"{jumper['grid_code']} P{jumper['pol']}" if jumper else None,
        "snap_part": snap_part,
    }


def format_display_data(
    part: str,
    connections: Dict[str, Tuple[Optional[str], Optional[str], Optional[str]]],
    duplicates: Dict[str, List[str]],
    snap_board_info: Optional[Dict[Tuple[int, str], Dict[str, str]]] = None,
) -> str:
    """Format part display data for visualization."""
    part_class = "national-park-bold"
    part_style = ""

    if part in duplicates:
        part_style = "color: red;"

    # Create clickable link to part history
    history_url = f"/scanner?part={part}&action=history"
    part_link = f"<a href='{history_url}' style='text-decoration: none; color: inherit;' title='View history for {part}'>{part}</a>"

    display_lines: List[str] = [
        f"<span class='{part_class}' style='{part_style}'>{part_link}</span>",
    ]
    # A coax cable's length follows from its number; show it under the part.
    length_m = coax_length_m(part)
    if length_m is not None:
        display_lines.append(
            f"<span class='monospace cable-length' style='font-size: 0.85em;' "
            f"title='Cable length'>{length_m:g} m</span>"
        )
    # A tested LNA or backboard: its current draw, and a link to its
    # S-parameter plot on the commissioning site (nothing is downloaded).
    diag = part_diagnostics_summary(part)
    if diag:
        draw = f"{diag['current_draw_ma']:g} mA &middot; " if diag["current_draw_ma"] is not None else ""
        display_lines.append(
            f"<span class='monospace part-diagnostics' style='font-size: 0.85em;'>{draw}"
            f"<a href='{diag['plot_url']}' target='_blank' rel='noopener' "
            f"onclick='event.stopPropagation()' title='{diag['title']}'>S-params &#8599;</a></span>"
        )
    display_lines += ["<br>"] + _timestamp_lines(part, connections)
    
    # Add SNAP board info if this is a SNAP part
    if part.startswith('SNAP') and snap_board_info:
        try:
            snap_str = part[4:]  # Remove 'SNAP' prefix
            chassis = int(snap_str[0])
            slot = snap_str[1]
            port = int(snap_str[2:])
            board_info = snap_board_info.get((chassis, slot), {})
            
            if board_info:
                feng_id = board_info.get('feng_id', 0)
                packet_index = feng_id * 12 + port
                display_lines.append("<br>")
                display_lines.append(f"<span class='monospace' style='font-size: 0.85em;'>SN: {board_info.get('serial_number', 'N/A')}</span>")
                display_lines.append(f"<span class='monospace' style='font-size: 0.85em;'>FENG: {feng_id} | PKT: {packet_index}</span>")
                display_lines.append(f"<span class='monospace' style='font-size: 0.85em;'>MAC: {board_info.get('mac_address', 'N/A')}</span>")
                display_lines.append(f"<span class='monospace' style='font-size: 0.85em;'>IP: {board_info.get('ip_address', 'N/A')}</span>")
        except (IndexError, ValueError):
            pass  # Malformed SNAP part number
    
    return "<br>".join(display_lines)


def format_pol_cell(
    part: Optional[str],
    pol: str,
    connections: Dict[str, Tuple[Optional[str], Optional[str], Optional[str]]],
    duplicates: Dict[str, List[str]],
) -> str:
    """Format one polarization half (P1 or P2) of an antenna box.

    Shows the polarization label, linked to that antenna part's history, with
    the same FRM / NOW / NXT timestamps a part box carries. ``part`` is None
    when no antenna is known for the position; the label is then plain text.
    """
    style = "color: red;" if part and part in duplicates else ""
    if part:
        history_url = f"/scanner?part={part}&action=history"
        label = (
            f"<a href='{history_url}' style='text-decoration: none; color: inherit;' "
            f"title='View history for {part}'>{pol}</a>"
        )
    else:
        label = pol
    lines = [
        f"<span class='national-park-bold' style='{style}'>{label}</span>",
        "<br>",
    ] + _timestamp_lines(part or "", connections)
    return "<br>".join(lines)


# ============================================================================
# CHAIN GROUPING (one block per antenna / grid position)
# ============================================================================

_POL_SUFFIX = re.compile(r"P([12])$")


def _load_positions() -> Tuple[Dict[str, str], Dict[str, str]]:
    """Return (antenna -> grid_code, grid_code -> antenna). Empty on any error."""
    try:
        from casman.database.antenna_positions import get_all_antenna_positions

        positions = get_all_antenna_positions()
    except Exception as e:  # missing table / database: chains still render
        logger.warning("Could not load antenna positions for chains view: %s", e)
        return {}, {}
    by_antenna = {p["antenna_number"]: p["grid_code"] for p in positions}
    by_grid = {p["grid_code"]: p["antenna_number"] for p in positions}
    return by_antenna, by_grid


def _grid_sort_key(grid_code: str) -> Tuple[int, str, int, int]:
    """Sort grid codes core array first, then north to south, then E01 upward."""
    try:
        from casman.antenna.grid import load_core_layout, parse_grid_code

        pos = parse_grid_code(grid_code, enforce_bounds=False)
        try:
            core_id = load_core_layout()[0]
        except Exception:
            core_id = "C"
        return (0 if pos.array_id == core_id else 1, pos.array_id, -pos.row_offset, pos.east_col)
    except Exception:
        return (2, grid_code, 0, 0)


def cable_grid_code(part: str, coax_prefixes: List[str]) -> Optional[str]:
    """Grid position implied by a coax cable's serial number, or None.

    Coax cables in the core array are numbered along the grid in row-major
    order from the north-west corner (cable 1 = first east column of the
    northernmost row), so a cable number implies a grid position. This is an
    inference from the part number, not a recorded position.
    """
    for prefix in coax_prefixes:
        m = re.match(rf"^{re.escape(prefix)}(\d+)P[12]$", part)
        if m:
            break
    else:
        return None
    try:
        from casman.antenna.grid import (
            direction_from_row,
            format_grid_code,
            load_core_layout,
        )

        array_id, north_rows, south_rows, east_columns, _ = load_core_layout()
        index = int(m.group(1)) - 1
        if index < 0:
            return None
        row, col = divmod(index, east_columns)
        row_offset = north_rows - row
        if row_offset < -south_rows:
            return None
        return format_grid_code(
            array_id, direction_from_row(row_offset), abs(row_offset), col + 1
        )
    except Exception:
        return None


def _group_chains(chains: List[List[str]]) -> dict:
    """Group chains by antenna / grid position.

    Shared by the Chains page and the Core Grid page.

    A chain that starts at an antenna belongs to that antenna's group, keyed
    by its grid position when it has one. A chain that does not start at an
    antenna (a fragment) is placed in the group of the grid position implied
    by its coax cable number. Fragments with no coax part, and chains whose
    part types are not in assembly order, are returned as unplaced.

    Returns a dict with:
        groups      {("grid", code) | ("antenna", number): group}
        unplaced    list of chains
        type_index  function part -> column index (0 = antenna) or None
        type_names  part type names in assembly order
        n_cols      number of part-type columns after the antenna
    where each group is
        {"antenna": str | None, "grid_code": str | None,
         "pols": {"P1": {"main": chain | None, "fragments": [chain, ...]},
                  "P2": {...}}}
    """
    from casman.parts.types import load_part_types

    part_types = [v for _, v in sorted(load_part_types().items())]
    abbrevs = [abbrev for _, abbrev in part_types]
    n_cols = max(len(part_types) - 1, 1)
    antenna_prefix = abbrevs[0] if abbrevs else "ANT"
    coax_prefixes = [abbrev for name, abbrev in part_types if "COAX" in name.upper()]
    terminal_index = len(part_types) - 1

    def type_index(part: str) -> Optional[int]:
        if part.startswith("SNAP"):  # SNAP ports are not in the parts table
            return terminal_index
        m = re.match(r"^([A-Z]+)\d", part)
        if m and m.group(1) in abbrevs:
            return abbrevs.index(m.group(1))
        return None

    def in_assembly_order(chain: List[str]) -> bool:
        idx = [type_index(p) for p in chain]
        return all(i is not None for i in idx) and all(
            a < b for a, b in zip(idx, idx[1:])
        )

    antenna_re = re.compile(rf"^({re.escape(antenna_prefix)}\d+)P([12])$")
    pos_by_antenna, antenna_by_grid = _load_positions()

    groups: Dict[Tuple[str, str], dict] = {}

    def get_group(grid_code: Optional[str], antenna: Optional[str]) -> dict:
        key = ("grid", grid_code) if grid_code else ("antenna", antenna or "")
        if key not in groups:
            groups[key] = {
                "antenna": antenna,
                "grid_code": grid_code,
                "pols": {"P1": {"main": None, "fragments": []},
                         "P2": {"main": None, "fragments": []}},
            }
        return groups[key]

    unplaced: List[List[str]] = []
    for chain in chains:
        if not chain:
            continue
        ordered = in_assembly_order(chain)
        head = antenna_re.match(chain[0])
        if head and ordered:
            antenna, pol = head.group(1), f"P{head.group(2)}"
            group = get_group(pos_by_antenna.get(antenna), antenna)
            if group["pols"][pol]["main"] is None:
                group["pols"][pol]["main"] = chain
                continue
            unplaced.append(chain)
            continue
        placed = False
        if ordered:
            for part in chain:
                grid_code = cable_grid_code(part, coax_prefixes)
                pol_match = _POL_SUFFIX.search(part)
                if grid_code and pol_match:
                    group = get_group(grid_code, antenna_by_grid.get(grid_code))
                    group["pols"][f"P{pol_match.group(1)}"]["fragments"].append(chain)
                    placed = True
                    break
        if not placed:
            unplaced.append(chain)

    return {
        "groups": groups,
        "unplaced": unplaced,
        "type_index": type_index,
        "type_names": [name for name, _ in part_types],
        "n_cols": n_cols,
    }


def build_chain_blocks(
    chains: List[List[str]],
    selected_part: Optional[str] = None,
) -> Tuple[List[dict], List[List[str]], int]:
    """Group chains into one block per antenna / grid position.

    Each block is drawn as a single antenna box (antenna number and grid
    position on the left, a P1 half and a P2 half on the right) with the two
    polarization chains leaving from their halves. Parts sit in a fixed column
    per part type so the two polarizations line up.

    A chain that does not start at an antenna (a fragment) is placed in the
    block of the grid position implied by its coax cable number and marked as
    a fragment. Fragments with no coax part, and chains whose part types are
    not in assembly order, are returned separately as unplaced chains.

    Parameters
    ----------
    chains : list of list of str
        All connected chains, each a list of part numbers from head to tail.
    selected_part : str, optional
        Search term. A part number keeps only the chain containing it. An
        antenna number without polarization, or a grid code, keeps that whole
        block.

    Returns
    -------
    (blocks, unplaced, n_cols)
        ``blocks`` is the ordered list of block dicts for the template,
        ``unplaced`` the chains drawn as plain rows, and ``n_cols`` the number
        of part-type columns after the antenna.
    """
    grouped = _group_chains(chains)
    groups = grouped["groups"]
    unplaced = grouped["unplaced"]
    type_index = grouped["type_index"]
    n_cols = grouped["n_cols"]

    # ---- search filter -----------------------------------------------------
    selected = (selected_part or "").strip().upper()
    whole_block_keys = set()
    if selected:
        in_any_chain = any(selected in chain for chain in chains)
        if in_any_chain:
            for group in groups.values():
                for pol in group["pols"].values():
                    if pol["main"] is not None and selected not in pol["main"]:
                        pol["main"] = None
                        pol["hidden"] = True
                    pol["fragments"] = [f for f in pol["fragments"] if selected in f]
            unplaced = [c for c in unplaced if selected in c]
            groups = {
                k: g for k, g in groups.items()
                if any(p["main"] is not None or p["fragments"] for p in g["pols"].values())
            }
        else:
            groups = {
                k: g for k, g in groups.items()
                if selected in (g["antenna"], g["grid_code"])
            }
            whole_block_keys = set(groups)
            unplaced = []

    # ---- layout ------------------------------------------------------------
    def sort_key(item: Tuple[Tuple[str, str], dict]) -> tuple:
        (kind, value), _ = item
        if kind == "grid":
            return (0,) + _grid_sort_key(value)
        return (1, 0, value, 0, 0)

    blocks: List[dict] = []
    for block_index, (key, group) in enumerate(sorted(groups.items(), key=sort_key)):
        whole = key in whole_block_keys
        filtered_to_chain = bool(selected) and not whole
        pols_out = []
        next_row = 1
        for pol_name in ("P1", "P2"):
            pol = group["pols"][pol_name]
            has_content = pol["main"] is not None or bool(pol["fragments"])
            if filtered_to_chain and not has_content:
                continue  # search shows only the matching chain's half
            pol_id = f"b{block_index}-{pol_name}"
            antenna_part = f"{group['antenna']}{pol_name}" if group["antenna"] else None
            lanes: List[Dict[int, dict]] = [{}]

            def place(chain: List[str], fragment: bool) -> None:
                parts = [(type_index(p), p) for p in chain if type_index(p) != 0]
                cols = [c for c, _ in parts]
                lane = next((ln for ln in lanes if not any(c in ln for c in cols)), None)
                if lane is None:
                    lane = {}
                    lanes.append(lane)
                lane_no = lanes.index(lane)
                previous = None if fragment else pol_id
                for col, part in parts:
                    cell_id = f"{pol_id}-{lane_no}-{col}"
                    lane[col] = {
                        "id": cell_id,
                        "part": part,
                        "fragment": fragment,
                        "from": previous,
                        "selected": part == selected,
                        # The jumper cable is fixed by the SNAP input, so it is
                        # shown as a tag on the arrow rather than as a part.
                        "jumper": (
                            jumper_for_chain(part, group["grid_code"], pol_name)
                            if part.startswith("SNAP") else None
                        ),
                    }
                    previous = cell_id

            if pol["main"] is not None:
                place(pol["main"], fragment=False)
            for fragment_chain in sorted(pol["fragments"]):
                place(fragment_chain, fragment=True)

            cells = []
            for lane_no, lane in enumerate(lanes):
                for col, cell in sorted(lane.items()):
                    cell["row"] = next_row + lane_no
                    cell["col"] = col + 2  # col 1 = antenna id, col 2 = pol half
                    cells.append(cell)
            pols_out.append({
                "pol": pol_name,
                "id": pol_id,
                "part": antenna_part,
                "connected": pol["main"] is not None,
                "selected": antenna_part is not None and antenna_part == selected,
                "row": next_row,
                "span": len(lanes),
                "cells": cells,
            })
            next_row += len(lanes)
        if not pols_out:
            continue
        blocks.append({
            "antenna": group["antenna"],
            "grid_code": group["grid_code"],
            "selected": whole,
            "total_rows": next_row - 1,
            "pols": pols_out,
        })

    unplaced.sort()
    return blocks, unplaced, n_cols


def build_grid_status(chains: List[List[str]]) -> Tuple[Dict[str, dict], dict]:
    """Per-position chain status for the Core Grid page.

    For every grid position that has anything connected, report how far each
    polarization's chain gets, one stage per part type after the antenna
    (LNA, short coax, long coax, backboard, SNAP).

    Returns
    -------
    (status, grouped)
        ``status`` maps grid_code -> {"P1": pol_status, "P2": pol_status} where
        pol_status is {"stages": [state, ...], "summary": str} and each state
        is "on" (scanned in the antenna's chain), "frag" (a fragment placed by
        its cable number) or "off" (nothing recorded). ``grouped`` is the
        result of :func:`_group_chains`, for reuse by the caller.
    """
    grouped = _group_chains(chains)
    type_index = grouped["type_index"]
    n_cols = grouped["n_cols"]
    type_names = grouped["type_names"]

    def pol_status(pol: dict) -> dict:
        stages = ["off"] * n_cols
        last = None
        for part in pol["main"] or []:
            idx = type_index(part)
            if idx:
                stages[idx - 1] = "on"
                last = part
        fragment_parts = 0
        for fragment in pol["fragments"]:
            for part in fragment:
                idx = type_index(part)
                if idx and stages[idx - 1] == "off":
                    stages[idx - 1] = "frag"
                    fragment_parts += 1
        if last is None:
            summary = "nothing scanned"
        elif stages[-1] == "on":
            summary = f"reaches {last}"
        else:
            summary = f"stops at {last}"
        if fragment_parts:
            summary += f"; {fragment_parts} part(s) placed by cable number"
        return {"stages": stages, "summary": summary}

    status: Dict[str, dict] = {}
    for (kind, value), group in grouped["groups"].items():
        if kind == "grid":
            status[value] = {
                pol: pol_status(group["pols"][pol]) for pol in ("P1", "P2")
            }
    grouped["stage_names"] = type_names[1:]
    return status, grouped


def build_position_detail(
    group: Optional[dict],
    grouped: dict,
    connections: Dict[str, Tuple[Optional[str], Optional[str], Optional[str]]],
    snap_board_info: Optional[Dict[Tuple[int, str], Dict[str, str]]] = None,
) -> List[dict]:
    """Rows for the Core Grid detail panel: one row per part type, P1 and P2.

    Each row is {"stage": name, "P1": slot, "P2": slot}; a slot is None when
    nothing is recorded, otherwise {"part", "fragment", "time", "board"} where
    ``time`` is when the part was connected to the one before it and ``board``
    carries SNAP board details for a SNAP port.
    """
    type_index = grouped["type_index"]
    type_names = grouped["type_names"]

    linked_at: Dict[str, Optional[str]] = {}
    for source, (dest, scan_time, _) in connections.items():
        if dest:
            linked_at[dest] = scan_time

    def board_for(part: str, pol_name: Optional[str] = None) -> Optional[dict]:
        if not part.startswith("SNAP"):
            return None
        try:
            chassis, slot, port = int(part[4]), part[5], int(part[6:])
        except (IndexError, ValueError):
            return None
        jumper = jumper_for_chain(part, group["grid_code"] if group else None, pol_name)
        info = (snap_board_info or {}).get((chassis, slot))
        if not info:
            return {"chassis": chassis, "slot": slot, "port": port, "jumper": jumper}
        return {
            "chassis": chassis, "slot": slot, "port": port, "jumper": jumper,
            "serial_number": info.get("serial_number"),
            "mac_address": info.get("mac_address"),
            "ip_address": info.get("ip_address"),
            "feng_id": info.get("feng_id"),
            "packet_index": (info.get("feng_id") or 0) * 12 + port,
        }

    slots: Dict[str, Dict[int, dict]] = {"P1": {}, "P2": {}}
    if group:
        for pol in ("P1", "P2"):
            data = group["pols"][pol]
            sources = [(data["main"] or [], False)] + [(f, True) for f in data["fragments"]]
            for chain, is_fragment in sources:
                for part in chain:
                    idx = type_index(part)
                    if idx is None or idx in slots[pol]:
                        continue
                    slots[pol][idx] = {
                        "part": part,
                        "fragment": is_fragment,
                        "time": linked_at.get(part),
                        "board": board_for(part, pol),
                        "length_m": coax_length_m(part),  # None unless a coax cable
                        "diagnostics": part_diagnostics_summary(part),  # tested LNA / backboard
                    }
            if group["antenna"] and 0 not in slots[pol]:
                slots[pol][0] = {
                    "part": f"{group['antenna']}{pol}",
                    "fragment": False, "time": None, "board": None,
                }

    return [
        {"stage": name, "P1": slots["P1"].get(i), "P2": slots["P2"].get(i)}
        for i, name in enumerate(type_names)
    ]


# ============================================================================
# ROUTES
# ============================================================================


@visualize_bp.route("/static/<path:filename>")
def visualize_static(filename):
    """Serve static files for visualization (fonts, etc.)."""
    static_dir = os.path.join(
        os.path.dirname(__file__), "..", "..", "scripts", "static"
    )
    return send_from_directory(static_dir, filename)


@visualize_bp.route("/", methods=["GET", "POST"])
@visualize_bp.route("/chains", methods=["GET", "POST"])
def visualize_index():
    """Render the visualization interface."""
    # Get selected part from form, search input, or query string
    selected_part = None
    if request.method == "POST":
        selected_part = request.form.get("search_part") or request.form.get("part")
    else:
        selected_part = request.args.get("part")

    # Load part types for the part builder
    from casman.parts.types import load_part_types
    from casman.database.snap_boards import get_all_snap_boards

    part_types = load_part_types()
    # Exclude terminal type (highest key)
    terminal_key = max(part_types.keys())
    part_types_for_builder = {k: v for k, v in part_types.items() if k != terminal_key}

    if selected_part:
        selected_part = selected_part.strip().upper() or None

    # All chains are loaded; the search is applied while grouping so that an
    # antenna number or grid code can select a whole block.
    chains, connections = get_all_chains()
    blocks, unplaced_chains, n_cols = build_chain_blocks(chains, selected_part)
    duplicates = get_duplicate_info()
    last_update = get_last_update()
    
    # Get SNAP board info
    snap_boards_list = get_all_snap_boards()
    snap_board_info = {}
    for board in snap_boards_list:
        key = (board['chassis'], board['slot'])
        snap_board_info[key] = {
            'serial_number': board['serial_number'],
            'mac_address': board['mac_address'],
            'ip_address': board['ip_address'],
            'feng_id': board['feng_id']
        }

    template = load_viz_template()
    return render_template_string(
        template,
        chains=chains,
        blocks=blocks,
        unplaced_chains=unplaced_chains,
        n_cols=n_cols,
        connections=connections,
        duplicates=duplicates,
        selected_part=selected_part,
        last_update=last_update,
        format_display_data=format_display_data,
        format_pol_cell=format_pol_cell,
        snap_board_info=snap_board_info,
        part_types=part_types_for_builder,
    )


_STAGE_LABELS = {
    "ANTENNA": "Antenna",
    "LNA": "LNA",
    "COAXSHORT": "Short coax",
    "COAXLONG": "Long coax",
    "BACBOARD": "Backboard",
    "SNAP": "SNAP",
}


def _grid_coordinates(grid_code: str) -> Optional[dict]:
    """Surveyed coordinates for a grid position, or None if not loaded."""
    try:
        from casman.database.connection import get_database_path

        with sqlite3.connect(get_database_path("parts.db", None)) as conn:
            conn.row_factory = sqlite3.Row
            row = conn.execute(
                "SELECT latitude, longitude, height, coordinate_system "
                "FROM grid_positions WHERE grid_code = ?",
                (grid_code,),
            ).fetchone()
        return dict(row) if row else None
    except sqlite3.Error:
        return None


@visualize_bp.route("/grid")
def antenna_grid():
    """Display the antenna grid with per-position chain status.

    Everything on this page is read from the local databases. It deliberately
    does not call the ``casman.antenna`` chain helpers, which check GitHub
    Releases and can download a database snapshot over the local copy.
    """
    from casman.antenna.grid import (
        format_grid_code,
        load_array_layout,
        load_core_layout,
        parse_grid_code,
    )
    from casman.antenna.kernel_index import grid_to_kernel_index, kernel_index_to_grid
    from casman.database.antenna_positions import (
        get_all_antenna_positions,
        get_antenna_position,
        strip_polarization,
    )
    from casman.database.snap_boards import get_all_snap_boards

    # ---- which array ------------------------------------------------------
    array_name = request.args.get("array", "core").strip().lower()
    grid_config = get_config("grid", {})
    available_arrays = {name: data for name, data in grid_config.items()
                        if isinstance(data, dict) and "array_id" in data}
    if array_name not in available_arrays:
        array_name = "core"
    try:
        array_id, north_rows, south_rows, east_columns, _ = load_array_layout(array_name)
    except KeyError:
        array_id, north_rows, south_rows, east_columns, _ = load_core_layout()
        array_name = "core"

    positions = get_all_antenna_positions(array_id=array_id)
    antenna_at = {(p["row_offset"], p["east_col"]): p["antenna_number"] for p in positions}

    # ---- chain status for every position ----------------------------------
    chains, connections = get_all_chains()
    status, grouped = build_grid_status(chains)
    stage_names = grouped["stage_names"]
    empty_pol = {"stages": ["off"] * len(stage_names), "summary": "nothing scanned"}

    # ---- what is selected -------------------------------------------------
    search_antenna = request.args.get("antenna", "").strip().upper()
    search_grid = request.args.get("grid", "").strip().upper()
    search_kernel = request.args.get("kernel", "").strip()
    # One search box: work out whether it holds a kernel index, a grid code
    # or an antenna number. The separate ?antenna= / ?grid= / ?kernel=
    # parameters still work, for links from other pages.
    query = request.args.get("q", "").strip().upper().replace(" ", "")
    if query and not (search_antenna or search_grid or search_kernel):
        grid_match = re.match(r"^([A-Z])?([NCS])(\d{1,3})E(\d{1,2})$", query)
        antenna_match = re.match(r"^ANT(\d{1,5})(P[12])?$", query)
        if query.isdigit():
            search_kernel = query
        elif grid_match:
            # Accepts the short form people say out loud, e.g. N21E1
            letter, direction, offset, east = grid_match.groups()
            search_grid = f"{letter or array_id}{direction}{int(offset):03d}E{int(east):02d}"
        elif antenna_match:
            search_antenna = f"ANT{int(antenna_match.group(1)):05d}"
        else:
            search_antenna = query

    selected_code: Optional[str] = None
    selected_antenna: Optional[str] = None
    searched = bool(search_antenna or search_grid or search_kernel)

    if search_antenna:
        base = strip_polarization(search_antenna)
        position = get_antenna_position(base)
        if position:
            selected_antenna, selected_code = base, position["grid_code"]
        elif ("antenna", base) in grouped["groups"]:
            selected_antenna = base  # connected, but not assigned a position
    elif search_grid:
        try:
            selected_code = parse_grid_code(search_grid, enforce_bounds=False).grid_code
        except ValueError:
            selected_code = None
    elif search_kernel:
        try:
            selected_code = kernel_index_to_grid(int(search_kernel))
        except ValueError:
            selected_code = None

    selected = None
    if selected_code or selected_antenna:
        if selected_code and not selected_antenna:
            for p in get_all_antenna_positions():
                if p["grid_code"] == selected_code:
                    selected_antenna = p["antenna_number"]
                    break
        group = (
            grouped["groups"].get(("grid", selected_code)) if selected_code
            else grouped["groups"].get(("antenna", selected_antenna))
        )
        if group is None:
            group = {
                "antenna": selected_antenna,
                "grid_code": selected_code,
                "pols": {"P1": {"main": None, "fragments": []},
                         "P2": {"main": None, "fragments": []}},
            }

        snap_board_info = {
            (board["chassis"], board["slot"]): board for board in get_all_snap_boards()
        }
        assignment = get_antenna_position(selected_antenna) if selected_antenna else None
        selected = {
            "grid_code": selected_code,
            "antenna": selected_antenna,
            "kernel_index": grid_to_kernel_index(selected_code) if selected_code else None,
            "assigned_at": assignment["assigned_at"] if assignment else None,
            "notes": assignment["notes"] if assignment else None,
            "coordinates": _grid_coordinates(selected_code) if selected_code else None,
            "rows": [
                dict(row, label=_STAGE_LABELS.get(row["stage"], row["stage"].title()))
                for row in build_position_detail(group, grouped, connections, snap_board_info)
            ],
            "status": status.get(selected_code) if selected_code else None,
            "chains_link": selected_code or selected_antenna,
        }

    # ---- grid rows, north to south ----------------------------------------
    def make_cell(direction: str, row_offset: int, col: int) -> dict:
        grid_code = format_grid_code(array_id, direction, abs(row_offset), col)
        antenna = antenna_at.get((row_offset, col))
        cell_status = status.get(grid_code)
        if cell_status is None and antenna:
            cell_status = {"P1": empty_pol, "P2": empty_pol}
        kernel_idx = grid_to_kernel_index(grid_code)
        tooltip = [grid_code, antenna or "no antenna assigned"]
        tooltip.append(f"kernel {kernel_idx}" if kernel_idx is not None else "not kernel-mapped")
        if cell_status:
            tooltip.append(f"P1: {cell_status['P1']['summary']}")
            tooltip.append(f"P2: {cell_status['P2']['summary']}")
        digits = re.sub(r"^\D+0*", "", antenna) if antenna else ""
        # Background colour: which chains are complete, else how much is scanned.
        # Parts placed by cable number are not counted as scanned.
        fill = None
        if antenna and cell_status:
            p1_done = all(state == "on" for state in cell_status["P1"]["stages"])
            p2_done = all(state == "on" for state in cell_status["P2"]["stages"])
            stages = cell_status["P1"]["stages"] + cell_status["P2"]["stages"]
            scanned = sum(1 for state in stages if state == "on")
            if p1_done and p2_done:
                fill = "both"        # blue: both chains reach a SNAP port
            elif p1_done:
                fill = "p1"          # green: the P1 chain reaches a SNAP port
            elif p2_done:
                fill = "p2"          # violet: only the P2 chain reaches a SNAP port
            elif scanned * 2 > len(stages):
                fill = "most"        # yellow: more than half scanned
            else:
                fill = "low"         # red: half or less scanned
            tooltip.append(f"{scanned} of {len(stages)} connections scanned")
        return {
            "fill": fill,
            "grid_code": grid_code,
            "antenna": antenna,
            "antenna_short": digits or (antenna or ""),
            "kernel_index": kernel_idx,
            "status": cell_status,
            "tooltip": " | ".join(tooltip),
            "selected": grid_code == selected_code,
        }

    grid_data = []
    for row_offset in range(north_rows, 0, -1):
        grid_data.append({"label": f"N{row_offset:03d}", "cells": [
            make_cell("N", row_offset, col) for col in range(1, east_columns + 1)]})
    grid_data.append({"label": "C000", "cells": [
        make_cell("C", 0, col) for col in range(1, east_columns + 1)]})
    for row_offset in range(-1, -(south_rows + 1), -1):
        grid_data.append({"label": f"S{abs(row_offset):03d}", "cells": [
            make_cell("S", row_offset, col) for col in range(1, east_columns + 1)]})

    template_path = os.path.join(
        os.path.dirname(__file__), "..", "templates", "visualize", "grid.html"
    )
    with open(template_path, "r", encoding="utf-8") as f:
        template = f.read()

    return render_template_string(
        template,
        grid_data=grid_data,
        stage_names=stage_names,
        stage_labels=[_STAGE_LABELS.get(n, n.title()) for n in stage_names],
        array_qs="" if array_name == "core" else f"&array={array_name}",
        array_id=array_id,
        array_name=array_name,
        available_arrays=available_arrays,
        north_rows=north_rows,
        south_rows=south_rows,
        east_columns=east_columns,
        selected=selected,
        searched=searched,
        search_text=request.args.get("q", "").strip()
        or search_antenna or search_grid or search_kernel,
    )


# Order the ADC inputs are laid out on a SNAP board, top to bottom
_SNAP_PORT_ORDER = [3, 2, 1, 0, 7, 6, 5, 4, 11, 10, 9, 8]


@visualize_bp.route("/snap-ports")
def snap_ports():
    """SNAP ports: which chain feeds each ADC input.

    Laid out like the Core Grid page: a compact map of every port on the
    left, and the selected port's board details and chain beside it.
    """
    from casman.antenna.kernel_index import grid_to_kernel_index
    from casman.database.snap_boards import get_all_snap_boards

    all_chassis_list = [1, 2, 3, 4]
    all_slot_list = ['A', 'B', 'C', 'D', 'E', 'F', 'G', 'H', 'I', 'J', 'K']

    # ---- filters ----------------------------------------------------------
    selected_chassis = request.args.get('chassis', '').strip()
    selected_slot = request.args.get('slot', '').strip().upper()
    try:
        chassis_list = [int(selected_chassis)] if selected_chassis else all_chassis_list
        if chassis_list[0] not in all_chassis_list:
            raise ValueError
    except ValueError:
        chassis_list, selected_chassis = all_chassis_list, ''
    if selected_slot in all_slot_list:
        slot_list = [selected_slot]
    else:
        slot_list, selected_slot = all_slot_list, ''

    # ---- data -------------------------------------------------------------
    snap_board_info = {
        (board['chassis'], board['slot']): board for board in get_all_snap_boards()
    }
    try:
        chains, connections = get_all_chains()
    except sqlite3.Error:
        chains, connections = [], {}
    grouped = _group_chains(chains)
    type_index = grouped["type_index"]
    type_names = grouped["type_names"]
    pos_by_antenna, _ = _load_positions()
    chain_by_port = {
        chain[-1]: chain for chain in chains if chain and chain[-1].startswith("SNAP")
    }

    selected_port = request.args.get('port', '').strip().upper()
    if not re.match(r"^SNAP[1-4][A-K](0\d|1[01])$", selected_port):
        selected_port = ''

    def port_info(chassis: int, slot: str, port: int) -> dict:
        part = f"SNAP{chassis}{slot}{port:02d}"
        chain = chain_by_port.get(part)
        jumper = jumper_for_snap_port(part)
        info = {
            "part": part, "port": port, "chain": chain, "pol": None, "jumper": jumper,
            "antenna": None, "grid_code": None, "kernel_index": None,
            "label": "", "fragment": False, "selected": part == selected_port,
            "group_start": port in (7, 11),
        }
        tooltip = [part]
        if chain:
            head = chain[0]
            pol = _POL_SUFFIX.search(head)
            info["pol"] = f"P{pol.group(1)}" if pol else None
            if type_index(head) == 0 and pol:
                antenna = head[:-2]
                grid_code = pos_by_antenna.get(antenna)
                info.update(
                    antenna=antenna,
                    grid_code=grid_code,
                    kernel_index=grid_to_kernel_index(grid_code) if grid_code else None,
                    label=grid_code or antenna,
                )
                tooltip.append(f"{head} at {grid_code}" if grid_code else f"{head} (no position)")
                if info["kernel_index"] is not None:
                    tooltip.append(f"kernel {info['kernel_index']}")
            else:
                # Something is plugged in, but its chain does not start at an antenna
                info.update(fragment=True, label=head)
                tooltip.append(f"chain starts at {head}, no antenna scanned")
        else:
            tooltip.append("nothing connected")
        if jumper:
            tooltip.append(f"jumper {jumper['backboard_end']} / {jumper['snap_end']}")
        # Is the chain plugged in the one this input is wired for?
        info["off_rule"] = bool(
            info["grid_code"] and info["pol"]
            and not (jumper and jumper["grid_code"] == info["grid_code"] and f"P{jumper['pol']}" == info["pol"])
        )
        if info["off_rule"]:
            tooltip.append("off standard cabling")
        info["tooltip"] = " | ".join(tooltip)
        return info

    chassis_data = []
    for chassis in chassis_list:
        boards = []
        for slot in slot_list:
            board = snap_board_info.get((chassis, slot))
            boards.append({
                "slot": slot,
                "board": board,
                "ports": [port_info(chassis, slot, port) for port in _SNAP_PORT_ORDER],
            })
        chassis_data.append({"chassis": chassis, "boards": boards})

    # ---- the selected port ------------------------------------------------
    selected = None
    if selected_port:
        chassis, slot, port = int(selected_port[4]), selected_port[5], int(selected_port[6:])
        info = port_info(chassis, slot, port)
        board = snap_board_info.get((chassis, slot))
        linked_at = {dest: scan_time for _, (dest, scan_time, _) in connections.items() if dest}
        rows = []
        for part in info["chain"] or []:
            idx = type_index(part)
            name = type_names[idx] if idx is not None else ""
            rows.append({
                "label": _STAGE_LABELS.get(name, name.title()),
                "part": part,
                "time": linked_at.get(part),
            })
        selected = dict(
            info,
            chassis=chassis,
            slot=slot,
            board=board,
            packet_index=(board["feng_id"] * 12 + port) if board else None,
            rows=rows,
        )

    filter_qs = ""
    if selected_chassis:
        filter_qs += f"&chassis={selected_chassis}"
    if selected_slot:
        filter_qs += f"&slot={selected_slot}"

    template_path = os.path.join(
        os.path.dirname(__file__), "..", "templates", "visualize", "snap_ports.html"
    )
    with open(template_path, "r", encoding="utf-8") as f:
        template = f.read()

    return render_template_string(
        template,
        chassis_data=chassis_data,
        all_chassis_list=all_chassis_list,
        all_slot_list=all_slot_list,
        selected_chassis=selected_chassis,
        selected_slot=selected_slot,
        selected=selected,
        filter_qs=filter_qs,
    )


# ============================================================================
# ADMIN ROUTES
# ============================================================================


@visualize_bp.route("/admin")
def admin():
    """Display admin panel."""
    template_path = os.path.join(
        os.path.dirname(__file__), "..", "templates", "admin.html"
    )
    with open(template_path, "r", encoding="utf-8") as f:
        template = f.read()
    return render_template_string(template)


@visualize_bp.route("/admin/load-grid-positions", methods=["POST"])
def load_grid_positions():
    """Load grid positions from CSV."""
    try:
        from casman.database.antenna_positions import load_grid_positions_from_csv
        from casman.database.initialization import init_grid_positions_table
        
        # Initialize table first
        init_grid_positions_table()
        
        result = load_grid_positions_from_csv()
        
        # Check for errors in result
        if result.get('errors'):
            error_msg = "; ".join(result['errors'])
            return jsonify({
                'success': False,
                'error': error_msg
            }), 400
        
        message = f"[OK] Loaded: {result['loaded']} position(s), "
        message += f"Skipped: {result['skipped']}"
        
        return jsonify({
            'success': True,
            'message': message,
            'stats': result
        })
    except Exception as e:
        logger.error(f"Error loading grid positions: {e}")
        return jsonify({
            'success': False,
            'error': str(e)
        }), 500


@visualize_bp.route("/admin/load-snap-boards", methods=["POST"])
def load_snap_boards():
    """Load SNAP boards from CSV."""
    try:
        from casman.database.snap_boards import load_snap_boards_from_csv
        
        result = load_snap_boards_from_csv()
        
        message = f"[OK] Loaded: {result['loaded']} new board(s), "
        message += f"Updated: {result['updated']}, "
        message += f"Skipped: {result['skipped']}"
        
        if result['errors'] > 0:
            message += f", Errors: {result['errors']}"
        
        return jsonify({
            'success': True,
            'message': message,
            'stats': result
        })
    except Exception as e:
        logger.error(f"Error loading SNAP boards: {e}")
        return jsonify({
            'success': False,
            'error': str(e)
        }), 500


@visualize_bp.route("/admin/sync-to-github", methods=["POST"])
def sync_to_github():
    """Push databases to GitHub Releases (server-side)."""
    try:
        from pathlib import Path
        from casman.database.github_sync import get_github_sync_manager
        from casman.database.connection import get_database_path
        
        # Get sync manager
        sync_manager = get_github_sync_manager()
        if sync_manager is None:
            return jsonify({
                'success': False,
                'error': 'GitHub sync not configured. Set GITHUB_TOKEN environment variable.'
            }), 500
        
        if not sync_manager.github_token:
            return jsonify({
                'success': False,
                'error': 'GitHub token required for uploads. Set GITHUB_TOKEN environment variable.'
            }), 401
        
        # Get database paths
        parts_db_path = Path(get_database_path("parts.db"))
        assembled_db_path = Path(get_database_path("assembled_casm.db"))
        
        # Create GitHub Release with databases
        logger.info("Creating GitHub Release with database snapshots...")
        tag_name = sync_manager.create_release(
            db_paths=[parts_db_path, assembled_db_path],
            description="Manual sync from web admin panel"
        )
        
        if tag_name:
            message = f"[OK] Successfully created release: {tag_name}"
            return jsonify({
                'success': True,
                'message': message,
                'release': tag_name
            })
        else:
            return jsonify({
                'success': False,
                'error': 'Failed to create GitHub Release. Check logs for details.'
            }), 500
            
    except Exception as e:
        logger.error(f"Error syncing to GitHub: {e}")
        return jsonify({
            'success': False,
            'error': str(e)
        }), 500


@visualize_bp.route("/admin/sync-status", methods=["GET"])
def sync_status():
    """Get current sync status."""
    try:
        from casman.database.github_sync import get_github_sync_manager
        
        sync_manager = get_github_sync_manager()
        if sync_manager is None:
            return jsonify({
                'success': False,
                'error': 'GitHub sync not configured'
            }), 500
        
        # Get latest release info
        latest_release = sync_manager.get_latest_release()
        
        # Get last check time
        last_check = sync_manager.get_last_check_time()
        
        status = {
            'configured': True,
            'has_token': sync_manager.github_token is not None,
            'last_check': last_check.isoformat() if last_check else None,
        }
        
        if latest_release:
            status['latest_release'] = {
                'name': latest_release.release_name,
                'timestamp': latest_release.timestamp.isoformat(),
                'size_mb': round(latest_release.size_bytes / (1024 * 1024), 2),
                'assets': latest_release.assets,
            }
        else:
            status['latest_release'] = None
        
        return jsonify({
            'success': True,
            'status': status
        })
        
    except Exception as e:
        logger.error(f"Error getting sync status: {e}")
        return jsonify({
            'success': False,
            'error': str(e)
        }), 500
