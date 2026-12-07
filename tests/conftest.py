"""Nạp chess-server.py (tên file có dấu gạch ngang nên không import thẳng được)."""
import importlib.util
from pathlib import Path

import pytest

_FILE = Path(__file__).resolve().parent.parent / "chess-server.py"


@pytest.fixture(scope="session")
def cs():
    spec = importlib.util.spec_from_file_location("chess_server", _FILE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    yield module
    module._dong_engine()
