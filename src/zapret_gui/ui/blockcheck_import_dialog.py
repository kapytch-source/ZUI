"""Диалог «Импорт из лога»: сработавшие стратегии blockcheck → пресеты GUI."""

from __future__ import annotations

import os
from collections.abc import Iterable
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from zapret_gui import config as cfg
from zapret_gui.blockcheck_log import (
    FoundStrategy,
    find_blockcheck_logs,
    parse_blockcheck_log,
    protocol_label,
    strategy_name,
)
from zapret_gui.processes import ENGINE_NAMES


def engine_from_log(engine: str) -> str:
    """Сопоставить имя движка из лога (winws2) с исполняемым файлом GUI (winws2.exe)."""
    if engine in ENGINE_NAMES:
        return engine
    with_exe = f"{engine}.exe"
    return with_exe if with_exe in ENGINE_NAMES else engine


# Бандл zapret2: эти lua-библиотеки blockcheck подключает глобально в pktws_start,
# но в строках лога их нет. Без них недоступны функции luaexec (zapret-lib.lua) и
# все desync-функции drop/fake/multisplit/tcpseg и т.д. (zapret-antidpi.lua).
# GUARD_TIMER из blockcheck тут намеренно не добавляем — это 20-секундный
# exit-guard тестовой обвязки (os.exit(3000)), для обычного запуска он вреден.
LUA_LIB_ARGS = (
    "--lua-init=@{BUNDLE}\\lua\\zapret-lib.lua",
    "--lua-init=@{BUNDLE}\\lua\\zapret-antidpi.lua",
)


def with_lua_libs(args: list[str]) -> list[str]:
    """Добавить lua-библиотеки zapret2 перед аргументами стратегии.

    Импортируемая строка из лога не содержит инициализации библиотек — без них
    движок не знает lua-функции (luaexec/tcpseg/drop/...). Библиотеки ставятся
    в начало (как в pktws_start) и идемпотентно: уже присутствующие не дублируются.
    """
    prefix = [lib for lib in LUA_LIB_ARGS if lib not in args]
    return [*prefix, *args]


# Готовые наборы доменов для известных сервисов: подставляются в привязку
# по умолчанию. Наборы проверены рабочими пресетами (youtube.txt в бандле).
KNOWN_SERVICE_DOMAINS = {
    "youtube.com": (
        "youtube.com,googlevideo.com,ytimg.com,ggpht.com,youtu.be,"
        "googleapis.com,googleusercontent.com,gstatic.com"
    ),
}

# Аргументы стратегии (не глобальные и не фильтры профиля) — перед ними
# вставляется обёртка привязки, чтобы не рвать связку payload+lua-desync.
_STRATEGY_ARG_PREFIXES = ("--payload=", "--lua-desync=", "--reasm")


def default_binding(domains: Iterable[str]) -> str:
    """Привязка по умолчанию: www. убирается, известные сервисы раскрываются.

    Дубликаты отбрасываются, порядок доменов сохраняется.
    """
    parts: list[str] = []
    for raw in domains:
        domain = raw.strip().lower().removeprefix("www.")
        if not domain:
            continue
        expanded = KNOWN_SERVICE_DOMAINS.get(domain, domain)
        for piece in expanded.split(","):
            piece = piece.strip()
            if piece and piece not in parts:
                parts.append(piece)
    return ",".join(parts)


