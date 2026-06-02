"""Persist parsed bulletins so incremental runs can merge with prior results."""
from __future__ import annotations

import json
from dataclasses import asdict
from pathlib import Path

from . import config as cfg
from .parse import Bulletin, Match, Sanction


def _cache_path(pdf_path: str | Path) -> Path:
    return cfg.BULLETIN_CACHE_DIR / (Path(pdf_path).stem + ".json")


def bulletin_cache_path(pdf_path: str | Path) -> Path:
    return _cache_path(pdf_path)


def has_bulletin_cache(pdf_path: str | Path) -> bool:
    return _cache_path(pdf_path).exists()


def save_bulletin(bulletin: Bulletin) -> None:
    path = _cache_path(bulletin.pdf_path)
    path.write_text(
        json.dumps(asdict(bulletin), ensure_ascii=False, indent=0),
        encoding="utf-8",
    )


def load_bulletin(pdf_path: str | Path) -> Bulletin:
    raw = json.loads(_cache_path(pdf_path).read_text(encoding="utf-8"))
    return Bulletin(
        category=raw["category"],
        title=raw["title"],
        date=raw["date"],
        pdf_path=raw["pdf_path"],
        matches=[Match(**m) for m in raw.get("matches", [])],
        sanctions=[Sanction(**s) for s in raw.get("sanctions", [])],
        warnings=list(raw.get("warnings", [])),
    )
