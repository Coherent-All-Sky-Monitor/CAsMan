#!/usr/bin/env python3
"""Write database/jumper_cables.csv, the record of the SNAP jumper convention.

One row per jumper cable: the grid position and polarization it serves, the
two names printed on the cable, and the SNAP input it plugs into.

The CSV is a record for people to read. CAsMan does not read it; the app
works the same values out from the rule in ``casman/assembly/jumper.py``,
and a test checks that this file and that rule agree. Re-run this script if
the rule or the grid layout ever changes:

    python scripts/generate_jumper_cables.py
"""

import csv
from pathlib import Path

from casman.antenna.grid import direction_from_row, format_grid_code, load_core_layout
from casman.assembly.jumper import jumper_for_position

HEADER = [
    "position",            # grid code / polarization, e.g. CN021E02/P1
    "jumper_backboard_end",  # name printed on the backboard end, e.g. N21,2A
    "jumper_snap_end",     # name printed on the SNAP end, e.g. A3
    "chassis",
    "slot",
    "adc",                 # ADC port as used in CAsMan (0-11) = printed number - 1
    "snap_port",           # e.g. SNAP1A02
    "length_in",
]


def jumper_rows():
    array_id, north_rows, south_rows, east_columns, _ = load_core_layout()
    for row_offset in range(north_rows, -south_rows - 1, -1):
        for east_col in range(1, east_columns + 1):
            grid_code = format_grid_code(
                array_id, direction_from_row(row_offset), abs(row_offset), east_col
            )
            for pol in (1, 2):
                jumper = jumper_for_position(grid_code, pol)
                if jumper is None:
                    continue  # position is not wired
                snap = jumper["snap_part"]
                yield [
                    f"{grid_code}/P{pol}",
                    jumper["backboard_end"],
                    jumper["snap_end"],
                    snap[4],
                    snap[5],
                    int(snap[6:]),
                    snap,
                    jumper["length_in"],
                ]


def main() -> None:
    output_path = Path(__file__).resolve().parent.parent / "database" / "jumper_cables.csv"
    rows = list(jumper_rows())
    with open(output_path, "w", newline="") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(HEADER)
        writer.writerows(rows)
    print(f"[OK] Wrote {len(rows)} jumper cables to {output_path}")


if __name__ == "__main__":
    main()
