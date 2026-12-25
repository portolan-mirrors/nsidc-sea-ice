"""Per-pole facts used by the generator. Each one cites where it comes from.

UG = NSIDC G02202 v6 user guide,
https://nsidc.org/sites/default/files/documents/user-guide/g02202-v006-userguide.pdf
"""
from __future__ import annotations

POLE = {
    "north": {
        "title": "Sea ice concentration, Northern Hemisphere (NOAA/NSIDC CDR v6)",
        "region": "Arctic",
        "hemisphere": "Northern Hemisphere",
        "grid_name": "NSIDC Sea Ice Polar Stereographic North",
        "epsg": "EPSG:3411",                      # UG table 12
        "shape": [448, 304],                      # UG table 12
        # x, y of the upper-left corner and the 25 km cell (UG table 12)
        "transform": [25000.0, 0.0, -3850000.0, 0.0, -25000.0, 5850000.0],
        "file_prefix": "sic_psn25",
        # the month of the annual extent minimum
        "minimum_month": 9,
        "minimum_label": "September",
        "palette_note": "navy open water through steel blues to white ice",
    },
    "south": {
        "title": "Sea ice concentration, Southern Hemisphere (NOAA/NSIDC CDR v6)",
        "region": "Antarctic",
        "hemisphere": "Southern Hemisphere",
        "grid_name": "NSIDC Sea Ice Polar Stereographic South",
        "epsg": "EPSG:3412",
        "shape": [332, 316],
        "transform": [25000.0, 0.0, -3950000.0, 0.0, -25000.0, 4350000.0],
        "file_prefix": "sic_pss25",
        "minimum_month": 2,
        "minimum_label": "February",
        "palette_note": "deep teal open water through sea greens to white ice",
    },
}

# Sensor codes in the file names, with the platform and instrument (UG table 13).
SENSORS = {
    "n07": ("Nimbus-7", "SMMR"),
    "F08": ("DMSP 5D-2/F8", "SSM/I"),
    "F11": ("DMSP 5D-2/F11", "SSM/I"),
    "F13": ("DMSP 5D-2/F13", "SSM/I"),
    "F17": ("DMSP 5D-3/F17", "SSMIS"),
    "am2": ("GCOM-W1", "AMSR2"),
}

# The first full year of the record, whose minimum month the comparison style shows.
FIRST_FULL_YEAR = 1979

# NSIDC's ancillary grid files, linked from each collection. NSIDC publishes
# no checksum for them, so the MD5 was computed from the bytes on 2026-12-25.
# tools/sync.py fails when the listing shows a different size or date, so a
# changed file is noticed and these values are updated by hand.
ANCILLARY = {
    "north": {"name": "G02202-ancillary-psn25-v06r00.nc", "size": 3891495,
              "md5": "0f3ac9b5c1d73a9642a91653962b5f49", "mtime": "2025-10-09T20:21:00Z"},
    "south": {"name": "G02202-ancillary-pss25-v06r00.nc", "size": 2992110,
              "md5": "2ac72707c07ecfc26a8f0aa37c937620", "mtime": "2025-10-09T20:21:00Z"},
}
