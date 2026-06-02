"""Parse a Giudice Sportivo communiqué PDF into matches + sanctions, attributed to referees.

Layout of a communiqué (one page of plain text), learned empirically from the 2025/26 corpus:

  * Match list (per "Girone"), one line per match:
        HOME -AWAY  H - A ( hm- am) Sig. SURNAME I.
    The team separator is a hyphen (sometimes without a leading space); the referee follows "Sig."/"Sig.ra".

  * Sanction sections, each a header line followed by "- ..." bullet entries (entries may wrap onto
    continuation lines that do NOT start with "-"):
        SANZIONI DI GIOCO ADOTTATE DALL'ARBITRO - AUTOMATICHE
          AMMONIZIONI - 1°/2°/3°/4° Cartellino Giallo   -> YELLOW cards (each bullet = 1 yellow;
                                                            the ordinal is the player's season tally, ignored)
        ILLECITI TECNICI A CARICO DI GIOCATORI - SQUALIFICHE   -> player red cards / suspensions
                                               (- SEGNALAZIONI -> post-match player suspensions)
        ILLECITI TECNICI A CARICO DI TESSERATI - INTERDIZIONI  -> coach/staff bans
        ILLECITI TECNICI A CARICO DI SOGGETTI AFFILIATI - MULTE -> club fines ("MULTA DI EURO n,nn")

Each sanction names the person's club ("... della <CLUB> ..."), and that club played exactly one match in
the bulletin, so club -> match -> referee gives attribution. Unmappable sanctions get referee "UNASSIGNED".
"""
from __future__ import annotations

import re
import warnings
from dataclasses import dataclass, field
from pathlib import Path

import pdfplumber

from . import config as cfg

warnings.filterwarnings("ignore")
import logging  # noqa: E402

logging.getLogger("pdfminer").setLevel(logging.ERROR)
logging.getLogger("pdfplumber").setLevel(logging.ERROR)

UNASSIGNED = "UNASSIGNED"

# --- Sanction types -------------------------------------------------------------------
YELLOW = "yellow"            # ammonizione / cartellino giallo
DOUBLE_YELLOW = "double_yellow"  # two yellows in one match -> counts as 1 yellow AND 1 red
SQUALIFICA = "squalifica"    # player red card / suspension
INTERDIZIONE = "interdizione"  # coach/staff ban
MULTA = "multa"              # club fine

# --- Regexes --------------------------------------------------------------------------
# A match line: teams ... <score> [ (mete) ] Sig.[ra] <referee>
# Score/mete separators may be a hyphen or an en/em dash ("41 - 24" or "55 – 21").
MATCH_RE = re.compile(
    r"^(?P<teams>.+?) (?P<hs>\d{1,3})\s*[-–—]\s*(?P<as>\d{1,3})"
    r"(?:\s*\(\s*\d+\s*[-–—]\s*\d+\s*\))? +Sig\.(?:ra)?\.? +(?P<ref>[A-ZÀ-Ý][A-Za-zÀ-ÿ'’.\- ]*?)\s*$"
)

_REF = r"(?P<ref>[A-ZÀ-Ý][A-Za-zÀ-ÿ'’.\- ]*?)"
# Forfeit / administratively-decided matches ("Vedi delibera") — score may be absent and the
# referee is often glued to the parenthesis without "Sig.". Guarded by the "delibera" marker.
FORFEIT_DELIB_RE = re.compile(
    r"^\*?(?P<teams>.+?[-–—].+?)(?: \d{1,3}\s*[-–—]\s*\d{1,3})?\s*"
    r"\([^)]*[Dd]elibera[^)]*\)\s*(?:Sig\.(?:ra)?\.?\s*)?" + _REF + r"\s*$"
)
# "*"-prefixed forfeit lines with a referee but no score (e.g. "*HOME -AWAY Sig. ROSSI G.").
FORFEIT_STAR_RE = re.compile(
    r"^\*(?P<teams>.+?[-–—].+?) +Sig\.(?:ra)?\.? +" + _REF + r"\s*$"
)

