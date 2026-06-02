"""Integration tests: full bulletin parse from golden text fixtures."""
from __future__ import annotations

from src.parse import DOUBLE_YELLOW, MULTA, SQUALIFICA, UNASSIGNED, YELLOW, parse_bulletin


def test_parse_serie_b_mini(patch_extract_text, fixtures_dir):
    text = (fixtures_dir / "bulletin_serie_b_mini.txt").read_text()
    patch_extract_text(text)
    b = parse_bulletin("Serie B", "B/24/GS", "2026-05-26", "fixture.pdf")

    assert len(b.matches) == 3
    assert len(b.sanctions) == 3
    assert all(s.referee != UNASSIGNED for s in b.sanctions)
    assert not b.warnings

    refs = {m.referee for m in b.matches}
    assert "BRUNO L." in refs
    assert "PELLICANO' S." in refs
    assert "SANATELLI M." in refs

    by_type = {s.type for s in b.sanctions}
    assert by_type == {YELLOW}


def test_parse_u18_sanctions_sections(patch_extract_text, fixtures_dir):
    text = (fixtures_dir / "bulletin_u18_sanctions.txt").read_text()
    patch_extract_text(text)
    b = parse_bulletin("Under 18", "U18/test", "2026-04-29", "fixture.pdf")

    assert len(b.matches) == 3
    types = [s.type for s in b.sanctions]
    assert YELLOW in types
    assert DOUBLE_YELLOW in types
    assert SQUALIFICA in types
    assert MULTA in types
    assert sum(1 for s in b.sanctions if s.referee == UNASSIGNED) == 0

    double = [s for s in b.sanctions if s.type == DOUBLE_YELLOW][0]
    assert double.referee == "CAGNIN F."
    assert double.sent_off

    multa = [s for s in b.sanctions if s.type == MULTA][0]
    assert multa.fine_eur == 200.0
    assert multa.referee == "RUMI P."


def test_parse_segnalazioni_recovers_player_suspensions(patch_extract_text, fixtures_dir):
    """Regression: 'A CARICO DI GIOCATORI - SEGNALAZIONI' suspensions were silently dropped."""
    text = (fixtures_dir / "bulletin_segnalazioni.txt").read_text()
    patch_extract_text(text)
    b = parse_bulletin("Serie A", "A/seg", "2026-04-27", "fixture.pdf")

    squ = [s for s in b.sanctions if s.type == SQUALIFICA]
    assert {s.person for s in squ} == {"D'AGOSTINO RAMIRO SEBASTIAN", "PELLEI FRANCESCO"}
    assert len(squ) == 2
    # Each suspension is attributed (club -> match -> referee), not UNASSIGNED, and not on-field.
    assert all(s.referee == "CHIRNOAGA G." for s in squ)
    assert all("027/01" in s.article for s in squ)
    assert not any(s.sent_off for s in squ)
    assert not b.warnings


def test_unrecognized_carico_header_warns_instead_of_silent_drop(patch_extract_text):
    """The other half of the fix: an unknown 'A CARICO DI ...' subtype must fail loudly."""
    text = (
        "Girone 1\n"
        "ASD ALPHA RUGBY -ASD BETA RUGBY 10 - 5 ( 1- 0) Sig. ROSSI G.\n"
        "ILLECITI TECNICI A CARICO DI GIOCATORI - QUALCOSA DI NUOVO\n"
        "- TIZIO CAIO, della ASD BETA RUGBY, motivo ignoto\n"
        "Il Segretario\n"
    )
    patch_extract_text(text)
    b = parse_bulletin("X", "X", "", "fixture.pdf")

    # Bullets under an unrecognized subtype are not guessed, but the skip is recorded as a warning.
    assert any("unrecognized player-sanction header" in w for w in b.warnings)
    assert all(s.type != SQUALIFICA for s in b.sanctions)
