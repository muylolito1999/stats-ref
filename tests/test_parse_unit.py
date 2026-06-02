"""Unit tests for parse.py helpers."""
from __future__ import annotations

from src.parse import (
    DOUBLE_YELLOW,
    MULTA,
    SQUALIFICA,
    YELLOW,
    Bulletin,
    Match,
    _build_sanction,
    _match_for_club,
    _parse_match_line,
    _ref_parts,
    canonicalize_referees,
    normalize_club,
)


def test_normalize_club_strips_legal_suffix():
    assert normalize_club("RUGBY PERUGIA SSD ARL") == "RUGBY PERUGIA"
    assert normalize_club("CUS MILANO RUGBY ASD") == "CUS MILANO RUGBY"


def test_normalize_club_abbreviation_dots():
    assert "FEM" in normalize_club("R.FEM.T.CAMP.FEL.")


def test_parse_match_line_standard():
    line = "IVREA RUGBY CLUB ASD -ASD RUGBY VARESE 22 - 25 ( 3- 3) Sig. ANNONI G."
    parsed = _parse_match_line(line)
    assert parsed is not None
    teams, score, ref = parsed
    assert "IVREA" in teams
    assert score == "22 - 25"
    assert ref == "ANNONI G."


def test_parse_match_line_forfeit_delibera():
    line = "RUGGERS TARVISIUM ASD -MOGLIANO VENETO R.SSD ARL (Vedi delibera) Sig. CUCCHIARO S."
    parsed = _parse_match_line(line)
    assert parsed is not None
    _, score, ref = parsed
    assert score == "(delibera)"
    assert ref == "CUCCHIARO S."


def test_parse_match_line_header_returns_none():
    assert _parse_match_line("1^ Squadra -2^ Squadra Risultato Mete Arbitro") is None


def test_build_sanction_yellow():
    s = _build_sanction(
        "- ROSSI MARIO, della ASD RUGBY PAESE, espulso temporaneamente al 10° del 1°tempo",
        YELLOW,
    )
    assert s is not None
    assert s.person.startswith("ROSSI")
    assert s.club == "ASD RUGBY PAESE"
    assert s.type == YELLOW


def test_build_sanction_multa_uses_subject_as_club():
    s = _build_sanction(
        "- RUGBY SAN DONA'1959 SSD ARL, segnalata, MULTA DI EURO 150,00, MULTA DI EURO 200,00",
        MULTA,
    )
    assert s is not None
    assert s.club == "RUGBY SAN DONA'1959 SSD ARL"
    assert s.fine_eur == 200.0


def test_match_for_club_fuzzy_sponsor_prefix():
    matches = [
        Match(
            home="ITALIAN FLOOR DESIGN R.BERGAMO 1950",
            away="BRIXIA A.S.D.",
            score="41 - 24",
            referee="SANATELLI M.",
            home_norm=normalize_club("ITALIAN FLOOR DESIGN R.BERGAMO 1950"),
            away_norm=normalize_club("BRIXIA A.S.D."),
        ),
    ]
    exact = {matches[0].home_norm: matches[0], matches[0].away_norm: matches[0]}
    m = _match_for_club("ITALIAN F.DESIGN R.BERGAMO 1950", matches, exact)
    assert m is not None
    assert m.referee == "SANATELLI M."


def test_ref_parts_and_canonicalize():
    b = Bulletin(category="T", title="T", date="", pdf_path="")
    b.matches = [
        Match("A", "B", "1-0", "SEGNATELLI"),
        Match("C", "D", "1-0", "SEGNATELLI C."),
        Match("E", "F", "1-0", "ANNONI G."),
        Match("G", "H", "1-0", "ANNONI N."),
    ]
    canonicalize_referees([b])
    refs = {m.referee for m in b.matches}
    assert "SEGNATELLI C." in refs
    assert "ANNONI G." in refs
    assert "ANNONI N." in refs
    assert "SEGNATELLI" not in refs


def test_ref_parts():
    assert _ref_parts("SEGNATELLI C.") == ("SEGNATELLI", "C")
    assert _ref_parts("ROSSI") == ("ROSSI", "")