def bind_to_domains(args: list[str], binding: str) -> list[str]:
    """Привязать стратегию к доменам: --hostlist-domains + фильтр и захват.

    Пустая привязка — в стратегию ничего не добавляется (можно использовать
    файловый --hostlist или --ipset). Если в аргументах есть --filter-udp,
    но нет UDP-захвата, добавляется --wf-udp-out=443 (иначе профиль QUIC
    никогда не увидит пакетов); «голого» --wf-udp в zapret2 нет — только
    --wf-udp-in/--wf-udp-out.
    """
    result = list(args)
    domains = ",".join(
        dict.fromkeys(part.strip() for part in binding.split(",") if part.strip())
    )
    # Страховка QUIC: --filter-udp без захвата мёртв, но raw-part-фильтр
    # (windivert_part.quic_initial_ietf.txt) уже является захватом.
    udp_capture = ("--wf-udp", "--wf-raw-part=")
    has_udp_capture = any(arg.startswith(udp_capture) for arg in result)
    if any(arg.startswith("--filter-udp=") for arg in result) and not has_udp_capture:
        index = max(
            (i for i, arg in enumerate(result) if arg.startswith("--wf-")), default=-1
        )
        result = [*result[: index + 1], "--wf-udp-out=443", *result[index + 1 :]]
    if not domains or any(arg.startswith("--hostlist-domains=") for arg in result):
        return result
    filters: list[str] = []
    if not any(arg.startswith("--filter-") for arg in result):
        # Явный профиль TCP 443 — как в рабочих пресетах бандла.
        filters.append("--filter-tcp=443")
    filters.append(f"--hostlist-domains={domains}")
    index = next(
        (i for i, arg in enumerate(result) if arg.startswith(_STRATEGY_ARG_PREFIXES)),
        len(result),
    )
    return [*result[:index], *filters, *result[index:]]


def unique_name(base: str, existing: set[str]) -> str:
    """Ensure the name doesn't collide with existing ones — append a #N suffix."""
    name = base
    counter = 2
    while name in existing:
        name = f"{base} #{counter}"
        counter += 1
    existing.add(name)
    return name


