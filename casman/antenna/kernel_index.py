"""Kernel index mapping for antenna grid positions.

This module provides functions to convert between grid coordinates and kernel indices
used by the correlator. The kernel index is a 0-indexed linear mapping of antenna
positions in the grid, used for correlator processing.

For the core array with 43 rows (N021 to S021) and 6 columns (E01-E06):
- Kernel indices 0-255 map to a 43x6 grid (258 total positions)
- Mapping follows row-major order starting from CN021E01
- Only the first 256 positions are mapped (CS021E05 and CS021E06 are unmapped)
"""

from typing import Optional, Tuple
import logging
import numpy as np

try:
    import matplotlib.pyplot as plt
    HAS_MATPLOTLIB = True
except ImportError:
    HAS_MATPLOTLIB = False

from casman.config import get_config
from casman.antenna.grid import parse_grid_code, format_grid_code

logger = logging.getLogger(__name__)


class KernelIndexArray:
    """Container for kernel index mapping arrays.
    
    Attributes
    ----------
    kernel_indices : np.ndarray
        2D array of kernel indices, shape (n_rows, n_cols).
        -1 indicates unmapped positions.
    grid_codes : np.ndarray
        2D array of grid code strings, shape (n_rows, n_cols).
        Empty string indicates unmapped positions.
    antenna_numbers : np.ndarray
        2D array of antenna part numbers, shape (n_rows, n_cols).
        Empty string indicates unassigned positions.
    snap_ports : np.ndarray
        2D array of SNAP port tuples (chassis, slot, port), shape (n_rows, n_cols).
        None indicates unassigned or unmapped positions.
    snap_board_info : np.ndarray
        2D array of SNAP board configuration dicts, shape (n_rows, n_cols).
        Each dict contains: ip_address, mac_address, serial_number, feng_id, 
        packet_index, adc_input. None for unassigned positions.
    packet_indices : np.ndarray
        2D array of packet indices, shape (n_rows, n_cols).
        -1 indicates no packet index (unassigned or unmapped positions).
    full_signal_chains : np.ndarray
        2D boolean array indicating positions with complete signal chains.
        True if antenna has full chain to SNAP, False otherwise.
    coordinates : np.ndarray
        3D array of coordinates, shape (n_rows, n_cols, 3).
        Each position contains [latitude, longitude, height] in decimal degrees and meters.
        Loaded from grid_positions data in the database.
    shape : tuple
        Shape of the arrays (n_rows, n_cols).
    """
    
    def __init__(
        self,
        kernel_indices: np.ndarray,
        grid_codes: np.ndarray,
        antenna_numbers: np.ndarray,
        snap_ports: np.ndarray,
        snap_board_info: Optional[np.ndarray] = None,
        packet_indices: Optional[np.ndarray] = None,
        full_signal_chains: Optional[np.ndarray] = None,
        coordinates: Optional[np.ndarray] = None,
        *,
        rows: Optional[list] = None,
        info: Optional[dict] = None,
    ):
        """Initialize kernel index array container.
        
        Parameters
        ----------
        kernel_indices : np.ndarray
            2D array of kernel indices
        grid_codes : np.ndarray
            2D array of grid code strings
        antenna_numbers : np.ndarray
            2D array of antenna part numbers
        snap_ports : np.ndarray
            2D array of SNAP port tuples
        snap_board_info : np.ndarray, optional
            2D array of SNAP board configuration dicts
        packet_indices : np.ndarray, optional
            2D array of packet indices
        full_signal_chains : np.ndarray, optional
            2D boolean array indicating complete signal chains
        coordinates : np.ndarray, optional
            3D array of shape (n_rows, n_cols, 3) containing [lat, lon, height]
        """
        self.kernel_indices = kernel_indices
        self.grid_codes = grid_codes
        self.antenna_numbers = antenna_numbers
        self.snap_ports = snap_ports
        self.snap_board_info = snap_board_info
        self.packet_indices = packet_indices
        self.full_signal_chains = full_signal_chains
        self.coordinates = coordinates
        self.shape = kernel_indices.shape
        self._set_chain_arrays(rows or [], info or {})

    # ------------------------------------------------------------------
    # Per-polarization data. Each grid position has one kernel index and two
    # analog chains (P1, P2), which reach different SNAP inputs and so carry
    # different packet indices. These arrays add a polarization axis
    # (0 = P1, 1 = P2) to the grid arrays above.
    # ------------------------------------------------------------------

    #: Order of the last axis of ``cable_length_m`` and ``cable_delay_ns``.
    CABLE_SECTIONS = ("short_coax", "long_coax", "jumper")

    def _set_chain_arrays(self, rows: list, info: dict) -> None:
        n_rows, n_cols = self.shape
        self.rows = rows
        self.as_of = info.get("as_of")
        self.last_event_time = info.get("last_event_time")
        self.enu_reference = info.get("enu_reference")
        self.enu_reference_point = info.get("enu_reference_point")

        self.packet_index = np.full((n_rows, n_cols, 2), -1, dtype=np.int32)
        self.snap_port = np.full((n_rows, n_cols, 2), None, dtype=object)
        self.chain = np.full((n_rows, n_cols, 2), None, dtype=object)
        self.chain_complete = np.zeros((n_rows, n_cols, 2), dtype=bool)
        self.standard_cabling = np.ones((n_rows, n_cols, 2), dtype=bool)
        self.cable_length_m = np.full((n_rows, n_cols, 2, 3), np.nan)
        self.cable_delay_ns = np.full((n_rows, n_cols, 2, 3), np.nan)
        self.lna_to_backboard_delay_ns = np.full((n_rows, n_cols, 2), np.nan)
        self.backboard_to_snap_delay_ns = np.full((n_rows, n_cols, 2), np.nan)
        self.enu = np.full((n_rows, n_cols, 3), np.nan)

        def number(value):
            return np.nan if value is None else value

        self._by_packet_index = {}
        self._row_at = {}
        for r in rows:
            i, j, k = r["row"], r["col"], r["pol"] - 1
            self._row_at[(i, j, k)] = r
            self.chain[i, j, k] = r["chain"]
            self.snap_port[i, j, k] = r["snap_port"]
            self.chain_complete[i, j, k] = r["chain_complete"]
            self.standard_cabling[i, j, k] = r["standard_cabling"]
            self.cable_length_m[i, j, k] = [number(v) for v in r["cable_length_m"]]
            self.cable_delay_ns[i, j, k] = [number(v) for v in r["cable_delay_ns"]]
            self.lna_to_backboard_delay_ns[i, j, k] = number(r["lna_to_backboard_delay_ns"])
            self.backboard_to_snap_delay_ns[i, j, k] = number(r["backboard_to_snap_delay_ns"])
            if r["enu"] is not None:
                self.enu[i, j] = r["enu"]
            if r["packet_index"] is not None:
                self.packet_index[i, j, k] = r["packet_index"]
                self._by_packet_index[r["packet_index"]] = r

    def _chain_info(self, row: int, col: int, pol_index: int) -> Optional[dict]:
        """One chain's details for the lookup methods, or None if not built."""
        r = self._row_at.get((int(row), int(col), pol_index))
        if r is None:
            return None
        return {
            "polarization": f"P{r['pol']}",
            "packet_index": r["packet_index"],
            "snap_port": r["snap_port"],
            "snap_board_info": r["board"],
            "chain": list(r["chain"]),
            "chain_complete": r["chain_complete"],
            "standard_cabling": r["standard_cabling"],
            "cable_part": r["cable_part"],
            "cable_type": r["cable_type"],
            "cable_length_m": r["cable_length_m"],
            "cable_delay_ns": r["cable_delay_ns"],
            "lna_to_backboard_delay_ns": r["lna_to_backboard_delay_ns"],
            "backboard_to_snap_delay_ns": r["backboard_to_snap_delay_ns"],
        }

    def get_by_packet_index(self, packet_index: int) -> Optional[dict]:
        """Everything about the analog chain that feeds a packet index.

        Returns None if no scanned chain reaches that input, otherwise a
        dict with the position (``grid_code``, ``kernel_index``, ``ns``,
        ``ew``, ``antenna_number``, ``latitude``, ``longitude``, ``height``,
        ``enu``) and the chain (``polarization``, ``packet_index``,
        ``snap_port``, ``snap_board_info``, ``chain``, ``chain_complete``,
        ``standard_cabling``, ``cable_part``, ``cable_type``,
        ``cable_length_m``, ``cable_delay_ns``,
        ``lna_to_backboard_delay_ns``, ``backboard_to_snap_delay_ns``).
        The three cable values are (short coax, long coax, jumper).
        """
        r = self._by_packet_index.get(int(packet_index))
        if r is None:
            return None
        result = {
            "grid_code": r["grid_code"],
            "kernel_index": r["kernel_index"],
            "ns": r["row"],
            "ew": r["col"],
            "antenna_number": r["antenna"] or "",
            "latitude": r["latitude"],
            "longitude": r["longitude"],
            "height": r["height"],
            "enu": r["enu"],
        }
        result.update(self._chain_info(r["row"], r["col"], r["pol"] - 1))
        return result

    def to_input_table(self) -> list:
        """One flat dict per analog chain, in grid order (P1 before P2).

        Every grid position is included, also those with no antenna or no
        scanned chain (``packet_index`` is then None). The three cables are
        spread into ``short_coax_*``, ``long_coax_*`` and ``jumper_*``
        columns, so the table can be written straight to a file.
        """
        table = []
        for r in self.rows:
            enu = r["enu"] or (None, None, None)
            port = r["snap_port"] or (None, None, None)
            board = r["board"] or {}
            flat = {
                "packet_index": r["packet_index"],
                "kernel_index": r["kernel_index"],
                "grid_code": r["grid_code"],
                "polarization": f"P{r['pol']}",
                "antenna": r["antenna"],
                "latitude": r["latitude"],
                "longitude": r["longitude"],
                "height": r["height"],
                "east_m": enu[0],
                "north_m": enu[1],
                "up_m": enu[2],
                "snap_chassis": port[0],
                "snap_slot": port[1],
                "snap_adc": port[2],
                "feng_id": board.get("feng_id"),
                "chain_complete": r["chain_complete"],
                "standard_cabling": r["standard_cabling"],
                "chain": " > ".join(r["chain"]),
            }
            for n, section in enumerate(self.CABLE_SECTIONS):
                flat[f"{section}"] = r["cable_part"][n]
                flat[f"{section}_type"] = r["cable_type"][n]
                flat[f"{section}_length_m"] = r["cable_length_m"][n]
                flat[f"{section}_delay_ns"] = r["cable_delay_ns"][n]
            flat["lna_to_backboard_delay_ns"] = r["lna_to_backboard_delay_ns"]
            flat["backboard_to_snap_delay_ns"] = r["backboard_to_snap_delay_ns"]
            table.append(flat)
        return table

    def save(self, path: str) -> str:
        """Write the per-chain table to a file and return the path.

        ``.json`` writes the table together with what it was built from
        (``as_of``, time of the last scan included, east/north/up
        reference); any other extension writes CSV. A program that only
        needs the mapping can load this file without CAsMan or a database.
        """
        import csv
        import json

        table = self.to_input_table()
        info = {
            "as_of": self.as_of,
            "last_event_time": self.last_event_time,
            "enu_reference": self.enu_reference,
            "enu_reference_point": self.enu_reference_point,
            "cable_sections": list(self.CABLE_SECTIONS),
        }
        if str(path).lower().endswith(".json"):
            with open(path, "w", encoding="utf-8") as f:
                json.dump({"info": info, "inputs": table}, f, indent=1)
        else:
            with open(path, "w", newline="", encoding="utf-8") as f:
                f.write("".join(f"# {key}: {value}\n" for key, value in info.items()))
                writer = csv.DictWriter(f, fieldnames=list(table[0].keys()) if table else [])
                writer.writeheader()
                writer.writerows(table)
        return str(path)
    
    def get_by_kernel_index(self, kernel_idx: int) -> Optional[dict]:
        """Get information for a specific kernel index.
        
        Parameters
        ----------
        kernel_idx : int
            Kernel index to query (0-255)
        
        Returns
        -------
        dict or None
            Dictionary with keys: 'grid_code', 'antenna_number', 'snap_port', 
            'snap_board_info', 'ns', 'ew'. Returns None if kernel_idx is out of 
            range or unmapped.
            
            snap_board_info dict contains: 'ip_address', 'mac_address', 
            'serial_number', 'feng_id', 'packet_index', 'adc_input'
        """
        # Check if kernel_idx is valid
        if kernel_idx < 0:
            return None
        
        # Find position of kernel_idx in array
        positions = np.where(self.kernel_indices == kernel_idx)
        if len(positions[0]) == 0:
            return None
        
        row, col = positions[0][0], positions[1][0]
        
        snap_port = self.snap_ports[row, col]
        snap_tuple = tuple(snap_port) if snap_port is not None else None
        
        board_info = None
        if self.snap_board_info is not None:
            board_info = self.snap_board_info[row, col]
        
        # Get coordinates
        lat, lon, hgt = None, None, None
        if self.coordinates is not None:
            lat = float(self.coordinates[row, col, 0])
            lon = float(self.coordinates[row, col, 1])
            hgt = float(self.coordinates[row, col, 2])
        
        return {
            'grid_code': self.grid_codes[row, col],
            'antenna_number': self.antenna_numbers[row, col],
            'snap_port': snap_tuple,
            'snap_board_info': board_info,
            'ns': int(row),
            'ew': int(col),
            'latitude': lat,
            'longitude': lon,
            'height': hgt,
            'enu': None if np.isnan(self.enu[row, col, 0]) else tuple(float(v) for v in self.enu[row, col]),
            'p1': self._chain_info(row, col, 0),
            'p2': self._chain_info(row, col, 1),
        }
    
    def get_by_grid_code(self, grid_code: str) -> Optional[dict]:
        """Get information for a specific grid code.
        
        Parameters
        ----------
        grid_code : str
            Grid code to query (e.g., 'CN021E01')
        
        Returns
        -------
        dict or None
            Dictionary with keys: 'kernel_index', 'antenna_number', 'snap_port', 
            'snap_board_info', 'ns', 'ew'. Returns None if grid_code not found 
            or unmapped.
            
            snap_board_info dict contains: 'ip_address', 'mac_address', 
            'serial_number', 'feng_id', 'packet_index', 'adc_input'
        """
        # Find position of grid_code in array
        positions = np.where(self.grid_codes == grid_code.upper())
        if len(positions[0]) == 0:
            return None
        
        row, col = positions[0][0], positions[1][0]
        kernel_idx = self.kernel_indices[row, col]
        
        if kernel_idx == -1:
            return None
        
        snap_port = self.snap_ports[row, col]
        snap_tuple = tuple(snap_port) if snap_port is not None else None
        
        board_info = None
        if self.snap_board_info is not None:
            board_info = self.snap_board_info[row, col]
        
        # Get coordinates
        lat, lon, hgt = None, None, None
        if self.coordinates is not None:
            lat = float(self.coordinates[row, col, 0])
            lon = float(self.coordinates[row, col, 1])
            hgt = float(self.coordinates[row, col, 2])
        
        return {
            'kernel_index': int(kernel_idx),
            'antenna_number': self.antenna_numbers[row, col],
            'snap_port': snap_tuple,
            'snap_board_info': board_info,
            'ns': int(row),
            'ew': int(col),
            'latitude': lat,
            'longitude': lon,
            'height': hgt,
            'enu': None if np.isnan(self.enu[row, col, 0]) else tuple(float(v) for v in self.enu[row, col]),
            'p1': self._chain_info(row, col, 0),
            'p2': self._chain_info(row, col, 1),
        }
    
    def __repr__(self) -> str:
        """String representation of kernel index array."""
        return f"KernelIndexArray(shape={self.shape}, mapped_positions={np.sum(self.kernel_indices >= 0)})"
    
    def plot_positions(self, show: bool = True):
        """Plot grid positions with labeled axes.
        
        Shows a scatter plot of all grid positions with coordinates.
        Labels major rows (S21, S10, C00, N10, N21) and all columns (E01-E06).
        
        Parameters
        ----------
        show : bool, optional
            If True, display the plot immediately (default: True).
            If False, return the figure and axes for further customization.
        
        Returns
        -------
        tuple of (fig, ax) if show=False, None otherwise
        
        Examples
        --------
        >>> array_map = get_array_index_map()
        >>> array_map.plot_positions()  # Display plot
        
        >>> fig, ax = array_map.plot_positions(show=False)
        >>> ax.set_title('Custom Title')
        >>> plt.show()
        """
        if not HAS_MATPLOTLIB:
            raise ImportError("matplotlib is required for plotting. Install with: pip install matplotlib")
        
        if self.coordinates is None:
            raise ValueError("No coordinate data available. Load coordinates first.")
        
        # Extract coordinates and convert to local meters
        n_rows, n_cols = self.shape
        
        # Find CC000E01 as reference point
        ref_lat, ref_lon = None, None
        for row in range(n_rows):
            for col in range(n_cols):
                if self.grid_codes[row, col] == 'CC000E01':
                    ref_lat = self.coordinates[row, col, 0]
                    ref_lon = self.coordinates[row, col, 1]
                    break
            if ref_lat is not None:
                break
        
        if ref_lat is None:
            raise ValueError("Reference point CC000E01 not found")
        
        # Convert to local Easting/Northing in meters relative to CC000E01
        # At ~37° latitude: 1° lat ≈ 111,132 m, 1° lon ≈ 88,649 m
        meters_per_deg_lat = 111132.0
        meters_per_deg_lon = 88649.0  # at 37° latitude
        
        eastings = []
        northings = []
        grid_codes = []
        has_full_chain = []  # Track which positions have full signal chains
        
        for row in range(n_rows):
            for col in range(n_cols):
                grid_code = self.grid_codes[row, col]
                if grid_code:  # Skip empty positions
                    lat = self.coordinates[row, col, 0]
                    lon = self.coordinates[row, col, 1]
                    if lat != 0.0 or lon != 0.0:  # Skip zero coordinates
                        # Convert to meters relative to reference
                        easting = (lon - ref_lon) * meters_per_deg_lon
                        northing = (lat - ref_lat) * meters_per_deg_lat
                        eastings.append(easting)
                        northings.append(northing)
                        grid_codes.append(grid_code)
                        # Check if this position has a full signal chain
                        has_full_chain.append(self.full_signal_chains[row, col] if self.full_signal_chains is not None else False)
        
        # Create figure
        fig, ax = plt.subplots(figsize=(10, 10))
        
        # Separate points by chain status for color coding
        if has_full_chain:
            full_chain_east = [eastings[i] for i in range(len(eastings)) if has_full_chain[i]]
            full_chain_north = [northings[i] for i in range(len(northings)) if has_full_chain[i]]
            no_chain_east = [eastings[i] for i in range(len(eastings)) if not has_full_chain[i]]
            no_chain_north = [northings[i] for i in range(len(northings)) if not has_full_chain[i]]
            
            # Plot antennas with full signal chains in green
            ax.scatter(full_chain_east, full_chain_north, c='green', s=15, alpha=0.8, zorder=3, marker='s', label='Full Signal Chain')
            # Plot antennas without full chains in red
            ax.scatter(no_chain_east, no_chain_north, c='red', s=15, alpha=0.5, zorder=2, marker='s', label='Incomplete Chain')
            ax.legend(loc='upper right', fontsize=10)
        else:
            # Fallback if full_signal_chains is not available
            ax.scatter(eastings, northings, c='blue', s=15, alpha=0.6, zorder=2, marker='s')
        
        # Parse grid codes to find specific points for labeling
        label_points = {}
        for i, grid_code in enumerate(grid_codes):
            # Extract row and column info
            if grid_code.startswith('CN'):
                row_label = f"N{grid_code[2:5]}"
            elif grid_code.startswith('CS'):
                row_label = f"S{grid_code[2:5]}"
            else:  # CC
                row_label = f"C{grid_code[2:5]}"
            
            col_num = int(grid_code[-2:])
            col_label = f"E{col_num:02d}"
            
            # Store points we want to label
            key = (row_label, col_label)
            label_points[key] = (eastings[i], northings[i])
        
        # Label major rows on the left (at E01)
        major_rows = ['N21', 'N10', 'C00', 'S10', 'S21']
        for row_label in major_rows:
            row_key = f"{row_label[0]}{int(row_label[1:]):03d}"
            key = (row_key, 'E01')
            if key in label_points:
                east, north = label_points[key]
                ax.annotate(row_label, xy=(east, north), xytext=(-15, 0),
                           textcoords='offset points', ha='right', va='center',
                           fontsize=10, fontweight='bold', color='darkred')
        
        # Label select columns on top to avoid overlap (E01, E03, E05)
        for col in [1, 3, 5]:
            col_label = f"E{col:02d}"
            key = ('N021', col_label)
            if key in label_points:
                east, north = label_points[key]
                ax.annotate(col_label, xy=(east, north), xytext=(0, 15),
                           textcoords='offset points', ha='center', va='bottom',
                           fontsize=8, fontweight='bold', color='darkblue', rotation=0)
        
        # Annotate CC000E01 with geographic coordinates
        key = ('C000', 'E01')
        if key in label_points:
            east, north = label_points[key]
            geo_text = f'CC000E01\n({ref_lat:.6f}°, {ref_lon:.6f}°)'
            ax.annotate(geo_text, xy=(east, north), xytext=(-20, -10),
                       textcoords='offset points', ha='right', va='top',
                       fontsize=8, color='green',
                       bbox=dict(boxstyle='round,pad=0.3', facecolor='yellow', alpha=0.7),
                       arrowprops=dict(arrowstyle='->', color='green', lw=1))
        
        # Styling
        ax.set_xlabel('Easting (m)', fontsize=12, fontweight='bold')
        ax.set_ylabel('Northing (m)', fontsize=12, fontweight='bold')
        ax.set_title('CASM Grid Positions (Local Coordinates)', fontsize=14, fontweight='bold')
        ax.grid(True, alpha=0.3, linestyle='--')
        ax.set_aspect('equal', adjustable='datalim')
                
        plt.tight_layout()
        
        if show:
            plt.show()
            return None
        else:
            return fig, ax


