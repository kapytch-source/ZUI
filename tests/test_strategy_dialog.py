"""Тесты редактора стратегий «Стратегии...» (offscreen, Windows-only).

Модель сохранения: каждое «Сохранить» пишет пресет в файл; переключение
строк, добавление, удаление и закрытие окна спрашивают про несохранённые
изменения. QMessageBox подменяется fixture-й ``box``, иначе модалки
подвесили бы тест.
"""

from __future__ import annotations

import os
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import cast

import pytest
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox

from zapret_gui import config as cfg
from zapret_gui import processes
from zapret_gui.ui.strategy_dialog import StrategyDialog, validate_strategy

pytestmark = [
    pytest.mark.skipif(sys.platform != "win32", reason="GUI-тест только для Windows"),
    pytest.mark.filterwarnings("ignore::DeprecationWarning"),
]

Yes = QMessageBox.StandardButton.Yes
No = QMessageBox.StandardButton.No
Cancel = QMessageBox.StandardButton.Cancel


@pytest.fixture(scope="module")
def qapp() -> Iterator[QApplication]:
    """QApplication в offscreen-режиме (без реального окна)."""
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    existing = QApplication.instance()
    app = cast(QApplication, existing) if existing is not None else QApplication([])
    yield app


class BoxControl:
    """Управление ответами QMessageBox в тестах."""

    def __init__(self) -> None:
        self.answers: list[QMessageBox.StandardButton] = []
        self.questions: list[str] = []
        self.warnings: list[str] = []

    def question(
        self, parent: object, title: str, text: str, *args: object
    ) -> QMessageBox.StandardButton:
        """Записать вопрос и вернуть следующий заготовленный ответ."""
        self.questions.append(text)
        return self.answers.pop(0) if self.answers else No

    def warning(
        self, parent: object, title: str, text: str, *args: object
    ) -> QMessageBox.StandardButton:
        """Записать предупреждение (тест не должен зависать на модалке)."""
        self.warnings.append(text)
        return Yes


@pytest.fixture
def box(monkeypatch: pytest.MonkeyPatch) -> BoxControl:
    """Подменить QMessageBox.question/warning управляемой заглушкой."""
    control = BoxControl()
    monkeypatch.setattr(QMessageBox, "question", control.question)
    monkeypatch.setattr(QMessageBox, "warning", control.warning)
    return control


def test_validate_strategy() -> None:
    """Валидация: пустые имя/аргументы — ошибка, полная стратегия — ок."""
    assert validate_strategy("", ["--x=1"]) is not None
    assert validate_strategy("   ", ["--x=1"]) is not None
    assert validate_strategy("имя", []) is not None
    assert validate_strategy("имя", ["--x=1"]) is None


def _two_strategies() -> cfg.AppConfig:
    """Конфиг с двумя стратегиями для тестов."""
    return cfg.AppConfig(
        strategies=[
            cfg.Strategy(name="первая", args=["--filter-tcp=443"]),
            cfg.Strategy(name="вторая", args=["--filter-tcp=80"]),
        ]
    )


def test_save_writes_current_preset(
    qapp: QApplication, tmp_path: Path, box: BoxControl
) -> None:
    """«Сохранить» пишет изменённый пресет; остальные не затрагиваются."""
    config_path = tmp_path / "strategies.json"
    dialog = StrategyDialog(_two_strategies(), config_path=config_path)
    try:
        assert not config_path.exists()  # до правок файл не трогали
        dialog.name_edit.setText("первая (правка)")
        dialog.args_edit.setPlainText("--filter-tcp=443\n--lua-desync=fake")
        dialog._on_save()

        saved = cfg.AppConfig.load(config_path)
        assert [s.name for s in saved.strategies] == ["первая (правка)", "вторая"]
        assert saved.strategies[0].args == ["--filter-tcp=443", "--lua-desync=fake"]
        assert dialog.status_label.text() == "Сохранено"
    finally:
        dialog.close()


def test_add_draft_saved_on_button(
    qapp: QApplication, tmp_path: Path, box: BoxControl
) -> None:
    """«Добавить» создаёт черновик; в файл он попадает по «Сохранить»."""
    config_path = tmp_path / "strategies.json"
    dialog = StrategyDialog(cfg.AppConfig(strategies=[]), config_path=config_path)
    try:
        dialog._on_add()
        assert dialog.list_widget.count() == 0  # черновик ещё не в списке
        assert not config_path.exists()
        dialog.name_edit.setText("своя стратегия")
        dialog.args_edit.setPlainText("--filter-tcp=80\n\n  --payload=http_req  \n")
        dialog._on_save()

        assert dialog.list_widget.count() == 1
        saved = cfg.AppConfig.load(config_path)
        assert [s.name for s in saved.strategies] == ["своя стратегия"]
        # Пустые строки отброшены, пробелы по краям убраны.
        assert saved.strategies[0].args == ["--filter-tcp=80", "--payload=http_req"]
        assert saved.strategies[0].engine == "winws2.exe"
    finally:
        dialog.close()