# "... della/del/dell'/dello/degli/dei/delle <CLUB>,"  -> the person's club inside a sanction entry.
# The leading \b prevents matching a preposition inside a surname (e.g. "dei" inside "TAD-DEI").
CLUB_RE = re.compile(
    r"\b(?:della|dello|dell['’]|degli|delle|dei|del)\s+(?P<club>.+?)\s*,",
    re.IGNORECASE,
)
EURO_RE = re.compile(r"EURO\s*([\d.]+,\d{2})", re.IGNORECASE)
ARTICLE_RE = re.compile(r"(infraz\.?\s*Artt?\.?[^,]+)", re.IGNORECASE)
# Yellow-card subheaders (HEADER lines only — never bullets/continuations, which can also
# contain "cartellino giallo").
#   AMMONIZIONI - N° Cartellino Giallo            -> a plain yellow (the ordinal is a season tally)
#   SQUALIFICA AUTOMATICA - Doppio Cartellino Giallo -> two yellows in one match: 1 yellow + 1 red
AMMONIZIONI_HEADER_RE = re.compile(
    r"^(?:SEGUE\s+|SEGUONO\s+)?AMMONIZIONI\b.*CARTELLINO GIALLO"
)
DOUBLE_YELLOW_HEADER_RE = re.compile(
    r"^(?:SEGUE\s+|SEGUONO\s+)?SQUALIFICA AUTOMATICA\b.*CARTELLINO GIALLO"
)

# Legal-form / boilerplate tokens stripped when normalising club names.
LEGAL_TOKENS = {
    "ASD", "SSD", "SRL", "ARL", "RL", "SPA", "SS", "SD", "A", "R", "L", "AR",
    "SARL", "SSDARL", "SOC", "COOP", "SSDA",
}

# Common, non-distinctive club-name tokens. Ignored when looking for a *distinctive* token
# (city/proper noun) to disambiguate sponsor-prefixed or truncated names in the match list.
GENERIC_TOKENS = {
    "RUGBY", "CLUB", "UNIONE", "UNION", "CUS", "US", "FC", "RFC", "AS", "SC",
    "ACCADEMIA", "NAZIONALE", "ASSOCIAZIONE", "SPORTIVA", "AMATORI", "OLD", "POL",
    "GS", "ATLETICO", "JUNIOR", "FOOTBALL", "RUGGERS",
}

# Boilerplate notices that may appear *inside* a sanction list (e.g. the suspension-deadline
# note between AMMONIZIONI entries). They close the open entry but must NOT end the section,
# otherwise the bullets after them would be lost.
NOTICE_PREFIXES = ("ATTENZIONE",)

# Lines that terminate a sanction list (flush the open entry, leave the section).
STOP_PREFIXES = (
    "IL SEGRETARIO", "IL GIUDICE", "C L A S S I F I C A", "CLASSIFICA",
    "GIRONE", "FEDERAZIONE", "UFFICIO DEL GIUDICE", "ATTIVITA", "OMOLOGAZIONE",
    "1^ SQUADRA", "(SIG", "===", "---", "DELIBERA", "PROVVEDIMENT", "ESITO", "NOTA",
)


def normalize_club(name: str) -> str:
    """Uppercase; drop apostrophes, legal-form tokens and 1-char noise; split on punctuation.

    Dots become spaces (not removed) so abbreviations stay token-aligned for prefix matching:
    "R.FEM.T.CAMP.FEL." -> "FEM CAMP FEL" aligns with "R.FEM.T.CAMPANIA FELIX" -> "FEM CAMPANIA FELIX".
    """
    s = name.upper().replace("’", "'").replace("'", "")
    s = re.sub(r"[^A-Z0-9]+", " ", s)
    toks = [t for t in s.split() if len(t) > 1 and t not in LEGAL_TOKENS]
    return " ".join(toks)


def _despace(s: str) -> str:
    return s.replace(" ", "")


def _tokens(s: str) -> list[str]:
    return [t for t in s.split() if len(t) > 1]


def _token_match(a: str, b: str) -> bool:
    """Two club tokens match if equal or one is a >=3-char prefix of the other (abbreviations)."""
    return a == b or (len(a) >= 3 and len(b) >= 3 and (a.startswith(b) or b.startswith(a)))


def _similarity(ctok: list[str], stok: list[str]) -> float:
    """Prefix-aware token overlap in [0,1] between two normalised club token lists."""
    if not ctok or not stok:
        return 0.0
    used: set[int] = set()
    matched = 0
    for a in ctok:
        for j, b in enumerate(stok):
            if j in used:
                continue
            if _token_match(a, b):
                matched += 1
                used.add(j)
                break
    return matched / max(len(ctok), len(stok))


# --- Data model -----------------------------------------------------------------------
@dataclass
class Match:
    home: str
    away: str
    score: str
    referee: str
    home_norm: str = ""
    away_norm: str = ""

    def label(self) -> str:
        return f"{self.home} vs {self.away}"


