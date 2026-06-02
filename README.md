# FIR Giudice Sportivo — Referee Stats Extractor (2025/26)

Scrapes every **Giudice Sportivo** (Sports Judge) disciplinary bulletin for the 2025/26 season
from [federugby.it](https://www.federugby.it/fir-documenti/), parses each PDF, attributes every
sanction to the **referee of the match** it came from, and exports a single Excel workbook with
per-referee statistics.

## What it measures, per referee

| Metric | Source in the bulletin |
| --- | --- |
| **Matches officiated** | the match list (`1^ Squadra -2^ Squadra ... Arbitro`) |
| **Yellow cards** | `SANZIONI DI GIOCO ADOTTATE DALL'ARBITRO – AUTOMATICHE → AMMONIZIONI – N° Cartellino Giallo` (one per entry; the `1°/2°/3°/4°` ordinal is the player's *season tally* and is ignored) |
| **Player red cards (squalifiche)** | `ILLECITI TECNICI A CARICO DI GIOCATORI – SQUALIFICHE` |
| **Staff interdictions** | `ILLECITI TECNICI A CARICO DI TESSERATI – INTERDIZIONI` |
| **Fines** (count + total €) | `MULTA DI EURO …` (mostly under `… A CARICO DI SOGGETTI AFFILIATI – MULTE`) |

**Counting rules**
- A `SQUALIFICA AUTOMATICA – Doppio Cartellino Giallo` (two yellows in one match) counts as **1 yellow + 1 red**.
- A 4th-season-yellow that becomes a suspension is still counted as a **yellow only**, never an extra red.

**Attribution** — each sanction names the person's club (`… della <CLUB> …`); that club played one
match in the bulletin, so club → match → referee. Matching tolerates legal-form suffixes
(`ASD/SSD/SRL`), abbreviations and sponsor-prefixed names. Anything unmappable is bucketed as
`UNASSIGNED` (currently 0). Referee spelling variants (`SEGNATELLI`, `SEGNATELLI C.`, `SEGNATELLI c`)
are merged, while genuinely distinct referees who share a surname (`ANNONI G.` vs `ANNONI N.`) are
kept separate.

## Setup

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

## Usage

```bash
# Full run: download all bulletins (cached) + parse + export
python -m src.main

# Reuse already-downloaded PDFs (no network)
python -m src.main --skip-download

# Another season (folder name on federugby.it)
python -m src.main --season "Stagione Sportiva 2026/27"
# or: FIR_SEASON="Stagione Sportiva 2026/27" python -m src.main --skip-download

# Incremental: re-parse new/changed PDFs, merge with cached bulletins, rewrite full workbook
python -m src.main --skip-download --only-missing
# (requires at least one prior full run without --only-missing to populate data/bulletin_cache/)

# Quick smoke test on one category
python -m src.main --category "Serie B" --limit 3

# Custom output path
python -m src.main --output output/my_stats.xlsx
```

Default output: `output/referee_stats_2025_26.xlsx` (derived from the active season name) with three sheets:
1. **Referee Summary** — one row per referee with season totals.
2. **Sanction Detail** — one row per individual sanction (referee, club, match, article, fine, raw text).
3. **Matches** — one row per match with its referee.

Any parsing gaps are logged to `output/parse_warnings.log`.

## How it works

- `src/scrape.py` — walks the WordPress REST taxonomy (`categorie_documenti`) to find
  `Giudice Sportivo → Stagione Sportiva 2025/26`, lists documents (`iqs_documenti`), resolves each
  PDF (`media` endpoint, HTML fallback) and downloads them. Writes `data/manifest.json`.
- `src/parse.py` — extracts text (pdfplumber), parses the match list and the four sanction sections,
  and attributes each sanction to a referee.
- `src/aggregate.py` — aggregates per referee and writes the `.xlsx`.
- `src/main.py` — runs the whole pipeline.

Downloaded PDFs (`data/pdfs/`), extracted text (`data/text/`), the manifest and the output workbook
are git-ignored; re-run the pipeline to regenerate them.

## Tests

```bash
pip install -r requirements-dev.txt
pytest
```

Tests use small text fixtures under `tests/fixtures/` (no network, no PDFs).

## Notes & limitations

- Giudice Sportivo bulletins are *disciplinary* documents: they list suspensions, expulsions, staff
  bans and fines — not every ordinary yellow card lives elsewhere. Yellows here are only those that
  appear in the `AMMONIZIONI` automatic-sanctions section.
- Parser counts were validated to match an independent region-by-region count across all 155
  bulletins for every sanction type.
