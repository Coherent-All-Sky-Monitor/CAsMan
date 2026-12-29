# Assembly Package

Documentation for the `casman.assembly` package.

## Overview

Assembly management functionality for CAsMan.

This module provides functionality for recording and retrieving assembly connections,
building connection chains, and interactive assembly scanning.

## Modules

### chains

Assembly chain building and analysis functionality.

This module handles building connection chains from assembly data
and provides analysis functions for understanding assembly relationships.

**Functions:**
- `build_connection_chains()` - Build a dictionary mapping each part to its connected parts
- `print_assembly_chains()` - Print all assembly chains in a readable format

### connections

Assembly connection recording functionality.

This module handles the recording of assembly connections between parts
in the assembled database.

**Functions:**
- `record_assembly_connection()` - Record an assembly connection or disconnection in the database with explicit timestamps
- `record_assembly_disconnection()` - Record an assembly disconnection in the database
- `record_assembly_events()` - Record several connection / disconnection events as one unit
- `get_current_connections()` - Connections a part is in right now, in either direction
- `link_matching_long_coax()` - Record short coax -> long coax for a cable pair, if it is not there yet

### rules

The rules for what may be connected to what, and what is connected now.

Everything that records a connection, on the web scanner or the command
line, asks this module first, so the rules are written once:

* both parts exist (a SNAP input is not in the parts table; it has to be a
  well-formed input name);
* the chain order is kept: each part type connects to the next one only
  (antenna -> LNA -> short coax -> long coax -> backboard -> SNAP);
* polarizations agree: P1 with P1 and P2 with P2, and into a SNAP input
  P1 on even ADC ports ("A" inputs), P2 on odd ADC ports ("B" inputs);
* a part feeds one part and is fed by one part.

The assembly table is a log of connect / disconnect events, so "connected
now" means: the latest event for that pair of parts says connected. Latest
is by ``scan_time`` and, within the same second, by ``id``.
:func:`live_connections` is the one place that works this out.

**Functions:**
- `is_snap_part()` - True for a well-formed SNAP input name such as ``SNAP1A00``
- `chain_order()` - Part type names in the order they are connected, from the config
- `pol_of()` - A polarization written as 1, '1', 'P1' or 'A' (2, '2', 'P2', 'B') as 1 or 2
- `live_connections()` - The connections that are live now, newest first
- `part_details()` - (type name, polarization 1/2) of a part, or None if it does not exist
- `snap_input_polarization()` - Polarization a SNAP input takes: even ADC ports P1, odd ADC ports P2
- `check_source()` - Why ``source`` may not start a new connection, or None if it may
- `check_connection()` - Why ``source -> target`` may not be recorded, or None if it may

### interactive

Interactive assembly operations for CAsMan.

This module provides interactive command-line interfaces for scanning
and assembling parts.

**Functions:**
- `validate_part_in_database()` - Validate if a part exists in the parts database or SNAP mapping
- `validate_snap_part()` - Validate a SNAP part format (SNAP<chassis><slot><port>)
- `connect_backboard_interactive()` - Connect a backboard to its SNAP input by way of the jumper cable
- `scan_and_assemble_interactive()` - Interactive scanning and assembly function
- `scan_and_disassemble_interactive()` - Interactive scanning and disassembly function
- `main()` - Main entry point for assembly scanning CLI

### data

Assembly data retrieval and statistics functionality.

This module handles querying assembly connection data and generating
statistics from the assembled database.

**Functions:**
- `get_assembly_connections()` - Get all assembly connections from the database

### jumper

SNAP jumper cables and the fixed grid-position to SNAP-input mapping.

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

