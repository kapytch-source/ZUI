"""Главное окно GUI-приложения zapret (PySide6)."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import (
    QAction,
    QCloseEvent,
    QColor,
    QFont,
    QIcon,
    QPainter,
    QPixmap,
)
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QDialog,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSystemTrayIcon,
    QVBoxLayout,
    QWidget,
)

from zapret_gui import config as cfg
from zapret_gui import processes, service, system
from zapret_gui.system import BLOCKCHECK_SCRIPTS
from zapret_gui.ui.blockcheck_import_dialog import BlockcheckImportDialog
from zapret_gui.ui.blockcheck_params_dialog import BlockcheckParamsDialog
from zapret_gui.ui.settings_dialog import SettingsDialog
from zapret_gui.ui.strategy_dialog import StrategyDialog


def _make_tray_icon() -> QIcon:
    """Иконка приложения: assets/icon.png; если файла нет — нарисовать запасную."""
    if cfg.ICON_PATH.exists():
        icon = QIcon(str(cfg.ICON_PATH))
        if not icon.isNull():
            return icon
    # Запасной вариант: зелёный круг с белой «Z» (zapret).
    pixmap = QPixmap(64, 64)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor("#2ecc71"))
    painter.drawEllipse(2, 2, 60, 60)
    painter.setPen(QColor("white"))
    painter.setFont(QFont("Segoe UI", 30, QFont.Weight.Bold))
    painter.drawText(pixmap.rect(), Qt.AlignmentFlag.AlignCenter, "Z")
    painter.end()
    return QIcon(pixmap)


class MainWindow(QMainWindow):
    """Главное окно: стратегии, управление процессом, логи и системные операции."""

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("Zapret GUI — управление zapret2")
        self.setWindowIcon(_make_tray_icon())
        self.resize(920, 640)

        self.config = cfg.AppConfig.load()
        self.manager = processes.ZapretProcessManager()
        self._last_log_total = -1
        self.tray: QSystemTrayIcon | None = None
        self._tray_stop_action: QAction | None = None
        self._quitting = False
        self._tray_hint_shown = False

        self._build_ui()
        self._build_tray()
        self._reload_strategies()
        self._refresh_status()
        self._refresh_timestamps()

        # Таймер опроса статуса процесса и лога.
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._refresh_status)
        self._timer.start(1000)

    # ------------------------------------------------------------------ UI

    def _build_ui(self) -> None:
        """Собрать элементы интерфейса."""
        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)

        # Папка бандла (задаётся в «Настройках») и кнопка настроек.
        top_row = QHBoxLayout()
        self.bundle_label = QLabel(f"Папка бандла: {self.config.bundle_dir}")
        top_row.addWidget(self.bundle_label, 1)
        settings_btn = QPushButton("Настройки...")
        settings_btn.clicked.connect(self._open_settings)
        top_row.addWidget(settings_btn)
        open_btn = QPushButton("Открыть в проводнике")
        open_btn.clicked.connect(self._open_bundle_folder)
        top_row.addWidget(open_btn)
        root.addLayout(top_row)

        # Стратегия.
        strat_row = QHBoxLayout()
        strat_row.addWidget(QLabel("Стратегия:"))
        self.strategy_combo = QComboBox()
        strat_row.addWidget(self.strategy_combo, 1)
        strategies_btn = QPushButton("Стратегии...")
        strategies_btn.setToolTip("Добавить, изменить или удалить стратегии обхода DPI")
        strategies_btn.clicked.connect(self._open_strategies)
        strat_row.addWidget(strategies_btn)
        reload_btn = QPushButton("Перечитать конфиг")
        reload_btn.clicked.connect(self._reload_config)
        strat_row.addWidget(reload_btn)
        root.addLayout(strat_row)

        # Управление процессом.
        ctrl_row = QHBoxLayout()
        self.start_btn = QPushButton("Запустить")
        self.start_btn.clicked.connect(self._on_start)
        ctrl_row.addWidget(self.start_btn)
        self.stop_btn = QPushButton("Остановить")
        self.stop_btn.clicked.connect(self._on_stop)
        ctrl_row.addWidget(self.stop_btn)
        self.restart_btn = QPushButton("Перезапустить")
        self.restart_btn.clicked.connect(self._on_restart)
        ctrl_row.addWidget(self.restart_btn)
        self.status_label = QLabel("")
        ctrl_row.addWidget(self.status_label, 1)
        root.addLayout(ctrl_row)

        # Лог.
        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumBlockCount(3000)
        root.addWidget(self.log_view, 1)

        # Системные операции.
        root.addWidget(self._build_system_group())
        root.addWidget(self._build_service_group())
        root.addWidget(self._build_blockcheck_group())

    def _build_system_group(self) -> QGroupBox:
        """Группа операций с TCP timestamps."""
        group = QGroupBox("Система")
        layout = QHBoxLayout(group)
        self.timestamps_label = QLabel("TCP timestamps: ...")
        layout.addWidget(self.timestamps_label, 1)
        ts_on = QPushButton("Включить timestamps")
        ts_on.clicked.connect(lambda: self._on_set_timestamps(True))
        layout.addWidget(ts_on)
        ts_off = QPushButton("Выключить timestamps")
        ts_off.clicked.connect(lambda: self._on_set_timestamps(False))
        layout.addWidget(ts_off)
        return group

    def _build_service_group(self) -> QGroupBox:
        """Группа управления службой Windows."""
        group = QGroupBox("Служба Windows (автозапуск, экспериментально)")
        layout = QHBoxLayout(group)
        layout.addWidget(QLabel("Имя службы:"))
        self.service_name_edit = QLineEdit(service.DEFAULT_SERVICE_NAME)
        layout.addWidget(self.service_name_edit)
        self.service_status_label = QLabel("статус: ...")
        layout.addWidget(self.service_status_label, 1)
        refresh_btn = QPushButton("Обновить статус")
        refresh_btn.clicked.connect(self._refresh_service_status)
        layout.addWidget(refresh_btn)
        install_btn = QPushButton("Установить/обновить")
        install_btn.clicked.connect(self._on_install_service)
        layout.addWidget(install_btn)
        remove_btn = QPushButton("Удалить службу")
        remove_btn.clicked.connect(self._on_remove_service)
        layout.addWidget(remove_btn)
        return group

    def _build_blockcheck_group(self) -> QGroupBox:
        """Группа запуска blockcheck."""
        group = QGroupBox("Blockcheck (запускать только с остановленным zapret)")
        layout = QHBoxLayout(group)
        self.blockcheck_combo = QComboBox()
        self.blockcheck_combo.addItems(BLOCKCHECK_SCRIPTS)
        layout.addWidget(self.blockcheck_combo)
        run_btn = QPushButton("Запустить в отдельном окне")
        run_btn.clicked.connect(self._on_run_blockcheck)
        layout.addWidget(run_btn)
        params_btn = QPushButton("С параметрами…")
        params_btn.setToolTip(
            "Задать домены, протоколы и глубину сканирования (BATCH-режим, "
            "без вопросов в консоли)"
        )
        params_btn.clicked.connect(self._on_blockcheck_params)
        layout.addWidget(params_btn)
        import_btn = QPushButton("Импорт из лога…")
        import_btn.setToolTip(
            "Добавить сработавшие стратегии из blockcheck2.log в список пресетов"
        )
        import_btn.clicked.connect(self._on_blockcheck_import)
        layout.addWidget(import_btn)
        return group

    # ------------------------------------------------------------- действия

    def _open_settings(self) -> None:
        """Открыть диалог «Настройки»; применить изменения после «ОК»."""
        dialog = SettingsDialog(self.config, self)
        if dialog.exec():
            self.bundle_label.setText(f"Папка бандла: {self.config.bundle_dir}")
            self._append_log("Настройки обновлены.")

    def _open_strategies(self) -> None:
        """Открыть редактор списка стратегий; обновить combo после закрытия."""
        bundle = Path(self.config.bundle_dir)
        dialog = StrategyDialog(
            self.config,
            bundle_dir=bundle if bundle.is_dir() else None,
            parent=self,
        )
        if dialog.exec():
            self._reload_strategies()
            if dialog.saved_any:
                self._append_log("Список стратегий сохранён.")

    def _open_bundle_folder(self) -> None:
        """Открыть папку бандла в проводнике Windows."""
        bundle = self._bundle_dir()
        if bundle is not None:
            subprocess.Popen(["explorer", str(bundle)])

    def _bundle_dir(self) -> Path | None:
        """Вернуть путь к папке бандла из настроек (проверив существование)."""
        path = Path(self.config.bundle_dir)
        if not path.is_dir():
            QMessageBox.warning(self, "Ошибка", f"Папка не существует:\n{path}")
            return None
        return path

    def _reload_config(self) -> None:
        """Перечитать конфигурацию из файла и обновить список стратегий."""
        self.config = cfg.AppConfig.load()
        self.bundle_label.setText(f"Папка бандла: {self.config.bundle_dir}")
        self._reload_strategies()
        self._append_log("Конфигурация перечитана.")

    def _reload_strategies(self) -> None:
        """Заполнить выпадающий список стратегий из конфигурации."""
        self.strategy_combo.clear()
        for strategy in self.config.strategies:
            self.strategy_combo.addItem(strategy.name, strategy)

    def _selected_strategy(self) -> cfg.Strategy | None:
        """Вернуть выбранную стратегию или None с сообщением об ошибке."""
        strategy = self.strategy_combo.currentData()
        if not isinstance(strategy, cfg.Strategy):
            QMessageBox.warning(
                self,
                "Ошибка",
                "Стратегия не выбрана. Добавьте её в окне «Стратегии...» "
                "или проверьте файл конфига.",
            )
            return None
        return strategy

    def _on_start(self) -> None:
        """Запустить выбранную стратегию."""
        strategy = self._selected_strategy()
        bundle = self._bundle_dir()
        if strategy is None or bundle is None:
            return
        external = processes.ZapretProcessManager.find_running()
        if external:
            pids = ", ".join(str(p.pid) for p in external)
            QMessageBox.warning(
                self,
                "zapret уже запущен",
                f"Обнаружены процессы zapret (PID: {pids}).\n"
                "Сначала остановите их кнопкой «Остановить» или закройте вручную.",
            )
            return
        command = strategy.build_command(bundle)
        try:
            self.manager.start(command, cwd=bundle)
        except RuntimeError as exc:
            QMessageBox.critical(self, "Ошибка запуска", str(exc))
            return
        self._append_log(f"Запущена стратегия: {strategy.name}")
        self._refresh_status()

    def _on_stop(self) -> None:
        """Остановить все процессы zapret."""
        managed = self.manager.is_managed_running()
        if managed:
            self.manager.stop()
        stopped = self.manager.stop_all()
        self._append_log(f"Остановлено процессов: {stopped if stopped else '0'}")
        self._refresh_status()

    def _on_restart(self) -> None:
        """Перезапустить: остановить всё и запустить выбранную стратегию."""
        self._on_stop()
        self._on_start()

    def _on_set_timestamps(self, enabled: bool) -> None:
        """Включить/выключить TCP timestamps."""
        try:
            system.set_tcp_timestamps(enabled)
        except Exception as exc:  # noqa: BLE001 — показываем любую ошибку пользователю
            QMessageBox.critical(self, "Ошибка netsh", str(exc))
            return
        self._append_log(f"TCP timestamps: {'включены' if enabled else 'выключены'}")
        self._refresh_timestamps()

    def _on_install_service(self) -> None:
        """Установить или обновить службу Windows из выбранной стратегии."""
        strategy = self._selected_strategy()
        bundle = self._bundle_dir()
        if strategy is None or bundle is None:
            return
        name = self.service_name_edit.text().strip() or service.DEFAULT_SERVICE_NAME
        confirm = QMessageBox.question(
            self,
            "Установка службы",
            f"Установить службу «{name}» со стратегией:\n{strategy.name}\n\n"
            "Служба будет запущена автоматически при загрузке Windows.",
        )
        if confirm != QMessageBox.StandardButton.Yes:
            return
        try:
            summary = service.install_service(name, strategy.build_command(bundle))
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "Ошибка", str(exc))
            return
        QMessageBox.information(self, "Результат", summary)
        self._refresh_service_status()

    def _on_remove_service(self) -> None:
        """Удалить службу Windows."""
        name = self.service_name_edit.text().strip() or service.DEFAULT_SERVICE_NAME
        confirm = QMessageBox.question(
            self, "Удаление службы", f"Удалить службу «{name}»?"
        )
        if confirm != QMessageBox.StandardButton.Yes:
            return
        try:
            summary = service.remove_service(name)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "Ошибка", str(exc))
            return
        QMessageBox.information(self, "Результат", summary)
        self._refresh_service_status()

    def _on_run_blockcheck(self) -> None:
        """Запустить blockcheck в отдельном окне cmd."""
        bundle = self._bundle_dir()
        if bundle is None or not self._blockcheck_allowed():
            return
        script = self.blockcheck_combo.currentText()
        try:
            system.run_blockcheck(bundle, script)
        except (ValueError, OSError) as exc:
            QMessageBox.critical(self, "Ошибка", str(exc))

    def _blockcheck_allowed(self) -> bool:
        """Проверить, что zapret остановлен (blockcheck конфликтует за WinDivert)."""
        running = processes.ZapretProcessManager.find_running()
        if running:
            QMessageBox.warning(
                self,
                "Остановите zapret",
                "Blockcheck должен запускаться только с остановленным zapret "
                "и другими средствами обхода DPI.",
            )
            return False
        return True

    def _on_blockcheck_params(self) -> None:
        """Открыть окно параметров сканирования (запуск через BATCH=1)."""
        bundle = self._bundle_dir()
        if bundle is None or not self._blockcheck_allowed():
            return
        dialog = BlockcheckParamsDialog(bundle, parent=self)
        if dialog.exec() == QDialog.DialogCode.Accepted and dialog.started_script:
            self._append_log(
                f"Blockcheck ({dialog.started_script}) запущен с параметрами; "
                "весь вывод сохраняется в blockcheck2.log."
            )

    def _on_blockcheck_import(self) -> None:
        """Импортировать сработавшие стратегии из лога blockcheck в пресеты."""
        dialog = BlockcheckImportDialog(self.config, parent=self)
        if dialog.exec() == QDialog.DialogCode.Accepted and dialog.saved_any:
            self._reload_strategies()
            self._append_log("Стратегии из лога blockcheck импортированы в config.")

    # -------------------------------------------------------------- статусы

    def _refresh_status(self) -> None:
        """Обновить статус процесса, кнопки и лог."""
        managed = self.manager.is_managed_running()
        external = processes.ZapretProcessManager.find_running()
        if managed:
            self.status_label.setText(f"● ЗАПУЩЕНО (PID {self.manager.pid})")
        elif external:
            pids = ", ".join(str(p.pid) for p in external)
            self.status_label.setText(f"● Запущен вне GUI (PID: {pids})")
        else:
            self.status_label.setText("○ Остановлен")
        self.start_btn.setEnabled(not managed and not external)
        self.stop_btn.setEnabled(bool(managed or external))
        self.restart_btn.setEnabled(managed or not external)
        if self.tray is not None:
            self.tray.setToolTip(f"Zapret GUI — {self.status_label.text()}")
        if self._tray_stop_action is not None:
            self._tray_stop_action.setEnabled(bool(managed or external))
        self._update_log()

    def _refresh_timestamps(self) -> None:
        """Обновить отображение состояния TCP timestamps."""
        try:
            raw = system.get_tcp_timestamps_raw()
        except (OSError, subprocess.SubprocessError) as exc:
            self.timestamps_label.setText(f"TCP timestamps: статус недоступен ({exc})")
            return
        state = system.parse_timestamps_state(raw)
        self.timestamps_label.setText(
            state or "TCP timestamps: состояние не распознано"
        )

    def _refresh_service_status(self) -> None:
        """Обновить статус службы Windows."""
        name = self.service_name_edit.text().strip() or service.DEFAULT_SERVICE_NAME
        try:
            status = service.service_status(name)
        except Exception as exc:  # noqa: BLE001
            status = f"ошибка: {exc}"
        self.service_status_label.setText(f"статус: {status}")

    def _update_log(self) -> None:
        """Обновить панель лога, если появились новые строки."""
        collector = self.manager.collector
        if collector is None:
            return
        total = collector.total
        if total == self._last_log_total:
            return
        self._last_log_total = total
        lines = collector.tail(500)
        self.log_view.setPlainText("\n".join(lines))

    def _append_log(self, message: str) -> None:
        """Добавить служебное сообщение в панель лога."""
        self.log_view.appendPlainText(message)

    # ------------------------------------------------------------------ трей

    def _build_tray(self) -> None:
        """Создать иконку в системном трее с контекстным меню."""
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return
        self.tray = QSystemTrayIcon(_make_tray_icon(), self)
        self.tray.setToolTip("Zapret GUI")
        menu = QMenu(self)
        show_action = menu.addAction("Показать окно")
        show_action.triggered.connect(self._show_from_tray)
        self._tray_stop_action = menu.addAction("Остановить zapret")
        self._tray_stop_action.triggered.connect(self._on_stop)
        self._tray_stop_action.setEnabled(False)
        menu.addSeparator()
        exit_action = menu.addAction("Выход")
        exit_action.triggered.connect(self._quit_application)
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(self._on_tray_activated)
        self.tray.show()

    def _on_tray_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        """Двойной клик (или одинарный Trigger) по иконке — показать окно."""
        if reason == QSystemTrayIcon.ActivationReason.Trigger:
            self._show_from_tray()

    def _show_from_tray(self) -> None:
        """Показать и активировать главное окно."""
        self.showNormal()
        self.activateWindow()

    def _quit_application(self) -> None:
        """Выйти из приложения, спросив, что делать с запущенным zapret."""
        if self.manager.is_managed_running():
            box = QMessageBox(self)
            box.setWindowTitle("Выход")
            box.setText("zapret запущен через это окно. Остановить его при выходе?")
            stop_btn = box.addButton("Остановить", QMessageBox.ButtonRole.AcceptRole)
            box.addButton("Оставить работать", QMessageBox.ButtonRole.ActionRole)
            cancel_btn = box.addButton("Отмена", QMessageBox.ButtonRole.RejectRole)
            box.setDefaultButton(stop_btn)
            box.exec()
            clicked = box.clickedButton()
            if clicked is cancel_btn:
                return
            if clicked is stop_btn:
                self.manager.stop()
        self._quitting = True
        QApplication.quit()

    # --------------------------------------------------------------- закрытие

    def closeEvent(self, event: QCloseEvent) -> None:
        """Закрытие: свернуть в трей или выйти (зависит от настройки)."""
        if self._quitting:
            event.accept()
            return
        if not self.config.minimize_to_tray or self.tray is None:
            # Как раньше: спросить про zapret и завершить приложение.
            event.ignore()
            self._quit_application()
            return
        self.hide()
        if not self._tray_hint_shown:
            self._tray_hint_shown = True
            self.tray.showMessage(
                "Zapret GUI",
                "Программа свёрнута в трей. Выход — через меню трея.",
                QSystemTrayIcon.MessageIcon.Information,
                3000,
            )
        event.ignore()


def run_app() -> int:
    """Создать QApplication и показать главное окно.

    Returns:
        Код возврата приложения.
    """
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)  # окно можно закрыть в трей
    window = MainWindow()
    window.show()
    return app.exec()
