"""Тесты диалогов blockcheck: параметры сканирования (BATCH) и импорт из лога."""

from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path
from typing import cast

# Offscreen-режим Qt задаётся в фикстуре qapp до создания QApplication.
import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QMessageBox

from zapret_gui import config as cfg
from zapret_gui import system
from zapret_gui.ui.blockcheck_import_dialog import (
    KNOWN_SERVICE_DOMAINS,
    LUA_LIB_ARGS,
    BlockcheckImportDialog,
    bind_to_domains,
    default_binding,
    with_lua_libs,
)
from zapret_gui.ui.blockcheck_params_dialog import BlockcheckParamsDialog

# Фрагмент лога: две сработавшие стратегии (youtube, rutracker) и провал.
IMPORT_LOG = """\
- curl_test_https_tls12 ipv4 youtube.com : winws2 --wf-l3=ipv4 --lua-desync=multisplit
!!!!! AVAILABLE !!!!!
- curl_test_https_tls12 ipv4 rutracker.org : winws2 --payload=tls_client_hello
UNAVAILABLE code=28
- curl_test_https_tls12 ipv4 rutracker.org : winws2 --lua-desync=fake:blob=fake
!!!!! AVAILABLE !!!!!
"""


@pytest.fixture(scope="module")
def qapp() -> Iterator[QApplication]:
    """QApplication в offscreen-режиме (без реального окна)."""
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    existing = QApplication.instance()
    app = cast(QApplication, existing) if existing is not None else QApplication([])
    yield app