**Functions:**
- `pol_number()` - Normalise a polarization (1, '1', 'P1', 'A', 2, '2', 'P2', 'B') to 1 or 2
- `format_snap_part()` - No docstring available
- `snap_port_for_position()` - SNAP input that a grid position's polarization is cabled to
- `position_for_snap_port()` - Grid position and polarization cabled to a SNAP input, or None
- `jumper_for_snap_port()` - The jumper cable plugged into a SNAP input, e
- `jumper_for_position()` - The jumper cable for a grid position's polarization, or None
- `jumper_for_backboard_label()` - The jumper whose backboard end is printed with this name, or None
- `cable_number_for_position()` - Serial number of the coax cables that belong to a grid position

## __Init__ Module Details

This module provides functionality for recording and retrieving assembly connections,
building connection chains, and interactive assembly scanning.

## Functions

### main

**Signature:** `main()`

Legacy entry point for assembly scanning (deprecated). Use `casman scan connect` for interactive assembly management.

---

## Chains Module Details

This module handles building connection chains from assembly data
and provides analysis functions for understanding assembly relationships.

## Functions

### build_connection_chains

**Signature:** `build_connection_chains(db_dir: Optional[str]) -> Dict[str, List[str]]`

Build a dictionary mapping each part to its connected parts.

**Returns:**

Dict[str, List[str]]
Dictionary where keys are part numbers and values are lists
of connected part numbers.

**Examples:**

```python
>>> chains = build_connection_chains()
>>> print(chains.get('ANT00001P1', []))
['LNA00001P1']
```

---

### print_assembly_chains

**Signature:** `print_assembly_chains(db_dir: Optional[str]) -> None`

Print all assembly chains in a readable format.

**Parameters:**

db_dir : str, optional
Custom database directory. If not provided, uses the project root's database directory.
This function builds connection chains and prints them in a tree-like
structure showing how parts are connected to each other.

**Examples:**

```python
>>> print_assembly_chains()
Assembly Chains:
================
ANT00001P1 ---> LNA00001P1 ---> CXS00001P1
ANT00002P1 ---> LNA00002P1
```

---

## Connections Module Details

This module handles the recording of assembly connections between parts
in the assembled database.

## Functions

### record_assembly_connection

**Signature:** `record_assembly_connection(part_number: str, part_type: str, polarization: str, scan_time: str, connected_to: str, connected_to_type: str, connected_polarization: str, connected_scan_time: str, db_dir: Optional[str], connection_status: str) -> bool`

Record an assembly connection or disconnection in the database with explicit timestamps.

**Parameters:**

part_number : str
The part number being scanned.
part_type : str
The type of the part being scanned.
polarization : str
The polarization of the part being scanned.
scan_time : str
The timestamp when the part was scanned (YYYY-MM-DD HH:MM:SS).
connected_to : str
The part number this part is connected to.
connected_to_type : str
The type of the connected part.
connected_polarization : str
The polarization of the connected part.
connected_scan_time : str
The timestamp when the connection was made (YYYY-MM-DD HH:MM:SS).
db_dir : Optional[str]
Custom database directory. If not provided, uses the project root's database directory.
connection_status : str, optional
Status of the connection: 'connected' or 'disconnected'. Defaults to 'connected'.

**Returns:**

bool
True if the connection was recorded successfully, False otherwise.

**Examples:**

```python
>>> success = record_assembly_connection(
...     "ANT00001P1", "ANTENNA", "P1", "2024-01-01 10:00:00",
...     "LNA00001P1", "LNA", "P1", "2024-01-01 10:05:00"
... )
>>> print(success)
True
>>> success = record_assembly_connection(
...     "ANT00001P1", "ANTENNA", "P1", "2024-01-01 10:00:00",
...     "LNA00001P1", "LNA", "P1", "2024-01-01 10:10:00",
...     connection_status="disconnected"
... )
```

---

### record_assembly_disconnection

**Signature:** `record_assembly_disconnection(part_number: str, part_type: str, polarization: str, scan_time: str, connected_to: str, connected_to_type: str, connected_polarization: str, connected_scan_time: str, db_dir: Optional[str]) -> bool`

Record an assembly disconnection in the database. This is a convenience wrapper around record_assembly_connection that sets the connection_status to 'disconnected'.