def grid_to_kernel_index(
    grid_code: str, array_name: str = "core"
) -> Optional[int]:
    """Convert grid coordinate to kernel index.
    
    Parameters
    ----------
    grid_code : str
        Grid position code (e.g., 'CN021E01')
    array_name : str, optional
        Name of array in config (default: 'core')
    
    Returns
    -------
    int or None
        Kernel index (0-255) if position is mapped, None otherwise
    
    Examples
    --------
    >>> grid_to_kernel_index('CN021E01')
    0
    >>> grid_to_kernel_index('CN021E06')
    5
    >>> grid_to_kernel_index('CS021E04')
    255
    >>> grid_to_kernel_index('CS021E06')  # Not mapped
    None
    """
    # Check if kernel index is enabled for this array (default: True for core)
    default_enabled = array_name == "core"  # Core array enabled by default
    enabled = get_config(f"grid.{array_name}.kernel_index.enabled", default_enabled)
    if not enabled:
        return None
    
    # Parse grid code
    try:
        position = parse_grid_code(grid_code)
    except ValueError:
        return None
    
    # Get kernel index configuration
    max_index = get_config(f"grid.{array_name}.kernel_index.max_index", 255)
    start_row = get_config(f"grid.{array_name}.kernel_index.start_row", 21)
    start_column = get_config(f"grid.{array_name}.kernel_index.start_column", 1)
    
    # Get array dimensions
    north_rows = get_config(f"grid.{array_name}.north_rows", 21)
    south_rows = get_config(f"grid.{array_name}.south_rows", 21)
    east_columns = get_config(f"grid.{array_name}.east_columns", 6)
    
    # Convert grid position to array indices
    # Map row_offset: north_rows (N021) -> 0, ..., 0 (C000) -> north_rows, ..., -south_rows (S021) -> north_rows + south_rows
    if position.direction == 'N':
        array_row = north_rows - position.offset
    elif position.direction == 'C':
        array_row = north_rows
    else:  # 'S'
        array_row = north_rows + position.offset
    
    # Map east_col: 1 (E01) -> 0, 2 (E02) -> 1, ...
    array_col = position.east_col - 1
    
    # Check if position is within bounds
    if array_row < 0 or array_row >= (north_rows + south_rows + 1):
        return None
    if array_col < 0 or array_col >= east_columns:
        return None
    
    # Calculate kernel index using row-major ordering
    kernel_idx = array_row * east_columns + array_col
    
    # Check if kernel index exceeds maximum
    if kernel_idx > max_index:
        return None
    
    return kernel_idx


