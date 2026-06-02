"""Tests for --only-missing merge behaviour (bulletin disk cache)."""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

from src import config as cfg
from src.bulletin_cache import has_bulletin_cache, load_bulletin, save_bulletin
from src.parse import Bulletin, Match, Sanction, parse_all, text_cache_is_fresh


class _FakeEntry:
    def __init__(self, pdf_path: str, category: str = "Serie B", title: str = "B/1", date: str = ""):
        self.pdf_path = pdf_path
        self.category = category
        self.title = title
        self.date = date


def test_only_missing_merges_cached_and_new(tmp_path, monkeypatch, patch_extract_text, fixtures_dir):
    cache_dir = tmp_path / "bulletin_cache"
    text_dir = tmp_path / "text"
    cache_dir.mkdir()
    text_dir.mkdir()
    monkeypatch.setattr(cfg, "BULLETIN_CACHE_DIR", cache_dir)
    monkeypatch.setattr(cfg, "TEXT_DIR", text_dir)

    pdf_old = tmp_path / "old.pdf"
    pdf_new = tmp_path / "new.pdf"
    pdf_old.write_bytes(b"%PDF-1.4 old")
    pdf_new.write_bytes(b"%PDF-1.4 new")

    # Cached bulletin for "old" (already parsed in a prior full run)
    cached = Bulletin(
        category="Serie B",
        title="B/1",
        date="2025-01-01",
        pdf_path=str(pdf_old),
        matches=[Match("A", "B", "10 - 5", "ROSSI G.", "A", "B")],
        sanctions=[],
    )
    save_bulletin(cached)
    old_txt = text_dir / "old.txt"
    old_txt.write_text("cached text")
    t = time.time()
    os.utime(pdf_old, (t, t))
    os.utime(old_txt, (t + 10, t + 10))  # text cache newer than PDF -> "fresh"

    # "new" has text on disk but no bulletin cache yet
    new_text = (fixtures_dir / "bulletin_serie_b_mini.txt").read_text()
    new_txt = text_dir / "new.txt"
    new_txt.write_text(new_text)
    os.utime(pdf_new, (t, t))
    os.utime(new_txt, (t + 10, t + 10))

    patch_extract_text(new_text)
    parse_calls: list[str] = []
    real_parse = __import__("src.parse", fromlist=["parse_bulletin"]).parse_bulletin

    def fake_parse(category, title, date, pdf_path):
        parse_calls.append(pdf_path)
        return real_parse(category, title, date, pdf_path)

    monkeypatch.setattr("src.parse.parse_bulletin", fake_parse)

    entries = [_FakeEntry(str(pdf_old)), _FakeEntry(str(pdf_new), title="B/24")]
    bulletins = parse_all(entries, only_missing=True)

    assert str(pdf_old) not in parse_calls
    assert str(pdf_new) in parse_calls
    assert len(bulletins) == 2
    assert has_bulletin_cache(pdf_old)
    assert has_bulletin_cache(pdf_new)
    assert load_bulletin(pdf_old).matches[0].referee == "ROSSI G."


def test_full_run_always_reparses_and_updates_cache(tmp_path, monkeypatch, patch_extract_text, fixtures_dir):
    cache_dir = tmp_path / "bulletin_cache"
    text_dir = tmp_path / "text"
    cache_dir.mkdir()
    text_dir.mkdir()
    monkeypatch.setattr(cfg, "BULLETIN_CACHE_DIR", cache_dir)
    monkeypatch.setattr(cfg, "TEXT_DIR", text_dir)

    pdf = tmp_path / "one.pdf"
    pdf.write_bytes(b"%PDF-1.4")
    text = (fixtures_dir / "bulletin_serie_b_mini.txt").read_text()
    (text_dir / "one.txt").write_text(text)
    patch_extract_text(text)

    entries = [_FakeEntry(str(pdf))]
    b1 = parse_all(entries, only_missing=False)
    assert len(b1) == 1
    assert has_bulletin_cache(pdf)

    stale = json.loads((cache_dir / "one.json").read_text())
    stale["matches"] = []
    (cache_dir / "one.json").write_text(json.dumps(stale))

    b2 = parse_all(entries, only_missing=False)
    assert len(b2[0].matches) == 3