class BlockcheckImportDialog(QDialog):
    """Таблица сработавших стратегий из blockcheck2.log с чекбоксами.

    Лог переживает закрытие окна скана по Ctrl+C — импорт добавляет выбранные
    стратегии (домен, IP-версия, аргументы) в пресеты config/strategies.json.
    """

    def __init__(
        self,
        app_config: cfg.AppConfig,
        config_path: Path | None = None,
        log_path: Path | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Импорт стратегий из лога blockcheck")
        self.resize(920, 520)
        self._config = app_config
        self._config_path = config_path
        self._log_path: Path | None = None
        self._found: list[FoundStrategy] = []
        self.saved_any = False

        layout = QVBoxLayout(self)
        top = QHBoxLayout()
        self.log_label = QLabel("Лог: не выбран")
        top.addWidget(self.log_label, 1)
        choose_btn = QPushButton("Выбрать лог…")
        choose_btn.clicked.connect(self._on_choose_log)
        top.addWidget(choose_btn)
        open_btn = QPushButton("Открыть лог")
        open_btn.clicked.connect(self._on_open_log)
        top.addWidget(open_btn)
        layout.addLayout(top)

        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(
            ["Импорт", "Домен", "Протокол", "IP", "Стратегия"]
        )
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(
            4, QHeaderView.ResizeMode.Stretch
        )
        layout.addWidget(self.table, 1)

        # Привязка к домену: список через запятую; пустое поле = без привязки.
        binding_row = QHBoxLayout()
        binding_row.addWidget(QLabel("Привязка к домену:"))
        self.binding_edit = QLineEdit()
        self.binding_edit.setPlaceholderText(
            "rutracker.org,youtube.com (пусто = без привязки)"
        )
        self.binding_edit.setToolTip(
            "Домены через запятую — попадут в --hostlist-domains=...\n"
            "Поддомены учитываются автоматически: youtube.com накроет\n"
            "www.youtube.com, music.youtube.com и т.д.\n"
            "Для известных сервисов (YouTube) подставляется готовый набор.\n"
            "Пустое поле = без привязки: стратегия действует на весь трафик\n"
            "(можно комбинировать с файловым --hostlist или --ipset)."
        )
        binding_row.addWidget(self.binding_edit, 1)
        layout.addLayout(binding_row)

        bottom = QHBoxLayout()
        all_btn = QPushButton("Выбрать все")
        all_btn.clicked.connect(lambda: self._set_all_checked(True))
        bottom.addWidget(all_btn)
        none_btn = QPushButton("Снять все")
        none_btn.clicked.connect(lambda: self._set_all_checked(False))
        bottom.addWidget(none_btn)
        bottom.addStretch(1)
        import_btn = QPushButton("Импортировать выбранные")
        import_btn.setDefault(True)
        import_btn.clicked.connect(self._on_import)
        bottom.addWidget(import_btn)
        cancel_btn = QPushButton("Отмена")
        cancel_btn.clicked.connect(self.reject)
        bottom.addWidget(cancel_btn)
        layout.addLayout(bottom)

        if log_path is None:
            logs = find_blockcheck_logs(Path(app_config.bundle_dir))
            log_path = logs[0] if logs else None
        if log_path is None:
            self.log_label.setText(
                "Лог не найден рядом с бандлом — выберите файл вручную."
            )
        else:
            self._load_log(log_path)

    def _load_log(self, path: Path) -> None:
        """Прочитать лог, распарсить его и заполнить таблицу."""
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            QMessageBox.warning(self, "Ошибка", f"Не удалось прочитать лог:\n{exc}")
            return
        self._log_path = path
        self.log_label.setText(f"Лог: {path}")
        self._found = parse_blockcheck_log(text)
        self._fill_table()

    def _fill_table(self) -> None:
        """Заполнить таблицу стратегиями и префиллить привязку к домену."""
        self.table.setRowCount(len(self._found))
        # www. убирается, известным сервисам подставляется готовый набор.
        self.binding_edit.setText(
            default_binding(found.domain for found in self._found)
        )
        for row, found in enumerate(self._found):
            check_item = QTableWidgetItem()
            check_item.setFlags(
                Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled
            )
            check_item.setCheckState(Qt.CheckState.Checked)
            self.table.setItem(row, 0, check_item)
            cells = (found.domain, protocol_label(found.protocol), found.ip_version)
            for col, value in enumerate(cells, start=1):
                self.table.setItem(row, col, QTableWidgetItem(value))
            strategy_item = QTableWidgetItem(" ".join(found.args))
            strategy_item.setToolTip("\n".join(found.args))
            self.table.setItem(row, 4, strategy_item)

    def _set_all_checked(self, checked: bool) -> None:
        """Отметить или снять все строки таблицы."""
        state = Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked
        for row in range(self.table.rowCount()):
            item = self.table.item(row, 0)
            if item is not None:
                item.setCheckState(state)

    def _on_choose_log(self) -> None:
        """Выбрать файл лога вручную."""
        start = str(self._log_path.parent) if self._log_path else ""
        name, _ = QFileDialog.getOpenFileName(
            self,
            "Выберите лог blockcheck",
            start,
            "Логи blockcheck (*.log *.txt);;Все файлы (*)",
        )
        if name:
            self._load_log(Path(name))

    def _on_open_log(self) -> None:
        """Открыть лог в приложении по умолчанию (блокнот)."""
        if self._log_path is None:
            return
        try:
            os.startfile(str(self._log_path))
        except OSError as exc:
            QMessageBox.warning(self, "Ошибка", f"Не удалось открыть лог:\n{exc}")

    def _on_import(self) -> None:
        """Добавить выбранные стратегии в config/strategies.json и закрыть диалог."""
        selected: list[FoundStrategy] = []
        for row in range(self.table.rowCount()):
            item = self.table.item(row, 0)
            if item is not None and item.checkState() == Qt.CheckState.Checked:
                selected.append(self._found[row])
        if not selected:
            QMessageBox.information(
                self, "Импорт", "Не выбрано ни одной стратегии (лог пуст?)."
            )
            return
        existing = {s.name for s in self._config.strategies}
        new_strategies = [
            cfg.Strategy(
                name=unique_name(strategy_name(found.domain, found.protocol), existing),
                engine=engine_from_log(found.engine),
                args=bind_to_domains(
                    with_lua_libs(list(found.args)), self.binding_edit.text()
                ),
            )
            for found in selected
        ]
        self._config.strategies = [*self._config.strategies, *new_strategies]
        try:
            self._config.save(self._config_path)
        except OSError as exc:
            QMessageBox.critical(self, "Ошибка сохранения", str(exc))
            return
        self.saved_any = True
        self.accept()
