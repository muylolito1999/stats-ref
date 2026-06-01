"""Aggregate parsed bulletins into per-referee stats and write the Excel workbook.

Output workbook (output/referee_stats_2025_26.xlsx) has three sheets:
  * Referee Summary  — one row per referee with season totals.
  * Sanction Detail  — one row per individual sanction.
  * Matches          — one row per match (with its referee).
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from . import config as cfg
from .parse import DOUBLE_YELLOW, INTERDIZIONE, MULTA, SQUALIFICA, YELLOW, Bulletin

TYPE_LABEL = {
    YELLOW: "Yellow card",
    DOUBLE_YELLOW: "Double yellow (1 yellow + 1 red)",
    SQUALIFICA: "Player red card / squalifica",
    INTERDIZIONE: "Staff interdiction",
    MULTA: "Fine (multa)",
}


@dataclass
class RefStats:
    referee: str
    matches: int = 0
    yellow: int = 0
    squalifica: int = 0
    interdizione: int = 0
    fines_count: int = 0
    fines_total: float = 0.0
    categories: set[str] = field(default_factory=set)


def _fmt_date(raw: str) -> str:
    """WordPress dates look like '2026-05-26T20:00:00' -> keep the date part."""
    return (raw or "").split("T", 1)[0]


def aggregate(bulletins: list[Bulletin]) -> dict[str, RefStats]:
    stats: dict[str, RefStats] = defaultdict(lambda: RefStats(referee=""))

    def get(ref: str) -> RefStats:
        if ref not in stats:
            stats[ref] = RefStats(referee=ref)
        return stats[ref]

    for b in bulletins:
        for m in b.matches:
            rs = get(m.referee)
            rs.matches += 1
            rs.categories.add(b.category)
        for s in b.sanctions:
            rs = get(s.referee)
            rs.categories.add(b.category)
            if s.type == YELLOW:
                rs.yellow += 1
            elif s.type == DOUBLE_YELLOW:  # two yellows in one match -> 1 yellow AND 1 red
                rs.yellow += 1
                rs.squalifica += 1
            elif s.type == SQUALIFICA:
                rs.squalifica += 1
            elif s.type == INTERDIZIONE:
                rs.interdizione += 1
            if s.fine_eur > 0:
                rs.fines_count += 1
                rs.fines_total += s.fine_eur
    return stats


# --- Excel writing --------------------------------------------------------------------
_HEADER_FILL = PatternFill("solid", fgColor="1F3864")
_HEADER_FONT = Font(bold=True, color="FFFFFF")


def _style_header(ws, ncols: int) -> None:
    for c in range(1, ncols + 1):
        cell = ws.cell(row=1, column=c)
        cell.fill = _HEADER_FILL
        cell.font = _HEADER_FONT
        cell.alignment = Alignment(vertical="center")
    ws.freeze_panes = "A2"


def _autosize(ws, max_width: int = 60) -> None:
    for col in ws.columns:
        letter = get_column_letter(col[0].column)
        width = max((len(str(c.value)) for c in col if c.value is not None), default=8)
        ws.column_dimensions[letter].width = min(max_width, max(10, width + 2))


def write_workbook(bulletins: list[Bulletin], path=None) -> str:
    path = str(path or cfg.XLSX_PATH)
    stats = aggregate(bulletins)
    wb = Workbook()

    # --- Sheet 1: Referee Summary ---
    ws = wb.active
    ws.title = "Referee Summary"
    headers = [
        "Referee", "Matches officiated", "Yellow cards",
        "Player red cards (squalifiche)", "Total cards", "Cards / game",
        "Staff interdictions", "Fines (count)", "Fines total €", "Competitions",
    ]
    ws.append(headers)
    ordered = sorted(
        stats.values(),
        key=lambda r: (r.referee == "UNASSIGNED", -(r.yellow + r.squalifica + r.interdizione), r.referee),
    )
    for r in ordered:
        total_cards = r.yellow + r.squalifica  # cards shown to players (yellows + reds)
        cards_per_game = round(total_cards / r.matches, 2) if r.matches else 0
        ws.append([
            r.referee, r.matches, r.yellow, r.squalifica, total_cards, cards_per_game,
            r.interdizione, r.fines_count, round(r.fines_total, 2), ", ".join(sorted(r.categories)),
        ])
    for row in range(2, ws.max_row + 1):
        ws.cell(row=row, column=6).number_format = '0.00'       # Cards / game
        ws.cell(row=row, column=9).number_format = '#,##0.00'   # Fines total €
    _style_header(ws, len(headers))
    _autosize(ws)

    # --- Sheet 2: Sanction Detail ---
    ws2 = wb.create_sheet("Sanction Detail")
    headers2 = [
        "Referee", "Category", "Bulletin", "Date", "Sanction type", "Person", "Role",
        "Club", "Match", "On-field expulsion", "Article / offence", "Fine €", "Detail",
    ]
    ws2.append(headers2)
    for b in bulletins:
        for s in b.sanctions:
            ws2.append([
                s.referee, b.category, b.title, _fmt_date(b.date), TYPE_LABEL.get(s.type, s.type),
                s.person, s.role, s.club, s.match_label, "yes" if s.sent_off else "",
                s.article, round(s.fine_eur, 2) if s.fine_eur else "", s.detail,
            ])
    for row in range(2, ws2.max_row + 1):
        c = ws2.cell(row=row, column=12)
        if isinstance(c.value, (int, float)):
            c.number_format = '#,##0.00'
    _style_header(ws2, len(headers2))
    _autosize(ws2)
    ws2.column_dimensions[get_column_letter(13)].width = 80  # Detail column

    # --- Sheet 3: Matches ---
    ws3 = wb.create_sheet("Matches")
    headers3 = ["Category", "Bulletin", "Date", "Home", "Away", "Score", "Referee"]
    ws3.append(headers3)
    for b in bulletins:
        for m in b.matches:
            ws3.append([b.category, b.title, _fmt_date(b.date), m.home, m.away, m.score, m.referee])
    _style_header(ws3, len(headers3))
    _autosize(ws3)

    wb.save(path)
    return path


def write_warnings(bulletins: list[Bulletin], path=None) -> int:
    path = path or cfg.WARNINGS_LOG
    lines: list[str] = []
    for b in bulletins:
        for w in b.warnings:
            lines.append(f"[{b.category}] {b.title}: {w}")
    path.write_text("\n".join(lines) + ("\n" if lines else ""))
    return len(lines)
