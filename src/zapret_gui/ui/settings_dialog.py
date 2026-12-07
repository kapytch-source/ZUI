"""Диалоговое окно «Настройки»: папка бандла и поведение при закрытии."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from zapret_gui import config as cfg


class SettingsDialog(QDialog):
    """Настройки приложения: папка бандла и сворачивание в трей при закрытии.

    Изменения применяются к переданному ``AppConfig`` и сохраняются в файл
    только после нажатия «ОК» (с проверкой, что папка бандла существует).
    """

    def __init__(
        self, app_config: cfg.AppConfig, parent: QWidget | None = None
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Настройки")
        self.setMinimumWidth(520)
        self._config = app_config

        layout = QVBoxLayout(self)
        form = QFormLayout()

        # Папка бандла.
        bundle_row = QHBoxLayout()
        self.bundle_edit = QLineEdit(app_config.bundle_dir)
        bundle_row.addWidget(self.bundle_edit, 1)
        browse_btn = QPushButton("Обзор...")
        browse_btn.clicked.connect(self._browse_bundle)
        bundle_row.addWidget(browse_btn)
        form.addRow("Папка бандла:", bundle_row)

        # Поведение при закрытии окна.
        self.tray_checkbox = QCheckBox("Сворачивать в трей при закрытии")
        self.tray_checkbox.setToolTip(
            "Если снято, при закрытии окна программа завершится "
            "(с вопросом об остановке zapret)."
        )
        self.tray_checkbox.setChecked(app_config.minimize_to_tray)
        form.addRow(self.tray_checkbox)

        layout.addLayout(form)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self._on_accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _browse_bundle(self) -> None:
        """Выбрать папку бандла через диалог."""
        path = QFileDialog.getExistingDirectory(self, "Папка бандла zapret")
        if path:
            self.bundle_edit.setText(path)

    def _on_accept(self) -> None:
        """Проверить папку бандла, сохранить настройки и закрыть диалог."""
        path = Path(self.bundle_edit.text().strip())
        if not path.is_dir():
            QMessageBox.warning(self, "Ошибка", f"Папка не существует:\n{path}")
            return
        self._config.bundle_dir = str(path)
        self._config.minimize_to_tray = self.tray_checkbox.isChecked()
        self._config.save()
        self.accept()
