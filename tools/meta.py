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
        # README prose. The extents are the outputs of the recipes in
        # catalog/north/AGENTS.md and catalog/south/AGENTS.md (historical
        # months, checked weekly by tests/test_doc_queries.py).
        "story": (
            "Sea ice covers much of the Arctic Ocean and its marginal seas for most of the "
            "year and shrinks to its annual low in September. In this record the monthly-mean "
            "extent (the area of cells at or above 15 %) of 2025 peaked at 14.33 million km2 "
            "in March and fell to 4.96 million km2 in September. The September extent was "
            "7.43 million km2 in 1979 and, from 1979 to 2025, was lowest in 2012, at 3.73 "
            "million km2; the "
            "[agent guide](AGENTS.md#recipes) computes every year. The sensors never see the "
            "area right around the North Pole, which NSIDC fills by interpolation."),
        # Quickstart: month, comment, stated output (checked weekly)
        "quick": ("2012-09-01", "the lowest September from 1979 to 2025",
                  "valid cells 67403 with ice (15 % or more) 5673"),
        "schema_note": ("North only: bit 128 of the QA flags marks melt, and each NetCDF's "
                        "`cdr_supplementary` group adds the melt-onset day (UG, section 1.3.4)."),
        "agents_teaser": ("the September extent of every year from 1979, the 2025 daily minimum "
                          "with the sensor that saw it, and an item query"),
        "limitations": [
            "The pole hole, the area around the North Pole that the sensors do not see, is "
            "filled by spatial interpolation, and its size changes with the sensor, from "
            "1.193 million km2 for SMMR to 0.0292 million km2 for SSMIS (UG, table 10). NSIDC "
            "advises caution with it in trends and climatologies (UG, section 1.4.1).",
            "The grid (EPSG:3411, Hughes 1980 ellipsoid) has true scale at 70 N, so a cell's "
            "true area varies across the grid; weight by cell area (the agent guide shows how).",
        ],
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
        "story": (
            "Antarctic sea ice surrounds the continent and most of it melts each summer: in "
            "this record the monthly-mean extent (the area of cells at or above 15 %) of 2025 "
            "fell to 2.49 million km2 in February and grew to 18.28 million km2 in September, "
            "more than seven times as much. From 1979 to 2026 the February extent was lowest "
            "in 2023, at 2.05 "
            "million km2, and the mean of the Februaries 2017 to 2026 (2.67 million km2) is "
            "below that of 1979 to 1988 (3.38); the [agent guide](AGENTS.md#recipes) "
            "computes both. The South Pole is on land, so the grid has no pole hole."),
        "quick": ("2023-02-01", "the lowest February from 1979 to 2026",
                  "valid cells 83019 with ice (15 % or more) 3272"),
        "schema_note": ("South files never set bit 128 of the QA flags (melt is detected in "
                        "the north only) and have no melt-onset variable (UG, section 1.3.4)."),
        "agents_teaser": ("the February extent from 1979, the 2025 daily maximum, the global "
                          "extent of both poles joined on time, and an item query"),
        "limitations": [
            "There is no pole hole; the continent is fill (NaN).",
            "The grid (EPSG:3412, Hughes 1980 ellipsoid) has true scale at 70 S; weight by "
            "cell area. The user guide's table 12 gives 331 rows, but the files have 332.",
        ],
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


# The thumbnail's sector (west, south, east, north), about 3:2 in Web Mercator:
# the Eurasian Arctic from the Greenland Sea to the Laptev Sea, and the Weddell
# Sea with the Antarctic Peninsula. tools/render_thumbnail.py frames it.
THUMBNAIL_WINDOW = {
    "north": (-18.0, 60.0, 138.0, 85.0),
    "south": (-91.0, -80.0, 31.0, -50.0),
}
