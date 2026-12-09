"""Диалог «Blockcheck — параметры сканирования»: запуск скана через BATCH=1."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from zapret_gui import system
from zapret_gui.system import BLOCKCHECK_SCRIPTS, BlockcheckParams


class BlockcheckParamsDialog(QDialog):
    """Задание параметров сканирования и запуск blockcheck.

    Параметры передаются blockcheck2.sh переменными окружения вместе с
    BATCH=1 — скрипт не задаёт вопросов, скан выполняется до конца, а весь
    вывод сохраняется в blockcheck2.log (переживает закрытие окна по Ctrl+C).
    """

    def __init__(self, bundle_dir: Path, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Blockcheck — параметры сканирования")
        self.resize(620, 480)
        self._bundle_dir = bundle_dir
        self.started_script: str | None = None

        layout = QVBoxLayout(self)
        form = QFormLayout()

        self.script_combo = QComboBox()
        self.script_combo.addItems(BLOCKCHECK_SCRIPTS)
        self.script_combo.setCurrentText("blockcheck2.cmd")
        self.script_combo.setToolTip(
            "blockcheck2 — основной скрипт (zapret2, --lua-desync);\n"
            "варианты kyber используют curl-kyber вместо curl"
        )
        form.addRow("Скрипт:", self.script_combo)

        self.test_combo = QComboBox()
        tests = system.list_blockcheck_tests(bundle_dir)
        self.test_combo.addItems(tests if tests else ["standard"])
        if "standard" in tests:
            self.test_combo.setCurrentText("standard")
        self.test_combo.setToolTip("Каталог тестов внутри blockcheck2.d")
        form.addRow("Набор тестов:", self.test_combo)

        self.domains_edit = QLineEdit()
        self.domains_edit.setPlaceholderText("rutracker.org youtube.com (через пробел)")
        self.domains_edit.setToolTip(
            "Если пусто — домен скрипта по умолчанию (rutracker.org)"
        )
        form.addRow("Домены:", self.domains_edit)

        self.ipvs_combo = QComboBox()
        self.ipvs_combo.addItems(["4", "6", "46"])
        self.ipvs_combo.setToolTip(
            "IP-версии: 4 — только IPv4, 6 — только IPv6, 46 — обе (медленнее)"
        )
        form.addRow("IP-версии:", self.ipvs_combo)

        self.http_check = QCheckBox("HTTP")
        self.http_check.setChecked(True)
        self.tls12_check = QCheckBox("HTTPS TLS 1.2")
        self.tls12_check.setChecked(True)
        self.tls13_check = QCheckBox("HTTPS TLS 1.3")
        self.http3_check = QCheckBox("HTTP/3 (QUIC)")
        protocols = QVBoxLayout()
        protocols.addWidget(self.http_check)
        protocols.addWidget(self.tls12_check)
        protocols.addWidget(self.tls13_check)
        protocols.addWidget(self.http3_check)
        form.addRow("Протоколы:", protocols)

        self.repeats_spin = QSpinBox()
        self.repeats_spin.setRange(1, 20)
        self.repeats_spin.setToolTip("Число прогонов каждой стратегии (надёжность)")
        self.parallel_check = QCheckBox("параллельно")
        self.parallel_check.setEnabled(False)
        self.parallel_check.setToolTip(
            "Имеет смысл только при повторах > 1 (быстрее, но выше нагрузка)"
        )
        repeats_row = QHBoxLayout()
        repeats_row.addWidget(self.repeats_spin)
        repeats_row.addWidget(self.parallel_check)
        repeats_row.addStretch(1)
        repeats_widget = QWidget()
        repeats_widget.setLayout(repeats_row)
        self.repeats_spin.valueChanged.connect(self._on_repeats_changed)
        form.addRow("Повторы:", repeats_widget)

        self.scanlevel_combo = QComboBox()
        self.scanlevel_combo.addItems(["veryquick", "quick", "standard", "force"])
        self.scanlevel_combo.setCurrentText("standard")
        self.scanlevel_combo.setToolTip(
            "Глубина скана: veryquick < quick < standard < force "
            "(всё подряд, медленнее всего)"
        )
        form.addRow("Глубина:", self.scanlevel_combo)

        layout.addLayout(form)
        hint = QLabel(
            "BATCH-режим: скрипт не задаёт вопросов; весь вывод сохраняется "
            "в blockcheck2.log — после скана используйте «Импорт из лога…»."
        )
        hint.setWordWrap(True)
        layout.addWidget(hint)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        run_btn = QPushButton("Запустить")
        run_btn.setDefault(True)
        run_btn.clicked.connect(self._on_run)
        buttons.addWidget(run_btn)
        cancel_btn = QPushButton("Отмена")
        cancel_btn.clicked.connect(self.reject)
        buttons.addWidget(cancel_btn)
        layout.addLayout(buttons)

    def _on_repeats_changed(self, value: int) -> None:
        """Чекбокс «параллельно» активен только при повторах больше 1."""
        self.parallel_check.setEnabled(value > 1)

    def params(self) -> BlockcheckParams:
        """Собрать параметры сканирования из полей диалога."""
        return BlockcheckParams(
            test=self.test_combo.currentText(),
            domains=self.domains_edit.text(),
            ipvs=self.ipvs_combo.currentText(),
            enable_http=self.http_check.isChecked(),
            enable_tls12=self.tls12_check.isChecked(),
            enable_tls13=self.tls13_check.isChecked(),
            enable_http3=self.http3_check.isChecked(),
            repeats=self.repeats_spin.value(),
            parallel=self.parallel_check.isChecked(),
            scanlevel=self.scanlevel_combo.currentText(),
        )

    def _on_run(self) -> None:
        """Запустить blockcheck с заданными параметрами и закрыть диалог."""
        script = self.script_combo.currentText()
        try:
            system.run_blockcheck(
                self._bundle_dir,
                script,
                env=system.build_blockcheck_env(self.params()),
            )
        except (ValueError, OSError) as exc:
            QMessageBox.critical(self, "Ошибка", str(exc))
            return
        self.started_script = script
        self.accept()
