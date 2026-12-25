"""Paths and constants shared by the tools."""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WORK = ROOT / "work"
CATALOG = ROOT / "catalog"

# The upstream: NOAA@NSIDC's public HTTPS server. No login, range reads
# supported, but no CORS headers, so a browser cannot read it. Every NetCDF is
# therefore copied byte for byte to this mirror's bucket (tools/publish_data.py)
# and the catalog points at the copy; NSIDC's URL stays as a `via` link.
UPSTREAM = "https://noaadata.apps.nsidc.org/NOAA/G02202_V6"
UPSTREAM_STAC = f"{UPSTREAM}/stac/catalog.json"
UPSTREAM_COLLECTION = f"{UPSTREAM}/stac/sea-ice-concentration/collection.json"
LANDING = "https://nsidc.org/data/g02202/versions/6"
DOI = "10.7265/b18j-z797"
DOI_URL = f"https://doi.org/{DOI}"

POLES = ("north", "south")
FREQS = ("daily", "monthly")

LISTING = WORK / "listing.parquet"        # upstream listing (tools/listing.py)
FILES = WORK / "files.parquet"            # per-file scan state (tools/scan.py)

PUBLIC_BASE = "https://data.source.coop/portolan-mirrors/nsidc-sea-ice"


def hosted_rel(url: str) -> str:
    """The bucket path (under PUBLIC_BASE) of the copy of an NSIDC file.

    <pole>/{daily/<year>,monthly}/<name> -> <pole>/netcdf/{daily/<year>,monthly}/<name>
    ancillary/<name>                     -> ancillary/<name>
    """
    if not url.startswith(UPSTREAM + "/"):
        raise ValueError(f"{url} is outside {UPSTREAM}")
    rest = url[len(UPSTREAM) + 1:]
    head, sub = rest.split("/", 1)
    if head == "ancillary":
        return rest
    if head not in POLES or not sub.startswith(("daily/", "monthly/")):
        raise ValueError(f"{url}: not a daily or monthly NetCDF")
    return f"{head}/netcdf/{sub}"


def hosted_url(url: str) -> str:
    """The public URL of the copy of an NSIDC file."""
    return f"{PUBLIC_BASE}/{hosted_rel(url)}"


REPO = "https://github.com/portolan-mirrors/nsidc-sea-ice"
ABOUT = "https://source.coop/portolan-mirrors/nsidc-sea-ice"
BROWSER = "https://browser.portolan-sdi.org/#/external/"


def browser_url(rel: str) -> str:
    """The data browser page for a published JSON document."""
    return BROWSER + f"{PUBLIC_BASE}/{rel}".split("://", 1)[1]


def nav_links(rel: str) -> list[dict]:
    """The navigation links every catalog and collection carries."""
    return [
        {"rel": "alternate", "href": browser_url(rel), "type": "text/html",
         "title": "Open in the data browser"},
        {"rel": "vcs", "href": REPO, "type": "text/html", "title": "Source repository"},
        {"rel": "issues", "href": REPO + "/issues", "type": "text/html",
         "title": "Report a problem"},
        {"rel": "about", "href": ABOUT, "type": "text/html",
         "title": "Hosting repository on Source Cooperative"},
    ]


def nav_markdown(rel: str) -> str:
    return (f"[Open in data browser]({browser_url(rel)}) · [Source repository]({REPO}) · "
            f"[Report a problem]({REPO}/issues) · [Hosting repository]({ABOUT})")
