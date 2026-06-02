"""End-to-end pipeline: scrape -> parse -> aggregate -> Excel.

Examples:
    python -m src.main                          # full run (download if needed, all categories)
    python -m src.main --skip-download          # reuse already-downloaded PDFs / manifest
    python -m src.main --category "Serie B"      # only one category
    python -m src.main --category "Serie B" --limit 3   # quick smoke test
    python -m src.main --season "Stagione Sportiva 2026/27"
    FIR_SEASON="Stagione Sportiva 2026/27" python -m src.main --skip-download
"""
from __future__ import annotations

import argparse
from collections import Counter

from . import config as cfg
from . import scrape as scrape_mod
from .aggregate import aggregate, write_warnings, write_workbook
from .parse import UNASSIGNED, parse_all


def _apply_season(season: str | None) -> None:
    """Apply a --season override (if given) and refresh the derived output path.

    The FIR_SEASON env var is already honoured at config import time; this only
    layers the CLI flag on top, so there is a single source of truth per source.
    """
    if season:
        cfg.set_season(season)
    cfg.XLSX_PATH = cfg.default_xlsx_path()


def main() -> None:
    ap = argparse.ArgumentParser(description="FIR Giudice Sportivo referee-stats extractor")
    ap.add_argument("--skip-download", action="store_true",
                    help="reuse the existing manifest/PDFs instead of fetching")
    ap.add_argument("--season", default=None,
                    help="season folder name under Giudice Sportivo (default: config / FIR_SEASON)")
    ap.add_argument("--category", default=None,
                    help="restrict to categories whose name contains this text")
    ap.add_argument("--limit", type=int, default=None,
                    help="max documents per category (for quick tests)")
    ap.add_argument("--only-missing", action="store_true",
                    help="parse only bulletins without a fresh text cache (incremental)")
    ap.add_argument("--output", default=None, help="output .xlsx path")
    args = ap.parse_args()

    _apply_season(args.season)
    out_path = args.output or str(cfg.XLSX_PATH)

    # 1) Enumerate + download (or reuse cached manifest)
    if args.skip_download and cfg.MANIFEST_PATH.exists():
        entries = scrape_mod.load_manifest()
        if args.category:
            entries = [e for e in entries if args.category.lower() in e.category.lower()]
        print(f"Reusing manifest: {len(entries)} documents (season: {cfg.SEASON_FOLDER_NAME})")
    else:
        entries = scrape_mod.scrape(only_category=args.category, limit=args.limit)

    # 2) Parse PDFs
    print("\nParsing PDFs ...")
    bulletins = parse_all(entries, only_missing=args.only_missing)

    # 3) Aggregate + export
    out = write_workbook(bulletins, path=out_path)
    nwarn = write_warnings(bulletins)

    # 4) Report
    by_type: Counter = Counter()
    unassigned = 0
    matches = sum(len(b.matches) for b in bulletins)
    refs = {m.referee for b in bulletins for m in b.matches}
    fines_total = 0.0
    for b in bulletins:
        for s in b.sanctions:
            by_type[s.type] += 1
            if s.referee == UNASSIGNED:
                unassigned += 1
            fines_total += s.fine_eur

    print("\n========== SUMMARY ==========")
    print(f"Season           : {cfg.SEASON_FOLDER_NAME}")
    print(f"Bulletins parsed : {len(bulletins)}")
    print(f"Matches          : {matches}")
    print(f"Distinct referees: {len(refs)}")
    print(f"Sanctions        : {sum(by_type.values())}  {dict(by_type)}")
    print(f"  unassigned     : {unassigned}")
    print(f"Fines total      : €{fines_total:,.2f}")
    print(f"Parse warnings   : {nwarn}  ({cfg.WARNINGS_LOG})")
    print(f"Workbook written : {out}")


if __name__ == "__main__":
    main()
