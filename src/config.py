"""Shared configuration and paths for the FIR referee-stats pipeline."""
from __future__ import annotations

from pathlib import Path

# --- Source (FIR WordPress REST API) -------------------------------------------------
BASE_URL = "https://www.federugby.it"
API = f"{BASE_URL}/wp-json/wp/v2"

# Taxonomy/post-type names of the iQuii Sport document manager used by federugby.it.
TAX_CATEGORIES = "categorie_documenti"   # folder taxonomy
CPT_DOCUMENTS = "iqs_documenti"          # document custom post type

# The folder tree we target: "Giudice Sportivo" -> "Stagione Sportiva 2025/26" -> categories.
# IDs are discovered dynamically (never hard-coded) by matching these names.
ROOT_FOLDER_NAME = "Giudice Sportivo"
SEASON_FOLDER_NAME = "Stagione Sportiva 2025/26"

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
MANIFEST_PATH = DATA_DIR / "manifest.json"
OUTPUT_DIR = ROOT / "output"
XLSX_PATH = OUTPUT_DIR / "referee_stats_2025_26.xlsx"
WARNINGS_LOG = OUTPUT_DIR / "parse_warnings.log"

for _d in (DATA_DIR, PDF_DIR, TEXT_DIR, OUTPUT_DIR):
    _d.mkdir(parents=True, exist_ok=True)