**Parameters:**

part_number : str
The part number being disconnected.
part_type : str
The type of the part being disconnected.
polarization : str
The polarization of the part being disconnected.
scan_time : str
The timestamp when the part was scanned (YYYY-MM-DD HH:MM:SS).
connected_to : str
The part number this part was connected to.
connected_to_type : str
The type of the connected part.
connected_polarization : str
The polarization of the connected part.
connected_scan_time : str
The timestamp when the disconnection was made (YYYY-MM-DD HH:MM:SS).
db_dir : Optional[str]
Custom database directory. If not provided, uses the project root's database directory.

**Returns:**

bool
True if the disconnection was recorded successfully, False otherwise.

**Examples:**

```python
>>> success = record_assembly_disconnection(
...     "ANT00001P1", "ANTENNA", "P1", "2024-01-01 10:00:00",
...     "LNA00001P1", "LNA", "P1", "2024-01-01 10:10:00"
... )
>>> print(success)
True
```

---

### record_assembly_events

**Signature:** `record_assembly_events(events: List[dict], db_dir: Optional[str]) -> bool`

Record several connection / disconnection events as one unit. Either every event is written or none is, so a workflow that has to disconnect one thing and connect another cannot be left half done.

**Parameters:**

events : list of dict
Each with the keys ``part_number``, ``part_type``, ``polarization``,
``connected_to``, ``connected_to_type``, ``connected_polarization``,
``scan_time`` and ``connection_status`` ('connected' or 'disconnected').
db_dir : str, optional
Custom database directory for testing.

**Returns:**

bool
True if all events were recorded, False if none were.

---

### get_current_connections

**Signature:** `get_current_connections(part_number: str, db_dir: Optional[str], db_path: Optional[str]) -> List[dict]`

Connections a part is in right now, in either direction. The assembly table is a log of connect / disconnect events. A pair of parts is connected when the latest event for that pair says so.

**Returns:**

``polarization``, ``connected_to``, ``connected_to_type``,
``connected_polarization`` and ``scan_time``; empty on a database error.

---

### link_matching_long_coax

**Signature:** `link_matching_long_coax(short_coax: str, db_dir: Optional[str]) -> Optional[str]`

Record short coax -> long coax for a cable pair, if it is not there yet. The short and the long coax of a chain carry the same number and polarization (CXS00153P1 always goes to CXL00153P1), so that connection does not need scanning: it is recorded whenever something is connected to the short coax. Nothing is recorded unless ``short_coax`` is a short coax whose matching long coax exists, and neither cable already has a connection on that side. Returns the long coax part number when a link was recorded, otherwise None.

---

## Rules Module Details

Everything that records a connection, on the web scanner or the command
line, asks this module first, so the rules are written once:

* both parts exist (a SNAP input is not in the parts table; it has to be a
  well-formed input name);
* the chain order is kept: each part type connects to the next one only
  (antenna -> LNA -> short coax -> long coax -> backboard -> SNAP);
* polarizations agree: P1 with P1 and P2 with P2, and into a SNAP input
  P1 on even ADC ports ("A" inputs), P2 on odd ADC ports ("B" inputs);
* a part feeds one part and is fed by one part.

The assembly table is a log of connect / disconnect events, so "connected
now" means: the latest event for that pair of parts says connected. Latest
is by ``scan_time`` and, within the same second, by ``id``.
:func:`live_connections` is the one place that works this out.

## Functions

### is_snap_part

**Signature:** `is_snap_part(part_number: str) -> bool`

True for a well-formed SNAP input name such as ``SNAP1A00``.

---

### chain_order

**Signature:** `chain_order() -> List[str]`

Part type names in the order they are connected, from the config.

---

### pol_of

**Signature:** `pol_of(value) -> Optional[int]`

A polarization written as 1, '1', 'P1' or 'A' (2, '2', 'P2', 'B') as 1 or 2.

