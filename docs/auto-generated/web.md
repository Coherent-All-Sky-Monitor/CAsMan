# Web Package

Documentation for the `casman.web` package.

## Overview

Web application module for CAsMan.

Provides Flask-based web interfaces for scanner and visualization.

## Modules

### scanner

Scanner Blueprint for CAsMan Web Application

Provides web interface for scanning, connecting, and disconnecting parts.

**Functions:**
- `get_part_details()` - Get part details from the database
- `validate_snap_part()` - Validate SNAP part number format (SNAP<chassis><slot><port>)
- `validate_connection_sequence()` - Validate that connection follows the proper chain sequence
- `format_snap_part()` - Format SNAP part number from chassis, slot, and port
- `snap_polarization_error()` - Why a part of this polarization may not plug into this SNAP input, or None
- `plan_backboard_connection()` - Work out everything that connecting a backboard at a grid position involves
- `get_existing_connections()` - Get all existing connections for a part where latest status is 'connected'
- `whoami()` - The name scans will be recorded under (None when not signed in)
- `scanner_index()` - Render the scanner interface
- `validate_part()` - Validate a scanned or entered part number and return existing connections
- `get_connections()` - Get all active connections for a part
- `check_snap_ports()` - Check which SNAP ports are already connected for a given chassis and slot
- `format_snap_part_route()` - Format SNAP part number from chassis, slot, and port
- `record_connection()` - Record a new connection between two parts, if the rules allow it
- `record_disconnection()` - Record that two parts are no longer connected
- `remove_part()` - Disconnect a part from everything it is connected to, as one unit
- `replace_part()` - Put a new part in an old part's place, as one unit
- `backboard_plan()` - Preview connecting a backboard at a grid position (nothing is recorded)
- `connect_backboard()` - Connect a backboard at a grid position
- `add_parts()` - Add new part numbers for a given part type
- `get_part_history()` - Get complete connection/disconnection history and notes for a part
- `add_note()` - Add a note to a part
- `get_notes()` - Get all notes for a part
- `get_grid_config()` - Get grid configuration for UI - returns all available arrays
- `check_position_status()` - Check if a grid position is occupied
- `api_assign_position()` - Assign an antenna to a grid position
- `api_get_antenna_position()` - Get grid position for an antenna
- `link_key()` - No docstring available

### server

Server Management for CAsMan Web Application

Provides development and production server runners.

**Functions:**
- `run_dev_server()` - Run the development server
- `run_production_server()` - Run the production server using Gunicorn
- `load_config()` - No docstring available
- `load()` - No docstring available

**Classes:**
- `StandaloneApplication` - No docstring available

### diagnostics

Bench-test results for LNAs and backboards, read from the commissioning site.

