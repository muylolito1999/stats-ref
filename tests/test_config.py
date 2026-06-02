"""Tests for season / output path configuration."""
from __future__ import annotations

from src import config as cfg


def test_default_xlsx_path_from_season():
    assert cfg.default_xlsx_path("Stagione Sportiva 2025/26").name == "referee_stats_2025_26.xlsx"
    assert cfg.default_xlsx_path("Stagione Sportiva 2026/27").name == "referee_stats_2026_27.xlsx"


def test_set_season_updates_label():
    original = cfg.SEASON_FOLDER_NAME
    try:
        cfg.set_season("Stagione Sportiva 2099/00")
        assert cfg.SEASON_FOLDER_NAME == "Stagione Sportiva 2099/00"
    finally:
        cfg.set_season(original)