@dataclass
class Sanction:
    type: str
    person: str
    club: str
    role: str = ""
    detail: str = ""
    article: str = ""
    sent_off: bool = False        # true on-field expulsion (espulso, not "temporaneamente")
    fine_eur: float = 0.0
    referee: str = UNASSIGNED
    match_label: str = ""


@dataclass
class Bulletin:
    category: str
    title: str
    date: str
    pdf_path: str
    matches: list[Match] = field(default_factory=list)
    sanctions: list[Sanction] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


# --- Text extraction ------------------------------------------------------------------
def _text_cache_path(pdf_path: Path) -> Path:
    return cfg.TEXT_DIR / (pdf_path.stem + ".txt")


def text_cache_is_fresh(pdf_path: str | Path) -> bool:
    """True when cached text exists and is at least as new as the PDF."""
    pdf_path = Path(pdf_path)
    cache = _text_cache_path(pdf_path)
    if not cache.exists() or not pdf_path.exists():
        return False
    return cache.stat().st_mtime >= pdf_path.stat().st_mtime


def extract_text(pdf_path: str | Path, *, force: bool = False) -> str:
    """Extract text, caching to data/text/<stem>.txt to avoid re-parsing PDFs."""
    pdf_path = Path(pdf_path)
    cache = _text_cache_path(pdf_path)
    if not force and text_cache_is_fresh(pdf_path):
        return cache.read_text()
    with pdfplumber.open(pdf_path) as pdf:
        text = "\n".join((pg.extract_text() or "") for pg in pdf.pages)
    cache.write_text(text)
    return text


# --- Entry -> Sanction ----------------------------------------------------------------
def _split_teams(blob: str) -> tuple[str, str]:
    """Split the 'HOME-AWAY' blob from a match line into two club names (best effort)."""
    for sep in (" - ", " – ", " -", " –", "- ", "– "):
        if sep in blob:
            home, away = blob.split(sep, 1)
            return home.strip(), away.strip()
    m = re.search(r"[-–—]", blob)
    if m:
        return blob[: m.start()].strip(), blob[m.end() :].strip()
    return blob.strip(), ""


def _parse_match_line(line: str) -> tuple[str, str, str] | None:
    """Return (teams_blob, score, referee) for a match line, else None.

    Handles normal lines plus 'Vedi delibera' / '*'-prefixed forfeit lines.
    """
    up = line.upper()
    if "SQUADRA" in up:  # the "1^ Squadra -2^ Squadra ... Arbitro" column header
        return None
    m = MATCH_RE.match(line)
    if m:
        return m.group("teams"), f"{m.group('hs')} - {m.group('as')}", m.group("ref").strip()
    m = FORFEIT_DELIB_RE.match(line)
    if m:
        return m.group("teams").strip(), "(delibera)", m.group("ref").strip()
    m = FORFEIT_STAR_RE.match(line)
    if m:
        return m.group("teams").strip(), "(delibera)", m.group("ref").strip()
    return None


def _parse_euro(text: str) -> float:
    """Return the last (effective, possibly 'inasprita') EURO amount in the entry, else 0."""
    amounts = EURO_RE.findall(text)
    if not amounts:
        return 0.0
    last = amounts[-1].replace(".", "").replace(",", ".")
    try:
        return float(last)
    except ValueError:
        return 0.0


def _build_sanction(text: str, section: str) -> Sanction | None:
    entry = re.sub(r"^[-–•]\s*", "", text).strip()
    if not entry:
        return None
    low = entry.lower()
    first_comma = entry.find(",")
    person = (entry[:first_comma] if first_comma != -1 else entry).strip()
    tail = entry[first_comma + 1 :] if first_comma != -1 else ""

    role = ""
    if section == MULTA:
        club = person  # the affiliated club is the subject itself
    else:
        # Search only AFTER the person's name, so surnames like "DEL BONO" / "DELLA SALA"
        # don't get mistaken for the "del/della <CLUB>" preposition.
        m = CLUB_RE.search(tail)
        club = m.group("club").strip() if m else ""
        if m:
            role = tail[: m.start()].strip(" ,")
    article = ""
    am = ARTICLE_RE.search(entry)
    if am:
        article = re.sub(r"\s+", " ", am.group(1)).strip()

    return Sanction(
        type=section,
        person=person,
        club=club,
        role=role,
        detail=re.sub(r"\s+", " ", entry),
        article=article,
        sent_off=section == DOUBLE_YELLOW or ("espuls" in low and "temporaneamente" not in low),
        fine_eur=_parse_euro(entry),
    )


