"""Shared configuration and paths for the FIR referee-stats pipeline."""
from __future__ import annotations

import os
import re
from pathlib import Path

# --- Source (FIR WordPress REST API) -------------------------------------------------
BASE_URL = "https://www.federugby.it"
API = f"{BASE_URL}/wp-json/wp/v2"

# Taxonomy/post-type names of the iQuii Sport document manager used by federugby.it.
TAX_CATEGORIES = "categorie_documenti"   # folder taxonomy
CPT_DOCUMENTS = "iqs_documenti"          # document custom post type

# The folder tree we target: "Giudice Sportivo" -> "<season>" -> categories.
# Override via --season CLI flag or FIR_SEASON environment variable.
ROOT_FOLDER_NAME = "Giudice Sportivo"
SEASON_FOLDER_NAME = os.environ.get("FIR_SEASON", "Stagione Sportiva 2025/26")

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/120.0 Safari/537.36"
    ),
    "Accept": "application/json, text/html;q=0.9,*/*;q=0.8",
}

REQUEST_TIMEOUT = 60       # seconds
THROTTLE_SECONDS = 0.4     # polite delay between HTTP requests
MAX_RETRIES = 4

# --- Local paths ---------------------------------------------------------------------
ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
PDF_DIR = DATA_DIR / "pdfs"
TEXT_DIR = DATA_DIR / "text"           # cached extracted text (.txt per pdf)
BULLETIN_CACHE_DIR = DATA_DIR / "bulletin_cache"  # parsed Bulletin JSON per PDF stem
MANIFEST_PATH = DATA_DIR / "manifest.json"
OUTPUT_DIR = ROOT / "output"
WARNINGS_LOG = OUTPUT_DIR / "parse_warnings.log"


def set_season(name: str) -> None:
    """Set the target season folder name (e.g. 'Stagione Sportiva 2026/27')."""
    global SEASON_FOLDER_NAME
    SEASON_FOLDER_NAME = name.strip()


def default_xlsx_path(season: str | None = None) -> Path:
    """Derive output workbook path from season label, e.g. referee_stats_2025_26.xlsx."""
    label = season or SEASON_FOLDER_NAME
    m = re.search(r"(\d{4})\s*/\s*(\d{2,4})", label)
    if m:
        y1, y2 = m.group(1), m.group(2)
        return OUTPUT_DIR / f"referee_stats_{y1}_{y2}.xlsx"
    slug = re.sub(r"[^a-z0-9]+", "_", label.lower()).strip("_") or "season"
    return OUTPUT_DIR / f"referee_stats_{slug}.xlsx"


# Default workbook for the active season (updated when set_season runs).
XLSX_PATH = default_xlsx_path()


for _d in (DATA_DIR, PDF_DIR, TEXT_DIR, BULLETIN_CACHE_DIR, OUTPUT_DIR):
    _d.mkdir(parents=True, exist_ok=True)
