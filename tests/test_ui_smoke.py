"""Смоук-тест главного окна: создание QApplication и MainWindow (offscreen)."""

from __future__ import annotations

import os
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import cast

import pytest
from PySide6.QtWidgets import QApplication

pytestmark = [
    pytest.mark.skipif(sys.platform != "win32", reason="GUI-тест только для Windows"),
    pytest.mark.filterwarnings("ignore::DeprecationWarning"),
]


@pytest.fixture(scope="module")
def qapp() -> Iterator[QApplication]:
    """QApplication в offscreen-режиме (без реального окна)."""
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    existing = QApplication.instance()
    app = cast(QApplication, existing) if existing is not None else QApplication([])
    yield app


def test_main_window_creates_and_loads_strategies(qapp: QApplication) -> None:
    """Окно создаётся, стратегии из конфига проекта загружаются в список."""
    from zapret_gui.ui.main_window import MainWindow

    window = MainWindow()
    try:
        assert window.strategy_combo.count() >= 1
        # Первая стратегия должна собирать команду из exe бандла.
        strategy = window.strategy_combo.itemData(0)
        assert strategy is not None
        assert strategy.build_command(Path("E:/bundle"))[0].endswith(".exe")
    finally:
        window.close()