def test_invalid_draft_not_saved(
    qapp: QApplication, tmp_path: Path, box: BoxControl
) -> None:
    """Пресет без аргументов не сохраняется: предупреждение, файл не создан."""
    config_path = tmp_path / "strategies.json"
    dialog = StrategyDialog(cfg.AppConfig(strategies=[]), config_path=config_path)
    try:
        dialog._on_add()
        dialog.name_edit.setText("битая")
        assert dialog._save_current() is False
        assert box.warnings  # предупреждение показано
        assert not config_path.exists()
    finally:
        dialog.close()


def test_remove_saves_file(qapp: QApplication, tmp_path: Path, box: BoxControl) -> None:
    """Удаление пресета сразу фиксируется в файле."""
    config_path = tmp_path / "strategies.json"
    dialog = StrategyDialog(_two_strategies(), config_path=config_path)
    try:
        dialog.remove_strategy(0)
        assert dialog.list_widget.count() == 1
        saved = cfg.AppConfig.load(config_path)
        assert [s.name for s in saved.strategies] == ["вторая"]
    finally:
        dialog.close()


def test_row_switch_cancel_keeps_changes(
    qapp: QApplication, tmp_path: Path, box: BoxControl
) -> None:
    """«Отмена» при переключении: правки остаются, выделение возвращается."""
    config_path = tmp_path / "strategies.json"
    dialog = StrategyDialog(_two_strategies(), config_path=config_path)
    try:
        dialog.name_edit.setText("первая (правка)")
        box.answers.append(Cancel)
        dialog.list_widget.setCurrentRow(1)
        assert dialog.list_widget.currentRow() == 0  # выделение вернулось
        assert dialog.name_edit.text() == "первая (правка)"  # правки на месте
        assert not config_path.exists()  # ничего не сохранено
    finally:
        dialog.close()


def test_row_switch_yes_saves(
    qapp: QApplication, tmp_path: Path, box: BoxControl
) -> None:
    """«Да» при переключении: правки сохранены, открылась новая строка."""
    config_path = tmp_path / "strategies.json"
    dialog = StrategyDialog(_two_strategies(), config_path=config_path)
    try:
        dialog.name_edit.setText("первая (правка)")
        box.answers.append(Yes)
        dialog.list_widget.setCurrentRow(1)
        saved = cfg.AppConfig.load(config_path)
        assert saved.strategies[0].name == "первая (правка)"
        assert dialog.list_widget.currentRow() == 1
        assert dialog.name_edit.text() == "вторая"
    finally:
        dialog.close()


def test_row_switch_no_discards(
    qapp: QApplication, tmp_path: Path, box: BoxControl
) -> None:
    """«Нет» при переключении: правки отброшены, файл не записан."""
    config_path = tmp_path / "strategies.json"
    dialog = StrategyDialog(_two_strategies(), config_path=config_path)
    try:
        dialog.name_edit.setText("первая (правка)")
        box.answers.append(No)
        dialog.list_widget.setCurrentRow(1)
        assert dialog.name_edit.text() == "вторая"
        assert not config_path.exists()
    finally:
        dialog.close()


def test_close_asks_when_dirty(
    qapp: QApplication, tmp_path: Path, box: BoxControl
) -> None:
    """Закрытие с правками: «Отмена» оставляет диалог, «Да» сохраняет."""
    config_path = tmp_path / "strategies.json"
    dialog = StrategyDialog(_two_strategies(), config_path=config_path)
    dialog.name_edit.setText("первая (правка)")
    box.answers.append(Cancel)
    dialog._on_close()
    assert box.questions  # запрос был
    assert not config_path.exists()  # при отмене ничего не записано
    # Повторное закрытие с подтверждением: правки сохранены, диалог закрыт.
    box.answers.append(Yes)
    dialog._on_close()
    saved = cfg.AppConfig.load(config_path)
    assert saved.strategies[0].name == "первая (правка)"
    assert dialog.result() == QDialog.DialogCode.Accepted


def test_validate_runs_engine_with_editor_args(
    qapp: QApplication,
    tmp_path: Path,
    box: BoxControl,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """«Проверить» гоняет движок с аргументами редактора и показывает вердикт."""
    calls: list[list[str]] = []
    infos: list[str] = []

    def fake_check(
        command: list[str], cwd: Path, timeout_s: float = 5.0
    ) -> processes.EngineCheckResult:
        calls.append(command)
        return processes.EngineCheckResult(ok=True, returncode=None, output="JIT: ON")

    monkeypatch.setattr(processes, "check_engine_startup", fake_check)
    monkeypatch.setattr(
        QMessageBox,
        "information",
        staticmethod(lambda parent, title, text, *a: infos.append(text)),
    )
    dialog = StrategyDialog(
        _two_strategies(), config_path=tmp_path / "s.json", bundle_dir=tmp_path
    )
    try:
        dialog.args_edit.setPlainText("--lua-desync=fake")
        dialog._on_validate()
        assert calls and calls[0][0] == str(tmp_path / "winws2.exe")
        assert calls[0][1:] == ["--lua-desync=fake"]
        assert any("без ошибок" in text for text in infos)
    finally:
        dialog.close()


def test_validate_without_bundle_warns(
    qapp: QApplication, tmp_path: Path, box: BoxControl
) -> None:
    """Без папки бандла «Проверить» предупреждает и ничего не запускает."""
    dialog = StrategyDialog(_two_strategies(), config_path=tmp_path / "s.json")
    try:
        dialog._on_validate()
        assert any("бандла" in warning for warning in box.warnings)
    finally:
        dialog.close()
