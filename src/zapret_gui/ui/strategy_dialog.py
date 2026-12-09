"""Диалоговое окно «Стратегии»: по-пресетное редактирование с сохранением.

Модель сохранения: каждый пресет пишется в файл отдельно — по кнопке
«Сохранить», а также автоматически при переключении строк, добавлении,
удалении и закрытии окна, если есть несохранённые изменения и пользователь
подтвердил их запись. Изменения отслеживаются сравнением полей редактора
с сохранёнными значениями.
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from zapret_gui import config as cfg
from zapret_gui import processes
from zapret_gui.processes import ENGINE_NAMES

# Движок по умолчанию для новой стратегии.
DEFAULT_ENGINE = "winws2.exe"


def validate_strategy(name: str, args: list[str]) -> str | None:
    """Проверить стратегию; вернуть текст ошибки или None, если всё в порядке.

    Args:
        name: Имя стратегии.
        args: Список аргументов командной строки.

    Returns:
        Описание проблемы либо None.
    """
    if not name.strip():
        return "не указано имя стратегии"
    if not args:
        return "добавьте хотя бы один аргумент (по строке на аргумент)"
    return None


class StrategyDialog(QDialog):
    """Редактор списка стратегий с сохранением каждого пресета отдельно.

    «Сохранить» валидирует и пишет текущий пресет в файл конфига. При
    переключении строк, добавлении, удалении и закрытии окна несохранённые
    изменения не теряются молча: пользователь получает запрос
    «Сохранить / Отбросить / Отмена».

    Аргументы редактируются построчно: одна строка — один аргумент;
    плейсхолдер ``{BUNDLE}`` заменяется на папку бандла при запуске.
    """

    def __init__(
        self,
        app_config: cfg.AppConfig,
        config_path: Path | None = None,
        bundle_dir: Path | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Стратегии")
        self.resize(820, 540)
        self._config = app_config
        self._config_path = config_path
        self._bundle_dir = bundle_dir
        # Был ли хоть один успех «Сохранить» — для лога главного окна.
        self.saved_any = False
        # Строка, содержимое которой сейчас в редакторе; -1 — черновик
        # нового пресета (в список и файл ещё не добавлен). Отдельна от
        # currentRow: при сигнале currentRowChanged currentRow — уже новая.
        self._editing_row = -1
        # Последняя выбранная «настоящая» строка — куда возвращать выделение,
        # если пользователь отменил уход с черновика.
        self._return_row = 0
        # Рабочая копия списка; каждое «Сохранить» фиксируется в файле.
        self._strategies: list[cfg.Strategy] = [
            cfg.Strategy(name=s.name, engine=s.engine, args=list(s.args))
            for s in app_config.strategies
        ]

        layout = QVBoxLayout(self)
        row = QHBoxLayout()

        # Слева — список стратегий.
        self.list_widget = QListWidget()
        self.list_widget.currentRowChanged.connect(self._on_row_changed)
        row.addWidget(self.list_widget, 1)

        # Посередине — кнопки управления списком.
        column = QVBoxLayout()
        add_btn = QPushButton("Добавить")
        add_btn.setToolTip("Создать черновик нового пресета (в файл — по «Сохранить»)")
        add_btn.clicked.connect(self._on_add)
        column.addWidget(add_btn)
        remove_btn = QPushButton("Удалить")
        remove_btn.clicked.connect(self._on_remove_clicked)
        column.addWidget(remove_btn)
        column.addStretch(1)
        row.addLayout(column)

        # Справа — редактор выбранной стратегии.
        editor = QVBoxLayout()
        editor.addWidget(QLabel("Имя стратегии:"))
        self.name_edit = QLineEdit()
        editor.addWidget(self.name_edit)
        editor.addWidget(QLabel("Движок:"))
        self.engine_combo = QComboBox()
        self.engine_combo.addItems(sorted(ENGINE_NAMES))
        editor.addWidget(self.engine_combo)
        editor.addWidget(
            QLabel("Аргументы (по одному на строку; {BUNDLE} — папка бандла):")
        )
        self.args_edit = QPlainTextEdit()
        self.args_edit.setPlaceholderText(
            "--filter-tcp=443\n"
            "--hostlist={BUNDLE}\\youtube.txt\n"
            "--lua-desync=multidisorder:pos=1,midsld"
        )
        editor.addWidget(self.args_edit, 1)
        row.addLayout(editor, 2)

        layout.addLayout(row, 1)

        # Низ: состояние пресета слева, кнопки «Сохранить»/«Закрыть» справа.
        bottom = QHBoxLayout()
        self.status_label = QLabel("Сохранено")
        bottom.addWidget(self.status_label)
        bottom.addStretch(1)
        validate_btn = QPushButton("Проверить")
        validate_btn.setToolTip(
            "Запустить движок с аргументами из редактора и перехватить "
            "ошибки старта (синтаксис Lua, неизвестные аргументы). "
            "Живой процесс останавливается через 5 секунд."
        )
        validate_btn.clicked.connect(self._on_validate)
        bottom.addWidget(validate_btn)
        save_btn = QPushButton("Сохранить")
        save_btn.setDefault(True)
        save_btn.setToolTip("Записать текущий пресет в config/strategies.json")
        save_btn.clicked.connect(self._on_save)
        close_btn = QPushButton("Закрыть")
        close_btn.clicked.connect(self._on_close)
        bottom.addWidget(save_btn)
        bottom.addWidget(close_btn)
        layout.addLayout(bottom)

        # Слежение за изменениями для подписи состояния.
        self.name_edit.textChanged.connect(self._update_status)
        self.args_edit.textChanged.connect(self._update_status)
        self.engine_combo.currentTextChanged.connect(self._update_status)

        self._refresh_list(0)

    # ------------------------------------------------------------- список

    def _refresh_list(self, select: int) -> None:
        """Перезаполнить список стратегий и выбрать строку ``select``.

        Сигналы списка блокируются на время заполнения, чтобы переход к
        новой строке не сработал как «переключение с несохранёнными
        изменениями».
        """
        self.list_widget.blockSignals(True)
        self.list_widget.clear()
        for strategy in self._strategies:
            self.list_widget.addItem(strategy.name)
        row = -1
        if self._strategies:
            row = min(max(select, 0), len(self._strategies) - 1)
            self.list_widget.setCurrentRow(row)
        self.list_widget.blockSignals(False)
        if row >= 0:
            self._load_current()
        else:
            self._clear_editor()
        self._update_status()

    def _load_current(self) -> None:
        """Загрузить выбранную стратегию в поля редактора."""
        row = self.list_widget.currentRow()
        if not (0 <= row < len(self._strategies)):
            self._clear_editor()
            return
        self._editing_row = row
        self._return_row = row
        strategy = self._strategies[row]
        self.name_edit.setText(strategy.name)
        if strategy.engine not in ENGINE_NAMES:
            # Неизвестный движок (например, из старого конфига) — добавляем.
            self.engine_combo.addItem(strategy.engine)
        self.engine_combo.setCurrentText(strategy.engine)
        self.args_edit.setPlainText("\n".join(strategy.args))

    def _clear_editor(self) -> None:
        """Очистить поля редактора (черновик нового пресета)."""
        self._editing_row = -1
        self.name_edit.clear()
        self.engine_combo.setCurrentText(DEFAULT_ENGINE)
        self.args_edit.clear()

    def _args_from_editor(self) -> list[str]:
        """Разобрать аргументы из текстового поля: построчно, без пустых строк."""
        return [
            line.strip()
            for line in self.args_edit.toPlainText().splitlines()
            if line.strip()
        ]

    # ---------------------------------------------------------- состояние

    def _has_unsaved_changes(self) -> bool:
        """Есть ли в редакторе изменения, не записанные в пресет."""
        if self._editing_row == -1:
            # Черновик: изменён, если что-то уже введено.
            return bool(self.name_edit.text().strip()) or bool(self._args_from_editor())
        if not (0 <= self._editing_row < len(self._strategies)):
            return False
        strategy = self._strategies[self._editing_row]
        return (
            self.name_edit.text().strip() != strategy.name
            or self.engine_combo.currentText() != strategy.engine
            or self._args_from_editor() != strategy.args
        )

    def _update_status(self) -> None:
        """Обновить подпись состояния под редактором."""
        if not self._strategies and not self._has_unsaved_changes():
            text = "Список пуст"
        elif self._editing_row == -1:
            text = "Новый пресет — не сохранён"
        elif self._has_unsaved_changes():
            text = "Есть несохранённые изменения"
        else:
            text = "Сохранено"
        self.status_label.setText(text)

    def _restore_selection(self) -> None:
        """Вернуть выделение на редактируемую строку (после отмены/ошибки)."""
        target = self._editing_row if self._editing_row >= 0 else self._return_row
        if self._strategies:
            target = min(max(target, 0), len(self._strategies) - 1)
        else:
            target = -1
        self.list_widget.blockSignals(True)
        self.list_widget.setCurrentRow(target)
        self.list_widget.blockSignals(False)

    # -------------------------------------------------------- сохранение

    def _save_current(self) -> bool:
        """Проверить и записать текущий пресет в файл конфига.

        Returns:
            True при успехе; False при ошибке валидации (показано
            предупреждение, диалог остаётся открытым).
        """
        name = self.name_edit.text().strip()
        engine = self.engine_combo.currentText() or DEFAULT_ENGINE
        args = self._args_from_editor()
        error = validate_strategy(name, args)
        if error is not None:
            label = name or "(без имени)"
            QMessageBox.warning(self, "Ошибка", f"Пресет «{label}»: {error}.")
            return False
        if self._editing_row == -1:
            # Черновик — добавляем в конец списка, сохраняем и выбираем его.
            self._strategies.append(cfg.Strategy(name=name, engine=engine, args=args))
            self._config.strategies = self._strategies
            self._config.save(self._config_path)
            self.saved_any = True
            self._refresh_list(len(self._strategies) - 1)
            return True
        strategy = self._strategies[self._editing_row]
        strategy.name = name
        strategy.engine = engine
        strategy.args = args
        self._config.strategies = self._strategies
        self._config.save(self._config_path)
        self.saved_any = True
        item = self.list_widget.item(self._editing_row)
        if item is not None:
            item.setText(name)
        self._update_status()
        return True

    def _confirm_pending_changes(self) -> bool:
        """Если есть несохранённые изменения — спросить пользователя.

        «Да» — сохранить и продолжить; «Нет» — отбросить правки и
        продолжить; «Отмена» — прервать действие.

        Returns:
            True — можно продолжать; False — пользователь отменил или
            сохранение не прошло валидацию.
        """
        if not self._has_unsaved_changes():
            return True
        label = self.name_edit.text().strip() or "(без имени)"
        answer = QMessageBox.question(
            self,
            "Несохранённые изменения",
            f"Пресет «{label}» изменён. Сохранить перед продолжением?",
            QMessageBox.StandardButton.Yes
            | QMessageBox.StandardButton.No
            | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Yes,
        )
        if answer == QMessageBox.StandardButton.Yes:
            return self._save_current()
        # «Нет» — отбросить правки и продолжить; «Отмена» — прервать.
        return answer == QMessageBox.StandardButton.No

    # ---------------------------------------------------------- действия

    def _on_save(self) -> None:
        """Кнопка «Сохранить»: записать текущий пресет в файл."""
        self._save_current()

    def _on_validate(self) -> None:
        """Кнопка «Проверить»: прогон движка с текущего содержимого редактора."""
        name = self.name_edit.text().strip()
        engine = self.engine_combo.currentText() or DEFAULT_ENGINE
        args = self._args_from_editor()
        error = validate_strategy(name, args)
        if error is not None:
            QMessageBox.warning(self, "Ошибка", f"Нельзя проверить: {error}.")
            return
        bundle = self._bundle_dir
        if bundle is None or not bundle.is_dir():
            QMessageBox.warning(
                self, "Ошибка", "Папка бандла не найдена — укажите её в настройках."
            )
            return
        label = name or "(без имени)"
        command = cfg.Strategy(name=name, engine=engine, args=args).build_command(
            bundle
        )
        note = ""
        if processes.ZapretProcessManager.find_running():
            note = "\nВнимание: zapret уже запущен — проверка прошла при его работе."
        try:
            result = processes.check_engine_startup(command, cwd=bundle)
        except RuntimeError as exc:
            QMessageBox.critical(self, "Проверка стратегии", str(exc))
            return
        lines = [line for line in result.output.splitlines() if line.strip()]
        tail = ("\n\n" + "\n".join(lines[-15:])) if lines else ""
        if result.ok:
            QMessageBox.information(
                self,
                "Проверка стратегии",
                f"«{label}»: движок стартовал без ошибок, остановлен "
                f"через {processes.VALIDATE_TIMEOUT_S:.0f} с.{note}{tail}",
            )
        else:
            QMessageBox.warning(
                self,
                "Проверка стратегии",
                f"«{label}»: движок завершился на старте "
                f"(код {result.returncode}).{note}{tail}",
            )

    def _on_row_changed(self, row: int) -> None:
        """При смене строки: спросить про правки, затем загрузить строку."""
        if not self._confirm_pending_changes():
            self._restore_selection()
            return
        self._load_current()

    def _on_add(self) -> None:
        """Создать черновик нового пресета; в файл он попадёт по «Сохранить»."""
        if not self._confirm_pending_changes():
            return
        if self._editing_row >= 0:
            self._return_row = self._editing_row
        self._clear_editor()
        self._update_status()

    def _on_remove_clicked(self) -> None:
        """Удалить выбранную стратегию: спросить про правки и подтвердить."""
        row = self.list_widget.currentRow()
        if not (0 <= row < len(self._strategies)):
            return
        # Правки другой стратегии не должны потеряться молча.
        if self._editing_row != row and not self._confirm_pending_changes():
            return
        name = self._strategies[row].name or "(без имени)"
        confirm = QMessageBox.question(
            self,
            "Удаление пресета",
            f"Удалить пресет «{name}»?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if confirm == QMessageBox.StandardButton.Yes:
            self.remove_strategy(row)

    def remove_strategy(self, row: int) -> None:
        """Удалить стратегию с указанной позицией и сразу сохранить файл.

        Диалог подтверждения не показывает (используется кнопкой удаления
        и тестами).
        """
        if not (0 <= row < len(self._strategies)):
            return
        edited = self._editing_row
        self._strategies.pop(row)
        self._config.strategies = self._strategies
        self._config.save(self._config_path)
        self.saved_any = True
        if edited == -1 or edited == row or not self._strategies:
            # Редактировали удаляемый пресет (или черновик/список пуст) —
            # выбираем соседнюю строку на его месте.
            self._refresh_list(min(row, len(self._strategies) - 1))
        else:
            # Индексы строк после удалённой сдвигаются на одну.
            self._editing_row = edited - 1
            self._return_row = self._editing_row
            self._refresh_list(self._editing_row)

    def _on_close(self) -> None:
        """Закрыть диалог, предварительно спросив про несохранённые правки."""
        if self._confirm_pending_changes():
            self.accept()

    def reject(self) -> None:
        """Escape и закрытие окна ведут себя как «Закрыть» (с тем же вопросом)."""
        self._on_close()