Every LNA and backboard is characterised before it goes on the array. The
commissioning site (http://casm-telescope.com/commissioning/) publishes, per
part type, a log with the current draw and the S-parameters at 444 MHz, and
per part an S-parameter plot.

The log pages on that site are filled in by the browser from one small CSV
file each, so that file *is* the page's table. CAsMan reads the same file
when a page needs it and keeps the result in memory for a few minutes, so
the pages always show what the site currently shows and nobody has to load
or refresh anything. Nothing is stored in the database, and plots and
Touchstone files are never downloaded: CAsMan only links to them (the Part
History page shows the plot by pointing the browser at the site's image).

If the site cannot be reached the last values read are kept; before any
successful read the pages simply show no test data.

**Functions:**
- `base_url()` - Root of the commissioning site (config key ``commissioning
- `log_url()` - Address of the log behind the site's table for 'LNA' or 'BAC'
- `plot_url()` - Link to a part's S-parameter plot on the site (LNAs and backboards only)
- `touchstone_url()` - Link to a part's Touchstone (
- `parse_log()` - The log's rows by part number, keeping the latest test of each part
- `get_part_diagnostics()` - Current bench-test results for every tested LNA and backboard
- `summary_for()` - What the pages show for a tested LNA or backboard, or None
- `bench_test_for()` - A part's bench test for the Part History page

### visualize

Visualization Blueprint for CAsMan Web Application

Provides web interface for viewing assembly chain connections.

**Functions:**
- `load_viz_template()` - Load the visualization HTML template from file
- `get_all_parts()` - Fetch all unique part numbers from the assembled_casm
- `get_all_chains()` - Fetch all connection chains from the assembled_casm
- `get_duplicate_info()` - Get information about duplicate connections
- `get_last_update()` - Get the latest timestamp from the database
- `jumper_for_chain()` - The jumper to show for a chain that ends at a SNAP input
- `format_display_data()` - Format part display data for visualization
- `format_pol_cell()` - Format one polarization half (P1 or P2) of an antenna box
- `cable_grid_code()` - Grid position implied by a coax cable's serial number, or None
- `build_chain_blocks()` - Group chains into one block per antenna / grid position
- `build_grid_status()` - Per-position chain status for the Core Grid page
- `build_position_detail()` - Rows for the Core Grid detail panel: one row per part type, P1 and P2
- `visualize_static()` - Serve static files for visualization (fonts, etc
- `visualize_index()` - Render the visualization interface
- `antenna_grid()` - Display the antenna grid with per-position chain status
- `snap_ports()` - SNAP ports: which chain feeds each ADC input
- `admin()` - Display admin panel
- `load_grid_positions()` - Load grid positions from CSV
- `load_snap_boards()` - Load SNAP boards from CSV
- `sync_to_github()` - Push databases to GitHub Releases (server-side)
- `sync_status()` - Get current sync status
- `ts()` - No docstring available
- `type_index()` - No docstring available
- `in_assembly_order()` - No docstring available
- `get_group()` - No docstring available
- `sort_key()` - No docstring available
- `pol_status()` - No docstring available
- `board_for()` - No docstring available
- `make_cell()` - No docstring available
- `port_info()` - No docstring available
- `place()` - No docstring available

### app

Flask application factory and configuration.

**Functions:**
- `configure_apps()` - Configure which applications to enable
- `create_app()` - Create and configure the unified Flask application
- `asset_version()` - No docstring available
- `inject_version()` - No docstring available
- `home()` - Home page with links to available interfaces

## Scanner Module Details

Provides web interface for scanning, connecting, and disconnecting parts.

## Functions

### get_part_details

**Signature:** `get_part_details(part_number: str) -> Optional[Tuple[str, str]]`

Get part details from the database.

---

### validate_snap_part

**Signature:** `validate_snap_part(part_number: str) -> bool`

Validate SNAP part number format (SNAP<chassis><slot><port>).

---

### validate_connection_sequence

**Signature:** `validate_connection_sequence(first_type: str, second_type: str) -> Tuple[bool, str]`

Validate that connection follows the proper chain sequence. The order comes from :func:`casman.assembly.rules.chain_order`; recording a connection checks this and every other rule with ``check_connection``.

---

### format_snap_part

**Signature:** `format_snap_part(chassis: int, slot: str, port: int) -> str`

Format SNAP part number from chassis, slot, and port.

**Returns:**

Formatted SNAP part number (e.g., SNAP1A00)

---

### snap_polarization_error

**Signature:** `snap_polarization_error(part_number: str, polarization, snap_part: str) -> Optional[str]`

Why a part of this polarization may not plug into this SNAP input, or None. Even ADC ports (0, 2, ...) are the P1 / "A" inputs and odd ports the P2 / "B" inputs. A P1 part must never be recorded on a P2 input or the reverse.

---

### plan_backboard_connection

**Signature:** `plan_backboard_connection(part_number: str, grid_code: str, pol_letter: str) -> Dict`

Work out everything that connecting a backboard at a grid position involves. The position and polarization fix the long coax feeding the backboard, the jumper cable and the SNAP input, so nothing else has to be chosen.

**Returns:**

long coax, jumper and SNAP input, the ``connects`` still to be recorded
and the ``disconnects`` (existing connections in the way) that have to be
undone first.

---

### get_existing_connections

**Signature:** `get_existing_connections(part_number: str) -> List[Dict]`

Get all existing connections for a part where latest status is 'connected'. A connection into a SNAP input also carries ``jumper``: the jumper cable on that input (see :mod:`casman.assembly.jumper`).

---

### whoami

*@scanner_bp.route('/api/whoami', methods=['GET'])*

**Signature:** `whoami()`

The name scans will be recorded under (None when not signed in).

---

### scanner_index

*@scanner_bp.route('/')*

**Signature:** `scanner_index()`

Render the scanner interface.

---

### validate_part

*@scanner_bp.route('/api/validate-part', methods=['POST'])*

**Signature:** `validate_part()`

Validate a scanned or entered part number and return existing connections. Two optional fields ask for the connection rules to be applied as well, so the page hears about a problem at the scan and not at the end: ``as_source`` (true: the part is about to be connected to a next part) and ``connect_from`` (the part already scanned, which this one would be connected to).

---

### get_connections

*@scanner_bp.route('/api/get-connections', methods=['POST'])*

**Signature:** `get_connections()`

Get all active connections for a part.

---

### check_snap_ports

*@scanner_bp.route('/api/check-snap-ports', methods=['POST'])*

**Signature:** `check_snap_ports()`

Check which SNAP ports are already connected for a given chassis and slot.

---

### format_snap_part_route

*@scanner_bp.route('/api/format-snap', methods=['POST'])*

**Signature:** `format_snap_part_route()`

Format SNAP part number from chassis, slot, and port.

---

### record_connection

*@scanner_bp.route('/api/record-connection', methods=['POST'])*

**Signature:** `record_connection()`

Record a new connection between two parts, if the rules allow it.

---

### record_disconnection

*@scanner_bp.route('/api/record-disconnection', methods=['POST'])*

**Signature:** `record_disconnection()`

Record that two parts are no longer connected. Only the two part numbers are taken from the request. The event is written the way the connection itself is recorded (which part feeds which, the types, the polarizations), so it does not depend on the order or the details the page sends.

---

### remove_part

*@scanner_bp.route('/api/remove-part', methods=['POST'])*

**Signature:** `remove_part()`

Disconnect a part from everything it is connected to, as one unit. Either every connection is disconnected or, if recording fails, none is.

---

### replace_part

*@scanner_bp.route('/api/replace-part', methods=['POST'])*

**Signature:** `replace_part()`

Put a new part in an old part's place, as one unit. The old part is disconnected from everything and the new part is connected to the same parts. All of it is recorded together: if anything cannot be recorded, nothing changes, so a part is never left half moved. An optional ``note`` is added to both parts afterwards.

---

### backboard_plan

*@scanner_bp.route('/api/backboard-plan', methods=['POST'])*

**Signature:** `backboard_plan()`

Preview connecting a backboard at a grid position (nothing is recorded).

---

### connect_backboard

*@scanner_bp.route('/api/connect-backboard', methods=['POST'])*

**Signature:** `connect_backboard()`

Connect a backboard at a grid position. Records long coax -> backboard and backboard -> SNAP input. Connections in the way are only undone when ``replace`` is true, and then everything is written as one unit.

---

### add_parts

*@scanner_bp.route('/api/add-parts', methods=['POST'])*

**Signature:** `add_parts()`

Add new part numbers for a given part type.

---

### get_part_history

*@scanner_bp.route('/api/part-history', methods=['POST'])*

**Signature:** `get_part_history()`

Get complete connection/disconnection history and notes for a part.

---

### add_note

*@scanner_bp.route('/api/add-note', methods=['POST'])*

**Signature:** `add_note()`

Add a note to a part.

---

### get_notes

*@scanner_bp.route('/api/get-notes', methods=['POST'])*

**Signature:** `get_notes()`

Get all notes for a part.

---

### get_grid_config

*@scanner_bp.route('/api/grid-config', methods=['GET'])*

**Signature:** `get_grid_config()`

Get grid configuration for UI - returns all available arrays.

---

### check_position_status

*@scanner_bp.route('/api/check-position', methods=['POST'])*

**Signature:** `check_position_status()`

Check if a grid position is occupied.

---

### api_assign_position

*@scanner_bp.route('/api/assign-position', methods=['POST'])*

**Signature:** `api_assign_position()`

Assign an antenna to a grid position.

---

### api_get_antenna_position

*@scanner_bp.route('/api/get-antenna-position', methods=['POST'])*

**Signature:** `api_get_antenna_position()`

Get grid position for an antenna.

---

### link_key

**Signature:** `link_key(conn: Dict) -> Tuple[str, str]`

No docstring available.

---

## Server Module Details

Provides development and production server runners.

## Functions

### run_dev_server

**Signature:** `run_dev_server(host: str, port: int, enable_scanner: bool, enable_visualization: bool) -> None`

Run the development server.

---

### run_production_server

**Signature:** `run_production_server(host: str, port: int, workers: int, enable_scanner: bool, enable_visualization: bool) -> None`

Run the production server using Gunicorn.

---

### load_config

**Signature:** `load_config()`

No docstring available.

---

### load

**Signature:** `load()`

No docstring available.

---

## Classes

### StandaloneApplication

**Class:** `StandaloneApplication(gunicorn.app.base.BaseApplication)`

No docstring available.

#### Methods

##### __init__

**Signature:** `__init__(app, options)`

No docstring available.

---

##### load_config

**Signature:** `load_config()`

No docstring available.

---

##### load

**Signature:** `load()`

No docstring available.

---

---

## Diagnostics Module Details

Every LNA and backboard is characterised before it goes on the array. The
commissioning site (http://casm-telescope.com/commissioning/) publishes, per
part type, a log with the current draw and the S-parameters at 444 MHz, and
per part an S-parameter plot.

The log pages on that site are filled in by the browser from one small CSV
file each, so that file *is* the page's table. CAsMan reads the same file
when a page needs it and keeps the result in memory for a few minutes, so
the pages always show what the site currently shows and nobody has to load
or refresh anything. Nothing is stored in the database, and plots and
Touchstone files are never downloaded: CAsMan only links to them (the Part
History page shows the plot by pointing the browser at the site's image).

If the site cannot be reached the last values read are kept; before any
successful read the pages simply show no test data.

## Constants

### DEFAULT_BASE_URL

**Value:** `'https://casm-telescope.com/commissioning'`

### MAX_AGE_SECONDS

**Value:** `600`

### RETRY_SECONDS

**Value:** `60`

### TIMEOUT_SECONDS

**Value:** `4`

## Functions

### base_url

**Signature:** `base_url() -> str`

Root of the commissioning site (config key ``commissioning.base_url``).

---

### log_url

**Signature:** `log_url(prefix: str) -> str`

Address of the log behind the site's table for 'LNA' or 'BAC'.

---

### plot_url

**Signature:** `plot_url(part_number: str) -> Optional[str]`

Link to a part's S-parameter plot on the site (LNAs and backboards only).

---

### touchstone_url

**Signature:** `touchstone_url(part_number: str) -> Optional[str]`

Link to a part's Touchstone (.s2p) file on the site (LNAs and backboards only).

---

### parse_log

**Signature:** `parse_log(text: str) -> Dict[str, dict]`

The log's rows by part number, keeping the latest test of each part.

---

### get_part_diagnostics

**Signature:** `get_part_diagnostics() -> Dict[str, dict]`

Current bench-test results for every tested LNA and backboard. Keyed by part number; each value has ``current_draw_ma``, ``s11_db``, ``s21_db``, ``s12_db``, ``s22_db``, ``measured_at``, ``plot_url`` and ``s2p_url``. Read from the site when the copy in memory is older than ``MAX_AGE_SECONDS``; otherwise answered from memory.

---

### summary_for

**Signature:** `summary_for(part_number: str) -> Optional[dict]`

What the pages show for a tested LNA or backboard, or None. ``{"current_draw_ma", "plot_url", "title"}``: the current draw, the link to the S-parameter plot, and a tooltip with the values at 444 MHz.

---

### bench_test_for

**Signature:** `bench_test_for(part_number: str) -> Optional[dict]`

A part's bench test for the Part History page. None for part types that are not bench-tested (only LNAs and backboards are). Otherwise the part's record from :func:`get_part_diagnostics` with ``"tested": True``, or ``{"tested": False}`` when the site's log has no row for it.

---

## Visualize Module Details

Provides web interface for viewing assembly chain connections.

## Functions

### load_viz_template

**Signature:** `load_viz_template() -> str`

Load the visualization HTML template from file.

---

### get_all_parts

**Signature:** `get_all_parts() -> List[str]`

Fetch all unique part numbers from the assembled_casm.db database.

---

### get_all_chains

**Signature:** `get_all_chains(selected_part: Optional[str]) -> Tuple[List[List[str]], Dict[str, Tuple[Optional[str], Optional[str], Optional[str]]]]`

Fetch all connection chains from the assembled_casm.db database.

---

### get_duplicate_info

**Signature:** `get_duplicate_info() -> Dict[str, List[str]]`

Get information about duplicate connections. A part is a duplicate target when more than one part is connected into it. Returns ``{target: [sources]}`` for those.

---

### get_last_update

**Signature:** `get_last_update() -> Optional[str]`

Get the latest timestamp from the database.

---

### jumper_for_chain

**Signature:** `jumper_for_chain(snap_part: str, grid_code: Optional[str], pol_name: Optional[str]) -> Optional[dict]`

The jumper to show for a chain that ends at a SNAP input. Each SNAP input is wired for one grid position and polarization, and its jumper is named after that position. When the chain plugged in comes from that position (or its position is not known) this is that jumper, with ``standard`` True. When the chain comes from a different position, the named jumper is not the cable in use, so no jumper name is claimed: ``backboard_end`` reads "non-standard", ``snap_end`` is the input's own label, ``standard`` is False and ``wired_for`` says which position the input belongs to.

---

### format_display_data

**Signature:** `format_display_data(part: str, connections: Dict[str, Tuple[Optional[str], Optional[str], Optional[str]]], duplicates: Dict[str, List[str]], snap_board_info: Optional[Dict[Tuple[int, str], Dict[str, str]]]) -> str`

Format part display data for visualization.

---

### format_pol_cell

**Signature:** `format_pol_cell(part: Optional[str], pol: str, connections: Dict[str, Tuple[Optional[str], Optional[str], Optional[str]]], duplicates: Dict[str, List[str]]) -> str`

Format one polarization half (P1 or P2) of an antenna box. Shows the polarization label, linked to that antenna part's history, with the same FRM / NOW / NXT timestamps a part box carries. ``part`` is None when no antenna is known for the position; the label is then plain text.

---

### cable_grid_code

**Signature:** `cable_grid_code(part: str, coax_prefixes: List[str]) -> Optional[str]`

Grid position implied by a coax cable's serial number, or None. Coax cables in the core array are numbered along the grid in row-major order from the north-west corner (cable 1 = first east column of the northernmost row), so a cable number implies a grid position. This is an inference from the part number, not a recorded position.

---

### build_chain_blocks

**Signature:** `build_chain_blocks(chains: List[List[str]], selected_part: Optional[str]) -> Tuple[List[dict], List[List[str]], int]`

Group chains into one block per antenna / grid position. Each block is drawn as a single antenna box (antenna number and grid position on the left, a P1 half and a P2 half on the right) with the two polarization chains leaving from their halves. Parts sit in a fixed column per part type so the two polarizations line up. A chain that does not start at an antenna (a fragment) is placed in the block of the grid position implied by its coax cable number and marked as a fragment. Fragments with no coax part, and chains whose part types are not in assembly order, are returned separately as unplaced chains.

**Parameters:**

chains : list of list of str
All connected chains, each a list of part numbers from head to tail.
selected_part : str, optional
Search term. A part number keeps only the chain containing it. An
antenna number without polarization, or a grid code, keeps that whole
block.

**Returns:**

(blocks, unplaced, n_cols)
``blocks`` is the ordered list of block dicts for the template,
``unplaced`` the chains drawn as plain rows, and ``n_cols`` the number
of part-type columns after the antenna.

---

### build_grid_status

**Signature:** `build_grid_status(chains: List[List[str]]) -> Tuple[Dict[str, dict], dict]`

Per-position chain status for the Core Grid page. For every grid position that has anything connected, report how far each polarization's chain gets, one stage per part type after the antenna (LNA, short coax, long coax, backboard, SNAP).

**Returns:**

(status, grouped)
``status`` maps grid_code -> {"P1": pol_status, "P2": pol_status} where
pol_status is {"stages": [state, ...], "summary": str} and each state
is "on" (scanned in the antenna's chain), "frag" (a fragment placed by
its cable number) or "off" (nothing recorded). ``grouped`` is the
result of :func:`_group_chains`, for reuse by the caller.

---

### build_position_detail

**Signature:** `build_position_detail(group: Optional[dict], grouped: dict, connections: Dict[str, Tuple[Optional[str], Optional[str], Optional[str]]], snap_board_info: Optional[Dict[Tuple[int, str], Dict[str, str]]]) -> List[dict]`

Rows for the Core Grid detail panel: one row per part type, P1 and P2. Each row is {"stage": name, "P1": slot, "P2": slot}; a slot is None when nothing is recorded, otherwise {"part", "fragment", "time", "board"} where ``time`` is when the part was connected to the one before it and ``board`` carries SNAP board details for a SNAP port.

---

### visualize_static

*@visualize_bp.route('/static/<path:filename>')*

**Signature:** `visualize_static(filename)`

Serve static files for visualization (fonts, etc.).

---

### visualize_index

*@visualize_bp.route('/', methods=['GET', 'POST'])*
*@visualize_bp.route('/chains', methods=['GET', 'POST'])*

**Signature:** `visualize_index()`

Render the visualization interface.

---

### antenna_grid

*@visualize_bp.route('/grid')*

**Signature:** `antenna_grid()`

Display the antenna grid with per-position chain status. Everything on this page is read from the local databases. It deliberately does not call the ``casman.antenna`` chain helpers, which check GitHub Releases and can download a database snapshot over the local copy.

---

### snap_ports

*@visualize_bp.route('/snap-ports')*

**Signature:** `snap_ports()`

SNAP ports: which chain feeds each ADC input. Laid out like the Core Grid page: a compact map of every port on the left, and the selected port's board details and chain beside it.

---

### admin

*@visualize_bp.route('/admin')*

**Signature:** `admin()`

Display admin panel.

---

### load_grid_positions

*@visualize_bp.route('/admin/load-grid-positions', methods=['POST'])*

**Signature:** `load_grid_positions()`

Load grid positions from CSV.

---

### load_snap_boards

*@visualize_bp.route('/admin/load-snap-boards', methods=['POST'])*

**Signature:** `load_snap_boards()`

Load SNAP boards from CSV.

---

### sync_to_github

*@visualize_bp.route('/admin/sync-to-github', methods=['POST'])*

**Signature:** `sync_to_github()`

Push databases to GitHub Releases (server-side).

---

### sync_status

*@visualize_bp.route('/admin/sync-status', methods=['GET'])*

**Signature:** `sync_status()`

Get current sync status.

---

### ts

**Signature:** `ts(val: Optional[str]) -> str`

No docstring available.

---

### type_index

**Signature:** `type_index(part: str) -> Optional[int]`

No docstring available.

---

### in_assembly_order

**Signature:** `in_assembly_order(chain: List[str]) -> bool`

No docstring available.

---

### get_group

**Signature:** `get_group(grid_code: Optional[str], antenna: Optional[str]) -> dict`

No docstring available.

---

### sort_key

**Signature:** `sort_key(item: Tuple[Tuple[str, str], dict]) -> tuple`

No docstring available.

---

### pol_status

**Signature:** `pol_status(pol: dict) -> dict`

No docstring available.

---

### board_for

**Signature:** `board_for(part: str, pol_name: Optional[str]) -> Optional[dict]`

No docstring available.

---

### make_cell

**Signature:** `make_cell(direction: str, row_offset: int, col: int) -> dict`

No docstring available.

---

### port_info

**Signature:** `port_info(chassis: int, slot: str, port: int) -> dict`

No docstring available.

---

### place

**Signature:** `place(chain: List[str], fragment: bool) -> None`

No docstring available.

---

## App Module Details

## Constants

### HAS_CORS

**Value:** `False`

## Functions

### configure_apps

**Signature:** `configure_apps(enable_scanner: bool, enable_visualization: bool) -> None`

Configure which applications to enable.

---

### create_app

**Signature:** `create_app(enable_scanner: bool, enable_visualization: bool) -> Flask`

Create and configure the unified Flask application.

---

### asset_version

**Signature:** `asset_version(name: str) -> int`

No docstring available.

---

### inject_version

*@app.context_processor*

**Signature:** `inject_version()`

No docstring available.

---

### home

*@app.route('/')*

**Signature:** `home()`

Home page with links to available interfaces.

---