---

### live_connections

**Signature:** `live_connections(parts: Optional[Tuple[str, ...]]) -> List[dict]`

The connections that are live now, newest first. Each is a dict with ``part_number``, ``part_type``, ``polarization``, ``connected_to``, ``connected_to_type``, ``connected_polarization``, ``scan_time``, ``connected_scan_time`` and ``id`` (of the event row). ``parts`` limits the answer to connections touching any of those parts (in either direction). ``as_of`` ('YYYY-MM-DD HH:MM:SS') ignores events after that time. A missing or unreadable database gives an empty list.

---

### part_details

**Signature:** `part_details(part_number: str, db_dir: Optional[str]) -> Optional[Tuple[str, Optional[int]]]`

(type name, polarization 1/2) of a part, or None if it does not exist. A well-formed SNAP input is ("SNAP", None); it has no polarization of its own, the input number decides which one it takes.

---

### snap_input_polarization

**Signature:** `snap_input_polarization(snap_part: str) -> Optional[int]`

Polarization a SNAP input takes: even ADC ports P1, odd ADC ports P2.

---

### check_source

**Signature:** `check_source(source: str, db_dir: Optional[str]) -> Optional[str]`

Why ``source`` may not start a new connection, or None if it may. The part has to exist, has to have a next part type in the chain, and must not already feed another part. :func:`check_connection` covers the same ground once the second part is known; this is the early answer after the first scan.

---

### check_connection

**Signature:** `check_connection(source: str, target: str, db_dir: Optional[str]) -> Optional[str]`

Why ``source -> target`` may not be recorded, or None if it may. Applies every rule in the module docstring, judged on the parts table and on what is connected now.

---

## Interactive Module Details

This module provides interactive command-line interfaces for scanning
and assembling parts.

## Functions

### validate_part_in_database

**Signature:** `validate_part_in_database(part_number: str) -> Tuple[bool, str, str]`

Validate if a part exists in the parts database or SNAP mapping.

**Returns:**

tuple[bool, str, str]: (is_valid, part_type, polarization)

---

### validate_snap_part

**Signature:** `validate_snap_part(part_number: str) -> Tuple[bool, str, str]`

Validate a SNAP part format (SNAP<chassis><slot><port>).

**Returns:**

tuple[bool, str, str]: (is_valid, part_type, polarization)

---

### connect_backboard_interactive

**Signature:** `connect_backboard_interactive(backboard: str, polarization: str) -> bool`

Connect a backboard to its SNAP input by way of the jumper cable. The jumper cable between a backboard and the SNAP has no barcode, only a printed name at each end, and it fixes which SNAP input is used. So the two steps are asked for by those names: 1. backboard -> jumper: the name on the backboard end (``N21,1A``) 2. jumper -> SNAP: the name on the SNAP end (``A1``) The jumper is not stored; what is recorded is backboard -> SNAP input. A P1 backboard is only accepted on an "A" jumper and a P2 on a "B".

**Returns:**

connection was recorded).

---

### scan_and_assemble_interactive

**Signature:** `scan_and_assemble_interactive() -> None`

Interactive scanning and assembly function. Provides a command-line interface for scanning parts and recording their connections. Continues until the user types 'quit'.

**Returns:**

None

**Examples:**

```python
>>> scan_and_assemble_interactive()  # doctest: +SKIP
Interactive Assembly Scanner
============================
Type 'quit' to exit.
Scan first part: ANTP1-00001
Scan connected part: LNA-P1-00001
Connection recorded: ANTP1-00001 -> LNA-P1-00001
Scan first part: quit
Goodbye!
```

---

### scan_and_disassemble_interactive

**Signature:** `scan_and_disassemble_interactive() -> None`

Interactive scanning and disassembly function. Provides a command-line interface for scanning parts and recording their disconnections. Continues until the user types 'quit'.

**Returns:**

None

**Examples:**

