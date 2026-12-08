"""Тесты системных операций: парсинг статуса timestamps и валидация blockcheck."""

from __future__ import annotations

from pathlib import Path

import pytest

from zapret_gui.system import (
    BLOCKCHECK_SCRIPTS,
    find_blockcheck_dir,
    parse_timestamps_state,
    run_blockcheck,
)

ENGLISH_OUTPUT = """
Global parameters
-----------------------------------------
Checksum offload:                     disabled
Recv window auto-tuning:              disabled
ECN capability:                       capability on
TCP timestamps:                       disabled
"""

RUSSIAN_OUTPUT = """
Глобальные параметры
-----------------------------------------
Выгрузка контрольных сумм:            отключено
Автонастройка окна приема:            отключено
TCP timestamps:                       включено
"""

# Фрагмент реального русского вывода netsh: заголовки локализованы,
# а строка состояния называется «Метки времени RFC 1323».
REAL_RUSSIAN_NETSH = """
Глобальные параметры TCP
----------------------------------------------
Мощность ECN                      : disabled
Метки времени RFC 1323                 : enabled
"""


def test_parse_timestamps_english() -> None:
    """Строка состояния находится в английском выводе netsh."""
    assert (
        parse_timestamps_state(ENGLISH_OUTPUT)
        == "TCP timestamps:                       disabled"
    )


def test_parse_timestamps_russian() -> None:
    """Строка состояния находится в русском выводе netsh."""
    assert (
        parse_timestamps_state(RUSSIAN_OUTPUT)
        == "TCP timestamps:                       включено"
    )


def test_parse_timestamps_russian_real_netsh() -> None:
    """Строка находится в реальном русском выводе netsh («Метки времени»)."""
    result = parse_timestamps_state(REAL_RUSSIAN_NETSH)
    assert result.startswith("Метки времени RFC 1323")
    assert result.endswith("enabled")


def test_parse_timestamps_not_found() -> None:
    """Если строки нет — пустая строка."""
    assert parse_timestamps_state("какой-то другой вывод") == ""


def test_run_blockcheck_rejects_unknown_script(tmp_path: Path) -> None:
    """Неизвестный скрипт отклоняется до запуска процесса."""
    with pytest.raises(ValueError, match="Неизвестный скрипт"):
        run_blockcheck(tmp_path, "evil.cmd")


def test_find_blockcheck_dir_sibling(tmp_path: Path) -> None:
    """blockcheck рядом с бандлом (раскладка исходного бандла) — находится."""
    bundle = tmp_path / "zapret-winws"
    bundle.mkdir()
    (tmp_path / "blockcheck").mkdir()
    assert find_blockcheck_dir(bundle) == tmp_path / "blockcheck"


def test_find_blockcheck_dir_inside_has_priority(tmp_path: Path) -> None:
    """blockcheck внутри папки бандла — находится с приоритетом."""
    bundle = tmp_path / "zapret-winws"
    (bundle / "blockcheck").mkdir(parents=True)
    (tmp_path / "blockcheck").mkdir()
    assert find_blockcheck_dir(bundle) == bundle / "blockcheck"


def test_find_blockcheck_dir_missing(tmp_path: Path) -> None:
    """Если blockcheck нигде нет — None."""
    bundle = tmp_path / "zapret-winws"
    bundle.mkdir()
    assert find_blockcheck_dir(bundle) is None


def test_run_blockcheck_missing_dir_raises(tmp_path: Path) -> None:
    """Без папки blockcheck — FileNotFoundError (в GUI ловится как OSError)."""
    bundle = tmp_path / "zapret-winws"
    bundle.mkdir()
    with pytest.raises(FileNotFoundError, match="blockcheck"):
        run_blockcheck(bundle, "blockcheck.cmd")


def test_blockcheck_scripts_are_known_files() -> None:
    """Все скрипты из списка — из Known наборов бандла."""
    assert "blockcheck.cmd" in BLOCKCHECK_SCRIPTS
    assert "blockcheck2.cmd" in BLOCKCHECK_SCRIPTS
