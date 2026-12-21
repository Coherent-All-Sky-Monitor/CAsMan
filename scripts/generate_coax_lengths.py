#!/usr/bin/env python3
"""Write database/coax_lengths.csv, the record of the coax cable lengths.

One row per analog chain (grid position and polarization): its short coax,
its long coax, its jumper cable and their lengths.

The CSV is a record for people to read. CAsMan does not read it; the lengths
come from the rule in ``casman/antenna/cables.py``, and a test checks that
this file and that rule agree. Re-run this script if the rule changes:

    python scripts/generate_coax_lengths.py
"""

import csv
from pathlib import Path

from casman.antenna.cables import cable_lengths_for_position, grid_code_for_cable_number

HEADER = [
    "position",        # grid code / polarization, e.g. CN021E03/P1
    "short_coax",      # e.g. CXS00003P1
    "short_coax_m",    # set by the east position
    "long_coax",       # e.g. CXL00003P1
    "long_coax_m",     # set by the plank
    "jumper",          # names printed on the jumper cable, e.g. "N21,3A -> A5"
    "jumper_in",
    "total_m",         # short coax + long coax + jumper
]


def rows():
    number = 1
    while True:
        grid_code = grid_code_for_cable_number(number)
        if grid_code is None:
            return
        for pol in (1, 2):
            r = cable_lengths_for_position(grid_code, pol)
            if r["jumper"] is None:   # beyond the last wired SNAP input
                continue
            yield [
                f"{grid_code}/P{pol}", r["short_coax"], r["short_coax_m"],
                r["long_coax"], r["long_coax_m"], r["jumper"], r["jumper_in"], r["total_m"],
            ]
        number += 1


def main():
    out = Path(__file__).resolve().parent.parent / "database" / "coax_lengths.csv"
    data = list(rows())
    with open(out, "w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(HEADER)
        writer.writerows(data)
    print(f"Wrote {len(data)} rows to {out}")


if __name__ == "__main__":
    main()
