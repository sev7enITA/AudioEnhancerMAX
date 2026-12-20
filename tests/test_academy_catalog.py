from pathlib import Path

from scripts.check_academy import validate


def test_catalog_covers_application_navigation_and_existing_controls():
    assert validate(Path(__file__).resolve().parents[1]) > 0
