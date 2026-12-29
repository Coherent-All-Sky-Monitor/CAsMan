"""Test configuration and fixtures for CAsMan tests."""

import os
from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def set_casman_db_env_vars(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Robustly isolate both parts and assembled DBs for every test."""
    # Create unique temp subdirectory for this test
    temp_dir = str(tmp_path)
    parts_db = os.path.join(temp_dir, "parts.db")
    assembled_db = os.path.join(temp_dir, "assembled_casm.db")

    # Clean up any existing databases
    os.makedirs(temp_dir, exist_ok=True)
    if os.path.exists(parts_db):
        os.remove(parts_db)
    if os.path.exists(assembled_db):
        os.remove(assembled_db)

    # Set environment variables to redirect database paths
    monkeypatch.setenv("CASMAN_PARTS_DB", parts_db)
    monkeypatch.setenv("CASMAN_ASSEMBLED_DB", assembled_db)
    monkeypatch.setenv("CASMAN_DATABASE_DIR", temp_dir)

    # Also redirect barcode directory to temp
    barcode_test_dir = os.path.join(temp_dir, "barcodes")
    os.makedirs(barcode_test_dir, exist_ok=True)
    monkeypatch.setenv("CASMAN_BARCODE_DIR", barcode_test_dir)