# --- Main parse -----------------------------------------------------------------------
def parse_bulletin(category: str, title: str, date: str, pdf_path: str) -> Bulletin:
    text = extract_text(pdf_path)
    b = Bulletin(category=category, title=title, date=date, pdf_path=pdf_path)

    section: str | None = None
    cur: str | None = None  # open (possibly multi-line) bullet entry

    def flush():
        nonlocal cur
        if cur is not None and section:
            s = _build_sanction(cur, section)
            if s:
                b.sanctions.append(s)
        cur = None

    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        up = line.upper()

        # 1) Match line (independent of section state)
        parsed = _parse_match_line(line)
        if parsed:
            teams, score, ref = parsed
            home, away = _split_teams(teams)
            if home and away:
                b.matches.append(
                    Match(
                        home=home,
                        away=away,
                        score=score,
                        referee=ref,
                        home_norm=normalize_club(home),
                        away_norm=normalize_club(away),
                    )
                )
            continue

        # 2) Section headers
        if "SANZIONI DI GIOCO ADOTTATE" in up:
            flush(); section = None; continue
        if AMMONIZIONI_HEADER_RE.match(up):
            flush(); section = YELLOW; continue
        if DOUBLE_YELLOW_HEADER_RE.match(up):
            flush(); section = DOUBLE_YELLOW; continue
        # "ILLECITI TECNICI A CARICO DI <who>" opens a typed sanction section. The subtype
        # keyword selects the type; SEGNALAZIONI are post-match player suspensions (also
        # squalifiche). An unrecognized subtype is *logged* instead of silently swallowing the
        # bullets that follow, so a new header variant fails loudly rather than dropping data.
        if "A CARICO DI GIOCATORI" in up:
            flush()
            section = SQUALIFICA if ("SQUALIFICHE" in up or "SEGNALAZIONI" in up) else None
            if section is None:
                b.warnings.append(f"unrecognized player-sanction header, entries skipped: {line!r}")
            continue
        if "A CARICO DI TESSERATI" in up:
            flush()
            section = INTERDIZIONE if "INTERDIZIONI" in up else None
            if section is None:
                b.warnings.append(f"unrecognized staff-sanction header, entries skipped: {line!r}")
            continue
        if "A CARICO DI SOGGETTI" in up:
            flush()
            section = MULTA if "MULTE" in up else None
            if section is None:
                b.warnings.append(f"unrecognized affiliate-sanction header, entries skipped: {line!r}")
            continue

        # 3) Bullet entry start
        if line[0] in "-–•":
            flush()
            cur = line if section else None
            continue

        # 4a) In-list notice -> close the open entry but stay in the section
        if up.startswith(NOTICE_PREFIXES):
            flush(); continue

        # 4b) Structural line -> end the current list
        if up.startswith(STOP_PREFIXES):
            flush(); section = None; continue

        # 5) Continuation of the open bullet
        if cur is not None and section:
            cur += " " + line

    flush()
    _attribute(b)
    return b


def _attribute(b: Bulletin) -> None:
    """Resolve each sanction's referee via club -> match, recording warnings for misses."""
    exact: dict[str, Match] = {}
    for m in b.matches:
        exact.setdefault(m.home_norm, m)
        exact.setdefault(m.away_norm, m)

    for s in b.sanctions:
        m = _match_for_club(s.club, b.matches, exact)
        if m is not None:
            s.referee = m.referee
            s.match_label = m.label()
        else:
            s.referee = UNASSIGNED
            if b.matches:  # only note a miss if there *was* a table to match against
                b.warnings.append(
                    f"unmapped {s.type}: '{s.person}' / club='{s.club}'"
                )
    if b.sanctions and not b.matches:
        b.warnings.append(
            f"{len(b.sanctions)} sanction(s) but no match table found -> all UNASSIGNED"
        )