```python
>>> scan_and_disassemble_interactive()  # doctest: +SKIP
Interactive Disassembly Scanner
===============================
Type 'quit' to exit.
Scan first part: ANTP1-00001
Scan disconnected part: LNA-P1-00001
Disconnection recorded: ANTP1-00001 -X-> LNA-P1-00001
Scan first part: quit
Goodbye!
```

---

### main

**Signature:** `main() -> None`

Main entry point for assembly scanning CLI. Provides interactive interface for assembly management operations.

---

## Data Module Details

This module handles querying assembly connection data and generating
statistics from the assembled database.

## Functions

### get_assembly_connections

**Signature:** `get_assembly_connections(db_dir: Optional[str]) -> List[Tuple[str, Optional[str], str, Optional[str], Optional[str]]]`

Get all assembly connections from the database. Only returns connections where the most recent status between any two parts (checking both directions) is 'connected'. This ensures disconnected pairs are properly filtered out even if only one direction was recorded.

**Parameters:**

db_dir : str, optional
Custom database directory. If not provided, uses the project root's database directory.

**Returns:**

List[Tuple[str, Optional[str], str, Optional[str], Optional[str]]]
List of (part_number, connected_to, scan_time, part_type, polarization) tuples.

**Examples:**

```python
>>> connections = get_assembly_connections()
>>> for part, connected, time, ptype, pol in connections:
...     print(f"{part} -> {connected} at {time}")
ANTP1-00001 -> LNA-P1-00001 at 2024-01-01 10:00:00
```

---

## Jumper Module Details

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

## Constants

### SNAP_SLOTS

**Value:** `'ABCDEFGHIJK'`

### PORTS_PER_BOARD

**Value:** `12`

### LONG_JUMPER_SLOTS

**Value:** `'DEFGH'`

## Functions

### pol_number

**Signature:** `pol_number(pol) -> Optional[int]`

Normalise a polarization (1, '1', 'P1', 'A', 2, '2', 'P2', 'B') to 1 or 2.

---

### format_snap_part

**Signature:** `format_snap_part(chassis: int, slot: str, port: int) -> str`

No docstring available.

---

### snap_port_for_position

**Signature:** `snap_port_for_position(grid_code: str, pol) -> Optional[dict]`

SNAP input that a grid position's polarization is cabled to.

**Returns:**

position is outside the core array or is not wired (for example the last
two columns of the southernmost row).

---

### position_for_snap_port

**Signature:** `position_for_snap_port(chassis: int, slot: str, port: int) -> Optional[dict]`

Grid position and polarization cabled to a SNAP input, or None. The inverse of :func:`snap_port_for_position`. Returns ``{"grid_code", "pol", "row_label", "east_col"}`` where ``pol`` is 1 or 2.

---

### jumper_for_snap_port

**Signature:** `jumper_for_snap_port(snap_part: str) -> Optional[dict]`

The jumper cable plugged into a SNAP input, e.g. for ``SNAP1A00``.

**Returns:**

serves, or None if no jumper is defined for that input:
{"backboard_end": "N21,1A", "snap_end": "A1", "length_in": 18,
"grid_code": "CN021E01", "pol": 1, "snap_part": "SNAP1A00"}

---

### jumper_for_position

**Signature:** `jumper_for_position(grid_code: str, pol) -> Optional[dict]`

The jumper cable for a grid position's polarization, or None.

---

### jumper_for_backboard_label

**Signature:** `jumper_for_backboard_label(label: str) -> Optional[dict]`

The jumper whose backboard end is printed with this name, or None. Accepts the name as printed (``N21,1A``) and forgiving variants of it (lower case, a space instead of the comma, ``E01`` for the column).

---

### cable_number_for_position

**Signature:** `cable_number_for_position(grid_code: str) -> Optional[int]`

Serial number of the coax cables that belong to a grid position. Coax cables are numbered along the grid in row-major order from the north-west corner: cable 1 is the first east column of the northernmost row.

---