def kernel_index_to_grid(
    kernel_idx: int, array_name: str = "core"
) -> Optional[str]:
    """Convert kernel index to grid coordinate.
    
    Parameters
    ----------
    kernel_idx : int
        Kernel index (0-255)
    array_name : str, optional
        Name of array in config (default: 'core')
    
    Returns
    -------
    str or None
        Grid position code (e.g., 'CN021E01') if valid, None otherwise
    
    Examples
    --------
    >>> kernel_index_to_grid(0)
    'CN021E01'
    >>> kernel_index_to_grid(5)
    'CN021E06'
    >>> kernel_index_to_grid(255)
    'CS021E04'
    >>> kernel_index_to_grid(256)  # Out of range
    None
    """
    # Check if kernel index is enabled for this array
    enabled = get_config(f"grid.{array_name}.kernel_index.enabled", False)
    if not enabled:
        return None
    
    # Get kernel index configuration
    max_index = get_config(f"grid.{array_name}.kernel_index.max_index", 255)
    
    # Check if kernel index is valid
    if kernel_idx < 0 or kernel_idx > max_index:
        return None
    
    # Get array dimensions
    north_rows = get_config(f"grid.{array_name}.north_rows", 21)
    south_rows = get_config(f"grid.{array_name}.south_rows", 21)
    east_columns = get_config(f"grid.{array_name}.east_columns", 6)
    array_id = get_config(f"grid.{array_name}.array_id", "C")
    
    # Convert kernel index to array indices (row-major order)
    array_row = kernel_idx // east_columns
    array_col = kernel_idx % east_columns
    
    # Convert array indices to grid position
    # Map array_row: 0 -> N021, ..., north_rows -> C000, ..., north_rows + south_rows -> S021
    if array_row < north_rows:
        direction = 'N'
        offset = north_rows - array_row
    elif array_row == north_rows:
        direction = 'C'
        offset = 0
    else:
        direction = 'S'
        offset = array_row - north_rows
    
    # Map array_col: 0 -> E01, 1 -> E02, ...
    east_col = array_col + 1
    
    # Format grid code
    try:
        grid_code = format_grid_code(array_id, direction, offset, east_col)
        return grid_code
    except ValueError:
        return None