def _match_for_club(club: str, matches: list[Match], exact: dict[str, Match]) -> Match | None:
    cn = normalize_club(club)
    if not cn:
        return None
    if cn in exact:
        return exact[cn]
    cnd = _despace(cn)
    ctok = _tokens(cn)
    best: tuple[float, Match | None] = (0.0, None)
    for m in matches:
        for side in (m.home_norm, m.away_norm):
            if not side:
                continue
            sd = _despace(side)
            if cnd and (cnd in sd or sd in cnd):
                score = 0.95
            else:
                score = _similarity(ctok, _tokens(side))
            if score > best[0]:
                best = (score, m)
    if best[0] >= 0.5:
        return best[1]

    # Fallback: sponsor-prefixed / truncated names in the match list share only a distinctive
    # token (city/proper noun) with the official club name. Assign only when exactly one match
    # in the bulletin shares such a token, so this never produces an ambiguous attribution.
    dist = [t for t in ctok if len(t) >= 4 and t not in GENERIC_TOKENS]
    if dist:
        overlaps: list[tuple[int, Match]] = []
        for m in matches:
            side_dist = [
                t for t in _tokens(m.home_norm) + _tokens(m.away_norm)
                if len(t) >= 4 and t not in GENERIC_TOKENS
            ]
            ov = sum(1 for a in dist if any(_token_match(a, b) for b in side_dist))
            overlaps.append((ov, m))
        overlaps.sort(key=lambda x: -x[0])
        if overlaps and overlaps[0][0] >= 1 and (
            len(overlaps) == 1 or overlaps[1][0] < overlaps[0][0]
        ):
            return overlaps[0][1]
    return None


def _ref_parts(raw: str) -> tuple[str, str]:
    """Split a referee string into (surname, initial). 'SEGNATELLI C.' -> ('SEGNATELLI', 'C')."""
    s = re.sub(r"\s+", " ", raw.strip().upper()).rstrip(". ")
    m = re.match(r"^(?P<sur>.+?)\s+(?P<ini>[A-ZÀ-Ý])$", s)
    if m and len(m.group("sur")) >= 2:
        return m.group("sur").strip(), m.group("ini")
    return s, ""


def canonicalize_referees(bulletins: list[Bulletin]) -> None:
    """Merge referee spelling variants in place ('SEGNATELLI', 'SEGNATELLI C.', 'SEGNATELLI c').

    A name with an initial canonicalises to 'SURNAME I.'. A name with no initial adopts the
    surname's initial only when that surname has exactly one initial in the data (otherwise it
    stays surname-only, to avoid merging two distinct referees who share a surname).
    """
    from collections import defaultdict

    surname_initials: dict[str, set[str]] = defaultdict(set)
    for b in bulletins:
        for m in b.matches:
            sur, ini = _ref_parts(m.referee)
            if ini:
                surname_initials[sur].add(ini)

    def canon(raw: str) -> str:
        if raw == UNASSIGNED:
            return raw
        sur, ini = _ref_parts(raw)
        if ini:
            return f"{sur} {ini}."
        inis = surname_initials.get(sur)
        if inis and len(inis) == 1:
            return f"{sur} {next(iter(inis))}."
        return sur

    for b in bulletins:
        for m in b.matches:
            m.referee = canon(m.referee)
        for s in b.sanctions:
            s.referee = canon(s.referee)


def parse_all(entries, *, only_missing: bool = False) -> list[Bulletin]:
    """Parse manifest entries into bulletins.

    When only_missing is True, re-parse only new/changed PDFs and load the rest from
    data/bulletin_cache/ so the exported workbook still contains the full season.
    A prior full run (without --only-missing) must have populated the cache.
    """
    from .bulletin_cache import has_bulletin_cache, load_bulletin, save_bulletin

    bulletins: list[Bulletin] = []
    parsed = loaded = 0
    for e in entries:
        if not e.pdf_path:
            continue
        pdf = Path(e.pdf_path)
        use_cache = (
            only_missing
            and text_cache_is_fresh(pdf)
            and has_bulletin_cache(pdf)
        )
        if use_cache:
            try:
                bulletins.append(load_bulletin(pdf))
                loaded += 1
                continue
            except (TypeError, KeyError, ValueError) as exc:
                # Corrupt or schema-incompatible cache (e.g. dataclass fields changed
                # since it was written) -> fall through to a fresh parse.
                print(f"  cache unreadable for {pdf.name} ({exc}); re-parsing")
        b = parse_bulletin(e.category, e.title, e.date, e.pdf_path)
        save_bulletin(b)
        bulletins.append(b)
        parsed += 1
    if only_missing:
        print(
            f"Incremental parse: {parsed} bulletin(s) parsed, "
            f"{loaded} loaded from cache"
        )
    canonicalize_referees(bulletins)
    return bulletins