class BoxControl:
    """Заглушка QMessageBox: записывает вызовы вместо показа окон."""

    def __init__(self) -> None:
        self.infos: list[tuple[str, str]] = []
        self.warnings: list[tuple[str, str]] = []

    def install(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Подменить information/warning/critical управляемой заглушкой."""
        monkeypatch.setattr(QMessageBox, "information", self._info, raising=False)
        monkeypatch.setattr(QMessageBox, "warning", self._warn, raising=False)
        monkeypatch.setattr(QMessageBox, "critical", self._warn, raising=False)

    def _info(
        self, parent: object, title: str, text: str, *args: object
    ) -> QMessageBox.StandardButton:
        """Записать информационное сообщение."""
        self.infos.append((title, text))
        return QMessageBox.StandardButton.Ok

    def _warn(
        self, parent: object, title: str, text: str, *args: object
    ) -> QMessageBox.StandardButton:
        """Записать предупреждение или ошибку."""
        self.warnings.append((title, text))
        return QMessageBox.StandardButton.Ok


def _make_config(tmp_path: Path) -> tuple[cfg.AppConfig, Path]:
    """Пустой конфиг и путь к его временному JSON-файлу."""
    config = cfg.AppConfig(bundle_dir=str(tmp_path), strategies=[])
    config_path = tmp_path / "config" / "strategies.json"
    return config, config_path


# ---------------------------------------------------------------- параметры


def test_params_dialog_runs_with_env(
    qapp: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """«Запустить» передаёт BATCH-окружение с введёнными параметрами."""
    captured: dict = {}

    def fake_run(
        bundle_dir: Path, script: str, env: dict[str, str] | None = None
    ) -> None:
        captured["bundle"] = bundle_dir
        captured["script"] = script
        captured["env"] = env

    monkeypatch.setattr(system, "run_blockcheck", fake_run)
    dialog = BlockcheckParamsDialog(tmp_path)
    dialog.domains_edit.setText("a.com b.com")
    dialog.ipvs_combo.setCurrentText("46")
    dialog.tls13_check.setChecked(True)
    dialog.repeats_spin.setValue(3)
    dialog.scanlevel_combo.setCurrentText("quick")
    dialog._on_run()
    assert dialog.started_script == "blockcheck2.cmd"
    assert captured["script"] == "blockcheck2.cmd"
    env = captured["env"]
    assert env["BATCH"] == "1"
    assert env["TEST"] == "standard"
    assert env["DOMAINS"] == "a.com b.com"
    assert env["IPVS"] == "46"
    assert env["ENABLE_HTTP"] == "1"
    assert env["ENABLE_HTTPS_TLS12"] == "1"
    assert env["ENABLE_HTTPS_TLS13"] == "1"
    assert env["REPEATS"] == "3"
    assert env["SCANLEVEL"] == "quick"


def test_params_dialog_error_shown(
    qapp: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Ошибка запуска (нет папки blockcheck) показывается, диалог не закрывается."""
    box = BoxControl()
    box.install(monkeypatch)
    dialog = BlockcheckParamsDialog(tmp_path)
    dialog._on_run()
    assert dialog.started_script is None
    assert box.warnings  # critical заглушён тем же обработчиком


def test_params_parallel_only_with_repeats(qapp: QApplication, tmp_path: Path) -> None:
    """Чекбокс «параллельно» активен только при повторах больше 1."""
    dialog = BlockcheckParamsDialog(tmp_path)
    assert not dialog.parallel_check.isEnabled()
    dialog.repeats_spin.setValue(2)
    assert dialog.parallel_check.isEnabled()
    dialog.repeats_spin.setValue(1)
    assert not dialog.parallel_check.isEnabled()


# ------------------------------------------------------------------ импорт


def test_import_dialog_parses_and_imports(
    qapp: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Таблица заполняется из лога; «Импорт» добавляет стратегии в конфиг."""
    BoxControl().install(monkeypatch)
    log = tmp_path / "blockcheck2.log"
    log.write_text(IMPORT_LOG, encoding="utf-8")
    config, config_path = _make_config(tmp_path)
    dialog = BlockcheckImportDialog(config, config_path=config_path, log_path=log)
    # В таблицу попадают только строки с вердиктом AVAILABLE.
    assert dialog.table.rowCount() == 2
    # Пустая привязка — вариант «без привязки к домену»: стратегия как есть.
    dialog.binding_edit.clear()
    dialog._on_import()
    assert dialog.saved_any
    saved = cfg.AppConfig.load(config_path)
    assert [s.name for s in saved.strategies] == [
        "blockcheck: youtube.com TLS 1.2",
        "blockcheck: rutracker.org TLS 1.2",
    ]
    assert saved.strategies[0].engine == "winws2.exe"
    # Импорт обязан добавить lua-библиотеки (иначе luaexec/tcpseg/drop недоступны).
    assert saved.strategies[0].args == [
        *LUA_LIB_ARGS,
        "--wf-l3=ipv4",
        "--lua-desync=multisplit",
    ]


def test_with_lua_libs_prepends_and_is_idempotent() -> None:
    """Библиотеки ставятся в начало, не дублируются, исходный список не мутируется."""
    args = ["--wf-l3=ipv4", "--lua-desync=fake"]
    result = with_lua_libs(args)
    assert result == [*LUA_LIB_ARGS, *args]
    # Повторный вызов на уже подготовленных аргументах ничего не меняет.
    assert with_lua_libs(result) == result
    # Исходный список не изменён (функция не мутирует вход).
    assert args == ["--wf-l3=ipv4", "--lua-desync=fake"]


def test_import_dialog_unique_names(
    qapp: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """При коллизии имён добавляется суффикс #2."""
    BoxControl().install(monkeypatch)
    log = tmp_path / "blockcheck2.log"
    log.write_text(
        IMPORT_LOG.splitlines()[0] + "\n!!!!! AVAILABLE !!!!!\n", encoding="utf-8"
    )
    config, config_path = _make_config(tmp_path)
    config.strategies = [cfg.Strategy(name="blockcheck: youtube.com TLS 1.2")]
    dialog = BlockcheckImportDialog(config, config_path=config_path, log_path=log)
    dialog._on_import()
    saved = cfg.AppConfig.load(config_path)
    assert saved.strategies[-1].name == "blockcheck: youtube.com TLS 1.2 #2"


def test_import_dialog_no_selection(
    qapp: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Ничего не выбрано — информационное сообщение, конфиг не сохранён."""
    box = BoxControl()
    box.install(monkeypatch)
    log = tmp_path / "blockcheck2.log"
    log.write_text(IMPORT_LOG, encoding="utf-8")
    config, config_path = _make_config(tmp_path)
    dialog = BlockcheckImportDialog(config, config_path=config_path, log_path=log)
    for row in range(dialog.table.rowCount()):
        item = dialog.table.item(row, 0)
        assert item is not None
        item.setCheckState(Qt.CheckState.Unchecked)
    dialog._on_import()
    assert not dialog.saved_any
    assert not config_path.exists()
    assert box.infos


def test_import_dialog_unchecked_rows_skip(
    qapp: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Снятые с галочки строки в конфиг не попадают."""
    BoxControl().install(monkeypatch)
    log = tmp_path / "blockcheck2.log"
    log.write_text(IMPORT_LOG, encoding="utf-8")
    config, config_path = _make_config(tmp_path)
    dialog = BlockcheckImportDialog(config, config_path=config_path, log_path=log)
    item = dialog.table.item(1, 0)
    assert item is not None
    item.setCheckState(Qt.CheckState.Unchecked)
    dialog._on_import()
    saved = cfg.AppConfig.load(config_path)
    assert [s.name for s in saved.strategies] == ["blockcheck: youtube.com TLS 1.2"]


# ------------------------------------------------------- привязка к домену


def test_default_binding_strips_www_and_expands_youtube() -> None:
    """www. убирается, YouTube подставляется готовым набором доменов."""
    assert default_binding(["www.YouTube.com"]) == KNOWN_SERVICE_DOMAINS["youtube.com"]


def test_default_binding_plain_domain_dedup() -> None:
    """Неизвестный домен берётся как есть; дубликаты и www. отбрасываются."""
    assert default_binding(["rutracker.org", "www.rutracker.org"]) == "rutracker.org"


def test_bind_to_domains_empty_keeps_args() -> None:
    """Пустая привязка — стратегия как есть (можно файловый --hostlist/--ipset)."""
    args = ["--wf-l3=ipv4", "--lua-desync=fake"]
    assert bind_to_domains(args, "") == args


def test_bind_to_domains_wraps_tls_strategy() -> None:
    """TLS-стратегия оборачивается профилем: filter-tcp=443 + hostlist-domains."""
    args = [
        "--wf-l3=ipv4",
        "--wf-tcp-out=443",
        "--payload=tls_client_hello",
        "--lua-desync=multisplit",
    ]
    result = bind_to_domains(args, "rutracker.org")
    # Глобальные --wf-* остаются в шапке, фильтр ставится перед аргументами.
    assert result[:2] == ["--wf-l3=ipv4", "--wf-tcp-out=443"]
    assert "--filter-tcp=443" in result
    assert result.index("--hostlist-domains=rutracker.org") < result.index(
        "--payload=tls_client_hello"
    )


def test_bind_to_domains_quic_capture_safety() -> None:
    """--filter-udp без захвата: в шапку добавляется --wf-udp-out=443."""
    args = ["--filter-udp=443", "--filter-l7=quic", "--lua-desync=fake"]
    assert "--wf-udp-out=443" in bind_to_domains(args, "")
    # Уже есть захват UDP или raw-part-фильтр — ничего не добавляется.
    with_capture = ["--wf-udp-out=443", *args]
    assert bind_to_domains(with_capture, "") == with_capture
    with_raw = ["--wf-raw-part=@f.txt", *args]
    assert "--wf-udp-out=443" not in bind_to_domains(with_raw, "")


def test_bind_to_domains_idempotent() -> None:
    """Существующий --hostlist-domains не дублируется."""
    args = ["--filter-tcp=443", "--hostlist-domains=old.com", "--lua-desync=fake"]
    result = bind_to_domains(args, "new.com")
    # Для списка считаем элементы по префиксу, а не точным совпадением.
    assert sum(a.startswith("--hostlist-domains=") for a in result) == 1


def test_import_dialog_prefills_binding(qapp: QApplication, tmp_path: Path) -> None:
    """Привязка префиллится из лога: YouTube раскрывается полным набором."""
    log = tmp_path / "blockcheck2.log"
    log.write_text(
        IMPORT_LOG.splitlines()[0] + "\n!!!!! AVAILABLE !!!!!\n", encoding="utf-8"
    )
    config, config_path = _make_config(tmp_path)
    dialog = BlockcheckImportDialog(config, config_path=config_path, log_path=log)
    assert dialog.binding_edit.text() == KNOWN_SERVICE_DOMAINS["youtube.com"]


def test_import_dialog_with_binding(
    qapp: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Привязка из поля попадает в --hostlist-domains импортируемых стратегий."""
    BoxControl().install(monkeypatch)
    log = tmp_path / "blockcheck2.log"
    log.write_text(
        IMPORT_LOG.splitlines()[0] + "\n!!!!! AVAILABLE !!!!!\n", encoding="utf-8"
    )
    config, config_path = _make_config(tmp_path)
    dialog = BlockcheckImportDialog(config, config_path=config_path, log_path=log)
    dialog.binding_edit.setText("rutracker.org,youtu.be")
    dialog._on_import()
    saved = cfg.AppConfig.load(config_path)
    assert saved.strategies[0].args == [
        *LUA_LIB_ARGS,
        "--wf-l3=ipv4",
        "--filter-tcp=443",
        "--hostlist-domains=rutracker.org,youtu.be",
        "--lua-desync=multisplit",
    ]