def get_array_index_map(
    array_name: str = "core",
    *,
    db_dir: Optional[str] = None,
    as_of=None,
    reference=None,
) -> "KernelIndexArray":
    """Get complete kernel index mapping with antenna and SNAP port information.

    Arrays are sized according to the array configuration:
    (north_rows + south_rows + 1) x east_columns, 43 x 6 for the core.

    Parameters
    ----------
    array_name : str, optional
        Name of array in config (default: 'core')
    db_dir : str, optional
        Custom database directory for testing
    as_of : str or datetime, optional
        Build the map from the connections live at this time
        ('YYYY-MM-DD' or 'YYYY-MM-DD HH:MM:SS') instead of now. Antenna
        positions keep no history: positions assigned later are left out,
        but an antenna that was since replaced is not known.
    reference : str or (lat, lon, height), optional
        Origin of the east/north/up coordinates: a grid code or a WGS84
        point. Defaults to config ``grid.core.enu_reference``, else CC000E01.

    Returns
    -------
    KernelIndexArray
        Grid arrays (one value per position; SNAP values are those of P1):

        - kernel_indices: int array, -1 for unmapped positions
        - grid_codes: str array
        - antenna_numbers: str array, empty string for unassigned positions
        - snap_ports: tuples (chassis, slot, port) of the P1 chain, or None
        - snap_board_info: dicts (ip_address, mac_address, serial_number,
          feng_id, packet_index, adc_input) of the P1 chain, or None
        - packet_indices: P1 packet index, -1 if not connected
        - full_signal_chains: True where the P1 chain reaches a SNAP board
        - coordinates: (n_rows, n_cols, 3) latitude, longitude, height

        Per-polarization arrays, last axis 0 = P1, 1 = P2. A position has
        one kernel index and two chains with different packet indices:

        - packet_index: (n_rows, n_cols, 2), -1 if not connected
        - snap_port: (chassis, slot, adc) tuples or None
        - chain: the scanned parts, antenna first
        - chain_complete: True where the chain reaches a SNAP input
        - standard_cabling: False where the chain is on an input other
          than the one its position is wired for
        - cable_length_m, cable_delay_ns: (n_rows, n_cols, 2, 3), the
          three cable sections in the order (short coax, long coax, jumper)
        - lna_to_backboard_delay_ns: short coax + long coax
        - backboard_to_snap_delay_ns: the jumper
        - enu: (n_rows, n_cols, 3) east, north, up in metres from
          ``enu_reference`` (NaN where a position has no coordinates)

        Also ``as_of``, ``last_event_time`` (latest scan included),
        ``get_by_packet_index()``, ``to_input_table()`` and ``save(path)``.

    Examples
    --------
    >>> kernel_data = get_array_index_map()
    >>> kernel_data.shape
    (43, 6)
    >>> kernel_data.kernel_indices[0, 0]  # CN021E01
    0
    >>> kernel_data.packet_index[0, 0]    # its P1 and P2 chains
    array([0, 1], dtype=int32)
    >>> kernel_data.cable_delay_ns[0, 0, 0]  # P1: short coax, long coax, jumper
    array([ 5.054, 73.384,  2.194])
    >>> kernel_data.get_by_packet_index(1)['polarization']
    'P2'
    """
    # Sync databases on first call (includes logging via sync_databases)
    from casman.antenna.sync import sync_databases

    sync_databases(quiet=True)

    # Check if kernel index is enabled for this array (default: True for core)
    default_enabled = array_name == "core"  # Core array enabled by default
    enabled = get_config(f"grid.{array_name}.kernel_index.enabled", default_enabled)
    if not enabled:
        raise ValueError(f"Kernel index mapping not enabled for array '{array_name}'")

    from casman.antenna.inputs import build_input_table

    rows, info = build_input_table(array_name, db_dir=db_dir, as_of=as_of, reference=reference)

    n_rows = max(r["row"] for r in rows) + 1
    n_cols = max(r["col"] for r in rows) + 1

    kernel_indices = np.full((n_rows, n_cols), -1, dtype=np.int16)
    grid_codes = np.full((n_rows, n_cols), "", dtype=object)
    antenna_numbers = np.full((n_rows, n_cols), "", dtype=object)
    snap_ports = np.full((n_rows, n_cols), None, dtype=object)
    snap_board_info = np.full((n_rows, n_cols), None, dtype=object)
    packet_indices = np.full((n_rows, n_cols), -1, dtype=np.int16)
    full_signal_chains = np.zeros((n_rows, n_cols), dtype=bool)
    coordinates = np.zeros((n_rows, n_cols, 3), dtype=np.float64)

    for r in rows:
        if r["pol"] != 1:
            continue  # the grid arrays describe the position and its P1 chain
        i, j = r["row"], r["col"]
        grid_codes[i, j] = r["grid_code"]
        if r["kernel_index"] is not None:
            kernel_indices[i, j] = r["kernel_index"]
        if r["latitude"] is not None:
            coordinates[i, j] = (r["latitude"], r["longitude"], r["height"])
        if r["antenna"]:
            antenna_numbers[i, j] = r["antenna"]
        if r["snap_port"] is not None:
            snap_ports[i, j] = r["snap_port"]
            board = r["board"]
            if board:
                packet = r["packet_index"] if r["packet_index"] is not None else -1
                snap_board_info[i, j] = {
                    "ip_address": board.get("ip_address", ""),
                    "mac_address": board.get("mac_address", ""),
                    "serial_number": board.get("serial_number", ""),
                    "feng_id": board.get("feng_id", -1),
                    "packet_index": packet,
                    "adc_input": r["snap_port"][2],
                }
                if packet >= 0:
                    packet_indices[i, j] = packet
                    full_signal_chains[i, j] = True

    return KernelIndexArray(
        kernel_indices=kernel_indices,
        grid_codes=grid_codes,
        antenna_numbers=antenna_numbers,
        snap_ports=snap_ports,
        snap_board_info=snap_board_info,
        packet_indices=packet_indices,
        full_signal_chains=full_signal_chains,
        coordinates=coordinates,
        rows=rows,
        info=info,
    )


__all__ = [
    "KernelIndexArray",
    "grid_to_kernel_index",
    "kernel_index_to_grid",
    "get_array_index_map",
]
